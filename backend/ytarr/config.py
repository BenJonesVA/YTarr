"""Process-level configuration from environment variables.

Runtime-tunable settings (intervals, quality defaults...) live in the database; see
``ytarr.services.settings``. This module only holds what must be known before the DB opens.
"""

from __future__ import annotations

import secrets
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Env(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="YTARR_", env_file=".env", extra="ignore")

    config_dir: Path = Path("/config")
    media_dir: Path = Path("/media")
    host: str = "0.0.0.0"
    port: int = 8484
    log_level: str = "INFO"
    log_json: bool = True
    static_dir: Path | None = None  # built SPA; defaults to <package>/../static
    # The bundled bgutil PO token server (set in the Docker image) and its loopback port.
    pot_server_dir: Path | None = None
    pot_port: int = 4416
    # Lockfiles of software bundled into the image, for the dependency check.
    sbom_dir: Path | None = None
    # The browser extension's files (set in the Docker image); defaults to the checkout's.
    extension_dir: Path | None = None
    # Disable background jobs (tests, one-off commands).
    disable_scheduler: bool = False

    @property
    def db_path(self) -> Path:
        return self.config_dir / "ytarr.db"

    @property
    def ytdlp_dir(self) -> Path:
        return self.config_dir / "ytdlp"

    @property
    def cookies_path(self) -> Path:
        return self.config_dir / "cookies.txt"

    @property
    def temp_dir(self) -> Path:
        return self.config_dir / "tmp"

    def ensure_dirs(self) -> None:
        for d in (
            self.config_dir,
            self.media_dir,
            self.ytdlp_dir,
            self.temp_dir,
            self.config_dir / "home",
            self.config_dir / "cache",
        ):
            d.mkdir(parents=True, exist_ok=True)

    def secret_key(self) -> str:
        """Session signing key, generated once and kept in the config volume."""
        path = self.config_dir / "secret.key"
        if path.exists():
            return path.read_text().strip()
        key = secrets.token_urlsafe(48)
        path.write_text(key)
        path.chmod(0o600)
        return key


@lru_cache
def get_env() -> Env:
    return Env()
