"""Background detection: frequent cheap RSS checks plus a rare full tab sync per channel."""

from __future__ import annotations

import asyncio
import random
from datetime import timedelta

import httpx
from sqlmodel import select

from ytarr.db.models import Channel, Video, utcnow
from ytarr.db.session import session_scope
from ytarr.logs import get_logger
from ytarr.services import channels as channel_svc
from ytarr.services import settings as settings_svc
from ytarr.services.queue import queue
from ytarr.services.rss import FeedUnavailable, fetch_feed
from ytarr.services.ytdlp import Throttled, YtdlpError

log = get_logger(__name__)
_running: set[str] = set()
META_REFRESH = timedelta(days=7)


def _active_channels(synced_only: bool = True) -> list[Channel]:
    with session_scope() as s:
        rows = s.exec(select(Channel).where(Channel.paused == False)).all()  # noqa: E712
    return [c for c in rows if not c.terminated and (c.initial_sync_done or not synced_only)]


async def poll_rss() -> None:
    """Check every channel's feed; ids we don't know yet trigger a small tab sync."""
    if "rss" in _running:
        return
    _running.add("rss")
    found = failed = 0
    try:
        async with httpx.AsyncClient(headers={"User-Agent": "Mozilla/5.0"}) as client:
            for ch in _active_channels():
                try:
                    entries = await fetch_feed(client, ch.id)
                except FeedUnavailable as e:
                    failed += 1
                    log.info("feed unavailable", channel_id=ch.id, reason=str(e))
                    continue
                ids = [e.video_id for e in entries]
                with session_scope() as s:
                    known = set(s.exec(select(Video.id).where(Video.id.in_(ids))).all())  # type: ignore[attr-defined]
                    row = s.get(Channel, ch.id)
                    if row:
                        row.last_rss_at = utcnow()
                        s.add(row)
                if set(ids) - known:
                    try:
                        found += await channel_svc.sync_channel(ch.id, limit=20)
                    except Throttled:
                        log.warning("throttled; stopping RSS round")
                        return
                    except YtdlpError as e:
                        log.warning("sync after RSS failed", channel_id=ch.id, error=str(e))
                await asyncio.sleep(random.uniform(0.5, 2.0))
    finally:
        _running.discard("rss")
        if found:
            queue.wake()
        log.info("rss round finished", queued=found, feed_failures=failed)


async def full_sync(force: bool = False) -> None:
    """Rare full listing per channel: catches what RSS missed, title changes, ended lives."""
    if "sync" in _running:
        return
    _running.add("sync")
    try:
        with session_scope() as s:
            app = settings_svc.load_settings(s)
        due_after = timedelta(hours=app.full_sync_hours)
        now = utcnow()
        for ch in _active_channels(synced_only=False):
            if (
                not force
                and ch.initial_sync_done
                and ch.last_sync_at
                and now - ch.last_sync_at < due_after
            ):
                continue
            await sync_one(ch.id)
            if not ch.last_meta_at or now - ch.last_meta_at > META_REFRESH:
                try:
                    await channel_svc.refresh_metadata(ch.id)
                except YtdlpError as e:
                    log.warning("metadata refresh failed", channel_id=ch.id, error=str(e))
            await asyncio.sleep(random.uniform(2, 6))
    except Throttled:
        log.warning("throttled; stopping full sync round")
    finally:
        _running.discard("sync")


async def sync_one(channel_id: str) -> None:
    try:
        n = await channel_svc.sync_channel(channel_id, limit=50)
        if n:
            queue.wake()
    except Throttled:
        raise
    except YtdlpError as e:
        with session_scope() as s:
            ch = s.get(Channel, channel_id)
            if ch:
                ch.sync_error = e.classified.summary
                s.add(ch)
        log.warning("channel sync failed", channel_id=channel_id, error=str(e))
