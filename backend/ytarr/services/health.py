"""Health checks shown on the System page (and as a badge in the nav)."""

from __future__ import annotations

import shutil
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

from sqlalchemy import func
from sqlmodel import Session, select

from ytarr.config import get_env
from ytarr.db.models import Channel, Video, VideoStatus, utcnow
from ytarr.plex import config as plex_config
from ytarr.services import cookies, deps, jobs, library, pot, ytdlp_manager
from ytarr.services import settings as settings_svc
from ytarr.services.ytdlp import paused_until

LOW_DISK_WARN = 20 * 1024**3
COOKIES_WARN = timedelta(days=14)
POT_GRACE = timedelta(minutes=2)  # ride out restarts


@dataclass
class Check:
    level: Literal["error", "warning", "info"]
    source: str
    message: str
    link: str | None = None


def run_checks(s: Session, *, scheduler_running: bool) -> list[dict[str, Any]]:
    app = settings_svc.load_settings(s)
    env = get_env()
    out: list[Check] = []

    if not library.media_root_available(app):
        out.append(
            Check(
                "error",
                "storage",
                f"The media folder {env.media_dir} is empty or missing. Is the volume mounted?",
                "/system",
            )
        )
    try:
        free = shutil.disk_usage(env.media_dir).free
        if free < 2 * 1024**3:
            out.append(
                Check("error", "storage", "Under 2 GB free on the media disk; downloads paused")
            )
        elif free < LOW_DISK_WARN:
            out.append(
                Check("warning", "storage", f"Only {free / 1e9:.0f} GB free on the media disk")
            )
    except OSError:
        pass

    if until := paused_until():
        out.append(
            Check(
                "warning",
                "youtube",
                f"YouTube is throttling this server; downloads resume {until:%Y-%m-%d %H:%M} UTC. "
                "Uploading cookies can help.",
                "/settings",
            )
        )

    yt = ytdlp_manager.state()
    if yt.get("last_error"):
        out.append(Check("warning", "yt-dlp", f"yt-dlp: {yt['last_error']}"))
    elif (
        yt.get("latest")
        and yt.get("installed")
        and ytdlp_manager.is_newer(yt["latest"], yt["installed"])
    ):
        out.append(
            Check(
                "warning",
                "yt-dlp",
                f"yt-dlp {yt['latest']} is available (running {yt['installed']}). "
                "Old versions stop working as YouTube changes.",
            )
        )

    p = pot.server
    if p.status in ("failed", "unreachable") and p.since and utcnow() - p.since > POT_GRACE:
        out.append(
            Check(
                "warning",
                "youtube",
                f"{p.error}. Without PO tokens, some downloads may fail or come out in low "
                "quality.",
                "/settings",
            )
        )

    if not env.disable_scheduler and not scheduler_running:
        out.append(Check("error", "scheduler", "The background scheduler is not running"))
    else:
        rss = jobs.last_runs().get("rss")
        limit = timedelta(minutes=app.rss_interval_minutes * 3)
        if rss and utcnow() - datetime.fromisoformat(rss["finished_at"]) > limit:
            out.append(
                Check("warning", "scheduler", "New uploads haven't been checked for a while")
            )

    last_cleanup = jobs.last_runs().get("cleanup")
    if last_cleanup and not last_cleanup.get("ok"):
        out.append(
            Check(
                "warning",
                "cleanup",
                f"The last cleanup run failed: {last_cleanup.get('error')}",
                "/cleanup",
            )
        )

    plex = plex_config.load(s)
    last_plex = jobs.last_runs().get("plex_sync")
    if plex.configured and last_plex and not last_plex.get("ok"):
        out.append(Check("warning", "plex", f"Plex sync failed: {last_plex.get('error')}", "/plex"))

    errors = s.exec(
        select(func.count()).where(Channel.sync_error != None, Channel.terminated == False)  # noqa: E711, E712
    ).one()
    if errors:
        out.append(
            Check(
                "warning",
                "channels",
                f"{errors} channel(s) failed their last sync",
                "/channels?f=error",
            )
        )
    gone = s.exec(select(func.count()).where(Channel.terminated == True)).one()  # noqa: E712
    if gone:
        out.append(
            Check(
                "info",
                "channels",
                f"{gone} channel(s) no longer exist on YouTube",
                "/channels?f=error",
            )
        )
    failed = s.exec(select(func.count()).where(Video.status == VideoStatus.FAILED)).one()
    if failed:
        out.append(
            Check("warning", "downloads", f"{failed} download(s) failed", "/queue?tab=failed")
        )
    if env.cookies_path.exists():
        if expiry := cookies.file_expiry(env.cookies_path):
            left = expiry - utcnow()
            if left <= timedelta(0):
                out.append(
                    Check(
                        "warning",
                        "cookies",
                        "The YouTube cookies have expired. Upload a fresh cookies file.",
                        "/settings",
                    )
                )
            elif left < COOKIES_WARN:
                days = max(left.days, 1)
                out.append(
                    Check(
                        "warning",
                        "cookies",
                        f"The YouTube cookies expire in {days} day{'s' if days != 1 else ''}. "
                        "Upload a fresh cookies file.",
                        "/settings",
                    )
                )
    else:
        out.append(
            Check(
                "info",
                "youtube",
                "No cookies uploaded. Fine for most channels; needed for age-restricted or "
                "members-only videos, and helps if YouTube starts asking to sign in.",
                "/settings",
            )
        )
    out += [Check(**c) for c in deps.health()]
    return [asdict(c) for c in out]
