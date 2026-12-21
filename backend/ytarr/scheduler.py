from __future__ import annotations

from datetime import UTC, datetime, timedelta

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from ytarr.db.session import session_scope
from ytarr.plex import config as plex_config
from ytarr.plex import sync as plex_sync
from ytarr.services import (
    backup,
    cleanup,
    deps,
    jobs,
    notify,
    poller,
    recommend,
    release,
    stats,
    ytdlp_manager,
)
from ytarr.services import settings as settings_svc

RECS_HOURS = 12
scheduler = AsyncIOScheduler(
    job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 3600}
)


def configure() -> None:
    """(Re)build jobs from current settings. Called at startup and after settings change."""
    with session_scope() as s:
        app = settings_svc.load_settings(s)
        plex = plex_config.load(s)
    rss_minutes = app.rss_interval_minutes
    scheduler.add_job(
        poller.poll_rss,
        IntervalTrigger(minutes=rss_minutes, jitter=rss_minutes * 6),  # ±10%
        id="rss",
        replace_existing=True,
    )
    # Full sync runs hourly but each channel is only listed once per full_sync_hours.
    scheduler.add_job(
        poller.full_sync,
        IntervalTrigger(hours=1, jitter=600),
        id="full_sync",
        replace_existing=True,
    )
    scheduler.add_job(
        ytdlp_manager.scheduled_check,
        IntervalTrigger(hours=24, jitter=1800),
        id="ytdlp_update",
        replace_existing=True,
    )
    scheduler.add_job(
        release.check,
        IntervalTrigger(hours=24, jitter=1800),
        id="release_check",
        replace_existing=True,
    )
    scheduler.add_job(
        deps.scheduled_check,
        IntervalTrigger(hours=24, start_date=_continue_from(deps.JOB, 24), jitter=1800),
        id=deps.JOB,
        replace_existing=True,
    )

    hours = app.cleanup_interval_hours
    scheduler.add_job(
        cleanup.scheduled_run,
        IntervalTrigger(hours=hours, start_date=_continue_from("cleanup", hours), jitter=300),
        id="cleanup",
        replace_existing=True,
    )

    # Scans and collection updates are batched: changes are noted, then sent every few seconds.
    scheduler.add_job(
        plex_sync.flush, IntervalTrigger(seconds=15), id="plex_flush", replace_existing=True
    )
    if plex.configured:
        scheduler.add_job(
            plex_sync.scheduled_sync,
            IntervalTrigger(minutes=plex.sync_minutes, jitter=60),
            id="plex_sync",
            replace_existing=True,
            next_run_time=datetime.now(UTC) + timedelta(seconds=30),
        )
    elif scheduler.get_job("plex_sync"):
        scheduler.remove_job("plex_sync")
    scheduler.add_job(
        recommend.scheduled_refresh,
        IntervalTrigger(hours=RECS_HOURS, start_date=_continue_from("recommendations", RECS_HOURS)),
        id="recommendations",
        replace_existing=True,
    )
    if app.backup_enabled:
        scheduler.add_job(
            backup.scheduled_run,
            IntervalTrigger(hours=24, start_date=_continue_from("backup", 24), jitter=600),
            id="backup",
            replace_existing=True,
        )
    elif scheduler.get_job("backup"):
        scheduler.remove_job("backup")
    scheduler.add_job(notify.flush, IntervalTrigger(seconds=30), id="notify", replace_existing=True)
    scheduler.add_job(
        notify.check_health,
        IntervalTrigger(minutes=5),
        id="notify_health",
        replace_existing=True,
        next_run_time=datetime.now(UTC) + timedelta(minutes=2),
    )
    scheduler.add_job(
        stats.snapshot,
        IntervalTrigger(hours=1),
        id="stats",
        replace_existing=True,
        next_run_time=datetime.now(UTC) + timedelta(seconds=90),
    )


def _continue_from(job: str, hours: int) -> datetime:
    """Continue the interval from the last run, so frequent restarts don't keep postponing it."""
    now = datetime.now(UTC)
    last = jobs.last_runs().get(job, {}).get("finished_at")
    first = now + timedelta(minutes=5)
    if last:
        due = datetime.fromisoformat(last) + timedelta(hours=hours)
        first = max(first, due)
    return first - timedelta(hours=hours)  # IntervalTrigger's first fire is start + interval


def start() -> None:
    configure()
    scheduler.start()
    # Kick a first pass shortly after boot.
    soon = datetime.now(UTC)
    scheduler.add_job(
        ytdlp_manager.scheduled_check,
        "date",
        run_date=soon + timedelta(seconds=20),
        id="ytdlp_boot",
    )
    scheduler.add_job(
        release.check, "date", run_date=soon + timedelta(seconds=40), id="release_boot"
    )
    scheduler.add_job(
        poller.full_sync, "date", run_date=soon + timedelta(seconds=60), id="sync_boot"
    )


def shutdown() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
