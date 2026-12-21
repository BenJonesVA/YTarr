"""Remembers when each background job last ran and how it went, for the System page."""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from datetime import datetime
from typing import Any

from ytarr.db.models import utcnow
from ytarr.db.session import session_scope
from ytarr.services import hub
from ytarr.services import settings as settings_svc

_KEY = "jobs"
JOBS: dict[str, str] = {
    "rss": "Check RSS feeds",
    "full_sync": "Full channel sync",
    "ytdlp_update": "yt-dlp update check",
    "dependency_check": "Dependency vulnerability check",
    "cleanup": "Cleanup rules",
    "plex_sync": "Plex sync",
    "recommendations": "Recommendations",
    "backup": "Database backup",
}
running: set[str] = set()


class Run:
    """Handed to the job body so it can describe what it did."""

    def __init__(self) -> None:
        self.summary: str | None = None


def last_runs() -> dict[str, dict[str, Any]]:
    with session_scope() as s:
        return settings_svc.get_value(s, _KEY, {}) or {}


@contextlib.contextmanager
def track(job: str) -> Iterator[Run]:
    started = utcnow()
    run = Run()
    running.add(job)
    hub.publish({"type": "job", "id": job, "running": True})
    error: str | None = None
    try:
        yield run
    except Exception as e:
        error = str(e)[:300] or type(e).__name__
        raise
    finally:
        running.discard(job)
        _save(job, started, utcnow(), error, run.summary)
        hub.publish({"type": "job", "id": job, "running": False})


def _save(
    job: str, started: datetime, finished: datetime, error: str | None, summary: str | None
) -> None:
    with session_scope() as s:
        data = settings_svc.get_value(s, _KEY, {}) or {}
        data[job] = {
            "started_at": started.isoformat(),
            "finished_at": finished.isoformat(),
            "seconds": round((finished - started).total_seconds(), 1),
            "ok": error is None,
            "error": error,
            "summary": summary,
        }
        settings_svc.set_value(s, _KEY, data)
