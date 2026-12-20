from __future__ import annotations

import logging
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.conftest import CID
from ytarr.config import Env
from ytarr.logs import register_secret, scrub_secrets
from ytarr.main import create_app


@pytest.fixture
def client(env: Env, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    async def fake_run_op(op: str, **kw: Any) -> Any:
        if op == "channel_info":
            return {
                "id": CID,
                "name": "Blender",
                "handle": "@BlenderOfficial",
                "description": "d",
                "avatar_url": None,
                "banner_url": None,
            }
        if op == "list_tab":
            return {"entries": [], "missing_tab": False}
        raise AssertionError(op)

    monkeypatch.setattr("ytarr.services.channels.run_op", fake_run_op)
    with TestClient(create_app()) as c:
        yield c


def test_auth_flow(client: TestClient) -> None:
    assert client.get("/api/auth/state").json()["setup_required"] is True
    assert client.get("/api/channels").status_code == 401
    assert (
        client.post("/api/auth/setup", json={"username": "admin", "password": "short"}).status_code
        == 422
    )
    assert (
        client.post(
            "/api/auth/setup", json={"username": "admin", "password": "correct horse"}
        ).status_code
        == 200
    )
    assert client.get("/api/channels").status_code == 200
    assert (
        client.post("/api/auth/setup", json={"username": "x", "password": "y" * 9}).status_code
        == 409
    )
    client.post("/api/auth/logout")
    assert client.get("/api/channels").status_code == 401
    assert (
        client.post("/api/auth/login", json={"username": "admin", "password": "nope"}).status_code
        == 401
    )
    assert (
        client.post(
            "/api/auth/login", json={"username": "admin", "password": "correct horse"}
        ).status_code
        == 200
    )


def _login(client: TestClient) -> None:
    client.post("/api/auth/setup", json={"username": "admin", "password": "correct horse"})


def test_add_channel_and_duplicates(client: TestClient, env: Env) -> None:
    _login(client)
    r = client.post("/api/channels", json={"url": "https://www.youtube.com/@BlenderOfficial"})
    assert r.status_code == 201, r.text
    assert r.json()["folder_name"] == f"Blender [youtube-{CID}]"
    assert client.post("/api/channels", json={"url": CID}).status_code == 409
    assert client.post("/api/channels", json={"url": "https://example.com"}).status_code == 422
    assert (
        client.post(
            "/api/channels", json={"url": CID, "backfill_mode": "last_n", "backfill_value": "abc"}
        ).status_code
        == 422
    )
    assert [c["id"] for c in client.get("/api/channels").json()] == [CID]


def test_settings_validation(client: TestClient) -> None:
    _login(client)
    assert client.put("/api/settings", json={"title_exclude": "(bad"}).status_code == 422
    assert client.put("/api/settings", json={"rate_limit": "fast"}).status_code == 422
    r = client.put("/api/settings", json={"max_height": 720, "rate_limit": "5M"})
    assert r.status_code == 200 and r.json()["max_height"] == 720


def test_cookie_upload_validation(client: TestClient, env: Env) -> None:
    _login(client)
    bad = client.post("/api/settings/cookies", files={"file": ("c.txt", b"hello")})
    assert bad.status_code == 422
    good = "# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tSID\tsecretvalue\n"
    assert (
        client.post("/api/settings/cookies", files={"file": ("c.txt", good.encode())}).status_code
        == 200
    )
    assert env.cookies_path.exists() and oct(env.cookies_path.stat().st_mode)[-3:] == "600"


def test_log_scrubbing() -> None:
    register_secret("plex-secret-token-123")
    out = scrub_secrets(
        None,
        "info",
        {
            "event": "calling http://plex:32400/library?X-Plex-Token=abc123&x=1",
            "password": "hunter2",
            "note": "token is plex-secret-token-123",
            "count": 3,
        },
    )
    assert "abc123" not in out["event"] and out["password"] == "***"
    assert "plex-secret-token-123" not in out["note"] and out["count"] == 3
    logging.getLogger().handlers.clear()
