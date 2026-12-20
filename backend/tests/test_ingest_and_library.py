from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from tests.conftest import CID
from ytarr.config import Env
from ytarr.db.models import BackfillMode, Channel, Video, VideoKind, VideoStatus
from ytarr.db.session import session_scope
from ytarr.services import library
from ytarr.services.channels import ingest


def e(vid: str, ts: int = 1_790_000_000, **kw: Any) -> dict[str, Any]:
    return {"id": vid, "title": f"T {vid}", "timestamp": ts, **kw}


def ids(status: VideoStatus) -> set[str]:
    with session_scope() as s:
        return {v.id for v in s.exec(select(Video).where(Video.status == status)).all()}


def test_new_uploads_are_queued_and_shorts_skipped(channel: Channel) -> None:
    with session_scope() as s:
        n = ingest(
            s,
            CID,
            [
                ("videos", e("aaaaaaaaaaa")),
                ("shorts", e("bbbbbbbbbbb")),
                ("streams", e("ccccccccccc", live_status="was_live")),
            ],
            initial=False,
        )
    assert n == 1
    assert ids(VideoStatus.QUEUED) == {"aaaaaaaaaaa"}
    with session_scope() as s:
        assert s.get(Video, "bbbbbbbbbbb").skip_reason == "short"
        assert s.get(Video, "ccccccccccc").kind == VideoKind.LIVE


@pytest.mark.parametrize(
    ("mode", "value", "expected"),
    [
        (BackfillMode.NONE, None, set()),
        (BackfillMode.LAST_N, "2", {"v3333333333", "v2222222222"}),
        (BackfillMode.SINCE, "2026-01-02", {"v3333333333", "v2222222222"}),
        (BackfillMode.ALL, None, {"v1111111111", "v2222222222", "v3333333333"}),
    ],
)
def test_initial_backfill(
    db: Env, mode: BackfillMode, value: str | None, expected: set[str]
) -> None:
    day = 86400
    jan1 = int(datetime(2026, 1, 1, tzinfo=UTC).timestamp())
    with session_scope() as s:
        s.add(Channel(id=CID, name="C", folder_name="C", backfill_mode=mode, backfill_value=value))
    entries = [
        ("videos", e("v1111111111", jan1)),
        ("videos", e("v2222222222", jan1 + day)),
        ("videos", e("v3333333333", jan1 + 2 * day)),
    ]
    with session_scope() as s:
        ingest(s, CID, entries, initial=True)
    assert ids(VideoStatus.QUEUED) == expected
    with session_scope() as s:
        skipped = s.exec(select(Video).where(Video.status == VideoStatus.SKIPPED)).all()
        assert all(v.skip_reason == "before subscription" for v in skipped)


def test_deleted_and_ignored_are_never_requeued(channel: Channel) -> None:
    with session_scope() as s:
        s.add(Video(id="ddddddddddd", channel_id=CID, status=VideoStatus.DELETED))
        s.add(Video(id="iiiiiiiiiii", channel_id=CID, status=VideoStatus.IGNORED))
        s.add(Video(id="ooooooooooo", channel_id=CID, status=VideoStatus.DOWNLOADED))
    with session_scope() as s:
        n = ingest(
            s,
            CID,
            [
                ("videos", e("ddddddddddd")),
                ("videos", e("iiiiiiiiiii")),
                ("videos", e("ooooooooooo")),
            ],
            initial=False,
        )
    assert n == 0
    assert ids(VideoStatus.DELETED) == {"ddddddddddd"}
    assert ids(VideoStatus.IGNORED) == {"iiiiiiiiiii"}


def test_upcoming_is_queued_once_released(channel: Channel) -> None:
    with session_scope() as s:
        ingest(s, CID, [("videos", e("uuuuuuuuuuu", live_status="is_upcoming"))], initial=False)
    assert ids(VideoStatus.SKIPPED) == {"uuuuuuuuuuu"}
    with session_scope() as s:
        n = ingest(s, CID, [("videos", e("uuuuuuuuuuu"))], initial=False)
    assert n == 1 and ids(VideoStatus.QUEUED) == {"uuuuuuuuuuu"}


def test_episode_numbers_never_collide(channel: Channel) -> None:
    d = datetime(2026, 12, 20, 10, tzinfo=UTC)
    with session_scope() as s:
        a = Video(id="aaaaaaaaaaa", channel_id=CID)
        b = Video(id="bbbbbbbbbbb", channel_id=CID)
        s.add_all([a, b])
        s.flush()
        assert library.assign_episode(s, a, d) == (2026, 122001, 1)
        assert library.assign_episode(s, b, d) == (2026, 122002, 2)
        assert library.assign_episode(s, a, d) == (2026, 122001, 1)  # stable on retry
    with pytest.raises(IntegrityError), session_scope() as s:
        s.add(Video(id="ccccccccccc", channel_id=CID, season=2026, episode=122001))


def test_finalize_and_delete(env: Env, tmp_path: Path) -> None:
    tmp = tmp_path / "dl"
    tmp.mkdir()
    vid = "pvUy69I_Xuk"
    for name in (".mp4", ".jpg", ".info.json", ".en.srt", ".f137.mp4.part"):
        (tmp / f"{vid}{name}").write_text('{"formats": [1], "title": "t"}')
    dest = env.media_dir / "YouTube" / "C [youtube-x]" / "Season 2026"
    fin = library.finalize_files(
        temp_dir=tmp, video_id=vid, dest_dir=dest, basename="B [id]", media_root=env.media_dir
    )
    assert fin.rel_path == "YouTube/C [youtube-x]/Season 2026/B [id].mp4"
    assert sorted(Path(f).name for f in fin.files) == [
        "B [id].en.srt",
        "B [id].info.json",
        "B [id].jpg",
        "B [id].mp4",
    ]
    assert "formats" not in (dest / "B [id].info.json").read_text()
    other = dest / "unrelated.txt"
    other.write_text("keep me")
    freed = library.delete_files(Video(id=vid, channel_id=CID, files=fin.files))
    assert freed > 0 and other.exists() and not (dest / "B [id].mp4").exists()


def test_delete_refuses_paths_outside_media(env: Env, tmp_path: Path) -> None:
    outside = tmp_path / "precious.txt"
    outside.write_text("x")
    library.delete_files(Video(id="x", channel_id=CID, files=["../precious.txt"]))
    assert outside.exists()
