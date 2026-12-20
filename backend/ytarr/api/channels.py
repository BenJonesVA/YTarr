from __future__ import annotations

import asyncio
import contextlib
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func
from sqlmodel import Session, select

from ytarr.auth import require_user
from ytarr.db.models import BackfillMode, Channel, Video, VideoStatus
from ytarr.db.session import get_session
from ytarr.logs import get_logger
from ytarr.services import activity, library, poller
from ytarr.services import channels as channel_svc
from ytarr.services import settings as settings_svc
from ytarr.services.filters import InvalidPattern, validate_pattern
from ytarr.services.queue import queue
from ytarr.services.youtube_urls import InvalidChannelInput
from ytarr.services.ytdlp import Throttled, YtdlpError

log = get_logger(__name__)
router = APIRouter(prefix="/api/channels", tags=["channels"], dependencies=[Depends(require_user)])
_bg: set[asyncio.Task[Any]] = set()


def _spawn(coro: Any) -> None:
    t = asyncio.create_task(coro)
    _bg.add(t)
    t.add_done_callback(_bg.discard)


class AddChannel(BaseModel):
    url: str = Field(min_length=1, max_length=500)
    backfill_mode: BackfillMode = BackfillMode.NONE
    backfill_value: str | None = None

    @model_validator(mode="after")
    def _check(self) -> AddChannel:
        if self.backfill_mode == BackfillMode.LAST_N and not (
            (self.backfill_value or "").isdigit() and 1 <= int(self.backfill_value or 0) <= 5000
        ):
            raise ValueError("last N needs a number between 1 and 5000")
        if self.backfill_mode == BackfillMode.SINCE:
            try:
                date.fromisoformat(self.backfill_value or "")
            except ValueError as e:
                raise ValueError("'since' needs a date like 2026-01-31") from e
        return self


class ChannelPatch(BaseModel):
    paused: bool | None = None
    max_height: int | None = Field(None, ge=144, le=4320)
    container: str | None = Field(None, pattern="^(mp4|mkv)$")
    include_shorts: bool | None = None
    include_lives: bool | None = None
    title_include: str | None = None
    title_exclude: str | None = None
    clear: list[str] = Field(default_factory=list, description="override fields to reset")


def _stats(s: Session) -> dict[str, dict[str, Any]]:
    rows = s.exec(
        select(Video.channel_id, Video.status, func.count(), func.sum(Video.size_bytes)).group_by(
            Video.channel_id, Video.status
        )
    ).all()
    last = dict(
        s.exec(
            select(Video.channel_id, func.max(Video.published_at))
            .where(Video.status == VideoStatus.DOWNLOADED)
            .group_by(Video.channel_id)
        ).all()
    )
    out: dict[str, dict[str, Any]] = {}
    for cid, st, n, size in rows:
        d = out.setdefault(cid, {"counts": {}, "size_bytes": 0, "last_upload": last.get(cid)})
        d["counts"][st] = n
        if st == VideoStatus.DOWNLOADED:
            d["size_bytes"] += size or 0
    return out


def _dto(ch: Channel, stats: dict[str, Any] | None = None) -> dict[str, Any]:
    d = ch.model_dump(exclude={"avatar_url", "banner_url"})
    d.update(stats or {"counts": {}, "size_bytes": 0, "last_upload": None})
    return d


@router.get("")
def list_channels(s: Session = Depends(get_session)) -> list[dict[str, Any]]:
    stats = _stats(s)
    chans = s.exec(select(Channel).order_by(func.lower(Channel.name))).all()
    return [_dto(c, stats.get(c.id)) for c in chans]


@router.post("", status_code=201)
async def add_channel(body: AddChannel) -> dict[str, Any]:
    try:
        ch = await channel_svc.add_channel(body.url, body.backfill_mode, body.backfill_value)
    except InvalidChannelInput as e:
        raise HTTPException(422, str(e)) from e
    except channel_svc.ChannelExists as e:
        raise HTTPException(409, str(e)) from e
    except Throttled as e:
        raise HTTPException(503, str(e)) from e
    except YtdlpError as e:
        raise HTTPException(502, f"Couldn't look up that channel: {e.classified.summary}") from e
    _spawn(poller.sync_one(ch.id))
    return _dto(ch)


@router.get("/{channel_id}")
def get_channel(channel_id: str, s: Session = Depends(get_session)) -> dict[str, Any]:
    ch = s.get(Channel, channel_id) or _404()
    return _dto(ch, _stats(s).get(ch.id))


@router.patch("/{channel_id}")
def patch_channel(
    channel_id: str, body: ChannelPatch, s: Session = Depends(get_session)
) -> dict[str, Any]:
    ch = s.get(Channel, channel_id) or _404()
    try:
        validate_pattern(body.title_include)
        validate_pattern(body.title_exclude)
    except InvalidPattern as e:
        raise HTTPException(422, str(e)) from e
    for k, v in body.model_dump(exclude={"clear"}, exclude_unset=True).items():
        if v is not None:
            setattr(ch, k, v)
    for k in body.clear:
        if k in ChannelPatch.model_fields and k not in ("clear", "paused"):
            setattr(ch, k, None)
    s.add(ch)
    s.commit()
    queue.wake()
    return _dto(ch, _stats(s).get(ch.id))


@router.delete("/{channel_id}")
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
    for v in videos:
        s.delete(v)
    s.delete(ch)
    activity.record(
        s,
        "channel",
        f"Unsubscribed from {ch.name}"
        + (f" and deleted {freed / 1e9:.1f} GB" if delete_files else ""),
    )
    s.commit()
    return {"ok": True, "freed_bytes": freed}


@router.post("/{channel_id}/sync", status_code=202)
def sync_channel(channel_id: str, s: Session = Depends(get_session)) -> dict[str, bool]:
    s.get(Channel, channel_id) or _404()
    _spawn(poller.sync_one(channel_id))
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
    limit: int = Query(100, le=500),
    offset: int = 0,
    s: Session = Depends(get_session),
) -> dict[str, Any]:
    q = select(Video).where(Video.channel_id == channel_id)
    if status:
        q = q.where(Video.status == status)
    total = s.exec(select(func.count()).select_from(q.subquery())).one()
    rows = s.exec(q.order_by(Video.published_at.desc()).offset(offset).limit(limit)).all()  # type: ignore[union-attr]
    return {"total": total, "items": [video_dto(v) for v in rows]}


def video_dto(v: Video) -> dict[str, Any]:
    return v.model_dump(exclude={"description", "files"})


def _404() -> Any:
    raise HTTPException(404, "Not found")
