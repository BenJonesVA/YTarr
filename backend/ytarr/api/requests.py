"""Requests: users ask for channels, playlists or single videos; admins (or auto-approve) add
them. A playlist request keeps the playlist's id in channel_id."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlmodel import Session, col, select

from ytarr import permissions
from ytarr.api.channels import check_backfill
from ytarr.auth import require_perm, require_user
from ytarr.db.models import (
    BackfillMode,
    Channel,
    ChannelRequest,
    Recommendation,
    RequestStatus,
    User,
    Video,
    utcnow,
)
from ytarr.db.session import get_session, session_scope
from ytarr.logs import get_logger
from ytarr.permissions import Perm
from ytarr.services import activity, notify, poller, single
from ytarr.services import channels as channel_svc
from ytarr.services.youtube_urls import (
    InvalidChannelInput,
    is_channel_id,
    is_playlist_id,
    playlist_url,
    video_url,
)
from ytarr.services.ytdlp import Throttled, YtdlpError
from ytarr.tasks import spawn

log = get_logger(__name__)
router = APIRouter(prefix="/api/requests", tags=["requests"])
NO_SUCH_REQUEST = "No such request"


def _dto(r: ChannelRequest, user: User | None = None) -> dict[str, Any]:
    who = user.username if user else None
    kind = "video" if r.video_id else "playlist" if is_playlist_id(r.channel_id) else "channel"
    return r.model_dump() | {"kind": kind, "video_id": r.video_id or None, "user": who}


def _yt_url(cid: str) -> str:
    return playlist_url(cid) if is_playlist_id(cid) else f"https://www.youtube.com/channel/{cid}"


@router.get("")
def list_requests(
    status: RequestStatus | None = None,
    me: User = Depends(require_user),
    s: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    q = select(ChannelRequest, User).join(User, col(User.id) == col(ChannelRequest.user_id))
    if Perm.REQUESTS not in permissions.of(s, me):
        q = q.where(ChannelRequest.user_id == me.id)
    if status:
        q = q.where(ChannelRequest.status == status)
    rows = s.exec(q.order_by(col(ChannelRequest.created_at).desc()).limit(500)).all()
    return [_dto(r, u) for r, u in rows]


@router.get("/count")
def pending_count(
    me: User = Depends(require_perm(Perm.REQUESTS)), s: Session = Depends(get_session)
) -> dict:
    n = len(
        s.exec(
            select(ChannelRequest.id).where(ChannelRequest.status == RequestStatus.PENDING)
        ).all()
    )
    return {"pending": n}


class NewRequest(BaseModel):
    channel: str | None = Field(
        None, min_length=2, max_length=500, description="URL, @handle or channel id"
    )
    video: str | None = Field(None, min_length=2, max_length=500, description="a video's link")
    playlist: str | None = Field(None, min_length=2, max_length=500, description="its link")
    note: str | None = Field(None, max_length=500)

    @model_validator(mode="after")
    def _one(self) -> NewRequest:
        if sum(x is not None for x in (self.channel, self.video, self.playlist)) != 1:
            raise ValueError("Ask for one channel, playlist or video")
        return self


async def _playlist_meta(raw: str) -> dict[str, Any]:
    try:
        meta = await channel_svc.resolve_playlist(raw)
    except InvalidChannelInput as e:
        raise HTTPException(422, str(e)) from e
    except Throttled as e:
        raise HTTPException(503, str(e)) from e
    except YtdlpError as e:
        raise HTTPException(502, f"Couldn't look up that playlist: {e.classified.summary}") from e
    return meta | {"avatar_url": meta.get("thumb")}


async def _channel_meta(s: Session, me: User, raw: str) -> dict[str, Any]:
    """Channel details, from this user's recommendation when it is one (no YouTube call)."""
    raw = raw.strip()
    if is_channel_id(raw):
        rec = s.exec(
            select(Recommendation).where(
                Recommendation.user_id == me.id, Recommendation.channel_id == raw
            )
        ).first()
        if rec and rec.name:
            return {"id": raw, "name": rec.name, "handle": rec.handle, "avatar_url": rec.thumb_url}
        raw = f"https://www.youtube.com/channel/{raw}"
    try:
        return await channel_svc.resolve(raw)
    except InvalidChannelInput as e:
        raise HTTPException(422, str(e)) from e
    except Throttled as e:
        raise HTTPException(503, str(e)) from e
    except YtdlpError as e:
        raise HTTPException(502, f"Couldn't look up that channel: {e.classified.summary}") from e


async def _add(
    cid: str, backfill_mode: BackfillMode = BackfillMode.NONE, backfill_value: str | None = None
) -> None:
    """Subscribe to the channel or follow the playlist; one that's already there counts as done."""
    try:
        if is_playlist_id(cid):
            ch = await channel_svc.add_playlist(cid, backfill_mode, backfill_value)
        else:
            ch = await channel_svc.add_channel(
                f"https://www.youtube.com/channel/{cid}", backfill_mode, backfill_value
            )
    except channel_svc.ChannelExists:
        return
    spawn(poller.sync_one(ch.id))


def _settle(
    s: Session,
    cid: str,
    status: RequestStatus,
    by: str,
    note: str | None = None,
    video_id: str = "",
) -> None:
    """Close every open request for this channel (or this video), whoever made it."""
    for r in s.exec(
        select(ChannelRequest).where(
            ChannelRequest.channel_id == cid,
            ChannelRequest.video_id == video_id,
            ChannelRequest.status == RequestStatus.PENDING,
        )
    ).all():
        r.status, r.decided_at, r.decided_by = status, utcnow(), by
        if note:
            r.note = note
        s.add(r)


async def _add_video(video_id: str, info: dict[str, Any] | None = None) -> None:
    """Queue it; one that's already downloaded, downloading or first in line counts as done."""
    try:
        await single.add_video(video_url(video_id), info)
    except single.CannotAdd as e:
        with session_scope() as s:
            v = s.get(Video, video_id)
        if v is None or single.why_not(v) is None:
            raise HTTPException(409, str(e)) from e
    except Throttled as e:
        raise HTTPException(503, str(e)) from e
    except YtdlpError as e:
        raise HTTPException(502, f"Couldn't add that video: {e.classified.summary}") from e


async def _request_video(body: NewRequest, me: User, s: Session, raw: str) -> dict[str, Any]:
    try:
        video_id, _ = single.parse_video(raw)
    except single.CannotAdd as e:
        raise HTTPException(422, str(e)) from e
    if s.exec(
        select(ChannelRequest).where(
            ChannelRequest.user_id == me.id, ChannelRequest.video_id == video_id
        )
    ).first():
        raise HTTPException(409, "You already asked for that video")
    have = s.get(Video, video_id)
    info: dict[str, Any] | None = None
    if have is not None:
        title, cid = have.title, have.channel_id
    else:
        try:
            info = await single.lookup(video_id)
        except single.CannotAdd as e:
            raise HTTPException(409, str(e)) from e
        except Throttled as e:
            raise HTTPException(503, str(e)) from e
        except YtdlpError as e:
            raise HTTPException(502, f"Couldn't look up that video: {e.classified.summary}") from e
        title, cid = info.get("title") or video_id, info["channel_id"]
    ch = s.get(Channel, cid)
    req = ChannelRequest(
        user_id=me.id or 0,
        channel_id=cid,
        video_id=video_id,
        video_title=title,
        name=ch.name if ch else (info or {}).get("channel") or "",
        handle=ch.handle if ch else (info or {}).get("channel_handle"),
        avatar_url=ch.avatar_url if ch else None,
        note=body.note,
    )
    # As with channels: add_video commits on its own sessions, so nothing is written to `s` yet.
    if have is not None and single.why_not(have) is not None:
        req.status, req.decided_at, req.decided_by = RequestStatus.ADDED, utcnow(), "already added"
    elif Perm.AUTO_APPROVE in permissions.of(s, me):
        await _add_video(video_id, info)
        req.status, req.decided_at, req.decided_by = RequestStatus.APPROVED, utcnow(), "auto"
        _settle(s, cid, RequestStatus.APPROVED, "auto", video_id=video_id)
    else:
        line = f"{me.username} asked for “{title}”" + (f" from {req.name}" if req.name else "")
        activity.record(s, "requests", line, channel_id=cid, video_id=video_id)
        notify.emit(
            notify.Event.REQUEST,
            "Video request",
            f"{line}\n{video_url(video_id)}",
            image=f"https://i.ytimg.com/vi/{video_id}/mqdefault.jpg",
            line=line,
        )
    s.add(req)
    s.commit()
    return _dto(req, me)


@router.post("", status_code=201)
async def create_request(
    body: NewRequest, me: User = Depends(require_user), s: Session = Depends(get_session)
) -> dict[str, Any]:
    if body.video is not None:
        return await _request_video(body, me, s, body.video)
    if body.playlist is not None:
        meta = await _playlist_meta(body.playlist)
    else:
        assert body.channel is not None
        meta = await _channel_meta(s, me, body.channel)
    cid = meta["id"]
    if s.exec(
        select(ChannelRequest).where(
            ChannelRequest.user_id == me.id,
            ChannelRequest.channel_id == cid,
            ChannelRequest.video_id == "",
        )
    ).first():
        raise HTTPException(409, f"You already asked for {meta['name']}")
    req = ChannelRequest(
        user_id=me.id or 0,
        channel_id=cid,
        name=meta["name"],
        handle=meta.get("handle"),
        avatar_url=meta.get("avatar_url"),
        note=body.note,
    )
    # Subscribe before writing anything here: add_channel commits on its own session, and
    # SQLite allows one writer, so a pending write in `s` would deadlock it until timeout.
    if s.get(Channel, cid):
        req.status, req.decided_at, req.decided_by = RequestStatus.ADDED, utcnow(), "already added"
    elif Perm.AUTO_APPROVE in permissions.of(s, me):
        try:
            # Someone asking for a playlist wants what is in it, not only later additions.
            await _add(cid, BackfillMode.ALL if is_playlist_id(cid) else BackfillMode.NONE)
        except Throttled as e:
            raise HTTPException(503, str(e)) from e
        except (YtdlpError, InvalidChannelInput) as e:
            raise HTTPException(502, f"Couldn't add {meta['name']}: {e}") from e
        req.status, req.decided_at, req.decided_by = RequestStatus.APPROVED, utcnow(), "auto"
        _settle(s, cid, RequestStatus.APPROVED, "auto")
    else:
        activity.record(s, "requests", f"{me.username} asked for {meta['name']}", channel_id=cid)
        notify.emit(
            notify.Event.REQUEST,
            "Playlist request" if is_playlist_id(cid) else "Channel request",
            f"{me.username} asked for {meta['name']}\n{_yt_url(cid)}",
            image=meta.get("avatar_url"),
            line=f"{me.username} asked for {meta['name']}",
        )
    if rec := s.exec(
        select(Recommendation).where(
            Recommendation.user_id == me.id, Recommendation.channel_id == cid
        )
    ).first():
        s.delete(rec)  # it's handled now; don't keep suggesting it
    s.add(req)
    s.commit()
    return _dto(req, me)


class Decision(BaseModel):
    note: str | None = Field(None, max_length=500)
    backfill_mode: BackfillMode = BackfillMode.NONE
    backfill_value: str | None = None

    @model_validator(mode="after")
    def _check(self) -> Decision:
        check_backfill(self.backfill_mode, self.backfill_value)
        return self


@router.post("/{request_id}/approve")
async def approve(
    request_id: int,
    body: Decision | None = None,
    me: User = Depends(require_perm(Perm.REQUESTS)),
    s: Session = Depends(get_session),
) -> dict[str, Any]:
    body = body or Decision()
    r = s.get(ChannelRequest, request_id)
    if r is None:
        raise HTTPException(404, NO_SUCH_REQUEST)
    if r.status != RequestStatus.PENDING:
        raise HTTPException(409, "That request was already decided")
    if r.video_id:
        await _add_video(r.video_id)
        _settle(s, r.channel_id, RequestStatus.APPROVED, me.username, body.note, r.video_id)
        activity.record(
            s,
            "requests",
            f"{me.username} approved “{r.video_title}”",
            channel_id=r.channel_id,
            video_id=r.video_id,
        )
        s.commit()
        s.refresh(r)
        return _dto(r)
    if not s.get(Channel, r.channel_id):
        try:
            await _add(r.channel_id, body.backfill_mode, body.backfill_value)
        except Throttled as e:
            raise HTTPException(503, str(e)) from e
        except (YtdlpError, InvalidChannelInput) as e:
            raise HTTPException(502, f"Couldn't add {r.name}: {e}") from e
    _settle(s, r.channel_id, RequestStatus.APPROVED, me.username, body.note)
    activity.record(s, "requests", f"{me.username} approved {r.name}", channel_id=r.channel_id)
    s.commit()
    s.refresh(r)
    return _dto(r)


@router.post("/{request_id}/decline")
def decline(
    request_id: int,
    body: Decision | None = None,
    me: User = Depends(require_perm(Perm.REQUESTS)),
    s: Session = Depends(get_session),
) -> dict[str, Any]:
    r = s.get(ChannelRequest, request_id)
    if r is None:
        raise HTTPException(404, NO_SUCH_REQUEST)
    if r.status != RequestStatus.PENDING:
        raise HTTPException(409, "That request was already decided")
    r.status, r.decided_at, r.decided_by = RequestStatus.DECLINED, utcnow(), me.username
    if body and body.note:
        r.note = body.note
    s.add(r)
    s.commit()
    return _dto(r)


@router.delete("/{request_id}")
def cancel(
    request_id: int, me: User = Depends(require_user), s: Session = Depends(get_session)
) -> dict[str, bool]:
    """A user withdraws their pending request; reviewers can remove any request."""
    r = s.get(ChannelRequest, request_id)
    reviewer = Perm.REQUESTS in permissions.of(s, me)
    if r is None or (not reviewer and r.user_id != me.id):
        raise HTTPException(404, NO_SUCH_REQUEST)
    if not reviewer and r.status != RequestStatus.PENDING:
        raise HTTPException(409, "Only pending requests can be withdrawn")
    s.delete(r)
    s.commit()
    return {"ok": True}
