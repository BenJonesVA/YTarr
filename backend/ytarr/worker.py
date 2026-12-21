"""Download one video. Run as ``python -m ytarr.worker`` (one fresh process per download).

stdin: one JSON job. stdout: JSON lines (``start``, ``progress``, then ``done``/``error``/``live``).
Files land in ``job["out_dir"]`` named ``<video_id>.*``; the parent renames them into the library.
"""

from __future__ import annotations

import json
import sys
import time
from typing import Any

from ytarr.ytdlp_ops import base_opts
from ytarr.ytdlp_path import activate


def emit(**event: Any) -> None:
    sys.stdout.write(json.dumps(event, default=str) + "\n")
    sys.stdout.flush()


class _Progress:
    def __init__(self) -> None:
        self.last = 0.0

    def __call__(self, d: dict[str, Any]) -> None:
        now = time.monotonic()
        if d.get("status") == "downloading" and now - self.last < 1.0:
            return
        self.last = now
        emit(
            type="progress",
            status=d.get("status"),
            downloaded=d.get("downloaded_bytes"),
            total=d.get("total_bytes") or d.get("total_bytes_estimate"),
            speed=d.get("speed"),
            eta=d.get("eta"),
        )


def add_sponsorblock(ydl: Any, job: dict[str, Any]) -> None:
    """Fetch SponsorBlock segments before downloading; ModifyChapters (in build_opts) then marks
    them as chapters or cuts them out. An unreachable SponsorBlock API never fails a download."""
    cats = job.get("sponsorblock_categories")
    if job.get("sponsorblock") not in ("mark", "remove") or not cats:
        return
    from yt_dlp.postprocessor import SponsorBlockPP as _Base
    from yt_dlp.utils import PostProcessingError

    class SponsorBlockPP(_Base):  # the class name is what yt-dlp shows in its messages
        def run(self, info: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
            try:
                return super().run(info)
            except PostProcessingError as e:
                self.report_warning(f"Skipping SponsorBlock: {e}")
                return [], info

    ydl.add_post_processor(SponsorBlockPP(ydl, categories=cats), when="after_filter")


def build_opts(job: dict[str, Any]) -> dict[str, Any]:
    h = int(job.get("max_height") or 1080)
    container = job.get("container") or "mp4"
    opts = base_opts(job) | {
        "outtmpl": {"default": "%(id)s.%(ext)s"},
        "paths": {"home": job["out_dir"], "temp": job["out_dir"]},
        "format": f"bv*[height<={h}]+ba/b[height<={h}]/bv*+ba/b",
        # mp4: prefer H.264/AAC, which every Plex client direct-plays. mkv: best codecs.
        "format_sort": [f"res:{h}", "vcodec:h264", "acodec:aac"]
        if container == "mp4"
        else [f"res:{h}"],
        "merge_output_format": container,
        "writeinfojson": True,
        "clean_infojson": True,
        "writethumbnail": True,
        "continuedl": True,
        "retries": 5,
        "fragment_retries": 5,
        "concurrent_fragment_downloads": 2,
        "progress_hooks": [_Progress()],
        "postprocessors": [
            {"key": "FFmpegThumbnailsConvertor", "format": "jpg", "when": "before_dl"},
            {"key": "FFmpegMetadata", "add_metadata": True, "add_chapters": True},
        ],
    }
    if job.get("rate_limit"):
        from yt_dlp.utils import parse_bytes

        opts["ratelimit"] = parse_bytes(job["rate_limit"])
    if job.get("sponsorblock") == "remove" and job.get("sponsorblock_categories"):
        # Cut the segments; ModifyChapters must run before FFmpegMetadata writes the chapters.
        opts["postprocessors"].insert(
            1,
            {
                "key": "ModifyChapters",
                "remove_sponsor_segments": job["sponsorblock_categories"],
                "force_keyframes": False,
            },
        )
    elif job.get("sponsorblock") == "mark" and job.get("sponsorblock_categories"):
        opts["postprocessors"].insert(1, {"key": "ModifyChapters"})
    if job.get("subtitles"):
        langs = [s.strip() for s in str(job.get("subtitle_langs") or "en").split(",") if s.strip()]
        opts |= {"writesubtitles": True, "subtitleslangs": langs, "sleep_interval_subtitles": 3}
        opts["postprocessors"].append({"key": "FFmpegSubtitlesConvertor", "format": "srt"})
    return opts


_KEEP = (
    "id",
    "title",
    "description",
    "channel_id",
    "channel",
    "uploader_id",
    "timestamp",
    "release_timestamp",
    "upload_date",
    "duration",
    "height",
    "width",
    "live_status",
    "was_live",
    "media_type",
    "ext",
    "filesize_approx",
)


def main() -> int:
    activate()
    import yt_dlp
    from yt_dlp.utils import DownloadError

    job = json.loads(sys.stdin.read())
    emit(type="start", version=yt_dlp.version.__version__)
    url = f"https://www.youtube.com/watch?v={job['video_id']}"
    try:
        with yt_dlp.YoutubeDL(build_opts(job)) as ydl:
            info = ydl.extract_info(url, download=False)
            live = info.get("live_status")
            if live in ("is_upcoming", "is_live", "post_live"):
                emit(type="live", live_status=live, release_timestamp=info.get("release_timestamp"))
                return 0
            add_sponsorblock(ydl, job)  # after the first pass, so segments are fetched once
            info = ydl.process_ie_result(info, download=True)
        downloads = info.get("requested_downloads") or []
        filepath = downloads[0].get("filepath") if downloads else None
        emit(type="done", info={k: info.get(k) for k in _KEEP}, filepath=filepath)
    except DownloadError as e:
        emit(type="error", message=str(e))
    except Exception as e:  # surface anything unexpected to the parent as a failure
        emit(type="error", message=f"{type(e).__name__}: {e}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
