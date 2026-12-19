"""Minimal Spotify Web API client used for metadata enrichment.

* Client-credentials flow for catalogue lookups (tracks, artists, audio features).
* Refresh-token flow for the user's recently played tracks.

Spotify restricted the audio-features endpoint for apps created after
2024-11-27; a 403 there is logged and the features are skipped.
"""

from __future__ import annotations

import base64
import logging
import time
from collections.abc import Iterable, Iterator
from typing import Any
from urllib.parse import urlencode

import requests

from ..utils.config import SpotifyConfig

log = logging.getLogger(__name__)

ACCOUNTS_URL = "https://accounts.spotify.com/api/token"
AUTHORIZE_URL = "https://accounts.spotify.com/authorize"
USER_SCOPES = "user-read-recently-played"
API_URL = "https://api.spotify.com/v1"


class SpotifyAPIError(RuntimeError):
    pass


def _chunks(items: list[str], size: int) -> Iterator[list[str]]:
    for i in range(0, len(items), size):
        yield items[i : i + size]


class SpotifyClient:
    def __init__(
        self,
        config: SpotifyConfig,
        session: requests.Session | None = None,
        max_retries: int = 4,
    ) -> None:
        if not config.has_client_credentials:
            raise SpotifyAPIError("SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET must be set")
        self.config = config
        self.session = session or requests.Session()
        self.max_retries = max_retries
        self._tokens: dict[str, tuple[str, float]] = {}

    # --- auth -------------------------------------------------------------
    def _basic_auth(self) -> str:
        raw = f"{self.config.client_id}:{self.config.client_secret}".encode()
        return "Basic " + base64.b64encode(raw).decode()

    def _token(self, user: bool) -> str:
        kind = "user" if user else "app"
        cached = self._tokens.get(kind)
        if cached and cached[1] > time.time() + 30:
            return cached[0]
        if user:
            if not self.config.refresh_token:
                raise SpotifyAPIError("SPOTIFY_REFRESH_TOKEN is required for user endpoints")
            data = {"grant_type": "refresh_token", "refresh_token": self.config.refresh_token}
        else:
            data = {"grant_type": "client_credentials"}
        resp = self.session.post(
            ACCOUNTS_URL, data=data, headers={"Authorization": self._basic_auth()}, timeout=30
        )
        if resp.status_code != 200:
            raise SpotifyAPIError(f"Token request failed ({resp.status_code}): {resp.text[:200]}")
        body = resp.json()
        token = body["access_token"]
        self._tokens[kind] = (token, time.time() + float(body.get("expires_in", 3600)))
        return token

    # --- requests ---------------------------------------------------------
    def get(self, path: str, params: dict | None = None, user: bool = False) -> dict[str, Any]:
        url = path if path.startswith("http") else f"{API_URL}{path}"
        for attempt in range(self.max_retries + 1):
            resp = self.session.get(
                url,
                params=params,
                headers={"Authorization": f"Bearer {self._token(user)}"},
                timeout=30,
            )
            if resp.status_code == 200:
                return resp.json()
            if resp.status_code == 429 or resp.status_code >= 500:
                wait = float(resp.headers.get("Retry-After", 2**attempt))
                log.warning("Spotify %s on %s; retrying in %.0fs", resp.status_code, path, wait)
                time.sleep(wait)
                continue
            if resp.status_code == 401:
                self._tokens.pop("user" if user else "app", None)
                if attempt < self.max_retries:
                    continue
            raise SpotifyAPIError(f"GET {path} failed ({resp.status_code}): {resp.text[:200]}")
        raise SpotifyAPIError(f"GET {path} failed after {self.max_retries} retries")

    # --- catalogue --------------------------------------------------------
    def get_tracks(self, track_ids: Iterable[str]) -> list[dict]:
        out: list[dict] = []
        for batch in _chunks(sorted(set(track_ids)), 50):
            out.extend(t for t in self.get("/tracks", {"ids": ",".join(batch)})["tracks"] if t)
        return out

    def get_artists(self, artist_ids: Iterable[str]) -> list[dict]:
        out: list[dict] = []
        for batch in _chunks(sorted(set(artist_ids)), 50):
            out.extend(a for a in self.get("/artists", {"ids": ",".join(batch)})["artists"] if a)
        return out

    def get_audio_features(self, track_ids: Iterable[str]) -> list[dict]:
        out: list[dict] = []
        for batch in _chunks(sorted(set(track_ids)), 100):
            try:
                body = self.get("/audio-features", {"ids": ",".join(batch)})
            except SpotifyAPIError as exc:
                if "(403)" in str(exc) or "(404)" in str(exc):
                    log.warning("Audio features unavailable for this app; skipping (%s)", exc)
                    return out
                raise
            out.extend(f for f in body.get("audio_features", []) if f)
        return out

    # --- user -------------------------------------------------------------
    def get_recently_played(self, limit: int = 50) -> list[dict]:
        body = self.get("/me/player/recently-played", {"limit": min(limit, 50)}, user=True)
        return body.get("items", [])


# --- one-off user authorisation ---------------------------------------------

def authorize_url(config: SpotifyConfig, scopes: str = USER_SCOPES) -> str:
    """URL the user opens once to grant access (authorization-code flow)."""
    if not (config.client_id and config.redirect_uri):
        raise SpotifyAPIError("SPOTIFY_CLIENT_ID and SPOTIFY_REDIRECT_URI must be set")
    query = {"client_id": config.client_id, "response_type": "code",
             "redirect_uri": config.redirect_uri, "scope": scopes}
    return f"{AUTHORIZE_URL}?{urlencode(query)}"


def exchange_code(config: SpotifyConfig, code: str, session: requests.Session | None = None) -> str:
    """Swap the ``code`` from the redirect URL for a long-lived refresh token."""
    client = SpotifyClient(config, session=session)
    resp = client.session.post(
        ACCOUNTS_URL,
        data={"grant_type": "authorization_code", "code": code, "redirect_uri": config.redirect_uri},
        headers={"Authorization": client._basic_auth()},
        timeout=30,
    )
    if resp.status_code != 200:
        raise SpotifyAPIError(f"Code exchange failed ({resp.status_code}): {resp.text[:200]}")
    return resp.json()["refresh_token"]


# --- shaping API payloads -------------------------------------------------

def recently_played_to_records(items: list[dict]) -> list[dict]:
    """Map recently-played items onto the extended-history record shape."""
    records = []
    for item in items:
        track = item.get("track") or {}
        artists = track.get("artists") or [{}]
        records.append(
            {
                "ts": item.get("played_at"),
                "master_metadata_track_name": track.get("name"),
                "master_metadata_album_artist_name": artists[0].get("name"),
                "master_metadata_album_album_name": (track.get("album") or {}).get("name"),
                "spotify_track_uri": track.get("uri"),
                # The API reports a play, not how long it lasted.
                "ms_played": track.get("duration_ms"),
                "platform": "spotify_api",
                "conn_country": None,
                "skipped": None,
            }
        )
    return records


def build_metadata(
    tracks: list[dict], artists: list[dict], audio_features: list[dict]
) -> dict[str, list[dict]]:
    """Flatten API payloads into the metadata JSON shape the transform step reads."""
    track_rows = []
    for t in tracks:
        album = t.get("album") or {}
        primary = (t.get("artists") or [{}])[0]
        track_rows.append(
            {
                "track_uri": t.get("uri"),
                "track_name": t.get("name"),
                "artist_name": primary.get("name"),
                "spotify_artist_id": primary.get("id"),
                "album_name": album.get("name"),
                "spotify_album_id": album.get("id"),
                "release_date": album.get("release_date"),
                "release_date_precision": album.get("release_date_precision"),
                "duration_ms": t.get("duration_ms"),
                "explicit": t.get("explicit"),
                "popularity": t.get("popularity"),
            }
        )
    artist_rows = [
        {"spotify_artist_id": a.get("id"), "artist_name": a.get("name"), "genres": a.get("genres", [])}
        for a in artists
    ]
    feature_keys = (
        "danceability", "energy", "valence", "acousticness",
        "instrumentalness", "liveness", "speechiness", "tempo",
    )
    feature_rows = [
        {"track_uri": f.get("uri"), **{k: f.get(k) for k in feature_keys}} for f in audio_features
    ]
    return {"tracks": track_rows, "artists": artist_rows, "audio_features": feature_rows}


def fetch_metadata(client: SpotifyClient, track_uris: Iterable[str]) -> dict[str, list[dict]]:
    ids = sorted({u.rsplit(":", 1)[1] for u in track_uris if u and u.startswith("spotify:track:")})
    log.info("Enriching %d tracks from the Spotify API", len(ids))
    tracks = client.get_tracks(ids)
    artist_ids = {a["id"] for t in tracks for a in (t.get("artists") or [])[:1] if a.get("id")}
    artists = client.get_artists(artist_ids)
    features = client.get_audio_features(ids)
    log.info(
        "Fetched %d tracks, %d artists, %d audio-feature rows",
        len(tracks), len(artists), len(features),
    )
    return build_metadata(tracks, artists, features)
