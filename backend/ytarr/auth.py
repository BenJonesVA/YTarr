"""Users and session-cookie auth: a local admin (password) plus people who sign in with Plex."""

from __future__ import annotations

import hashlib
import secrets
import time
from collections import defaultdict, deque
from collections.abc import Callable
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import delete
from sqlalchemy.orm import object_session
from sqlmodel import Session, col, select

from ytarr import permissions
from ytarr.db.models import LoginSession, Role, User, utcnow
from ytarr.db.session import get_session
from ytarr.permissions import Perm

_hasher = PasswordHasher()
_failures: dict[str, deque[float]] = defaultdict(deque)
MAX_FAILURES, WINDOW = 5, 300.0
MAX_FAILURES_TOTAL, EVERYONE = 30, "everyone"
SESSION_KEY = "sid"
SESSION_FOR = timedelta(days=30)


def hash_password(pw: str) -> str:
    return _hasher.hash(pw)


def verify_password(hash_: str, pw: str) -> bool:
    try:
        return _hasher.verify(hash_, pw)
    except (VerifyMismatchError, InvalidHashError):
        return False


def has_users(session: Session) -> bool:
    return session.exec(select(User.id).limit(1)).first() is not None


def local_admin(session: Session, username: str) -> User | None:
    """The password account with this username (only admins have passwords)."""
    return session.exec(
        select(User).where(User.username == username, col(User.password_hash).is_not(None))
    ).first()


def check_rate(key: str, limit: int = MAX_FAILURES) -> None:
    now = time.monotonic()
    for k in [k for k, q in list(_failures.items()) if not q or now - q[-1] > WINDOW]:
        _failures.pop(k, None)
    q = _failures.get(key)
    while q and now - q[0] > WINDOW:
        q.popleft()
    if q and len(q) >= limit:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Too many failed logins; try again in a few minutes"
        )


def record_failure(key: str) -> None:
    _failures[key].append(time.monotonic())


def check_password_rate(ip: str) -> None:
    """Few wrong passwords from one address, and not many from all of them together: someone
    with many addresses, or a way to fake them, still can't guess quickly."""
    check_rate(ip)
    check_rate(EVERYONE, MAX_FAILURES_TOTAL)


def record_password_failure(ip: str) -> None:
    record_failure(ip)
    record_failure(EVERYONE)


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "?"


# ---- sessions: the signed cookie holds a secret that names a LoginSession row ----


def _session_id(request: Request) -> str | None:
    secret = request.session.get(SESSION_KEY)
    return hashlib.sha256(secret.encode()).hexdigest() if isinstance(secret, str) else None


def sign_in(request: Request, s: Session, user: User) -> None:
    """Start a session in this browser, ending the one it had. Commits."""
    assert user.id is not None
    sign_out(request, s)
    s.exec(  # type: ignore[call-overload]
        delete(LoginSession).where(col(LoginSession.created_at) < utcnow() - SESSION_FOR)
    )
    request.session[SESSION_KEY] = secrets.token_urlsafe(32)
    s.add(LoginSession(id=_session_id(request), user_id=user.id))
    s.commit()


def sign_out(request: Request, s: Session) -> None:
    """End this browser's session, so copies of its cookie stop working too. Commits."""
    if sid := _session_id(request):
        s.exec(delete(LoginSession).where(col(LoginSession.id) == sid))  # type: ignore[call-overload]
        s.commit()
    request.session.clear()


def cut_off(s: Session, user: User, keep: Request | None = None) -> None:
    """End a person's sessions, except the one of ``keep``, and disconnect their extension."""
    q = delete(LoginSession).where(col(LoginSession.user_id) == user.id)
    if keep is not None and (sid := _session_id(keep)):
        q = q.where(col(LoginSession.id) != sid)
    s.exec(q)  # type: ignore[call-overload]
    user.ext_token_hash = user.ext_next_hash = user.ext_browser = None
    user.ext_paired_at = user.ext_synced_at = None
    s.add(user)


def current_user(request: Request, s: Session) -> User | None:
    sid = _session_id(request)
    row = s.get(LoginSession, sid) if sid else None
    if row is None or row.created_at < utcnow() - SESSION_FOR:
        return None
    return s.get(User, row.user_id)


def require_user(request: Request, s: Session = Depends(get_session)) -> User:
    """Dependency for every signed-in route. Reads the user each time, so removals apply at once."""
    user = current_user(request, s)
    if user is None:
        request.session.clear()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not logged in")
    return user


def require_admin(user: User = Depends(require_user)) -> User:
    if user.role != Role.ADMIN:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only admins can do that")
    return user


def require_perm(*perms: Perm) -> Callable[..., User]:
    """Dependency: admins, or a regular user whose custom role grants any of `perms`."""

    def check(user: User = Depends(require_user), s: Session = Depends(get_session)) -> User:
        if not permissions.of(s, user) & {p.value for p in perms}:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You don't have permission to do that")
        return user

    return check


def user_dto(u: User) -> dict[str, object]:
    s = object_session(u)
    return {
        "id": u.id,
        "name": u.username,
        "role": u.role.value,
        "role_id": u.role_id,
        "role_name": permissions.role_name(s, u) if s else u.role.value.title(),
        "permissions": sorted(permissions.of(s, u)) if s else [],
        "thumb": u.plex_thumb,
        "plex": u.plex_id is not None,
    }
