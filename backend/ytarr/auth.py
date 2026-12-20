"""Users and session-cookie auth: a local admin (password) plus people who sign in with Plex."""

from __future__ import annotations

import time
from collections import defaultdict, deque

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import Depends, HTTPException, Request, status
from sqlmodel import Session, col, select

from ytarr.db.models import Role, User
from ytarr.db.session import get_session

_hasher = PasswordHasher()
_failures: dict[str, deque[float]] = defaultdict(deque)
MAX_FAILURES, WINDOW = 5, 300.0
SESSION_KEY = "uid"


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


def check_rate(ip: str) -> None:
    q = _failures[ip]
    now = time.monotonic()
    while q and now - q[0] > WINDOW:
        q.popleft()
    if len(q) >= MAX_FAILURES:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Too many failed logins; try again in a few minutes"
        )


def record_failure(ip: str) -> None:
    _failures[ip].append(time.monotonic())


def sign_in(request: Request, user: User) -> None:
    request.session.clear()
    request.session[SESSION_KEY] = user.id


def require_user(request: Request, s: Session = Depends(get_session)) -> User:
    """Dependency for every signed-in route. Reads the user each time, so removals apply at once."""
    uid = request.session.get(SESSION_KEY)
    user = s.get(User, uid) if isinstance(uid, int) else None
    if user is None:
        request.session.clear()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not logged in")
    return user


def require_admin(user: User = Depends(require_user)) -> User:
    if user.role != Role.ADMIN:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only admins can do that")
    return user


def user_dto(u: User) -> dict[str, object]:
    return {
        "id": u.id,
        "name": u.username,
        "role": u.role.value,
        "thumb": u.plex_thumb,
        "plex": u.plex_id is not None,
    }
