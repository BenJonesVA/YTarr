"""Add one video by its link, for one-off downloads.

A video always belongs to a channel (its folder and Plex show). If YTarr doesn't have the channel
yet, it is added unfollowed: never checked for new uploads, so only videos added by hand arrive.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from ytarr.db.models import Channel, Video, VideoKind, VideoStatus, utcnow
from ytarr.db.session import session_scope
from ytarr.services import activity, naming
from ytarr.services import channels as channel_svc
from ytarr.services import settings as settings_svc
from ytarr.services import videos as video_svc
from ytarr.services.queue import queue
from ytarr.services.youtube_urls import (
    InvalidChannelInput,
    is_channel_id,
    parse_channel_input,
    video_url,
)
from ytarr.services.ytdlp import YtdlpError, run_op


class CannotAdd(Exception):
    pass


def why_not(v: Video) -> str | None:
    if v.status == VideoStatus.DOWNLOADED:
        return f"You already have “{v.title}”."
    if v.status == VideoStatus.DOWNLOADING:
        return f"“{v.title}” is downloading now."
    if v.status == VideoStatus.QUEUED and v.priority > 0:
        return f"“{v.title}” is already at the front of the queue."
    return video_svc.allowed(v, video_svc.Action.DOWNLOAD)


@dataclass
class Added:
    video_id: str
    title: str
    channel_id: str
    channel_name: str
    new_channel: bool
    followed: bool


def parse_video(raw: str) -> tuple[str, bool]:
    """The video id in a link, and whether the link was a Shorts link."""
    try:
        ref = parse_channel_input(raw)
    except InvalidChannelInput as e:
        raise CannotAdd(str(e).replace("channel", "video")) from e
    if ref.kind != "video":
        raise CannotAdd("That's a channel link. Paste a link to one video, or use Add channel.")
    return ref.value, "/shorts/" in raw


def _kind(info: dict[str, Any], short: bool) -> VideoKind:
    if info.get("live_status") in ("was_live", "post_live"):
        return VideoKind.LIVE
    return VideoKind.SHORT if short else VideoKind.VIDEO


def _published(info: dict[str, Any]) -> datetime | None:
    if info.get("timestamp"):
        return datetime.fromtimestamp(int(info["timestamp"]), UTC)
    if info.get("upload_date"):
        return datetime.strptime(info["upload_date"], "%Y%m%d").replace(tzinfo=UTC)
    return None


async def lookup(video_id: str) -> dict[str, Any]:
    """yt-dlp's details for a video, refusing ones that can't be downloaded yet."""
    info = await run_op("video_info", url=video_url(video_id), timeout=120)
    live = info.get("live_status")
    if live == "is_upcoming":
        raise CannotAdd("That video isn't out yet. Add it once it has premiered.")
    if live == "is_live":
        raise CannotAdd("That stream is still live. Add it once it has ended.")
    if not is_channel_id(info.get("channel_id") or ""):
        raise YtdlpError("yt-dlp did not say which channel that video is from")
    return info


async def add_video(raw: str, info: dict[str, Any] | None = None) -> Added:
    """Queue one video at the front. `info` is a lookup() already made for it, if any."""
    video_id, short = parse_video(raw)
    with session_scope() as s:
        if (v := s.get(Video, video_id)) is not None:
            ch = s.get(Channel, v.channel_id)
            assert ch is not None
            if why := why_not(v):
                raise CannotAdd(why)
            video_svc.apply(s, v, video_svc.Action.DOWNLOAD)
            return Added(v.id, v.title, ch.id, ch.name, False, ch.followed)

    info = info or await lookup(video_id)
    cid = info["channel_id"]

    new_channel = False
    with session_scope() as s:
        have = s.get(Channel, cid) is not None
    if not have:
        meta = await channel_svc.resolve(f"https://www.youtube.com/channel/{cid}")
        with session_scope() as s:
            app = settings_svc.load_settings(s)
            if s.get(Channel, cid) is None:  # nobody added it while yt-dlp ran
                ch = Channel(
                    id=cid,
                    name=meta["name"],
                    handle=meta.get("handle"),
                    description=meta.get("description") or "",
                    folder_name=naming.channel_folder(meta["name"], cid),
                    avatar_url=meta.get("avatar_url"),
                    banner_url=meta.get("banner_url"),
                    followed=False,
                    last_meta_at=utcnow(),
                )
                s.add(ch)
                activity.record(s, "channel", f"Added {ch.name} for a single video", channel_id=cid)
                new_channel = True
        if new_channel:
            await channel_svc.save_channel_images(ch, app)

    with session_scope() as s:
        ch = s.get(Channel, cid)
        assert ch is not None
        v = s.get(Video, video_id)
        if v is None:
            v = Video(
                id=video_id,
                channel_id=cid,
                title=info.get("title") or "",
                description=info.get("description") or "",
                duration=info.get("duration"),
                kind=_kind(info, short),
                published_at=_published(info),
                published_exact=bool(info.get("timestamp")),
                status=VideoStatus.QUEUED,
                priority=10,
            )
            s.add(v)
            activity.record(
                s, "video", f"Queued manually: {v.title}", channel_id=cid, video_id=v.id
            )
            queue.wake()
        elif why := why_not(v):
            raise CannotAdd(why)
        else:
            video_svc.apply(s, v, video_svc.Action.DOWNLOAD)
        return Added(v.id, v.title, cid, ch.name, new_channel, ch.followed)
