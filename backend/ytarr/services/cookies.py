"""Reading the uploaded cookies.txt: when its YouTube sign-in runs out."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

# The cookies that keep a YouTube session signed in. Others (consent, preferences) don't matter.
AUTH = {
    "SID",
    "HSID",
    "SSID",
    "APISID",
    "SAPISID",
    "LOGIN_INFO",
    "__Secure-1PSID",
    "__Secure-3PSID",
    "__Secure-1PAPISID",
    "__Secure-3PAPISID",
}


def sign_in_expiry(text: str) -> datetime | None:
    """The earliest expiry of the sign-in cookies, or None if there are none with a date."""
    soonest: int | None = None
    for line in text.splitlines():
        line = line.removeprefix("#HttpOnly_")
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 7 or not parts[0].lstrip(".").endswith("youtube.com"):
            continue
        if parts[5] not in AUTH:
            continue
        try:
            exp = int(parts[4])
        except ValueError:
            continue
        if exp > 0 and (soonest is None or exp < soonest):
            soonest = exp
    return datetime.fromtimestamp(soonest, UTC) if soonest else None


def file_expiry(path: Path) -> datetime | None:
    try:
        return sign_in_expiry(path.read_text("utf-8", errors="replace"))
    except OSError:
        return None
