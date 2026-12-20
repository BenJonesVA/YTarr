"""Keep yt-dlp current without restarting: install into /config/ytdlp/versions/<v>, then flip
the ``current`` pointer. Downloads already running keep the version they started with."""

from __future__ import annotations

import asyncio
import os
import shutil
import sys
from datetime import UTC, datetime
from typing import Any

import httpx

from ytarr.config import get_env
from ytarr.db.session import session_scope
from ytarr.logs import get_logger
from ytarr.services import activity, jobs, notify
from ytarr.services import settings as settings_svc
from ytarr.services.ytdlp import run_op
from ytarr.ytdlp_path import active_dir, ytdlp_root

log = get_logger(__name__)
PYPI_URL = "https://pypi.org/pypi/yt-dlp/json"
_STATE_KEY = "ytdlp_state"
_lock = asyncio.Lock()


def _ver_key(v: str) -> tuple[int, ...]:
    return tuple(int(p) for p in v.split(".") if p.isdigit())


def is_newer(candidate: str, current: str) -> bool:
    return _ver_key(candidate) > _ver_key(current)


async def installed_version() -> str:
    return (await run_op("version", timeout=60))["version"]


async def latest_version() -> str:
    async with httpx.AsyncClient() as c:
        r = await c.get(PYPI_URL, timeout=20)
        r.raise_for_status()
        return r.json()["info"]["version"]


def state() -> dict[str, Any]:
    with session_scope() as s:
        st = settings_svc.get_value(s, _STATE_KEY, {})
    st["updating"] = _lock.locked()
    st["source"] = "updated" if active_dir() else "bundled"
    return st


def _save_state(**kw: Any) -> None:
    with session_scope() as s:
        st = settings_svc.get_value(s, _STATE_KEY, {})
        st.update(kw)
        settings_svc.set_value(s, _STATE_KEY, st)


async def check(update: bool = False) -> dict[str, Any]:
    """Refresh installed/latest versions; install the latest if ``update`` and it's newer."""
    async with _lock:
        current = await installed_version()
        try:
            latest = await latest_version()
        except httpx.HTTPError as e:
            _save_state(
                installed=current,
                last_check=datetime.now(UTC).isoformat(),
                last_error=f"PyPI check failed: {e}",
            )
            return state()
        _save_state(
            installed=current,
            latest=latest,
            last_check=datetime.now(UTC).isoformat(),
            last_error=None,
        )
        if update and is_newer(latest, current):
            try:
                await _install(latest)
                new = await installed_version()
                _save_state(installed=new, updated_at=datetime.now(UTC).isoformat())
                with session_scope() as s:
                    activity.record(s, "ytdlp", f"yt-dlp updated {current} → {new}")
                notify.emit(notify.Event.UPDATES, "yt-dlp updated", f"{current} → {new}")
            except Exception as e:
                _save_state(last_error=f"update failed: {e}")
                with session_scope() as s:
                    activity.record(
                        s, "ytdlp", f"yt-dlp update to {latest} failed: {e}", level="error"
                    )
    return state()


async def _install(version: str) -> None:
    root = ytdlp_root(get_env().config_dir)
    versions = root / "versions"
    versions.mkdir(parents=True, exist_ok=True)
    target = versions / version
    staging = versions / f".{version}.partial"
    shutil.rmtree(staging, ignore_errors=True)
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "pip",
        "install",
        "--disable-pip-version-check",
        "--no-cache-dir",
        "--quiet",
        "--target",
        str(staging),
        f"yt-dlp[default]=={version}",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    out, _ = await asyncio.wait_for(proc.communicate(), timeout=600)
    if proc.returncode != 0:
        shutil.rmtree(staging, ignore_errors=True)
        raise RuntimeError(out.decode(errors="replace").strip()[-500:])
    shutil.rmtree(target, ignore_errors=True)
    staging.rename(target)
    tmp = root / ".current.tmp"
    tmp.write_text(version)
    os.replace(tmp, root / "current")  # atomic flip
    _prune(versions, keep={version})
    log.info("yt-dlp installed", version=version, path=str(target))


def _prune(versions_dir: Any, keep: set[str]) -> None:
    """Keep the active version and the newest previous one (for rollback)."""
    dirs = sorted(
        (d for d in versions_dir.iterdir() if d.is_dir() and not d.name.startswith(".")),
        key=lambda d: _ver_key(d.name),
        reverse=True,
    )
    kept = 0
    for d in dirs:
        if d.name in keep:
            continue
        if kept < 1:
            kept += 1
            continue
        shutil.rmtree(d, ignore_errors=True)


async def scheduled_check() -> None:
    with session_scope() as s:
        auto = settings_svc.load_settings(s).ytdlp_auto_update
    try:
        with jobs.track("ytdlp_update") as run:
            st = await check(update=auto)
            run.summary = f"Installed {st.get('installed')}, latest {st.get('latest')}"
    except Exception:
        log.exception("yt-dlp update check failed")
