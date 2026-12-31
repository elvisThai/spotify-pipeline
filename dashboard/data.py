"""Read the warehouse. Everything the dashboard shows comes from the reporting views and audit tables."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from src.load.postgres import connect

PLAYS_SQL = """
    SELECT played_at, ms_played, skipped, song_id, track_name, artist_name,
           duration_ms, spotify_track_uri AS track_uri
    FROM vw_listening_fact
    ORDER BY played_at
"""
CHECKS_SQL = """
    SELECT table_name, check_name, severity, failed_rows, total_rows, message
    FROM vw_data_quality_latest
"""
RUNS_SQL = """
    SELECT run_id, started_at, status, rows_extracted, rows_quarantined, rows_loaded, details
    FROM etl_runs
    WHERE status <> 'running'
    ORDER BY run_id DESC
    LIMIT 20
"""


def query(sql: str) -> pd.DataFrame:
    with connect() as conn, conn.cursor() as cur:
        cur.execute(sql)
        return pd.DataFrame(cur.fetchall(), columns=[c.name for c in cur.description])


def runs() -> pd.DataFrame:
    return query(RUNS_SQL)


@st.cache_data(show_spinner=False)
def plays(run_id: int, timezone: str) -> pd.DataFrame:
    """Every play, in the viewer's timezone. Cached until a new run id appears."""
    return prepare(query(PLAYS_SQL), timezone)


@st.cache_data(show_spinner=False)
def checks(run_id: int) -> pd.DataFrame:
    return query(CHECKS_SQL)


def prepare(df: pd.DataFrame, timezone: str) -> pd.DataFrame:
    ended = pd.to_datetime(df["played_at"], utc=True).dt.tz_convert(timezone)
    return df.assign(
        played_at=ended,
        started_at=ended - pd.to_timedelta(df["ms_played"].astype("int64"), unit="ms"),
        # Naive local values: what the clock on the wall said.
        day=ended.dt.tz_localize(None).dt.normalize(),
        hour=ended.dt.hour,
        hours_played=df["ms_played"].astype("float") / 3_600_000,
        skipped=df["skipped"].astype("boolean"),
        duration_ms=pd.to_numeric(df["duration_ms"]).astype("Int64"),
    )
