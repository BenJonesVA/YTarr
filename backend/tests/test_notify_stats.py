"""Phase 6: notifications (Apprise) and statistics."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from tests.conftest import CID
from tests.test_api import _login, client  # noqa: F401  (fixture)
from ytarr.db.models import (
    Channel,
    CleanupEvent,
    Notifier,
    StatSnapshot,
    Video,
    VideoKind,
    VideoStatus,
    utcnow,
)
from ytarr.db.session import session_scope
from ytarr.services import notify, stats

DISCORD = "https://discord.com/api/webhooks/1234567890/SECRET-webhook-token"
GB = 1024**3


@pytest.fixture(autouse=True)
def _empty_queue() -> Iterator[None]:
    notify._take()
    yield
    notify._take()


@pytest.fixture
def hook() -> Iterator[tuple[str, list[dict[str, Any]]]]:
    """A local webhook receiver, reached through Apprise's json:// service."""
    got: list[dict[str, Any]] = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            got.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *a: Any) -> None:
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"json://127.0.0.1:{srv.server_port}/hook", got
    srv.shutdown()


def test_notifier_crud_hides_secrets(client: TestClient) -> None:  # noqa: F811
    _login(client)
    r = client.post("/api/notifications", json={"name": "Discord", "url": DISCORD})
    assert r.status_code == 201, r.text
    n = r.json()
    assert n["service"] == "Discord"
    assert n["events"] == ["failed", "request", "cleanup", "health"]  # the defaults
    listed = client.get("/api/notifications").text
    assert "SECRET-webhook-token" not in listed and "1234567890" not in listed
    with session_scope() as s:
        assert "SECRET" not in s.exec(select(Notifier)).one().url_enc  # encrypted at rest

    bad = client.post("/api/notifications", json={"name": "x", "url": "nonsense://what"})
    assert bad.status_code == 422
    r = client.patch(
        f"/api/notifications/{n['id']}", json={"events": ["download", "download"], "name": "D"}
    )
    assert r.json()["events"] == ["download"] and r.json()["name"] == "D"
    with session_scope() as s:  # the URL was kept
        assert notify.url_of(s.exec(select(Notifier)).one()) == DISCORD
    assert client.delete(f"/api/notifications/{n['id']}").status_code == 200
    assert client.get("/api/notifications").json()["notifiers"] == []


def test_test_button_and_delivery(client: TestClient, hook) -> None:  # noqa: F811
    url, got = hook
    _login(client)
    r = client.post("/api/notifications/test", json={"url": url})
    assert r.json() == {"ok": True, "error": None}
    assert got[-1]["title"] == "YTarr test"

    # A target that refuses: the error is shown, nothing raises.
    r = client.post("/api/notifications/test", json={"url": "json://127.0.0.1:9/nothing"})
    assert r.json()["ok"] is False and r.json()["error"]


async def test_flush_groups_and_routes_by_event(client: TestClient, hook) -> None:  # noqa: F811
    url, got = hook
    _login(client)
    client.post(
        "/api/notifications", json={"name": "all", "url": url, "events": ["download", "failed"]}
    )
    client.post(
        "/api/notifications", json={"name": "health only", "url": url, "events": ["health"]}
    )
    off = client.post(
        "/api/notifications",
        json={"name": "off", "url": url, "events": ["download"], "enabled": False},
    )
    assert off.status_code == 201

    for i in range(12):
        notify.emit(notify.Event.DOWNLOAD, "Blender", f"Video {i}\nhttps://youtu.be/x")
    notify.emit(notify.Event.FAILED, "Download failed", "Broken\nHTTP 403", line="Broken: 403")
    notify.emit(notify.Event.REQUEST, "Channel request", "nobody listens")
    await notify.flush()

    assert [m["title"] for m in got] == ["12 new videos", "Download failed"]
    body = got[0]["message"]
    assert "• Blender: Video 0" in body and "…and 2 more" in body and "Video 11" not in body
    with session_scope() as s:
        rows = {n.name: n for n in s.exec(select(Notifier)).all()}
        assert rows["all"].last_sent_at and rows["all"].last_error is None
        assert rows["health only"].last_sent_at is None and rows["off"].last_sent_at is None

    await notify.flush()  # nothing left
    assert len(got) == 2


async def test_failures_are_recorded(client: TestClient) -> None:  # noqa: F811
    _login(client)
    client.post(
        "/api/notifications",
        json={"name": "dead", "url": "json://127.0.0.1:9/x", "events": ["users"]},
    )
    notify.emit(notify.Event.USERS, "New YTarr user", "someone joined")
    await notify.flush()
    n = client.get("/api/notifications").json()["notifiers"][0]
    assert n["last_error"]


def test_health_notifies_on_change_only(db) -> None:
    disk = {"level": "warning", "source": "storage", "message": "Only 12 GB free"}
    throttled = {"level": "warning", "source": "youtube", "message": "YouTube is throttling"}
    with session_scope() as s:
        notify.watch_health(s, [disk])
    assert [(m.title, m.body) for m in notify._take()] == [("YTarr warning", "Only 12 GB free")]
    with session_scope() as s:  # same problem, new number: not new
        notify.watch_health(s, [disk | {"message": "Only 11 GB free"}, throttled])
    assert [m.body for m in notify._take()] == ["YouTube is throttling"]
    with session_scope() as s:
        notify.watch_health(s, [throttled, {"level": "info", "source": "x", "message": "fyi"}])
    assert [(m.title, m.body) for m in notify._take()] == [("YTarr: resolved", "Only 11 GB free")]


def _videos() -> None:
    now = utcnow()
    with session_scope() as s:
        s.add(Channel(id="UCother", name="Other", folder_name="Other"))
        for i in range(6):
            s.add(
                Video(
                    id=f"vid{i:08d}",
                    channel_id=CID,
                    title=f"v{i}",
                    status=VideoStatus.DOWNLOADED,
                    size_bytes=GB,
                    duration=600,
                    downloaded_at=now - timedelta(days=i * 3),
                    published_at=now - timedelta(days=i * 7),
                    plex_views=1 if i < 2 else 0,
                    kind=VideoKind.SHORT if i == 5 else VideoKind.VIDEO,
                )
            )
        s.add(
            Video(
                id="otherv00001",
                channel_id="UCother",
                status=VideoStatus.FAILED,
                published_at=now - timedelta(days=400),
            )
        )
        s.add(
            CleanupEvent(
                video_id="gone0000001",
                channel_id=CID,
                channel_name="Blender",
                title="old",
                rule_name="r",
                bytes_freed=2 * GB,
            )
        )


def test_stats_overview_and_backfill(client: TestClient) -> None:  # noqa: F811
    _login(client)
    client.post("/api/channels", json={"url": "https://www.youtube.com/@BlenderOfficial"})
    _videos()
    stats.snapshot()
    with session_scope() as s:
        snaps = {r.day: r for r in s.exec(select(StatSnapshot)).all()}
    today = utcnow().date()
    assert snaps[today.isoformat()].videos == 6 and snaps[today.isoformat()].channels == 2
    # Backfilled from download dates: 15 days ago only the oldest video was there.
    assert snaps[(today - timedelta(days=15)).isoformat()].videos == 1
    stats.snapshot()  # hourly runs update today's row
    with session_scope() as s:
        assert len(s.exec(select(StatSnapshot)).all()) == len(snaps)

    r = client.get("/api/stats?days=30")
    assert r.status_code == 200, r.text
    d = r.json()
    t = d["totals"]
    assert (t["videos"], t["bytes"], t["watched"], t["hours"]) == (6, 6 * GB, 2, 1.0)
    assert (t["failed"], t["shorts"], t["freed_bytes"]) == (1, 1, 2 * GB)
    assert len(d["series"]) == 30 and d["series"][-1]["day"] == today.isoformat()
    assert sum(p["downloads"] for p in d["series"]) == 6
    assert sum(p["cleaned"] for p in d["series"]) == 1
    assert d["series"][-1]["library_videos"] == 6
    assert d["top_channels"][0] == {
        "id": CID,
        "name": "Blender",
        "videos": 6,
        "bytes": 6 * GB,
        "watched": 2,
    }
    assert client.get("/api/stats?days=3").status_code == 422

    c = client.get(f"/api/channels/{CID}/stats").json()
    assert (c["downloaded"], c["watched"], c["avg_duration"], c["freed_bytes"]) == (
        6,
        2,
        600,
        2 * GB,
    )
    assert c["days_between_uploads"] == 7.0
    assert len(c["uploads_per_month"]) == 12
    assert sum(m["uploads"] for m in c["uploads_per_month"]) == 6
    assert c["uploads_per_month"][-1]["month"] == today.strftime("%Y-%m")
    assert client.get("/api/channels/UCnope/stats").status_code == 404
