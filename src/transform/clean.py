"""Clean raw plays and build the dimension tables that are loaded into PostgreSQL.

The transform is split in two so validation can sit between them:

1. :func:`clean_listens` standardises types and text, drops non-music rows and
   fixes artist-name spelling variants.
2. :func:`build_dataset` (run on validated rows) harmonises track metadata,
   removes duplicate plays and derives artists, albums, songs, genres and audio
   features.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from ..utils.text import clean_text, match_key, track_id_from_uri

log = logging.getLogger(__name__)

LISTEN_COLUMNS = [
    "played_at", "track_uri", "track_name", "artist_name", "album_name",
    "ms_played", "platform", "country", "skipped", "source_file",
]
FEATURE_COLUMNS = [
    "danceability", "energy", "valence", "acousticness",
    "instrumentalness", "liveness", "speechiness", "tempo",
]
LISTEN_KEY = ["played_at", "track_uri", "track_name", "artist_name", "ms_played"]

_PLATFORM_RULES = [
    (re.compile(r"android", re.I), "android"),
    (re.compile(r"\bios\b|iphone|ipad", re.I), "ios"),
    (re.compile(r"web_player|web player", re.I), "web"),
    (re.compile(r"windows", re.I), "windows"),
    (re.compile(r"os x|macos|mac os", re.I), "macos"),
    (re.compile(r"linux", re.I), "linux"),
    (re.compile(r"partner|sonos|cast|tv|car|playstation|xbox|alexa|echo", re.I), "device"),
    (re.compile(r"spotify_api", re.I), "api"),
]


@dataclass
class TransformStats:
    raw_rows: int = 0
    non_music_dropped: int = 0
    artist_names_canonicalised: int = 0
    track_names_harmonised: int = 0
    duplicates_dropped: int = 0

    def as_dict(self) -> dict[str, int]:
        return dict(self.__dict__)


@dataclass
class Dataset:
    listens: pd.DataFrame
    artists: pd.DataFrame
    genres: pd.DataFrame
    artist_genres: pd.DataFrame
    albums: pd.DataFrame
    songs: pd.DataFrame
    audio_features: pd.DataFrame
    stats: TransformStats = field(default_factory=TransformStats)

    def tables(self) -> dict[str, pd.DataFrame]:
        return {
            "listens": self.listens, "artists": self.artists, "genres": self.genres,
            "artist_genres": self.artist_genres, "albums": self.albums,
            "songs": self.songs, "audio_features": self.audio_features,
        }


# --- metadata -------------------------------------------------------------

def empty_metadata() -> dict[str, pd.DataFrame]:
    return {
        "tracks": pd.DataFrame(columns=[
            "track_uri", "track_name", "artist_name", "spotify_artist_id", "album_name",
            "spotify_album_id", "release_date", "release_date_precision",
            "duration_ms", "explicit", "popularity",
        ]),
        "artists": pd.DataFrame(columns=["spotify_artist_id", "artist_name", "genres"]),
        "audio_features": pd.DataFrame(columns=["track_uri", *FEATURE_COLUMNS]),
    }


def load_metadata(paths: list[Path] | None) -> dict[str, pd.DataFrame]:
    """Read one or more metadata JSON files (see ``spotify_api.build_metadata``)."""
    meta = empty_metadata()
    for path in paths or []:
        body = json.loads(Path(path).read_text(encoding="utf-8"))
        for key in meta:
            if body.get(key):
                meta[key] = pd.concat([meta[key], pd.DataFrame(body[key])], ignore_index=True)
    for key, subset in (("tracks", "track_uri"), ("artists", "spotify_artist_id"),
                        ("audio_features", "track_uri")):
        meta[key] = meta[key].drop_duplicates(subset=subset, keep="last").reset_index(drop=True)
    for col in ("track_name", "artist_name", "album_name"):
        meta["tracks"][col] = meta["tracks"][col].map(clean_text)
    meta["artists"]["artist_name"] = meta["artists"]["artist_name"].map(clean_text)
    return meta


# --- step 1: clean --------------------------------------------------------

def normalise_platform(value: object) -> str | None:
    text = clean_text(value)
    if text is None:
        return None
    for pattern, label in _PLATFORM_RULES:
        if pattern.search(text):
            return label
    return "other"


def _to_bool(value: object) -> object:
    if value is None or (isinstance(value, float) and value != value):
        return pd.NA
    if isinstance(value, str):
        v = value.strip().lower()
        if v in {"true", "1", "yes", "t"}:
            return True
        if v in {"false", "0", "no", "f"}:
            return False
        return pd.NA
    return bool(value)


def canonical_names(names: pd.Series, preferred: pd.Series | None = None) -> dict[str, str]:
    """Map every spelling variant to one canonical spelling.

    Variants share a :func:`match_key` (case, accents and spacing ignored). A
    spelling from ``preferred`` (catalogue metadata) wins; otherwise the most
    frequent spelling, with properly-cased text beating ALL-CAPS on ties.
    """
    mapping: dict[str, str] = {}
    preferred_by_key = {}
    if preferred is not None:
        for name in preferred.dropna():
            preferred_by_key.setdefault(match_key(name), name)
    counts = names.dropna().value_counts()
    by_key: dict[str, list[tuple[str, int]]] = {}
    for name, n in counts.items():
        by_key.setdefault(match_key(name), []).append((name, int(n)))
    for key, variants in by_key.items():
        if key in preferred_by_key:
            best = preferred_by_key[key]
        else:
            best = max(variants, key=lambda v: (v[1], not v[0].isupper(), v[0]))[0]
        for name, _ in variants:
            mapping[name] = best
    return mapping


def clean_listens(
    raw: pd.DataFrame,
    metadata: dict[str, pd.DataFrame] | None = None,
    stats: TransformStats | None = None,
) -> pd.DataFrame:
    stats = stats if stats is not None else TransformStats()
    metadata = metadata or empty_metadata()
    df = raw.copy()
    stats.raw_rows = len(df)

    for col in ("track_name", "artist_name", "album_name", "track_uri", "episode_name", "source_file"):
        df[col] = df[col].map(clean_text).astype("object")

    # Podcasts, audiobooks and other non-music plays carry no track metadata.
    non_music = df["episode_name"].notna() | (
        df["track_name"].isna() & df["artist_name"].isna() & df["track_uri"].isna()
    )
    stats.non_music_dropped = int(non_music.sum())
    df = df.loc[~non_music].copy()

    df["played_at"] = pd.to_datetime(df["played_at"], utc=True, errors="coerce", format="mixed")
    df["ms_played"] = pd.to_numeric(df["ms_played"], errors="coerce").round().astype("Int64")
    df["skipped"] = df["skipped"].map(_to_bool).astype("boolean")
    df["platform"] = df["platform"].map(normalise_platform).astype("object")
    df["country"] = df["country"].map(clean_text).map(
        lambda c: c.upper() if isinstance(c, str) else None
    ).astype("object")

    mapping = canonical_names(
        pd.concat([df["artist_name"], metadata["tracks"]["artist_name"]], ignore_index=True),
        preferred=pd.concat(
            [metadata["artists"]["artist_name"], metadata["tracks"]["artist_name"]],
            ignore_index=True,
        ),
    )
    before = df["artist_name"].copy()
    df["artist_name"] = df["artist_name"].map(lambda n: mapping.get(n, n) if n else None)
    stats.artist_names_canonicalised = int((before.fillna("") != df["artist_name"].fillna("")).sum())

    return df[LISTEN_COLUMNS].reset_index(drop=True)


# --- step 2: build tables -------------------------------------------------

def _mode(series: pd.Series):
    s = series.dropna()
    return s.mode().iloc[0] if not s.empty else None


def _parse_release(date: object, precision: object) -> object:
    text = clean_text(date)
    if text is None:
        return None
    if precision == "year" or re.fullmatch(r"\d{4}", text):
        text = f"{text[:4]}-01-01"
    elif precision == "month" or re.fullmatch(r"\d{4}-\d{2}", text):
        text = f"{text[:7]}-01"
    ts = pd.to_datetime(text, errors="coerce")
    return None if pd.isna(ts) else ts.date()


def harmonise_tracks(listens: pd.DataFrame, meta_tracks: pd.DataFrame, stats: TransformStats) -> pd.DataFrame:
    """Give every play of the same track URI the same name, artist and album."""
    df = listens.copy()
    with_uri = df["track_uri"].notna()
    if not with_uri.any():
        return df
    hist = (
        df.loc[with_uri]
        .groupby("track_uri")
        .agg(h_track=("track_name", _mode), h_artist=("artist_name", _mode), h_album=("album_name", _mode))
    )
    meta = meta_tracks.set_index("track_uri")[["track_name", "artist_name", "album_name"]]
    canon = hist.join(meta, how="left")
    canon["track_name"] = canon["track_name"].fillna(canon["h_track"])
    canon["artist_name"] = canon["artist_name"].fillna(canon["h_artist"])
    canon["album_name"] = canon["album_name"].fillna(canon["h_album"])

    before = df.loc[with_uri, ["track_name", "artist_name", "album_name"]].fillna("")
    for col in ("track_name", "artist_name", "album_name"):
        df.loc[with_uri, col] = df.loc[with_uri, "track_uri"].map(canon[col])
    after = df.loc[with_uri, ["track_name", "artist_name", "album_name"]].fillna("")
    stats.track_names_harmonised = int((before != after).any(axis=1).sum())
    return df


def song_keys(df: pd.DataFrame) -> pd.Series:
    """Natural key linking plays to songs: the URI, else name|artist|album."""
    fallback = (
        "name:" + df["track_name"].fillna("").astype(str) + "|"
        + df["artist_name"].fillna("").astype(str) + "|" + df["album_name"].fillna("").astype(str)
    )
    return df["track_uri"].astype("object").where(df["track_uri"].notna(), fallback)


def build_dataset(
    listens: pd.DataFrame,
    metadata: dict[str, pd.DataFrame] | None = None,
    stats: TransformStats | None = None,
) -> Dataset:
    stats = stats if stats is not None else TransformStats()
    meta = metadata or empty_metadata()
    mt = meta["tracks"]

    listens = harmonise_tracks(listens, mt, stats)
    n = len(listens)
    listens = listens.drop_duplicates(subset=LISTEN_KEY, keep="first").reset_index(drop=True)
    stats.duplicates_dropped = n - len(listens)

    # Songs: one row per URI, or per (name, artist, album) when there is no URI.
    listens["song_key"] = song_keys(listens)
    songs = (
        listens.groupby("song_key", as_index=False)
        .agg(track_uri=("track_uri", "first"), track_name=("track_name", "first"),
             artist_name=("artist_name", "first"), album_name=("album_name", "first"))
    )
    songs["spotify_track_id"] = songs["track_uri"].map(track_id_from_uri)
    extra = mt[["track_uri", "spotify_album_id", "duration_ms", "explicit", "popularity"]]
    songs = songs.merge(extra, on="track_uri", how="left")
    songs["duration_ms"] = pd.to_numeric(songs["duration_ms"], errors="coerce").astype("Int64")
    songs["popularity"] = pd.to_numeric(songs["popularity"], errors="coerce").astype("Int64")
    songs["explicit"] = songs["explicit"].map(_to_bool).astype("boolean")

    # Albums, keyed by (album name, artist) since names are not unique on their own.
    albums = songs.loc[songs["album_name"].notna(), ["album_name", "artist_name", "track_uri"]]
    album_meta = mt.dropna(subset=["track_uri"]).assign(
        release_date=lambda d: [
            _parse_release(x, p) for x, p in zip(d["release_date"], d["release_date_precision"], strict=False)
        ]
    )[["track_uri", "spotify_album_id", "release_date"]]
    albums = (
        albums.merge(album_meta, on="track_uri", how="left")
        .groupby(["album_name", "artist_name"], as_index=False)
        .agg(spotify_album_id=("spotify_album_id", _mode), release_date=("release_date", _mode))
    )
    # A Spotify album id must map to a single (name, artist) pair.
    albums.loc[albums["spotify_album_id"].duplicated(keep="first")
               & albums["spotify_album_id"].notna(), "spotify_album_id"] = None

    # Artists and genres.
    artist_meta = meta["artists"]
    id_by_key: dict[str, str] = {}
    for name, aid in zip(mt["artist_name"], mt["spotify_artist_id"], strict=False):
        if name and isinstance(aid, str):
            id_by_key.setdefault(match_key(name), aid)
    for name, aid in zip(artist_meta["artist_name"], artist_meta["spotify_artist_id"], strict=False):
        if name and isinstance(aid, str):
            id_by_key[match_key(name)] = aid
    artists = pd.DataFrame({"artist_name": sorted(set(songs["artist_name"].dropna()))})
    artists["spotify_artist_id"] = artists["artist_name"].map(lambda n: id_by_key.get(match_key(n)))
    artists.loc[artists["spotify_artist_id"].duplicated(keep="first")
                & artists["spotify_artist_id"].notna(), "spotify_artist_id"] = None

    name_by_id = dict(zip(artists["spotify_artist_id"], artists["artist_name"], strict=False))
    pairs = []
    for aid, genres in zip(artist_meta["spotify_artist_id"], artist_meta["genres"], strict=False):
        if aid in name_by_id and isinstance(genres, (list, tuple)):
            for g in genres:
                g = clean_text(g)
                if g:
                    pairs.append((name_by_id[aid], g.lower()))
    artist_genres = pd.DataFrame(sorted(set(pairs)), columns=["artist_name", "genre_name"])
    genres = pd.DataFrame({"genre_name": sorted(artist_genres["genre_name"].unique())})

    features = meta["audio_features"]
    features = features[features["track_uri"].isin(set(songs["track_uri"].dropna()))].copy()
    for col in FEATURE_COLUMNS:
        features[col] = pd.to_numeric(features[col], errors="coerce")
    features = features[["track_uri", *FEATURE_COLUMNS]].reset_index(drop=True)

    return Dataset(
        listens=listens, artists=artists, genres=genres, artist_genres=artist_genres,
        albums=albums, songs=songs, audio_features=features, stats=stats,
    )
