"""Channels and playlists set to ignore watching: downloaded, but their watch state is unused."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from fastapi.testclient import TestClient

from tests.conftest import CID
from tests.test_api import client  # noqa: F401  (fixture)
from tests.test_cleanup import CID2, cond, dl, get, rule, tree
from tests.test_plex import FakePlex, configure, plex  # noqa: F401  (fixture)
from tests.test_videos import ids, library  # noqa: F401  (fixture)
from ytarr.config import Env
from ytarr.db.models import Channel, User, Video, utcnow
from ytarr.db.session import session_scope
from ytarr.services import cleanup, recommend

WATCHED = "bbbbbbbbbbb"
STARTED = "ccccccccccc"


def ignore(c: TestClient, on: bool = True) -> dict[str, Any]:
    r = c.patch(f"/api/channels/{CID}", json={"ignore_watching": on})
    assert r.status_code == 200, r.text
    return r.json()


def test_hidden_everywhere_and_restored_when_turned_off(library: TestClient, env: Env) -> None:  # noqa: F811
    c = library
    with session_scope() as s:
        s.add(Channel(id=CID2, name="Other", folder_name="Other"))
    dl(env, "zzzzzzzzzzz", 2, channel=CID2)

    assert c.get(f"/api/channels/{CID}").json()["ignore_watching"] is False
    r = ignore(c)
    assert r["ignore_watching"] is True and r["unwatched"] == 0
    assert ids(c.get("/api/videos?filter=unwatched")) == ["zzzzzzzzzzz"]
    assert ids(c.get("/api/videos?filter=continue")) == []
    assert c.get("/api/videos").json()["total"] == 5  # still in the library
    v = c.get(f"/api/videos/{WATCHED}").json()
    assert v["ignore_watching"] is True and v["plex_views"] is None
    assert c.get(f"/api/videos/{STARTED}").json()["view_offset"] is None
    assert c.get(f"/api/channels/{CID}/stats").json()["watched"] is None
    d = c.get("/api/stats?days=30").json()
    assert (d["totals"]["watched"], d["totals"]["tracked"], d["totals"]["videos"]) == (0, 1, 5)
    assert {t["id"]: t["watched"] for t in d["top_channels"]} == {CID: None, CID2: 0}

    assert ignore(c, False)["unwatched"] == 3
    assert ids(c.get("/api/videos?filter=continue")) == [STARTED]
    assert c.get(f"/api/videos/{WATCHED}").json()["plex_views"] == 1


def test_player_does_not_record_or_tell_plex(library: TestClient, plex: FakePlex) -> None:  # noqa: F811
    configure()
    with session_scope() as s:
        v = s.get(Video, STARTED)
        assert v
        v.plex_rating_key = "11"
        s.add(v)
    ignore(library)
    r = library.post(f"/api/videos/{STARTED}/progress", json={"position": 95, "duration": 100})
    assert r.json() == {"recorded": False}
    assert get(STARTED).view_offset == 120 and not get(STARTED).plex_views
    assert plex.calls == []


def test_watch_rules_never_match(library: TestClient) -> None:  # noqa: F811
    watched = tree(cond("plex_watched", "is", True))
    rule(watched, grace_days=7)
    cleanup.refresh_marks()
    assert get(WATCHED).leaving_at is not None
    ignore(library)  # takes the mark off straight away
    assert get(WATCHED).leaving_at is None
    ignore(library, False)
    assert get(WATCHED).leaving_at is not None


def test_left_out_of_up_next(library: TestClient) -> None:  # noqa: F811
    with session_scope() as s:
        for v in ("aaaaaaaaaaa", WATCHED):
            row = s.get(Video, v)
            assert row
            row.published_at = utcnow() - timedelta(days=1)
            s.add(row)
    user = User(username="sam", plex_watch={"channels": {CID: 1.0}, "watched": []})
    with session_scope() as s:
        assert recommend.up_next(s, user)
    ignore(library)
    with session_scope() as s:
        assert recommend.up_next(s, user) == []
