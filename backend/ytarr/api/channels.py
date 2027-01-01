from __future__ import annotations

import contextlib
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import delete as sa_delete
from sqlalchemy import func
from sqlmodel import Session, col, select

from ytarr.auth import require_perm, require_user
from ytarr.db.models import BackfillMode, Channel, SourceKind, Video, VideoKind, VideoStatus
from ytarr.db.session import get_session, session_scope
from ytarr.logs import get_logger
from ytarr.permissions import Perm
from ytarr.services import activity, cleanup, imports, library, naming, poller, watching
from ytarr.services import channels as channel_svc
from ytarr.services import settings as settings_svc
from ytarr.services import stats as stats_svc
from ytarr.services.filters import InvalidPattern, validate_pattern
from ytarr.services.queue import queue
from ytarr.services.youtube_urls import InvalidChannelInput
from ytarr.services.ytdlp import Throttled, YtdlpError
from ytarr.tasks import spawn

log = get_logger(__name__)
router = APIRouter(prefix="/api/channels", tags=["channels"], dependencies=[Depends(require_user)])
admin = [Depends(require_perm(Perm.CHANNELS))]  # others may only look


def check_backfill(mode: BackfillMode | None, value: str | None) -> None:
    if mode == BackfillMode.LAST_N and not (
        (value or "").isdigit() and 1 <= int(value or 0) <= 5000
    ):
        raise ValueError("last N needs a number between 1 and 5000")
    if mode == BackfillMode.SINCE:
        try:
            date.fromisoformat(value or "")
        except ValueError as e:
            raise ValueError("'since' needs a date like 2026-01-31") from e


class AddChannel(BaseModel):
    url: str = Field(min_length=1, max_length=500)
    kind: SourceKind = SourceKind.CHANNEL
    backfill_mode: BackfillMode = BackfillMode.NONE
    backfill_value: str | None = None

    @model_validator(mode="after")
    def _check(self) -> AddChannel:
        check_backfill(self.backfill_mode, self.backfill_value)
        return self


OVERRIDES = (
    "max_height",
    "container",
    "include_shorts",
    "include_lives",
    "title_include",
    "title_exclude",
    "min_minutes",
    "max_minutes",
    "sponsorblock",
)


class ChannelPatch(BaseModel):
    paused: bool | None = None
    member: bool | None = None
    ignore_watching: bool | None = None
    followed: bool | None = None
    max_height: int | None = Field(None, ge=144, le=4320)
    container: str | None = Field(None, pattern="^(mp4|mkv)$")
    include_shorts: bool | None = None
    include_lives: bool | None = None
    title_include: str | None = None
    title_exclude: str | None = None
    min_minutes: int | None = Field(None, ge=0, le=6000)
    max_minutes: int | None = Field(None, ge=0, le=6000)
    sponsorblock: str | None = Field(None, pattern="^(off|mark|remove)$")
    backfill_mode: BackfillMode | None = None
    backfill_value: str | None = None
    clear: list[str] = Field(default_factory=list, description="override fields to reset")

    @model_validator(mode="after")
    def _check(self) -> ChannelPatch:
        if self.backfill_mode is not None:
            check_backfill(self.backfill_mode, self.backfill_value)
        if bad := set(self.clear) - set(OVERRIDES):
            raise ValueError(f"can't clear {', '.join(sorted(bad))}")
        return self


class ImportChannel(BaseModel):
    id: str = Field(pattern=r"^UC[\w-]{22}$")
    name: str = Field(min_length=1, max_length=200)


class ImportBody(BaseModel):
    channels: list[ImportChannel] = Field(min_length=1, max_length=imports.MAX_ROWS)
    backfill_mode: BackfillMode = BackfillMode.NONE
    backfill_value: str | None = None

    @model_validator(mode="after")
    def _check(self) -> ImportBody:
        check_backfill(self.backfill_mode, self.backfill_value)
        return self


def _stats(s: Session) -> dict[str, dict[str, Any]]:
    rows = s.exec(
        select(Video.channel_id, Video.status, func.count(), func.sum(Video.size_bytes)).group_by(
            Video.channel_id, Video.status
        )
    ).all()
    downloaded = Video.status == VideoStatus.DOWNLOADED
    last = dict(
        s.exec(
            select(Video.channel_id, func.max(Video.published_at))
            .where(downloaded)
            .group_by(Video.channel_id)
        ).all()
    )
    # Newest upload YTarr has seen on YouTube, downloaded or not.
    seen = dict(
        s.exec(
            select(Video.channel_id, func.max(Video.published_at))
            .where(Video.kind != VideoKind.UPCOMING)
            .group_by(Video.channel_id)
        ).all()
    )
    # The newest downloaded video, for the card's thumbnail (SQLite returns the row of the max).
    latest = {
        cid: vid
        for cid, vid, _ in s.exec(
            select(Video.channel_id, Video.id, func.max(Video.published_at))
            .where(downloaded)
            .group_by(Video.channel_id)
        ).all()
    }
    unwatched = dict(
        s.exec(
            select(Video.channel_id, func.count())
            .where(
                downloaded,
                watching.TRACKED,
                (col(Video.plex_views).is_(None)) | (Video.plex_views == 0),
            )
            .group_by(Video.channel_id)
        ).all()
    )
    out: dict[str, dict[str, Any]] = {}
    for cid, st, n, size in rows:
        d = out.setdefault(
            cid,
            {
                **_EMPTY,
                "counts": {},
                "last_upload": last.get(cid),
                "last_seen_upload": seen.get(cid),
                "latest_video_id": latest.get(cid),
                "unwatched": unwatched.get(cid, 0),
            },
        )
        d["counts"][st] = n
        if st == VideoStatus.DOWNLOADED:
            d["size_bytes"] += size or 0
    return out


_EMPTY: dict[str, Any] = {
    "counts": {},
    "size_bytes": 0,
    "last_upload": None,
    "last_seen_upload": None,
    "latest_video_id": None,
    "unwatched": 0,
}


def _dto(ch: Channel, stats: dict[str, Any] | None = None) -> dict[str, Any]:
    d = ch.model_dump(exclude={"avatar_url", "banner_url"})
    d.update(stats or {**_EMPTY, "counts": {}})
    d["listing_all"] = ch.id in channel_svc.LISTING_ALL
    return d


@router.get("")
def list_channels(s: Session = Depends(get_session)) -> list[dict[str, Any]]:
    stats = _stats(s)
    chans = s.exec(select(Channel).order_by(func.lower(Channel.name))).all()
    return [_dto(c, stats.get(c.id)) for c in chans]


@router.post("", status_code=201, dependencies=admin)
async def add_channel(body: AddChannel) -> dict[str, Any]:
    try:
        playlist = body.kind == SourceKind.PLAYLIST
        add = channel_svc.add_playlist if playlist else channel_svc.add_channel
        ch = await add(body.url, body.backfill_mode, body.backfill_value)
    except InvalidChannelInput as e:
        raise HTTPException(422, str(e)) from e
    except channel_svc.ChannelExists as e:
        raise HTTPException(409, str(e)) from e
    except Throttled as e:
        raise HTTPException(503, str(e)) from e
    except YtdlpError as e:
        what = "playlist" if body.kind == SourceKind.PLAYLIST else "channel"
        raise HTTPException(502, f"Couldn't look up that {what}: {e.classified.summary}") from e
    spawn(poller.sync_one(ch.id))
    return _dto(ch)


@router.post("/import/parse", dependencies=admin)
async def import_parse(file: UploadFile, s: Session = Depends(get_session)) -> dict[str, Any]:
    """Read a Takeout subscriptions.csv and say which channels are new. Adds nothing."""
    data = await file.read(2 * 1024 * 1024 + 1)
    if len(data) > 2 * 1024 * 1024:
        raise HTTPException(413, "File is larger than 2 MB")
    try:
        rows = imports.parse_subscriptions(data)
    except imports.InvalidImport as e:
        raise HTTPException(422, str(e)) from e
    have = set(s.exec(select(Channel.id)).all())
    return {"channels": [{"id": r.id, "name": r.name, "subscribed": r.id in have} for r in rows]}


@router.post("/import", status_code=202, dependencies=admin)
def import_channels(body: ImportBody, s: Session = Depends(get_session)) -> dict[str, int]:
    """Subscribe to many channels at once. Rows are created straight away from the file's
    names; the background sync then fetches each channel's details, artwork and videos,
    one channel at a time with pauses so YouTube isn't hammered."""
    have = set(s.exec(select(Channel.id)).all())
    added = 0
    for c in body.channels:
        if c.id in have:
            continue
        have.add(c.id)
        s.add(
            Channel(
                id=c.id,
                name=c.name,
                folder_name=naming.channel_folder(c.name, c.id),
                backfill_mode=body.backfill_mode,
                backfill_value=body.backfill_value,
            )
        )
        added += 1
    if added:
        activity.record(s, "import", f"Imported {added} channel(s); syncing them in the background")
    s.commit()
    if added:
        spawn(poller.full_sync())
    return {"added": added, "skipped": len(body.channels) - added}


@router.get("/{channel_id}/stats")
def channel_stats(channel_id: str, s: Session = Depends(get_session)) -> dict[str, Any]:
    s.get(Channel, channel_id) or _404()
    return stats_svc.channel(s, channel_id)


@router.get("/{channel_id}")
def get_channel(channel_id: str, s: Session = Depends(get_session)) -> dict[str, Any]:
    ch = s.get(Channel, channel_id) or _404()
    return _dto(ch, _stats(s).get(ch.id))


@router.patch("/{channel_id}", dependencies=admin)
def patch_channel(
    channel_id: str, body: ChannelPatch, s: Session = Depends(get_session)
) -> dict[str, Any]:
    """Save channel options. The reply's ``changes`` previews what applying them to videos that
    are already known would do; nothing changes for existing videos until /apply."""
    ch = s.get(Channel, channel_id) or _404()
    try:
        validate_pattern(body.title_include)
        validate_pattern(body.title_exclude)
    except InvalidPattern as e:
        raise HTTPException(422, str(e)) from e
    follows = body.followed and not ch.followed
    ignored = ch.ignore_watching
    for k, v in body.model_dump(exclude={"clear"}, exclude_unset=True).items():
        if v is not None or k == "backfill_value":
            setattr(ch, k, v)
    for k in body.clear:
        setattr(ch, k, None)
    if follows:  # first sync as a new subscription: its back catalogue follows the backfill
        ch.initial_sync_done = False
        activity.record(s, "channel", f"Subscribed to {ch.name}", channel_id=ch.id)
    s.add(ch)
    s.commit()
    queue.wake()
    if ch.ignore_watching != ignored:
        cleanup.refresh_marks()  # rules about watching match differently now
    if follows:
        spawn(poller.sync_one(ch.id))
    return _dto(ch, _stats(s).get(ch.id)) | {"changes": _preview(s, ch.id)}


def _preview(s: Session, channel_id: str) -> dict[str, Any]:
    changes = channel_svc.plan_changes(s, channel_id)
    to_queue = [c for c in changes if c.to == VideoStatus.QUEUED]
    to_skip = [c for c in changes if c.to == VideoStatus.SKIPPED]
    return {
        "queue": len(to_queue),
        "skip": len([c for c in to_skip if c.video.status != VideoStatus.SKIPPED]),
        "reclassify": len([c for c in to_skip if c.video.status == VideoStatus.SKIPPED]),
        "queue_examples": [c.video.title for c in to_queue[:5]],
        "skip_examples": [c.video.title for c in to_skip if c.video.status != VideoStatus.SKIPPED][
            :5
        ],
        "needs_listing": channel_svc.needs_deeper_listing(s, channel_id),
    }


@router.get("/{channel_id}/changes", dependencies=admin)
def preview_changes(channel_id: str, s: Session = Depends(get_session)) -> dict[str, Any]:
    s.get(Channel, channel_id) or _404()
    return _preview(s, channel_id)


@router.post("/{channel_id}/apply", dependencies=admin)
def apply_changes(channel_id: str, s: Session = Depends(get_session)) -> dict[str, Any]:
    """Re-apply the channel's filters and backfill to videos already found. If the backfill
    reaches further back than what was listed, list the channel deeper first (background)."""
    ch = s.get(Channel, channel_id) or _404()
    if ch.followed and not ch.initial_sync_done:
        raise HTTPException(409, "Wait for the channel's first sync to finish")
    if channel_svc.needs_deeper_listing(s, channel_id):
        spawn(_rescan(channel_id))
        return {"queued": 0, "rescanning": True}
    changes = _preview(s, channel_id)
    queued = channel_svc.apply_changes(s, channel_id)
    if queued or changes["skip"]:
        activity.record(
            s,
            "channel",
            f"{ch.name}: applied settings; {queued} queued, {changes['skip']} unqueued",
            channel_id=ch.id,
        )
    s.commit()
    queue.wake()
    return {"queued": queued, "unqueued": changes["skip"], "rescanning": False}


@router.post("/{channel_id}/list-all", status_code=202, dependencies=admin)
def list_all(channel_id: str, s: Session = Depends(get_session)) -> dict[str, bool]:
    """Find every video the channel has ever posted (background). Nothing new is queued
    except uploads newer than any already known; the rest can be downloaded by hand."""
    ch = s.get(Channel, channel_id) or _404()
    if ch.followed and not ch.initial_sync_done:
        raise HTTPException(409, "Wait for the channel's first sync to finish")
    if ch.terminated:
        raise HTTPException(409, "This channel no longer exists on YouTube")
    if channel_id not in channel_svc.LISTING_ALL:
        spawn(_list_all(channel_id))
    return {"listing_all": True}


async def _list_all(channel_id: str) -> None:
    await channel_svc.list_catalog(channel_id)
    queue.wake()


async def _rescan(channel_id: str) -> None:
    try:
        n = await channel_svc.sync_channel(channel_id, rescan=True)
        if n:
            queue.wake()
    except YtdlpError as e:
        log.warning("rescan failed", channel_id=channel_id, error=str(e))
        with session_scope() as s:
            row = s.get(Channel, channel_id)
            if row:
                row.sync_error = e.classified.summary
                s.add(row)


@router.delete("/{channel_id}", dependencies=admin)
def delete_channel(
    channel_id: str, delete_files: bool = False, s: Session = Depends(get_session)
) -> dict[str, Any]:
    ch = s.get(Channel, channel_id) or _404()
    videos = s.exec(select(Video).where(Video.channel_id == channel_id)).all()
    for v in videos:
        queue.cancel(v.id)
    freed = 0
    if delete_files:
        app = settings_svc.load_settings(s)
        for v in videos:
            freed += library.delete_files(v)
        cdir = library.channel_dir(ch, app)
        for name in ("show.jpg", "background.jpg"):
            (cdir / name).unlink(missing_ok=True)
        for d in sorted(cdir.glob("Season */"), reverse=True):
            with contextlib.suppress(OSError):
                d.rmdir()
        with contextlib.suppress(OSError):
            cdir.rmdir()
    # Videos first, flushed on their own: there is no ORM relationship to order these deletes,
    # and SQLite enforces the foreign key.
    s.exec(sa_delete(Video).where(Video.channel_id == channel_id))  # type: ignore[call-overload]
    s.flush()
    s.delete(ch)
    activity.record(
        s,
        "channel",
        f"Unsubscribed from {ch.name}"
        + (f" and deleted {freed / 1e9:.1f} GB of files" if delete_files and freed else ""),
    )
    s.commit()
    return {"ok": True, "freed_bytes": freed}


@router.post("/{channel_id}/sync", status_code=202, dependencies=admin)
def sync_channel(channel_id: str, s: Session = Depends(get_session)) -> dict[str, bool]:
    ch = s.get(Channel, channel_id) or _404()
    if not ch.followed:
        raise HTTPException(409, f"Follow {ch.name} first to check it for new videos")
    spawn(poller.sync_one(channel_id))
    return {"ok": True}


@router.get("/{channel_id}/avatar")
def avatar(channel_id: str, s: Session = Depends(get_session)) -> FileResponse:
    ch = s.get(Channel, channel_id) or _404()
    p = library.channel_dir(ch, settings_svc.load_settings(s)) / "show.jpg"
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})


@router.get("/{channel_id}/videos")
def channel_videos(
    channel_id: str,
    status: VideoStatus | None = None,
    kind: VideoKind | None = None,
    q: str | None = Query(None, max_length=200),
    hide_skipped: bool = False,
    missing: bool = Query(False, description="Only videos that aren't downloaded"),
    limit: int = Query(100, le=500),
    offset: int = 0,
    s: Session = Depends(get_session),
) -> dict[str, Any]:
    query = select(Video).where(Video.channel_id == channel_id)
    if status:
        query = query.where(Video.status == status)
    if kind:
        query = query.where(Video.kind == kind)
    if hide_skipped:
        query = query.where(Video.status != VideoStatus.SKIPPED)
    if missing:
        query = query.where(
            Video.status != VideoStatus.DOWNLOADED, Video.kind != VideoKind.UPCOMING
        )
    if q and q.strip():
        term = q.strip()
        query = query.where(
            Video.title.contains(term, autoescape=True)  # type: ignore[attr-defined]
            | (Video.id == term)
        )
    q_ = query
    total = s.exec(select(func.count()).select_from(q_.subquery())).one()
    ignored = watching.ignored(s)
    rows = s.exec(q_.order_by(Video.published_at.desc()).offset(offset).limit(limit)).all()  # type: ignore[union-attr]
    return {"total": total, "items": [video_dto(v, ignored) for v in rows]}


def video_dto(v: Video, ignored: set[str]) -> dict[str, Any]:
    """``ignored``: channels whose watch state is hidden (``watching.ignored``)."""
    d = v.model_dump(exclude={"description", "files"})
    d["ignore_watching"] = v.channel_id in ignored
    if d["ignore_watching"]:
        d.update(plex_views=None, plex_last_viewed_at=None, view_offset=None)
    return d


def _404() -> Any:
    raise HTTPException(404, "Not found")
