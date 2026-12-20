"""Library statistics for the Stats page."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlmodel import Session, select

from ytarr.auth import require_perm
from ytarr.db.models import StatSnapshot
from ytarr.db.session import get_session
from ytarr.permissions import Perm
from ytarr.services import stats as stats_svc

router = APIRouter(
    prefix="/api/stats", tags=["stats"], dependencies=[Depends(require_perm(Perm.STATS))]
)


@router.get("")
def overview(
    days: int = Query(30, ge=7, le=365), s: Session = Depends(get_session)
) -> dict[str, Any]:
    if s.exec(select(StatSnapshot).limit(1)).first() is None:
        stats_svc.snapshot()  # first visit, before the hourly job: fill in the history now
    return stats_svc.overview(s, days)
