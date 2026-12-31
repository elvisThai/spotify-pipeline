"""Generate a realistic, synthetic Spotify export so the pipeline runs without credentials.

The output mimics the extended streaming-history format plus a metadata file
shaped like :func:`src.extract.spotify_api.build_metadata`. A small share of
records is deliberately broken (duplicates, nulls, bad URIs, inconsistent
artist spelling, future timestamps, podcasts) to exercise the validation step.
All names are invented.

Listening follows a few habits rather than uniform noise: artists come in and
out of rotation, some sessions stay on one artist, evenings are busiest, and
most skips happen in the first seconds of a track.
"""

from __future__ import annotations

import json
import math
import random
import string
from datetime import datetime, timedelta, timezone
from pathlib import Path

_GENRES = [
    "indie pop", "bedroom pop", "alt rock", "dream pop", "lo-fi hip hop", "neo soul",
    "synthwave", "house", "deep house", "jazz fusion", "folk", "r&b", "trap", "ambient",
]
_ADJ = ["Velvet", "Neon", "Paper", "Silver", "Hollow", "Golden", "Static", "Quiet", "Electric",
        "Lunar", "Crimson", "Glass", "Wild", "Northern", "Faded", "Midnight", "Coastal", "Amber"]
_NOUN = ["Harbor", "Echoes", "Pines", "Satellites", "Tides", "Lanterns", "Orchids", "Signals",
         "Foxes", "Rivers", "Parade", "Avenue", "Machines", "Gardens", "Waves", "Ghosts"]
_WORDS = ["Late", "Night", "Drive", "Summer", "Rain", "Heart", "City", "Lights", "Blue", "Fire",
          "Dream", "Slow", "Runaway", "Home", "Stay", "Gravity", "Ocean", "Sunday", "Neon", "Gold",
          "Echo", "Wish", "Shadow", "Bloom", "Static", "Paradise", "Afterglow", "Horizon"]
_PLATFORMS = [
    "Android OS 13 API 33 (Google, Pixel 7)",
    "iOS 17.1.2 (iPhone15,2)",
    "Windows 10 (10.0.19045; x64)",
    "OS X 14.1.1 [arm 2]",
    "web_player windows 10;chrome 119.0.0.0;desktop",
    "Partner sonos_speaker",
]
_PLATFORM_WEIGHTS = [5, 3, 2, 1, 1, 1]
_HOUR_WEIGHTS = [2, 1, 1, 0, 0, 1, 3, 7, 9, 5, 4, 4, 5, 4, 3, 4, 6, 9, 10, 9, 12, 13, 9, 4]
_MONTH_WEIGHTS = [8, 7, 7, 6, 5, 7, 9, 9, 6, 7, 9, 10]


def _spotify_id(rng: random.Random) -> str:
    return "".join(rng.choices(string.ascii_letters + string.digits, k=22))


def build_catalogue(rng: random.Random, n_artists: int = 40, tracks_per_artist: tuple[int, int] = (3, 8)):
    artists, tracks = [], []
    used_names: set[str] = set()
    while len(artists) < n_artists:
        name = f"{rng.choice(_ADJ)} {rng.choice(_NOUN)}"
        if rng.random() < 0.25:
            name = "The " + name
        if name in used_names:
            continue
        used_names.add(name)
        artists.append(
            {
                "spotify_artist_id": _spotify_id(rng),
                "artist_name": name,
                "genres": rng.sample(_GENRES, k=rng.randint(1, 3)),
                "weight": rng.paretovariate(1.2),  # a few favourites dominate
            }
        )
    for artist in artists:
        used_titles: set[str] = set()
        for _ in range(rng.randint(1, 2)):
            album_name = " ".join(rng.sample(_WORDS, k=rng.randint(1, 3)))
            album_id = _spotify_id(rng)
            release = datetime(2015, 1, 1) + timedelta(days=rng.randint(0, 3650))
            for _ in range(rng.randint(*tracks_per_artist)):
                title = " ".join(rng.sample(_WORDS, k=rng.randint(1, 3)))
                if title in used_titles:
                    continue
                used_titles.add(title)
                tracks.append(
                    {
                        "track_uri": f"spotify:track:{_spotify_id(rng)}",
                        "track_name": title,
                        "artist_name": artist["artist_name"],
                        "spotify_artist_id": artist["spotify_artist_id"],
                        "album_name": album_name,
                        "spotify_album_id": album_id,
                        "release_date": release.strftime("%Y-%m-%d"),
                        "release_date_precision": "day",
                        "duration_ms": rng.randint(120_000, 330_000),
                        "explicit": rng.random() < 0.2,
                        "popularity": rng.randint(5, 95),
                        "weight": artist["weight"] * rng.random(),
                    }
                )
    return artists, tracks


def _audio_features(rng: random.Random, track: dict) -> dict:
    r = lambda: round(rng.random(), 4)  # noqa: E731
    return {
        "track_uri": track["track_uri"],
        "danceability": r(), "energy": r(), "valence": r(), "acousticness": r(),
        "instrumentalness": round(rng.random() ** 4, 4), "liveness": round(rng.random() * 0.5, 4),
        "speechiness": round(rng.random() * 0.3, 4), "tempo": round(rng.uniform(70, 180), 3),
    }


def _rotation(rng: random.Random, artists: list[dict], days: int) -> dict[str, list[tuple[float, float]]]:
    """One or two (peak day, width in days) phases per artist."""
    return {
        a["artist_name"]: [(rng.uniform(0, days), rng.uniform(8, 60)) for _ in range(rng.randint(1, 2))]
        for a in artists
    }


def _track_weights(tracks: list[dict], phases: dict[str, list[tuple[float, float]]], day: int) -> list[float]:
    boost = {
        name: 0.08 + sum(3 * math.exp(-(((day - peak) / width) ** 2)) for peak, width in spans)
        for name, spans in phases.items()
    }
    return [t["weight"] * boost[t["artist_name"]] for t in tracks]


def generate_sample(
    out_dir: Path,
    n_plays: int = 9000,
    seed: int = 42,
    start: datetime = datetime(2024, 1, 1, tzinfo=timezone.utc),
    days: int = 730,
) -> dict[str, Path]:
    rng = random.Random(seed)
    out_dir.mkdir(parents=True, exist_ok=True)
    artists, tracks = build_catalogue(rng)
    phases = _rotation(rng, artists, days)
    skip_rate = {t["track_uri"]: rng.betavariate(1.2, 5) for t in tracks}
    countries = ["US"] * 8 + ["CA", "GB", "MX"]
    calendar = [start + timedelta(days=d) for d in range(days)]
    day_weights = [_MONTH_WEIGHTS[d.month - 1] * rng.uniform(0.2, 1) for d in calendar]

    plays = []
    busy: set[tuple[int, int]] = set()  # (day, hour) already taken by a session
    while len(plays) < n_plays:
        # Plays come in sessions: a few to a few dozen tracks back to back on one device.
        day = rng.choices(range(days), weights=day_weights)[0]
        hour = rng.choices(range(24), weights=_HOUR_WEIGHTS)[0]
        slots = {divmod(day * 24 + hour + h, 24) for h in range(3)}  # the longest session is under 3 hours
        if slots & busy:
            continue
        busy |= slots
        ts = calendar[day].replace(hour=hour, minute=rng.randrange(60), second=rng.randrange(60))
        weights = _track_weights(tracks, phases, day)
        if rng.random() < 0.25:  # stay on one artist
            focus = rng.choices(tracks, weights=weights)[0]["artist_name"]
            weights = [w if t["artist_name"] == focus else 0 for w, t in zip(weights, tracks, strict=True)]
        platform = rng.choices(_PLATFORMS, weights=_PLATFORM_WEIGHTS)[0]
        country = rng.choice(countries)
        shuffle = rng.random() < 0.5
        for _ in range(min(rng.randint(3, 25), n_plays - len(plays))):
            t = rng.choices(tracks, weights=weights)[0]
            skipped = rng.random() < skip_rate[t["track_uri"]]
            ms = (min(1_000 + int(rng.expovariate(1 / 14_000)), t["duration_ms"]) if skipped
                  else rng.randint(int(t["duration_ms"] * 0.9), t["duration_ms"]))
            ts = ts + timedelta(milliseconds=ms + rng.randint(500, 4000))
            plays.append(
                {
                    "ts": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "platform": platform,
                    "ms_played": ms,
                    "conn_country": country,
                    "master_metadata_track_name": t["track_name"],
                    "master_metadata_album_artist_name": t["artist_name"],
                    "master_metadata_album_album_name": t["album_name"],
                    "spotify_track_uri": t["track_uri"],
                    "episode_name": None,
                    "episode_show_name": None,
                    "spotify_episode_uri": None,
                    "reason_start": "trackdone",
                    "reason_end": "fwdbtn" if skipped else "trackdone",
                    "shuffle": shuffle,
                    "skipped": skipped,
                    "offline": False,
                    "incognito_mode": False,
                }
            )

    # --- injected data-quality issues -------------------------------------
    n_bad = max(1, n_plays // 100)
    plays.extend(dict(p) for p in rng.sample(plays, n_bad * 2))  # exact duplicates
    for p in rng.sample(plays, n_bad):  # artist spelling variants
        p["master_metadata_album_artist_name"] = "  " + p["master_metadata_album_artist_name"].upper() + " "
    for p in rng.sample(plays, n_bad):  # same URI, different title spelling
        if p["master_metadata_track_name"]:
            p["master_metadata_track_name"] += " - Remastered"
    for p in rng.sample(plays, n_bad):  # missing track name
        p["master_metadata_track_name"] = None
    for p in rng.sample(plays, max(1, n_bad // 2)):  # malformed URI
        p["spotify_track_uri"] = "spotify:track:BAD"
    for p in rng.sample(plays, max(1, n_bad // 4)):  # negative / future values
        p["ms_played"] = -500
    for p in rng.sample(plays, max(1, n_bad // 4)):
        p["ts"] = "2099-01-01T00:00:00Z"
    for i in range(n_bad):  # podcast episodes (not music)
        plays.append(
            {
                "ts": (start + timedelta(days=rng.randrange(days), hours=8)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "platform": _PLATFORMS[0], "ms_played": rng.randint(60_000, 1_800_000),
                "conn_country": "US", "master_metadata_track_name": None,
                "master_metadata_album_artist_name": None, "master_metadata_album_album_name": None,
                "spotify_track_uri": None, "episode_name": f"Episode {i + 1}",
                "episode_show_name": "A Made-Up Podcast",
                "spotify_episode_uri": f"spotify:episode:{_spotify_id(rng)}", "skipped": False,
            }
        )
    rng.shuffle(plays)
    plays.sort(key=lambda p: p["ts"])

    half = len(plays) // 2
    paths = {
        "history_0": out_dir / "Streaming_History_Audio_2024-2025_0.json",
        "history_1": out_dir / "Streaming_History_Audio_2024-2025_1.json",
        "metadata": out_dir / "metadata_sample.json",
    }
    paths["history_0"].write_text(json.dumps(plays[:half], indent=1), encoding="utf-8")
    paths["history_1"].write_text(json.dumps(plays[half:], indent=1), encoding="utf-8")

    metadata = {
        "tracks": [{k: v for k, v in t.items() if k != "weight"} for t in tracks],
        "artists": [{k: v for k, v in a.items() if k != "weight"} for a in artists],
        "audio_features": [_audio_features(rng, t) for t in tracks],
    }
    paths["metadata"].write_text(json.dumps(metadata, indent=1), encoding="utf-8")
    return paths
