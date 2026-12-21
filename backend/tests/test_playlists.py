"""Following playlists: link parsing, adding, syncing, back-fill and taking over listed videos."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from tests.conftest import CID
from tests.test_api import _login, client  # noqa: F401  (fixture)
from ytarr.db.models import Channel, SourceKind, Video, VideoStatus
from ytarr.db.session import session_scope
from ytarr.plex import provider
from ytarr.services import channels as channel_svc
from ytarr.services import poller
from ytarr.services.youtube_urls import InvalidChannelInput, parse_playlist_input

PID = "PLAbCdEfGhIjKlMnOp"


def test_parse_playlist_input() -> None:
    assert parse_playlist_input(PID) == PID
    assert parse_playlist_input(f"https://www.youtube.com/playlist?list={PID}") == PID
    assert parse_playlist_input(f"youtube.com/watch?v=aaaaaaaaaaa&list={PID}&index=3") == PID
    assert parse_playlist_input("https://music.youtube.com/playlist?list=OLAK5uy_abcdefghijk") == (
        "OLAK5uy_abcdefghijk"
    )
    for bad, why in [
        ("https://www.youtube.com/watch?v=aaaaaaaaaaa", "no playlist"),
        ("https://www.youtube.com/watch?v=aaaaaaaaaaa&list=RDaaaaaaaaaaa", "mix"),
        (f"https://www.youtube.com/playlist?list=UU{CID[2:]}", "add the channel"),
        ("https://www.youtube.com/playlist?list=WL", "Watch later"),
        (f"https://example.com/playlist?list={PID}", "not a YouTube"),
    ]:
        with pytest.raises(InvalidChannelInput, match=why):
            parse_playlist_input(bad)


def _entry(vid: str, ts: int) -> dict[str, Any]:
    return {"id": vid, "title": f"T {vid}", "timestamp": ts, "duration": 600}


ENTRIES = [  # playlist order, which isn't upload order
    _entry("ppppppppp01", 1_700_000_000),
    _entry("ppppppppp02", 1_800_000_000),
    _entry("ppppppppp03", 1_600_000_000),
    _entry("listedxxxxx", 1_750_000_000),  # already listed under its channel, never fetched
    _entry("ownedxxxxxx", 1_650_000_000),  # already downloaded under its channel
]


@pytest.fixture
def playlist_ops(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    entries = list(ENTRIES)

    async def fake(op: str, **kw: Any) -> Any:
        assert op == "playlist" and kw["playlist_id"] == PID
        return {
            "id": PID,
            "name": "Best of: Builds",
            "description": "A series",
            "owner_id": CID,
            "owner_name": "Blender",
            "handle": "@BlenderOfficial",
            "thumb": None,
            "count": len(entries),
            "entries": [] if kw.get("limit") == 0 else entries,
        }

    monkeypatch.setattr("ytarr.services.channels.run_op", fake)
    monkeypatch.setattr("ytarr.api.channels.spawn", lambda coro: coro.close())
    return entries


def test_follow_playlist(
    client: TestClient,  # noqa: F811
    playlist_ops: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _login(client)
    with session_scope() as s:
        s.add(Channel(id=CID, name="Blender", folder_name="Blender", followed=False))
        s.add(Video(id="listedxxxxx", channel_id=CID, status=VideoStatus.SKIPPED))
        s.add(Video(id="ownedxxxxxx", channel_id=CID, status=VideoStatus.DOWNLOADED))

    r = client.post(
        "/api/channels",
        json={
            "url": f"https://www.youtube.com/playlist?list={PID}",
            "kind": "playlist",
            "backfill_mode": "last_n",
            "backfill_value": "2",
        },
    )
    assert r.status_code == 201, r.text
    pl = r.json()
    assert pl["kind"] == "playlist" and pl["name"] == "Best of: Builds"
    assert (
        pl["owner_name"] == "Blender" and pl["folder_name"] == f"Best of - Builds [youtube-{PID}]"
    )
    again = client.post("/api/channels", json={"url": PID, "kind": "playlist"})
    assert again.status_code == 409 and "Already following" in again.json()["detail"]
    bad = client.post("/api/channels", json={"url": "https://youtu.be/x", "kind": "playlist"})
    assert bad.status_code == 422

    # First sync: the 2 newest uploads in the playlist download, the rest wait.
    assert asyncio.run(channel_svc.sync_channel(PID)) == 2
    with session_scope() as s:
        st = {v.id: (v.channel_id, v.status) for v in s.exec(select(Video)).all()}
        pl_row = s.get(Channel, PID)
        assert pl_row is not None and pl_row.initial_sync_done and pl_row.listed_all_at
    assert st["ppppppppp02"] == (PID, VideoStatus.QUEUED)
    assert st["listedxxxxx"] == (PID, VideoStatus.QUEUED)  # taken over from its channel
    assert st["ppppppppp01"] == (PID, VideoStatus.SKIPPED)
    assert st["ownedxxxxxx"] == (CID, VideoStatus.DOWNLOADED)  # stays where it is

    # Later additions download; videos taken out of the playlist stay.
    playlist_ops[:] = [_entry("ppppppppp04", 1_500_000_000), *ENTRIES[1:]]
    assert asyncio.run(channel_svc.sync_channel(PID)) == 1
    with session_scope() as s:
        v = s.get(Video, "ppppppppp04")
        assert v is not None and v.status == VideoStatus.QUEUED
        assert s.get(Video, "ppppppppp01") is not None

    # Plex matches the playlist's folder.
    with session_scope() as s:
        found = provider._find_channels(s, None, f"/YouTube/{pl['folder_name']}/x.mkv", False)
        assert [c.id for c in found] == [PID]

    # A gone playlist is paused rather than failing every round.
    async def gone(op: str, **kw: Any) -> Any:
        raise channel_svc.YtdlpError("ERROR: [youtube:tab] x: The playlist does not exist.")

    monkeypatch.setattr("ytarr.services.channels.run_op", gone)
    assert asyncio.run(channel_svc.sync_channel(PID)) == 0
    with session_scope() as s:
        row = s.get(Channel, PID)
        assert row is not None and row.terminated and row.paused


def test_rss_round_lists_playlists_when_due(
    client: TestClient,  # noqa: F811
    playlist_ops: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with session_scope() as s:
        s.add(
            Channel(
                id=PID,
                kind=SourceKind.PLAYLIST,
                name="P",
                folder_name="P",
                initial_sync_done=True,
                last_sync_at=datetime(2020, 1, 1, tzinfo=UTC),
            )
        )
    feeds: list[str] = []

    async def no_feed(client: Any, cid: str) -> list[Any]:
        feeds.append(cid)
        return []

    monkeypatch.setattr(poller, "fetch_feed", no_feed)
    monkeypatch.setattr(poller.queue, "wake", lambda: None)
    asyncio.run(poller.poll_rss())
    assert feeds == []  # no feed lookup for a playlist
    with session_scope() as s:
        row = s.get(Channel, PID)
        assert row is not None and row.last_sync_at and row.last_sync_at.year > 2020
        assert s.get(Video, "ppppppppp02") is not None  # listed: new additions queue
    asyncio.run(poller.poll_rss())  # just listed, so not again
