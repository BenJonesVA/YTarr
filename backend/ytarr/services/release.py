"""Which YTarr is running, and whether a newer release is out on GitHub.

The check asks GitHub's public API for the latest release once a day. It sends nothing
about this install beyond what any HTTP request does; turn it off in Settings."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from typing import Any

import httpx

from ytarr import __version__
from ytarr.db.session import session_scope
from ytarr.logs import get_logger
from ytarr.services import activity, notify
from ytarr.services import settings as settings_svc
from ytarr.services.ytdlp_manager import is_newer

log = get_logger(__name__)
REPO = "BenJonesVA/YTarr"
LATEST_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_URL = f"https://github.com/{REPO}/releases"
_STATE_KEY = "release_state"


def commit() -> str | None:
    """The git commit the image was built from (set by CI), shortened."""
    sha = os.environ.get("YTARR_COMMIT", "").strip()
    return sha[:7] or None


def state() -> dict[str, Any]:
    with session_scope() as s:
        st = settings_svc.get_value(s, _STATE_KEY, {})
        enabled = settings_svc.load_settings(s).update_check
    latest = st.get("latest") if enabled else None
    return {
        "current": __version__,
        "commit": commit(),
        "enabled": enabled,
        "latest": latest,
        "url": st.get("url") or RELEASES_URL,
        "update_available": bool(latest and is_newer(latest, __version__)),
        "last_check": st.get("last_check"),
        "last_error": st.get("last_error") if enabled else None,
    }


def _save(**kw: Any) -> None:
    with session_scope() as s:
        st = settings_svc.get_value(s, _STATE_KEY, {})
        st.update(kw)
        settings_svc.set_value(s, _STATE_KEY, st)


async def fetch_latest() -> tuple[str | None, str | None]:
    """(version, page url) of the newest published release, or (None, None) if there is none."""
    async with httpx.AsyncClient() as c:
        r = await c.get(
            LATEST_URL,
            timeout=20,
            headers={"Accept": "application/vnd.github+json", "User-Agent": "YTarr"},
        )
    if r.status_code == 404:  # no releases yet
        return None, None
    r.raise_for_status()
    body = r.json()
    return str(body["tag_name"]).removeprefix("v"), body.get("html_url")


async def check() -> dict[str, Any]:
    with session_scope() as s:
        enabled = settings_svc.load_settings(s).update_check
        notified = settings_svc.get_value(s, _STATE_KEY, {}).get("notified")
    if not enabled:
        return state()
    now = datetime.now(UTC).isoformat()
    try:
        latest, url = await fetch_latest()
    except (httpx.HTTPError, KeyError, ValueError) as e:
        log.warning("release check failed", error=str(e))
        _save(last_check=now, last_error=f"GitHub check failed: {e}")
        return state()
    _save(latest=latest, url=url, last_check=now, last_error=None)
    if latest and is_newer(latest, __version__) and notified != latest:
        _save(notified=latest)
        with session_scope() as s:
            activity.record(s, "release", f"YTarr {latest} is available (running {__version__})")
        notify.emit(
            notify.Event.UPDATES,
            "YTarr update available",
            f"{latest} is out; this server runs {__version__}. {url or RELEASES_URL}",
        )
    return state()
