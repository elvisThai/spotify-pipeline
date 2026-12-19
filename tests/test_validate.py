from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd
import pytest

from src.transform.clean import build_dataset, clean_listens
from src.validate.checks import SchemaError, validate_dataset, validate_listens

from .conftest import URI_B

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _failed(report, name):
    return next(r for r in report.results if r.check_name == name).failed_rows


def test_error_rows_are_quarantined_with_reasons(make_raw):
    cleaned = clean_listens(make_raw(
        {},
        {"track_name": None, "played_at": "2025-03-02T00:00:00Z"},
        {"ms_played": -5, "played_at": "2025-03-03T00:00:00Z"},
        {"played_at": "2099-01-01T00:00:00Z"},
        {"played_at": "2005-01-01T00:00:00Z"},
        {"track_uri": "spotify:track:short", "played_at": "2025-03-04T00:00:00Z"},
        {"played_at": None, "artist_name": None},
    ))
    valid, report = validate_listens(cleaned, now=NOW)
    assert len(valid) == 1
    assert len(report.quarantined) == 6
    for name in ("null_track_name", "negative_ms_played", "future_played_at",
                 "played_before_spotify", "invalid_track_uri", "null_played_at", "null_artist_name"):
        assert _failed(report, name) == 1, name
    multi = report.quarantined.loc[report.quarantined["played_at"].isna(), "reasons"].iloc[0]
    assert "null_played_at" in multi and "null_artist_name" in multi


def test_warnings_do_not_drop_rows(make_raw):
    cleaned = clean_listens(make_raw(
        {}, {},  # duplicate
        {"country": "USA", "played_at": "2025-03-02T00:00:00Z"},
        {"ms_played": 5 * 3_600_000, "played_at": "2025-03-03T00:00:00Z"},
        {"track_name": "Other title", "played_at": "2025-03-04T00:00:00Z"},
        {"track_uri": None, "track_name": "No URI", "played_at": "2025-03-05T00:00:00Z"},
    ))
    valid, report = validate_listens(cleaned, now=NOW)
    assert len(valid) == 6
    assert _failed(report, "duplicate_listens") == 1
    assert _failed(report, "invalid_country_code") == 1
    assert _failed(report, "very_long_play") == 1
    assert _failed(report, "inconsistent_track_metadata") == 1
    assert _failed(report, "missing_track_uri") == 1
    assert report.failures("error") == []


def test_missing_columns_raise():
    with pytest.raises(SchemaError):
        validate_listens(pd.DataFrame({"played_at": []}))


def test_dataset_checks_clean_bad_values(make_raw):
    ds = build_dataset(clean_listens(make_raw({}, {"track_uri": URI_B, "track_name": "B",
                                                   "played_at": "2025-03-02T00:00:00Z"})))
    ds.songs["popularity"] = pd.array([150, 10], dtype="Int64")
    ds.songs["duration_ms"] = pd.array([-1, 1000], dtype="Int64")
    ds.audio_features = pd.DataFrame([
        {"track_uri": URI_B, "danceability": 1.5, "energy": 0.1, "valence": 0.1, "acousticness": 0.1,
         "instrumentalness": 0.1, "liveness": 0.1, "speechiness": 0.1, "tempo": 100},
    ])
    ds, report = validate_dataset(ds)
    assert ds.audio_features.empty
    assert ds.songs["popularity"].isna().sum() == 1
    assert ds.songs["duration_ms"].isna().sum() == 1
    assert _failed(report, "song_without_artist") == 0
    assert _failed(report, "duplicate_track_uri") == 0
