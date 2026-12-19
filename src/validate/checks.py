"""Data-quality checks.

Every check produces a :class:`CheckResult`. Rows that fail an ``error`` check
are moved to a quarantine frame (with the reasons) and are not loaded;
``warning`` and ``info`` checks are reported only. Results are written to the
``data_quality_results`` table and to a JSON report for each run.
"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone

import pandas as pd

from ..transform.clean import FEATURE_COLUMNS, LISTEN_COLUMNS, LISTEN_KEY, Dataset
from ..utils.text import TRACK_URI_RE

log = logging.getLogger(__name__)

ERROR, WARNING, INFO = "error", "warning", "info"
SPOTIFY_LAUNCH = pd.Timestamp("2008-10-07", tz="UTC")


class SchemaError(ValueError):
    pass


@dataclass
class CheckResult:
    table_name: str
    check_name: str
    severity: str
    failed_rows: int
    total_rows: int
    message: str = ""
    sample: list[dict] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return self.failed_rows == 0


@dataclass
class ValidationReport:
    results: list[CheckResult] = field(default_factory=list)
    quarantined: pd.DataFrame = field(default_factory=pd.DataFrame)

    def add(self, result: CheckResult) -> None:
        self.results.append(result)
        level = logging.INFO if result.passed or result.severity == INFO else logging.WARNING
        log.log(level, "[%s] %s.%s: %d/%d failed%s", result.severity, result.table_name,
                result.check_name, result.failed_rows, result.total_rows,
                f" ({result.message})" if result.message else "")

    @property
    def error_rows(self) -> int:
        return len(self.quarantined)

    def failures(self, severity: str | None = None) -> list[CheckResult]:
        return [r for r in self.results if not r.passed and (severity is None or r.severity == severity)]

    def to_dict(self) -> dict:
        return {
            "checks": [asdict(r) for r in self.results],
            "quarantined_rows": self.error_rows,
            "summary": {
                sev: len(self.failures(sev)) for sev in (ERROR, WARNING, INFO)
            },
        }


def _sample(df: pd.DataFrame, mask: pd.Series, n: int = 3) -> list[dict]:
    rows = df.loc[mask].head(n)
    return [{k: (None if pd.isna(v) else str(v)) for k, v in r.items()} for r in rows.to_dict("records")]


def check_schema(df: pd.DataFrame, required: list[str], table: str) -> None:
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise SchemaError(f"{table} is missing required columns: {missing}")


def validate_listens(
    df: pd.DataFrame, report: ValidationReport | None = None, now: datetime | None = None
) -> tuple[pd.DataFrame, ValidationReport]:
    """Validate cleaned plays. Returns the rows that passed every error check."""
    report = report or ValidationReport()
    check_schema(df, LISTEN_COLUMNS, "listens")
    total = len(df)
    now_ts = pd.Timestamp(now or datetime.now(timezone.utc))
    if now_ts.tzinfo is None:
        now_ts = now_ts.tz_localize("UTC")

    uri_ok = df["track_uri"].isna() | df["track_uri"].map(
        lambda u: bool(TRACK_URI_RE.match(u)) if isinstance(u, str) else False
    )
    error_checks: dict[str, tuple[pd.Series, str]] = {
        "null_played_at": (df["played_at"].isna(), "missing or unparseable timestamp"),
        "null_track_name": (df["track_name"].isna(), "track name is required"),
        "null_artist_name": (df["artist_name"].isna(), "artist name is required"),
        "null_ms_played": (df["ms_played"].isna(), "ms_played is required"),
        "negative_ms_played": (df["ms_played"].fillna(0) < 0, "ms_played must be >= 0"),
        "future_played_at": (df["played_at"] > now_ts + timedelta(days=1), "timestamp is in the future"),
        "played_before_spotify": (df["played_at"] < SPOTIFY_LAUNCH, "timestamp predates Spotify"),
        "invalid_track_uri": (~uri_ok, "URI must look like spotify:track:<22 chars>"),
    }
    reasons = pd.Series([[] for _ in range(total)], index=df.index, dtype="object")
    for name, (mask, message) in error_checks.items():
        mask = mask.fillna(False).astype(bool)
        report.add(CheckResult("listens", name, ERROR, int(mask.sum()), total, message, _sample(df, mask)))
        for idx in df.index[mask]:
            reasons.at[idx] = reasons.at[idx] + [name]

    bad = reasons.map(bool)
    quarantined = df.loc[bad].assign(reasons=reasons[bad].map(", ".join))
    report.quarantined = pd.concat([report.quarantined, quarantined], ignore_index=True)
    valid = df.loc[~bad].reset_index(drop=True)
    n = len(valid)

    country_bad = valid["country"].notna() & ~valid["country"].astype(str).str.fullmatch(r"[A-Z]{2}|ZZ")
    report.add(CheckResult("listens", "invalid_country_code", WARNING, int(country_bad.sum()), n,
                           "expected ISO-3166 alpha-2", _sample(valid, country_bad)))

    dupes = valid.duplicated(subset=LISTEN_KEY, keep="first")
    report.add(CheckResult("listens", "duplicate_listens", WARNING, int(dupes.sum()), n,
                           "exact duplicate plays; removed in transform", _sample(valid, dupes)))

    long_play = valid["ms_played"].fillna(0) > 4 * 3_600_000
    report.add(CheckResult("listens", "very_long_play", WARNING, int(long_play.sum()), n,
                           "single play over 4 hours", _sample(valid, long_play)))

    with_uri = valid.dropna(subset=["track_uri"])
    variants = with_uri.groupby("track_uri").agg(
        names=("track_name", "nunique"), artists=("artist_name", "nunique"), albums=("album_name", "nunique")
    )
    inconsistent = variants[(variants[["names", "artists", "albums"]] > 1).any(axis=1)]
    report.add(CheckResult(
        "listens", "inconsistent_track_metadata", WARNING, len(inconsistent), len(variants),
        "track URIs seen with more than one name/artist/album; harmonised in transform",
        [{"track_uri": u} for u in inconsistent.index[:3]],
    ))

    no_uri = valid["track_uri"].isna()
    report.add(CheckResult("listens", "missing_track_uri", INFO, int(no_uri.sum()), n,
                           "plays matched to songs by name instead of URI"))
    return valid, report


def validate_dataset(ds: Dataset, report: ValidationReport | None = None) -> tuple[Dataset, ValidationReport]:
    """Check the derived tables. Out-of-range values are nulled or dropped, not loaded."""
    report = report or ValidationReport()

    feats = ds.audio_features
    if not feats.empty:
        unit = [c for c in FEATURE_COLUMNS if c != "tempo"]
        out_of_range = (feats[unit].lt(0) | feats[unit].gt(1)).any(axis=1) | feats["tempo"].lt(0)
        report.add(CheckResult("audio_features", "feature_out_of_range", ERROR, int(out_of_range.sum()),
                               len(feats), "dropped", _sample(feats, out_of_range)))
        ds.audio_features = feats.loc[~out_of_range].reset_index(drop=True)

    songs = ds.songs
    pop_bad = songs["popularity"].notna() & ~songs["popularity"].between(0, 100)
    dur_bad = songs["duration_ms"].notna() & (songs["duration_ms"] < 0)
    report.add(CheckResult("songs", "popularity_out_of_range", WARNING, int(pop_bad.sum()), len(songs),
                           "set to NULL", _sample(songs, pop_bad)))
    report.add(CheckResult("songs", "negative_duration", WARNING, int(dur_bad.sum()), len(songs),
                           "set to NULL", _sample(songs, dur_bad)))
    songs.loc[pop_bad, "popularity"] = pd.NA
    songs.loc[dur_bad, "duration_ms"] = pd.NA

    dup_uri = songs["track_uri"].notna() & songs["track_uri"].duplicated(keep=False)
    report.add(CheckResult("songs", "duplicate_track_uri", ERROR, int(dup_uri.sum()), len(songs),
                           "songs must be unique per URI", _sample(songs, dup_uri)))

    orphan_artist = ~songs["artist_name"].isin(set(ds.artists["artist_name"]))
    report.add(CheckResult("songs", "song_without_artist", ERROR, int(orphan_artist.sum()), len(songs),
                           "referential integrity", _sample(songs, orphan_artist)))

    no_meta = songs["duration_ms"].isna()
    report.add(CheckResult("songs", "missing_catalogue_metadata", INFO, int(no_meta.sum()), len(songs),
                           "no duration/popularity; run with --enrich or --metadata"))

    no_genre = ~ds.artists["artist_name"].isin(set(ds.artist_genres["artist_name"]))
    report.add(CheckResult("artists", "artist_without_genre", INFO, int(no_genre.sum()), len(ds.artists)))
    return ds, report
