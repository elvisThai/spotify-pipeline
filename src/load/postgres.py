"""Load a validated :class:`Dataset` into PostgreSQL.

DataFrames are COPYed into temporary staging tables, then the set-based SQL in
``sql/dml/load_from_staging.sql`` upserts them into the core schema, all in a
single transaction so a failed run leaves the database untouched.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterable
from datetime import date, datetime
from typing import Any

import pandas as pd
import psycopg
from psycopg.types.json import Jsonb

from ..transform.clean import FEATURE_COLUMNS, Dataset
from ..utils.config import SQL_DIR, PostgresConfig
from ..validate.checks import CheckResult

log = logging.getLogger(__name__)

_NAME_RE = re.compile(r"^--\s*name:\s*(\w+)\s*$", re.M)

STAGING_COLUMNS: dict[str, tuple[str, list[str]]] = {
    "artists": ("stg_artists", ["artist_name", "spotify_artist_id"]),
    "artist_genres": ("stg_artist_genres", ["artist_name", "genre_name"]),
    "albums": ("stg_albums", ["album_name", "artist_name", "spotify_album_id", "release_date"]),
    "songs": ("stg_songs", ["song_key", "track_uri", "spotify_track_id", "track_name", "artist_name",
                            "album_name", "duration_ms", "explicit", "popularity"]),
    "audio_features": ("stg_audio_features", ["track_uri", *FEATURE_COLUMNS]),
    "listens": ("stg_listens", ["song_key", "played_at", "ms_played", "platform", "country",
                                "skipped", "source_file"]),
}


def connect(config: PostgresConfig | None = None) -> psycopg.Connection:
    return psycopg.connect((config or PostgresConfig()).conninfo())


def read_sql(relative: str) -> str:
    return (SQL_DIR / relative).read_text(encoding="utf-8")


def split_named_statements(sql: str) -> list[tuple[str, str]]:
    """Split a file of ``-- name: x`` blocks into ``[(name, statement), ...]``."""
    parts = _NAME_RE.split(sql)
    return [(parts[i], parts[i + 1].strip()) for i in range(1, len(parts) - 1, 2) if parts[i + 1].strip()]


def init_db(conn: psycopg.Connection, with_views: bool = True) -> None:
    with conn.cursor() as cur:
        cur.execute(read_sql("ddl/schema.sql"))
        if with_views:
            cur.execute(read_sql("analysis/views.sql"))
    conn.commit()
    log.info("Schema%s applied", " and views" if with_views else "")


def _py(value: Any) -> Any:
    if value is None or value is pd.NA or value is pd.NaT:
        return None
    if isinstance(value, float) and value != value:
        return None
    if isinstance(value, pd.Timestamp):
        return value.to_pydatetime()
    if hasattr(value, "item") and not isinstance(value, (str, bytes, date, datetime)):
        return value.item()  # numpy scalar
    return value


def _rows(df: pd.DataFrame, columns: list[str]) -> Iterable[tuple]:
    for row in df[columns].itertuples(index=False, name=None):
        yield tuple(_py(v) for v in row)


def copy_frame(cur: psycopg.Cursor, table: str, columns: list[str], df: pd.DataFrame) -> int:
    if df.empty:
        return 0
    with cur.copy(f"COPY {table} ({', '.join(columns)}) FROM STDIN") as copy:
        for row in _rows(df, columns):
            copy.write_row(row)
    return len(df)


def load_dataset(conn: psycopg.Connection, ds: Dataset) -> dict[str, int]:
    """Stage and upsert everything. Caller owns the transaction (commit/rollback)."""
    counts: dict[str, int] = {}
    tables = ds.tables()
    with conn.cursor() as cur:
        cur.execute(read_sql("dml/staging.sql"))
        for key, (table, columns) in STAGING_COLUMNS.items():
            counts[f"staged_{key}"] = copy_frame(cur, table, columns, tables[key])
        for name, statement in split_named_statements(read_sql("dml/load_from_staging.sql")):
            cur.execute(statement)
            if name == "unresolved_listens":
                counts[name] = cur.fetchone()[0]
            else:
                counts[name] = max(cur.rowcount, 0)
            log.debug("%s: %s rows", name, counts[name])
    if counts.get("unresolved_listens"):
        log.warning("%d staged plays could not be matched to a song", counts["unresolved_listens"])
    return counts


# --- run audit ------------------------------------------------------------

def start_run(conn: psycopg.Connection, source: str) -> int:
    with conn.cursor() as cur:
        cur.execute("INSERT INTO etl_runs (source) VALUES (%s) RETURNING run_id", (source,))
        run_id = cur.fetchone()[0]
    conn.commit()
    return run_id


def finish_run(
    conn: psycopg.Connection,
    run_id: int,
    status: str,
    rows_extracted: int | None = None,
    rows_quarantined: int | None = None,
    rows_loaded: int | None = None,
    details: dict | None = None,
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE etl_runs
            SET finished_at = NOW(), status = %s, rows_extracted = %s,
                rows_quarantined = %s, rows_loaded = %s, details = %s
            WHERE run_id = %s
            """,
            (status, rows_extracted, rows_quarantined, rows_loaded,
             Jsonb(json.loads(json.dumps(details or {}, default=str))), run_id),
        )
    conn.commit()


def record_quality_results(conn: psycopg.Connection, run_id: int, results: list[CheckResult]) -> None:
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO data_quality_results
                (run_id, table_name, check_name, severity, failed_rows, total_rows, message, sample)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            [
                (run_id, r.table_name, r.check_name, r.severity, r.failed_rows, r.total_rows,
                 r.message, Jsonb(r.sample) if r.sample else None)
                for r in results
            ],
        )
