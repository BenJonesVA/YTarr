"""Plex settings, connection test, plex.tv sign-in, and the metadata provider's URL."""

from __future__ import annotations

import secrets
from pathlib import PurePosixPath, PureWindowsPath
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ValidationError
from sqlalchemy import update
from sqlmodel import Session, col

from ytarr import scheduler
from ytarr.auth import require_user
from ytarr.db.models import Video
from ytarr.db.session import get_session
from ytarr.plex import client, config
from ytarr.plex.client import Plex, PlexError
from ytarr.plex.config import PlexSettings
from ytarr.plex.provider import IDENTIFIER, PREFIX
from ytarr.services import activity, jobs
from ytarr.services import settings as settings_svc

router = APIRouter(prefix="/api/plex", tags=["plex"], dependencies=[Depends(require_user)])
PLEX_TV = "https://plex.tv/api/v2"


def _dto(cfg: PlexSettings, request: Request, s: Session) -> dict[str, Any]:
    base = cfg.ytarr_url or str(request.base_url).rstrip("/")
    return cfg.model_dump(exclude={"token", "provider_token", "client_id"}) | {
        "token_set": bool(cfg.token),
        "configured": cfg.configured,
        "provider_url": f"{base}{PREFIX}/{cfg.provider_token}",
        "library_subdir": settings_svc.load_settings(s).library_subdir,
        "last_sync": jobs.last_runs().get("plex_sync"),
    }


@router.get("")
def get_plex(request: Request, s: Session = Depends(get_session)) -> dict[str, Any]:
    return _dto(config.load(s), request, s)


@router.put("")
def put_plex(
    body: dict[str, Any], request: Request, s: Session = Depends(get_session)
) -> dict[str, Any]:
    cur = config.load(s)
    allowed = set(PlexSettings.model_fields) - {"provider_token", "client_id"}
    patch = {k: v for k, v in body.items() if k in allowed}
    if patch.get("token") is None:
        patch.pop("token", None)  # absent or null: keep the stored token
    try:
        new = PlexSettings.model_validate(cur.model_dump() | patch)
    except ValidationError as e:
        raise HTTPException(422, e.errors(include_url=False, include_context=False)) from e
    if new.enabled and not (new.url and new.section_id):
        raise HTTPException(422, "Pick a Plex server and library before turning Plex on")
    config.save(s, new)
    if (cur.configured and not new.configured) or cur.section_id != new.section_id:
        _forget_watch_state(s)  # stale watch data must not drive cleanup rules
    if new.enabled != cur.enabled:
        activity.record(s, "settings", "Plex " + ("connected" if new.enabled else "disconnected"))
    s.commit()
    if scheduler.scheduler.running:
        scheduler.configure()
    return _dto(new, request, s)


def _forget_watch_state(s: Session) -> None:
    s.exec(  # type: ignore[call-overload]
        update(Video)
        .where(col(Video.plex_rating_key).is_not(None) | col(Video.plex_views).is_not(None))
        .values(plex_rating_key=None, plex_views=None, plex_last_viewed_at=None)
    )


class TestIn(BaseModel):
    url: str
    token: str | None = None  # None: use the stored token


@router.post("/test")
async def test(body: TestIn, s: Session = Depends(get_session)) -> dict[str, Any]:
    """Connect with these details; list TV libraries and guess where YTarr's folder is."""
    cur = config.load(s)
    cfg = cur.model_copy(update={"url": PlexSettings._url(body.url)})
    if body.token is not None:
        cfg.token = body.token.strip()
    subdir = settings_svc.load_settings(s).library_subdir
    try:
        async with Plex(cfg) as plex:
            server = await plex.server()
            sections = [x for x in await plex.sections() if x["type"] == "show"]
    except PlexError as e:
        raise HTTPException(502, str(e)) from e
    for sec in sections:
        sec["library_path"] = _guess_path(sec["locations"], subdir)
    return {"server": server, "sections": sections}


def _guess_path(locations: list[str], subdir: str) -> str | None:
    """The library location that ends like YTarr's folder ("YouTube"), else the only one."""
    last = PurePosixPath(subdir).name.casefold()
    for loc in locations:
        name = (PureWindowsPath if "\\" in loc else PurePosixPath)(loc).name
        if name.casefold() == last:
            return loc
    return locations[0] if len(locations) == 1 else None


@router.post("/provider/install")
async def install_provider(request: Request, s: Session = Depends(get_session)) -> dict[str, Any]:
    """Add (or re-point) the metadata provider in Plex and make sure a "YTarr" agent uses it."""
    cfg = config.load(s)
    if not cfg.url:
        raise HTTPException(422, "Connect to Plex first")
    url = _dto(cfg, request, s)["provider_url"]
    try:
        async with Plex(cfg) as plex:
            mine = [p for p in await plex.providers() if p.get("identifier") == IDENTIFIER]
            if not mine:
                await plex.add_provider(url)
            elif mine[0].get("uri") != url:
                await plex.add_provider(url, mine[0]["id"])
            agents = [a for a in await plex.agents() if a.get("primaryIdentifier") == IDENTIFIER]
            if not agents:
                await plex.add_agent("YTarr", IDENTIFIER)
                agents = [
                    a for a in await plex.agents() if a.get("primaryIdentifier") == IDENTIFIER
                ]
    except PlexError as e:
        raise HTTPException(
            502, f"{e} Check that Plex can reach YTarr at {url.split(PREFIX)[0]}."
        ) from e
    activity.record(s, "settings", "Metadata provider added to Plex")
    s.commit()
    return {"agent": agents[0].get("title") if agents else None}


@router.post("/provider/regenerate")
def regenerate(request: Request, s: Session = Depends(get_session)) -> dict[str, Any]:
    cfg = config.load(s)
    cfg.provider_token = secrets.token_urlsafe(18)
    config.save(s, cfg)
    activity.record(s, "settings", "Plex metadata provider URL changed")
    s.commit()
    return _dto(cfg, request, s)


# Sign in with plex.tv (PIN flow): the browser opens Plex's sign-in page, we poll for the token.


def _tv_headers(cfg: PlexSettings) -> dict[str, str]:
    return client.headers(cfg.model_copy(update={"token": ""}))


@router.post("/pin")
async def start_pin(s: Session = Depends(get_session)) -> dict[str, Any]:
    cfg = config.load(s)
    try:
        async with httpx.AsyncClient(timeout=15, transport=client.transport) as c:
            r = await c.post(f"{PLEX_TV}/pins", params={"strong": "true"}, headers=_tv_headers(cfg))
            r.raise_for_status()
            pin = r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise HTTPException(502, f"Couldn't reach plex.tv: {type(e).__name__}") from e
    url = httpx.URL(
        "https://app.plex.tv/auth",
        fragment="?"
        + str(
            httpx.QueryParams(
                {
                    "clientID": cfg.client_id,
                    "code": pin["code"],
                    "context[device][product]": "YTarr",
                }
            )
        ),
    )
    return {"id": pin["id"], "auth_url": str(url)}


@router.get("/pin/{pin_id}")
async def check_pin(pin_id: int, s: Session = Depends(get_session)) -> dict[str, bool]:
    """True once the user approved: the token is saved (never sent to the browser)."""
    cfg = config.load(s)
    try:
        async with httpx.AsyncClient(timeout=15, transport=client.transport) as c:
            r = await c.get(f"{PLEX_TV}/pins/{pin_id}", headers=_tv_headers(cfg))
            r.raise_for_status()
            token = r.json().get("authToken")
    except (httpx.HTTPError, ValueError) as e:
        raise HTTPException(502, f"Couldn't reach plex.tv: {type(e).__name__}") from e
    if not token:
        return {"done": False}
    cfg.token = token
    config.save(s, cfg)
    activity.record(s, "settings", "Signed in to Plex")
    s.commit()
    return {"done": True}
