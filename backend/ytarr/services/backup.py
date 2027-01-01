"""Database backups: a consistent copy of the SQLite file, zipped, kept in /config/backups.

The copy uses SQLite's online backup API, so it's safe while YTarr is running. Cookies and the
session key are left out on purpose: a backup is something people download and move around.
To restore, stop YTarr and unzip ``ytarr.db`` into the config folder.
"""

from __future__ import annotations

import asyncio
import re
import sqlite3
import tempfile
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from ytarr.config import get_env, make_private, write_private
from ytarr.db.session import session_scope
from ytarr.services import jobs
from ytarr.services import settings as settings_svc

NAME = re.compile(r"^ytarr-\d{8}-\d{6}\.zip$")


def _now() -> datetime:
    return datetime.now(UTC)


def backup_dir() -> Path:
    return get_env().config_dir / "backups"


def create() -> Path:
    env = get_env()
    out_dir = backup_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    make_private(out_dir)  # backups hold the Plex token; this covers the older ones too
    name = f"ytarr-{_now():%Y%m%d-%H%M%S}.zip"
    with tempfile.TemporaryDirectory(dir=env.temp_dir) as tmp:
        copy = Path(tmp) / "ytarr.db"
        src = sqlite3.connect(env.db_path)
        dst = sqlite3.connect(copy)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        partial = out_dir / f".{name}.part"
        write_private(partial, b"")
        with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(copy, "ytarr.db")
        target = out_dir / name
        partial.replace(target)  # never leave a half-written zip under a real name
    return target


def prune(keep: int) -> int:
    """Delete all but the newest ``keep`` backups; returns how many went."""
    old = _files()[keep:]
    for p in old:
        p.unlink(missing_ok=True)
    return len(old)


def _files() -> list[Path]:
    d = backup_dir()
    if not d.is_dir():
        return []
    return sorted((p for p in d.iterdir() if NAME.match(p.name)), reverse=True)


def listing() -> list[dict[str, Any]]:
    out = []
    for p in _files():
        st = p.stat()
        out.append(
            {
                "name": p.name,
                "size_bytes": st.st_size,
                "created_at": datetime.fromtimestamp(st.st_mtime, UTC).isoformat(),
            }
        )
    return out


def path_of(name: str) -> Path | None:
    if not NAME.match(name):
        return None
    p = backup_dir() / name
    return p if p.is_file() else None


RECENT = timedelta(hours=12)


async def scheduled_run() -> None:
    """The nightly job. Skips when a backup was made recently (by hand, or before a restart)."""
    newest = _files()[:1]
    if newest and _now() - datetime.fromtimestamp(newest[0].stat().st_mtime, UTC) < RECENT:
        return
    await run_backup()


async def run_backup() -> None:
    """Make a backup now and prune old ones ('Back up now', and the nightly job)."""
    with jobs.track("backup") as job:
        with session_scope() as s:
            keep = settings_svc.load_settings(s).backup_keep
        path = await asyncio.to_thread(create)
        removed = await asyncio.to_thread(prune, keep)
        job.summary = f"{path.name}, {path.stat().st_size // 1024} KB" + (
            f"; removed {removed} old" if removed else ""
        )
