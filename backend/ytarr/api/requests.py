"""Channel requests: users ask for channels; admins (or auto-approve) add them."""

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
    utcnow,
)
from ytarr.db.session import get_session
from ytarr.logs import get_logger
from ytarr.permissions import Perm
from ytarr.services import activity, notify, poller
from ytarr.services import channels as channel_svc
from ytarr.services.youtube_urls import InvalidChannelInput, is_channel_id
from ytarr.services.ytdlp import Throttled, YtdlpError
from ytarr.tasks import spawn

log = get_logger(__name__)
router = APIRouter(prefix="/api/requests", tags=["requests"])
NO_SUCH_REQUEST = "No such request"


def _dto(r: ChannelRequest, user: User | None = None) -> dict[str, Any]:
    return r.model_dump() | {"user": user.username if user else None}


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
    channel: str = Field(min_length=2, max_length=500, description="URL, @handle or channel id")
    note: str | None = Field(None, max_length=500)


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


async def _add(cid: str) -> None:
    """Subscribe; a channel that's already there counts as done."""
    try:
        ch = await channel_svc.add_channel(f"https://www.youtube.com/channel/{cid}")
    except channel_svc.ChannelExists:
        return
    spawn(poller.sync_one(ch.id))


def _settle(s: Session, cid: str, status: RequestStatus, by: str, note: str | None = None) -> None:
    """Close every open request for this channel, whoever made it."""
    for r in s.exec(
        select(ChannelRequest).where(
            ChannelRequest.channel_id == cid, ChannelRequest.status == RequestStatus.PENDING
        )
    ).all():
        r.status, r.decided_at, r.decided_by = status, utcnow(), by
        if note:
            r.note = note
        s.add(r)


@router.post("", status_code=201)
async def create_request(
    body: NewRequest, me: User = Depends(require_user), s: Session = Depends(get_session)
) -> dict[str, Any]:
    meta = await _channel_meta(s, me, body.channel)
    cid = meta["id"]
    if s.exec(
        select(ChannelRequest).where(
            ChannelRequest.user_id == me.id, ChannelRequest.channel_id == cid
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
            await _add(cid)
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
            "Channel request",
            f"{me.username} asked for {meta['name']}\nhttps://www.youtube.com/channel/{cid}",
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
    if not s.get(Channel, r.channel_id):
        try:
            ch = await channel_svc.add_channel(
                f"https://www.youtube.com/channel/{r.channel_id}",
                body.backfill_mode,
                body.backfill_value,
            )
            spawn(poller.sync_one(ch.id))
        except channel_svc.ChannelExists:
            pass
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
