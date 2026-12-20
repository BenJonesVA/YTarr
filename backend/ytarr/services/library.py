"""Where files live, episode numbering, and moving finished downloads into the library."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import func
from sqlmodel import Session, select

from ytarr.config import get_env
from ytarr.db.models import Channel, Video
from ytarr.logs import get_logger
from ytarr.plex import changes as plex_changes
from ytarr.services.settings import AppSettings

log = get_logger(__name__)

# info.json keys that are huge and useless offline (signed URLs that expire anyway).
_SLIM_DROP = (
    "formats",
    "requested_formats",
    "automatic_captions",
    "subtitles",
    "thumbnails",
    "heatmap",
    "requested_downloads",
    "requested_subtitles",
    "http_headers",
)


def library_root(app: AppSettings) -> Path:
    return get_env().media_dir / app.library_subdir


def channel_dir(channel: Channel, app: AppSettings) -> Path:
    return library_root(app) / channel.folder_name


def media_root_available(app: AppSettings) -> bool:
    """False when the media volume looks unmounted: never treat that as 'files deleted'."""
    root = get_env().media_dir
    try:
        return root.is_dir() and any(root.iterdir())
    except OSError:
        return False


def published_from_info(info: dict[str, Any]) -> tuple[datetime | None, bool]:
    ts = info.get("timestamp") or info.get("release_timestamp")
    if ts:
        return datetime.fromtimestamp(int(ts), UTC), True
    ud = info.get("upload_date")
    if ud:
        return datetime.strptime(ud, "%Y%m%d").replace(tzinfo=UTC), True
    return None, False


def assign_episode(session: Session, video: Video, published: datetime) -> tuple[int, int, int]:
    """Season = upload year; episode = MMDD + next free 2-digit sequence for that day.

    Returns (season, episode, seq). Reuses an already assigned number (retries)."""
    if video.season and video.episode:
        return video.season, video.episode, video.episode % 100
    season = published.year
    day = published.month * 100 + published.day
    lo, hi = day * 100, day * 100 + 99
    current = session.exec(
        select(func.max(Video.episode)).where(
            Video.channel_id == video.channel_id,
            Video.season == season,
            Video.episode >= lo,
            Video.episode <= hi,
        )
    ).one()
    seq = (current % 100 + 1) if current else 1
    if seq > 99:
        raise RuntimeError("more than 99 uploads on one day")
    video.season, video.episode = season, lo + seq
    session.add(video)
    session.flush()  # claim the number now; the unique constraint guards races
    return season, video.episode, seq


@dataclass
class Finalized:
    rel_path: str
    files: list[str]
    size_bytes: int


def slim_info_json(path: Path) -> None:
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return
    for k in _SLIM_DROP:
        data.pop(k, None)
    path.write_text(json.dumps(data, ensure_ascii=False))


def finalize_files(
    *, temp_dir: Path, video_id: str, dest_dir: Path, basename: str, media_root: Path
) -> Finalized:
    """Move ``<id>.*`` files from temp into dest_dir as ``<basename>.*``."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    moved: list[str] = []
    main: Path | None = None
    size = 0
    for src in sorted(temp_dir.iterdir()):
        if not src.name.startswith(video_id + ".") or src.name.endswith((".part", ".ytdl")):
            continue
        suffix = src.name[len(video_id) :]  # ".mp4", ".info.json", ".en.srt", ".jpg"
        if suffix == ".info.json":
            slim_info_json(src)
        dst = dest_dir / f"{basename}{suffix}"
        shutil.move(str(src), dst)
        rel = str(dst.relative_to(media_root))
        moved.append(rel)
        size += dst.stat().st_size
        if suffix.lstrip(".") in ("mp4", "mkv", "webm", "m4a"):
            main = dst
    if main is None:
        raise RuntimeError("download finished but no media file was produced")
    plex_changes.touched(str(main.relative_to(media_root)))
    return Finalized(rel_path=str(main.relative_to(media_root)), files=moved, size_bytes=size)


def delete_files(video: Video) -> int:
    """Delete exactly the files recorded for this video; returns bytes freed.

    Removes the season folder only if it ends up empty. Never walks or deletes anything else."""
    return delete_paths(video.files or ([video.file_path] if video.file_path else []))


def delete_paths(rels: list[str]) -> int:
    """Delete these media-root-relative files; returns bytes freed."""
    root = get_env().media_dir
    freed = 0
    parents: set[Path] = set()
    for rel in rels:
        p = (root / rel).resolve()
        if root.resolve() not in p.parents:
            log.error("refusing to delete outside media root", path=str(p))
            continue
        try:
            freed += p.stat().st_size
            p.unlink()
            parents.add(p.parent)
            plex_changes.touched(rel)
        except FileNotFoundError:
            pass
    for d in parents:
        with contextlib.suppress(OSError):
            d.rmdir()  # only succeeds when empty
    return freed


async def save_image(url: str | None, dest: Path) -> bool:
    if not url:
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".tmp")
    try:
        async with httpx.AsyncClient(follow_redirects=True) as c:
            r = await c.get(url, timeout=30)
            r.raise_for_status()
            tmp.write_bytes(r.content)
        os.replace(tmp, dest)
        return True
    except (httpx.HTTPError, OSError) as e:
        log.warning("image download failed", dest=str(dest), error=str(e))
        tmp.unlink(missing_ok=True)
        return False


def media_size_free(app: AppSettings) -> int:
    root = library_root(app)
    probe = root if root.exists() else get_env().media_dir
    return shutil.disk_usage(probe).free
