"""The YTarr browser extension: sends a person's YouTube cookies so their feeds stay readable.

Pairing: on their Profile page a signed-in person makes a token (shown once, stored hashed);
the extension keeps it and calls the bearer-token routes below. A new token replaces the old.
"""

from __future__ import annotations

import hashlib
import secrets
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from ytarr.api.users import clean_cookies, profile_dto, store_cookies
from ytarr.auth import check_rate, record_failure, require_user
from ytarr.db.models import User, utcnow
from ytarr.db.session import get_session
from ytarr.logs import get_logger
from ytarr.services import crypto

log = get_logger(__name__)
router = APIRouter(prefix="/api", tags=["extension"])
TOKEN_PREFIX = "ytx_"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ---- pairing, from the signed-in web UI ----


@router.post("/me/extension")
def pair(me: User = Depends(require_user), s: Session = Depends(get_session)) -> dict[str, Any]:
    """A new extension token; any earlier one stops working."""
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    me.ext_token_hash = _hash(token)
    me.ext_paired_at, me.ext_synced_at, me.ext_browser = utcnow(), None, None
    s.add(me)
    s.commit()
    return {"token": token, "profile": profile_dto(me)}


@router.delete("/me/extension")
def unpair(me: User = Depends(require_user), s: Session = Depends(get_session)) -> dict:
    me.ext_token_hash = me.ext_paired_at = me.ext_synced_at = me.ext_browser = None
    s.add(me)
    s.commit()
    return profile_dto(me)


# ---- called by the extension ----


def extension_user(
    request: Request,
    authorization: str = Header(""),
    s: Session = Depends(get_session),
) -> User:
    # Its own bucket: a stale extension mustn't lock its owner out of the password login.
    ip = "ext:" + (request.client.host if request.client else "?")
    check_rate(ip)
    scheme, _, token = authorization.partition(" ")
    user = None
    if scheme.lower() == "bearer" and token.startswith(TOKEN_PREFIX):
        user = s.exec(select(User).where(User.ext_token_hash == _hash(token.strip()))).first()
    if user is None:
        record_failure(ip)
        raise HTTPException(401, "This extension isn't connected. Make a new code in YTarr.")
    return user


def _status(u: User) -> dict[str, Any]:
    return {
        "user": u.username,
        "cookies": u.yt_cookies_enc is not None,
        "feed_error": u.yt_feed_error,
        "synced_at": u.ext_synced_at,
    }


@router.get("/extension/status")
def ext_status(me: User = Depends(extension_user)) -> dict[str, Any]:
    return _status(me)


@router.delete("/extension")
def ext_disconnect(me: User = Depends(extension_user), s: Session = Depends(get_session)) -> dict:
    """The extension's own Disconnect: its token stops working."""
    return {"ok": unpair(me, s) is not None}


class Cookie(BaseModel):
    """One cookie as the browser's cookies API gives it."""

    domain: str = Field(max_length=255)
    name: str = Field(max_length=255)
    value: str = Field(max_length=8192)
    path: str = Field("/", max_length=1024)
    secure: bool = False
    httpOnly: bool = False  # noqa: N815 (the browser's name)
    hostOnly: bool = False  # noqa: N815
    expirationDate: float | None = None  # noqa: N815 (absent for session cookies)


class CookieUpload(BaseModel):
    cookies: list[Cookie] = Field(max_length=400)
    browser: str | None = Field(None, max_length=100)


def to_netscape(cookies: list[Cookie]) -> str:
    """The browser's cookies as a Netscape cookies.txt, which is what yt-dlp reads."""
    lines = ["# Netscape HTTP Cookie File"]
    for c in cookies:
        fields = [c.domain, c.name, c.value, c.path]
        if any(ch in f for f in fields for ch in "\t\r\n"):
            continue  # can't be written to the format; never a YouTube sign-in cookie
        domain = c.domain if c.hostOnly or c.domain.startswith(".") else "." + c.domain
        prefix = "#HttpOnly_" if c.httpOnly else ""
        lines.append(
            "\t".join(
                [
                    prefix + domain,
                    "FALSE" if c.hostOnly else "TRUE",
                    c.path,
                    "TRUE" if c.secure else "FALSE",
                    str(int(c.expirationDate or 0)),
                    c.name,
                    c.value,
                ]
            )
        )
    return "\n".join(lines) + "\n"


@router.post("/extension/cookies")
async def ext_cookies(
    body: CookieUpload, me: User = Depends(extension_user), s: Session = Depends(get_session)
) -> dict[str, Any]:
    if not any(c.name in ("SID", "__Secure-3PSID", "SAPISID") for c in body.cookies):
        raise HTTPException(422, "You're not signed in to YouTube in this browser.")
    cookies = clean_cookies(to_netscape(body.cookies))
    # Unchanged since the last send: nothing to check again.
    if me.yt_cookies_enc is None or crypto.decrypt(me.yt_cookies_enc) != cookies:
        await store_cookies(me, s, cookies, "Sign in to YouTube again in this browser.")
        log.info("extension sent new YouTube cookies", user=me.username)
    me.ext_synced_at, me.ext_browser = utcnow(), body.browser
    s.add(me)
    s.commit()
    return _status(me)
