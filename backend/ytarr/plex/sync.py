"""Keeping Plex in step with YTarr.

* Scans: files that appear or go are noted (``touched``) and their channel folders are scanned in
  one batch shortly after (``flush``), so a burst of downloads costs one scan per channel.
* Watch state: the owner's play count and last-watched time for every episode, matched to videos
  by the ``[videoid]`` in the file name, so path differences between YTarr and Plex don't matter.
* The "Leaving soon" collection mirrors the videos cleanup rules have marked.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import Any

from sqlmodel import Session, col, select

from ytarr.db.models import Video, VideoStatus
from ytarr.db.session import session_scope
from ytarr.logs import get_logger
from ytarr.plex import access, changes, config
from ytarr.plex.client import Plex, PlexError
from ytarr.plex.config import PlexSettings
from ytarr.services import hub, jobs
from ytarr.services import settings as settings_svc

log = get_logger(__name__)
VIDEO_ID = re.compile(r"\[([A-Za-z0-9_-]{11})\]\.[^./\\]+$")


def video_id_from_path(path: str) -> str | None:
    m = VIDEO_ID.search(path)
    return m.group(1) if m else None


def plex_folder(cfg: PlexSettings, library_subdir: str, rel_path: str) -> str | None:
    """The channel folder holding ``rel_path``, as Plex sees it."""
    try:
        inside = PurePosixPath(rel_path).relative_to(library_subdir)
    except ValueError:
        return None
    if not inside.parts or not cfg.library_path:
        return None
    sep = "\\" if "\\" in cfg.library_path else "/"
    return f"{cfg.library_path}{sep}{inside.parts[0]}"


async def flush() -> None:
    """Scan changed channel folders and update the collection. Runs every few seconds."""
    paths, dirty = changes.take()
    if not paths and not dirty:
        return
    with session_scope() as s:
        cfg = config.load(s)
        subdir = settings_svc.load_settings(s).library_subdir
    if not cfg.configured:
        return
    try:
        async with Plex(cfg) as plex:
            if cfg.scan_after_changes and paths:
                folders = {f for p in paths if (f := plex_folder(cfg, subdir, p))}
                for folder in sorted(folders):
                    await plex.scan(cfg.section_id or "", folder)
                log.info("plex scan requested", folders=len(folders))
            if dirty and cfg.leaving_collection:
                await sync_collection(plex, cfg)
    except PlexError as e:
        log.warning("plex update failed", error=str(e))


# Watch state


def _ts(v: Any) -> datetime | None:
    return datetime.fromtimestamp(int(v), UTC) if v else None


async def sync_watch(plex: Plex, cfg: PlexSettings) -> dict[str, int]:
    """Pull watch state for every episode; videos Plex doesn't have are reset to unknown."""
    seen: dict[str, tuple[str, int, datetime | None, int | None]] = {}
    async for m in plex.episodes(cfg.section_id or ""):
        for media in m.get("Media", []):
            for part in media.get("Part", []):
                vid = video_id_from_path(part.get("file") or "")
                if vid:
                    views = int(m.get("viewCount") or 0)
                    offset = int(m.get("viewOffset") or 0) // 1000 or None
                    seen[vid] = (str(m["ratingKey"]), views, _ts(m.get("lastViewedAt")), offset)
    changed = watched = 0
    with session_scope() as s:
        rows = s.exec(
            select(Video).where(
                (Video.status == VideoStatus.DOWNLOADED) | col(Video.plex_rating_key).is_not(None)
            )
        ).all()
        for v in rows:
            key, views, last, offset = seen.get(v.id, (None, None, None, None))
            if views:
                watched += 1
            state = (key, views, last, offset)
            if (v.plex_rating_key, v.plex_views, v.plex_last_viewed_at, v.view_offset) != state:
                v.plex_rating_key, v.plex_views, v.plex_last_viewed_at, v.view_offset = state
                s.add(v)
                changed += 1
    if changed:
        hub.publish({"type": "video"})
    return {"matched": len(seen), "watched": watched, "changed": changed}


# The "Leaving soon" collection


async def sync_collection(plex: Plex, cfg: PlexSettings) -> str:
    section = cfg.section_id or ""
    with session_scope() as s:
        want = _leaving_keys(s)
    key = await plex.find_collection(section, cfg.collection_name)
    if not want:
        if key:
            await plex.delete_collection(key)
            return "collection emptied"
        return "nothing leaving"
    if key is None:
        await plex.create_collection(section, cfg.collection_name, sorted(want))
        return f"collection created with {len(want)}"
    have = await plex.collection_items(key)
    if add := sorted(want - have):
        await plex.add_to_collection(key, add)
    for item in sorted(have - want):
        await plex.remove_from_collection(key, item)
    return f"collection {len(want)} (+{len(want - have)} -{len(have - want)})"


def _leaving_keys(s: Session) -> set[str]:
    keys = s.exec(
        select(Video.plex_rating_key).where(
            col(Video.leaving_at).is_not(None),
            Video.status == VideoStatus.DOWNLOADED,
            col(Video.plex_rating_key).is_not(None),
        )
    ).all()
    return {k for k in keys if k}


async def scheduled_sync() -> None:
    """Watch state, then the collection (which needs the rating keys the first part found)."""
    with session_scope() as s:
        cfg = config.load(s)
    if not cfg.configured:
        return
    await access.check(cfg)
    with jobs.track("plex_sync") as job:
        async with Plex(cfg) as plex:
            r = await sync_watch(plex, cfg)
            parts = [f"{r['matched']} videos in Plex, {r['watched']} watched"]
            if cfg.leaving_collection:
                parts.append(await sync_collection(plex, cfg))
        job.summary = "; ".join(parts)
