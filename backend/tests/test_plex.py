"""Plex: scans, watch state, the "Leaving soon" collection, the metadata provider and settings."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from tests.conftest import CID
from tests.test_api import _login, client  # noqa: F401  (fixture)
from tests.test_cleanup import NOW, cond, dl, rule, tree
from ytarr.config import Env
from ytarr.db.models import Channel, Video, VideoStatus
from ytarr.db.session import session_scope
from ytarr.plex import changes, config
from ytarr.plex import client as plex_client
from ytarr.plex import sync as plex_sync
from ytarr.plex.config import PlexSettings
from ytarr.services import cleanup


class FakePlex:
    """Just enough of Plex Media Server for YTarr's calls, recording what it was asked."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.episodes: list[dict[str, Any]] = []
        self.collections: dict[str, dict[str, Any]] = {}
        self.next_key = 100
        self.token_required: str | None = None
        self.providers: list[dict[str, Any]] = []
        self.agents: list[dict[str, Any]] = []
        self.history: list[dict[str, Any]] = []  # {"accountID", "ratingKey", "viewedAt"}

    def episode(
        self, key: str, path: str, views: int = 0, last: int | None = None, offset: int = 0
    ) -> None:
        self.episodes.append(
            {
                "ratingKey": key,
                "viewCount": views or None,
                "lastViewedAt": last,
                "viewOffset": offset or None,
                "Media": [{"Part": [{"file": path}]}],
            }
        )

    def __call__(self, req: httpx.Request) -> httpx.Response:
        p, q = req.url.path, req.url.params
        self.calls.append(f"{req.method} {p}" + (f"?path={q['path']}" if "path" in q else ""))
        if self.token_required and req.headers.get("X-Plex-Token") != self.token_required:
            return httpx.Response(401)
        mc: dict[str, Any] = {}
        if p == "/":
            mc = {"friendlyName": "Test Plex", "version": "1.43", "machineIdentifier": "m1"}
        elif p == "/library/sections":
            mc = {
                "Directory": [
                    {"key": "1", "title": "Movies", "type": "movie", "Location": []},
                    {
                        "key": "2",
                        "title": "YouTube",
                        "type": "show",
                        "Location": [{"path": "/tv"}, {"path": "/data/YouTube"}],
                    },
                ]
            }
        elif p.endswith("/refresh"):
            pass
        elif p in ("/:/progress", "/:/scrobble"):
            self.calls[-1] += f" key={q['key']}" + (f" time={q['time']}" if "time" in q else "")
        elif p == "/media/providers/metadata" and req.method == "POST":
            self.providers.append(
                {"id": 7, "identifier": "tv.plex.agents.custom.ytarr", "uri": q["uri"]}
            )
        elif p == "/media/providers/metadata":
            mc = {"MetadataAgentProvider": self.providers}
        elif m := re.fullmatch(r"/media/providers/metadata/(\d+)", p):
            next(x for x in self.providers if x["id"] == int(m.group(1)))["uri"] = q["uri"]
        elif p == "/media/providers/metadata/group" and req.method == "POST":
            self.agents.append({"title": q["title"], "primaryIdentifier": q["primaryIdentifier"]})
        elif p == "/media/providers/metadata/group":
            mc = {"MetadataAgentProviderGroup": self.agents}
        elif p == "/library/sections/2/all":
            start, size = int(q["X-Plex-Container-Start"]), int(q["X-Plex-Container-Size"])
            mc = {"totalSize": len(self.episodes), "Metadata": self.episodes[start : start + size]}
        elif p == "/status/sessions/history/all":
            assert q["librarySectionID"] == "2"
            rows = [
                h
                for h in self.history
                if h["accountID"] == int(q["accountID"]) and h["viewedAt"] > int(q["viewedAt>"])
            ]
            rows.sort(key=lambda h: -h["viewedAt"])
            start, size = int(q["X-Plex-Container-Start"]), int(q["X-Plex-Container-Size"])
            mc = {"totalSize": len(rows), "Metadata": rows[start : start + size]}
        elif p == "/library/sections/2/collections":
            mc = {
                "Metadata": [
                    {"ratingKey": k, "title": c["title"]} for k, c in self.collections.items()
                ]
            }
        elif m := re.fullmatch(r"/library/collections/(\w+)/children", p):
            items = self.collections[m.group(1)]["items"]
            mc = {"Metadata": [{"ratingKey": i} for i in sorted(items)]}
        elif p == "/library/collections" and req.method == "POST":
            key = str(self.next_key)
            self.next_key += 1
            self.collections[key] = {"title": q["title"], "items": _keys(q["uri"])}
            mc = {"Metadata": [{"ratingKey": key}]}
        elif m := re.fullmatch(r"/library/collections/(\w+)/items", p):
            self.collections[m.group(1)]["items"] |= _keys(q["uri"])
        elif m := re.fullmatch(r"/library/collections/(\w+)/items/(\w+)", p):
            self.collections[m.group(1)]["items"].discard(m.group(2))
        elif m := re.fullmatch(r"/library/collections/(\w+)", p):
            del self.collections[m.group(1)]
        else:
            return httpx.Response(404)
        return httpx.Response(200, json={"MediaContainer": mc})


def _keys(uri: str) -> set[str]:
    assert uri.startswith("server://m1/com.plexapp.plugins.library/library/metadata/")
    return set(uri.rsplit("/", 1)[1].split(","))


@pytest.fixture
def plex(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakePlex]:
    fake = FakePlex()
    monkeypatch.setattr(plex_client, "transport", httpx.MockTransport(fake))
    yield fake


def configure(**kw: Any) -> PlexSettings:
    with session_scope() as s:
        cfg = config.load(s).model_copy(
            update={
                "enabled": True,
                "url": "http://plex:32400",
                "section_id": "2",
                "library_path": "/data/YouTube",
            }
            | kw
        )
        config.save(s, cfg)
    return cfg


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def path(vid: str) -> str:
    return (
        f"/data/YouTube/Blender [youtube-{CID}]/Season 2026/Blender - s2026e010101 - T [{vid}].mp4"
    )


# Scans


def test_changed_files_scan_their_channel_folder_once(channel: Channel, plex: FakePlex) -> None:
    configure()
    changes.take()
    folder = f"YouTube/Blender [youtube-{CID}]"
    changes.touched(f"{folder}/Season 2026/a [aaaaaaaaaaa].mp4")
    changes.touched(f"{folder}/Season 2025/b [bbbbbbbbbbb].mp4")
    changes.touched("elsewhere/c.mp4")  # outside the library: ignored
    run(plex_sync.flush())
    assert plex.calls == [
        f"GET /library/sections/2/refresh?path=/data/YouTube/Blender [youtube-{CID}]"
    ]
    plex.calls.clear()
    run(plex_sync.flush())  # nothing new: no calls
    assert plex.calls == []


def test_nothing_is_sent_until_plex_is_configured(channel: Channel, plex: FakePlex) -> None:
    changes.touched(f"YouTube/Blender [youtube-{CID}]/x.mp4")
    run(plex_sync.flush())
    assert plex.calls == []


def test_plex_folder_mapping() -> None:
    cfg = PlexSettings(library_path="D:\\Media\\YouTube")
    assert plex_sync.plex_folder(cfg, "YouTube", "YouTube/Chan/Season 1/x.mp4") == (
        "D:\\Media\\YouTube\\Chan"
    )
    cfg = PlexSettings(library_path="/mnt/yt/")
    assert cfg.library_path == "/mnt/yt"
    assert plex_sync.plex_folder(cfg, "media/YouTube", "media/YouTube/Chan/x.mp4") == "/mnt/yt/Chan"
    assert plex_sync.plex_folder(cfg, "YouTube", "Other/Chan/x.mp4") is None


def test_downloads_and_deletes_note_changes(env: Env, channel: Channel) -> None:
    from ytarr.services import library, videos

    changes.take()
    dl(env, "aaaaaaaaaaa", 5)
    with session_scope() as s:
        v = s.get(Video, "aaaaaaaaaaa")
        assert v
        videos.apply(s, v, videos.Action.DELETE)
    paths, leaving = changes.take()
    assert paths == {f"YouTube/{CID}/aaaaaaaaaaa.mp4"}
    assert leaving  # a delete can take a video off "Leaving soon"
    assert library.delete_paths([]) == 0


# Watch state


def test_watch_sync_matches_by_video_id(env: Env, channel: Channel, plex: FakePlex) -> None:
    cfg = configure()
    dl(env, "aaaaaaaaaaa", 5)
    dl(env, "bbbbbbbbbbb", 4)
    dl(env, "ccccccccccc", 3, plex_rating_key="9", plex_views=2)  # no longer in Plex
    last = int((NOW - timedelta(days=3)).timestamp())
    plex.episode("11", path("aaaaaaaaaaa"), views=2, last=last)
    plex.episode("12", path("bbbbbbbbbbb"))
    plex.episode("13", "/data/YouTube/other/no id here.mp4")
    monkey_page = plex_client.PAGE
    plex_client.PAGE = 2  # exercise paging
    try:

        async def go() -> dict[str, int]:
            async with plex_client.Plex(cfg) as p:
                return await plex_sync.sync_watch(p, cfg)

        res = run(go())
    finally:
        plex_client.PAGE = monkey_page
    assert res == {"matched": 2, "watched": 1, "changed": 3}
    with session_scope() as s:
        a, b, c = (s.get(Video, i) for i in ("aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc"))
        assert a and b and c
        assert (a.plex_rating_key, a.plex_views, a.plex_last_viewed_at) == (
            "11",
            2,
            NOW - timedelta(days=3),
        )
        assert (b.plex_rating_key, b.plex_views, b.plex_last_viewed_at) == ("12", 0, None)
        assert (c.plex_rating_key, c.plex_views) == (None, None)


def test_rules_use_watch_state(env: Env, channel: Channel) -> None:
    dl(env, "aaaaaaaaaaa", 30, plex_views=1, plex_last_viewed_at=NOW - timedelta(days=10))
    dl(env, "bbbbbbbbbbb", 30, plex_views=0)
    dl(env, "ccccccccccc", 30)  # not in Plex yet: never matches
    rid = rule(tree(cond("plex_watched", "is", True), cond("plex_watched_days", "gt", 7)))
    unwatched = rule(tree(cond("plex_watched", "is", False)), dry_run=True)
    with session_scope() as s:
        cleanup.run(s, now=NOW)
    with session_scope() as s:
        assert {v.id for v in s.exec(select(Video).where(Video.status == VideoStatus.DELETED))} == {
            "aaaaaaaaaaa"
        }
        r = s.get(cleanup.RuleGroup, unwatched)
        assert r and r.last_matched == 1
    assert rid


# Collection


def test_leaving_collection_follows_marks(env: Env, channel: Channel, plex: FakePlex) -> None:
    cfg = configure()
    dl(env, "aaaaaaaaaaa", 30, plex_rating_key="11")
    dl(env, "bbbbbbbbbbb", 20, plex_rating_key="12")
    dl(env, "ccccccccccc", 10)  # not in Plex yet: left out

    async def sync() -> str:
        async with plex_client.Plex(cfg) as p:
            return await plex_sync.sync_collection(p, cfg)

    assert run(sync()) == "nothing leaving"
    rid = rule(tree(cond("age_days", "gt", 5)), grace_days=7)
    with session_scope() as s:
        cleanup.run(s, now=NOW)
    assert run(sync()) == "collection created with 2"
    ((key, coll),) = plex.collections.items()
    assert coll == {"title": "Leaving Soon", "items": {"11", "12"}}

    with session_scope() as s:
        r = s.get(cleanup.RuleGroup, rid)
        assert r
        r.conditions = tree(cond("age_days", "gt", 25))
        s.add(r)
    with session_scope() as s:
        cleanup.run(s, now=NOW)
    assert run(sync()) == "collection 1 (+0 -1)"
    assert plex.collections[key]["items"] == {"11"}

    with session_scope() as s:
        s.delete(s.get(cleanup.RuleGroup, rid))
    with session_scope() as s:
        cleanup.run(s, now=NOW)
    assert run(sync()) == "collection emptied"
    assert plex.collections == {}


def test_scheduled_sync_records_job(env: Env, channel: Channel, plex: FakePlex) -> None:
    from ytarr.services import jobs

    configure()
    dl(env, "aaaaaaaaaaa", 5)
    plex.episode("11", path("aaaaaaaaaaa"), views=1)
    run(plex_sync.scheduled_sync())
    last = jobs.last_runs()["plex_sync"]
    assert last["ok"], last
    assert last["summary"] == "1 videos in Plex, 1 watched; nothing leaving"

    plex.token_required = "secret"
    with pytest.raises(plex_client.PlexError, match="401"):
        run(plex_sync.scheduled_sync())
    assert not jobs.last_runs()["plex_sync"]["ok"]


# Metadata provider


@pytest.fixture
def provider(client: TestClient) -> tuple[TestClient, str]:  # noqa: F811
    _login(client)
    url = client.get("/api/plex").json()["provider_url"]
    client.post("/api/auth/logout")  # Plex has no session; the token in the URL is enough
    return client, url.split("/plex-provider/", 1)[1]


def seed_library(env: Env) -> None:
    with session_scope() as s:
        s.add(
            Channel(
                id=CID,
                name="Blender",
                description="Free and open source 3D",
                folder_name=f"Blender [youtube-{CID}]",
            )
        )
    folder = env.media_dir / "YouTube" / f"Blender [youtube-{CID}]"
    folder.mkdir(parents=True)
    (folder / "show.jpg").write_bytes(b"poster")
    for i, (vid, season, ep) in enumerate(
        [("aaaaaaaaaaa", 2025, 123101), ("bbbbbbbbbbb", 2026, 10101), ("ccccccccccc", 2026, 10201)]
    ):
        thumb = f"YouTube/Blender [youtube-{CID}]/Season {season}/x [{vid}].jpg"
        (env.media_dir / thumb).parent.mkdir(parents=True, exist_ok=True)
        (env.media_dir / thumb).write_bytes(b"thumb")
        dl(
            env,
            vid,
            30 - i,
            season=season,
            episode=ep,
            duration=90,
            description=f"About {vid}",
            files=[thumb],
        )
    dl(env, "ddddddddddd", 1, season=2026, episode=10301, status=VideoStatus.DELETED)


def test_provider_requires_its_token(env: Env, provider: tuple[TestClient, str]) -> None:
    c, token = provider
    assert c.get("/plex-provider/wrong").status_code == 404
    assert c.get(f"/plex-provider/{token}x/library/metadata/c-{CID}").status_code == 404
    root = c.get(f"/plex-provider/{token}").json()["MediaProvider"]
    assert root["identifier"] == "tv.plex.agents.custom.ytarr"
    assert [t["type"] for t in root["Types"]] == [2, 3, 4]
    assert {f["type"] for f in root["Feature"]} == {"metadata", "match"}


def test_provider_matches(env: Env, provider: tuple[TestClient, str]) -> None:
    c, token = provider
    seed_library(env)
    base = f"/plex-provider/{token}/library/metadata"

    def match(**body: Any) -> list[dict[str, Any]]:
        r = c.post(f"{base}/matches", json=body)
        assert r.status_code == 200, r.text
        mc = r.json()["MediaContainer"]
        assert mc["identifier"] == "tv.plex.agents.custom.ytarr"
        return mc["Metadata"]

    ep = match(
        type=4, grandparentTitle="Blender", filename="Blender/Season 2026/x [bbbbbbbbbbb].mp4"
    )
    assert [m["ratingKey"] for m in ep] == ["v-bbbbbbbbbbb"]
    e = ep[0]
    assert (e["title"], e["index"], e["parentIndex"], e["duration"]) == (
        "Video bbbbbbbbbbb",
        10101,
        2026,
        90000,
    )
    assert e["grandparentRatingKey"] == f"c-{CID}" and e["parentRatingKey"] == f"s-2026-{CID}"
    assert e["thumb"].endswith(f"/plex-provider/{token}/images/v/bbbbbbbbbbb.jpg")
    assert e["guid"] == "tv.plex.agents.custom.ytarr://episode/v-bbbbbbbbbbb"

    # No file name: season and episode numbers
    assert [
        m["ratingKey"]
        for m in match(type=4, grandparentTitle="blender", parentIndex=2026, index=10201)
    ] == ["v-ccccccccccc"]
    assert match(type=4, grandparentTitle="Blender", parentIndex=2026, index=10301) == []  # deleted
    assert [
        m["ratingKey"] for m in match(type=4, grandparentTitle="Blender", date="2026-11-20")
    ] == ["v-aaaaaaaaaaa"]

    # Shows: by the channel id in the folder name, else by title
    show = match(
        type=2,
        title="Blender",
        filename=f"Blender [youtube-{CID}]/Season 2026/x.mp4",
        includeChildren=1,
    )
    assert show[0]["ratingKey"] == f"c-{CID}"
    assert [s["index"] for s in show[0]["Children"]["Metadata"]] == [2025, 2026]
    assert show[0]["summary"] == "Free and open source 3D"
    assert show[0]["thumb"].endswith(f"/images/c/{CID}/show.jpg") and "art" not in show[0]
    assert [m["ratingKey"] for m in match(type=2, title="BLENDER!")] == [f"c-{CID}"]
    assert match(type=2, title="Blend") == []
    assert [m["ratingKey"] for m in match(type=2, title="Blend", manual=1)] == [f"c-{CID}"]

    season = match(type=3, parentTitle="Blender", index=2026, includeChildren=1)
    assert [e["ratingKey"] for e in season[0]["Children"]["Metadata"]] == [
        "v-bbbbbbbbbbb",
        "v-ccccccccccc",
    ]
    assert match(type=3, parentTitle="Blender", index=1999) == []
    assert c.post(f"{base}/matches", json={"type": 1}).status_code == 400


def test_provider_metadata_children_and_images(env: Env, provider: tuple[TestClient, str]) -> None:
    c, token = provider
    seed_library(env)
    base = f"/plex-provider/{token}/library/metadata"
    show = c.get(f"{base}/c-{CID}").json()["MediaContainer"]["Metadata"][0]
    assert show["type"] == "show" and "Children" not in show
    assert show["originallyAvailableAt"] == (NOW - timedelta(days=30)).date().isoformat()

    kids = c.get(f"{base}/c-{CID}/children").json()["MediaContainer"]
    assert [k["ratingKey"] for k in kids["Metadata"]] == [f"s-2025-{CID}", f"s-2026-{CID}"]

    page = c.get(
        f"{base}/c-{CID}/grandchildren",
        headers={"X-Plex-Container-Start": "1", "X-Plex-Container-Size": "1"},
    ).json()["MediaContainer"]
    assert (page["totalSize"], page["offset"], page["size"]) == (3, 1, 1)
    assert page["Metadata"][0]["ratingKey"] == "v-bbbbbbbbbbb"

    season = c.get(f"{base}/s-2026-{CID}/children?X-Plex-Container-Size=5").json()["MediaContainer"]
    assert season["totalSize"] == 2
    ep = c.get(f"{base}/v-aaaaaaaaaaa").json()["MediaContainer"]["Metadata"][0]
    assert ep["summary"] == "About aaaaaaaaaaa"
    assert c.get(f"{base}/v-ddddddddddd").status_code == 404  # deleted
    assert c.get(f"{base}/nope").status_code == 404
    assert c.get(f"{base}/v-aaaaaaaaaaa/children").status_code == 404
    assert c.get(f"{base}/c-{CID}/extras").json()["MediaContainer"]["size"] == 0

    imgs = c.get(f"{base}/c-{CID}/images").json()["MediaContainer"]["Image"]
    assert [i["type"] for i in imgs] == ["coverPoster"]
    assert c.get(imgs[0]["url"].split("testserver", 1)[1]).content == b"poster"
    assert c.get(f"/plex-provider/{token}/images/v/aaaaaaaaaaa.jpg").content == b"thumb"
    assert c.get(f"/plex-provider/{token}/images/c/{CID}/background.jpg").status_code == 404
    assert c.get(f"/plex-provider/{token}/images/c/{CID}/..%2Fsecret.jpg").status_code == 404


# Settings API


def test_settings_api(env: Env, client: TestClient, plex: FakePlex) -> None:  # noqa: F811
    assert client.get("/api/plex").status_code == 401
    _login(client)
    first = client.get("/api/plex").json()
    assert first["enabled"] is False and first["token_set"] is False
    assert "token" not in first and "provider_token" not in first
    assert first["provider_url"].startswith("http://testserver/plex-provider/")
    assert client.get("/api/plex").json()["provider_url"] == first["provider_url"]  # stable

    plex.token_required = "tok123456"
    bad = client.post("/api/plex/test", json={"url": "plex:32400", "token": "wrong"})
    assert bad.status_code == 502 and "401" in bad.json()["detail"]
    ok = client.post("/api/plex/test", json={"url": "plex:32400", "token": "tok123456"}).json()
    assert ok["server"]["name"] == "Test Plex"
    assert ok["sections"] == [
        {
            "id": "2",
            "title": "YouTube",
            "type": "show",
            "agent": None,
            "locations": ["/tv", "/data/YouTube"],
            "library_path": "/data/YouTube",
        }
    ]

    r = client.put("/api/plex", json={"enabled": True, "url": "plex:32400"})
    assert r.status_code == 422  # no library chosen
    body = {
        "enabled": True,
        "url": "plex:32400",
        "token": "tok123456",
        "section_id": "2",
        "library_path": "/data/YouTube/",
    }
    saved = client.put("/api/plex", json=body).json()
    assert saved["configured"] and saved["token_set"]
    assert (saved["url"], saved["library_path"]) == ("http://plex:32400", "/data/YouTube")
    # Omitting the token keeps it: the stored one is used for the test call
    assert client.post("/api/plex/test", json={"url": "plex:32400"}).status_code == 200
    client.put("/api/plex", json={"sync_minutes": 30})
    with session_scope() as s:
        assert config.load(s).token == "tok123456"

    # Turning Plex off forgets watch state, so rules can't act on stale data
    with session_scope() as s:
        s.add(Video(id="aaaaaaaaaaa", channel_id=CID, plex_views=3, plex_rating_key="1"))
        s.add(Channel(id=CID, name="B", folder_name="B"))
    assert client.put("/api/plex", json={"enabled": False}).json()["configured"] is False
    with session_scope() as s:
        v = s.get(Video, "aaaaaaaaaaa")
        assert v and v.plex_views is None and v.plex_rating_key is None

    old = first["provider_url"]
    assert client.post("/api/plex/provider/regenerate").json()["provider_url"] != old
    assert client.get("/api/system/jobs").status_code == 200


def test_plex_tv_pin_sign_in(env: Env, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    polls = iter([{"authToken": None}, {"authToken": "plextvtoken"}])

    def tv(req: httpx.Request) -> httpx.Response:
        assert req.url.host == "plex.tv"
        assert req.headers["X-Plex-Product"] == "YTarr" and "X-Plex-Token" not in req.headers
        if req.method == "POST":
            return httpx.Response(201, json={"id": 7, "code": "abcd"})
        return httpx.Response(200, json=next(polls))

    monkeypatch.setattr(plex_client, "transport", httpx.MockTransport(tv))
    _login(client)
    pin = client.post("/api/plex/pin").json()
    assert pin["id"] == 7
    assert pin["auth_url"].startswith("https://app.plex.tv/auth#?clientID=")
    assert "code=abcd" in pin["auth_url"]
    assert client.get("/api/plex/pin/7").json() == {"done": False}
    assert client.get("/api/plex/pin/7").json() == {"done": True}
    assert client.get("/api/plex").json()["token_set"] is True
    with session_scope() as s:
        assert config.load(s).token == "plextvtoken"
    assert "plextvtoken" not in json.dumps(client.get("/api/plex").json())


def test_install_provider_in_plex(env: Env, client: TestClient, plex: FakePlex) -> None:  # noqa: F811
    _login(client)
    assert client.post("/api/plex/provider/install").status_code == 422  # not connected
    client.put("/api/plex", json={"url": "plex:32400", "ytarr_url": "http://ytarr:8484/"})
    url = client.get("/api/plex").json()["provider_url"]
    assert url.startswith("http://ytarr:8484/plex-provider/")
    assert client.post("/api/plex/provider/install").json() == {"agent": "YTarr"}
    assert plex.providers[0]["uri"] == url
    assert plex.agents == [{"title": "YTarr", "primaryIdentifier": "tv.plex.agents.custom.ytarr"}]
    # Again, after a new URL: the provider is re-pointed, no second agent
    client.post("/api/plex/provider/regenerate")
    assert client.post("/api/plex/provider/install").status_code == 200
    assert len(plex.providers) == 1 and len(plex.agents) == 1
    assert plex.providers[0]["uri"] == client.get("/api/plex").json()["provider_url"] != url
