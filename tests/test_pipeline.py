from __future__ import annotations

import json

import pytest

from src.extract.sample_data import generate_sample
from src.pipeline import PipelineError, RunOptions, run


def _opts(tmp_path, **kw):
    return RunOptions(input_path=tmp_path / "raw", processed_dir=tmp_path / "processed",
                      interim_dir=tmp_path / "interim", dry_run=True, **kw)


def test_dry_run_end_to_end(tmp_path):
    generate_sample(tmp_path / "raw", n_plays=600, seed=1)
    result = run(_opts(tmp_path))
    ds = result.dataset
    assert len(ds.listens) > 500
    assert not result.report.quarantined.empty
    assert ds.listens["played_at"].max().year < 2099
    assert set(ds.listens["song_key"]) <= set(ds.songs["song_key"])
    assert (tmp_path / "processed" / "listens.csv").exists()
    report = json.loads(next((tmp_path / "interim").glob("dq_report_*.json")).read_text())
    assert report["quarantined_rows"] == len(result.report.quarantined)
    assert next((tmp_path / "interim").glob("quarantine_*.csv"))


def test_error_rate_threshold(tmp_path):
    generate_sample(tmp_path / "raw", n_plays=600, seed=1)
    with pytest.raises(PipelineError):
        run(_opts(tmp_path, max_error_rate=0.001))


def test_no_input_raises(tmp_path):
    (tmp_path / "raw").mkdir()
    with pytest.raises(PipelineError):
        run(_opts(tmp_path))
