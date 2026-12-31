from __future__ import annotations

from pathlib import Path

import pandas as pd
import psycopg
import pytest
from streamlit.testing.v1 import AppTest

from dashboard import data, metrics
from dashboard.ui import clock, duration, tracklist
from src.extract.sample_data import generate_sample
from src.pipeline import RunOptions, run

APP = str(Path(__file__).parents[1] / "streamlit_app.py")
PAGES = ["overview", "artists", "mixtape", "quality"]


def make_plays(*rows: tuple, **overrides) -> pd.DataFrame:
    """Plays from (played_at, ms_played, song_id, skipped) tuples; the artist is A<song_id>."""
    df = pd.DataFrame(rows, columns=["played_at", "ms_played", "song_id", "skipped"])
    df = df.assign(track_name=df["song_id"].map("T{}".format), artist_name=df["song_id"].map("A{}".format),
                   duration_ms=200_000, track_uri=df["song_id"].map("spotify:track:{}".format), **overrides)
    return data.prepare(df, "UTC")


@pytest.fixture(scope="module")
def sample(tmp_path_factory):
    """The sample export after a dry run, shaped like the warehouse queries return it."""
    tmp = tmp_path_factory.mktemp("sample")
    generate_sample(tmp / "raw", n_plays=1500, seed=5)
    result = run(RunOptions(input_path=tmp / "raw", processed_dir=tmp / "p", interim_dir=tmp / "i",
                            dry_run=True))
    ds = result.dataset
    plays = ds.listens.merge(ds.songs[["song_key", "duration_ms"]], on="song_key")
    plays["song_id"] = plays["song_key"].astype("category").cat.codes
    runs = pd.DataFrame([{
        "run_id": 1, "started_at": pd.Timestamp("2026-01-01", tz="UTC"), "status": "succeeded",
        "rows_extracted": result.stats.raw_rows, "rows_quarantined": result.report.error_rows,
        "rows_loaded": len(ds.listens), "details": {"transform": result.stats.as_dict()},
    }])
    checks = pd.DataFrame([vars(r) for r in result.report.results]).drop(columns="sample")
    return {"plays": plays.sort_values("played_at"), "runs": runs, "checks": checks}


# --- metrics --------------------------------------------------------------

def test_prepare_uses_the_viewers_timezone():
    df = pd.DataFrame({"played_at": ["2025-01-01T02:30:00Z"], "ms_played": [60_000], "skipped": [None],
                       "duration_ms": [None]})
    row = data.prepare(df, "America/New_York").iloc[0]
    assert (row["hour"], row["day"]) == (21, pd.Timestamp("2024-12-31"))
    assert row["played_at"] - row["started_at"] == pd.Timedelta(minutes=1)


def test_periods_and_filter():
    plays = make_plays(("2024-05-01T10:00Z", 1, 1, False), ("2025-01-01T10:00Z", 1, 1, False),
                       ("2025-12-01T10:00Z", 1, 1, False))
    assert metrics.periods(plays) == ["All time", "2025", "2024", "Last 90 days"]
    assert [len(metrics.in_period(plays, p)) for p in metrics.periods(plays)] == [3, 2, 1, 1]


def test_longest_streak():
    days = pd.Series(pd.to_datetime(["2025-01-01", "2025-01-02", "2025-01-02", "2025-01-03", "2025-01-09"]))
    assert metrics.longest_streak(days) == 3


@pytest.mark.parametrize(("end", "unit"), [("2025-02-01", "week"), ("2026-01-01", "month"),
                                           ("2029-01-01", "quarter"), ("2033-01-01", "year")])
def test_record_grid_is_complete(end, unit):
    plays = make_plays(("2025-01-01T10:00Z", 60_000, 1, False), (f"{end}T23:00Z", 120_000, 1, False))
    assert metrics.ring_unit(plays) == unit
    grid = metrics.record_grid(plays)
    assert len(grid) == 24 * (grid["index"].max() + 1)
    assert grid["minutes"].sum() == pytest.approx(3)
    assert metrics.record_table(grid).shape == (grid["index"].max() + 1, 25)


def test_sessions_split_on_silence_not_on_long_tracks():
    plays = make_plays(
        ("2025-01-01T10:00Z", 60_000, 1, False),
        ("2025-01-01T10:45Z", 44 * 60_000, 2, False),  # long track that started a minute later
        ("2025-01-01T11:20Z", 60_000, 3, False),       # 34 minutes of silence before it
    )
    assert metrics.with_sessions(plays)["session"].tolist() == [0, 0, 1]
    assert len(metrics.longest_sessions(plays)[0]) == 2


def test_artists_for_half():
    assert metrics.artists_for_half(pd.DataFrame({"hours": [50, 30, 20]})) == 1
    assert metrics.artists_for_half(pd.DataFrame({"hours": [40, 30, 30]})) == 2


def test_track_length_falls_back_to_longest_play():
    plays = make_plays(("2025-01-01T10:00Z", 90_000, 1, False), ("2025-01-02T10:00Z", 150_000, 1, False))
    plays["duration_ms"] = pd.array([pd.NA, pd.NA], dtype="Int64")
    assert metrics.track_table(plays)["length_ms"].tolist() == [150_000]


def test_mixtape_fits_and_sides_do_not_overlap(sample):
    a, b = metrics.mixtape(data.prepare(sample["plays"], "UTC"), side_minutes=30)
    for side in (a, b):
        assert 0 < side.length_ms <= 30 * 60_000
        assert side.tracks["artist_name"].value_counts().max() <= 2
    assert not set(a.tracks.index) & set(b.tracks.index)
    text = tracklist({"A": a, "B": b})
    assert text.count("spotify:track:") == len(a.tracks) + len(b.tracks)


def test_mixtape_with_almost_no_history():
    a, b = metrics.mixtape(make_plays(("2025-01-01T10:00Z", 200_000, 1, False)))
    assert b.tracks.empty and b.length_ms == 0
    assert "Side B" in tracklist({"A": a, "B": b})


def test_ledger_adds_up(sample):
    rows = metrics.ledger(sample["runs"].iloc[0])
    assert rows["clean"] == len(sample["plays"])


def test_formatting():
    assert clock(185_400) == "3:05"
    assert (duration(0.5), duration(2.999)) == ("30 min", "3 h 00 min")


# --- pages ----------------------------------------------------------------

@pytest.fixture
def app(sample, monkeypatch):
    """The app with its three warehouse queries answered from memory. Override entries to change a table."""
    tables = {data.PLAYS_SQL: sample["plays"], data.RUNS_SQL: sample["runs"],
              data.CHECKS_SQL: sample["checks"]}
    data.plays.clear()
    data.checks.clear()
    monkeypatch.setattr(data, "query", lambda sql: tables[sql].copy())
    return AppTest.from_file(APP, default_timeout=20), tables


def open_page(at: AppTest, page: str) -> AppTest:
    at.run()
    if page != "overview":
        at.switch_page(f"dashboard/pages/{page}.py").run()
    assert not at.exception, at.exception
    return at


@pytest.mark.parametrize("page", PAGES)
def test_pages_render(app, page):
    at, _ = app
    assert open_page(at, page).title[0].value


@pytest.mark.parametrize("page", PAGES)
def test_pages_render_without_optional_fields(app, page):
    """The short export format has no URIs, durations or skip flags."""
    at, tables = app
    tables[data.PLAYS_SQL] = tables[data.PLAYS_SQL].assign(track_uri=None, duration_ms=None, skipped=None)
    open_page(at, page)


def test_a_single_play_is_enough(app):
    at, tables = app
    tables[data.PLAYS_SQL] = tables[data.PLAYS_SQL].head(1)
    for page in ("overview", "artists", "mixtape"):
        open_page(at, page)


def test_period_survives_a_page_without_the_filter(app):
    at, _ = app
    at.run()
    at.session_state["period"] = "2024"
    at.run()
    at.switch_page("dashboard/pages/quality.py").run()
    at.switch_page("dashboard/pages/artists.py").run()
    assert at.session_state["period"] == "2024"
    assert at.session_state["plays"]["day"].dt.year.unique().tolist() == [2024]


def test_failed_run_shows_the_reason(app):
    at, tables = app
    failed = tables[data.RUNS_SQL].copy()
    failed["status"] = "failed"
    failed["details"] = [{**failed["details"].iloc[0], "error": "Quarantine rate 9.00% exceeds the limit"}]
    tables[data.RUNS_SQL] = failed
    assert "Quarantine rate" in open_page(at, "quality").error[0].value


def test_empty_database_explains_what_to_run(app):
    at, tables = app
    tables[data.RUNS_SQL] = tables[data.RUNS_SQL].head(0)
    assert "pipeline run" in open_page(at, "overview").code[0].value


@pytest.mark.parametrize(("error", "title"), [
    (psycopg.OperationalError, "Can't reach PostgreSQL"),
    (psycopg.errors.UndefinedTable, "No listening history yet"),
])
def test_database_problems_are_explained(monkeypatch, error, title):
    def fail(sql):
        raise error("boom")

    monkeypatch.setattr(data, "query", fail)
    at = AppTest.from_file(APP, default_timeout=20).run()
    assert not at.exception
    assert at.title[0].value == title
