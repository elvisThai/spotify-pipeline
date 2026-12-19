"""Loads into a real PostgreSQL database.

Set TEST_POSTGRES_DB (and the usual POSTGRES_* variables) to a disposable
database to run these; they are skipped otherwise. The schema is dropped and
recreated for each test.
"""

from __future__ import annotations

import json
import os

import pytest

from src.extract.sample_data import generate_sample
from src.pipeline import PipelineError, RunOptions, run
from src.utils.config import PostgresConfig

psycopg = pytest.importorskip("psycopg")

TEST_DB = os.getenv("TEST_POSTGRES_DB")
pytestmark = pytest.mark.skipif(not TEST_DB, reason="TEST_POSTGRES_DB not set")


@pytest.fixture
def pg_config():
    base = PostgresConfig()
    cfg = PostgresConfig(host=base.host, port=base.port, dbname=TEST_DB, user=base.user,
                         password=base.password)
    with psycopg.connect(cfg.conninfo(), autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    return cfg


def _count(cfg, sql):
    with psycopg.connect(cfg.conninfo()) as conn:
        return conn.execute(sql).fetchone()[0]


def test_load_is_idempotent(tmp_path, pg_config):
    generate_sample(tmp_path / "raw", n_plays=800, seed=3)
    opts = RunOptions(input_path=tmp_path / "raw", processed_dir=tmp_path / "p",
                      interim_dir=tmp_path / "i", postgres=pg_config)
    first = run(opts)
    plays = _count(pg_config, "SELECT COUNT(*) FROM listening_history")
    assert plays == len(first.dataset.listens)
    assert first.load_counts["unresolved_listens"] == 0
    assert _count(pg_config, "SELECT COUNT(*) FROM audio_features") > 0
    assert _count(pg_config, "SELECT COUNT(*) FROM artist_genres") > 0

    second = run(opts)
    assert second.load_counts["insert_listening_history"] == 0
    assert second.load_counts["insert_songs"] == 0
    assert _count(pg_config, "SELECT COUNT(*) FROM listening_history") == plays
    assert _count(pg_config, "SELECT COUNT(*) FROM etl_runs WHERE status = 'succeeded'") == 2
    assert _count(pg_config, "SELECT COUNT(*) FROM data_quality_results WHERE run_id = 2") > 0
    assert _count(pg_config, "SELECT COUNT(*) FROM vw_listening_fact") == plays


def test_basic_export_without_uris_is_idempotent(tmp_path, pg_config):
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "StreamingHistory_music_0.json").write_text(json.dumps([
        {"endTime": "2025-01-01 10:00", "artistName": "A", "trackName": "T1", "msPlayed": 1000},
        {"endTime": "2025-01-01 10:05", "artistName": "A", "trackName": "T2", "msPlayed": 2000},
        {"endTime": "2025-01-01 10:09", "artistName": "a", "trackName": "T1", "msPlayed": 3000},
    ]))
    opts = RunOptions(input_path=raw, processed_dir=tmp_path / "p", interim_dir=tmp_path / "i",
                      postgres=pg_config)
    run(opts)
    run(opts)
    assert _count(pg_config, "SELECT COUNT(*) FROM songs") == 2
    assert _count(pg_config, "SELECT COUNT(*) FROM artists") == 1
    assert _count(pg_config, "SELECT COUNT(*) FROM listening_history") == 3


def test_failed_run_rolls_back(tmp_path, pg_config):
    generate_sample(tmp_path / "raw", n_plays=300, seed=4)
    opts = RunOptions(input_path=tmp_path / "raw", processed_dir=tmp_path / "p",
                      interim_dir=tmp_path / "i", postgres=pg_config, max_error_rate=0.0)
    with pytest.raises(PipelineError):
        run(opts)
    assert _count(pg_config, "SELECT COUNT(*) FROM listening_history") == 0
    assert _count(pg_config, "SELECT status FROM etl_runs") == "failed"
    assert _count(pg_config, "SELECT COUNT(*) FROM data_quality_results") > 0
