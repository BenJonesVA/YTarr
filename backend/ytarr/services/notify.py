"""Notifications through Apprise (Discord, ntfy, Telegram, email, Gotify, Pushover, Slack...).

Anything can `emit` an event, inside a transaction or not: it only queues it. A scheduler job
calls `flush` every half minute, which groups what piled up (a burst of downloads becomes one
message) and sends it to each notifier subscribed to that event. Sending never blocks or fails
the work that caused it.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import apprise
from sqlmodel import Session, select

from ytarr.db.models import Notifier, utcnow
from ytarr.db.session import session_scope
from ytarr.logs import get_logger, register_secret
from ytarr.services import crypto
from ytarr.services import settings as settings_svc

log = get_logger(__name__)

MAX_PENDING = 500  # with no scheduler to flush them, drop the oldest
MAX_LINES = 10
HEALTH_KEY = "notify_health"


class Event(StrEnum):
    DOWNLOAD = "download"
    FAILED = "failed"
    REQUEST = "request"
    CLEANUP = "cleanup"
    HEALTH = "health"
    USERS = "users"
    UPDATES = "updates"


DEFAULT_EVENTS = [Event.FAILED, Event.REQUEST, Event.CLEANUP, Event.HEALTH]

EVENT_LABELS = {
    Event.DOWNLOAD: "New video downloaded (new uploads, not a channel's back catalog)",
    Event.FAILED: "A download failed for good",
    Event.REQUEST: "Someone requested a channel or a video",
    Event.CLEANUP: "Cleanup marked videos as leaving soon or deleted them",
    Event.HEALTH: "A problem appears or clears (disk space, YouTube throttling, yt-dlp, Plex)",
    Event.USERS: "Someone joined YTarr",
    Event.UPDATES: "yt-dlp was updated, or a new YTarr release is out",
}


@dataclass
class Message:
    event: Event
    title: str
    body: str
    image: str | None = None  # a picture URL, attached where the service supports it
    line: str | None = None  # how it reads as one line of a grouped message


_pending: list[Message] = []
_lock = threading.Lock()


def emit(
    event: Event, title: str, body: str, *, image: str | None = None, line: str | None = None
) -> None:
    """Queue a notification. Cheap and safe anywhere; sent on the next flush."""
    with _lock:
        _pending.append(Message(event, title, body, image, line))
        del _pending[:-MAX_PENDING]


def _take() -> list[Message]:
    with _lock:
        out = list(_pending)
        _pending.clear()
    return out


def _group(msgs: list[Message]) -> list[Message]:
    """One message per event, except a lone one, which keeps its own title and picture."""
    by_event: dict[Event, list[Message]] = {}
    for m in msgs:
        by_event.setdefault(m.event, []).append(m)
    out: list[Message] = []
    for event, items in by_event.items():
        if len(items) == 1 or event in (Event.HEALTH, Event.USERS, Event.UPDATES):
            out.extend(items)
            continue
        noun = {
            Event.DOWNLOAD: "new videos",
            Event.FAILED: "downloads failed",
            Event.REQUEST: "new requests",
            Event.CLEANUP: "cleanup runs",
        }[event]
        lines = [
            "• " + (m.line or f"{m.title}: {m.body.splitlines()[0]}") for m in items[:MAX_LINES]
        ]
        if len(items) > MAX_LINES:
            lines.append(f"…and {len(items) - MAX_LINES} more")
        out.append(Message(event, f"{len(items)} {noun}", "\n".join(lines)))
    return out


def url_of(n: Notifier) -> str | None:
    url = crypto.decrypt(n.url_enc)
    register_secret(url)
    return url


def masked(url: str) -> str:
    """The URL with its secrets hidden, for the UI."""
    a = apprise.Apprise()
    if not a.add(url):
        return url.split(":", 1)[0] + "://…"
    return a[0].url(privacy=True).split("?", 1)[0]


def validate(url: str) -> str | None:
    """The service's name, or None when Apprise doesn't understand the URL."""
    a = apprise.Apprise()
    return a[0].service_name if a.add(url.strip()) else None


async def send(url: str, msg: Message) -> str | None:
    """Send one message; returns the error, or None when it went through."""
    a = apprise.Apprise()
    if not a.add(url):
        return "Apprise doesn't recognise this URL"
    attach = apprise.AppriseAttachment(msg.image) if msg.image else None
    with apprise.LogCapture(level=logging.WARNING, fmt="%(message)s") as logs:
        try:
            ok = await a.async_notify(title=msg.title, body=msg.body, attach=attach)
        except Exception as e:  # a misbehaving plugin must not take the scheduler down
            return f"{type(e).__name__}: {e}"
        captured = logs.getvalue().strip()  # type: ignore[union-attr]
    if ok:
        return None
    lines = [ln for ln in captured.splitlines() if ln.strip()]
    return lines[-1][:300] if lines else "Sending failed"


async def deliver(msgs: list[Message]) -> None:
    if not msgs:
        return
    with session_scope() as s:
        targets = [
            (n.id, url, set(n.events))
            for n in s.exec(select(Notifier).where(Notifier.enabled == True)).all()  # noqa: E712
            if (url := url_of(n))
        ]
    if not targets:
        return
    results: dict[int, str | None] = {}
    for nid, url, events in targets:
        for m in msgs:
            if m.event in events:
                err = await send(url, m)
                results[nid] = err if err else results.get(nid)
                if err:
                    log.warning("notification failed", notifier=nid, error=err)
    if results:
        with session_scope() as s:
            for nid, err in results.items():
                if n := s.get(Notifier, nid):
                    n.last_sent_at, n.last_error = utcnow(), err
                    s.add(n)


async def flush() -> None:
    """Send what has piled up (the scheduler calls this every half minute)."""
    await deliver(_group(_take()))


# Health: notify when a problem appears or clears, keyed by (source, level) so a changing
# number in the message ("Only 12 GB free") doesn't count as a new problem.


def _health_key(c: dict[str, Any]) -> str:
    return f"{c['source']}:{c['level']}"


def watch_health(s: Session, checks: list[dict[str, Any]]) -> None:
    current = {_health_key(c): c for c in checks if c["level"] in ("error", "warning")}
    seen: dict[str, str] = settings_svc.get_value(s, HEALTH_KEY) or {}
    for key, c in current.items():
        if key not in seen:
            title = "YTarr problem" if c["level"] == "error" else "YTarr warning"
            emit(Event.HEALTH, title, c["message"])
    for key, message in seen.items():
        if key not in current:
            emit(Event.HEALTH, "YTarr: resolved", message)
    new = {k: c["message"] for k, c in current.items()}
    if new != seen:
        settings_svc.set_value(s, HEALTH_KEY, new)


def check_health() -> None:
    from ytarr.services import health  # health imports half the app

    with session_scope() as s:
        watch_health(s, health.run_checks(s, scheduler_running=True))
