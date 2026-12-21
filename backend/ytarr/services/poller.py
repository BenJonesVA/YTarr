"""Background detection: frequent cheap RSS checks plus a rare full tab sync per channel."""

from __future__ import annotations

import asyncio
import random
from datetime import timedelta

import httpx
from sqlmodel import select

from ytarr.db.models import Channel, SourceKind, Video, utcnow
from ytarr.db.session import session_scope
from ytarr.logs import get_logger
from ytarr.services import channels as channel_svc
from ytarr.services import jobs
from ytarr.services import settings as settings_svc
from ytarr.services.queue import queue
from ytarr.services.rss import FeedUnavailable, fetch_feed
from ytarr.services.ytdlp import Throttled, YtdlpError

log = get_logger(__name__)
_running: set[str] = set()
META_REFRESH = timedelta(days=7)
# Playlists have no usable feed (it shows the first 15 entries, not the newest), so the RSS round
# lists a playlist whole when it hasn't been for this long.
PLAYLIST_EVERY = timedelta(hours=6)


def _active_channels(synced_only: bool = True) -> list[Channel]:
    with session_scope() as s:
        rows = s.exec(
            select(Channel).where(Channel.paused == False, Channel.followed == True)  # noqa: E712
        ).all()
    return [c for c in rows if not c.terminated and (c.initial_sync_done or not synced_only)]


async def poll_rss() -> None:
    """Check every channel's feed; ids we don't know yet trigger a small tab sync."""
    if "rss" in _running:
        return
    _running.add("rss")
    with jobs.track("rss") as run:
        await _poll_rss(run)


async def _poll_rss(run: jobs.Run) -> None:
    found = failed = checked = 0
    try:
        async with httpx.AsyncClient(headers={"User-Agent": "Mozilla/5.0"}) as client:
            for ch in _active_channels():
                if ch.kind == SourceKind.PLAYLIST:
                    if ch.last_sync_at and utcnow() - ch.last_sync_at < PLAYLIST_EVERY:
                        continue
                    try:
                        found += await channel_svc.sync_channel(ch.id)
                        checked += 1
                    except Throttled:
                        log.warning("throttled; stopping RSS round")
                        run.summary = "Stopped early: YouTube is throttling"
                        return
                    except YtdlpError as e:
                        log.warning("playlist sync failed", channel_id=ch.id, error=str(e))
                    await asyncio.sleep(random.uniform(0.5, 2.0))
                    continue
                try:
                    entries = await fetch_feed(client, ch.id)
                except FeedUnavailable as e:
                    failed += 1
                    log.info("feed unavailable", channel_id=ch.id, reason=str(e))
                    continue
                checked += 1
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
                        run.summary = "Stopped early: YouTube is throttling"
                        return
                    except YtdlpError as e:
                        log.warning("sync after RSS failed", channel_id=ch.id, error=str(e))
                await asyncio.sleep(random.uniform(0.5, 2.0))
    finally:
        _running.discard("rss")
        if found:
            queue.wake()
        run.summary = run.summary or (
            f"{checked} feed(s) checked, {found} new video(s) queued"
            + (f", {failed} feed(s) unavailable" if failed else "")
        )
        log.info("rss round finished", queued=found, feed_failures=failed)


async def full_sync(force: bool = False) -> None:
    """Rare full listing per channel: catches what RSS missed, title changes, ended lives."""
    if "sync" in _running:
        return
    _running.add("sync")
    try:
        with jobs.track("full_sync") as run:
            await _full_sync(run, force)
    finally:
        _running.discard("sync")


async def _full_sync(run: jobs.Run, force: bool) -> None:
    with session_scope() as s:
        app = settings_svc.load_settings(s)
    due_after = timedelta(hours=app.full_sync_hours)
    done: set[str] = set()
    try:
        # Loop so channels added (or imported) during a long round get their first sync too.
        while True:
            now = utcnow()
            due = [
                ch
                for ch in _active_channels(synced_only=False)
                if ch.id not in done
                and (
                    force
                    or not ch.initial_sync_done
                    or not ch.last_sync_at
                    or now - ch.last_sync_at >= due_after
                )
            ]
            if not due:
                break
            for ch in due:
                done.add(ch.id)
                await sync_one(ch.id)
                if not ch.last_meta_at or now - ch.last_meta_at > META_REFRESH:
                    try:
                        await channel_svc.refresh_metadata(ch.id)
                    except Throttled:
                        raise
                    except YtdlpError as e:
                        log.warning("metadata refresh failed", channel_id=ch.id, error=str(e))
                await asyncio.sleep(random.uniform(2, 6))
            force = False
        run.summary = f"{len(done)} channel(s) synced"
    except Throttled:
        log.warning("throttled; stopping full sync round")
        run.summary = f"Stopped after {len(done)} channel(s): YouTube is throttling"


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
