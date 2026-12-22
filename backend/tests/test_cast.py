"""Casting: signed links a TV can open without the session cookie."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tests.conftest import CID
from tests.test_api import client  # noqa: F401  (fixture)
from tests.test_videos import library  # noqa: F401  (fixture)
from ytarr.api import cast
from ytarr.config import Env
from ytarr.db.models import Video
from ytarr.db.session import session_scope


def test_cast_link_works_without_the_session(library: TestClient, env: Env) -> None:  # noqa: F811
    rel = f"YouTube/{CID}/aaaaaaaaaaa"
    (env.media_dir / f"{rel}.en.srt").write_text("1\n00:00:01,500 --> 00:00:02,000\nHi\n")
    with session_scope() as s:
        v = s.get(Video, "aaaaaaaaaaa")
        assert v
        v.files = [*v.files, f"{rel}.en.srt"]
        s.add(v)
    link = library.post("/api/videos/aaaaaaaaaaa/cast").json()
    assert link["content_type"] == "video/mp4"
    assert link["warning"] is None

    library.cookies.clear()  # the TV has no session
    assert library.get("/api/videos/aaaaaaaaaaa/stream").status_code == 401
    r = library.get(link["stream_url"], headers={"Range": "bytes=2-5"})
    assert r.status_code == 206
    assert r.content == b"xxxx"
    assert r.headers["access-control-allow-origin"] == "*"
    sub = library.get(link["subtitles"][0]["url"])
    assert sub.text.startswith("WEBVTT")
    assert sub.headers["access-control-allow-origin"] == "*"
    thumb = library.get(link["thumb_url"], follow_redirects=False)
    assert thumb.status_code == 307  # no local thumbnail: YouTube's
    assert library.post("/api/videos/aaaaaaaaaaa/cast").status_code == 401


def test_cast_links_refused_when_forged_expired_or_user_gone(
    library: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    link = library.post("/api/videos/aaaaaaaaaaa/cast").json()
    token = link["stream_url"].split("/")[3]
    assert library.get(f"/api/cast/{token}x/stream").status_code == 403
    assert library.get(f"/api/cast/{cast.make_token('aaaaaaaaaaa', 999)}/stream").status_code == 403
    monkeypatch.setattr(cast, "CAST_FOR", -1)
    assert library.get(link["stream_url"]).status_code == 403


def test_cast_refuses_mkv_and_warns_about_codecs(
    library: TestClient,  # noqa: F811
    env: Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cast, "video_codec", lambda p: "av1")
    assert "older Chromecasts" in library.post("/api/videos/aaaaaaaaaaa/cast").json()["warning"]
    monkeypatch.setattr(cast, "video_codec", lambda p: "h264")
    assert library.post("/api/videos/aaaaaaaaaaa/cast").json()["warning"] is None

    rel = f"YouTube/{CID}/aaaaaaaaaaa.mkv"
    (env.media_dir / rel).write_bytes(b"x")
    with session_scope() as s:
        v = s.get(Video, "aaaaaaaaaaa")
        assert v
        v.file_path = rel
        s.add(v)
    assert library.get("/api/videos/aaaaaaaaaaa").json()["container"] == "mkv"
    assert library.post("/api/videos/aaaaaaaaaaa/cast").status_code == 409
    assert library.post("/api/videos/eeeeeeeeeee/cast").status_code == 404  # not downloaded
