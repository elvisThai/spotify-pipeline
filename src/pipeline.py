"""Command-line entry point.

    python -m src.pipeline generate-sample      # write synthetic export to data/raw/
    python -m src.pipeline init-db              # create tables and reporting views
    python -m src.pipeline run                  # extract -> transform -> validate -> load
    python -m src.pipeline run --dry-run        # everything except the database load
    python -m src.pipeline auth [--code CODE]   # get a refresh token for --recently-played
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from .extract.sample_data import generate_sample
from .extract.spotify_api import (
    SpotifyAPIError,
    SpotifyClient,
    authorize_url,
    exchange_code,
    fetch_metadata,
    recently_played_to_records,
)
from .extract.streaming_history import extract_streaming_history, records_to_frame
from .load import postgres
from .transform.clean import Dataset, TransformStats, build_dataset, clean_listens, load_metadata
from .utils.config import INTERIM_DIR, PROCESSED_DIR, RAW_DIR, PostgresConfig, SpotifyConfig
from .utils.logging import setup_logging
from .validate.checks import ValidationReport, validate_dataset, validate_listens

log = logging.getLogger("pipeline")


class PipelineError(RuntimeError):
    pass


@dataclass
class RunOptions:
    input_path: Path = RAW_DIR
    metadata_paths: list[Path] = field(default_factory=list)
    enrich: bool = False
    recently_played: bool = False
    dry_run: bool = False
    max_error_rate: float = 0.05
    processed_dir: Path = PROCESSED_DIR
    interim_dir: Path = INTERIM_DIR
    postgres: PostgresConfig = field(default_factory=PostgresConfig)
    spotify: SpotifyConfig = field(default_factory=SpotifyConfig)


@dataclass
class RunResult:
    run_id: int | None
    stats: TransformStats
    report: ValidationReport
    dataset: Dataset
    load_counts: dict[str, int] = field(default_factory=dict)


def _discover_metadata(input_path: Path) -> list[Path]:
    base = input_path if input_path.is_dir() else input_path.parent
    return sorted(base.glob("metadata*.json"))


def extract(opts: RunOptions) -> tuple[pd.DataFrame, list[Path]]:
    raw = extract_streaming_history(opts.input_path)
    if opts.recently_played:
        client = SpotifyClient(opts.spotify)
        items = client.get_recently_played()
        log.info("Fetched %d recently played tracks", len(items))
        raw = pd.concat([raw, records_to_frame(recently_played_to_records(items), "api_recently_played")],
                        ignore_index=True)
    metadata_paths = list(opts.metadata_paths) or _discover_metadata(opts.input_path)
    if opts.enrich:
        uris = raw["track_uri"].dropna().unique().tolist()
        meta = fetch_metadata(SpotifyClient(opts.spotify), uris)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out = RAW_DIR / f"metadata_api_{stamp}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(meta, indent=1), encoding="utf-8")
        log.info("Saved API metadata to %s", out)
        metadata_paths.append(out)
    return raw, metadata_paths


def write_outputs(opts: RunOptions, ds: Dataset, report: ValidationReport, stamp: str) -> None:
    opts.processed_dir.mkdir(parents=True, exist_ok=True)
    opts.interim_dir.mkdir(parents=True, exist_ok=True)
    for name, df in ds.tables().items():
        df.to_csv(opts.processed_dir / f"{name}.csv", index=False)
    if not report.quarantined.empty:
        report.quarantined.to_csv(opts.interim_dir / f"quarantine_{stamp}.csv", index=False)
    body = {"generated_at": stamp, "transform": ds.stats.as_dict(), **report.to_dict()}
    (opts.interim_dir / f"dq_report_{stamp}.json").write_text(
        json.dumps(body, indent=2, default=str), encoding="utf-8"
    )


def run(opts: RunOptions) -> RunResult:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    raw, metadata_paths = extract(opts)
    if raw.empty:
        raise PipelineError(f"No plays found under {opts.input_path}")
    log.info("Extracted %d raw rows; metadata files: %s",
             len(raw), [p.name for p in metadata_paths] or "none")

    metadata = load_metadata(metadata_paths)
    stats = TransformStats()
    cleaned = clean_listens(raw, metadata, stats)
    valid, report = validate_listens(cleaned)
    ds = build_dataset(valid, metadata, stats)
    ds, report = validate_dataset(ds, report)
    write_outputs(opts, ds, report, stamp)

    error_rate = report.error_rows / max(len(cleaned), 1)
    log.info(
        "Transform: %s | quarantined %d rows (%.2f%%) | %d plays, %d songs, %d artists ready",
        stats.as_dict(), report.error_rows, error_rate * 100,
        len(ds.listens), len(ds.songs), len(ds.artists),
    )
    result = RunResult(run_id=None, stats=stats, report=report, dataset=ds)
    blocking = [r for r in report.failures("error") if r.table_name != "listens"]

    if opts.dry_run:
        log.info("Dry run: skipping database load")
        if error_rate > opts.max_error_rate or blocking:
            raise PipelineError("Validation failed; see the data-quality report in data/interim/")
        return result

    with postgres.connect(opts.postgres) as conn:
        postgres.init_db(conn)
        run_id = postgres.start_run(conn, source=str(opts.input_path))
        result.run_id = run_id
        details = {"transform": stats.as_dict(), "metadata_files": [p.name for p in metadata_paths]}
        try:
            if error_rate > opts.max_error_rate:
                raise PipelineError(
                    f"Quarantine rate {error_rate:.2%} exceeds the limit of {opts.max_error_rate:.2%}"
                )
            if blocking:
                raise PipelineError(f"Blocking data-quality failures: {[r.check_name for r in blocking]}")
            counts = postgres.load_dataset(conn, ds)
            postgres.record_quality_results(conn, run_id, report.results)
            conn.commit()
        except Exception as exc:
            conn.rollback()
            postgres.record_quality_results(conn, run_id, report.results)
            conn.commit()
            postgres.finish_run(conn, run_id, "failed", len(raw), report.error_rows, 0,
                                {**details, "error": str(exc)})
            raise
        result.load_counts = counts
        postgres.finish_run(conn, run_id, "succeeded", len(raw), report.error_rows,
                            counts.get("insert_listening_history", 0), {**details, "load": counts})
    log.info("Run %d loaded %d new plays and %d new songs", run_id,
             counts.get("insert_listening_history", 0), counts.get("insert_songs", 0))
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="spotify-pipeline", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--log-level", default="INFO")
    sub = parser.add_subparsers(dest="command", required=True)

    gen = sub.add_parser("generate-sample", help="write a synthetic Spotify export")
    gen.add_argument("--out", type=Path, default=RAW_DIR)
    gen.add_argument("--plays", type=int, default=9000)
    gen.add_argument("--seed", type=int, default=42)

    sub.add_parser("init-db", help="create tables and reporting views")

    auth = sub.add_parser("auth", help="print the Spotify authorise URL, or exchange a code")
    auth.add_argument("--code", help="the code= value from the redirect URL")

    r = sub.add_parser("run", help="run the ETL pipeline")
    r.add_argument("--input", type=Path, default=RAW_DIR, help="export file or folder (default data/raw)")
    r.add_argument("--metadata", type=Path, action="append", default=[],
                   help="metadata JSON file(s); default: metadata*.json next to the input")
    r.add_argument("--enrich", action="store_true", help="fetch track/artist metadata from the Spotify API")
    r.add_argument("--recently-played", action="store_true",
                   help="also pull recently played tracks (needs SPOTIFY_REFRESH_TOKEN)")
    r.add_argument("--dry-run", action="store_true", help="skip the database load")
    r.add_argument("--max-error-rate", type=float, default=0.05,
                   help="abort the load if more than this share of rows is quarantined")

    args = parser.parse_args(argv)
    setup_logging(args.log_level.upper())

    try:
        if args.command == "generate-sample":
            paths = generate_sample(args.out, n_plays=args.plays, seed=args.seed)
            for p in paths.values():
                log.info("Wrote %s", p)
        elif args.command == "init-db":
            with postgres.connect() as conn:
                postgres.init_db(conn)
        elif args.command == "auth":
            cfg = SpotifyConfig()
            if args.code:
                token = exchange_code(cfg, args.code)
                print("Add this to your .env file:\nSPOTIFY_REFRESH_TOKEN=" + token)
            else:
                url = authorize_url(cfg)
                print("Open this URL, approve access, then run again with --code <code from the redirect>:")
                print(url)
        elif args.command == "run":
            run(RunOptions(
                input_path=args.input, metadata_paths=args.metadata, enrich=args.enrich,
                recently_played=args.recently_played, dry_run=args.dry_run,
                max_error_rate=args.max_error_rate,
            ))
    except (PipelineError, SpotifyAPIError) as exc:
        log.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
