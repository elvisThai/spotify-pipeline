from __future__ import annotations

import pandas as pd
import pytest

from src.extract.streaming_history import RAW_COLUMNS

URI_A = "spotify:track:" + "A" * 22
URI_B = "spotify:track:" + "B" * 22


def raw_row(**overrides) -> dict:
    row = {
        "played_at": "2025-03-01T12:00:00Z",
        "track_name": "Song A",
        "artist_name": "Artist One",
        "album_name": "Album X",
        "track_uri": URI_A,
        "ms_played": 200_000,
        "platform": "Android OS 13 API 33 (Google, Pixel 7)",
        "country": "us",
        "skipped": False,
        "episode_name": None,
        "source_file": "test.json",
    }
    row.update(overrides)
    return row


@pytest.fixture
def make_raw():
    def _make(*rows: dict) -> pd.DataFrame:
        return pd.DataFrame([raw_row(**r) for r in rows], columns=RAW_COLUMNS)

    return _make
