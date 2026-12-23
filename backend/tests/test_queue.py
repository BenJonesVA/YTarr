from __future__ import annotations

from pathlib import Path

import pytest

from tests.conftest import CID
from ytarr.api.queue_routes import get_queue, ignore_failed, retry_failed
from ytarr.config import Env
from ytarr.db.models import Channel, Video, VideoStatus
from ytarr.db.session import session_scope
from ytarr.services import videos
from ytarr.services.queue import DownloadQueue
from ytarr.services.ytdlp import paused_until


def _downloading(vid: str = "aaaaaaaaaaa") -> str:
    with session_scope() as s:
        s.add(Video(id=vid, channel_id=CID, title="T", status=VideoStatus.DOWNLOADING))
    return vid


def _get(vid: str) -> Video:
    with session_scope() as s:
        v = s.get(Video, vid)
        assert v
        return v


async def test_transient_failure_retries_with_backoff(channel: Channel, tmp_path: Path) -> None:
    vid = _downloading()
    await DownloadQueue()._handle(vid, {"type": "error", "message": "HTTP Error 403"}, tmp_path)
    v = _get(vid)
    assert v.status == VideoStatus.QUEUED and v.attempts == 1 and v.next_attempt_at


async def test_permanent_failure_gives_up(channel: Channel, tmp_path: Path) -> None:
    vid = _downloading()
    await DownloadQueue()._handle(
        vid, {"type": "error", "message": "ERROR: Private video"}, tmp_path
    )
    assert _get(vid).status == VideoStatus.FAILED


async def test_bot_check_pauses_everything(channel: Channel, tmp_path: Path) -> None:
    vid = _downloading()
    await DownloadQueue()._handle(
        vid, {"type": "error", "message": "Sign in to confirm you\u2019re not a bot"}, tmp_path
    )
    v = _get(vid)
    assert v.status == VideoStatus.QUEUED and v.attempts == 0  # not the video's fault
    assert paused_until() is not None


async def test_finish_moves_files_and_names_episode(
    env: Env, channel: Channel, tmp_path: Path
) -> None:
    vid = _downloading("pvUy69I_Xuk")
    (tmp_path / f"{vid}.mp4").write_bytes(b"0" * 100)
    (tmp_path / f"{vid}.jpg").write_bytes(b"jpg")
    info = {"title": "What's New", "timestamp": 1795708800, "duration": 60, "height": 1080}
    await DownloadQueue()._handle(vid, {"type": "done", "info": info, "version": "x"}, tmp_path)
    v = _get(vid)
    assert v.status == VideoStatus.DOWNLOADED
    assert v.file_path == (
        f"YouTube/Blender [youtube-{CID}]/Season 2026/"
        f"Blender - s2026e112601 - What's New [{vid}].mp4"
    )
    assert (env.media_dir / v.file_path).exists() and v.size_bytes == 103


@pytest.mark.parametrize("status", [VideoStatus.IGNORED, VideoStatus.DELETED])
async def test_result_ignored_if_user_changed_status(
    channel: Channel, tmp_path: Path, status: VideoStatus
) -> None:
    vid = _downloading()
    with session_scope() as s:
        v = s.get(Video, vid)
        v.status = status
        s.add(v)
    await DownloadQueue()._handle(vid, {"type": "error", "message": "HTTP Error 403"}, tmp_path)
    assert _get(vid).status == status


def test_ignoring_a_failed_video_takes_it_off_the_failed_list(channel: Channel) -> None:
    vid = _downloading()
    with session_scope() as s:
        v = s.get(Video, vid)
        v.status, v.error = VideoStatus.FAILED, "Video is private"
        s.add(v)
        s.flush()
        assert [f["id"] for f in get_queue(s)["failed"]] == [vid]
        videos.apply(s, v, videos.Action.IGNORE)
        s.flush()
        assert get_queue(s)["failed"] == []
        retry_failed(s)  # "Retry all" doesn't bring it back
    assert _get(vid).status == VideoStatus.IGNORED


def test_remove_all_ignores_every_failed_video_and_nothing_else(channel: Channel) -> None:
    with session_scope() as s:
        for i in range(105):  # more than the page lists
            s.add(Video(id=f"f{i:010}", channel_id=CID, title="T", status=VideoStatus.FAILED))
        s.add(Video(id="qqqqqqqqqqq", channel_id=CID, title="T", status=VideoStatus.QUEUED))
    with session_scope() as s:
        assert ignore_failed(s) == {"ignored": 105}
        assert get_queue(s)["failed"] == []
        assert ignore_failed(s) == {"ignored": 0}
    assert _get("f0000000104").status == VideoStatus.IGNORED
    assert _get("qqqqqqqqqqq").status == VideoStatus.QUEUED
