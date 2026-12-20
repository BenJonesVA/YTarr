"""Single admin account, session cookie auth."""

from __future__ import annotations

import time
from collections import defaultdict, deque

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import HTTPException, Request, status
from sqlmodel import Session, select

from ytarr.db.models import AdminUser

_hasher = PasswordHasher()
_failures: dict[str, deque[float]] = defaultdict(deque)
MAX_FAILURES, WINDOW = 5, 300.0


def hash_password(pw: str) -> str:
    return _hasher.hash(pw)


def verify_password(hash_: str, pw: str) -> bool:
    try:
        return _hasher.verify(hash_, pw)
    except (VerifyMismatchError, InvalidHashError):
        return False


def admin(session: Session) -> AdminUser | None:
    return session.exec(select(AdminUser)).first()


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


def require_user(request: Request) -> str:
    """Dependency for every protected route."""
    user = request.session.get("user")
    if not user:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not logged in")
    return user
