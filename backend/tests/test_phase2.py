"""Channel option re-evaluation, video actions, imports, jobs and health."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from tests.conftest import CID
from ytarr.config import Env
from ytarr.db.models import BackfillMode, Channel, Video, VideoKind, VideoStatus, utcnow
from ytarr.db.session import session_scope
from ytarr.services import imports, jobs, videos
from ytarr.services import settings as settings_svc
from ytarr.services.channels import apply_changes, needs_deeper_listing, plan_changes
from ytarr.services.queue import DownloadQueue

OLD = datetime(2026, 1, 1, tzinfo=UTC)


def add(vid: str, **kw: object) -> None:
    # Default: an old video from the first listing. New uploads pass backlog=False.
    data: dict[str, object] = {
        "channel_id": CID,
        "title": f"T {vid}",
        "published_at": OLD,
        "backlog": True,
    }
    data.update(kw)
    with session_scope() as s:
        s.add(Video(id=vid, **data))


def get(vid: str) -> Video:
    with session_scope() as s:
        v = s.get(Video, vid)
        assert v
        return v


def set_channel(**kw: object) -> None:
    with session_scope() as s:
        ch = s.get(Channel, CID)
        assert ch
        for k, v in kw.items():
            setattr(ch, k, v)
        s.add(ch)


def apply() -> int:
    with session_scope() as s:
        return apply_changes(s, CID)


# ---- re-evaluating existing videos ----


def test_enabling_shorts_queues_only_new_shorts(channel: Channel) -> None:
    add(
        "new_short__",
        kind=VideoKind.SHORT,
        status=VideoStatus.SKIPPED,
        skip_reason="short",
        published_at=utcnow(),
        backlog=False,
    )
    add("old_short__", kind=VideoKind.SHORT, status=VideoStatus.SKIPPED, skip_reason="short")
    set_channel(include_shorts=True)
    assert apply() == 1
    assert get("new_short__").status == VideoStatus.QUEUED
    old = get("old_short__")
    assert old.status == VideoStatus.SKIPPED and old.skip_reason == "before subscription"


def test_undated_old_shorts_stay_skipped(channel: Channel) -> None:
    """Shorts listings carry no upload date; only the backlog flag says they're old."""
    add(
        "undated____",
        kind=VideoKind.SHORT,
        status=VideoStatus.SKIPPED,
        skip_reason="short",
        published_at=None,
    )
    set_channel(include_shorts=True)
    assert apply() == 0


def test_title_filter_unqueues_automatic_but_not_manual(channel: Channel) -> None:
    add("auto_______", title="Podcast 12", status=VideoStatus.QUEUED, backlog=False)
    add(
        "manual_____",
        title="Podcast 13",
        status=VideoStatus.QUEUED,
        priority=10,
        backlog=False,
    )
    set_channel(title_exclude="podcast")
    with session_scope() as s:
        plan = {c.video.id: c.to for c in plan_changes(s, CID)}
    assert plan == {"auto_______": VideoStatus.SKIPPED}
    apply()
    assert get("auto_______").skip_reason == "title filter"
    assert get("manual_____").status == VideoStatus.QUEUED


def test_length_limit_unqueues_long_videos_and_channel_can_lift_it(channel: Channel) -> None:
    add("long_______", duration=3 * 3600, status=VideoStatus.QUEUED, backlog=False)
    add("ok_________", duration=600, status=VideoStatus.QUEUED, backlog=False)
    with session_scope() as s:
        app = settings_svc.load_settings(s)
        app.max_minutes = 120
        settings_svc.save_settings(s, app)
    apply()
    assert get("long_______").skip_reason == "too long"
    assert get("ok_________").status == VideoStatus.QUEUED
    set_channel(max_minutes=0)  # this channel: no limit
    assert apply() == 1
    assert get("long_______").status == VideoStatus.QUEUED


def test_raising_last_n_queues_older_videos(channel: Channel) -> None:
    for i in range(5):
        add(
            f"v{i}" * 1 + "_" * (11 - len(f"v{i}")),
            status=VideoStatus.SKIPPED,
            skip_reason="before subscription",
            published_at=OLD + timedelta(days=i),
        )
    set_channel(backfill_mode=BackfillMode.LAST_N, backfill_value="2")
    assert apply() == 2
    assert get("v4_________").status == VideoStatus.QUEUED
    assert get("v3_________").status == VideoStatus.QUEUED
    assert get("v2_________").status == VideoStatus.SKIPPED
    # Lowering it again unqueues the ones that haven't downloaded yet.
    set_channel(backfill_value="1")
    apply()
    assert get("v3_________").status == VideoStatus.SKIPPED


def test_downloaded_count_toward_last_n_and_are_never_touched(channel: Channel) -> None:
    add("dl_________", status=VideoStatus.DOWNLOADED, published_at=OLD + timedelta(days=9))
    add("older______", status=VideoStatus.SKIPPED, skip_reason="before subscription")
    set_channel(backfill_mode=BackfillMode.LAST_N, backfill_value="1")
    assert apply() == 0
    assert get("dl_________").status == VideoStatus.DOWNLOADED


@pytest.mark.parametrize("status", [VideoStatus.IGNORED, VideoStatus.DELETED, VideoStatus.FAILED])
def test_user_decisions_survive_reevaluation(channel: Channel, status: VideoStatus) -> None:
    add("x__________", status=status, backlog=False)
    set_channel(backfill_mode=BackfillMode.ALL)
    assert apply() == 0
    assert get("x__________").status == status


def test_needs_deeper_listing(channel: Channel) -> None:
    with session_scope() as s:
        assert not needs_deeper_listing(s, CID)
    set_channel(backfill_mode=BackfillMode.LAST_N, backfill_value="100")
    with session_scope() as s:
        assert needs_deeper_listing(s, CID)
    set_channel(backfill_mode=BackfillMode.ALL)
    with session_scope() as s:
        assert needs_deeper_listing(s, CID)


# ---- video actions ----


def _downloaded(env: Env, vid: str = "pvUy69I_Xuk") -> Video:
    rel = f"YouTube/B/Season 2026/B - s2026e010101 - Old [{vid}]"
    for ext in (".mp4", ".jpg"):
        p = env.media_dir / (rel + ext)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x" * 10)
    add(
        vid,
        status=VideoStatus.DOWNLOADED,
        file_path=rel + ".mp4",
        files=[rel + ".mp4", rel + ".jpg"],
        size_bytes=20,
        season=2026,
        episode=10101,
    )
    return get(vid)


def test_delete_removes_files_and_marks_deleted(env: Env, channel: Channel) -> None:
    v = _downloaded(env)
    with session_scope() as s:
        row = s.get(Video, v.id)
        assert videos.apply(s, row, videos.Action.DELETE) == 20
    v = get(v.id)
    assert v.status == VideoStatus.DELETED and v.files == [] and v.removed_reason == "manual"
    assert not (env.media_dir / "YouTube/B/Season 2026").exists()


def test_actions_refuse_wrong_states(channel: Channel) -> None:
    add("q__________", status=VideoStatus.SKIPPED)
    with session_scope() as s:
        row = s.get(Video, "q__________")
        with pytest.raises(videos.NotAllowed):
            videos.apply(s, row, videos.Action.DELETE)
        with pytest.raises(videos.NotAllowed):
            videos.apply(s, row, videos.Action.REDOWNLOAD)


async def test_redownload_replaces_old_files_under_new_name(
    env: Env, channel: Channel, tmp_path: Path
) -> None:
    v = _downloaded(env)
    with session_scope() as s:
        videos.apply(s, s.get(Video, v.id), videos.Action.REDOWNLOAD)
        row = s.get(Video, v.id)
        row.status = VideoStatus.DOWNLOADING
        s.add(row)
    (tmp_path / f"{v.id}.mp4").write_bytes(b"0" * 100)
    info = {"title": "New title", "timestamp": int(OLD.timestamp())}
    await DownloadQueue()._handle(v.id, {"type": "done", "info": info}, tmp_path)
    new = get(v.id)
    assert new.status == VideoStatus.DOWNLOADED and new.episode == 10101
    assert "New title" in new.file_path and (env.media_dir / new.file_path).exists()
    assert not (env.media_dir / v.file_path).exists()
    assert not (env.media_dir / v.files[1]).exists()


async def test_failed_redownload_keeps_the_old_copy(
    env: Env, channel: Channel, tmp_path: Path
) -> None:
    v = _downloaded(env)
    with session_scope() as s:
        row = s.get(Video, v.id)
        row.status = VideoStatus.DOWNLOADING
        s.add(row)
    await DownloadQueue()._handle(
        v.id, {"type": "error", "message": "ERROR: Private video"}, tmp_path
    )
    after = get(v.id)
    assert after.status == VideoStatus.DOWNLOADED
    assert after.error and after.error.startswith("Re-download failed")


# ---- import ----

TAKEOUT = (
    "Channel Id,Channel Url,Channel Title\n"
    f"{CID},http://www.youtube.com/channel/{CID},Blender\n"
    "UCBJycsmduvYEL83R_U4JriQ,http://www.youtube.com/channel/UCBJycsmduvYEL83R_U4JriQ,"
    '"Marques, Brownlee"\n'
    "\n"
)


def test_parse_takeout_csv() -> None:
    rows = imports.parse_subscriptions(("\ufeff" + TAKEOUT).encode())
    assert [(r.id, r.name) for r in rows] == [
        (CID, "Blender"),
        ("UCBJycsmduvYEL83R_U4JriQ", "Marques, Brownlee"),
    ]


def test_parse_translated_header_and_url_only() -> None:
    data = (
        "ID de la chaîne,URL de la chaîne,Titre de la chaîne\n"
        f",https://www.youtube.com/channel/{CID},Blender\n"
    ).encode()
    assert imports.parse_subscriptions(data)[0].id == CID


def test_parse_rejects_other_files() -> None:
    with pytest.raises(imports.InvalidImport):
        imports.parse_subscriptions(b"name,email\nbob,bob@example.com\n")


# ---- jobs ----


def test_job_tracking_records_outcome(db: Env) -> None:
    with jobs.track("rss") as run:
        run.summary = "3 feeds"
    with pytest.raises(RuntimeError), jobs.track("full_sync"):
        raise RuntimeError("boom")
    last = jobs.last_runs()
    assert last["rss"]["ok"] and last["rss"]["summary"] == "3 feeds"
    assert last["full_sync"]["ok"] is False and last["full_sync"]["error"] == "boom"
    assert not jobs.running


def test_ingest_marks_back_catalogue(channel: Channel) -> None:
    from ytarr.services.channels import ingest

    with session_scope() as s:
        ingest(s, CID, [("shorts", {"id": "first______", "title": "a"})], initial=True)
        ingest(s, CID, [("shorts", {"id": "later______", "title": "b"})], initial=False)
        ingest(
            s,
            CID,
            [("shorts", {"id": "rescan_____", "title": "c"})],
            initial=False,
            defer_backfill=True,
        )
    assert get("first______").backlog and get("rescan_____").backlog
    assert not get("later______").backlog
