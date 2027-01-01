"""Videos across every channel: the library feed, search, playback and the admin overview."""

from __future__ import annotations

import re
from datetime import timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, RedirectResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlmodel import Session, col, select

from ytarr import scheduler
from ytarr.api.channels import video_dto
from ytarr.auth import require_admin, require_user
from ytarr.config import get_env
from ytarr.db.models import (
    Channel,
    ChannelRequest,
    RequestStatus,
    User,
    Video,
    VideoKind,
    VideoStatus,
    utcnow,
)
from ytarr.db.session import get_session
from ytarr.logs import get_logger
from ytarr.plex import config as plex_config
from ytarr.plex.client import Plex, PlexError
from ytarr.services import health as health_svc
from ytarr.services import jobs, watching, ytdlp_manager

log = get_logger(__name__)
router = APIRouter(prefix="/api", tags=["videos"], dependencies=[Depends(require_user)])
admin = [Depends(require_admin)]

NEW_FOR = timedelta(hours=24)  # a download counts as "new" this long
WATCHED_AT = 0.9  # the in-app player marks a video watched past this share of it
MIME = {".mp4": "video/mp4", ".mkv": "video/x-matroska", ".webm": "video/webm"}
SUB_LANG = re.compile(r"\.([A-Za-z0-9_-]{1,20})\.srt$")


class Feed(StrEnum):
    ALL = "all"
    NEW = "new"  # downloaded in the last day
    CONTINUE = "continue"  # started, not finished
    UNWATCHED = "unwatched"
    SHORTS = "shorts"
    LIVES = "lives"


def _names(s: Session) -> dict[str, str]:
    return dict(s.exec(select(Channel.id, Channel.name)).all())  # type: ignore[arg-type]


def feed_item(v: Video, names: dict[str, str], ignored: set[str]) -> dict[str, Any]:
    now = utcnow()
    return video_dto(v, ignored) | {
        "channel_name": names.get(v.channel_id),
        "is_new": bool(v.downloaded_at and now - v.downloaded_at < NEW_FOR and not v.plex_views),
    }


@router.get("/videos")
def feed(
    filter: Feed = Feed.ALL,
    channel_id: str | None = Query(None, max_length=40),
    q: str | None = Query(None, max_length=200),
    limit: int = Query(24, ge=1, le=200),
    offset: int = Query(0, ge=0),
    s: Session = Depends(get_session),
) -> dict[str, Any]:
    """Downloaded videos from every channel, newest first: what can be watched here."""
    query = select(Video).where(Video.status == VideoStatus.DOWNLOADED)
    order: list[Any] = [col(Video.published_at).desc()]
    if channel_id:
        query = query.where(Video.channel_id == channel_id)
    if q and q.strip():
        query = query.where(col(Video.title).contains(q.strip(), autoescape=True))
    if filter == Feed.NEW:
        query = query.where(col(Video.downloaded_at) >= utcnow() - NEW_FOR)
    elif filter == Feed.CONTINUE:
        query = query.where(watching.TRACKED, col(Video.view_offset) > 0)
        order = [col(Video.plex_last_viewed_at).desc().nulls_last(), *order]
    elif filter == Feed.UNWATCHED:
        query = query.where(
            watching.TRACKED, (col(Video.plex_views).is_(None)) | (Video.plex_views == 0)
        )
    elif filter == Feed.SHORTS:
        query = query.where(Video.kind == VideoKind.SHORT)
    elif filter == Feed.LIVES:
        query = query.where(Video.kind == VideoKind.LIVE)
    total = s.exec(select(func.count()).select_from(query.subquery())).one()
    rows = s.exec(query.order_by(*order).offset(offset).limit(limit)).all()
    names = _names(s)
    ignored = watching.ignored(s)
    return {"total": total, "items": [feed_item(v, names, ignored) for v in rows]}


@router.get("/search")
def search(
    q: str = Query(..., min_length=1, max_length=200),
    limit: int = Query(8, ge=1, le=50),
    s: Session = Depends(get_session),
) -> dict[str, Any]:
    term = q.strip()
    chans = s.exec(
        select(Channel)
        .where(
            col(Channel.name).contains(term, autoescape=True)
            | col(Channel.handle).contains(term, autoescape=True)
            | (Channel.id == term)
        )
        .order_by(Channel.name)
        .limit(limit)
    ).all()
    videos = s.exec(
        select(Video)
        .where(
            Video.status == VideoStatus.DOWNLOADED,
            col(Video.title).contains(term, autoescape=True) | (Video.id == term),
        )
        .order_by(col(Video.published_at).desc())
        .limit(limit)
    ).all()
    names = _names(s)
    ignored = watching.ignored(s)
    return {
        "channels": [
            {"id": c.id, "name": c.name, "handle": c.handle, "has_avatar": c.has_avatar}
            for c in chans
        ],
        "videos": [feed_item(v, names, ignored) for v in videos],
    }


# Playback


def _video(s: Session, video_id: str) -> Video:
    v = s.get(Video, video_id)
    if v is None:
        raise HTTPException(404, "Not found")
    return v


def _media(rel: str) -> Path:
    """A media-root-relative path, refusing anything that resolves outside the root."""
    root = get_env().media_dir.resolve()
    p = (root / rel).resolve()
    if root not in p.parents or not p.is_file():
        raise HTTPException(404, "File not found")
    return p


def _subtitles(v: Video) -> list[str]:
    return [m.group(1) for f in v.files or [] if (m := SUB_LANG.search(f))]


@router.get("/videos/{video_id}")
def video_detail(video_id: str, s: Session = Depends(get_session)) -> dict[str, Any]:
    v = _video(s, video_id)
    ch = s.get(Channel, v.channel_id)
    return feed_item(v, {v.channel_id: ch.name if ch else ""}, watching.ignored(s)) | {
        "description": v.description,
        "playable": v.status == VideoStatus.DOWNLOADED and bool(v.file_path),
        "subtitles": _subtitles(v),
        "container": Path(v.file_path).suffix.lower().lstrip(".") if v.file_path else None,
        "channel_handle": ch.handle if ch else None,
        "channel_has_avatar": bool(ch and ch.has_avatar),
    }


@router.get("/videos/{video_id}/stream")
def stream(video_id: str, s: Session = Depends(get_session)) -> FileResponse:
    """The video file. FileResponse answers Range requests, so the player can seek."""
    return stream_response(_video(s, video_id))


def stream_response(v: Video, headers: dict[str, str] | None = None) -> FileResponse:
    if v.status != VideoStatus.DOWNLOADED or not v.file_path:
        raise HTTPException(404, "This video isn't downloaded")
    p = _media(v.file_path)
    return FileResponse(
        p, media_type=MIME.get(p.suffix.lower(), "application/octet-stream"), headers=headers
    )


@router.get("/videos/{video_id}/thumb", response_model=None)
def thumb(video_id: str, s: Session = Depends(get_session)) -> Response:
    """The downloaded thumbnail, else YouTube's."""
    return thumb_response(s.get(Video, video_id), video_id)


def thumb_response(
    v: Video | None, video_id: str, headers: dict[str, str] | None = None
) -> Response:
    headers = headers or {}
    jpg = next((f for f in (v.files if v else []) or [] if f.endswith(".jpg")), None)
    if jpg:
        try:
            return FileResponse(
                _media(jpg),
                media_type="image/jpeg",
                headers={"Cache-Control": "max-age=86400", **headers},
            )
        except HTTPException:
            pass
    return RedirectResponse(f"https://i.ytimg.com/vi/{video_id}/mqdefault.jpg", headers=headers)


def srt_to_vtt(text: str) -> str:
    body = re.sub(r"(\d\d:\d\d:\d\d),(\d\d\d)", r"\1.\2", text.replace("\r\n", "\n"))
    return "WEBVTT\n\n" + body.lstrip("\ufeff")


@router.get("/videos/{video_id}/subtitles/{lang}.vtt")
def subtitles(video_id: str, lang: str, s: Session = Depends(get_session)) -> Response:
    return subtitles_response(_video(s, video_id), lang)


def subtitles_response(v: Video, lang: str, headers: dict[str, str] | None = None) -> Response:
    srt = next((f for f in v.files or [] if f.endswith(f".{lang}.srt")), None)
    if not srt:
        raise HTTPException(404, "No subtitles in that language")
    text = _media(srt).read_text("utf-8", errors="replace")
    return Response(srt_to_vtt(text), media_type="text/vtt", headers=headers)


class ProgressIn(BaseModel):
    position: int = Field(ge=0, description="seconds")
    duration: int | None = Field(None, ge=0)


@router.post("/videos/{video_id}/progress")
async def progress(
    video_id: str,
    body: ProgressIn,
    user: User = Depends(require_user),
    s: Session = Depends(get_session),
) -> dict[str, Any]:
    """Remember where the in-app player stopped. Watch state belongs to the Plex server's owner,
    so only the admin's plays count; everyone else's are not recorded. Nor is anything from a
    channel set to ignore watching."""
    v = _video(s, video_id)
    if user.role != "admin" or v.channel_id in watching.ignored(s):
        return {"recorded": False}
    duration = body.duration or v.duration
    finished = bool(duration and body.position >= duration * WATCHED_AT)
    if finished:
        v.view_offset = None
        v.plex_views = (v.plex_views or 0) + 1
    else:
        v.view_offset = body.position or None
    v.plex_last_viewed_at = utcnow()
    s.add(v)
    s.commit()
    cfg = plex_config.load(s)
    if cfg.configured and v.plex_rating_key:
        try:
            async with Plex(cfg) as plex:
                if finished:
                    await plex.scrobble(v.plex_rating_key)
                else:
                    await plex.progress(
                        v.plex_rating_key, body.position * 1000, (duration or 0) * 1000 or None
                    )
        except PlexError as e:
            log.warning("plex progress update failed", video=video_id, error=str(e))
    return {"recorded": True, "watched": finished}


# The admin's home page


@router.get("/overview", dependencies=admin)
def overview(s: Session = Depends(get_session)) -> dict[str, Any]:
    now = utcnow()
    new_week = s.exec(
        select(func.count()).where(
            Video.status == VideoStatus.DOWNLOADED,
            col(Video.downloaded_at) >= now - timedelta(days=7),
        )
    ).one()
    leaving_week = s.exec(
        select(func.count()).where(
            col(Video.leaving_at).is_not(None), col(Video.leaving_at) <= now + timedelta(days=7)
        )
    ).one()
    channels = s.exec(select(func.count()).select_from(Channel)).one()
    downloaded = s.exec(select(func.count()).where(Video.status == VideoStatus.DOWNLOADED)).one()
    pending = s.exec(
        select(func.count()).where(ChannelRequest.status == RequestStatus.PENDING)
    ).one()

    runs = jobs.last_runs()
    rss_job = scheduler.scheduler.get_job("rss") if scheduler.scheduler.running else None
    plex = plex_config.load(s)
    plex_run = runs.get("plex_sync")
    checks = health_svc.run_checks(s, scheduler_running=scheduler.scheduler.running)
    return {
        "channels": channels,
        "downloaded": downloaded,
        "new_this_week": new_week,
        "leaving_this_week": leaving_week,
        "pending_requests": pending,
        "last_check": (runs.get("rss") or {}).get("finished_at"),
        "next_check": rss_job.next_run_time.isoformat()
        if rss_job and rss_job.next_run_time
        else None,
        "plex": None
        if not plex.configured
        else ("error" if plex_run and not plex_run.get("ok") else "connected"),
        "ytdlp": ytdlp_manager.state().get("installed"),
        "problems": [c for c in checks if c["level"] != "info"],
    }
