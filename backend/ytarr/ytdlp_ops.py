"""Metadata operations, run as ``python -m ytarr.ytdlp_ops`` in a short-lived subprocess.

Running in a fresh process means a yt-dlp update applies on the very next call, with no restart.
Protocol: one JSON request on stdin, one JSON response on stdout. yt-dlp's own messages go to
stderr, which the parent only classifies and never logs verbatim (it can contain cookie lines).
"""

from __future__ import annotations

import json
import sys
from typing import Any

from ytarr.ytdlp_path import activate


class _StderrLogger:
    def debug(self, msg: str) -> None:
        if not msg.startswith("[debug] "):
            self.info(msg)

    def info(self, msg: str) -> None:
        print(msg, file=sys.stderr)

    def warning(self, msg: str) -> None:
        print(f"WARNING: {msg}", file=sys.stderr)

    def error(self, msg: str) -> None:
        print(msg if msg.startswith("ERROR") else f"ERROR: {msg}", file=sys.stderr)


def base_opts(req: dict[str, Any]) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": False,
        "noprogress": True,
        "logger": _StderrLogger(),
        "socket_timeout": 30,
        "extractor_retries": 3,
        "retry_sleep_functions": {"http": lambda n: 5 * (n + 1)},
        "sleep_interval_requests": req.get("sleep_requests") or 0,
    }
    extractor_args: dict[str, dict[str, list[str]]] = {}
    if req.get("cookiefile"):
        opts["cookiefile"] = req["cookiefile"]
        # Logged-in default clients can be stripped to 360p by YouTube's SABR experiment.
        extractor_args["youtube"] = {"player_client": ["default", "mweb", "web_safari"]}
    pot = req.get("pot") or {}
    if pot.get("base_url"):
        extractor_args["youtubepot-bgutilhttp"] = {"base_url": [pot["base_url"]]}
    elif pot.get("off"):
        extractor_args.setdefault("youtube", {})["fetch_pot"] = ["never"]
    extractor_args.update(req.get("extractor_args") or {})
    if extractor_args:
        opts["extractor_args"] = extractor_args
    return opts


def _thumb(info: dict[str, Any], wanted: str) -> str | None:
    for t in info.get("thumbnails") or []:
        if t.get("id") == wanted and t.get("url"):
            return t["url"]
    return None


def op_version(_req: dict[str, Any]) -> dict[str, Any]:
    import yt_dlp.version as v

    return {"version": v.__version__, "path": v.__file__}


def op_channel_info(req: dict[str, Any]) -> dict[str, Any]:
    """Resolve any channel/handle/video URL to canonical channel metadata."""
    import yt_dlp

    url: str = req["url"]
    with yt_dlp.YoutubeDL(base_opts(req) | {"extract_flat": "in_playlist"}) as ydl:
        if req.get("is_video"):
            vinfo = ydl.extract_info(url, download=False, process=False)
            cid = vinfo.get("channel_id")
            if not cid:
                raise RuntimeError("Could not find the channel for that video")
            url = f"https://www.youtube.com/channel/{cid}"
        ydl.params["playlist_items"] = "0"
        info = ydl.extract_info(url, download=False)
    cid = info.get("channel_id") or info.get("id")
    handle = info.get("uploader_id")
    return {
        "id": cid,
        "name": info.get("channel") or info.get("uploader") or info.get("title"),
        "handle": handle if handle and handle.startswith("@") else None,
        "description": info.get("description") or "",
        "avatar_url": _thumb(info, "avatar_uncropped"),
        "banner_url": _thumb(info, "banner_uncropped"),
    }


def op_video_info(req: dict[str, Any]) -> dict[str, Any]:
    """One video's details, without resolving its formats."""
    import yt_dlp

    with yt_dlp.YoutubeDL(base_opts(req)) as ydl:
        info = ydl.extract_info(req["url"], download=False, process=False)
    return {
        "id": info.get("id"),
        "title": info.get("title") or "",
        "description": info.get("description") or "",
        "channel_id": info.get("channel_id"),
        "channel": info.get("channel") or info.get("uploader") or "",
        "channel_handle": info.get("uploader_id")
        if str(info.get("uploader_id")).startswith("@")
        else None,
        "timestamp": info.get("timestamp") or info.get("release_timestamp"),
        "upload_date": info.get("upload_date"),
        "duration": info.get("duration"),
        "live_status": info.get("live_status"),
    }


_NO_TAB = ("does not have a", "This channel has no", "The playlist does not exist")


def _entries(info: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for e in info.get("entries") or []:
        if not e or not e.get("id"):
            continue
        out.append(
            {
                "id": e["id"],
                "title": e.get("title") or "",
                "timestamp": e.get("timestamp") or e.get("release_timestamp"),
                "upload_date": e.get("upload_date"),
                "duration": e.get("duration"),
                "live_status": e.get("live_status"),
                "availability": e.get("availability"),
            }
        )
    return out


def op_playlist(req: dict[str, Any]) -> dict[str, Any]:
    """A playlist's details and, unless ``limit`` is 0, its videos in playlist order."""
    import yt_dlp

    opts = base_opts(req) | {"extract_flat": "in_playlist", "ignoreerrors": False}
    limit = req.get("limit")
    if limit == 0:
        opts["playlist_items"] = "0"
    elif limit:
        opts["playlistend"] = int(limit)
    opts.setdefault("extractor_args", {})["youtubetab"] = {"approximate_date": [""]}
    url = f"https://www.youtube.com/playlist?list={req['playlist_id']}"
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    thumbs = [t for t in info.get("thumbnails") or [] if t.get("url")]
    thumb = max(thumbs, key=lambda t: t.get("width") or 0)["url"] if thumbs else None
    handle = info.get("uploader_id")
    return {
        "id": info.get("id"),
        "name": info.get("title") or "",
        "description": info.get("description") or "",
        "owner_id": info.get("channel_id"),
        "owner_name": info.get("channel") or info.get("uploader"),
        "handle": handle if handle and str(handle).startswith("@") else None,
        "thumb": thumb,
        "count": info.get("playlist_count"),
        "entries": _entries(info),
    }


def op_list_tab(req: dict[str, Any]) -> dict[str, Any]:
    """List one channel tab (videos/shorts/streams), newest first."""
    import yt_dlp
    from yt_dlp.utils import DownloadError

    opts = base_opts(req) | {"extract_flat": "in_playlist", "ignoreerrors": False}
    if req.get("limit"):
        opts["playlistend"] = int(req["limit"])
    opts.setdefault("extractor_args", {})["youtubetab"] = {"approximate_date": [""]}
    url = f"https://www.youtube.com/channel/{req['channel_id']}/{req['tab']}"
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except DownloadError as e:
        if any(s in str(e) for s in _NO_TAB):
            return {"entries": [], "missing_tab": True}
        raise
    return {"entries": _entries(info), "missing_tab": False}


def _best_thumb(e: dict[str, Any]) -> str | None:
    thumbs = [t for t in e.get("thumbnails") or [] if t.get("url")]
    if not thumbs:
        return e.get("thumbnail")
    return max(thumbs, key=lambda t: (t.get("width") or 0) * (t.get("height") or 0))["url"]


def op_feed(req: dict[str, Any]) -> dict[str, Any]:
    """Flat-list any feed or tab (:ytrec, :ytsubs, :ythis, /@x/channels, a playlist...).

    Entries are videos, channels or playlists; callers sort them out by ``kind``.
    """
    import yt_dlp

    opts = base_opts(req) | {"extract_flat": "in_playlist", "ignoreerrors": False}
    opts["playlistend"] = int(req.get("limit") or 50)
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(req["url"], download=False)
    entries = []
    for e in info.get("entries") or []:
        if not e or not e.get("id"):
            continue
        ie = e.get("ie_key") or ""
        eid: str = e["id"]
        if ie == "Youtube" or (len(eid) == 11 and not eid.startswith(("UC", "PL"))):
            kind = "video"
        elif eid.startswith("UC") and len(eid) == 24:
            kind = "channel"
        else:
            kind = "playlist"
        handle = e.get("uploader_id")
        entries.append(
            {
                "kind": kind,
                "id": eid,
                "title": e.get("title") or "",
                "channel_id": eid if kind == "channel" else e.get("channel_id"),
                "channel": e.get("channel") or e.get("uploader"),
                "handle": handle if handle and str(handle).startswith("@") else None,
                "duration": e.get("duration"),
                "thumb": _best_thumb(e),
                "url": e.get("url"),
            }
        )
    return {"title": info.get("title") or "", "entries": entries}


OPS = {
    "version": op_version,
    "channel_info": op_channel_info,
    "video_info": op_video_info,
    "list_tab": op_list_tab,
    "playlist": op_playlist,
    "feed": op_feed,
}


def main() -> int:
    activate()
    req = json.loads(sys.stdin.read() or "{}")
    try:
        result = OPS[req["op"]](req)
        out = {"ok": True, "result": result}
    except Exception as e:  # report every failure as data; the parent classifies it
        out = {"ok": False, "error": str(e), "type": type(e).__name__}
    sys.stdout.write(json.dumps(out) + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
