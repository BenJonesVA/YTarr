"""Sign-in: the local admin's password, or a Plex account that can open our Plex server."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from ytarr import auth
from ytarr.db.models import Role, User, utcnow
from ytarr.db.session import get_session
from ytarr.logs import get_logger
from ytarr.plex import config as plex_config
from ytarr.plex import tv
from ytarr.plex.client import Plex, PlexError
from ytarr.plex.config import PlexSettings
from ytarr.services import activity

log = get_logger(__name__)
router = APIRouter(prefix="/api/auth", tags=["auth"])
PIN_KEY = "plex_pin"


class Credentials(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class SetupBody(Credentials):
    password: str = Field(min_length=8, max_length=256)


def _plex_ready(cfg: PlexSettings) -> bool:
    return bool(cfg.url and cfg.token)


@router.get("/state")
def state(request: Request, s: Session = Depends(get_session)) -> dict[str, object]:
    uid = request.session.get(auth.SESSION_KEY)
    user = s.get(User, uid) if isinstance(uid, int) else None
    return {
        "setup_required": not auth.has_users(s),
        "plex_login": _plex_ready(plex_config.load(s)),
        "user": auth.user_dto(user) if user else None,
    }


@router.get("/me")
def me(user: User = Depends(auth.require_user)) -> dict[str, object]:
    return auth.user_dto(user)


@router.post("/setup")
def setup(body: SetupBody, request: Request, s: Session = Depends(get_session)) -> dict[str, Any]:
    if auth.has_users(s):
        raise HTTPException(409, "Already set up")
    user = User(
        username=body.username,
        role=Role.ADMIN,
        auto_approve=True,
        password_hash=auth.hash_password(body.password),
        last_login_at=utcnow(),
    )
    s.add(user)
    s.commit()
    auth.sign_in(request, user)
    return {"user": auth.user_dto(user)}


@router.post("/login")
def login(body: Credentials, request: Request, s: Session = Depends(get_session)) -> dict[str, Any]:
    ip = request.client.host if request.client else "?"
    auth.check_rate(ip)
    user = auth.local_admin(s, body.username)
    if not user or not auth.verify_password(user.password_hash or "", body.password):
        auth.record_failure(ip)
        raise HTTPException(401, "Wrong username or password")
    user.last_login_at = utcnow()
    s.add(user)
    s.commit()
    auth.sign_in(request, user)
    return {"user": auth.user_dto(user)}


@router.post("/logout")
def logout(request: Request) -> dict[str, bool]:
    request.session.clear()
    return {"ok": True}


# Sign in with Plex. The PIN id is kept in this browser's session so nobody else can claim it.


@router.post("/plex/pin")
async def plex_pin(request: Request, s: Session = Depends(get_session)) -> dict[str, Any]:
    cfg = plex_config.load(s)
    if not _plex_ready(cfg):
        raise HTTPException(409, "Plex sign-in isn't set up yet: connect YTarr to Plex first")
    try:
        pin = await tv.start_pin(cfg)
    except tv.PlexTvError as e:
        raise HTTPException(502, str(e)) from e
    request.session[PIN_KEY] = pin["id"]
    return pin


async def _machine_id(s: Session, cfg: PlexSettings) -> str:
    """Our server's id; asked fresh and remembered, so a brief Plex outage doesn't block sign-in."""
    try:
        async with Plex(cfg) as plex:
            mid = (await plex.server())["machine_id"] or ""
    except PlexError as e:
        log.warning("plex unreachable during sign-in", error=str(e))
        mid = ""
    if mid and mid != cfg.machine_id:
        cfg.machine_id = mid
        plex_config.save(s, cfg)
        s.commit()
    return mid or cfg.machine_id


@router.get("/plex/pin/{pin_id}")
async def plex_pin_check(
    pin_id: int, request: Request, s: Session = Depends(get_session)
) -> dict[str, Any]:
    if request.session.get(PIN_KEY) != pin_id:
        raise HTTPException(403, "That sign-in started in another browser; start again")
    cfg = plex_config.load(s)
    try:
        token = await tv.pin_token(cfg, pin_id)
        if not token:
            return {"done": False}
        request.session.pop(PIN_KEY, None)  # a PIN signs in once
        acct = await tv.account(cfg, token)
        machine = await _machine_id(s, cfg)
        if not machine:
            raise HTTPException(503, "Can't reach your Plex server to check access; try again")
        access = await tv.server_access(cfg, token, machine)
    except tv.PlexTvError as e:
        raise HTTPException(502, str(e)) from e
    if access is None:
        raise HTTPException(403, f"{acct['username']} doesn't have access to this Plex server")

    user = s.exec(select(User).where(User.plex_id == acct["id"])).first()
    if user is None:
        if access == "owner":
            role = Role.ADMIN  # the server's owner runs YTarr
        elif not auth.has_users(s):
            raise HTTPException(403, "The Plex server's owner has to sign in first")
        elif not cfg.allow_shared_users:
            raise HTTPException(403, "Sign-in for shared Plex users is turned off in YTarr")
        else:
            role = Role.USER
        user = User(
            username=acct["username"],
            role=role,
            auto_approve=role == Role.ADMIN,
            plex_id=acct["id"],
        )
        activity.record(s, "users", f"{acct['username']} joined with Plex ({role.value})")
    elif user.role != Role.ADMIN and not cfg.allow_shared_users:
        raise HTTPException(403, "Sign-in for shared Plex users is turned off in YTarr")
    user.plex_owner = access == "owner"
    user.plex_username = acct["username"]
    user.plex_thumb = acct["thumb"]
    user.last_login_at = utcnow()
    s.add(user)
    s.commit()
    auth.sign_in(request, user)
    return {"done": True, "user": auth.user_dto(user)}
