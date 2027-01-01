"""Process-level configuration from environment variables.

Runtime-tunable settings (intervals, quality defaults...) live in the database; see
``ytarr.services.settings``. This module only holds what must be known before the DB opens.
"""

from __future__ import annotations

import contextlib
import os
import secrets
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# Loopback and private networks: where a reverse proxy in front of YTarr normally is.
PRIVATE_NETWORKS = "127.0.0.0/8,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,fc00::/7"


def write_private(path: Path, data: bytes) -> None:
    """Write a secret file that is never readable by other accounts, not even briefly."""
    path.unlink(missing_ok=True)  # an existing file would keep its old permissions
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


def make_private(path: Path) -> None:
    """Take away other accounts' access to a file or folder, where the filesystem allows it."""
    with contextlib.suppress(OSError):
        path.chmod(0o700 if path.is_dir() else 0o600)


class Env(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="YTARR_", env_file=".env", extra="ignore")

    config_dir: Path = Path("/config")
    media_dir: Path = Path("/media")
    host: str = "0.0.0.0"
    port: int = 8484
    # Reverse proxies whose X-Forwarded-For and X-Forwarded-Proto are believed: addresses and
    # networks, separated by commas. Anyone else could invent an address with them.
    trusted_proxies: str = PRIVATE_NETWORKS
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
        write_private(path, key.encode())
        return key


@lru_cache
def get_env() -> Env:
    return Env()
