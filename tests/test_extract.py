from __future__ import annotations

import json

import pytest

from src.extract import spotify_api
from src.extract.sample_data import generate_sample
from src.extract.spotify_api import SpotifyAPIError, SpotifyClient, build_metadata, recently_played_to_records
from src.extract.streaming_history import (
    RAW_COLUMNS,
    detect_format,
    extract_streaming_history,
    records_to_frame,
)
from src.utils.config import SpotifyConfig


def test_detect_format():
    assert detect_format([{"ts": "x", "ms_played": 1}]) == "extended"
    assert detect_format([{"endTime": "x", "msPlayed": 1}]) == "basic"
    assert detect_format([{"foo": 1}]) == "unknown"
    assert detect_format([]) == "unknown"


def test_extended_records_are_mapped():
    df = records_to_frame([{
        "ts": "2025-01-01T10:00:00Z", "ms_played": 1000, "platform": "iOS",
        "conn_country": "US", "master_metadata_track_name": "T",
        "master_metadata_album_artist_name": "A", "master_metadata_album_album_name": "AL",
        "spotify_track_uri": "spotify:track:x", "skipped": True, "unused_field": 1,
    }], "f.json")
    assert list(df.columns) == RAW_COLUMNS
    row = df.iloc[0]
    assert (row.track_name, row.artist_name, row.album_name, row.country) == ("T", "A", "AL", "US")
    assert row.source_file == "f.json"


def test_basic_records_get_utc_marker():
    df = records_to_frame([{"endTime": "2025-01-01 10:00", "artistName": "A",
                            "trackName": "T", "msPlayed": 5}], "b.json")
    assert df.iloc[0].played_at == "2025-01-01 10:00Z"
    assert df.iloc[0].track_uri is None


def test_extract_reads_folder_and_skips_bad_files(tmp_path):
    (tmp_path / "Streaming_History_Audio_2025.json").write_text(json.dumps(
        [{"ts": "2025-01-01T00:00:00Z", "ms_played": 1}]))
    (tmp_path / "StreamingHistory_music_0.json").write_text("{not json")
    (tmp_path / "unrelated.json").write_text("[]")
    df = extract_streaming_history(tmp_path)
    assert len(df) == 1


def test_generate_sample_is_deterministic(tmp_path):
    a = generate_sample(tmp_path / "a", n_plays=200, seed=7)
    b = generate_sample(tmp_path / "b", n_plays=200, seed=7)
    assert a["history_0"].read_text() == b["history_0"].read_text()
    meta = json.loads(a["metadata"].read_text())
    assert {"tracks", "artists", "audio_features"} <= meta.keys()


def test_recently_played_mapping():
    items = [{"played_at": "2025-01-01T00:00:00Z", "track": {
        "name": "T", "uri": "spotify:track:abc", "duration_ms": 1000,
        "artists": [{"name": "A"}], "album": {"name": "AL"}}}]
    rec = recently_played_to_records(items)[0]
    assert rec["master_metadata_track_name"] == "T"
    assert rec["ms_played"] == 1000


def test_build_metadata_flattens_payloads():
    meta = build_metadata(
        tracks=[{"uri": "u", "name": "T", "artists": [{"id": "a1", "name": "A"}],
                 "album": {"id": "al1", "name": "AL", "release_date": "2020"},
                 "duration_ms": 1, "explicit": False, "popularity": 5}],
        artists=[{"id": "a1", "name": "A", "genres": ["pop"]}],
        audio_features=[{"uri": "u", "energy": 0.5}],
    )
    assert meta["tracks"][0]["spotify_album_id"] == "al1"
    assert meta["artists"][0]["genres"] == ["pop"]
    assert meta["audio_features"][0]["energy"] == 0.5


# --- API client with a fake HTTP session ----------------------------------

class FakeResponse:
    def __init__(self, status, body=None, headers=None):
        self.status_code = status
        self._body = body or {}
        self.headers = headers or {}
        self.text = json.dumps(self._body)

    def json(self):
        return self._body


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.gets = []

    def post(self, *args, **kwargs):
        return FakeResponse(200, {"access_token": "tok", "expires_in": 3600})

    def get(self, url, params=None, headers=None, timeout=None):
        self.gets.append((url, params))
        return self.responses.pop(0)


CONFIG = SpotifyConfig(client_id="id", client_secret="secret", redirect_uri="", refresh_token="")


def test_client_requires_credentials():
    with pytest.raises(SpotifyAPIError):
        SpotifyClient(SpotifyConfig(client_id="", client_secret="", redirect_uri="", refresh_token=""))


def test_get_tracks_batches_by_50():
    ids = [f"{i:022d}" for i in range(120)]
    session = FakeSession([FakeResponse(200, {"tracks": [{"id": "x"}] * 50})] * 3)
    tracks = SpotifyClient(CONFIG, session=session).get_tracks(ids)
    assert len(session.gets) == 3
    assert len(tracks) == 150


def test_retries_on_429(monkeypatch):
    monkeypatch.setattr(spotify_api.time, "sleep", lambda s: None)
    session = FakeSession([FakeResponse(429, headers={"Retry-After": "0"}),
                           FakeResponse(200, {"artists": [{"id": "a"}]})])
    assert SpotifyClient(CONFIG, session=session).get_artists(["a"]) == [{"id": "a"}]


def test_audio_features_403_is_skipped():
    session = FakeSession([FakeResponse(403, {"error": "forbidden"})])
    assert SpotifyClient(CONFIG, session=session).get_audio_features(["a"]) == []


def test_user_endpoint_needs_refresh_token():
    with pytest.raises(SpotifyAPIError, match="REFRESH_TOKEN"):
        SpotifyClient(CONFIG, session=FakeSession([])).get_recently_played()


def test_authorize_url_and_exchange():
    cfg = SpotifyConfig(client_id="id", client_secret="s", redirect_uri="http://127.0.0.1:8888/cb",
                        refresh_token="")
    url = spotify_api.authorize_url(cfg)
    assert "client_id=id" in url and "user-read-recently-played" in url

    class Session(FakeSession):
        def post(self, *a, **k):
            return FakeResponse(200, {"refresh_token": "r1"})

    assert spotify_api.exchange_code(cfg, "code", session=Session([])) == "r1"
