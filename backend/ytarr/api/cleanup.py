from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlmodel import Session, col, select

from ytarr.api.channels import video_dto
from ytarr.auth import require_perm
from ytarr.db.models import Channel, CleanupEvent, RuleGroup, Video, utcnow
from ytarr.db.session import get_session
from ytarr.permissions import Perm
from ytarr.rules import schema
from ytarr.services import activity, cleanup, watching

router = APIRouter(
    prefix="/api/cleanup", tags=["cleanup"], dependencies=[Depends(require_perm(Perm.CLEANUP))]
)
PREVIEW_ITEMS = 200


def _names(s: Session) -> dict[str, str]:
    return dict(s.exec(select(Channel.id, Channel.name)).all())


def _rule_dto(r: RuleGroup, leaving: dict[int, tuple[int, int]]) -> dict[str, Any]:
    n, size = leaving.get(r.id or 0, (0, 0))
    return r.model_dump() | {"leaving_count": n, "leaving_bytes": size}


def _leaving_by_rule(s: Session) -> dict[int, tuple[int, int]]:
    rows = s.exec(
        select(Video.leaving_rule_id, func.count(), func.sum(Video.size_bytes))
        .where(col(Video.leaving_at).is_not(None))
        .group_by(Video.leaving_rule_id)
    ).all()
    return {rid: (n, size or 0) for rid, n, size in rows if rid is not None}


def _get(s: Session, rule_id: int) -> RuleGroup:
    r = s.get(RuleGroup, rule_id)
    if r is None:
        raise HTTPException(404, "No such rule")
    return r


def _check_channels(s: Session, ids: list[str]) -> None:
    unknown = set(ids) - set(_names(s))
    if unknown:
        raise HTTPException(422, f"Unknown channel(s): {', '.join(sorted(unknown))}")


@router.get("/properties")
def properties() -> dict[str, Any]:
    return schema.catalog()


@router.get("/rules")
def list_rules(s: Session = Depends(get_session)) -> list[dict[str, Any]]:
    leaving = _leaving_by_rule(s)
    return [_rule_dto(r, leaving) for r in s.exec(select(RuleGroup).order_by(RuleGroup.id)).all()]


@router.get("/rules/{rule_id}")
def get_rule(rule_id: int, s: Session = Depends(get_session)) -> dict[str, Any]:
    return _rule_dto(_get(s, rule_id), _leaving_by_rule(s))


def _save(s: Session, r: RuleGroup, body: schema.RuleIn) -> dict[str, Any]:
    _check_channels(s, body.channel_ids)
    r.name, r.enabled, r.dry_run = body.name, body.enabled, body.dry_run
    r.channel_ids, r.grace_days = body.channel_ids, body.grace_days
    r.conditions = body.conditions.model_dump()
    r.updated_at = utcnow()
    s.add(r)
    s.commit()
    cleanup.refresh_marks()
    s.refresh(r)
    return _rule_dto(r, _leaving_by_rule(s))


@router.post("/rules", status_code=201)
def create_rule(body: schema.RuleIn, s: Session = Depends(get_session)) -> dict[str, Any]:
    r = RuleGroup(name=body.name, conditions={})
    out = _save(s, r, body)
    activity.record(s, "cleanup", f"Cleanup rule added: {r.name}" + (" (dry run)" * r.dry_run))
    s.commit()
    return out


@router.put("/rules/{rule_id}")
def update_rule(
    rule_id: int, body: schema.RuleIn, s: Session = Depends(get_session)
) -> dict[str, Any]:
    r = _get(s, rule_id)
    if body.grace_days != r.grace_days:
        # Restart the grace period of the videos this rule marked, with the new length.
        for v in s.exec(select(Video).where(Video.leaving_rule_id == rule_id)).all():
            v.leaving_at, v.leaving_rule_id = None, None
            s.add(v)
    return _save(s, r, body)


@router.delete("/rules/{rule_id}")
def delete_rule(rule_id: int, s: Session = Depends(get_session)) -> dict[str, bool]:
    r = _get(s, rule_id)
    s.delete(r)
    activity.record(s, "cleanup", f"Cleanup rule removed: {r.name}")
    s.commit()
    cleanup.refresh_marks()
    return {"ok": True}


@router.post("/preview")
def preview(body: schema.RuleIn, s: Session = Depends(get_session)) -> dict[str, Any]:
    """What this rule would pick on its own, right now (other rules are not taken into account)."""
    got = cleanup.preview(s, body.conditions, body.channel_ids)
    names = _names(s)
    ignored = watching.ignored(s)
    return {
        "count": len(got),
        "bytes": sum(v.size_bytes for v in got),
        "items": [
            video_dto(v, ignored) | {"channel_name": names.get(v.channel_id)}
            for v in got[:PREVIEW_ITEMS]
        ],
    }


@router.get("/leaving")
def leaving(s: Session = Depends(get_session)) -> dict[str, Any]:
    rows = s.exec(
        select(Video).where(col(Video.leaving_at).is_not(None)).order_by(col(Video.leaving_at))
    ).all()
    names = _names(s)
    ignored = watching.ignored(s)
    rules = dict(s.exec(select(RuleGroup.id, RuleGroup.name)).all())
    return {
        "count": len(rows),
        "bytes": sum(v.size_bytes for v in rows),
        "items": [
            video_dto(v, ignored)
            | {
                "channel_name": names.get(v.channel_id),
                "rule_name": rules.get(v.leaving_rule_id or 0),
            }
            for v in rows
        ],
    }


@router.get("/events")
def events(
    limit: int = Query(100, ge=1, le=500),
    before: int | None = None,
    s: Session = Depends(get_session),
) -> dict[str, Any]:
    q = select(CleanupEvent)
    if before is not None:
        q = q.where(col(CleanupEvent.id) < before)
    items = s.exec(q.order_by(col(CleanupEvent.id).desc()).limit(limit)).all()
    count, total = s.exec(select(func.count(), func.sum(CleanupEvent.bytes_freed))).one()
    return {"items": list(items), "total_count": count, "total_bytes": total or 0}
