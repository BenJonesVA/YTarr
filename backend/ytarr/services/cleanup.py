"""Runs cleanup rules: marks matching videos "Leaving soon", deletes them after the grace period.

Live rules run in id order and share one picture of the disk, so a later rule sees what earlier
ones already picked. Dry-run rules are evaluated afterwards on a copy and change nothing. A video
that stops matching (or gets pinned) loses its "Leaving soon" mark on the next pass.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlmodel import Session, col, select

from ytarr.db.models import Channel, CleanupEvent, RuleGroup, Video, VideoStatus, utcnow
from ytarr.db.session import session_scope
from ytarr.logs import get_logger
from ytarr.plex import changes as plex_changes
from ytarr.rules import engine
from ytarr.rules.schema import Group
from ytarr.services import activity, hub, jobs, library, notify
from ytarr.services import settings as settings_svc

log = get_logger(__name__)


class MediaUnavailable(RuntimeError):
    pass


@dataclass
class Result:
    marked: int = 0  # newly "Leaving soon"
    leaving: int = 0  # all "Leaving soon" after the pass
    unmarked: int = 0  # no longer matched
    deleted: int = 0
    freed: int = 0
    dry_run: dict[int, int] = field(default_factory=dict)  # rule id -> would match

    def summary(self) -> str:
        parts = [f"{self.deleted} deleted ({self.freed / 1e9:.1f} GB)"] if self.deleted else []
        if self.leaving:
            new = f" ({self.marked} new)" if self.marked else ""
            parts.append(f"{self.leaving} leaving soon{new}")
        if self.unmarked:
            parts.append(f"{self.unmarked} no longer leaving")
        if self.dry_run:
            parts.append(f"dry runs would remove {sum(self.dry_run.values())}")
        return ", ".join(parts) or "Nothing to do"


def disk_free(s: Session) -> int:
    try:
        return library.media_size_free(settings_svc.load_settings(s))
    except OSError:
        return 0


def preview(s: Session, conditions: Group, channel_ids: list[str]) -> list[engine.Video]:
    """What one rule would pick on its own, right now."""
    lib = engine.load(s, disk_free(s))
    return engine.evaluate(conditions, channel_ids, lib, lib.state.copy(), utcnow())


def run(s: Session, *, delete: bool = True, now: datetime | None = None) -> Result:
    """One pass. With ``delete=False`` only the "Leaving soon" marks are brought up to date."""
    now = now or utcnow()
    app = settings_svc.load_settings(s)
    if delete and not library.media_root_available(app):
        raise MediaUnavailable("media folder looks unmounted; cleanup skipped")
    rules = list(s.exec(select(RuleGroup).where(RuleGroup.enabled).order_by(RuleGroup.id)).all())
    lib = engine.load(s, disk_free(s))
    state = lib.state
    picked_by: dict[str, RuleGroup] = {}
    res = Result()

    for r in (r for r in rules if not r.dry_run):
        got = engine.evaluate(_tree(r), r.channel_ids, lib, state, now, picked_by.keys())
        for v in got:
            picked_by[v.id] = r
        _stats(r, got, now)
    for r in (r for r in rules if r.dry_run):
        got = engine.evaluate(_tree(r), r.channel_ids, lib, state.copy(), now, picked_by.keys())
        _stats(r, got, now)
        res.dry_run[r.id or 0] = len(got)  # type: ignore[index]

    names: dict[str, str] = dict(s.exec(select(Channel.id, Channel.name)).all())
    for v in lib.candidates:
        r = picked_by.get(v.id)
        if r is None:
            if v.leaving_at is not None:
                v.leaving_at, v.leaving_rule_id = None, None
                s.add(v)
                res.unmarked += 1
            continue
        if v.leaving_at is None:
            v.leaving_at, v.leaving_rule_id = now + timedelta(days=r.grace_days), r.id
            s.add(v)
            res.marked += 1
        if delete and v.leaving_at <= now:
            _delete(s, v, r, names.get(v.channel_id, v.channel_id), res)
        else:
            res.leaving += 1

    # Marks on videos that aren't candidates any more (pinned, deleted by hand, re-downloading).
    stale = s.exec(
        select(Video).where(
            col(Video.leaving_at).is_not(None),
            (Video.status != VideoStatus.DOWNLOADED) | col(Video.pinned),
        )
    ).all()
    for v in stale:
        v.leaving_at, v.leaving_rule_id = None, None
        s.add(v)

    if delete and (res.deleted or res.marked or res.unmarked):
        activity.record(s, "cleanup", f"Cleanup: {res.summary()}")
        if res.deleted or res.marked:
            notify.emit(notify.Event.CLEANUP, "YTarr cleanup", res.summary())
    if res.marked or res.unmarked or res.deleted or stale:
        plex_changes.leaving_changed()
    if res.marked or res.unmarked or res.deleted:
        hub.publish({"type": "video"})
    return res


def _tree(r: RuleGroup) -> Group:
    return Group.model_validate(r.conditions)


def _stats(r: RuleGroup, got: list[Video], now: datetime) -> None:
    r.last_run_at = now
    r.last_matched = len(got)
    r.last_matched_bytes = sum(v.size_bytes for v in got)


def _delete(s: Session, v: Video, r: RuleGroup, channel_name: str, res: Result) -> None:
    freed = library.delete_files(v)
    s.add(
        CleanupEvent(
            video_id=v.id,
            channel_id=v.channel_id,
            channel_name=channel_name,
            title=v.title,
            rule_id=r.id,
            rule_name=r.name,
            bytes_freed=freed,
        )
    )
    v.status, v.removed_reason = VideoStatus.DELETED, f"rule: {r.name}"
    v.file_path, v.files, v.size_bytes = None, [], 0
    v.leaving_at, v.leaving_rule_id = None, None
    s.add(v)
    res.deleted += 1
    res.freed += freed
    log.info("cleanup deleted video", video_id=v.id, rule=r.name, freed=freed)


def refresh_marks() -> None:
    """Re-evaluate without deleting, after rules or pins change, so the UI is up to date."""
    with session_scope() as s:
        run(s, delete=False)


async def scheduled_run() -> None:
    with jobs.track("cleanup") as job:
        with session_scope() as s:
            res = run(s)
        job.summary = res.summary()
