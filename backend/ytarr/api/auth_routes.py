from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlmodel import Session

from ytarr import auth
from ytarr.db.models import AdminUser
from ytarr.db.session import get_session

router = APIRouter(prefix="/api/auth", tags=["auth"])


class Credentials(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class SetupBody(Credentials):
    password: str = Field(min_length=8, max_length=256)


@router.get("/state")
def state(request: Request, s: Session = Depends(get_session)) -> dict[str, object]:
    return {"setup_required": auth.admin(s) is None, "user": request.session.get("user")}


@router.post("/setup")
def setup(body: SetupBody, request: Request, s: Session = Depends(get_session)) -> dict[str, str]:
    if auth.admin(s) is not None:
        raise HTTPException(409, "Already set up")
    s.add(AdminUser(username=body.username, password_hash=auth.hash_password(body.password)))
    s.commit()
    request.session["user"] = body.username
    return {"user": body.username}


@router.post("/login")
def login(body: Credentials, request: Request, s: Session = Depends(get_session)) -> dict[str, str]:
    ip = request.client.host if request.client else "?"
    auth.check_rate(ip)
    user = auth.admin(s)
    if (
        not user
        or user.username != body.username
        or not auth.verify_password(user.password_hash, body.password)
    ):
        auth.record_failure(ip)
        raise HTTPException(401, "Wrong username or password")
    request.session["user"] = user.username
    return {"user": user.username}


@router.post("/logout")
def logout(request: Request) -> dict[str, bool]:
    request.session.clear()
    return {"ok": True}
