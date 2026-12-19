"""Small text-normalisation helpers shared by transform and validate."""

from __future__ import annotations

import re
import unicodedata

_WS = re.compile(r"\s+")
TRACK_URI_RE = re.compile(r"^spotify:track:[A-Za-z0-9]{22}$")


def clean_text(value: object) -> str | None:
    """NFC-normalise, trim and collapse whitespace. Empty strings become None."""
    if value is None:
        return None
    if isinstance(value, float) and value != value:  # NaN
        return None
    text = unicodedata.normalize("NFC", str(value))
    text = _WS.sub(" ", text).strip()
    return text or None


def match_key(value: str | None) -> str | None:
    """Key for spotting variants of the same name (case and accent-insensitive)."""
    if value is None:
        return None
    decomposed = unicodedata.normalize("NFKD", value)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return _WS.sub(" ", stripped).strip().casefold()


def track_id_from_uri(uri: str | None) -> str | None:
    if uri and TRACK_URI_RE.match(uri):
        return uri.rsplit(":", 1)[1]
    return None
