from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlmodel import Session, select

from ytarr.api.channels import video_dto
from ytarr.auth import require_admin, require_user
from ytarr.db.models import ActivityEvent, Channel, Video, VideoStatus
from ytarr.db.session import get_session
from ytarr.services import activity, cleanup, hub, videos
from ytarr.services.queue import queue
from ytarr.services.ytdlp import paused_until

router = APIRouter(prefix="/api", tags=["queue"], dependencies=[Depends(require_user)])
admin = [Depends(require_admin)]  # everything but the live event stream


def _with_channel(s: Session, rows: list[Video]) -> list[dict[str, Any]]:
    names = dict(s.exec(select(Channel.id, Channel.name)).all())
    return [video_dto(v) | {"channel_name": names.get(v.channel_id)} for v in rows]


@router.get("/queue", dependencies=admin)
def get_queue(s: Session = Depends(get_session)) -> dict[str, Any]:
    queued_q = select(Video).where(Video.status == VideoStatus.QUEUED)
    queued_total = s.exec(select(func.count()).select_from(queued_q.subquery())).one()
    queued = s.exec(
        queued_q.order_by(Video.priority.desc(), Video.published_at.desc()).limit(100)  # type: ignore[attr-defined]
    ).all()
    failed = s.exec(
        select(Video)
        .where(Video.status == VideoStatus.FAILED)
        .order_by(Video.published_at.desc())
        .limit(100)
    ).all()  # type: ignore[union-attr]
    recent = s.exec(
        select(Video)
        .where(Video.status == VideoStatus.DOWNLOADED)
        .order_by(Video.downloaded_at.desc())
        .limit(30)
    ).all()  # type: ignore[union-attr]
    until = paused_until()
    return {
        "paused_reason": queue.paused_reason,
        "throttled_until": until.isoformat() if until else None,
        "active": list(hub.progress.values()),
        "queued_total": queued_total,
        "queued": _with_channel(s, list(queued)),
        "failed": _with_channel(s, list(failed)),
        "recent": _with_channel(s, list(recent)),
    }


@router.get("/activity", dependencies=admin)
def get_activity(
    limit: int = Query(100, ge=1, le=500),
    before: int | None = Query(None, description="only events with a smaller id (paging)"),
    level: str | None = Query(None, pattern="^(info|warning|error)$"),
    kind: str | None = Query(None, max_length=40),
    channel_id: str | None = Query(None, max_length=40),
    s: Session = Depends(get_session),
) -> list[ActivityEvent]:
    q = select(ActivityEvent)
    if before is not None:
        q = q.where(ActivityEvent.id < before)  # type: ignore[operator]
    if level == "warning":  # "warnings" means warnings and worse
        q = q.where(ActivityEvent.level.in_(["warning", "error"]))  # type: ignore[attr-defined]
    elif level == "error":
        q = q.where(ActivityEvent.level == "error")
    if kind:
        q = q.where(ActivityEvent.kind == kind)
    if channel_id:
        q = q.where(ActivityEvent.channel_id == channel_id)
    return list(s.exec(q.order_by(ActivityEvent.id.desc()).limit(limit)).all())  # type: ignore[union-attr]


def _video(s: Session, video_id: str) -> Video:
    v = s.get(Video, video_id)
    if v is None:
        raise HTTPException(404, "Not found")
    return v


class Bulk(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=1000)
    action: videos.Action


@router.post("/videos/bulk", dependencies=admin)
def bulk(body: Bulk, s: Session = Depends(get_session)) -> dict[str, Any]:
    """Apply one action to many videos; ones it doesn't apply to are reported, not errors."""
    done, freed = 0, 0
    skipped: list[dict[str, str]] = []
    for vid in dict.fromkeys(body.ids):
        v = s.get(Video, vid)
        if v is None:
            skipped.append({"id": vid, "reason": "not found"})
            continue
        try:
            freed += videos.apply(s, v, body.action, log=False)
            done += 1
        except videos.NotAllowed as e:
            skipped.append({"id": vid, "reason": str(e)})
    if done:
        verb = {
            videos.Action.DOWNLOAD: "Queued",
            videos.Action.REDOWNLOAD: "Queued for re-download",
            videos.Action.DELETE: "Deleted files of",
            videos.Action.IGNORE: "Ignored",
            videos.Action.PIN: "Keeping",
            videos.Action.UNPIN: "Stopped keeping",
        }[body.action]
        extra = f" ({freed / 1e9:.1f} GB freed)" if body.action == videos.Action.DELETE else ""
        activity.record(s, "video", f"{verb} {done} video(s){extra}")
    s.commit()
    if done and body.action in (videos.Action.PIN, videos.Action.UNPIN):
        cleanup.refresh_marks()
    return {"done": done, "skipped": skipped, "freed_bytes": freed}


@router.post("/videos/{video_id}/{action}", dependencies=admin)
def video_action(
    video_id: str, action: videos.Action, s: Session = Depends(get_session)
) -> dict[str, Any]:
    v = _video(s, video_id)
    try:
        freed = videos.apply(s, v, action)
    except videos.NotAllowed as e:
        raise HTTPException(409, str(e)) from e
    s.commit()
    if action == videos.Action.UNPIN:
        cleanup.refresh_marks()  # it may match a rule again
        s.refresh(v)
    return video_dto(v) | {"freed_bytes": freed}


@router.post("/queue/retry-failed", dependencies=admin)
def retry_failed(s: Session = Depends(get_session)) -> dict[str, int]:
    rows = s.exec(select(Video).where(Video.status == VideoStatus.FAILED)).all()
    for v in rows:
        v.status, v.attempts, v.next_attempt_at, v.error = VideoStatus.QUEUED, 0, None, None
        s.add(v)
    s.commit()
    queue.wake()
    return {"requeued": len(rows)}


@router.get("/events")
async def events(request: Request) -> StreamingResponse:
    async def stream() -> AsyncIterator[str]:
        q = hub.subscribe()
        try:
            for p in list(hub.progress.values()):
                yield f"data: {json.dumps({'type': 'progress', **p}, default=str)}\n\n"
            while not await request.is_disconnected():
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=20)
                    yield f"data: {json.dumps(ev, default=str)}\n\n"
                except TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            hub.unsubscribe(q)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
