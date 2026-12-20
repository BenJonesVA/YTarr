"""End-to-end download against real YouTube. Run with: ``uv run pytest -m integration``.

Uses a 17-second Blender Foundation Short licensed Creative Commons Attribution
(https://www.youtube.com/shorts/ljj8nhLYt6A).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlmodel import select

from tests.conftest import CID
from ytarr.config import Env
from ytarr.db.models import ActivityEvent, Channel, Video, VideoKind, VideoStatus
from ytarr.db.session import session_scope
from ytarr.services.queue import DownloadQueue

VID = "ljj8nhLYt6A"
pytestmark = pytest.mark.integration


async def test_download_end_to_end(env: Env, channel: Channel) -> None:
    with session_scope() as s:
        s.add(Video(id=VID, channel_id=CID, title="?", status=VideoStatus.QUEUED))
    q = DownloadQueue()
    assert q._claim_next() == VID
    await q._run(VID)

    with session_scope() as s:
        v = s.get(Video, VID)
        errors = [e.message for e in s.exec(select(ActivityEvent)).all() if e.level != "info"]
    assert v is not None
    assert v.status == VideoStatus.DOWNLOADED, (v.error, errors)
    assert v.kind == VideoKind.SHORT
    assert v.published_exact and v.published_at and v.published_at.year == 2026
    media = env.media_dir / v.file_path
    assert media.exists() and media.stat().st_size > 100_000
    season = media.parent
    assert season.name == f"Season {v.season}"
    assert season.parent.name == f"Blender [youtube-{CID}]"
    stem = media.name[: -len(".mp4")]
    assert stem.startswith(f"Blender - s{v.season}e{v.episode:06d} - ")
    assert stem.endswith(f"[{VID}]")
    info = json.loads((season / f"{stem}.info.json").read_text())
    assert info["id"] == VID and "formats" not in info
    assert (season / f"{stem}.jpg").read_bytes()[:3] == b"\xff\xd8\xff"  # real JPEG
    assert not any(Path(env.temp_dir).iterdir())  # temp cleaned
