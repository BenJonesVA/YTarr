"""Parsing of user-supplied YouTube URLs and ids (no network)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
CHANNEL_ID_RE = re.compile(r"^UC[A-Za-z0-9_-]{22}$")
# User playlists (PL), album playlists (OLAK5uy_) and old-style ones (EC). Mixes (RD), uploads
# (UU) and private lists (LL, WL) are not followable.
PLAYLIST_ID_RE = re.compile(r"^(PL|EC|OLAK5uy_)[A-Za-z0-9_-]{10,64}$")
HANDLE_RE = re.compile(r"^@[\w.\-·]{1,100}$", re.UNICODE)
_YT_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
    "youtube-nocookie.com",
    "www.youtube-nocookie.com",
}


def is_video_id(s: str) -> bool:
    return bool(VIDEO_ID_RE.match(s))


def is_channel_id(s: str) -> bool:
    return bool(CHANNEL_ID_RE.match(s))


def is_playlist_id(s: str) -> bool:
    return bool(PLAYLIST_ID_RE.match(s))


class InvalidChannelInput(ValueError):
    pass


def parse_playlist_input(raw: str) -> str:
    """The playlist id in a playlist link (or a video link inside a playlist), or a bare id."""
    s = raw.strip()
    if not s:
        raise InvalidChannelInput("Enter a playlist link")
    if "://" not in s and re.match(r"^(www\.|m\.|music\.)?(youtube\.com|youtu\.be)/", s):
        s = "https://" + s
    pid = s
    if "://" in s:
        u = urlparse(s)
        if u.scheme not in ("http", "https") or (u.hostname or "").lower() not in _YT_HOSTS:
            raise InvalidChannelInput("That is not a YouTube URL")
        pid = parse_qs(u.query).get("list", [""])[0]
        if not pid:
            raise InvalidChannelInput("That link has no playlist in it (look for list= in it)")
    if is_playlist_id(pid):
        return pid
    if pid.startswith("RD"):
        raise InvalidChannelInput(
            "That's a YouTube mix. Mixes change for every viewer, so they "
            "can't be followed; save the videos to a playlist instead."
        )
    if pid.startswith("UU"):
        raise InvalidChannelInput("That's a channel's list of uploads: add the channel instead.")
    if pid in ("LL", "WL") or pid.startswith("LL"):
        raise InvalidChannelInput(
            "Liked videos and Watch later are private to your account, so "
            "YTarr can't follow them. Copy them to a public or unlisted "
            "playlist instead."
        )
    raise InvalidChannelInput("Could not recognise a playlist in that link")


@dataclass(frozen=True)
class ChannelRef:
    """What the user pointed at. ``kind`` is channel_id, handle, legacy (c/ or user/) or video."""

    kind: str
    value: str

    @property
    def ytdlp_url(self) -> str:
        """URL to hand yt-dlp to resolve the canonical channel."""
        match self.kind:
            case "channel_id":
                return f"https://www.youtube.com/channel/{self.value}"
            case "handle":
                return f"https://www.youtube.com/{self.value}"
            case "legacy":
                return f"https://www.youtube.com/{self.value}"
            case "video":
                return f"https://www.youtube.com/watch?v={self.value}"
        raise AssertionError(self.kind)


def parse_channel_input(raw: str) -> ChannelRef:
    """Accept @handle, UC… id, any youtube.com channel URL form, or a video URL."""
    s = raw.strip()
    if not s:
        raise InvalidChannelInput("Enter a channel URL, @handle or channel id")
    if is_channel_id(s):
        return ChannelRef("channel_id", s)
    if HANDLE_RE.match(s):
        return ChannelRef("handle", s)
    if "://" not in s and re.match(r"^(www\.|m\.)?(youtube\.com|youtu\.be)/", s):
        s = "https://" + s
    u = urlparse(s)
    if u.scheme not in ("http", "https") or (u.hostname or "").lower() not in _YT_HOSTS:
        raise InvalidChannelInput("That is not a YouTube URL")
    host = (u.hostname or "").lower()
    parts = [p for p in u.path.split("/") if p]
    if host == "youtu.be":
        if parts and is_video_id(parts[0]):
            return ChannelRef("video", parts[0])
        raise InvalidChannelInput("Could not find a video id in that link")
    if parts:
        head = parts[0]
        if head == "channel" and len(parts) > 1 and is_channel_id(parts[1]):
            return ChannelRef("channel_id", parts[1])
        if head.startswith("@") and HANDLE_RE.match(head):
            return ChannelRef("handle", head)
        if head in ("c", "user") and len(parts) > 1:
            return ChannelRef("legacy", f"{head}/{parts[1]}")
        if head in ("shorts", "live", "embed", "v") and len(parts) > 1 and is_video_id(parts[1]):
            return ChannelRef("video", parts[1])
        if head == "watch":
            v = parse_qs(u.query).get("v", [""])[0]
            if is_video_id(v):
                return ChannelRef("video", v)
    raise InvalidChannelInput("Could not recognise a channel in that URL")


# YouTube's automatic per-tab playlists: UC<id> -> UULF<id> etc.
def tab_playlist_id(channel_id: str, tab: str) -> str:
    prefix = {"videos": "UULF", "shorts": "UUSH", "streams": "UULV"}[tab]
    return prefix + channel_id[2:]


def channel_tab_url(channel_id: str, tab: str) -> str:
    return f"https://www.youtube.com/channel/{channel_id}/{tab}"


def playlist_url(playlist_id: str) -> str:
    return f"https://www.youtube.com/playlist?list={playlist_id}"


def video_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"
