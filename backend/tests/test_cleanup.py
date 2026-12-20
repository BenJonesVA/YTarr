"""Cleanup rules: the condition schema, the engine, grace periods and the API."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlmodel import select

from tests.conftest import CID
from tests.test_api import _login, client  # noqa: F401  (fixture)
from ytarr.config import Env
from ytarr.db.models import (
    Channel,
    CleanupEvent,
    RuleGroup,
    Video,
    VideoKind,
    VideoStatus,
    utcnow,
)
from ytarr.db.session import session_scope
from ytarr.rules.schema import Group, RuleIn
from ytarr.services import cleanup, videos

NOW = datetime(2026, 12, 20, 12, tzinfo=UTC)
CID2 = "UC" + "b" * 22
GB = 1_000_000_000


def cond(prop: str, op: str, value: Any) -> dict[str, Any]:
    return {"type": "cond", "prop": prop, "op": op, "value": value}


def tree(*items: dict[str, Any], match: str = "all") -> dict[str, Any]:
    return {"type": "group", "match": match, "items": list(items)}


def dl(env: Env, vid: str, days_old: int, *, channel: str = CID, size: int = GB, **kw: Any) -> None:
    """A downloaded video with a real file, published ``days_old`` days before NOW."""
    rel = f"YouTube/{channel}/{vid}.mp4"
    p = env.media_dir / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x" * 10)
    data: dict[str, Any] = {
        "channel_id": channel,
        "title": f"Video {vid}",
        "status": VideoStatus.DOWNLOADED,
        "published_at": NOW - timedelta(days=days_old),
        "downloaded_at": NOW - timedelta(days=days_old),
        "file_path": rel,
        "files": [rel],
        "size_bytes": size,
    }
    data.update(kw)
    with session_scope() as s:
        s.add(Video(id=vid, **data))


def rule(conditions: dict[str, Any], **kw: Any) -> int:
    data: dict[str, Any] = {"name": "r", "dry_run": False, "grace_days": 0} | kw
    with session_scope() as s:
        r = RuleGroup(conditions=conditions, **data)
        s.add(r)
        s.flush()
        assert r.id
        return r.id


def run(*, delete: bool = True, now: datetime = NOW) -> cleanup.Result:
    with session_scope() as s:
        return cleanup.run(s, delete=delete, now=now)


def get(vid: str) -> Video:
    with session_scope() as s:
        v = s.get(Video, vid)
        assert v
        return v


def status(*vids: str) -> list[str]:
    return [get(v).status.value for v in vids]


@pytest.fixture
def two_channels(channel: Channel, monkeypatch: pytest.MonkeyPatch) -> None:
    with session_scope() as s:
        s.add(Channel(id=CID2, name="Other", folder_name="Other"))
    monkeypatch.setattr(cleanup, "disk_free", lambda s: 100 * GB)


# ---- schema ----


def test_schema_rejects_bad_conditions() -> None:
    ok = {"name": "x", "conditions": tree(cond("age_days", "gt", 30))}
    assert RuleIn.model_validate(ok).dry_run is True  # new rules start as dry runs
    bad = [
        tree(cond("nope", "gt", 1)),
        tree(cond("age_days", "contains", "x")),
        tree(cond("age_days", "gt", "30")),
        tree(cond("age_days", "gt", True)),
        tree(cond("age_days", "gt", -1)),
        tree(cond("title", "matches", "(")),
        tree(cond("is_short", "is", "yes")),
        tree(cond("channel", "in", [])),
        tree(),  # an empty group would match everything
        tree(tree(tree(tree(tree(cond("age_days", "gt", 1)))))),  # too deep
    ]
    for t in bad:
        with pytest.raises(ValidationError):
            RuleIn.model_validate({"name": "x", "conditions": t})
    with pytest.raises(ValidationError):
        RuleIn.model_validate(ok | {"name": "  "})


# ---- engine ----


def test_age_and_nested_any(env: Env, two_channels: None) -> None:
    dl(env, "old_video__", 100)
    dl(env, "old_short__", 100, kind=VideoKind.SHORT)
    dl(env, "new_short__", 2, kind=VideoKind.SHORT)
    dl(env, "new_video__", 2)
    dl(env, "undated____", 100, published_at=None, downloaded_at=None)
    rule(
        tree(
            cond("is_short", "is", True),
            cond("age_days", "gt", 30),
            match="all",
        )
    )
    rule(
        tree(
            cond("title", "contains", "VIDEO OLD"), cond("title", "matches", r"old_v"), match="any"
        )
    )
    res = run()
    assert res.deleted == 2
    assert status("old_video__", "old_short__", "new_short__", "new_video__", "undated____") == [
        "deleted",
        "deleted",
        "downloaded",
        "downloaded",
        "downloaded",  # unknown age never matches
    ]
    assert not (env.media_dir / f"YouTube/{CID}/old_short__.mp4").exists()
    v = get("old_short__")
    assert v.removed_reason == "rule: r" and v.files == [] and v.size_bytes == 0
    with session_scope() as s:
        ev = s.exec(select(CleanupEvent)).all()
    assert {e.video_id for e in ev} == {"old_video__", "old_short__"}
    assert {e.channel_name for e in ev} == {"Blender"}


def test_keep_newest_n_per_channel(env: Env, two_channels: None) -> None:
    for i in range(5):
        dl(env, f"a{i}_________"[:11], 10 - i)
        dl(env, f"b{i}_________"[:11], 10 - i, channel=CID2)
    rule(tree(cond("rank", "gt", 3)))
    run()
    a = status(*[f"a{i}_________"[:11] for i in range(5)])
    b = status(*[f"b{i}_________"[:11] for i in range(5)])
    assert a == b == ["deleted", "deleted", "downloaded", "downloaded", "downloaded"]


def test_channel_size_cap_deletes_oldest_until_under(env: Env, two_channels: None) -> None:
    for i in range(5):  # 5 GB in channel 1, 1 GB in channel 2
        dl(env, f"a{i}_________"[:11], 10 - i)
    dl(env, "b0_________", 50, channel=CID2)
    rule(tree(cond("channel_size_gb", "gt", 2.5)))
    run()
    assert status(*[f"a{i}_________"[:11] for i in range(5)]) == [
        "deleted",
        "deleted",
        "deleted",
        "downloaded",
        "downloaded",
    ]
    assert status("b0_________") == ["downloaded"]


def test_disk_free_target_is_global_oldest_first(
    env: Env, two_channels: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cleanup, "disk_free", lambda s: 1 * GB)
    dl(env, "a_oldest___", 30)
    dl(env, "b_middle___", 20, channel=CID2)
    dl(env, "a_newest___", 10)
    rule(tree(cond("disk_free_gb", "lt", 2.5)))
    run()
    assert status("a_oldest___", "b_middle___", "a_newest___") == [
        "deleted",
        "deleted",
        "downloaded",
    ]


def test_scope_pins_and_channel_property(env: Env, two_channels: None) -> None:
    dl(env, "a_________1", 100)
    dl(env, "a_pinned__1", 100, pinned=True)
    dl(env, "b_________1", 100, channel=CID2)
    rule(tree(cond("age_days", "gt", 30)), channel_ids=[CID])
    rule(tree(cond("channel", "not_in", [CID])))  # matches channel 2 only
    run()
    assert status("a_________1", "a_pinned__1", "b_________1") == [
        "deleted",
        "downloaded",
        "deleted",
    ]


def test_grace_period_marks_then_deletes(env: Env, two_channels: None) -> None:
    dl(env, "old________", 100)
    rid = rule(tree(cond("age_days", "gt", 30)), grace_days=7)
    res = run()
    assert (res.marked, res.deleted, res.leaving) == (1, 0, 1)
    assert res.summary() == "1 leaving soon (1 new)"
    v = get("old________")
    assert v.status == VideoStatus.DOWNLOADED
    assert v.leaving_at == NOW + timedelta(days=7) and v.leaving_rule_id == rid
    run(now=NOW + timedelta(days=3))  # still within the grace period; mark unchanged
    assert get("old________").leaving_at == NOW + timedelta(days=7)
    assert run(now=NOW + timedelta(days=7, seconds=1)).deleted == 1
    assert get("old________").status == VideoStatus.DELETED
    assert get("old________").leaving_at is None


def test_videos_that_stop_matching_or_get_pinned_lose_the_mark(
    env: Env, two_channels: None
) -> None:
    dl(env, "a__________", 100)
    dl(env, "b__________", 100)
    rid = rule(tree(cond("age_days", "gt", 30)), grace_days=7)
    run()
    with session_scope() as s:
        videos.apply(s, s.get(Video, "a__________"), videos.Action.PIN)  # type: ignore[arg-type]
    assert get("a__________").leaving_at is None
    with session_scope() as s:
        r = s.get(RuleGroup, rid)
        assert r
        r.conditions = tree(cond("age_days", "gt", 365))
        s.add(r)
    res = run(now=NOW + timedelta(days=30))
    assert res.unmarked == 1 and res.deleted == 0
    assert status("a__________", "b__________") == ["downloaded", "downloaded"]
    assert get("b__________").leaving_at is None


def test_dry_run_and_disabled_rules_change_nothing(env: Env, two_channels: None) -> None:
    dl(env, "old________", 100)
    dry = rule(tree(cond("age_days", "gt", 30)), dry_run=True)
    rule(tree(cond("age_days", "gt", 1)), enabled=False)
    res = run()
    assert res.deleted == res.marked == 0 and res.dry_run == {dry: 1}
    assert get("old________").leaving_at is None
    with session_scope() as s:
        r = s.get(RuleGroup, dry)
        assert r and r.last_matched == 1 and r.last_matched_bytes == GB


def test_overlapping_rules_share_the_disk_picture(env: Env, two_channels: None) -> None:
    for i in range(4):
        dl(env, f"a{i}_________"[:11], 10 - i)
    rule(tree(cond("rank", "gt", 3)))  # removes a0 (1 GB): channel now 3 GB
    rule(tree(cond("channel_size_gb", "gt", 2.5)))  # one more, not two
    run()
    assert status(*[f"a{i}_________"[:11] for i in range(4)]) == [
        "deleted",
        "deleted",
        "downloaded",
        "downloaded",
    ]


def test_mark_only_pass_never_deletes(env: Env, two_channels: None) -> None:
    dl(env, "old________", 100)
    rule(tree(cond("age_days", "gt", 30)), grace_days=0)
    res = run(delete=False)
    assert res.marked == 1 and res.deleted == 0
    assert get("old________").status == VideoStatus.DOWNLOADED


def test_refuses_to_run_when_media_is_unmounted(env: Env, two_channels: None) -> None:
    dl(env, "old________", 100)
    rule(tree(cond("age_days", "gt", 30)))
    for p in sorted(env.media_dir.rglob("*"), reverse=True):
        p.unlink() if p.is_file() else p.rmdir()
    with pytest.raises(cleanup.MediaUnavailable):
        run()
    assert get("old________").status == VideoStatus.DOWNLOADED


def test_group_tree_roundtrip() -> None:
    t = tree(cond("age_days", "gt", 30), tree(cond("is_short", "is", True), match="any"))
    assert Group.model_validate(t).model_dump() == t


# ---- API ----


def test_rules_api(client: TestClient, env: Env, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    _login(client)
    client.post("/api/channels", json={"url": CID})
    monkeypatch.setattr(cleanup, "disk_free", lambda s: 100 * GB)
    now = utcnow()
    for vid, days in (("old________", 100), ("new________", 1)):
        dl(env, vid, 0, published_at=now - timedelta(days=days), downloaded_at=now)

    props = client.get("/api/cleanup/properties").json()
    assert {p["id"] for p in props["properties"]} >= {"age_days", "rank", "disk_free_gb"}
    assert "gt" in props["operators"]["number"]

    body = {"name": "Old", "grace_days": 3, "conditions": tree(cond("age_days", "gt", 30))}
    p = client.post("/api/cleanup/preview", json=body).json()
    assert p["count"] == 1 and p["items"][0]["id"] == "old________"
    assert p["items"][0]["channel_name"] == "Blender"

    bad = client.post("/api/cleanup/rules", json=body | {"channel_ids": ["UCnope"]})
    assert bad.status_code == 422
    r = client.post("/api/cleanup/rules", json=body)
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    assert r.json()["dry_run"] is True and r.json()["leaving_count"] == 0  # dry run marks nothing

    r = client.put(f"/api/cleanup/rules/{rid}", json=body | {"dry_run": False}).json()
    assert r["leaving_count"] == 1 and r["leaving_bytes"] == GB
    leaving = client.get("/api/cleanup/leaving").json()
    assert leaving["count"] == 1 and leaving["items"][0]["rule_name"] == "Old"
    first = leaving["items"][0]["leaving_at"]

    # A shorter grace period restarts the countdown with the new length.
    client.put(f"/api/cleanup/rules/{rid}", json=body | {"dry_run": False, "grace_days": 1})
    assert client.get("/api/cleanup/leaving").json()["items"][0]["leaving_at"] < first

    assert client.post("/api/videos/old________/pin").json()["leaving_at"] is None
    assert client.get("/api/cleanup/leaving").json()["count"] == 0
    assert client.post("/api/videos/old________/unpin").json()["leaving_at"] is not None

    client.put(f"/api/cleanup/rules/{rid}", json=body | {"dry_run": False, "grace_days": 0})
    assert client.post("/api/system/jobs/cleanup/run").status_code == 202
    for _ in range(50):
        if client.get("/api/cleanup/events").json()["total_count"]:
            break
        import time

        time.sleep(0.05)
    ev = client.get("/api/cleanup/events").json()
    assert ev["total_count"] == 1 and ev["total_bytes"] == 10  # real bytes on disk
    assert ev["items"][0]["rule_name"] == "Old"

    assert client.delete(f"/api/cleanup/rules/{rid}").json() == {"ok": True}
    assert client.get(f"/api/cleanup/rules/{rid}").status_code == 404
    assert client.get("/api/cleanup/rules").json() == []
