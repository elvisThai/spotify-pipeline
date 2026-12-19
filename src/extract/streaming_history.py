"""Read Spotify account-data exports into one raw DataFrame.

Two export formats are supported:

* **Extended streaming history** (``Streaming_History_Audio_*.json`` /
  ``endsong_*.json``): one object per play with ``ts``, ``ms_played``,
  ``master_metadata_*`` fields, ``spotify_track_uri``, ``platform`` and so on.
* **Account data** (``StreamingHistory_music_*.json`` /
  ``StreamingHistory*.json``): the short format with ``endTime``,
  ``artistName``, ``trackName`` and ``msPlayed``.

Both are mapped onto the same raw column set (``RAW_COLUMNS``). No cleaning
happens here: that is the transform step's job.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable
from pathlib import Path

import pandas as pd

log = logging.getLogger(__name__)

RAW_COLUMNS = [
    "played_at",
    "track_name",
    "artist_name",
    "album_name",
    "track_uri",
    "ms_played",
    "platform",
    "country",
    "skipped",
    "episode_name",
    "source_file",
]

_EXTENDED_MAP = {
    "ts": "played_at",
    "master_metadata_track_name": "track_name",
    "master_metadata_album_artist_name": "artist_name",
    "master_metadata_album_album_name": "album_name",
    "spotify_track_uri": "track_uri",
    "ms_played": "ms_played",
    "platform": "platform",
    "conn_country": "country",
    "skipped": "skipped",
    "episode_name": "episode_name",
}

_BASIC_MAP = {
    "endTime": "played_at",
    "trackName": "track_name",
    "artistName": "artist_name",
    "msPlayed": "ms_played",
}


def detect_format(records: list[dict]) -> str:
    """Return ``"extended"``, ``"basic"`` or ``"unknown"`` for a list of records."""
    for rec in records[:50]:
        if not isinstance(rec, dict):
            continue
        if "ts" in rec and "ms_played" in rec:
            return "extended"
        if "endTime" in rec and "msPlayed" in rec:
            return "basic"
    return "unknown"


def records_to_frame(records: list[dict], source_file: str) -> pd.DataFrame:
    fmt = detect_format(records)
    if fmt == "unknown":
        log.warning("Skipping %s: unrecognised record format", source_file)
        return pd.DataFrame(columns=RAW_COLUMNS)
    mapping = _EXTENDED_MAP if fmt == "extended" else _BASIC_MAP
    df = pd.DataFrame.from_records(records)
    df = df.rename(columns=mapping)
    for col in RAW_COLUMNS:
        if col not in df.columns:
            df[col] = None
    df["source_file"] = source_file
    if fmt == "basic":
        # endTime is "YYYY-MM-DD HH:MM" in UTC with no zone marker.
        df["played_at"] = df["played_at"].astype("string") + "Z"
    return df[RAW_COLUMNS]


def find_history_files(path: Path) -> list[Path]:
    if path.is_file():
        return [path]
    patterns = ("Streaming_History_Audio*.json", "endsong*.json", "StreamingHistory*.json")
    files: set[Path] = set()
    for pattern in patterns:
        files.update(path.rglob(pattern))
    return sorted(files)


def read_history_files(files: Iterable[Path]) -> pd.DataFrame:
    frames = []
    for file in files:
        try:
            records = json.loads(Path(file).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            log.error("Could not read %s: %s", file, exc)
            continue
        if not isinstance(records, list):
            log.warning("Skipping %s: expected a JSON array", file)
            continue
        frame = records_to_frame(records, Path(file).name)
        log.info("Read %d records from %s", len(frame), Path(file).name)
        frames.append(frame)
    if not frames:
        return pd.DataFrame(columns=RAW_COLUMNS)
    return pd.concat(frames, ignore_index=True)


def extract_streaming_history(path: Path) -> pd.DataFrame:
    files = find_history_files(path)
    if not files:
        log.warning("No streaming-history files found under %s", path)
    return read_history_files(files)
