"""The library feed, search, playback, the in-app player's progress, the overview and cookies."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from tests.conftest import CID
from tests.test_api import _login, client  # noqa: F401  (fixture)
from tests.test_cleanup import dl
from tests.test_plex import FakePlex, configure, path, plex, run  # noqa: F401  (fixture)
from ytarr.api.videos import srt_to_vtt
from ytarr.config import Env
from ytarr.db.models import Channel, User, Video, VideoKind, VideoStatus, utcnow
from ytarr.db.session import session_scope
from ytarr.plex import client as plex_client
from ytarr.plex import sync as plex_sync
from ytarr.services import cookies, health


@pytest.fixture
def library(client: TestClient, env: Env) -> TestClient:  # noqa: F811
    _login(client)
    assert client.post("/api/channels", json={"url": CID}).status_code == 201
    now = utcnow()
    dl(env, "aaaaaaaaaaa", 1, title="Building a workbench", downloaded_at=now - timedelta(hours=2))
    dl(env, "bbbbbbbbbbb", 3, title="Sourdough", plex_views=1, view_offset=None)
    dl(env, "ccccccccccc", 5, title="Launch window", kind=VideoKind.SHORT, view_offset=120)
    dl(env, "ddddddddddd", 7, title="Sunday stream", kind=VideoKind.LIVE)
    with session_scope() as s:
        s.add(Video(id="eeeeeeeeeee", channel_id=CID, title="Not downloaded workbench"))
    return client


def ids(r: object) -> list[str]:
    return [v["id"] for v in r.json()["items"]]  # type: ignore[attr-defined]


def test_feed_filters(library: TestClient) -> None:
    c = library
    r = c.get("/api/videos")
    assert r.json()["total"] == 4
    assert ids(r) == ["aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc", "ddddddddddd"]
    assert r.json()["items"][0]["channel_name"] == "Blender"
    assert r.json()["items"][0]["is_new"] is True
    assert r.json()["items"][1]["is_new"] is False
    assert ids(c.get("/api/videos?filter=new")) == ["aaaaaaaaaaa"]
    assert ids(c.get("/api/videos?filter=continue")) == ["ccccccccccc"]
    assert ids(c.get("/api/videos?filter=unwatched")) == [
        "aaaaaaaaaaa",
        "ccccccccccc",
        "ddddddddddd",
    ]
    assert ids(c.get("/api/videos?filter=shorts")) == ["ccccccccccc"]
    assert ids(c.get("/api/videos?filter=lives")) == ["ddddddddddd"]
    assert ids(c.get("/api/videos?q=work")) == ["aaaaaaaaaaa"]
    assert ids(c.get("/api/videos?channel_id=UCnope&limit=5")) == []
    assert ids(c.get("/api/videos?limit=2&offset=2")) == ["ccccccccccc", "ddddddddddd"]


def test_search_finds_channels_and_downloaded_videos(library: TestClient) -> None:
    r = library.get("/api/search?q=blend").json()
    assert [ch["name"] for ch in r["channels"]] == ["Blender"]
    assert r["videos"] == []
    r = library.get("/api/search?q=workbench").json()
    assert r["channels"] == []
    assert [v["id"] for v in r["videos"]] == ["aaaaaaaaaaa"]  # not the undownloaded one


def test_stream_supports_ranges_and_refuses_missing(library: TestClient, env: Env) -> None:
    r = library.get("/api/videos/aaaaaaaaaaa/stream", headers={"Range": "bytes=2-5"})
    assert r.status_code == 206
    assert r.content == b"xxxx"
    assert r.headers["content-type"] == "video/mp4"
    assert library.get("/api/videos/eeeeeeeeeee/stream").status_code == 404
    assert library.get("/api/videos/zzzzzzzzzzz/stream").status_code == 404
    with session_scope() as s:
        v = s.get(Video, "bbbbbbbbbbb")
        assert v
        v.file_path = "../outside.mp4"
        s.add(v)
    (env.media_dir.parent / "outside.mp4").write_bytes(b"secret")
    assert library.get("/api/videos/bbbbbbbbbbb/stream").status_code == 404


def test_detail_thumb_and_subtitles(library: TestClient, env: Env) -> None:
    rel = f"YouTube/{CID}/aaaaaaaaaaa"
    (env.media_dir / f"{rel}.jpg").write_bytes(b"jpg")
    (env.media_dir / f"{rel}.en.srt").write_text("1\n00:00:01,500 --> 00:00:02,000\nHi\n")
    with session_scope() as s:
        v = s.get(Video, "aaaaaaaaaaa")
        assert v
        v.files = [*v.files, f"{rel}.jpg", f"{rel}.en.srt"]
        s.add(v)
    d = library.get("/api/videos/aaaaaaaaaaa").json()
    assert d["playable"] is True
    assert d["subtitles"] == ["en"]
    assert d["channel_name"] == "Blender"
    assert library.get("/api/videos/eeeeeeeeeee").json()["playable"] is False
    assert library.get("/api/videos/aaaaaaaaaaa/thumb").content == b"jpg"
    r = library.get("/api/videos/bbbbbbbbbbb/thumb", follow_redirects=False)
    assert r.status_code == 307
    assert r.headers["location"] == "https://i.ytimg.com/vi/bbbbbbbbbbb/mqdefault.jpg"
    vtt = library.get("/api/videos/aaaaaaaaaaa/subtitles/en.vtt")
    assert vtt.text.startswith("WEBVTT\n\n1\n00:00:01.500 --> 00:00:02.000")
    assert library.get("/api/videos/aaaaaaaaaaa/subtitles/fr.vtt").status_code == 404


def test_srt_to_vtt_strips_bom() -> None:
    assert srt_to_vtt("\ufeff1\r\n00:00:01,000 --> 00:00:02,000\r\nx") == (
        "WEBVTT\n\n1\n00:00:01.000 --> 00:00:02.000\nx"
    )


def test_player_progress_is_saved_and_sent_to_plex(library: TestClient, plex: FakePlex) -> None:  # noqa: F811
    configure()
    with session_scope() as s:
        v = s.get(Video, "aaaaaaaaaaa")
        assert v
        v.plex_rating_key, v.duration = "11", 1000
        s.add(v)
    r = library.post("/api/videos/aaaaaaaaaaa/progress", json={"position": 300})
    assert r.json() == {"recorded": True, "watched": False}
    with session_scope() as s:
        v = s.get(Video, "aaaaaaaaaaa")
        assert v and v.view_offset == 300 and v.plex_last_viewed_at
    r = library.post("/api/videos/aaaaaaaaaaa/progress", json={"position": 950, "duration": 1000})
    assert r.json() == {"recorded": True, "watched": True}
    with session_scope() as s:
        v = s.get(Video, "aaaaaaaaaaa")
        assert v and v.view_offset is None and v.plex_views == 1
    assert plex.calls == ["GET /:/progress key=11 time=300000", "GET /:/scrobble key=11"]
    # Without Plex the position is still remembered.
    r = library.post("/api/videos/ddddddddddd/progress", json={"position": 30})
    assert r.json()["recorded"] is True


def test_non_admin_progress_is_not_recorded(library: TestClient) -> None:
    from ytarr.api import videos

    user = User(id=99, username="sam")
    assert (
        run(videos.progress("aaaaaaaaaaa", videos.ProgressIn(position=10), user, _s()))["recorded"]
        is False
    )


def _s():  # type: ignore[no-untyped-def]
    from sqlmodel import Session

    from ytarr.db.session import get_engine

    return Session(get_engine())


def test_watch_sync_reads_resume_point(env: Env, channel: Channel, plex: FakePlex) -> None:  # noqa: F811
    cfg = configure()
    dl(env, "aaaaaaaaaaa", 5)
    plex.episode("11", path("aaaaaaaaaaa"), offset=125_400)

    async def go() -> dict[str, int]:
        async with plex_client.Plex(cfg) as p:
            return await plex_sync.sync_watch(p, cfg)

    run(go())
    with session_scope() as s:
        assert s.exec(select(Video.view_offset)).one() == 125


def test_overview(library: TestClient) -> None:
    r = library.get("/api/overview")
    assert r.status_code == 200
    o = r.json()
    assert o["channels"] == 1
    assert o["downloaded"] == 4
    assert o["new_this_week"] >= 1
    assert o["pending_requests"] == 0
    assert o["plex"] is None
    assert isinstance(o["problems"], list)


COOKIE = ".youtube.com\tTRUE\t/\tTRUE\t{exp}\t{name}\tv"


def test_cookie_expiry_reads_sign_in_cookies_only() -> None:
    soon = int(datetime(2027, 1, 1, tzinfo=UTC).timestamp())
    later = int(datetime(2027, 6, 1, tzinfo=UTC).timestamp())
    text = "\n".join(
        [
            "# Netscape HTTP Cookie File",
            COOKIE.format(exp=later, name="SID"),
            "#HttpOnly_" + COOKIE.format(exp=soon, name="__Secure-3PSID"),
            COOKIE.format(exp=1, name="PREF").replace("\t1\t", "\t100\t"),  # not sign-in
            COOKIE.format(exp=0, name="HSID"),  # session cookie: no date
            ".google.com\tTRUE\t/\tTRUE\t50\tSID\tv",
        ]
    )
    assert cookies.sign_in_expiry(text) == datetime(2027, 1, 1, tzinfo=UTC)
    assert cookies.sign_in_expiry(COOKIE.format(exp=soon, name="PREF")) is None


@pytest.mark.parametrize(
    ("days", "message"),
    [(-1, "have expired"), (5, "expire in 5 days"), (30, None)],
)
def test_cookie_expiry_health(db: Env, days: int, message: str | None) -> None:
    exp = int((utcnow() + timedelta(days=days, hours=1)).timestamp())
    db.cookies_path.write_text(COOKIE.format(exp=exp, name="SID"))
    with session_scope() as s:
        checks = [
            c for c in health.run_checks(s, scheduler_running=True) if c["source"] == "cookies"
        ]
    assert [m for c in checks if message and message in (m := c["message"])] or (
        not message and not checks
    )
    assert all(c["level"] == "warning" for c in checks)


def test_channel_card_stats_and_hide_skipped(library: TestClient) -> None:
    c = library
    with session_scope() as s:
        s.add(
            Video(
                id="fffffffffff",
                channel_id=CID,
                title="Skipped but newest",
                status=VideoStatus.SKIPPED,
                published_at=utcnow(),
            )
        )
    ch = c.get(f"/api/channels/{CID}").json()
    assert ch["latest_video_id"] == "aaaaaaaaaaa"
    assert ch["unwatched"] == 3  # bbbb was watched in Plex
    assert ch["last_seen_upload"] > ch["last_upload"]
    assert [x["latest_video_id"] for x in c.get("/api/channels").json()] == ["aaaaaaaaaaa"]

    every = c.get(f"/api/channels/{CID}/videos").json()["items"]
    kept = c.get(f"/api/channels/{CID}/videos?hide_skipped=true").json()["items"]
    assert "fffffffffff" in [v["id"] for v in every]
    assert "fffffffffff" not in [v["id"] for v in kept]
    assert len(kept) == len(every) - 1


def test_list_all_files_back_catalogue_without_queueing(
    library: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from ytarr.services import channels as channel_svc

    newest = (utcnow() + timedelta(hours=1)).strftime("%Y%m%d")

    async def fake_run_op(op: str, **kw: object) -> object:
        assert op == "list_tab" and kw["limit"] is None  # the whole channel
        if kw["tab"] != "videos":
            return {"entries": [], "missing_tab": False}
        return {
            "entries": [
                {"id": "fffffffffff", "title": "Brand new", "upload_date": newest},
                {"id": "ggggggggggg", "title": "From 2015", "upload_date": "20150101"},
                {"id": "aaaaaaaaaaa", "title": "Building a workbench"},
            ],
            "missing_tab": False,
        }

    monkeypatch.setattr("ytarr.services.channels.run_op", fake_run_op)
    run(channel_svc.list_catalog(CID))

    with session_scope() as s:
        old, new, have = (s.get(Video, i) for i in ("ggggggggggg", "fffffffffff", "aaaaaaaaaaa"))
        assert (
            old and old.status == VideoStatus.SKIPPED and old.skip_reason == "before subscription"
        )
        assert new and new.status == VideoStatus.QUEUED  # a real new upload still downloads
        assert have and have.status == VideoStatus.DOWNLOADED
        ch = s.get(Channel, CID)
        assert ch and ch.listed_all_at is not None
    assert not channel_svc.LISTING_ALL

    missing = library.get(f"/api/channels/{CID}/videos", params={"missing": True})
    assert set(ids(missing)) == {"eeeeeeeeeee", "fffffffffff", "ggggggggggg"}
    assert library.get(f"/api/channels/{CID}").json()["listing_all"] is False


def test_list_all_needs_first_sync(library: TestClient) -> None:
    with session_scope() as s:
        ch = s.get(Channel, CID)
        assert ch
        ch.initial_sync_done = False
        s.add(ch)
    assert library.post(f"/api/channels/{CID}/list-all").status_code == 409
