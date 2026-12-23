"""Plex sign-in, roles, channel requests, YouTube profile, and recommendations."""

from __future__ import annotations

import asyncio
import io
import json
import re
import time
import zipfile
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from tests.conftest import CID
from tests.test_api import _login, client  # noqa: F401  (fixture)
from tests.test_plex import FakePlex, configure
from ytarr.config import Env
from ytarr.db.models import (
    Channel,
    ChannelRequest,
    Recommendation,
    Role,
    User,
    Video,
    VideoStatus,
    utcnow,
)
from ytarr.db.session import session_scope
from ytarr.plex import client as plex_client
from ytarr.services import crypto, recommend
from ytarr.services.ytdlp import YtdlpError

OWNER, FRIEND, STRANGER = "tok-owner", "tok-friend", "tok-stranger"
ACCOUNTS = {
    OWNER: {"id": 100, "username": "owner", "thumb": "https://plex.tv/u/1.png", "owned": True},
    FRIEND: {"id": 200, "username": "friend", "thumb": None, "owned": False},
    "tok-friend2": {"id": 201, "username": "friend2", "thumb": None, "owned": False},
    STRANGER: {"id": 300, "username": "stranger", "thumb": None, "owned": None},
}


def cid(n: int) -> str:
    return f"UC{n:022d}"


class Net:
    """plex.tv plus a Plex server."""

    def __init__(self) -> None:
        self.pms = FakePlex()
        self.pins: dict[int, str] = {}
        self.next_token = OWNER
        self.next_pin = 1

    def __call__(self, req: httpx.Request) -> httpx.Response:
        if req.url.host != "plex.tv":
            return self.pms(req)
        p, token = req.url.path, req.headers.get("X-Plex-Token")
        if p == "/api/v2/pins" and req.method == "POST":
            pid, self.next_pin = self.next_pin, self.next_pin + 1
            self.pins[pid] = self.next_token
            return httpx.Response(201, json={"id": pid, "code": f"code{pid}"})
        if m := re.fullmatch(r"/api/v2/pins/(\d+)", p):
            return httpx.Response(200, json={"authToken": self.pins[int(m.group(1))]})
        acct = ACCOUNTS.get(token or "")
        if acct is None:
            return httpx.Response(401)
        if p == "/api/v2/user":
            body = {k: acct[k] for k in ("id", "username", "thumb")}
            return httpx.Response(200, json=body | {"email": f"{acct['username']}@mail.test"})
        if req.url.path == "/api/users":
            assert token == OWNER, "the user list is read with the owner's (server) token"
            xml = (
                '<MediaContainer><User id="200" username="friend" email="friend@mail.test"'
                ' thumb=""><Server machineIdentifier="m1" pending="0"/></User>'
                '<User id="201" username="friend2" email="" thumb="">'
                '<Server machineIdentifier="m1" pending="1"/></User>'
                '<User id="202" username="elsewhere" email="">'
                '<Server machineIdentifier="other"/></User></MediaContainer>'
            )
            return httpx.Response(200, text=xml, headers={"Content-Type": "application/xml"})
        if p == "/api/v2/resources":
            mine = {"clientIdentifier": "other", "provides": "server", "owned": True}
            if acct["owned"] is None:
                return httpx.Response(200, json=[mine])
            ours = {"clientIdentifier": "m1", "provides": "server", "owned": acct["owned"]}
            return httpx.Response(200, json=[mine, ours])
        return httpx.Response(404)


@pytest.fixture
def net(monkeypatch: pytest.MonkeyPatch, env: Env) -> Iterator[Net]:
    fake = Net()
    monkeypatch.setattr(plex_client, "transport", httpx.MockTransport(fake))
    yield fake


def browser(c: TestClient) -> TestClient:
    """Another browser (own cookies) on the same running app."""
    return TestClient(c.app)


def plex_login(c: TestClient, net: Net, token: str) -> httpx.Response:
    net.next_token = token
    pin = c.post("/api/auth/plex/pin")
    assert pin.status_code == 200, pin.text
    return c.get(f"/api/auth/plex/pin/{pin.json()['id']}")


@pytest.fixture
def people(client: TestClient, net: Net) -> tuple[TestClient, TestClient]:  # noqa: F811
    """(admin, regular user) browsers, both signed in with Plex."""
    configure(token="servertoken", invite_only=False)
    assert plex_login(client, net, OWNER).status_code == 200
    friend = browser(client)
    assert plex_login(friend, net, FRIEND).status_code == 200
    return client, friend


# ---- sign-in ----


def test_plex_sign_in_roles(client: TestClient, net: Net) -> None:  # noqa: F811
    assert client.post("/api/auth/plex/pin").status_code == 409  # Plex not connected yet
    configure(token="servertoken", invite_only=False)
    assert client.get("/api/auth/state").json()["plex_login"] is True

    # A shared user can't be first: the owner sets YTarr up.
    r = plex_login(client, net, FRIEND)
    assert r.status_code == 403 and "owner" in r.json()["detail"]
    r = plex_login(client, net, OWNER)
    assert r.status_code == 200
    assert r.json()["user"]["role"] == "admin"
    state = client.get("/api/auth/state").json()
    assert state["setup_required"] is False and state["user"]["name"] == "owner"
    with session_scope() as s:
        owner = s.exec(select(User).where(User.plex_id == 100)).one()
        assert owner.plex_owner and owner.auto_approve and owner.password_hash is None

    friend = browser(client)
    r = plex_login(friend, net, FRIEND)
    assert r.status_code == 200 and r.json()["user"]["role"] == "user"
    stranger = browser(client)
    r = plex_login(stranger, net, STRANGER)
    assert r.status_code == 403 and "access" in r.json()["detail"]
    assert stranger.get("/api/auth/me").status_code == 401

    # A PIN started in one browser can't be finished in another.
    net.next_token = FRIEND
    pid = friend.post("/api/auth/plex/pin").json()["id"]
    assert stranger.get(f"/api/auth/plex/pin/{pid}").status_code == 403
    # ...and works once.
    assert friend.get(f"/api/auth/plex/pin/{pid}").status_code == 200
    assert friend.get(f"/api/auth/plex/pin/{pid}").status_code == 403

    # Turning shared sign-in off keeps friends out but not the owner.
    assert client.put("/api/plex", json={"allow_shared_users": False}).status_code == 200
    assert plex_login(browser(client), net, FRIEND).status_code == 403
    assert plex_login(browser(client), net, "tok-friend2").status_code == 403
    assert plex_login(browser(client), net, OWNER).status_code == 200


def test_invite_only(client: TestClient, net: Net) -> None:  # noqa: F811
    configure(token=OWNER)  # invite-only is the default
    assert plex_login(client, net, OWNER).status_code == 200  # the owner needs no invite

    r = plex_login(browser(client), net, FRIEND)
    assert r.status_code == 403
    assert "invite-only" in r.json()["detail"]

    # Pick from the owner's Plex friends.
    friends = client.get("/api/users/plex-friends").json()
    assert [(f["username"], f["status"]) for f in friends] == [
        ("friend", None),
        ("friend2", None),
    ]
    # Invite by email; the invite takes their Plex name when they accept.
    r = client.post("/api/users/invite", json={"plex": "Friend@Mail.test", "auto_approve": True})
    assert r.status_code == 201, r.text
    assert r.json()["invited"] is True
    assert client.post("/api/users/invite", json={"plex": "friend@mail.test"}).status_code == 409
    statuses = {f["username"]: f["status"] for f in client.get("/api/users/plex-friends").json()}
    assert statuses == {"friend": "invited", "friend2": None}

    friend = browser(client)
    r = plex_login(friend, net, FRIEND)
    assert r.status_code == 200, r.text
    assert r.json()["user"]["name"] == "friend"
    with session_scope() as s:
        u = s.exec(select(User).where(User.plex_id == 200)).one()
        assert u.auto_approve and u.invited_by == "owner"
    rows = {u["name"]: u for u in client.get("/api/users").json()}
    assert rows["friend"]["invited"] is False  # joined
    assert plex_login(browser(client), net, FRIEND).status_code == 200  # and stays in

    # Invite from the friends list (by Plex id); a removed invite no longer works.
    r = client.post("/api/users/invite", json={"plex": "friend2", "plex_id": 201})
    assert r.status_code == 201
    client.delete(f"/api/users/{r.json()['id']}")
    assert plex_login(browser(client), net, "tok-friend2").status_code == 403
    client.post("/api/users/invite", json={"plex": "friend2", "plex_id": 201})
    assert plex_login(browser(client), net, "tok-friend2").status_code == 200

    # Turned off: anyone the server is shared with may join.
    with session_scope() as s:
        s.delete(s.exec(select(User).where(User.plex_id == 201)).one())
    assert client.put("/api/plex", json={"invite_only": False}).status_code == 200
    assert plex_login(browser(client), net, "tok-friend2").status_code == 200
    # Regular users can't invite.
    assert friend.post("/api/users/invite", json={"plex": "x@y.z"}).status_code == 403


def test_local_admin_still_signs_in_and_removed_users_lose_access(
    client: TestClient,  # noqa: F811
    net: Net,
) -> None:
    _login(client)  # local password admin
    configure(token="servertoken", invite_only=False)
    friend = browser(client)
    assert plex_login(friend, net, FRIEND).status_code == 200
    assert friend.get("/api/auth/me").json()["role"] == "user"
    # The Plex owner joining later is an admin too.
    owner = browser(client)
    assert plex_login(owner, net, OWNER).json()["user"]["role"] == "admin"

    users = client.get("/api/users").json()
    assert {u["name"]: u["role"] for u in users} == {
        "admin": "admin",
        "owner": "admin",
        "friend": "user",
    }
    fid = next(u["id"] for u in users if u["name"] == "friend")
    assert client.delete(f"/api/users/{fid}").status_code == 200
    assert friend.get("/api/auth/me").status_code == 401  # session dies with the account


def test_admin_guards(people: tuple[TestClient, TestClient]) -> None:
    admin, friend = people
    users = admin.get("/api/users").json()
    me = next(u for u in users if u["role"] == "admin")
    fid = next(u["id"] for u in users if u["role"] == "user")
    assert admin.patch(f"/api/users/{me['id']}", json={"role": "user"}).status_code == 409
    assert admin.delete(f"/api/users/{me['id']}").status_code == 409
    assert friend.patch(f"/api/users/{fid}", json={"role": "admin"}).status_code == 403
    r = admin.patch(f"/api/users/{fid}", json={"role": "admin", "auto_approve": True})
    assert r.json()["role"] == "admin" and r.json()["auto_approve"] is True
    assert friend.get("/api/users").status_code == 200  # promotion applies at once
    # Now there are two admins: the first can be demoted.
    assert admin.patch(f"/api/users/{me['id']}", json={"role": "user"}).status_code == 200


# Routes a regular user may call; everything else under /api is admin-only.
USER_ROUTES = {
    ("GET", "/api/health"),
    ("GET", "/api/events"),
    ("GET", "/api/channels"),
    ("GET", "/api/channels/{channel_id}"),
    ("GET", "/api/channels/{channel_id}/avatar"),
    ("GET", "/api/channels/{channel_id}/videos"),
    ("GET", "/api/channels/{channel_id}/stats"),
    ("GET", "/api/videos"),
    ("GET", "/api/search"),
    ("GET", "/api/videos/{video_id}"),
    ("GET", "/api/videos/{video_id}/stream"),
    ("GET", "/api/videos/{video_id}/thumb"),
    ("GET", "/api/videos/{video_id}/subtitles/{lang}.vtt"),
    ("POST", "/api/videos/{video_id}/progress"),  # records nothing for them
    ("POST", "/api/videos/{video_id}/cast"),
    # Cast links: the signed token is the only check, since the TV has no session.
    ("GET", "/api/cast/{token}/stream"),
    ("GET", "/api/cast/{token}/subtitles/{lang}.vtt"),
    ("GET", "/api/cast/{token}/thumb"),
    ("GET", "/api/requests"),
    ("POST", "/api/requests"),
    ("DELETE", "/api/requests/{request_id}"),
    ("GET", "/api/recommendations"),
    ("POST", "/api/recommendations/refresh"),
    ("POST", "/api/recommendations/{rec_id}/dismiss"),
    ("GET", "/api/me/profile"),
    ("PUT", "/api/me/youtube"),
    ("POST", "/api/me/youtube/cookies"),
    ("DELETE", "/api/me/youtube/cookies"),
    ("POST", "/api/me/extension"),
    ("DELETE", "/api/me/extension"),
    ("POST", "/api/me/extension/download"),
}


def test_regular_users_cannot_manage(people: tuple[TestClient, TestClient]) -> None:
    _, friend = people
    checked = 0
    paths = friend.app.openapi()["paths"]  # type: ignore[attr-defined]
    for path, ops in paths.items():
        if not path.startswith("/api/") or path.startswith("/api/auth/"):
            continue
        for method in ops:
            method = method.upper()
            if (method, path) in USER_ROUTES:
                continue
            url = re.sub(r"\{[^}]+\}", "1", path)
            r = friend.request(method, url)
            # The extension's routes take only its bearer token, never a session.
            want = 401 if path.startswith("/api/extension") else 403
            assert r.status_code == want, f"{method} {path} answered {r.status_code}"
            checked += 1
    assert checked > 30


# ---- requests ----


@pytest.fixture
def two_channels(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_run_op(op: str, **kw: Any) -> Any:
        if op == "channel_info":
            other = "Other" in kw["url"] or cid(2) in kw["url"]
            return {
                "id": cid(2) if other else CID,
                "name": "Other" if other else "Blender",
                "handle": "@Other" if other else "@BlenderOfficial",
                "description": "",
                "avatar_url": "https://yt3/x.jpg",
                "banner_url": None,
            }
        if op == "list_tab":
            return {"entries": [], "missing_tab": False}
        raise AssertionError(op)

    monkeypatch.setattr("ytarr.services.channels.run_op", fake_run_op)


def test_request_flow(people: tuple[TestClient, TestClient], two_channels: None) -> None:
    admin, friend = people
    r = friend.post("/api/requests", json={"channel": "@BlenderOfficial", "note": "please"})
    assert r.status_code == 201 and r.json()["status"] == "pending"
    rid = r.json()["id"]
    assert friend.post("/api/requests", json={"channel": "@BlenderOfficial"}).status_code == 409
    assert admin.get("/api/requests/count").json() == {"pending": 1}
    assert friend.post(f"/api/requests/{rid}/approve").status_code == 403
    assert admin.get("/api/requests").json()[0]["user"] == "friend"

    r = admin.post(f"/api/requests/{rid}/approve", json={"backfill_mode": "last_n"})
    assert r.status_code == 422  # last N needs a number
    r = admin.post(f"/api/requests/{rid}/approve")
    assert r.status_code == 200 and r.json()["status"] == "approved"
    with session_scope() as s:
        assert s.get(Channel, CID) is not None
    assert admin.post(f"/api/requests/{rid}/approve").status_code == 409

    # Another request for a channel YTarr has is simply marked added.
    other = browser(admin)  # not signed in
    assert admin.post("/api/requests", json={"channel": CID}).json()["status"] == "added"

    # Decline, withdraw.
    r = friend.post("/api/requests", json={"channel": "@Other"}).json()
    assert friend.delete(f"/api/requests/{r['id']}").status_code == 200
    r = friend.post("/api/requests", json={"channel": "@Other"}).json()
    d = admin.post(f"/api/requests/{r['id']}/decline", json={"note": "not for us"}).json()
    assert d["status"] == "declined" and d["note"] == "not for us"
    assert friend.delete(f"/api/requests/{r['id']}").status_code == 409
    mine = friend.get("/api/requests").json()
    assert {x["name"]: x["status"] for x in mine} == {"Blender": "approved", "Other": "declined"}
    assert other.get("/api/requests").status_code == 401


def test_auto_approve(people: tuple[TestClient, TestClient], two_channels: None) -> None:
    admin, friend = people
    fid = friend.get("/api/auth/me").json()["id"]
    admin.patch(f"/api/users/{fid}", json={"auto_approve": True})
    # From a recommendation (the For you page): the rec is removed and the channel added,
    # without the request's own session holding SQLite's write lock while add_channel commits.
    with session_scope() as s:
        s.add(Recommendation(user_id=fid, channel_id=cid(2), name="Other", score=3))
    r = friend.post("/api/requests", json={"channel": cid(2)})
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "approved" and r.json()["decided_by"] == "auto"
    with session_scope() as s:
        assert s.get(Channel, cid(2)) is not None
        assert not s.exec(select(Recommendation)).all()


def test_video_requests(
    people: tuple[TestClient, TestClient], two_channels: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from ytarr.services.queue import queue

    async def video_info(op: str, **kw: Any) -> Any:
        assert op == "video_info"
        vid = kw["url"].rsplit("=", 1)[1]
        return {
            "id": vid,
            "title": f"Video {vid}",
            "channel_id": CID,
            "channel": "Blender",
            "timestamp": 1_700_000_000,
            "live_status": "is_live" if vid == "liveliveliv" else "not_live",
        }

    monkeypatch.setattr("ytarr.services.single.run_op", video_info)
    monkeypatch.setattr(queue, "wake", lambda: None)
    admin, friend = people
    fid = friend.get("/api/auth/me").json()["id"]

    # A plain user can't add videos, but can ask for one.
    assert (
        friend.post("/api/videos", json={"url": "https://youtu.be/aaaaaaaaaaa"}).status_code == 403
    )
    r = friend.post("/api/requests", json={"video": "https://youtu.be/aaaaaaaaaaa", "note": "pls"})
    assert r.status_code == 201, r.text
    req = r.json()
    assert req["status"] == "pending" and req["video_id"] == "aaaaaaaaaaa"
    assert req["video_title"] == "Video aaaaaaaaaaa" and req["name"] == "Blender"
    with session_scope() as s:
        assert s.get(Video, "aaaaaaaaaaa") is None  # nothing downloads until it's approved
    again = friend.post("/api/requests", json={"video": "https://youtu.be/aaaaaaaaaaa"})
    assert again.status_code == 409
    # A request for the channel is separate from one for its video.
    r = friend.post("/api/requests", json={"channel": "@BlenderOfficial"})
    assert r.status_code == 201 and r.json()["video_id"] is None
    friend.delete(f"/api/requests/{r.json()['id']}")
    assert friend.post("/api/requests", json={}).status_code == 422
    bad = friend.post("/api/requests", json={"video": "https://www.youtube.com/@BlenderOfficial"})
    assert bad.status_code == 422
    live = friend.post("/api/requests", json={"video": "https://youtu.be/liveliveliv"})
    assert live.status_code == 409 and "still live" in live.json()["detail"]

    # Approving queues it at the front; the channel comes in unfollowed.
    r = admin.post(f"/api/requests/{req['id']}/approve")
    assert r.status_code == 200 and r.json()["status"] == "approved", r.text
    with session_scope() as s:
        v = s.get(Video, "aaaaaaaaaaa")
        assert v is not None and v.status == VideoStatus.QUEUED and v.priority == 10
        ch = s.get(Channel, CID)
        assert ch is not None and not ch.followed

    # Someone else asking for a video that's already on its way: marked added.
    r = admin.post("/api/requests", json={"video": "https://youtu.be/aaaaaaaaaaa"})
    assert r.json()["status"] == "added"

    # Auto-approve skips review; the request settles at once.
    admin.patch(f"/api/users/{fid}", json={"auto_approve": True})
    r = friend.post("/api/requests", json={"video": "https://youtu.be/bbbbbbbbbbb"})
    assert r.status_code == 201 and r.json()["status"] == "approved", r.text
    assert r.json()["decided_by"] == "auto" and r.json()["avatar_url"] == "https://yt3/x.jpg"
    with session_scope() as s:
        v = s.get(Video, "bbbbbbbbbbb")
        assert v is not None and v.status == VideoStatus.QUEUED
        assert len(s.exec(select(ChannelRequest)).all()) == 3


def test_playlist_requests(
    people: tuple[TestClient, TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    pid = "PLAbCdEfGhIjKlMnOp"

    async def fake(op: str, **kw: Any) -> Any:
        assert op == "playlist" and kw["playlist_id"] == pid
        return {
            "id": pid,
            "name": "Builds",
            "owner_name": "Blender",
            "thumb": "t.jpg",
            "entries": [],
        }

    monkeypatch.setattr("ytarr.services.channels.run_op", fake)
    monkeypatch.setattr("ytarr.api.requests.spawn", lambda coro: coro.close())
    admin, friend = people
    url = f"https://www.youtube.com/playlist?list={pid}"
    r = friend.post("/api/requests", json={"playlist": url})
    assert r.status_code == 201, r.text
    req = r.json()
    assert req["kind"] == "playlist" and req["name"] == "Builds" and req["status"] == "pending"
    assert friend.post("/api/requests", json={"playlist": pid}).status_code == 409
    both = friend.post("/api/requests", json={"playlist": pid, "channel": "@x"})
    assert both.status_code == 422
    r = admin.post(f"/api/requests/{req['id']}/approve", json={"backfill_mode": "all"})
    assert r.status_code == 200 and r.json()["status"] == "approved", r.text
    with session_scope() as s:
        pl = s.get(Channel, pid)
        assert pl is not None and pl.kind == "playlist" and pl.backfill_mode == "all"
    assert admin.post("/api/requests", json={"playlist": url}).json()["status"] == "added"


def test_custom_roles(people: tuple[TestClient, TestClient], two_channels: None) -> None:
    admin, friend = people
    fid = friend.get("/api/auth/me").json()["id"]

    roles = admin.get("/api/roles").json()
    assert {p["key"] for p in roles["catalog"]} >= {"auto_approve", "cleanup", "queue"}
    assert roles["roles"] == []
    # Only admins manage roles.
    assert friend.get("/api/roles").status_code == 403
    assert friend.post("/api/roles", json={"name": "x"}).status_code == 403

    r = admin.post(
        "/api/roles", json={"name": "Family", "permissions": ["queue", "auto_approve", "nope"]}
    )
    assert r.status_code == 201, r.text
    family = r.json()
    assert family["permissions"] == ["auto_approve", "queue"]  # unknown ones dropped, in order
    assert admin.post("/api/roles", json={"name": "family"}).status_code == 409
    assert admin.post("/api/roles", json={"name": "Admin"}).status_code == 409

    # Before: a plain user sees no queue and can't touch cleanup.
    assert friend.get("/api/queue").status_code == 403
    assert admin.patch(f"/api/users/{fid}", json={"role_id": 999}).status_code == 422
    r = admin.patch(f"/api/users/{fid}", json={"role": "user", "role_id": family["id"]})
    assert r.status_code == 200 and r.json()["role_name"] == "Family"
    me = friend.get("/api/auth/me").json()
    assert me["role"] == "user" and me["role_name"] == "Family"
    assert me["permissions"] == ["auto_approve", "queue"]
    assert friend.get("/api/queue").status_code == 200
    assert friend.get("/api/activity").status_code == 200
    assert friend.get("/api/cleanup/rules").status_code == 403
    assert friend.get("/api/stats").status_code == 403
    assert friend.get("/api/settings").status_code == 403
    assert friend.get("/api/users").status_code == 403
    assert friend.post("/api/videos/bulk", json={"ids": ["x"], "action": "pin"}).status_code == 403
    assert admin.get("/api/roles").json()["roles"][0]["users"] == 1

    # The role's auto-approve adds their requests straight away.
    r = friend.post("/api/requests", json={"channel": cid(2)})
    assert r.status_code == 201 and r.json()["status"] == "approved", r.text

    # Cleanup lets them keep and delete videos, but not queue downloads.
    admin.put(
        f"/api/roles/{family['id']}", json={"name": "Family", "permissions": ["cleanup"]}
    ).raise_for_status()
    assert friend.get("/api/cleanup/rules").status_code == 200
    assert friend.get("/api/system/jobs").status_code == 200  # the next cleanup's time
    assert friend.post("/api/system/jobs/rss/run").status_code == 403
    assert friend.get("/api/queue").status_code == 403
    assert friend.post("/api/videos/bulk", json={"ids": ["x"], "action": "pin"}).status_code == 200
    r = friend.post("/api/videos/bulk", json={"ids": ["x"], "action": "download"})
    assert r.status_code == 403

    # Deleting the role makes them a plain user again.
    assert admin.delete(f"/api/roles/{family['id']}").json() == {"ok": True}
    me = friend.get("/api/auth/me").json()
    assert me["role_name"] == "User" and me["permissions"] == []
    assert friend.get("/api/cleanup/rules").status_code == 403
    with session_scope() as s:
        assert s.get(User, fid).role_id is None  # type: ignore[union-attr]


def test_admins_drop_custom_roles(people: tuple[TestClient, TestClient]) -> None:
    admin, friend = people
    fid = friend.get("/api/auth/me").json()["id"]
    rid = admin.post("/api/roles", json={"name": "Helpers", "permissions": ["stats"]}).json()["id"]
    admin.patch(f"/api/users/{fid}", json={"role_id": rid}).raise_for_status()
    r = admin.patch(f"/api/users/{fid}", json={"role": "admin"})
    assert r.json()["role"] == "admin" and r.json()["role_id"] is None
    assert len(friend.get("/api/auth/me").json()["permissions"]) == 7


# ---- YouTube profile ----

COOKIES = (
    "# Netscape HTTP Cookie File\n"
    ".youtube.com\tTRUE\t/\tTRUE\t1999999999\tSID\tsecret-sid-value\n"
    "#HttpOnly_.google.com\tTRUE\t/\tTRUE\t1999999999\tHSID\tsecret-hsid\n"
    ".bank.example\tTRUE\t/\tTRUE\t1999999999\tsession\tbank-secret\n"
)


def test_youtube_profile_and_cookies(
    people: tuple[TestClient, TestClient], two_channels: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, friend = people
    r = friend.put("/api/me/youtube", json={"handle": "BlenderOfficial"})
    assert r.json()["yt_channel_id"] == CID and r.json()["yt_handle"] == "@BlenderOfficial"

    feed: list[dict[str, Any]] = []
    seen: list[str | None] = []

    async def fake_run_op(op: str, **kw: Any) -> Any:
        assert op == "feed" and kw["url"] == ":ytrec"
        seen.append(kw.get("user_cookies"))
        return {"entries": feed}

    monkeypatch.setattr("ytarr.api.users.run_op", fake_run_op)
    files = {"file": ("cookies.txt", COOKIES, "text/plain")}
    r = friend.post("/api/me/youtube/cookies", files=files)
    assert r.status_code == 422 and "signed in" in r.json()["detail"]
    feed.append({"kind": "video", "id": "aaaaaaaaaaa"})
    r = friend.post("/api/me/youtube/cookies", files=files)
    assert r.status_code == 200 and r.json()["yt_cookies"] is True
    assert "bank-secret" not in (seen[-1] or "") and "secret-sid-value" in (seen[-1] or "")
    assert "secret" not in r.text

    with session_scope() as s:
        u = s.exec(select(User).where(User.plex_id == 200)).one()
        assert u.yt_cookies_enc and "secret-sid-value" not in u.yt_cookies_enc
        plain = crypto.decrypt(u.yt_cookies_enc) or ""
        assert "secret-sid-value" in plain and "secret-hsid" in plain
        assert "bank" not in plain
    bad = {"file": ("c.txt", "hello world\n", "text/plain")}
    assert friend.post("/api/me/youtube/cookies", files=bad).status_code == 422
    r = friend.delete("/api/me/youtube/cookies")
    assert r.json()["yt_cookies"] is False


def test_browser_extension(
    people: tuple[TestClient, TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, friend = people
    checks: list[str] = []

    async def fake_run_op(op: str, **kw: Any) -> Any:
        checks.append(kw["user_cookies"])
        return {"entries": [{"kind": "video", "id": "aaaaaaaaaaa"}]}

    monkeypatch.setattr("ytarr.api.users.run_op", fake_run_op)
    ext = browser(friend)  # no session: the extension has only its token
    assert ext.get("/api/extension/status").status_code == 401

    r = friend.post("/api/me/extension")
    token = r.json()["token"]
    assert token.startswith("ytx_") and r.json()["profile"]["extension"]["paired"]
    with session_scope() as s:
        u = s.exec(select(User).where(User.plex_id == 200)).one()
        assert u.ext_token_hash and token not in u.ext_token_hash  # stored hashed
    auth = {"Authorization": f"Bearer {token}"}
    assert ext.get("/api/extension/status", headers=auth).json()["user"] == "friend"

    def jar(sid: str) -> dict[str, Any]:
        return {
            "browser": "Firefox",
            "cookies": [
                {
                    "domain": ".youtube.com",
                    "name": "SID",
                    "value": sid,
                    "secure": True,
                    "expirationDate": 1999999999.5,
                },
                {"domain": ".youtube.com", "name": "HSID", "value": "h", "httpOnly": True},
                {"domain": "www.youtube.com", "name": "PREF", "value": "x", "hostOnly": True},
                {"domain": ".bank.example", "name": "session", "value": "bank-secret"},
            ],
        }

    not_signed_in = {"cookies": [{"domain": ".youtube.com", "name": "PREF", "value": "x"}]}
    r = ext.post("/api/extension/cookies", headers=auth, json=not_signed_in)
    assert r.status_code == 422 and "signed in" in r.json()["detail"]
    r = ext.post("/api/extension/cookies", headers=auth, json=jar("sid-1"))
    assert r.status_code == 200, r.text
    assert r.json()["cookies"] and r.json()["synced_at"]
    sent = checks[-1]
    assert ".youtube.com\tTRUE\t/\tTRUE\t1999999999\tSID\tsid-1" in sent
    assert "#HttpOnly_.youtube.com\tTRUE\t/\tFALSE\t0\tHSID\th" in sent
    assert "www.youtube.com\tFALSE\t/\tFALSE\t0\tPREF\tx" in sent
    assert "bank" not in sent

    # Same cookies again: not re-checked with YouTube. New ones: checked and stored.
    ext.post("/api/extension/cookies", headers=auth, json=jar("sid-1"))
    assert len(checks) == 1
    ext.post("/api/extension/cookies", headers=auth, json=jar("sid-2"))
    assert len(checks) == 2
    p = friend.get("/api/me/profile").json()
    assert p["yt_cookies"] and p["extension"]["browser"] == "Firefox"
    with session_scope() as s:
        u = s.exec(select(User).where(User.plex_id == 200)).one()
        assert "sid-2" in (crypto.decrypt(u.yt_cookies_enc or "") or "")

    # A new code replaces the old; disconnecting stops it.
    new = friend.post("/api/me/extension").json()["token"]
    assert ext.get("/api/extension/status", headers=auth).status_code == 401
    bearer = {"Authorization": f"Bearer {new}"}
    assert ext.delete("/api/extension", headers=bearer).json() == {"ok": True}
    assert ext.get("/api/extension/status", headers=bearer).status_code == 401
    assert not friend.get("/api/me/profile").json()["extension"]["paired"]
    friend.post("/api/me/extension")
    assert not friend.delete("/api/me/extension").json()["extension"]["paired"]


def test_extension_download(people: tuple[TestClient, TestClient]) -> None:
    admin, friend = people
    ext = browser(friend)

    def get(target: str, server: str = "https://ytarr.example:8443") -> tuple[dict, dict, set[str]]:
        body = {"browser": target, "server": server}
        r = friend.post("/api/me/extension/download", json=body)
        assert r.status_code == 200, r.text
        assert r.headers["cache-control"] == "no-store"
        z = zipfile.ZipFile(io.BytesIO(r.content))
        read = {n: json.loads(z.read(n)) for n in ("manifest.json", "connection.json")}
        return read["manifest.json"], read["connection.json"], set(z.namelist())

    def status(token: str, query: str = "") -> httpx.Response:
        auth = {"Authorization": f"Bearer {token}"}
        return ext.get(f"/api/extension/status{query}", headers=auth)

    def mine() -> dict[str, Any]:
        return friend.get("/api/me/profile").json()["extension"]

    m, c, names = get("chrome")
    assert m["background"] == {"service_worker": "background.js"}
    assert "browser_specific_settings" not in m
    assert "cookies" in m["permissions"]
    assert "optional_permissions" not in m
    assert m["host_permissions"][-1] == "https://ytarr.example/*"
    assert c["server"] == "https://ytarr.example:8443"
    used = {m["background"]["service_worker"], m["action"]["default_popup"], *m["icons"].values()}
    used |= {m["options_ui"]["page"], *m["content_scripts"][0]["js"], "ui.js", "ui.css"}
    assert used <= names
    assert mine()["pending"] and not mine()["paired"]

    # Its first call connects it.
    r = status(c["token"], "?browser=Edge")
    assert r.status_code == 200 and r.json()["extension_version"] == m["version"]
    assert mine()["paired"] and not mine()["pending"] and mine()["browser"] == "Edge"

    # Another download leaves the working one alone until it is used itself.
    m, c2, _ = get("firefox", "http://[fd00::1]:8484")
    assert m["background"] == {"scripts": ["background.js"]}
    assert m["browser_specific_settings"]["gecko"]["id"]
    assert m["host_permissions"][-1] == "http://[fd00::1]/*"
    assert status(c["token"]).status_code == 200
    assert status(c2["token"]).status_code == 200
    assert status(c["token"]).status_code == 401
    assert mine()["browser"] is None

    # Disconnecting, or making a code, also cancels an unused download.
    _, c3, _ = get("chrome")
    friend.delete("/api/me/extension")
    assert status(c3["token"]).status_code == 401
    _, c4, _ = get("chrome")
    friend.post("/api/me/extension")
    assert status(c4["token"]).status_code == 401

    for bad in (
        "ftp://x",
        "https://x/path",
        "https://*",
        'https://x"',
        "https://a@b",
        "https://x\n",
    ):
        r = friend.post("/api/me/extension/download", json={"browser": "chrome", "server": bad})
        assert r.status_code == 422, bad


def test_extension_store_build() -> None:
    from ytarr.services import extension

    z = zipfile.ZipFile(io.BytesIO(extension.build_store_zip()))
    m = json.loads(z.read("manifest.json"))
    assert "connection.json" not in z.namelist()  # the same copy for everyone
    assert "cookies" not in m["permissions"]
    assert m["optional_permissions"] == ["cookies"]
    assert m["host_permissions"] == ["*://*.youtube.com/*"]
    assert "browser_specific_settings" not in m
    assert "scripts" not in m["background"]
    assert len(m["description"]) <= 132  # the store's limit


def test_extension_videos(
    people: tuple[TestClient, TestClient], two_channels: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from ytarr.services.queue import queue

    async def video_info(op: str, **kw: Any) -> Any:
        vid = kw["url"].rsplit("=", 1)[1]
        return {
            "id": vid,
            "title": f"Video {vid}",
            "channel_id": CID,
            "channel": "Blender",
            "timestamp": 1_700_000_000,
            "live_status": "is_live" if vid == "liveliveliv" else "not_live",
        }

    monkeypatch.setattr("ytarr.services.single.run_op", video_info)
    monkeypatch.setattr(queue, "wake", lambda: None)
    admin, friend = people
    ext = browser(admin)
    a, f = (
        {"Authorization": f"Bearer {c.post('/api/me/extension').json()['token']}"} for c in people
    )

    def state(who: dict[str, str], vid: str) -> dict[str, Any]:
        r = admin.get(f"/api/extension/videos/{vid}", headers=who)
        assert r.status_code == 200, r.text
        return r.json()

    def send(who: dict[str, str], url: str) -> dict[str, Any]:
        r = admin.post("/api/extension/videos", headers=who, json={"url": url})
        assert r.status_code == 202, r.text
        got = r.json()
        for _ in range(200):
            if got["state"] != "adding":
                return got
            time.sleep(0.01)
            got = state(who, got["id"])
        raise AssertionError("still adding")

    assert ext.get("/api/extension/videos/aaaaaaaaaaa").status_code == 401
    assert ext.post("/api/extension/videos", json={"url": "x"}).status_code == 401
    assert admin.get("/api/extension/videos/nope", headers=a).status_code == 422
    bad = admin.post("/api/extension/videos", headers=a, json={"url": "https://example.com/"})
    assert bad.status_code == 422

    # Someone who manages videos: straight to the front of the queue.
    s0 = state(a, "aaaaaaaaaaa")
    assert (s0["state"], s0["can_send"], s0["action"]) == ("none", True, "download")
    assert send(a, "https://www.youtube.com/shorts/aaaaaaaaaaa")["state"] == "queued"
    with session_scope() as s:
        v = s.get(Video, "aaaaaaaaaaa")
        assert v is not None and v.priority == 10 and v.kind == "short"
        assert not s.exec(select(ChannelRequest)).all()
        v.priority = 0
        s.add(v)
    assert state(a, "aaaaaaaaaaa")["can_send"]  # further back: can be moved to the front
    assert not send(a, "https://youtu.be/aaaaaaaaaaa")["can_send"]

    # Anyone else: a request, once.
    assert state(f, "bbbbbbbbbbb")["action"] == "request"
    got = send(f, "https://youtu.be/bbbbbbbbbbb")
    assert got["state"] == "requested" and not got["can_send"]
    with session_scope() as s:
        assert s.get(Video, "bbbbbbbbbbb") is None
    assert send(f, "https://youtu.be/bbbbbbbbbbb")["state"] == "requested"
    assert state(a, "bbbbbbbbbbb")["state"] == "none"  # it's the friend's request
    rid = admin.get("/api/requests").json()[0]["id"]
    admin.post(f"/api/requests/{rid}/decline", json={"note": "too long"})
    got = send(f, "https://youtu.be/bbbbbbbbbbb")
    assert got["state"] == "declined" and got["message"] == "too long"

    # Approved, then deleted from the library.
    send(f, "https://youtu.be/ccccccccccc")
    rid = next(r["id"] for r in admin.get("/api/requests").json() if r["status"] == "pending")
    admin.post(f"/api/requests/{rid}/approve")
    assert state(f, "ccccccccccc")["state"] == "queued"
    with session_scope() as s:
        v = s.get(Video, "ccccccccccc")
        assert v is not None
        v.status = VideoStatus.DELETED
        s.add(v)
    assert state(f, "ccccccccccc")["state"] == "asked"
    assert send(a, "https://youtu.be/ccccccccccc")["state"] == "queued"

    # With auto-approve the request is queued at once.
    fid = friend.get("/api/auth/me").json()["id"]
    admin.patch(f"/api/users/{fid}", json={"auto_approve": True})
    assert send(f, "https://youtu.be/ddddddddddd")["state"] == "queued"

    # A failure is reported, to that person only, and can be retried.
    for who in (a, f):
        got = send(who, "https://youtu.be/liveliveliv")
        assert got["state"] == "failed" and got["can_send"] and "still live" in got["message"]

    async def broken(op: str, **kw: Any) -> Any:
        raise RuntimeError("boom")

    monkeypatch.setattr("ytarr.services.single.run_op", broken)
    got = send(a, "https://youtu.be/eeeeeeeeeee")
    assert got["state"] == "failed" and "boom" not in got["message"]
    assert state(f, "eeeeeeeeeee")["state"] == "none"


# ---- recommendations ----


def _v(vid: str, ch: str | None, name: str, handle: str | None = None) -> dict[str, Any]:
    return {
        "kind": "video",
        "id": vid,
        "title": f"t-{vid}",
        "channel_id": ch,
        "channel": name,
        "handle": handle,
        "thumb": None,
        "url": None,
    }


class FakeYouTube:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.home: list[dict[str, Any]] = [
            _v("a0000000001", cid(10), "Alpha"),
            _v("a0000000002", cid(10), "Alpha"),
            _v("a0000000003", cid(10), "Alpha"),
            _v("b0000000001", cid(11), "Beta"),
            _v("s0000000001", CID, "Blender"),  # already in YTarr
            _v("c0000000001", None, "Cee", "@cee"),  # no id: looked up by handle
        ]
        self.full_subs_page = True  # False: YouTube changed the "All subscriptions" page

    @staticmethod
    def _ch(ch: str, name: str) -> dict[str, Any]:
        return {
            "kind": "channel",
            "id": ch,
            "title": name,
            "channel_id": ch,
            "channel": name,
            "handle": None,
            "thumb": f"https://yt3/{name}.jpg",
            "url": None,
        }

    async def __call__(self, op: str, **kw: Any) -> Any:
        url = kw.get("url", "")
        self.calls.append(f"{op} {url}")
        if op == "channel_info":
            handle = url.rsplit("/", 1)[1]
            ids = {"@cee": cid(12), "@mentioned": cid(13)}
            ch = ids.get(handle) or handle
            return {"id": ch, "name": f"N-{ch[-2:]}", "handle": None, "avatar_url": "https://a"}
        assert op == "feed"
        if url.startswith(":") or "/feed/" in url:
            assert kw["user_cookies"] and "SID" in kw["user_cookies"]
        if url == ":ytrec":
            return {"entries": self.home}
        if url == ":ytsubs":
            return {"entries": [_v("d0000000001", cid(14), "Delta"), _v("d2", cid(14), "Delta")]}
        if url == "https://www.youtube.com/feed/channels":
            if not self.full_subs_page:
                raise YtdlpError("Unable to recognize tab page")
            # Delta also posts in the uploads feed; Foxtrot hasn't uploaded lately.
            chans = [self._ch(cid(14), "Delta"), self._ch(cid(16), "Foxtrot")]
            return {"entries": [*chans, self._ch(CID, "Blender")]}
        if url == ":ytfav":
            return {
                "entries": [_v("b0000000002", cid(11), "Beta"), _v("g0000000001", cid(17), "Golf")]
            }
        if url == ":ythis":
            return {"entries": [_v("s0000000002", CID, "Blender")] * 3}
        if url == "https://www.youtube.com/channel/UCme00000000000000000000/playlists":
            return {
                "entries": [
                    {"kind": "playlist", "id": "PLx", "title": "Faves", "url": "https://pl/x"}
                ]
            }
        if url == "https://pl/x":
            own = _v("m0000000001", "UCme00000000000000000000", "Me")
            return {"entries": [_v("e0000000001", cid(15), "Echo"), own]}
        raise YtdlpError("This channel does not have a playlists tab")


@pytest.fixture
def youtube(monkeypatch: pytest.MonkeyPatch) -> FakeYouTube:
    fake = FakeYouTube()
    monkeypatch.setattr("ytarr.services.recommend.run_op", fake)
    return fake


def _seed(net: Net) -> int:
    """Owner with cookies and a handle, Blender subscribed, one watched video in Plex."""
    configure(token="servertoken", invite_only=False)
    now = utcnow()
    with session_scope() as s:
        s.add(
            Channel(
                id=CID,
                name="Blender",
                handle="@BlenderOfficial",
                folder_name="Blender",
                initial_sync_done=True,
            )
        )
        for i, desc in enumerate(["Thanks @mentioned!", "With @mentioned and @BlenderOfficial"]):
            s.add(
                Video(
                    id=f"v000000000{i}",
                    channel_id=CID,
                    title=f"V{i}",
                    description=desc,
                    status=VideoStatus.DOWNLOADED,
                    published_at=now - timedelta(days=i + 1),
                    plex_rating_key=str(50 + i),
                )
            )
        u = User(
            username="owner",
            role=Role.ADMIN,
            plex_id=100,
            plex_owner=True,
            yt_channel_id="UCme00000000000000000000",
            yt_handle="@me",
            yt_cookies_enc=crypto.encrypt(COOKIES),
        )
        s.add(u)
        s.flush()
        uid = u.id or 0
    net.pms.history = [{"accountID": 1, "ratingKey": "51", "viewedAt": int(time.time()) - 60}]
    return uid


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def test_recommendations_from_every_source(db: Env, net: Net, youtube: FakeYouTube) -> None:
    uid = _seed(net)
    summary = run(recommend.refresh_one(uid))
    assert summary.startswith("8 channels")
    assert "3 subs, 2 liked" in summary
    # Look-ups: ids for @cee/@mentioned, avatars for the rest. None for Blender (in YTarr) or
    # Delta and Foxtrot (the subscriptions page gave their avatars).
    assert sum(c.startswith("channel_info") for c in youtube.calls) == 6
    assert not any(CID in c for c in youtube.calls if c.startswith("channel_info"))

    with session_scope() as s:
        recs = s.exec(
            select(Recommendation)
            .where(Recommendation.user_id == uid)
            .order_by(Recommendation.score.desc())  # type: ignore[attr-defined]
        ).all()
        by = {r.channel_id: r for r in recs}
        u = s.get(User, uid)
        assert u and u.yt_feed_ok_at and u.yt_feed_error is None
        assert u.plex_watch["watched"] == ["v0000000001"]
        assert list(u.plex_watch["channels"]) == [CID]
    assert CID not in by  # already subscribed
    assert "UCme00000000000000000000" not in by  # their own channel
    assert by[cid(14)].reasons == ["You subscribe on YouTube"]
    assert [v["id"] for v in by[cid(14)].videos] == ["d0000000001", "d2"]  # from the uploads feed
    assert by[cid(16)].reasons == ["You subscribe on YouTube"]  # quiet: only on the full list
    assert by[cid(16)].thumb_url == "https://yt3/Foxtrot.jpg"
    assert "You liked their videos on YouTube" in by[cid(11)].reasons
    assert by[cid(17)].reasons == ["You liked their videos on YouTube"]
    assert "In your YouTube Home feed (3 videos)" in by[cid(10)].reasons
    assert len(by[cid(10)].videos) == 3
    assert by[cid(10)].score > by[cid(11)].score
    assert by[cid(12)].name == "N-12" and by[cid(12)].thumb_url == "https://a"  # via @cee
    assert by[cid(13)].reasons == ["Mentioned by Blender"]
    assert by[cid(15)].reasons == ["In your playlist “Faves”"]
    # Blender (watched in Plex and on YouTube) was mined; its missing playlists tab is fine.
    assert "feed https://www.youtube.com/channel/" + CID + "/playlists" in youtube.calls

    # Up next: the unwatched download from the channel they watch.
    with session_scope() as s:
        u = s.get(User, uid)
        assert u
        assert [v["id"] for v in recommend.up_next(s, u)] == ["v0000000000"]

    # Dismissed and requested channels stay out after the next refresh.
    with session_scope() as s:
        by_b = s.exec(select(Recommendation).where(Recommendation.channel_id == cid(11))).one()
        by_b.dismissed = True
        s.add(by_b)
        s.add(ChannelRequest(user_id=uid, channel_id=cid(10), name="Alpha"))
    run(recommend.refresh_one(uid))
    with session_scope() as s:
        live = {
            r.channel_id
            for r in s.exec(select(Recommendation).where(Recommendation.user_id == uid))
            if not r.dismissed
        }
    assert cid(11) not in live and cid(10) not in live and cid(14) in live

    # Cached channel details: the second refresh looked nothing up again.
    assert sum(c.startswith("channel_info") for c in youtube.calls) == 6


def test_subscriptions_fall_back_to_uploads_feed(db: Env, net: Net, youtube: FakeYouTube) -> None:
    """If YouTube changes the "All subscriptions" page, recent uploads still find subs."""
    youtube.full_subs_page = False
    uid = _seed(net)
    summary = run(recommend.refresh_one(uid))
    assert "1 subs, 2 liked" in summary  # Delta, from its uploads
    with session_scope() as s:
        by = {
            r.channel_id: r
            for r in s.exec(select(Recommendation).where(Recommendation.user_id == uid))
        }
        u = s.get(User, uid)
        assert u and u.yt_feed_error is None  # one page failing isn't an account problem
    assert by[cid(14)].reasons == ["You subscribe on YouTube"]
    assert cid(16) not in by


def test_subscribed_reason_always_kept() -> None:
    from collections import Counter

    reasons = Counter({"A": 5, "B": 4, "C": 3, "D": 2, recommend.SUBSCRIBED: 1})
    text = recommend._reason_text(reasons)
    assert text[0] == recommend.SUBSCRIBED and len(text) == 4


def test_expired_cookies_are_reported(db: Env, net: Net, youtube: FakeYouTube) -> None:
    uid = _seed(net)
    youtube.home = []
    summary = run(recommend.refresh_one(uid))
    assert "YouTube cookies expired" in summary
    with session_scope() as s:
        u = s.get(User, uid)
        assert u and u.yt_feed_error and "signed in" in u.yt_feed_error


def _recs(uid: int) -> dict[str, list[str]]:
    with session_scope() as s:
        rows = s.exec(select(Recommendation).where(Recommendation.user_id == uid)).all()
        return {r.channel_id: r.reasons for r in rows if not r.dismissed}


def test_failed_account_read_keeps_earlier_recommendations(
    db: Env, net: Net, youtube: FakeYouTube
) -> None:
    uid = _seed(net)
    run(recommend.refresh_one(uid))
    before = _recs(uid)

    home, youtube.home = youtube.home, []  # signed out
    for _ in range(2):  # and it stays that way
        run(recommend.refresh_one(uid))
        assert _recs(uid) == before

    # Added to YTarr meanwhile: still dropped.
    with session_scope() as s:
        s.add(Channel(id=cid(14), name="Delta", folder_name="Delta"))
    run(recommend.refresh_one(uid))
    assert _recs(uid) == {k: v for k, v in before.items() if k != cid(14)}

    # Readable again: what YouTube no longer suggests goes.
    youtube.home = [v for v in home if v["channel_id"] != cid(10)]
    run(recommend.refresh_one(uid))
    after = _recs(uid)
    assert cid(10) not in after and cid(16) in after


def test_failed_subscriptions_page_keeps_quiet_channels(
    db: Env, net: Net, youtube: FakeYouTube
) -> None:
    uid = _seed(net)
    run(recommend.refresh_one(uid))
    youtube.full_subs_page = False
    youtube.home = [v for v in youtube.home if v["channel_id"] != cid(10)]
    run(recommend.refresh_one(uid))
    recs = _recs(uid)
    assert recs[cid(16)] == [recommend.SUBSCRIBED]  # Foxtrot: only on the page that failed
    assert cid(10) not in recs  # the Home feed was read, so its changes count


def test_recommendations_api(
    people: tuple[TestClient, TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, friend = people
    calls: list[int] = []

    async def fake_refresh(uid: int) -> str:
        calls.append(uid)
        with session_scope() as s:
            u = s.get(User, uid)
            assert u
            u.recs_refreshed_at = utcnow()
            s.add(u)
            s.add(Recommendation(user_id=uid, channel_id=cid(10), name="Alpha", score=3))
            sub = Recommendation(
                user_id=uid,
                channel_id=cid(11),
                name="Beta",
                score=5,
                reasons=[recommend.SUBSCRIBED],
            )
            s.add(sub)
        return "ok"

    monkeypatch.setattr(recommend, "refresh_one", fake_refresh)
    body = friend.get("/api/recommendations").json()
    assert body["channels"] == [] and body["refreshed_at"] is None
    assert friend.post("/api/recommendations/refresh").status_code == 202
    body = friend.get("/api/recommendations").json()
    assert [c["name"] for c in body["channels"]] == ["Alpha"] and calls
    assert [c["name"] for c in body["subscriptions"]] == ["Beta"]
    assert friend.post("/api/recommendations/refresh").status_code == 429  # cooldown
    rec_id = body["channels"][0]["id"]
    assert friend.post(f"/api/recommendations/{rec_id}/dismiss").status_code == 200
    assert friend.get("/api/recommendations").json()["channels"] == []
    admin_rec = people[0].post(f"/api/recommendations/{rec_id}/dismiss")
    assert admin_rec.status_code == 404  # someone else's


def test_plex_only_sign_in(
    client: TestClient,  # noqa: F811
    net: Net,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _login(client)  # local password admin
    configure(token=OWNER)
    assert client.get("/api/auth/state").json()["password_login"] is True
    # A password admin can't lock themselves out.
    r = client.put("/api/plex", json={"plex_only": True})
    assert r.status_code == 422
    assert "Sign in with Plex yourself first" in r.json()["detail"]

    owner = browser(client)
    assert plex_login(owner, net, OWNER).status_code == 200
    assert owner.put("/api/plex", json={"plex_only": True}).status_code == 200
    anon = browser(client)
    assert anon.get("/api/auth/state").json()["password_login"] is False
    creds = {"username": "admin", "password": "correct horse"}
    r = anon.post("/api/auth/login", json=creds)
    assert r.status_code == 403
    assert "Sign in with Plex" in r.json()["detail"]
    assert client.get("/api/auth/me").status_code == 200  # sessions already open stay open

    # The environment variable lets a locked-out admin back in.
    monkeypatch.setenv("YTARR_PASSWORD_LOGIN", "1")
    assert anon.get("/api/auth/state").json()["password_login"] is True
    assert anon.post("/api/auth/login", json=creds).status_code == 200
    monkeypatch.delenv("YTARR_PASSWORD_LOGIN")

    # Without a working Plex connection, the password works again.
    configure(token="", plex_only=True)
    assert browser(client).post("/api/auth/login", json=creds).status_code == 200
