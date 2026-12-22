"""Builds the browser extension's download: made for one browser, and already connected."""

from __future__ import annotations

import io
import json
import zipfile
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ytarr.config import get_env

FILES = ("*.js", "*.html", "*.css", "icons/*.png")


class Target(StrEnum):
    CHROME = "chrome"  # and the browsers built on it
    FIREFOX = "firefox"


def source_dir() -> Path:
    """The image sets YTARR_EXTENSION_DIR; a checkout has it beside backend/."""
    return get_env().extension_dir or Path(__file__).resolve().parents[3] / "extension"


@lru_cache
def _manifest_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _manifest() -> dict[str, Any]:
    return json.loads(_manifest_text(source_dir() / "manifest.json"))


def version() -> str | None:
    """The version this server hands out, or None if it was installed without the extension."""
    try:
        return _manifest()["version"]
    except OSError:
        return None


def manifest_for(target: Target, server: str) -> dict[str, Any]:
    m = _manifest()
    # Chrome wants a service worker and warns about "scripts"; Firefox is the other way round.
    if target is Target.CHROME:
        del m["background"]["scripts"]
        del m["browser_specific_settings"]
    else:
        del m["background"]["service_worker"]
    # Access to this server from the start, so there is nothing to allow. Patterns have no port.
    u = urlsplit(server)
    host = f"[{u.hostname}]" if ":" in (u.hostname or "") else u.hostname
    m["host_permissions"].append(f"{u.scheme}://{host}/*")
    return m


def build_zip(target: Target, server: str, token: str) -> bytes:
    src = source_dir()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest_for(target, server), indent=2))
        z.writestr("connection.json", json.dumps({"server": server, "token": token}))
        for pattern in FILES:
            for f in sorted(src.glob(pattern)):
                z.write(f, f.relative_to(src).as_posix())
    return out.getvalue()
