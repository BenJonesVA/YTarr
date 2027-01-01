"""Library statistics: daily snapshots for growth charts, and the numbers behind the Stats page."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import func
from sqlmodel import Session, col, select

from ytarr.db.models import (
    ActivityEvent,
    Channel,
    CleanupEvent,
    StatSnapshot,
    Video,
    VideoKind,
    VideoStatus,
    utcnow,
)
from ytarr.db.session import session_scope
from ytarr.plex import config as plex_config
from ytarr.services import library, watching
from ytarr.services import settings as settings_svc

BACKFILL_DAYS = 365
ON_DISK = Video.status == VideoStatus.DOWNLOADED


def _today() -> date:
    return utcnow().date()


def _start_of(d: date) -> datetime:
    return datetime.combine(d, time(), UTC)


def _free(s: Session) -> int | None:
    try:
        return library.media_size_free(settings_svc.load_settings(s))
    except OSError:
        return None


def current(s: Session) -> StatSnapshot:
    videos, size, watched = s.exec(
        select(
            func.count(),
            func.coalesce(func.sum(Video.size_bytes), 0),
            func.count(col(Video.plex_views)).filter(col(Video.plex_views) > 0, watching.TRACKED),
        ).where(ON_DISK)
    ).one()
    return StatSnapshot(
        day=_today().isoformat(),
        channels=s.exec(select(func.count()).select_from(Channel)).one(),
        videos=videos,
        bytes=size,
        watched=watched,
        free_bytes=_free(s),
    )


def _backfill(s: Session, first: date) -> None:
    """Before any snapshot exists, estimate past days from the files on disk now (when each was
    downloaded). Videos deleted since then aren't counted: they're gone from the records' sizes."""
    rows = s.exec(
        select(func.date(Video.downloaded_at), func.count(), func.sum(Video.size_bytes))
        .where(ON_DISK, col(Video.downloaded_at).is_not(None))
        .group_by(func.date(Video.downloaded_at))
    ).all()
    per_day = {d: (n, b or 0) for d, n, b in rows if d}
    if not per_day:
        return
    start = max(date.fromisoformat(min(per_day)), first - timedelta(days=BACKFILL_DAYS))
    videos = size = 0
    for d, (n, b) in per_day.items():
        if date.fromisoformat(d) < start:
            videos, size = videos + n, size + b
    day = start
    while day < first:
        n, b = per_day.get(day.isoformat(), (0, 0))
        videos, size = videos + n, size + b
        s.add(StatSnapshot(day=day.isoformat(), videos=videos, bytes=size))
        day += timedelta(days=1)


def snapshot() -> None:
    """Record today's numbers (the scheduler calls this hourly; the last run of a day stays)."""
    with session_scope() as s:
        if s.exec(select(func.count()).select_from(StatSnapshot)).one() == 0:
            _backfill(s, _today())
        s.merge(current(s))


def _per_day(s: Session, column: Any, since: date, *where: Any, value: Any = None) -> dict:
    day = func.date(column)
    q = (
        select(day, func.count(), func.coalesce(func.sum(value), 0) if value is not None else 0)
        .where(column >= _start_of(since), *where)
        .group_by(day)
    )
    return {d: (n, b) for d, n, b in s.exec(q).all()}


def overview(s: Session, days: int) -> dict[str, Any]:
    today = _today()
    since = today - timedelta(days=days - 1)
    now = current(s)
    snaps = {
        r.day: r
        for r in s.exec(select(StatSnapshot).where(StatSnapshot.day >= since.isoformat())).all()
    }
    snaps[now.day] = now
    downloads = _per_day(s, Video.downloaded_at, since, value=Video.size_bytes)
    cleaned = _per_day(s, CleanupEvent.ts, since, value=CleanupEvent.bytes_freed)
    failed = _per_day(
        s,
        ActivityEvent.ts,
        since,
        ActivityEvent.kind == "download",
        ActivityEvent.level == "error",
    )
    series = []
    for i in range(days):
        d = (since + timedelta(days=i)).isoformat()
        snap = snaps.get(d)
        series.append(
            {
                "day": d,
                "downloads": downloads.get(d, (0, 0))[0],
                "downloaded_bytes": downloads.get(d, (0, 0))[1],
                "cleaned": cleaned.get(d, (0, 0))[0],
                "cleaned_bytes": cleaned.get(d, (0, 0))[1],
                "failed": failed.get(d, (0, 0))[0],
                "library_bytes": snap.bytes if snap else None,
                "library_videos": snap.videos if snap else None,
            }
        )

    status = dict(s.exec(select(Video.status, func.count()).group_by(Video.status)).all())
    kinds = dict(s.exec(select(Video.kind, func.count()).where(ON_DISK).group_by(Video.kind)).all())
    hours = s.exec(select(func.coalesce(func.sum(Video.duration), 0)).where(ON_DISK)).one()
    tracked = s.exec(select(func.count()).where(ON_DISK, watching.TRACKED)).one()
    paused = s.exec(select(func.count()).where(col(Channel.paused))).one()
    freed_total = s.exec(select(func.coalesce(func.sum(CleanupEvent.bytes_freed), 0))).one()
    top = s.exec(
        select(
            Channel.id,
            Channel.name,
            Channel.ignore_watching,
            func.count(col(Video.id)),
            func.coalesce(func.sum(Video.size_bytes), 0),
            func.count(col(Video.plex_views)).filter(col(Video.plex_views) > 0),
        )
        .join(Video, col(Video.channel_id) == Channel.id)
        .where(ON_DISK)
        .group_by(Channel.id)
        .order_by(func.sum(Video.size_bytes).desc())
        .limit(10)
    ).all()
    return {
        "days": days,
        "plex": plex_config.load(s).configured,
        "totals": {
            "channels": now.channels,
            "paused_channels": paused,
            "videos": now.videos,
            "bytes": now.bytes,
            "free_bytes": now.free_bytes,
            "watched": now.watched,
            "tracked": tracked,  # videos whose watching counts: what "watched" is out of
            "hours": round(hours / 3600, 1),
            "shorts": kinds.get(VideoKind.SHORT, 0),
            "lives": kinds.get(VideoKind.LIVE, 0),
            "queued": status.get(VideoStatus.QUEUED, 0) + status.get(VideoStatus.DOWNLOADING, 0),
            "failed": status.get(VideoStatus.FAILED, 0),
            "skipped": status.get(VideoStatus.SKIPPED, 0),
            "deleted": status.get(VideoStatus.DELETED, 0),
            "freed_bytes": freed_total,
        },
        "series": series,
        "top_channels": [
            {"id": cid, "name": name, "videos": n, "bytes": b, "watched": None if ignored else w}
            for cid, name, ignored, n, b, w in top
        ],
    }


def channel(s: Session, channel_id: str) -> dict[str, Any]:
    status = dict(
        s.exec(
            select(Video.status, func.count())
            .where(Video.channel_id == channel_id)
            .group_by(Video.status)
        ).all()
    )
    videos, size, watched, avg = s.exec(
        select(
            func.count(),
            func.coalesce(func.sum(Video.size_bytes), 0),
            func.count(col(Video.plex_views)).filter(col(Video.plex_views) > 0),
            func.avg(Video.duration),
        ).where(Video.channel_id == channel_id, ON_DISK)
    ).one()
    # Uploads per month over the last year, from every video YTarr knows of (downloaded or not).
    today = _today()
    y, m = (today.year, today.month - 11) if today.month > 11 else (today.year - 1, today.month + 1)
    start = date(y, m, 1)
    month = func.strftime("%Y-%m", Video.published_at)
    per_month = dict(
        s.exec(
            select(month, func.count())
            .where(Video.channel_id == channel_id, col(Video.published_at) >= _start_of(start))
            .group_by(month)
        ).all()
    )
    months = []
    for _ in range(12):
        key = f"{y:04d}-{m:02d}"
        months.append({"month": key, "uploads": per_month.get(key, 0)})
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    recent = [
        p
        for p in s.exec(
            select(Video.published_at)
            .where(Video.channel_id == channel_id, col(Video.published_at).is_not(None))
            .order_by(col(Video.published_at).desc())
            .limit(21)
        ).all()
        if p
    ]
    gaps = [(a - b).total_seconds() / 86400 for a, b in zip(recent, recent[1:], strict=False)]
    freed = s.exec(
        select(func.coalesce(func.sum(CleanupEvent.bytes_freed), 0)).where(
            CleanupEvent.channel_id == channel_id
        )
    ).one()
    return {
        "downloaded": videos,
        "bytes": size,
        "watched": None if channel_id in watching.ignored(s) else watched,
        "avg_duration": round(avg) if avg else None,
        "known": sum(status.values()),
        "queued": status.get(VideoStatus.QUEUED, 0) + status.get(VideoStatus.DOWNLOADING, 0),
        "skipped": status.get(VideoStatus.SKIPPED, 0),
        "failed": status.get(VideoStatus.FAILED, 0),
        "deleted": status.get(VideoStatus.DELETED, 0),
        "freed_bytes": freed,
        "days_between_uploads": round(sum(gaps) / len(gaps), 1) if gaps else None,
        "uploads_per_month": months,
        "plex": plex_config.load(s).configured,
    }
