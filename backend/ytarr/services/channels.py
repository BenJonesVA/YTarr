"""Adding channels, syncing their video lists, and deciding what gets downloaded."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from sqlmodel import Session, select

from ytarr.db.models import BackfillMode, Channel, Video, VideoKind, VideoStatus, utcnow
from ytarr.db.session import session_scope
from ytarr.logs import get_logger
from ytarr.services import activity, library, naming
from ytarr.services import settings as settings_svc
from ytarr.services.filters import FilterSettings, skip_reason
from ytarr.services.settings import AppSettings
from ytarr.services.youtube_urls import (
    is_channel_id,
    is_video_id,
    parse_channel_input,
)
from ytarr.services.ytdlp import YtdlpError, run_op

log = get_logger(__name__)
TABS = ("videos", "shorts", "streams")
_sync_locks: dict[str, asyncio.Lock] = {}


class ChannelExists(Exception):
    def __init__(self, channel: Channel):
        super().__init__(f"Already subscribed to {channel.name}")
        self.channel = channel


@dataclass(frozen=True)
class Effective:
    max_height: int
    container: str
    filters: FilterSettings


def effective(channel: Channel, app: AppSettings) -> Effective:
    def pick(v: Any, default: Any) -> Any:
        return default if v is None else v

    return Effective(
        max_height=pick(channel.max_height, app.max_height),
        container=pick(channel.container, app.container),
        filters=FilterSettings(
            include_shorts=pick(channel.include_shorts, app.include_shorts),
            include_lives=pick(channel.include_lives, app.include_lives),
            title_include=channel.title_include or app.title_include,
            title_exclude=channel.title_exclude or app.title_exclude,
        ),
    )


# ---- adding ----


async def resolve(raw: str) -> dict[str, Any]:
    ref = parse_channel_input(raw)
    meta = await run_op(
        "channel_info", url=ref.ytdlp_url, is_video=ref.kind == "video", timeout=120
    )
    if not meta.get("id") or not is_channel_id(meta["id"]) or not meta.get("name"):
        raise YtdlpError("yt-dlp did not return a valid channel for that URL")
    return meta


async def add_channel(
    raw: str, backfill_mode: BackfillMode = BackfillMode.NONE, backfill_value: str | None = None
) -> Channel:
    meta = await resolve(raw)
    with session_scope() as s:
        if existing := s.get(Channel, meta["id"]):
            raise ChannelExists(existing)
        app = settings_svc.load_settings(s)
        ch = Channel(
            id=meta["id"],
            name=meta["name"],
            handle=meta.get("handle"),
            description=meta.get("description") or "",
            folder_name=naming.channel_folder(meta["name"], meta["id"]),
            avatar_url=meta.get("avatar_url"),
            banner_url=meta.get("banner_url"),
            backfill_mode=backfill_mode,
            backfill_value=backfill_value,
            last_meta_at=utcnow(),
        )
        s.add(ch)
        activity.record(s, "channel", f"Subscribed to {ch.name}", channel_id=ch.id)
    await save_channel_images(ch, app)
    return ch


async def save_channel_images(ch: Channel, app: AppSettings) -> None:
    d = library.channel_dir(ch, app)
    # "=s0" asks for the original size; cap avatars at a sane poster size.
    avatar = ch.avatar_url.replace("=s0", "=s1000") if ch.avatar_url else None
    has_avatar = await library.save_image(avatar, d / "show.jpg")
    has_banner = await library.save_image(ch.banner_url, d / "background.jpg")
    with session_scope() as s:
        row = s.get(Channel, ch.id)
        if row:
            row.has_avatar = has_avatar or row.has_avatar
            row.has_banner = has_banner or row.has_banner
            s.add(row)


async def refresh_metadata(channel_id: str) -> None:
    meta = await run_op(
        "channel_info", url=f"https://www.youtube.com/channel/{channel_id}", timeout=120
    )
    with session_scope() as s:
        ch = s.get(Channel, channel_id)
        if not ch:
            return
        ch.name = meta.get("name") or ch.name
        ch.handle = meta.get("handle") or ch.handle
        ch.description = meta.get("description") or ch.description
        ch.avatar_url = meta.get("avatar_url") or ch.avatar_url
        ch.banner_url = meta.get("banner_url") or ch.banner_url
        ch.last_meta_at = utcnow()
        s.add(ch)
        app = settings_svc.load_settings(s)
    await save_channel_images(ch, app)


# ---- syncing ----


def _entry_kind(tab: str, e: dict[str, Any]) -> VideoKind:
    live = e.get("live_status")
    if live == "is_upcoming":
        return VideoKind.UPCOMING
    if tab == "shorts":
        return VideoKind.SHORT
    if tab == "streams" or live in ("is_live", "was_live", "post_live"):
        return VideoKind.LIVE
    return VideoKind.VIDEO


def _entry_published(e: dict[str, Any]) -> datetime | None:
    if e.get("timestamp"):
        return datetime.fromtimestamp(int(e["timestamp"]), UTC)
    if e.get("upload_date"):
        return datetime.strptime(e["upload_date"], "%Y%m%d").replace(tzinfo=UTC)
    return None


def _initial_limit(ch: Channel) -> int | None:
    if ch.backfill_mode in (BackfillMode.ALL, BackfillMode.SINCE):
        return None
    if ch.backfill_mode == BackfillMode.LAST_N:
        return max(50, int(ch.backfill_value or 0) * 2)
    return 50


async def sync_channel(channel_id: str, limit: int | None = 50) -> int:
    """List the channel's tabs and ingest them. Returns the number of newly queued videos."""
    lock = _sync_locks.setdefault(channel_id, asyncio.Lock())
    async with lock:
        with session_scope() as s:
            ch = s.get(Channel, channel_id)
            if ch is None:
                return 0
            initial = not ch.initial_sync_done
        if initial:
            limit = _initial_limit(ch)
        entries: list[tuple[str, dict[str, Any]]] = []
        for tab in TABS:
            try:
                res = await run_op(
                    "list_tab",
                    channel_id=channel_id,
                    tab=tab,
                    limit=limit,
                    timeout=1800 if limit is None else 300,
                )
            except YtdlpError as e:
                if "This channel does not exist" in str(e) or "terminated" in str(e).lower():
                    _mark_terminated(channel_id, str(e))
                    return 0
                raise
            entries += [(tab, e) for e in res["entries"] if is_video_id(e.get("id", ""))]
        with session_scope() as s:
            queued = ingest(s, channel_id, entries, initial=initial)
            ch = s.get(Channel, channel_id)
            assert ch is not None
            ch.initial_sync_done = True
            ch.last_sync_at = utcnow()
            ch.sync_error = None
            s.add(ch)
            if queued:
                activity.record(
                    s, "sync", f"{ch.name}: {queued} new video(s) queued", channel_id=ch.id
                )
        return queued


def _mark_terminated(channel_id: str, err: str) -> None:
    with session_scope() as s:
        ch = s.get(Channel, channel_id)
        if ch:
            ch.terminated, ch.paused, ch.sync_error = True, True, err[:500]
            s.add(ch)
            activity.record(
                s,
                "channel",
                f"{ch.name} no longer exists on YouTube; paused it",
                level="warning",
                channel_id=ch.id,
            )


def ingest(
    s: Session, channel_id: str, entries: list[tuple[str, dict[str, Any]]], *, initial: bool
) -> int:
    """Create/update Video rows from tab listings. Returns how many were newly queued.

    Existing rows keep their status, except videos skipped as 'upcoming' which are
    re-evaluated once they are released. Deleted/ignored videos are never touched."""
    ch = s.get(Channel, channel_id)
    assert ch is not None
    app = settings_svc.load_settings(s)
    eff = effective(ch, app)
    seen: dict[str, tuple[str, dict[str, Any]]] = {}
    for tab, e in entries:  # a live can appear in both videos and streams; streams wins
        if e["id"] not in seen or tab == "streams":
            seen[e["id"]] = (tab, e)
    existing = {
        v.id: v
        for v in s.exec(select(Video).where(Video.id.in_(list(seen)))).all()  # type: ignore[attr-defined]
    }
    new_candidates: list[Video] = []
    queued = 0
    for vid, (tab, e) in seen.items():
        kind = _entry_kind(tab, e)
        v = existing.get(vid)
        if v is not None:
            if v.channel_id != channel_id:
                continue
            v.title = e.get("title") or v.title
            v.duration = e.get("duration") or v.duration
            if (
                v.status == VideoStatus.SKIPPED
                and v.skip_reason == "upcoming"
                and kind != VideoKind.UPCOMING
            ):
                v.kind = kind
                reason = skip_reason(v.title, kind, eff.filters)
                v.status, v.skip_reason = (
                    (VideoStatus.SKIPPED, reason) if reason else (VideoStatus.QUEUED, None)
                )
                queued += v.status == VideoStatus.QUEUED
            elif v.status in (VideoStatus.SKIPPED, VideoStatus.QUEUED, VideoStatus.DISCOVERED):
                v.kind = kind
            s.add(v)
            continue
        v = Video(
            id=vid,
            channel_id=channel_id,
            title=e.get("title") or "",
            kind=kind,
            duration=e.get("duration"),
            published_at=_entry_published(e),
        )
        reason = skip_reason(v.title, kind, eff.filters)
        if reason:
            v.status, v.skip_reason = VideoStatus.SKIPPED, reason
        elif initial:
            new_candidates.append(v)
        else:
            v.status = VideoStatus.QUEUED
            queued += 1
        s.add(v)
    if initial:
        queued += _apply_backfill(ch, new_candidates)
    return queued


def _apply_backfill(ch: Channel, candidates: list[Video]) -> int:
    epoch = datetime.min.replace(tzinfo=UTC)
    candidates.sort(key=lambda v: v.published_at or epoch, reverse=True)
    mode = ch.backfill_mode
    keep: set[str] = set()
    if mode == BackfillMode.ALL:
        keep = {v.id for v in candidates}
    elif mode == BackfillMode.LAST_N:
        keep = {v.id for v in candidates[: max(int(ch.backfill_value or 0), 0)]}
    elif mode == BackfillMode.SINCE and ch.backfill_value:
        since = datetime.combine(date.fromisoformat(ch.backfill_value), datetime.min.time(), UTC)
        keep = {v.id for v in candidates if v.published_at and v.published_at >= since}
    for v in candidates:
        if v.id in keep:
            v.status = VideoStatus.QUEUED
        else:
            v.status, v.skip_reason = VideoStatus.SKIPPED, "before subscription"
    return len(keep)
