"""Members-only videos: skipped unless the channel is one you're a member of."""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from tests.conftest import CID
from tests.test_api import _login, client  # noqa: F401  (fixture)
from tests.test_phase2 import add, apply, get, set_channel
from ytarr.db.models import BackfillMode, Channel, VideoKind, VideoStatus
from ytarr.db.session import session_scope
from ytarr.services.channels import ingest
from ytarr.services.queue import DownloadQueue

VID = "mmmmmmmmmmm"
ERROR = {"type": "error", "message": "ERROR: Join this channel to get access to members-only"}


def listing(members: bool, **kw: Any) -> int:
    entry = {
        "id": VID,
        "title": "T",
        "timestamp": 1_790_000_000,
        "availability": "subscriber_only" if members else None,
    }
    with session_scope() as s:
        return ingest(s, CID, [("videos", entry)], **({"initial": False} | kw))


def state() -> tuple[VideoStatus, str | None]:
    v = get(VID)
    return v.status, v.skip_reason


SKIPPED = (VideoStatus.SKIPPED, "members only")
QUEUED = (VideoStatus.QUEUED, None)


def test_new_upload_is_skipped_unless_a_member(channel: Channel) -> None:
    assert listing(True) == 0
    assert state() == SKIPPED
    set_channel(member=True)
    assert apply() == 1
    assert state() == QUEUED
    set_channel(member=False)
    apply()
    assert state() == SKIPPED


def test_member_gets_new_uploads(channel: Channel) -> None:
    set_channel(member=True)
    assert listing(True) == 1
    assert state() == QUEUED


def test_backfill_leaves_them_out(channel: Channel) -> None:
    set_channel(backfill_mode=BackfillMode.ALL)
    assert listing(True, initial=True) == 0
    assert state() == SKIPPED


def test_queued_video_found_to_be_members_only(channel: Channel) -> None:
    add(VID, status=VideoStatus.QUEUED)
    listing(True)
    assert state() == SKIPPED


def test_manually_queued_video_is_left_alone(channel: Channel) -> None:
    add(VID, status=VideoStatus.QUEUED, priority=10)
    listing(True)
    apply()
    assert state() == QUEUED


def test_made_public_later(channel: Channel) -> None:
    listing(True)
    assert listing(False) == 1
    assert state() == QUEUED


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        (BackfillMode.NONE, (VideoStatus.SKIPPED, "before subscription")),
        (BackfillMode.ALL, QUEUED),
    ],
)
def test_old_video_made_public_follows_backfill(
    channel: Channel, mode: BackfillMode, expected: tuple[VideoStatus, str | None]
) -> None:
    set_channel(backfill_mode=mode)
    listing(True, initial=True)
    listing(False)
    assert state() == expected


async def test_unmarked_video_is_skipped_after_one_attempt(
    channel: Channel, tmp_path: Path
) -> None:
    add(VID, status=VideoStatus.DOWNLOADING, backlog=False)
    await DownloadQueue()._handle(VID, ERROR, tmp_path)
    assert state() == SKIPPED and get(VID).error is None
    assert listing(False) == 0  # listings that never marked it don't bring it back
    apply()
    assert state() == SKIPPED
    set_channel(member=True)
    assert apply() == 1


@pytest.mark.parametrize(("member", "priority"), [(True, 0), (False, 10)])
async def test_failure_is_shown_to_members_and_for_manual_downloads(
    channel: Channel, tmp_path: Path, member: bool, priority: int
) -> None:
    set_channel(member=member)
    add(VID, status=VideoStatus.DOWNLOADING, priority=priority)
    await DownloadQueue()._handle(VID, ERROR, tmp_path)
    v = get(VID)
    assert v.status == VideoStatus.FAILED and "Members-only" in (v.error or "")


def test_upcoming_members_only_stays_skipped_once_released(channel: Channel) -> None:
    add(VID, status=VideoStatus.SKIPPED, skip_reason="upcoming", kind=VideoKind.UPCOMING)
    assert listing(True) == 0
    assert state() == SKIPPED


def test_option_is_saved_and_previewed(client: TestClient) -> None:  # noqa: F811
    _login(client)
    assert client.post("/api/channels", json={"url": CID}).json()["member"] is False
    listing(True)
    r = client.patch(f"/api/channels/{CID}", json={"member": True}).json()
    assert r["member"] is True and r["changes"]["queue"] == 1
    r = client.patch(f"/api/channels/{CID}", json={"member": False}).json()
    assert r["member"] is False and r["changes"]["queue"] == 0


def test_migration_turns_automatic_failures_into_skips(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    err = "Members-only video (needs cookies from a member account)"
    with engine.begin() as c:
        c.execute(text("CREATE TABLE channel (id TEXT PRIMARY KEY)"))
        c.execute(
            text(
                "CREATE TABLE video (id TEXT PRIMARY KEY, status TEXT, skip_reason TEXT, "
                "error TEXT, attempts INTEGER, priority INTEGER)"
            )
        )
        for vid, error, priority in (("auto", err, 0), ("manual", err, 10), ("other", "403", 0)):
            c.execute(
                text("INSERT INTO video VALUES (:i, 'FAILED', NULL, :e, 1, :p)"),
                {"i": vid, "e": error, "p": priority},
            )
        migration = importlib.import_module("ytarr.migrations.versions.0017_members_only")
        with Operations.context(MigrationContext.configure(c)):
            migration.upgrade()
        rows = c.execute(text("SELECT id, status, skip_reason FROM video ORDER BY id")).all()
    assert [tuple(r) for r in rows] == [
        ("auto", "SKIPPED", "members only"),
        ("manual", "FAILED", None),
        ("other", "FAILED", None),
    ]
