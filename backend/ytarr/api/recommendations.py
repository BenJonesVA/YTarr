"""A user's own recommendations: channels to request, and what to watch next in Plex."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, col, select

from ytarr.auth import require_user
from ytarr.db.models import Recommendation, User
from ytarr.db.session import get_session
from ytarr.services import recommend
from ytarr.tasks import spawn

router = APIRouter(prefix="/api/recommendations", tags=["recommendations"])


@router.get("")
def get_recommendations(
    me: User = Depends(require_user), s: Session = Depends(get_session)
) -> dict[str, Any]:
    recs = s.exec(
        select(Recommendation)
        .where(Recommendation.user_id == me.id, col(Recommendation.dismissed).is_(False))
        .order_by(col(Recommendation.score).desc())
    ).all()
    return {
        "channels": [r.model_dump(exclude={"user_id", "dismissed"}) for r in recs],
        "up_next": recommend.up_next(s, me),
        "refreshed_at": me.recs_refreshed_at,
        "refreshing": me.id in recommend.refreshing,
        "next_refresh_allowed": recommend.can_refresh(me),
        "sources": {
            "youtube_account": me.yt_cookies_enc is not None,
            "youtube_handle": bool(me.yt_handle or me.yt_channel_id),
            "plex": bool((me.plex_watch or {}).get("channels")),
        },
    }


@router.post("/refresh", status_code=202)
def refresh(me: User = Depends(require_user)) -> dict[str, bool]:
    if me.id in recommend.refreshing:
        raise HTTPException(409, "Already refreshing")
    if (when := recommend.can_refresh(me)) is not None:
        raise HTTPException(429, f"Refreshed recently; try again after {when:%H:%M} UTC")
    spawn(recommend.refresh_one(me.id or 0))
    return {"ok": True}


@router.post("/{rec_id}/dismiss")
def dismiss(
    rec_id: int, me: User = Depends(require_user), s: Session = Depends(get_session)
) -> dict[str, bool]:
    r = s.get(Recommendation, rec_id)
    if r is None or r.user_id != me.id:
        raise HTTPException(404, "No such recommendation")
    r.dismissed = True
    s.add(r)
    s.commit()
    return {"ok": True}
