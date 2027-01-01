"""Users (admin) and each person's own profile: YouTube handle and private YouTube cookies."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlmodel import Session, col, func, select

from ytarr import permissions
from ytarr.auth import require_admin, require_user, user_dto
from ytarr.db.models import (
    ChannelRequest,
    CustomRole,
    Recommendation,
    RequestStatus,
    Role,
    User,
    utcnow,
)
from ytarr.db.session import get_session
from ytarr.plex import config as plex_config
from ytarr.plex import tv
from ytarr.services import activity, crypto
from ytarr.services import channels as channel_svc
from ytarr.services.youtube_urls import InvalidChannelInput
from ytarr.services.ytdlp import Throttled, YtdlpError, run_op

router = APIRouter(prefix="/api", tags=["users"])
MAX_COOKIES_BYTES = 1024 * 1024
_COOKIE_DOMAINS = ("youtube.com", "google.com")


# ---- admin: everyone ----


def _admin_dto(u: User, pending: int) -> dict[str, Any]:
    return user_dto(u) | {
        "plex_username": u.plex_username,
        "plex_owner": u.plex_owner,
        "local": u.password_hash is not None,
        "auto_approve": u.auto_approve,
        "yt_handle": u.yt_handle,
        "yt_cookies": u.yt_cookies_enc is not None,
        "created_at": u.created_at,
        "last_login_at": u.last_login_at,
        "pending_requests": pending,
        "plex_email": u.plex_email,
        # Invited, not signed in yet.
        "invited": u.invited_at is not None and u.last_login_at is None,
        "invited_at": u.invited_at,
    }


@router.get("/users", dependencies=[Depends(require_admin)])
def list_users(s: Session = Depends(get_session)) -> list[dict[str, Any]]:
    pending = dict(
        s.exec(
            select(ChannelRequest.user_id, func.count())
            .where(ChannelRequest.status == RequestStatus.PENDING)
            .group_by(col(ChannelRequest.user_id))
        ).all()
    )
    users = s.exec(select(User).order_by(col(User.role), col(User.username))).all()
    return [_admin_dto(u, pending.get(u.id or 0, 0)) for u in users]


class Invite(BaseModel):
    plex: str = Field(min_length=2, max_length=200, description="Plex username or email")
    plex_id: int | None = Field(None, description="From the Plex friends list, when known")
    role: Role = Role.USER
    role_id: int | None = None
    auto_approve: bool = False


def _check_role_id(s: Session, role: Role, role_id: int | None) -> int | None:
    """Admins don't carry a custom role; a regular user's must exist."""
    if role == Role.ADMIN or role_id is None:
        return None
    if s.get(CustomRole, role_id) is None:
        raise HTTPException(422, "No such role")
    return role_id


@router.post("/users/invite", status_code=201)
def invite(
    body: Invite, me: User = Depends(require_admin), s: Session = Depends(get_session)
) -> dict[str, Any]:
    """Let one Plex account sign in while YTarr is invite-only."""
    who = body.plex.strip()
    email = who if "@" in who else None
    for u in s.exec(select(User)).all():
        same = (body.plex_id is not None and u.plex_id == body.plex_id) or who.lower() in (
            (u.plex_username or "").lower(),
            (u.plex_email or "").lower(),
            u.username.lower() if u.password_hash is None else "",
        )
        if same:
            raise HTTPException(
                409, f"{who} is already {'invited' if u.last_login_at is None else 'in'}"
            )
    u = User(
        username=who,
        role=body.role,
        role_id=_check_role_id(s, body.role, body.role_id),
        auto_approve=body.auto_approve,
        plex_id=body.plex_id,
        plex_username=None if email else who,
        plex_email=email,
        invited_at=utcnow(),
        invited_by=me.username,
    )
    s.add(u)
    activity.record(s, "users", f"{me.username} invited {who}")
    s.commit()
    return _admin_dto(u, 0)


@router.get("/users/plex-friends", dependencies=[Depends(require_admin)])
async def plex_friends(s: Session = Depends(get_session)) -> list[dict[str, Any]]:
    """People the Plex server is shared with, marked with whether they're already in YTarr."""
    cfg = plex_config.load(s)
    if not cfg.token:
        return []
    try:
        friends = await tv.shared_users(cfg, cfg.machine_id)
    except tv.PlexTvError as e:
        raise HTTPException(502, f"Couldn't list your Plex users: {e}") from e
    known = {u.plex_id: u for u in s.exec(select(User)).all() if u.plex_id is not None}
    names = {
        (u.plex_username or u.plex_email or "").lower(): u
        for u in s.exec(select(User).where(col(User.plex_id).is_(None))).all()
    }
    out = []
    for f in friends:
        u = (
            known.get(f["id"])
            or names.get(f["username"].lower())
            or (names.get((f["email"] or "").lower()) if f["email"] else None)
        )
        status = None if u is None else ("invited" if u.last_login_at is None else "joined")
        out.append(f | {"status": status})
    return sorted(out, key=lambda f: (f["status"] is not None, f["username"].lower()))


class UserPatch(BaseModel):
    role: Role | None = None
    # With role "user": the custom role to give them, or null for none. Ignored when left out.
    role_id: int | None = None
    auto_approve: bool | None = None


def _admins(s: Session) -> int:
    return len(s.exec(select(User.id).where(User.role == Role.ADMIN)).all())


@router.patch("/users/{user_id}")
def patch_user(
    user_id: int,
    body: UserPatch,
    me: User = Depends(require_admin),
    s: Session = Depends(get_session),
) -> dict[str, Any]:
    u = s.get(User, user_id)
    if u is None:
        raise HTTPException(404, "No such user")
    if body.role is not None and body.role != u.role:
        if u.role == Role.ADMIN and _admins(s) <= 1:
            raise HTTPException(409, "YTarr needs at least one admin")
        u.role = body.role
    if body.role is not None or "role_id" in body.model_fields_set:
        before = permissions.role_name(s, u)
        u.role_id = _check_role_id(s, u.role, body.role_id)
        after = permissions.role_name(s, u)
        if after != before:
            activity.record(s, "users", f"{me.username} made {u.username} {after}")
    if body.auto_approve is not None:
        u.auto_approve = body.auto_approve
    s.add(u)
    s.commit()
    return _admin_dto(u, 0)


# ---- admin: custom roles ----


class RoleIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    permissions: list[str] = Field(default_factory=list, max_length=20)


def _role_dto(r: CustomRole, users: int) -> dict[str, Any]:
    return {"id": r.id, "name": r.name, "permissions": r.permissions, "users": users}


def _save_role(s: Session, r: CustomRole, body: RoleIn) -> None:
    name = body.name.strip()
    if name.lower() in ("admin", "user"):
        raise HTTPException(409, f"{name} is a built-in role")
    clash = s.exec(select(CustomRole).where(func.lower(CustomRole.name) == name.lower())).first()
    if clash is not None and clash.id != r.id:
        raise HTTPException(409, f"There's already a role called {clash.name}")
    r.name, r.permissions = name, permissions.clean(body.permissions)
    s.add(r)


@router.get("/roles", dependencies=[Depends(require_admin)])
def list_roles(s: Session = Depends(get_session)) -> dict[str, Any]:
    counts = dict(
        s.exec(
            select(User.role_id, func.count())
            .where(col(User.role_id).is_not(None), User.role == Role.USER)
            .group_by(col(User.role_id))
        ).all()
    )
    roles = s.exec(select(CustomRole).order_by(func.lower(CustomRole.name))).all()
    return {
        "catalog": permissions.CATALOG,
        "roles": [_role_dto(r, counts.get(r.id, 0)) for r in roles],
    }


@router.post("/roles", status_code=201)
def create_role(
    body: RoleIn, me: User = Depends(require_admin), s: Session = Depends(get_session)
) -> dict[str, Any]:
    r = CustomRole(name="")
    _save_role(s, r, body)
    activity.record(s, "users", f"{me.username} created the {r.name} role")
    s.commit()
    s.refresh(r)
    return _role_dto(r, 0)


@router.put("/roles/{role_id}")
def update_role(
    role_id: int, body: RoleIn, me: User = Depends(require_admin), s: Session = Depends(get_session)
) -> dict[str, Any]:
    r = s.get(CustomRole, role_id)
    if r is None:
        raise HTTPException(404, "No such role")
    _save_role(s, r, body)
    activity.record(s, "users", f"{me.username} changed the {r.name} role")
    s.commit()
    users = len(s.exec(select(User.id).where(User.role_id == role_id)).all())
    return _role_dto(r, users)


@router.delete("/roles/{role_id}")
def delete_role(
    role_id: int, me: User = Depends(require_admin), s: Session = Depends(get_session)
) -> dict[str, bool]:
    """Its users become plain users (the foreign key sets their role_id to null)."""
    r = s.get(CustomRole, role_id)
    if r is None:
        raise HTTPException(404, "No such role")
    for u in s.exec(select(User).where(User.role_id == role_id)).all():
        u.role_id = None
        s.add(u)
    activity.record(s, "users", f"{me.username} deleted the {r.name} role")
    s.delete(r)
    s.commit()
    return {"ok": True}


@router.delete("/users/{user_id}")
def delete_user(
    user_id: int, me: User = Depends(require_admin), s: Session = Depends(get_session)
) -> dict[str, bool]:
    u = s.get(User, user_id)
    if u is None:
        raise HTTPException(404, "No such user")
    if u.id == me.id:
        raise HTTPException(409, "You can't remove yourself")
    if u.role == Role.ADMIN and _admins(s) <= 1:
        raise HTTPException(409, "YTarr needs at least one admin")
    activity.record(s, "users", f"{me.username} removed {u.username}")
    s.delete(u)  # their requests and recommendations go with them (ON DELETE CASCADE)
    s.commit()
    return {"ok": True}


# ---- everyone: their own profile ----


def profile_dto(u: User) -> dict[str, Any]:
    return user_dto(u) | {
        "auto_approve": u.auto_approve,
        "yt_handle": u.yt_handle,
        "yt_channel_id": u.yt_channel_id,
        "password": u.password_hash is not None,
        "yt_cookies": u.yt_cookies_enc is not None,
        "yt_feed_ok_at": u.yt_feed_ok_at,
        "yt_feed_error": u.yt_feed_error,
        "recs_refreshed_at": u.recs_refreshed_at,
        "plex_history": bool((u.plex_watch or {}).get("watched")),
        "extension": {
            "paired": u.ext_token_hash is not None,
            "pending": u.ext_next_hash is not None,  # downloaded, not used yet
            "browser": u.ext_browser,
            "paired_at": u.ext_paired_at,
            "synced_at": u.ext_synced_at,
        },
    }


@router.get("/me/profile")
def get_profile(me: User = Depends(require_user)) -> dict[str, Any]:
    return profile_dto(me)


class HandleBody(BaseModel):
    handle: str = Field("", max_length=200)


@router.put("/me/youtube")
async def set_handle(
    body: HandleBody, me: User = Depends(require_user), s: Session = Depends(get_session)
) -> dict[str, Any]:
    raw = body.handle.strip()
    if not raw:
        me.yt_handle = me.yt_channel_id = None
    else:
        if not raw.startswith(("@", "http", "UC", "www.", "youtube.com")):
            raw = "@" + raw
        try:
            meta = await channel_svc.resolve(raw)
        except InvalidChannelInput as e:
            raise HTTPException(422, str(e)) from e
        except Throttled as e:
            raise HTTPException(503, str(e)) from e
        except YtdlpError as e:
            raise HTTPException(422, f"Couldn't find that channel: {e.classified.summary}") from e
        me.yt_handle = meta.get("handle") or raw
        me.yt_channel_id = meta["id"]
    s.add(me)
    s.commit()
    return profile_dto(me)


def clean_cookies(text: str) -> str:
    """Keep only YouTube/Google cookies from a Netscape cookies.txt; reject anything else."""
    keep = ["# Netscape HTTP Cookie File"]
    for line in text.splitlines():
        if not line.strip() or (line.startswith("#") and not line.startswith("#HttpOnly_")):
            continue
        parts = line.split("\t")
        if len(parts) != 7:
            raise HTTPException(422, "That isn't a cookies.txt file (Netscape format)")
        domain = parts[0].removeprefix("#HttpOnly_").lstrip(".").lower()
        if any(domain == d or domain.endswith("." + d) for d in _COOKIE_DOMAINS):
            keep.append(line)
    if len(keep) == 1:
        raise HTTPException(422, "No YouTube cookies in that file")
    return "\n".join(keep) + "\n"


async def store_cookies(
    me: User, s: Session, cookies: str, retry: str = "Export them again."
) -> None:
    """Check cleaned cookies with YouTube (a signed-in Home feed), then keep them encrypted."""
    try:
        res = await run_op("feed", url=":ytrec", limit=3, timeout=120, user_cookies=cookies)
    except Throttled as e:
        raise HTTPException(503, str(e)) from e
    except YtdlpError as e:
        raise HTTPException(422, f"YouTube refused these cookies: {e.classified.summary}") from e
    if not res.get("entries"):
        raise HTTPException(422, f"YouTube didn't recognise these cookies as signed in. {retry}")
    me.yt_cookies_enc = crypto.encrypt(cookies)
    me.yt_feed_error = None
    s.add(me)
    s.commit()


@router.post("/me/youtube/cookies")
async def upload_cookies(
    file: UploadFile, me: User = Depends(require_user), s: Session = Depends(get_session)
) -> dict[str, Any]:
    data = await file.read(MAX_COOKIES_BYTES + 1)
    if len(data) > MAX_COOKIES_BYTES:
        raise HTTPException(413, "Cookies file is too large")
    try:
        cookies = clean_cookies(data.decode("utf-8"))
    except UnicodeDecodeError as e:
        raise HTTPException(422, "That isn't a text file") from e
    await store_cookies(me, s, cookies)
    return profile_dto(me)


@router.delete("/me/youtube/cookies")
def delete_cookies(me: User = Depends(require_user), s: Session = Depends(get_session)) -> dict:
    me.yt_cookies_enc = None
    me.yt_feed_error = None
    me.yt_feed_ok_at = None
    # Forget what came only from their YouTube account.
    for r in s.exec(select(Recommendation).where(Recommendation.user_id == me.id)).all():
        if not r.dismissed:
            s.delete(r)
    s.add(me)
    s.commit()
    return profile_dto(me)
