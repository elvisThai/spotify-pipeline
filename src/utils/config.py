"""Runtime configuration loaded from environment variables / a .env file."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
INTERIM_DIR = DATA_DIR / "interim"
PROCESSED_DIR = DATA_DIR / "processed"
LOG_DIR = PROJECT_ROOT / "logs"
SQL_DIR = PROJECT_ROOT / "sql"

load_dotenv(PROJECT_ROOT / ".env")


def _env(name: str, default: str = "") -> str:
    value = os.getenv(name)
    return value if value not in (None, "") else default


@dataclass(frozen=True)
class PostgresConfig:
    host: str = field(default_factory=lambda: _env("POSTGRES_HOST", "localhost"))
    port: int = field(default_factory=lambda: int(_env("POSTGRES_PORT", "5432")))
    dbname: str = field(default_factory=lambda: _env("POSTGRES_DB", "spotify"))
    user: str = field(default_factory=lambda: _env("POSTGRES_USER", "postgres"))
    password: str = field(default_factory=lambda: _env("POSTGRES_PASSWORD"))

    def conninfo(self) -> str:
        parts = {
            "host": self.host,
            "port": str(self.port),
            "dbname": self.dbname,
            "user": self.user,
        }
        if self.password:
            parts["password"] = self.password
        return " ".join(f"{k}={v}" for k, v in parts.items())


@dataclass(frozen=True)
class SpotifyConfig:
    client_id: str = field(default_factory=lambda: _env("SPOTIFY_CLIENT_ID"))
    client_secret: str = field(default_factory=lambda: _env("SPOTIFY_CLIENT_SECRET"))
    redirect_uri: str = field(default_factory=lambda: _env("SPOTIFY_REDIRECT_URI"))
    refresh_token: str = field(default_factory=lambda: _env("SPOTIFY_REFRESH_TOKEN"))

    @property
    def has_client_credentials(self) -> bool:
        return bool(self.client_id and self.client_secret)

    @property
    def has_user_auth(self) -> bool:
        return self.has_client_credentials and bool(self.refresh_token)
