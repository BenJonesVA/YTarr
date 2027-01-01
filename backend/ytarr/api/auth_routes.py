"""Sign-in: the local admin's password, or a Plex account that can open our Plex server."""

from __future__ import annotations

import os
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlmodel import Session, col, select

from ytarr import auth
from ytarr.db.models import Role, User, utcnow
from ytarr.db.session import get_session
from ytarr.logs import get_logger
from ytarr.plex import config as plex_config
from ytarr.plex import tv
from ytarr.plex.client import Plex, PlexError
from ytarr.plex.config import PlexSettings
from ytarr.services import activity, notify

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


def password_login(cfg: PlexSettings) -> bool:
    """Whether the password form works. It always does when Plex sign-in can't, and the
    YTARR_PASSWORD_LOGIN environment variable turns it back on for an admin locked out."""
    override = os.environ.get("YTARR_PASSWORD_LOGIN", "").strip().lower()
    return not cfg.plex_only or not _plex_ready(cfg) or override in {"1", "true", "yes", "on"}


@router.get("/state")
def state(request: Request, s: Session = Depends(get_session)) -> dict[str, object]:
    user = auth.current_user(request, s)
    cfg = plex_config.load(s)
    return {
        "setup_required": not auth.has_users(s),
        "plex_login": _plex_ready(cfg),
        "password_login": password_login(cfg),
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
    auth.sign_in(request, s, user)
    return {"user": auth.user_dto(user)}


@router.post("/login")
def login(body: Credentials, request: Request, s: Session = Depends(get_session)) -> dict[str, Any]:
    ip = auth.client_ip(request)
    auth.check_password_rate(ip)
    if not password_login(plex_config.load(s)):
        raise HTTPException(403, "Password sign-in is turned off. Sign in with Plex.")
    user = auth.local_admin(s, body.username)
    if not user or not auth.verify_password(user.password_hash or "", body.password):
        auth.record_password_failure(ip)
        raise HTTPException(401, "Wrong username or password")
    user.last_login_at = utcnow()
    s.add(user)
    s.commit()
    auth.sign_in(request, s, user)
    return {"user": auth.user_dto(user)}


@router.post("/logout")
def logout(request: Request, s: Session = Depends(get_session)) -> dict[str, bool]:
    auth.sign_out(request, s)
    return {"ok": True}


@router.post("/logout-others")
def logout_others(
    request: Request, me: User = Depends(auth.require_user), s: Session = Depends(get_session)
) -> dict[str, bool]:
    """Sign out everywhere but here, the browser extension included."""
    auth.cut_off(s, me, keep=request)
    s.commit()
    return {"ok": True}


class PasswordChange(BaseModel):
    current: str = Field(min_length=1, max_length=256)
    new: str = Field(min_length=8, max_length=256)


@router.put("/password")
def change_password(
    body: PasswordChange,
    request: Request,
    me: User = Depends(auth.require_user),
    s: Session = Depends(get_session),
) -> dict[str, bool]:
    """Set a new password and sign out everywhere else."""
    if me.password_hash is None:
        raise HTTPException(409, "You sign in with Plex, so there's no password to change")
    ip = auth.client_ip(request)
    auth.check_password_rate(ip)
    if not auth.verify_password(me.password_hash, body.current):
        auth.record_password_failure(ip)
        raise HTTPException(403, "Your current password isn't right")
    me.password_hash = auth.hash_password(body.new)
    auth.cut_off(s, me, keep=request)
    activity.record(s, "users", f"{me.username} changed their password")
    s.commit()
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


def _invite_for(s: Session, acct: dict[str, Any]) -> User | None:
    """An open invite naming this Plex account by username or email."""
    name = acct["username"].lower()
    email = (acct.get("email") or "").lower()
    for u in s.exec(
        select(User).where(col(User.plex_id).is_(None), col(User.password_hash).is_(None))
    ).all():
        if (u.plex_username or "").lower() == name or (
            email and (u.plex_email or "").lower() == email
        ):
            return u
    return None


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
    if user is None and access != "owner":
        if not auth.has_users(s):
            raise HTTPException(403, "The Plex server's owner has to sign in first")
        if not cfg.allow_shared_users:
            raise HTTPException(403, "Sign-in for shared Plex users is turned off in YTarr")
        user = _invite_for(s, acct)
        if user is None and cfg.invite_only:
            raise HTTPException(
                403, f"YTarr is invite-only. Ask its admin to invite {acct['username']}."
            )
    if user is None:
        role = Role.ADMIN if access == "owner" else Role.USER  # the server's owner runs YTarr
        user = User(username=acct["username"], role=role, auto_approve=role == Role.ADMIN)
        activity.record(s, "users", f"{acct['username']} joined with Plex ({role.value})")
        notify.emit(notify.Event.USERS, "New YTarr user", f"{acct['username']} joined with Plex")
    elif user.plex_id is None or user.last_login_at is None:
        activity.record(s, "users", f"{acct['username']} accepted their invite")
        notify.emit(
            notify.Event.USERS, "New YTarr user", f"{acct['username']} accepted their invite"
        )
    if user.role != Role.ADMIN and access != "owner" and not cfg.allow_shared_users:
        raise HTTPException(403, "Sign-in for shared Plex users is turned off in YTarr")
    user.plex_id = acct["id"]
    if user.password_hash is None:
        user.username = acct["username"]  # Plex accounts go by their Plex name
    user.plex_owner = access == "owner"
    user.plex_username = acct["username"]
    user.plex_thumb = acct["thumb"]
    user.last_login_at = utcnow()
    s.add(user)
    s.commit()
    auth.sign_in(request, s, user)
    return {"done": True, "user": auth.user_dto(user)}
