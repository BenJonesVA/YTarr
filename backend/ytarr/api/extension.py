"""The YTarr browser extension: sends a person's YouTube cookies so their feeds stay readable, and
videos they pick on YouTube to download (or to request, if they can't add videos themselves).

Pairing: on their Profile page a signed-in person downloads a copy of the extension with a token
inside, or makes a token to paste (shown once). Tokens are stored hashed; the extension calls the
bearer-token routes below with its own. A new token replaces the old: a pasted one at once, a
downloaded one when that copy is first used, so downloading doesn't cut off a working browser.
"""

from __future__ import annotations

import hashlib
import secrets
import time
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, Request, Response
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from ytarr import permissions
from ytarr.api.requests import NewRequest, create_request
from ytarr.api.users import clean_cookies, profile_dto, store_cookies
from ytarr.auth import check_rate, record_failure, require_user
from ytarr.db.models import ChannelRequest, RequestStatus, User, Video, VideoStatus, utcnow
from ytarr.db.session import get_session, session_scope
from ytarr.logs import get_logger
from ytarr.permissions import Perm
from ytarr.services import crypto, single
from ytarr.services import extension as ext_files
from ytarr.services.ytdlp import Throttled, YtdlpError
from ytarr.tasks import spawn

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
    me.ext_token_hash, me.ext_next_hash = _hash(token), None
    me.ext_paired_at, me.ext_synced_at, me.ext_browser = utcnow(), None, None
    s.add(me)
    s.commit()
    return {"token": token, "profile": profile_dto(me)}


class Download(BaseModel):
    browser: ext_files.Target
    # The address this person's browser uses for YTarr: the server can't tell behind a proxy.
    server: str = Field(
        max_length=300, pattern=r"^https?://([A-Za-z0-9._-]+|\[[0-9A-Fa-f:]+\])(:[0-9]{1,5})?$"
    )


@router.post("/me/extension/download")
def download(
    body: Download, me: User = Depends(require_user), s: Session = Depends(get_session)
) -> Response:
    """The extension as a zip that connects itself to this person's account."""
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    try:
        data = ext_files.build_zip(body.browser, body.server, token)
    except OSError as e:
        log.warning("the browser extension's files are missing", error=str(e))
        raise HTTPException(404, "This YTarr was installed without the browser extension") from e
    me.ext_next_hash = _hash(token)
    s.add(me)
    s.commit()
    return Response(
        data,
        media_type="application/zip",
        headers={
            "Content-Disposition": 'attachment; filename="ytarr-extension.zip"',
            "Cache-Control": "no-store",
        },
    )


@router.delete("/me/extension")
def unpair(me: User = Depends(require_user), s: Session = Depends(get_session)) -> dict:
    me.ext_token_hash = me.ext_next_hash = me.ext_browser = None
    me.ext_paired_at = me.ext_synced_at = None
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
        hashed = _hash(token.strip())
        user = s.exec(select(User).where(User.ext_token_hash == hashed)).first()
        if user is None:
            user = s.exec(select(User).where(User.ext_next_hash == hashed)).first()
            if user is not None:  # a downloaded copy's first call: it takes over
                user.ext_token_hash, user.ext_next_hash = hashed, None
                user.ext_paired_at, user.ext_synced_at, user.ext_browser = utcnow(), None, None
                s.add(user)
                s.commit()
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
        "extension_version": ext_files.version(),  # so it can say when it is out of date
    }


@router.get("/extension/status")
def ext_status(
    browser: Annotated[str | None, Query(max_length=100)] = None,
    me: User = Depends(extension_user),
    s: Session = Depends(get_session),
) -> dict[str, Any]:
    if browser and browser != me.ext_browser:
        me.ext_browser = browser
        s.add(me)
        s.commit()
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


# ---- videos picked on YouTube ----

# Looking a new video up can take minutes, so a send is answered at once and finished in the
# background. (user id, video id) -> being added now, or why the last try failed and when.
_adding: set[tuple[int, str]] = set()
_failed: dict[tuple[int, str], tuple[str, float]] = {}
FAILED_FOR = 600.0  # seconds a failure is still reported
MAX_ADDING = 20  # per person


def _video_state(s: Session, me: User, video_id: str) -> dict[str, Any]:
    """What the extension's button shows for a video, and whether sending it would do anything."""
    direct = Perm.VIDEOS in permissions.of(s, me)
    key = (me.id or 0, video_id)

    def state(name: str, can_send: bool, message: str | None = None) -> dict[str, Any]:
        return {
            "id": video_id,
            "state": name,
            "can_send": can_send,
            "message": message,
            "action": "download" if direct else "request",
        }

    if key in _adding:
        return state("adding", False)
    v = s.get(Video, video_id)
    if v is not None:
        if v.status in (VideoStatus.DOWNLOADED, VideoStatus.DOWNLOADING):
            return state(v.status.value, False)
        if v.status == VideoStatus.QUEUED:
            if direct and v.priority == 0:
                return state("queued", True, "In the queue. Send it to move it to the front.")
            return state("queued", False)
    if not direct:
        r = s.exec(
            select(ChannelRequest).where(
                ChannelRequest.user_id == me.id, ChannelRequest.video_id == video_id
            )
        ).first()
        if r is not None and r.status == RequestStatus.PENDING:
            return state("requested", False, "Waiting for an admin to approve it.")
        if r is not None and r.status == RequestStatus.DECLINED:
            return state("declined", False, r.note or "An admin declined this request.")
        if r is not None:
            return state("asked", False, "You asked for this before, but YTarr no longer has it.")
    if key in _failed:
        why, at = _failed[key]
        if time.monotonic() - at < FAILED_FOR:
            return state("failed", True, why)
        del _failed[key]
    if v is not None and v.status == VideoStatus.FAILED:
        return state("failed", True, "The download failed. Send it again to retry.")
    return state("none", True)


async def _send(user_id: int, video_id: str, url: str) -> None:
    """Queue the video, or file a request for it, as the person's permissions allow."""
    key = (user_id, video_id)
    why: str | None = None
    try:
        with session_scope() as s:
            me = s.get(User, user_id)
            if me is None:
                return
            if Perm.VIDEOS in permissions.of(s, me):
                await single.add_video(url)
            else:
                await create_request(NewRequest(video=url), me, s)
    except single.CannotAdd as e:
        why = str(e)
    except HTTPException as e:
        why = str(e.detail)
    except Throttled as e:
        why = str(e)
    except YtdlpError as e:
        why = f"Couldn't look up that video: {e.classified.summary}"
    except Exception:
        log.exception("adding a video from the extension failed", video_id=video_id)
        why = "Something went wrong in YTarr. Its log has the details."
    finally:
        _adding.discard(key)
    if why is not None:
        now = time.monotonic()
        for k in [k for k, (_, at) in _failed.items() if now - at >= FAILED_FOR]:
            del _failed[k]
        _failed[key] = (why, now)


@router.get("/extension/videos/{video_id}")
def ext_video(
    video_id: Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{11}$")],
    me: User = Depends(extension_user),
    s: Session = Depends(get_session),
) -> dict[str, Any]:
    return _video_state(s, me, video_id)


class SendVideo(BaseModel):
    url: str = Field(min_length=1, max_length=500)


@router.post("/extension/videos", status_code=202)
async def ext_send_video(
    body: SendVideo, me: User = Depends(extension_user), s: Session = Depends(get_session)
) -> dict[str, Any]:
    """Start adding a video; the extension then asks for its state until it is no longer adding."""
    try:
        video_id, _ = single.parse_video(body.url)
    except single.CannotAdd as e:
        raise HTTPException(422, str(e)) from e
    now = _video_state(s, me, video_id)
    if not now["can_send"]:
        return now
    user_id = me.id or 0
    if sum(uid == user_id for uid, _ in _adding) >= MAX_ADDING:
        raise HTTPException(429, "YTarr is still adding your other videos. Try again in a minute.")
    _failed.pop((user_id, video_id), None)
    _adding.add((user_id, video_id))
    spawn(_send(user_id, video_id, body.url))
    return _video_state(s, me, video_id)
