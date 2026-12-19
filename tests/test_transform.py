from __future__ import annotations

from datetime import date

import pandas as pd

from src.transform.clean import (
    TransformStats,
    _parse_release,
    build_dataset,
    canonical_names,
    clean_listens,
    empty_metadata,
    normalise_platform,
    song_keys,
)
from src.utils.text import clean_text, match_key

from .conftest import URI_A, URI_B


def test_clean_text_and_match_key():
    assert clean_text("  Beyonce\t ") == "Beyonce"
    assert clean_text("   ") is None
    assert clean_text(float("nan")) is None
    assert match_key("Beyoncé") == match_key("BEYONCE ")


def test_normalise_platform():
    assert normalise_platform("Android OS 13 API 33 (Google, Pixel 7)") == "android"
    assert normalise_platform("iOS 17.1.2 (iPhone15,2)") == "ios"
    assert normalise_platform("web_player windows 10;chrome") == "web"
    assert normalise_platform("OS X 14.1.1 [arm 2]") == "macos"
    assert normalise_platform("Partner sonos_speaker") == "device"
    assert normalise_platform("toaster") == "other"
    assert normalise_platform(None) is None


def test_canonical_names_prefers_metadata_then_frequency():
    names = pd.Series(["The Band", "The Band", "THE BAND", "the band"])
    assert set(canonical_names(names).values()) == {"The Band"}
    assert canonical_names(names, preferred=pd.Series(["the band"]))["THE BAND"] == "the band"


def test_clean_listens_types_and_drops(make_raw):
    raw = make_raw(
        {},
        {"artist_name": "  ARTIST ONE "},
        {"track_name": None, "artist_name": None, "track_uri": None, "episode_name": "Ep 1"},
        {"ms_played": "oops", "skipped": "true", "played_at": "not a date"},
    )
    stats = TransformStats()
    df = clean_listens(raw, stats=stats)
    assert stats.non_music_dropped == 1
    assert len(df) == 3
    assert set(df["artist_name"]) == {"Artist One"}
    assert stats.artist_names_canonicalised == 1
    assert str(df["played_at"].dtype).startswith("datetime64") and df["played_at"].dt.tz is not None
    assert df["played_at"].isna().sum() == 1
    assert df["ms_played"].isna().sum() == 1
    assert bool(df["skipped"].iloc[2]) is True
    assert df["country"].iloc[0] == "US"
    assert df["platform"].iloc[0] == "android"


def test_build_dataset_dedupes_and_harmonises(make_raw):
    raw = make_raw(
        {},
        {},  # exact duplicate
        {"played_at": "2025-03-02T12:00:00Z", "track_name": "Song A - Remastered"},
        {"played_at": "2025-03-03T12:00:00Z", "track_name": "Song A"},
        {"played_at": "2025-03-04T12:00:00Z", "track_uri": URI_B, "track_name": "Song B"},
    )
    stats = TransformStats()
    ds = build_dataset(clean_listens(raw, stats=stats), stats=stats)
    assert stats.duplicates_dropped == 1
    assert stats.track_names_harmonised == 1
    assert len(ds.listens) == 4
    assert sorted(ds.songs["track_name"]) == ["Song A", "Song B"]
    assert ds.artists["artist_name"].tolist() == ["Artist One"]
    assert ds.albums[["album_name", "artist_name"]].values.tolist() == [["Album X", "Artist One"]]


def test_metadata_overrides_history_names(make_raw):
    meta = empty_metadata()
    meta["tracks"] = pd.DataFrame([{
        "track_uri": URI_A, "track_name": "Song A (Official)", "artist_name": "Artist One",
        "spotify_artist_id": "art1", "album_name": "Album X", "spotify_album_id": "alb1",
        "release_date": "2019-05", "release_date_precision": "month",
        "duration_ms": 210000, "explicit": True, "popularity": 50,
    }])
    meta["artists"] = pd.DataFrame([{"spotify_artist_id": "art1", "artist_name": "Artist One",
                                     "genres": ["Indie Pop", "folk"]}])
    meta["audio_features"] = pd.DataFrame([{"track_uri": URI_A, "danceability": 0.5, "energy": 0.4,
                                            "valence": 0.3, "acousticness": 0.2, "instrumentalness": 0.1,
                                            "liveness": 0.1, "speechiness": 0.05, "tempo": 120}])
    ds = build_dataset(clean_listens(make_raw({}), meta), meta)
    song = ds.songs.iloc[0]
    assert song.track_name == "Song A (Official)"
    assert song.duration_ms == 210000 and song.spotify_track_id == "A" * 22
    assert ds.albums.iloc[0].release_date == date(2019, 5, 1)
    assert ds.artists.iloc[0].spotify_artist_id == "art1"
    assert sorted(ds.genres["genre_name"]) == ["folk", "indie pop"]
    assert len(ds.audio_features) == 1


def test_song_keys_fall_back_to_names():
    df = pd.DataFrame({"track_uri": [URI_A, None], "track_name": ["a", "b"],
                       "artist_name": ["x", "y"], "album_name": ["z", None]})
    assert song_keys(df).tolist() == [URI_A, "name:b|y|"]


def test_parse_release_precisions():
    assert _parse_release("2020", "year") == date(2020, 1, 1)
    assert _parse_release("2020-07", None) == date(2020, 7, 1)
    assert _parse_release("2020-07-15", "day") == date(2020, 7, 15)
    assert _parse_release(None, None) is None
    assert _parse_release("garbage", None) is None
