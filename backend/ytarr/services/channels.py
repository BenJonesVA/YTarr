"""Adding channels and playlists, syncing their video lists, and deciding what gets downloaded.

A followed playlist is a Channel row with kind PLAYLIST: its own folder and Plex show, synced
by listing the playlist instead of a channel's tabs."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import func
from sqlmodel import Session, select

from ytarr.db.models import (
    BackfillMode,
    Channel,
    SourceKind,
    Video,
    VideoKind,
    VideoStatus,
    utcnow,
)
from ytarr.db.session import session_scope
from ytarr.logs import get_logger
from ytarr.services import activity, library, naming
from ytarr.services import settings as settings_svc
from ytarr.services.filters import MEMBERS_ONLY, FilterSettings, skip_reason
from ytarr.services.settings import AppSettings
from ytarr.services.youtube_urls import (
    is_channel_id,
    is_playlist_id,
    is_video_id,
    parse_channel_input,
    parse_playlist_input,
)
from ytarr.services.ytdlp import YtdlpError, run_op

log = get_logger(__name__)
TABS = ("videos", "shorts", "streams")
_sync_locks: dict[str, asyncio.Lock] = {}


class ChannelExists(Exception):
    def __init__(self, channel: Channel):
        what = "following" if channel.kind == SourceKind.PLAYLIST else "subscribed to"
        super().__init__(f"Already {what} {channel.name}")
        self.channel = channel


@dataclass(frozen=True)
class Effective:
    max_height: int
    container: str
    filters: FilterSettings
    sponsorblock: str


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
            min_minutes=pick(channel.min_minutes, app.min_minutes),
            max_minutes=pick(channel.max_minutes, app.max_minutes),
            member=channel.member,
        ),
        sponsorblock=pick(channel.sponsorblock, app.sponsorblock),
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


async def resolve_playlist(raw: str) -> dict[str, Any]:
    """A playlist's details (not its videos) from a link or id."""
    pid = parse_playlist_input(raw)
    meta = await run_op("playlist", playlist_id=pid, limit=0, timeout=120)
    if not is_playlist_id(meta.get("id") or "") or not meta.get("name"):
        raise YtdlpError("yt-dlp did not return a playlist for that link")
    return meta


async def add_playlist(
    raw: str, backfill_mode: BackfillMode = BackfillMode.NONE, backfill_value: str | None = None
) -> Channel:
    meta = await resolve_playlist(raw)
    with session_scope() as s:
        if existing := s.get(Channel, meta["id"]):
            raise ChannelExists(existing)
        app = settings_svc.load_settings(s)
        ch = Channel(
            id=meta["id"],
            kind=SourceKind.PLAYLIST,
            name=meta["name"],
            handle=meta.get("handle"),
            owner_name=meta.get("owner_name"),
            description=meta.get("description") or "",
            folder_name=naming.channel_folder(meta["name"], meta["id"]),
            avatar_url=meta.get("thumb"),
            backfill_mode=backfill_mode,
            backfill_value=backfill_value,
            last_meta_at=utcnow(),
        )
        s.add(ch)
        activity.record(s, "channel", f"Following the playlist {ch.name}", channel_id=ch.id)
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
    if is_playlist_id(channel_id):
        meta = await run_op("playlist", playlist_id=channel_id, limit=0, timeout=120)
        meta["avatar_url"] = meta.get("thumb")
    else:
        meta = await run_op(
            "channel_info", url=f"https://www.youtube.com/channel/{channel_id}", timeout=120
        )
    with session_scope() as s:
        ch = s.get(Channel, channel_id)
        if not ch:
            return
        ch.owner_name = meta.get("owner_name") or ch.owner_name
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


LISTING_ALL: set[str] = set()  # channels whose whole back catalogue is being listed


async def sync_channel(
    channel_id: str, limit: int | None = 50, *, rescan: bool = False, catalog: bool = False
) -> int:
    """List the channel's tabs and ingest them. Returns the number of newly queued videos.

    ``rescan`` lists as deep as the backfill setting needs, files every newly found video as
    'before subscription', then re-applies the channel's settings to all of its videos.
    ``catalog`` lists every video the channel has so they can be downloaded by hand: older
    ones found are filed as 'before subscription' and nothing already known changes."""
    lock = _sync_locks.setdefault(channel_id, asyncio.Lock())
    async with lock:
        with session_scope() as s:
            ch = s.get(Channel, channel_id)
            if ch is None:
                return 0
            initial = not ch.initial_sync_done
            followed = ch.followed
            playlist = ch.kind == SourceKind.PLAYLIST
        if playlist:
            # Playlists aren't newest-first, so they are always listed whole.
            entries = await _list_playlist(channel_id)
            if entries is None:
                return 0
            with session_scope() as s:
                if rescan and not initial:
                    ingest(s, channel_id, entries, initial=False, defer_backfill=True)
                    s.flush()
                    queued = apply_changes(s, channel_id)
                else:
                    queued = ingest(s, channel_id, entries, initial=initial)
                return _synced(s, channel_id, queued, listed_all=True)
        if not followed:  # only listed, for picking videos by hand
            limit = None if catalog else 50
        elif catalog and not initial:
            limit = None
        elif initial or rescan:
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
            if not followed:
                ingest(s, channel_id, entries, initial=False, defer_backfill=True)
                queued = 0
            elif catalog and not initial:
                queued = _ingest_catalog(s, channel_id, entries)
            elif rescan and not initial:
                ingest(s, channel_id, entries, initial=False, defer_backfill=True)
                s.flush()
                queued = apply_changes(s, channel_id)
            else:
                queued = ingest(s, channel_id, entries, initial=initial)
            return _synced(s, channel_id, queued, listed_all=limit is None)


def _synced(s: Session, channel_id: str, queued: int, *, listed_all: bool) -> int:
    ch = s.get(Channel, channel_id)
    assert ch is not None
    # An unfollowed channel's first real sync waits until someone follows it.
    ch.initial_sync_done = ch.initial_sync_done or ch.followed
    ch.last_sync_at = utcnow()
    if listed_all:
        ch.listed_all_at = ch.last_sync_at
    ch.sync_error = None
    s.add(ch)
    if queued:
        activity.record(s, "sync", f"{ch.name}: {queued} new video(s) queued", channel_id=ch.id)
    return queued


async def _list_playlist(playlist_id: str) -> list[tuple[str, dict[str, Any]]] | None:
    """Every video in the playlist, or None if the playlist is gone (it is then paused)."""
    try:
        res = await run_op("playlist", playlist_id=playlist_id, limit=None, timeout=1800)
    except YtdlpError as e:
        if "does not exist" in str(e) or "playlist is private" in str(e).lower():
            _mark_terminated(playlist_id, str(e))
            return None
        raise
    return [("videos", e) for e in res["entries"] if is_video_id(e.get("id", ""))]


def _ingest_catalog(s: Session, channel_id: str, entries: list[tuple[str, dict[str, Any]]]) -> int:
    """Ingest a full listing. Uploads newer than anything known are new videos and go through
    the usual rules; the rest are back catalogue, filed as skipped so only a person queues them."""
    newest = s.exec(
        select(Video.published_at)
        .where(Video.channel_id == channel_id, Video.published_at.is_not(None))  # type: ignore[union-attr]
        .order_by(Video.published_at.desc())  # type: ignore[union-attr]
        .limit(1)
    ).first()
    fresh = [
        (tab, e)
        for tab, e in entries
        if newest is not None and (p := _entry_published(e)) is not None and p > newest
    ]
    fresh_ids = {e["id"] for _, e in fresh}
    old = [(tab, e) for tab, e in entries if e["id"] not in fresh_ids]
    ingest(s, channel_id, old, initial=False, defer_backfill=True)
    return ingest(s, channel_id, fresh, initial=False)


async def list_catalog(channel_id: str) -> None:
    """Background task: list every video on the channel (see ``sync_channel``)."""
    if channel_id in LISTING_ALL:
        return
    LISTING_ALL.add(channel_id)
    try:
        await sync_channel(channel_id, catalog=True)
    except YtdlpError as e:
        log.warning("catalogue listing failed", channel_id=channel_id, error=str(e))
        with session_scope() as s:
            ch = s.get(Channel, channel_id)
            if ch:
                ch.sync_error = e.classified.summary
                s.add(ch)
    finally:
        LISTING_ALL.discard(channel_id)


def _mark_terminated(channel_id: str, err: str) -> None:
    with session_scope() as s:
        ch = s.get(Channel, channel_id)
        if ch:
            ch.terminated, ch.paused, ch.sync_error = True, True, err[:500]
            s.add(ch)
            activity.record(
                s,
                "channel",
                f"{ch.name} is gone from YouTube (or private now); paused it",
                level="warning",
                channel_id=ch.id,
            )


def ingest(
    s: Session,
    channel_id: str,
    entries: list[tuple[str, dict[str, Any]]],
    *,
    initial: bool,
    defer_backfill: bool = False,
) -> int:
    """Create/update Video rows from tab listings. Returns how many were newly queued.

    Existing rows keep their status, except videos skipped as 'upcoming' which are
    re-evaluated once they are released, and members-only ones that were made public.
    Automatically queued videos that turn out to be members-only are skipped unless you're a
    member. Deleted/ignored videos are never touched.
    With ``defer_backfill`` new videos are skipped as 'before subscription' so that
    ``apply_changes`` can decide afterwards."""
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
    playlist = ch.kind == SourceKind.PLAYLIST
    for vid, (tab, e) in seen.items():
        kind = _entry_kind(tab, e)
        members_only = e.get("availability") == "subscriber_only"
        v = existing.get(vid)
        if v is not None and v.channel_id != channel_id:
            if not (playlist and _claimable(v)):
                continue  # it lives under another channel or playlist already
            s.delete(v)  # only listed under its channel: the playlist takes it over
            s.flush()
            v = None
        if v is not None:
            v.title = e.get("title") or v.title
            v.duration = e.get("duration") or v.duration
            # Only a mark from an earlier listing can be lifted: a video that was skipped because
            # its download failed as members-only was never marked, and would just fail again.
            made_public = v.members_only and not members_only and not defer_backfill
            if members_only or made_public:
                v.members_only = members_only
            if (
                v.status == VideoStatus.SKIPPED
                and v.skip_reason == "upcoming"
                and kind != VideoKind.UPCOMING
            ):
                v.kind = kind
                reason = skip_reason(v.title, kind, eff.filters, v.duration, v.members_only)
                v.status, v.skip_reason = (
                    (VideoStatus.SKIPPED, reason) if reason else (VideoStatus.QUEUED, None)
                )
                queued += v.status == VideoStatus.QUEUED
            elif made_public and v.status == VideoStatus.SKIPPED and v.skip_reason == MEMBERS_ONLY:
                v.kind = kind
                reason = skip_reason(v.title, kind, eff.filters, v.duration)
                if reason is None and v.backlog and not _backfill_covers(ch, v):
                    reason = BEFORE_SUB
                v.status, v.skip_reason = (
                    (VideoStatus.SKIPPED, reason) if reason else (VideoStatus.QUEUED, None)
                )
                queued += v.status == VideoStatus.QUEUED
            elif (
                v.members_only
                and not ch.member
                and v.status == VideoStatus.QUEUED
                and v.priority == 0
            ):
                v.kind = kind
                v.status, v.skip_reason = VideoStatus.SKIPPED, MEMBERS_ONLY
                v.next_attempt_at, v.error = None, None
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
            backlog=initial or defer_backfill,
            members_only=members_only,
        )
        reason = skip_reason(v.title, kind, eff.filters, v.duration, members_only)
        if reason:
            v.status, v.skip_reason = VideoStatus.SKIPPED, reason
        elif defer_backfill:
            v.status, v.skip_reason = VideoStatus.SKIPPED, BEFORE_SUB
        elif initial:
            new_candidates.append(v)
        else:
            v.status = VideoStatus.QUEUED
            queued += 1
        s.add(v)
    if initial:
        queued += _apply_backfill(ch, new_candidates)
    return queued


def _claimable(v: Video) -> bool:
    """A video a playlist may take from the channel it was listed under: never fetched, and not
    something a person decided about."""
    return (
        v.status in (VideoStatus.SKIPPED, VideoStatus.DISCOVERED)
        and v.priority == 0
        and not v.files
        and v.file_path is None
    )


def _backfill_covers(ch: Channel, v: Video) -> bool:
    """Whether the backfill setting wants this older video by itself. "Latest N" ranks videos
    against each other, so it is left to ``plan_changes``."""
    if ch.backfill_mode == BackfillMode.SINCE and ch.backfill_value and v.published_at:
        return v.published_at.date() >= date.fromisoformat(ch.backfill_value)
    return ch.backfill_mode == BackfillMode.ALL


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
            v.status, v.skip_reason = VideoStatus.SKIPPED, BEFORE_SUB
    return len(keep)


# ---- re-applying settings to videos we already know about ----

BEFORE_SUB = "before subscription"
FILTER_REASONS = {
    "short",
    "livestream",
    "title filter",
    "too short",
    "too long",
    MEMBERS_ONLY,
    BEFORE_SUB,
}


@dataclass
class Change:
    video: Video
    to: VideoStatus
    reason: str | None


def plan_changes(s: Session, channel_id: str) -> list[Change]:
    """What the channel's current filters and backfill setting would change.

    Only touches videos the settings decide: skipped for a filter or for being older than the
    backfill window, and automatically queued ones. Downloaded, failed, deleted, ignored,
    upcoming and manually queued videos are left alone."""
    ch = s.get(Channel, channel_id)
    assert ch is not None
    eff = effective(ch, settings_svc.load_settings(s))
    rows = s.exec(
        select(Video).where(
            Video.channel_id == channel_id,
            Video.status.in_(  # type: ignore[attr-defined]
                [VideoStatus.SKIPPED, VideoStatus.QUEUED, VideoStatus.DOWNLOADED]
            ),
        )
    ).all()
    epoch = datetime.min.replace(tzinfo=UTC)
    rows = sorted(rows, key=lambda v: v.published_at or epoch, reverse=True)
    since = (
        datetime.combine(date.fromisoformat(ch.backfill_value), datetime.min.time(), UTC)
        if ch.backfill_mode == BackfillMode.SINCE and ch.backfill_value
        else None
    )
    last_n = int(ch.backfill_value or 0) if ch.backfill_mode == BackfillMode.LAST_N else 0
    rank = 0  # position among videos that pass the filters, newest first
    changes: list[Change] = []
    for v in rows:
        # The reason alone marks videos only found out to be members-only by trying them.
        members_only = v.members_only or v.skip_reason == MEMBERS_ONLY
        reason = skip_reason(v.title, v.kind, eff.filters, v.duration, members_only)
        if reason is None:
            rank += 1
        if v.status == VideoStatus.DOWNLOADED or reason == "upcoming":
            continue
        if v.status == VideoStatus.SKIPPED and v.skip_reason not in FILTER_REASONS:
            continue
        if v.status == VideoStatus.QUEUED and v.priority > 0:
            continue  # the user asked for this one
        if reason is None:
            new_upload = not v.backlog and v.skip_reason != BEFORE_SUB
            wanted = (
                new_upload
                or ch.backfill_mode == BackfillMode.ALL
                or (since is not None and v.published_at is not None and v.published_at >= since)
                or rank <= last_n
            )
            if not wanted:
                reason = BEFORE_SUB
        target = VideoStatus.QUEUED if reason is None else VideoStatus.SKIPPED
        if target != v.status or (target == VideoStatus.SKIPPED and reason != v.skip_reason):
            changes.append(Change(v, target, reason))
    return changes


def apply_changes(s: Session, channel_id: str) -> int:
    """Apply ``plan_changes``; returns how many videos were newly queued."""
    queued = 0
    for c in plan_changes(s, channel_id):
        c.video.status, c.video.skip_reason = c.to, c.reason
        if c.to == VideoStatus.QUEUED:
            c.video.attempts, c.video.next_attempt_at, c.video.error = 0, None, None
            queued += 1
        s.add(c.video)
    return queued


def needs_deeper_listing(s: Session, channel_id: str) -> bool:
    """True when the backfill setting reaches further back than the videos we have listed."""
    ch = s.get(Channel, channel_id)
    assert ch is not None
    if ch.backfill_mode in (BackfillMode.ALL, BackfillMode.SINCE):
        return True
    if ch.backfill_mode == BackfillMode.LAST_N:
        known = s.exec(select(func.count()).where(Video.channel_id == channel_id)).one()
        return known < _initial_limit(ch)  # type: ignore[operator]
    return False
