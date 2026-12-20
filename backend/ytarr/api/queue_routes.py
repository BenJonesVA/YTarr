from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import func
from sqlmodel import Session, select

from ytarr.api.channels import video_dto
from ytarr.auth import require_user
from ytarr.db.models import ActivityEvent, Channel, Video, VideoStatus
from ytarr.db.session import get_session
from ytarr.services import activity, hub
from ytarr.services.queue import queue
from ytarr.services.ytdlp import paused_until

router = APIRouter(prefix="/api", tags=["queue"], dependencies=[Depends(require_user)])


def _with_channel(s: Session, rows: list[Video]) -> list[dict[str, Any]]:
    names = dict(s.exec(select(Channel.id, Channel.name)).all())
    return [video_dto(v) | {"channel_name": names.get(v.channel_id)} for v in rows]


@router.get("/queue")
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


@router.get("/activity")
def get_activity(limit: int = 100, s: Session = Depends(get_session)) -> list[ActivityEvent]:
    return list(
        s.exec(
            select(ActivityEvent)
            .order_by(ActivityEvent.id.desc())  # type: ignore[union-attr]
            .limit(min(limit, 500))
        ).all()
    )


def _video(s: Session, video_id: str) -> Video:
    v = s.get(Video, video_id)
    if v is None:
        raise HTTPException(404, "Not found")
    return v


@router.post("/videos/{video_id}/download")
def download_now(video_id: str, s: Session = Depends(get_session)) -> dict[str, Any]:
    """Queue (or re-queue) a video at the front: works for skipped, failed, ignored, deleted."""
    v = _video(s, video_id)
    if v.status in (VideoStatus.DOWNLOADING, VideoStatus.DOWNLOADED):
        raise HTTPException(409, f"Video is already {v.status.value}")
    v.status, v.priority, v.attempts = VideoStatus.QUEUED, 10, 0
    v.next_attempt_at, v.error, v.skip_reason, v.removed_reason = None, None, None, None
    s.add(v)
    activity.record(
        s, "queue", f"Queued manually: {v.title}", channel_id=v.channel_id, video_id=v.id
    )
    s.commit()
    queue.wake()
    return video_dto(v)


@router.post("/videos/{video_id}/ignore")
def ignore(video_id: str, s: Session = Depends(get_session)) -> dict[str, Any]:
    v = _video(s, video_id)
    if v.status == VideoStatus.DOWNLOADED:
        raise HTTPException(409, "Delete the downloaded file instead")
    v.status, v.next_attempt_at = VideoStatus.IGNORED, None
    s.add(v)
    s.commit()
    queue.cancel(video_id)
    return video_dto(v)


@router.post("/queue/retry-failed")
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
