"""Password guessing, ending sessions, and who can read YTarr's files."""

from __future__ import annotations

import asyncio
import stat
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect
from sqlmodel import select
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from tests.test_api import _login, client  # noqa: F401  (fixture)
from tests.test_plex import configure
from tests.test_users import FRIEND, OWNER, Net, browser, net, people, plex_login  # noqa: F401
from ytarr import auth
from ytarr.config import Env, get_env, write_private
from ytarr.db.models import LoginSession, User, utcnow
from ytarr.db.session import get_engine, init_engine, session_scope
from ytarr.plex import access
from ytarr.services import backup

GOOD = {"username": "admin", "password": "correct horse"}
BAD = GOOD | {"password": "nope"}


def signed_in(c: TestClient) -> bool:
    return c.get("/api/auth/me").status_code == 200


# ---- guessing ----


def through_proxy(c: TestClient, peer: str) -> TestClient:
    """The app as uvicorn serves it, reached from the address ``peer``."""
    app = ProxyHeadersMiddleware(c.app, get_env().trusted_proxies)  # type: ignore[arg-type]
    return TestClient(app, client=(peer, 1234))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("peer", "forwarded"),
    [
        ("203.0.113.9", "10.0.0.{i}"),  # straight from the internet: the header is ignored
        ("172.18.0.2", "10.0.0.{i}, 203.0.113.9"),  # a proxy adds the real address at the end
    ],
)
def test_invented_addresses_dont_reset_the_limit(
    client: TestClient,  # noqa: F811
    peer: str,
    forwarded: str,
) -> None:
    _login(client)
    c = through_proxy(client, peer)
    codes = [
        c.post(
            "/api/auth/login", json=BAD, headers={"X-Forwarded-For": forwarded.format(i=i)}
        ).status_code
        for i in range(8)
    ]
    assert codes == [401] * 5 + [429] * 3


def test_proxies_still_tell_people_apart(client: TestClient) -> None:  # noqa: F811
    _login(client)
    c = through_proxy(client, "172.18.0.2")
    for _ in range(5):
        c.post("/api/auth/login", json=BAD, headers={"X-Forwarded-For": "203.0.113.9"})
    r = c.post("/api/auth/login", json=GOOD, headers={"X-Forwarded-For": "198.51.100.7"})
    assert r.status_code == 200


def test_limit_across_all_addresses(client: TestClient) -> None:  # noqa: F811
    _login(client)
    codes = [
        TestClient(client.app, client=(f"203.0.113.{i}", 1))
        .post("/api/auth/login", json=BAD)
        .status_code
        for i in range(auth.MAX_FAILURES_TOTAL + 2)
    ]
    assert codes == [401] * auth.MAX_FAILURES_TOTAL + [429] * 2
    assert signed_in(client)


# ---- sessions ----


def test_logout_ends_copies_of_the_cookie(client: TestClient) -> None:  # noqa: F811
    _login(client)
    thief, phone = browser(client), browser(client)
    thief.cookies.update(client.cookies)
    phone.post("/api/auth/login", json=GOOD)
    assert signed_in(thief)
    client.post("/api/auth/logout")
    assert not signed_in(thief)
    assert signed_in(phone)  # other browsers stay signed in


def test_sessions_expire(client: TestClient) -> None:  # noqa: F811
    _login(client)
    with session_scope() as s:
        row = s.exec(select(LoginSession)).one()
        row.created_at = utcnow() - auth.SESSION_FOR - timedelta(minutes=1)
        s.add(row)
    assert not signed_in(client)
    client.post("/api/auth/login", json=GOOD)
    with session_scope() as s:
        assert len(s.exec(select(LoginSession)).all()) == 1  # the old one was cleared out


def test_sign_out_everywhere_else(client: TestClient) -> None:  # noqa: F811
    assert client.post("/api/auth/logout-others").status_code == 401
    _login(client)
    other = browser(client)
    other.post("/api/auth/login", json=GOOD)
    token = other.post("/api/me/extension").json()["token"]
    assert client.post("/api/auth/logout-others").status_code == 200
    assert signed_in(client) and not signed_in(other)
    ext = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/extension/status", headers=ext).status_code == 401


def test_change_password(client: TestClient) -> None:  # noqa: F811
    _login(client)
    assert client.get("/api/me/profile").json()["password"] is True
    other = browser(client)
    other.post("/api/auth/login", json=GOOD)
    new = GOOD | {"password": "battery staple"}

    def change(current: str, to: str) -> int:
        body = {"current": current, "new": to}
        return client.put("/api/auth/password", json=body).status_code

    assert change("nope", "battery staple") == 403
    assert change("correct horse", "short") == 422
    assert signed_in(other)
    assert change("correct horse", "battery staple") == 200
    assert signed_in(client) and not signed_in(other)
    assert other.post("/api/auth/login", json=GOOD).status_code == 401
    assert other.post("/api/auth/login", json=new).status_code == 200
    # Guessing the current password from a stolen session is limited like signing in.
    assert [change("nope", "battery staple") for _ in range(4)] == [403, 403, 403, 429]


def test_plex_accounts_have_no_password_to_change(
    people: tuple[TestClient, TestClient],  # noqa: F811
) -> None:
    _, friend = people
    r = friend.put("/api/auth/password", json={"current": "x", "new": "battery staple"})
    assert r.status_code == 409


def test_losing_plex_access_signs_out(
    people: tuple[TestClient, TestClient],  # noqa: F811
    net: Net,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin, friend = people
    cfg = configure(token=OWNER)
    assert cfg.machine_id == "m1"
    assert asyncio.run(access.check(cfg)) == 0  # still shared
    assert signed_in(friend)

    shared = {"xml": "<MediaContainer/>", "status": 200}
    real = Net.__call__

    def answer(self: Net, req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/users":
            return httpx.Response(int(shared["status"]), text=str(shared["xml"]))
        return real(self, req)

    monkeypatch.setattr(Net, "__call__", answer)
    shared["status"] = 503
    assert asyncio.run(access.check(cfg)) == 0  # no answer from plex.tv proves nothing
    # Nor does the list of someone who doesn't own the server.
    assert asyncio.run(access.check(cfg.model_copy(update={"token": FRIEND}))) == 0
    assert signed_in(friend)

    shared["status"] = 200
    assert asyncio.run(access.check(cfg)) == 1
    assert not signed_in(friend)
    assert signed_in(admin)
    assert asyncio.run(access.check(cfg)) == 0  # reported once


# ---- files ----


def mode(p: Path) -> int:
    return stat.S_IMODE(p.stat().st_mode)


def test_private_files(client: TestClient, env: Env) -> None:  # noqa: F811
    _login(client)
    for name in ("ytarr.db", "ytarr.db-wal", "ytarr.db-shm", "secret.key"):
        assert mode(env.config_dir / name) == 0o600, name
    assert mode(backup.create()) == 0o600
    assert mode(backup.backup_dir()) == 0o700


def test_existing_files_become_private(env: Env) -> None:
    env.db_path.write_bytes(b"")
    env.db_path.chmod(0o644)
    init_engine(env.db_path)
    assert mode(env.db_path) == 0o600

    old = env.config_dir / "old"
    old.write_text("x")
    old.chmod(0o644)
    write_private(old, b"new")
    assert mode(old) == 0o600 and old.read_bytes() == b"new"


def test_migration_matches_the_model(client: TestClient) -> None:  # noqa: F811
    db = inspect(get_engine())
    have = {c["name"] for c in db.get_columns("loginsession")}
    assert have == set(LoginSession.model_fields)
    _login(client)
    with session_scope() as s:
        s.delete(s.exec(select(User)).one())
    with session_scope() as s:
        assert s.exec(select(LoginSession)).all() == []  # a removed person's sessions go too
