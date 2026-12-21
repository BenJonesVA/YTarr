from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.conftest import CID
from ytarr.config import Env
from ytarr.db.models import Channel, Video, VideoKind, VideoStatus, utcnow
from ytarr.db.session import session_scope
from ytarr.logs import register_secret, scrub_secrets
from ytarr.main import create_app
from ytarr.services import activity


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


def test_channel_options_preview_and_apply(client: TestClient) -> None:
    _login(client)
    client.post("/api/channels", json={"url": CID})
    with session_scope() as s:
        ch = s.get(Channel, CID)
        ch.initial_sync_done = True
        s.add(ch)
        s.add(
            Video(
                id="short______",
                channel_id=CID,
                title="S",
                kind=VideoKind.SHORT,
                status=VideoStatus.SKIPPED,
                skip_reason="short",
                published_at=utcnow(),
            )
        )
    assert client.patch(f"/api/channels/{CID}", json={"clear": ["paused"]}).status_code == 422
    r = client.patch(f"/api/channels/{CID}", json={"include_shorts": True, "max_height": 720})
    assert r.status_code == 200
    assert r.json()["changes"]["queue"] == 1 and r.json()["max_height"] == 720
    r = client.post(f"/api/channels/{CID}/apply")
    assert r.json() == {"queued": 1, "unqueued": 0, "rescanning": False}
    r = client.patch(f"/api/channels/{CID}", json={"clear": ["max_height", "include_shorts"]})
    assert r.json()["max_height"] is None and r.json()["include_shorts"] is None
    assert client.get(f"/api/channels/{CID}/videos?q=S&kind=short").json()["total"] == 1
    # "Check now" is a sync route: spawning the background sync must work from its thread.
    assert client.post(f"/api/channels/{CID}/sync").status_code == 202


def test_bulk_actions_report_what_they_skip(client: TestClient) -> None:
    _login(client)
    client.post("/api/channels", json={"url": CID})
    with session_scope() as s:
        s.add(Video(id="aaaaaaaaaaa", channel_id=CID, status=VideoStatus.SKIPPED))
        s.add(Video(id="bbbbbbbbbbb", channel_id=CID, status=VideoStatus.DOWNLOADED))
    r = client.post(
        "/api/videos/bulk", json={"ids": ["aaaaaaaaaaa", "bbbbbbbbbbb", "zzz"], "action": "ignore"}
    ).json()
    assert r["done"] == 1 and {x["id"] for x in r["skipped"]} == {"bbbbbbbbbbb", "zzz"}
    assert client.post("/api/videos/aaaaaaaaaaa/download").json()["status"] == "queued"
    assert client.post("/api/videos/aaaaaaaaaaa/delete").status_code == 409
    assert client.post("/api/videos/aaaaaaaaaaa/explode").status_code == 422


def test_import_flow(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    _login(client)
    calls: list[bool] = []

    async def fake_full_sync(force: bool = False) -> None:
        calls.append(True)

    monkeypatch.setattr("ytarr.services.poller.full_sync", fake_full_sync)
    csv = f"Channel Id,Channel Url,Channel Title\n{CID},x,Blender\n".encode()
    r = client.post("/api/channels/import/parse", files={"file": ("s.csv", csv)})
    assert r.json()["channels"] == [{"id": CID, "name": "Blender", "subscribed": False}]
    r = client.post(
        "/api/channels/import",
        json={
            "channels": [{"id": CID, "name": "Blender"}],
            "backfill_mode": "last_n",
            "backfill_value": "3",
        },
    )
    assert r.json() == {"added": 1, "skipped": 0} and calls
    again = client.post("/api/channels/import", json={"channels": [{"id": CID, "name": "B"}]})
    assert again.json() == {"added": 0, "skipped": 1}
    ch = client.get(f"/api/channels/{CID}").json()
    assert ch["folder_name"] == f"Blender [youtube-{CID}]" and ch["backfill_value"] == "3"
    bad = client.post("/api/channels/import/parse", files={"file": ("s.csv", b"a,b\n")})
    assert bad.status_code == 422


def test_system_health_jobs_and_activity_filters(client: TestClient) -> None:
    _login(client)
    checks = client.get("/api/system/health").json()
    assert any(c["source"] == "youtube" and c["level"] == "info" for c in checks)  # no cookies
    jobs_ = client.get("/api/system/jobs").json()
    assert {j["id"] for j in jobs_} == {
        "rss",
        "full_sync",
        "ytdlp_update",
        "dependency_check",
        "cleanup",
        "plex_sync",
        "recommendations",
        "backup",
    }
    assert client.post("/api/system/jobs/nope/run").status_code == 404
    with session_scope() as s:
        activity.record(s, "download", "ok")
        activity.record(s, "download", "bad", level="error")
        activity.record(s, "sync", "meh", level="warning")
    assert [e["message"] for e in client.get("/api/activity?level=warning").json()] == [
        "meh",
        "bad",
    ]
    assert [e["message"] for e in client.get("/api/activity?kind=download").json()] == [
        "bad",
        "ok",
    ]
    first = client.get("/api/activity?limit=1").json()[0]
    assert client.get(f"/api/activity?before={first['id']}&limit=1").json()[0]["message"] == "bad"


def test_remove_channel_with_videos(client: TestClient, env: Env) -> None:
    _login(client)
    client.post("/api/channels", json={"url": CID})
    rel = "YouTube/x/a [aaaaaaaaaaa].mp4"
    (env.media_dir / rel).parent.mkdir(parents=True)
    (env.media_dir / rel).write_bytes(b"12345")
    with session_scope() as s:
        s.add(Video(id="aaaaaaaaaaa", channel_id=CID, status=VideoStatus.DOWNLOADED, files=[rel]))
        s.add(Video(id="bbbbbbbbbbb", channel_id=CID, status=VideoStatus.SKIPPED))
    r = client.delete(f"/api/channels/{CID}?delete_files=true")
    assert r.status_code == 200 and r.json()["freed_bytes"] == 5
    assert client.get("/api/channels").json() == []
    assert not (env.media_dir / rel).exists()


def test_add_single_video(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from ytarr.services import poller
    from ytarr.services.queue import queue

    async def video_info(op: str, **kw: Any) -> Any:
        assert op == "video_info"
        vid = kw["url"].rsplit("=", 1)[1]
        return {
            "id": vid,
            "title": f"Video {vid}",
            "channel_id": CID,
            "timestamp": 1_700_000_000,
            "duration": 61,
            "live_status": "is_upcoming" if vid == "upcoming123" else "not_live",
        }

    monkeypatch.setattr("ytarr.services.single.run_op", video_info)
    monkeypatch.setattr(queue, "wake", lambda: None)
    _login(client)

    r = client.post("/api/videos", json={"url": "https://youtu.be/aaaaaaaaaaa"})
    assert r.status_code == 201, r.text
    assert r.json() == {
        "id": "aaaaaaaaaaa",
        "title": "Video aaaaaaaaaaa",
        "channel_id": CID,
        "channel_name": "Blender",
        "new_channel": True,
        "followed": False,
    }
    with session_scope() as s:
        v = s.get(Video, "aaaaaaaaaaa")
        assert v is not None and v.status == VideoStatus.QUEUED and v.priority == 10
        assert v.duration == 61 and v.published_at is not None
        ch = s.get(Channel, CID)
        assert ch is not None and not ch.followed and not ch.initial_sync_done
    assert CID not in {c.id for c in poller._active_channels(synced_only=False)}
    assert client.post(f"/api/channels/{CID}/sync").status_code == 409

    # Again: already at the front. A Shorts link to another video reuses the channel.
    r = client.post("/api/videos", json={"url": "https://youtu.be/aaaaaaaaaaa"})
    assert r.status_code == 409 and "front of the queue" in r.json()["detail"]
    r = client.post("/api/videos", json={"url": "https://www.youtube.com/shorts/bbbbbbbbbbb"})
    assert r.status_code == 201 and r.json()["new_channel"] is False
    with session_scope() as s:
        v = s.get(Video, "bbbbbbbbbbb")
        assert v is not None and v.kind == VideoKind.SHORT

    r = client.post("/api/videos", json={"url": "https://www.youtube.com/@BlenderOfficial"})
    assert r.status_code == 409 and "channel link" in r.json()["detail"]
    assert client.post("/api/videos", json={"url": "https://example.com/x"}).status_code == 409
    r = client.post("/api/videos", json={"url": "https://youtu.be/upcoming123"})
    assert r.status_code == 409 and "isn't out yet" in r.json()["detail"]

    # A downloaded video is refused; a skipped one is queued at the front.
    with session_scope() as s:
        v = s.get(Video, "aaaaaaaaaaa")
        assert v is not None
        v.status = VideoStatus.DOWNLOADED
        s.add(Video(id="ccccccccccc", channel_id=CID, title="Old", status=VideoStatus.SKIPPED))
    r = client.post("/api/videos", json={"url": "https://youtu.be/aaaaaaaaaaa"})
    assert r.status_code == 409 and "already have" in r.json()["detail"]
    assert client.post("/api/videos", json={"url": "youtu.be/ccccccccccc"}).status_code == 201
    with session_scope() as s:
        v = s.get(Video, "ccccccccccc")
        assert v is not None and v.status == VideoStatus.QUEUED and v.priority == 10

    # Following turns it into a normal subscription.
    r = client.patch(f"/api/channels/{CID}", json={"followed": True})
    assert r.status_code == 200 and r.json()["followed"] is True
    assert CID in {c.id for c in poller._active_channels(synced_only=False)}


def test_unfollowed_listing_queues_nothing(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    from ytarr.services import channels as channel_svc

    async def fake(op: str, **kw: Any) -> Any:
        assert op == "list_tab"
        if kw["tab"] != "videos":
            return {"entries": [], "missing_tab": False}
        return {
            "entries": [
                {"id": "nnnnnnnnnnn", "title": "Newer", "timestamp": 1_900_000_000},
                {"id": "ooooooooooo", "title": "Older", "timestamp": 1_000_000_000},
            ],
            "missing_tab": False,
        }

    monkeypatch.setattr("ytarr.services.channels.run_op", fake)
    with session_scope() as s:
        s.add(Channel(id=CID, name="B", folder_name="B", followed=False))
        s.add(
            Video(
                id="kkkkkkkkkkk",
                channel_id=CID,
                status=VideoStatus.DOWNLOADED,
                published_at=datetime.fromtimestamp(1_500_000_000, UTC),
            )
        )
    assert asyncio.run(channel_svc.sync_channel(CID, catalog=True)) == 0
    with session_scope() as s:
        for vid in ("nnnnnnnnnnn", "ooooooooooo"):
            v = s.get(Video, vid)
            assert v is not None and v.status == VideoStatus.SKIPPED
        ch = s.get(Channel, CID)
        assert ch is not None and not ch.initial_sync_done and ch.listed_all_at is not None


def test_backups_are_consistent_zips_pruned_and_admin_only(
    client: TestClient, env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio
    import io
    import sqlite3
    import zipfile
    from datetime import timedelta

    from ytarr.services import backup

    _login(client)
    assert client.put("/api/settings", json={"backup_keep": 2}).status_code == 200
    assert client.get("/api/system/backups").json()["items"] == []
    start = datetime(2026, 1, 1, tzinfo=UTC)
    for i in range(3):
        monkeypatch.setattr(backup, "_now", lambda i=i: start + timedelta(days=i))
        asyncio.run(backup.run_backup())
    items = client.get("/api/system/backups").json()["items"]
    assert [b["name"] for b in items] == ["ytarr-20260103-000000.zip", "ytarr-20260102-000000.zip"]
    r = client.get("/api/system/backups/ytarr-20260103-000000.zip")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        assert z.namelist() == ["ytarr.db"]
        (env.config_dir / "restored.db").write_bytes(z.read("ytarr.db"))
    con = sqlite3.connect(env.config_dir / "restored.db")
    assert con.execute("select username from user").fetchall() == [("admin",)]
    con.close()
    assert not list(backup.backup_dir().glob(".*part"))
    # The nightly job skips when a backup is recent (file times are real, so "now" is too).
    monkeypatch.setattr(backup, "_now", lambda: datetime.now(UTC))
    asyncio.run(backup.scheduled_run())
    assert client.get("/api/system/backups").json()["items"] == items
    assert client.get("/api/system/backups/secret.key").status_code == 404
    assert client.get("/api/system/backups/..%2Fytarr.db").status_code == 404
    client.post("/api/auth/logout")
    assert client.get("/api/system/backups").status_code == 401


def test_release_check_reports_newer_versions_once_and_can_be_turned_off(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx
    from sqlmodel import select

    from ytarr.db.models import ActivityEvent
    from ytarr.services import release

    replies = {"status": 404, "tag": "v1.0.0"}

    def handler(req: httpx.Request) -> httpx.Response:
        assert str(req.url) == release.LATEST_URL
        if replies["status"] != 200:
            return httpx.Response(replies["status"])
        tag = replies["tag"]
        return httpx.Response(200, json={"tag_name": tag, "html_url": f"https://x.test/{tag}"})

    real = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw)
    )
    monkeypatch.setattr(release, "__version__", "1.0.0")
    monkeypatch.setenv("YTARR_COMMIT", "0123456789abcdef")

    _login(client)

    def check() -> dict[str, Any]:
        r = client.post("/api/system/release/check")
        assert r.status_code == 200
        return r.json()

    # No releases published yet: not an error, nothing to offer.
    st = check()
    assert st["latest"] is None and not st["update_available"] and st["last_error"] is None
    assert st["commit"] == "0123456"

    replies.update(status=200, tag="v1.0.0")
    st = check()
    assert st["latest"] == "1.0.0" and not st["update_available"]

    replies["tag"] = "v1.2.0"
    st = check()
    assert st["update_available"] and st["url"] == "https://x.test/v1.2.0"
    assert client.get("/api/system").json()["release"]["latest"] == "1.2.0"
    check()  # the same release is announced once

    def announced() -> list[str]:
        with session_scope() as s:
            rows = s.exec(select(ActivityEvent).where(ActivityEvent.kind == "release")).all()
            return [e.message for e in rows]

    assert announced() == ["YTarr 1.2.0 is available (running 1.0.0)"]

    replies["status"] = 500
    st = check()
    assert st["last_error"] and st["latest"] == "1.2.0"  # keeps the last good answer

    # Turned off: no request is made and nothing is shown.
    assert client.put("/api/settings", json={"update_check": False}).status_code == 200
    replies["status"] = 200
    monkeypatch.setattr(httpx, "AsyncClient", None)  # any request would now fail
    st = check()
    assert not st["enabled"] and st["latest"] is None and not st["update_available"]
