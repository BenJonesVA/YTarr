"""Where notifications go: Apprise URLs, each with its own choice of events."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlmodel import Session, select

from ytarr.auth import require_admin
from ytarr.db.models import Notifier
from ytarr.db.session import get_session
from ytarr.services import activity, crypto, notify

router = APIRouter(
    prefix="/api/notifications", tags=["notifications"], dependencies=[Depends(require_admin)]
)
NOT_FOUND = "No such notification target"


def _dto(n: Notifier) -> dict[str, Any]:
    url = notify.url_of(n)
    return {
        "id": n.id,
        "name": n.name,
        "service": notify.validate(url) if url else None,
        "url": notify.masked(url) if url else None,  # never the secrets
        "events": n.events,
        "enabled": n.enabled,
        "last_sent_at": n.last_sent_at,
        "last_error": n.last_error if url else "Can't read the saved URL; enter it again",
    }


def _check_url(url: str) -> str:
    url = url.strip()
    if not notify.validate(url):
        raise HTTPException(
            422, "That URL isn't one Apprise understands. Check the examples for your service."
        )
    return url


class NotifierIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    url: str = Field(min_length=3, max_length=2000)
    events: list[notify.Event] = Field(default_factory=lambda: list(notify.DEFAULT_EVENTS))
    enabled: bool = True

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()


class NotifierPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=80)
    url: str | None = Field(None, min_length=3, max_length=2000)  # absent: keep the saved one
    events: list[notify.Event] | None = None
    enabled: bool | None = None


class TestIn(BaseModel):
    url: str | None = Field(None, max_length=2000)  # an unsaved URL, from the form
    id: int | None = None  # or a saved target


@router.get("")
def list_notifiers(s: Session = Depends(get_session)) -> dict[str, Any]:
    rows = s.exec(select(Notifier).order_by(Notifier.id)).all()
    return {
        "notifiers": [_dto(n) for n in rows],
        "events": [{"id": e.value, "label": text} for e, text in notify.EVENT_LABELS.items()],
        "defaults": [e.value for e in notify.DEFAULT_EVENTS],
    }


@router.post("", status_code=201)
def create(body: NotifierIn, s: Session = Depends(get_session)) -> dict[str, Any]:
    n = Notifier(
        name=body.name,
        url_enc=crypto.encrypt(_check_url(body.url)),
        events=[e.value for e in dict.fromkeys(body.events)],
        enabled=body.enabled,
    )
    s.add(n)
    activity.record(s, "settings", f"Notifications: added {n.name}")
    s.commit()
    s.refresh(n)
    return _dto(n)


@router.patch("/{nid}")
def update(nid: int, body: NotifierPatch, s: Session = Depends(get_session)) -> dict[str, Any]:
    n = s.get(Notifier, nid)
    if n is None:
        raise HTTPException(404, NOT_FOUND)
    if body.name is not None:
        n.name = body.name.strip()
    if body.url:
        n.url_enc, n.last_error = crypto.encrypt(_check_url(body.url)), None
    if body.events is not None:
        n.events = [e.value for e in dict.fromkeys(body.events)]
    if body.enabled is not None:
        n.enabled = body.enabled
    s.add(n)
    s.commit()
    s.refresh(n)
    return _dto(n)


@router.delete("/{nid}")
def delete(nid: int, s: Session = Depends(get_session)) -> dict[str, bool]:
    n = s.get(Notifier, nid)
    if n is None:
        raise HTTPException(404, NOT_FOUND)
    activity.record(s, "settings", f"Notifications: removed {n.name}")
    s.delete(n)
    s.commit()
    return {"ok": True}


@router.post("/test")
async def test(body: TestIn, s: Session = Depends(get_session)) -> dict[str, Any]:
    if body.url:
        url = _check_url(body.url)
    elif body.id is not None and (n := s.get(Notifier, body.id)):
        url = notify.url_of(n) or ""
    else:
        raise HTTPException(422, "Enter a URL to test")
    msg = notify.Message(
        notify.Event.HEALTH, "YTarr test", "If you can read this, YTarr's notifications work."
    )
    err = await notify.send(url, msg)
    return {"ok": err is None, "error": err}
