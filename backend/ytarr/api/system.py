from __future__ import annotations

import asyncio
import os
import shutil
from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError
from sqlmodel import Session

from ytarr import __version__, permissions, scheduler
from ytarr.auth import require_admin, require_perm, require_user
from ytarr.config import get_env
from ytarr.db.models import Role, User
from ytarr.db.session import get_session
from ytarr.permissions import Perm
from ytarr.plex import sync as plex_sync
from ytarr.services import (
    activity,
    backup,
    cleanup,
    cookies,
    deps,
    jobs,
    library,
    poller,
    pot,
    recommend,
    release,
    ytdlp_manager,
)
from ytarr.services import health as health_svc
from ytarr.services import settings as settings_svc
from ytarr.services.queue import queue
from ytarr.services.ytdlp import clear_throttle, paused_until
from ytarr.tasks import spawn

router = APIRouter(prefix="/api", tags=["system"])
auth = [Depends(require_admin)]
MAX_COOKIES_BYTES = 1024 * 1024


@router.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, "version": __version__}


@router.get("/settings", dependencies=auth)
def get_settings(s: Session = Depends(get_session)) -> dict[str, Any]:
    path = get_env().cookies_path
    expiry = cookies.file_expiry(path) if path.exists() else None
    return settings_svc.load_settings(s).model_dump() | {
        "cookies_present": path.exists(),
        "cookies_expire_at": expiry.isoformat() if expiry else None,
    }


@router.put("/settings", dependencies=auth)
def put_settings(body: dict[str, Any], s: Session = Depends(get_session)) -> dict[str, Any]:
    body.pop("cookies_present", None)
    body.pop("cookies_expire_at", None)
    try:
        new = settings_svc.AppSettings.model_validate(
            settings_svc.load_settings(s).model_dump() | body
        )
    except ValidationError as e:
        raise HTTPException(422, e.errors(include_url=False, include_context=False)) from e
    settings_svc.save_settings(s, new)
    s.commit()
    if scheduler.scheduler.running:
        scheduler.configure()
    queue.wake()
    pot.server.wake()
    return get_settings(s)


@router.post("/settings/cookies", dependencies=auth)
async def upload_cookies(file: UploadFile, s: Session = Depends(get_session)) -> dict[str, Any]:
    data = await file.read(MAX_COOKIES_BYTES + 1)
    if len(data) > MAX_COOKIES_BYTES:
        raise HTTPException(413, "Cookies file is larger than 1 MB")
    text = data.decode("utf-8", errors="replace")
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.startswith("#")]
    if not lines or not all(len(ln.split("\t")) >= 7 for ln in lines):
        raise HTTPException(422, "Not a Netscape-format cookies.txt file")
    if not any("youtube.com" in ln.split("\t")[0] for ln in lines):
        raise HTTPException(422, "The file has no youtube.com cookies")
    dest = get_env().cookies_path
    tmp = dest.with_suffix(".upload")
    tmp.write_bytes(data)
    os.chmod(tmp, 0o600)
    os.replace(tmp, dest)
    activity.record(s, "settings", "Cookies file uploaded")
    s.commit()
    return {"cookies_present": True, "lines": len(lines)}


@router.delete("/settings/cookies", dependencies=auth)
def delete_cookies(s: Session = Depends(get_session)) -> dict[str, bool]:
    get_env().cookies_path.unlink(missing_ok=True)
    activity.record(s, "settings", "Cookies file removed")
    s.commit()
    return {"cookies_present": False}


@router.get("/system", dependencies=auth)
def system(s: Session = Depends(get_session)) -> dict[str, Any]:
    app = settings_svc.load_settings(s)
    env = get_env()
    try:
        du = shutil.disk_usage(env.media_dir)
        disk = {"total": du.total, "free": du.free, "used": du.used}
    except OSError:
        disk = None
    until = paused_until()
    return {
        "version": __version__,
        "release": release.state(),
        "ytdlp": ytdlp_manager.state(),
        "pot": pot.server.state(),
        "media_dir": str(env.media_dir),
        "library_dir": str(library.library_root(app)),
        "media_available": library.media_root_available(app),
        "disk": disk,
        "throttled_until": until.isoformat() if until else None,
        "queue_paused_reason": queue.paused_reason,
    }


@router.post("/system/release/check", dependencies=auth)
async def release_check() -> dict[str, Any]:
    return await release.check()


@router.get("/system/dependencies", dependencies=auth)
async def dependencies() -> dict[str, Any]:
    audit = deps.get_audit()
    ignores = deps.get_ignores()
    if audit:
        for f in audit["findings"]:
            f["ignored"] = ignores.get(deps.ignore_key(f))
    elif not deps.enabled() or deps.JOB not in jobs.running:
        # Before the first check, still list what's installed.
        pkgs = await asyncio.to_thread(deps.inventory)
        audit = {"packages": [asdict(p) for p in pkgs], "findings": [], "checked_at": None}
    return {
        "enabled": deps.enabled(),
        "running": deps.JOB in jobs.running,
        "components": deps.COMPONENTS,
        "audit": audit,
    }


@router.post("/system/dependencies/check", dependencies=auth, status_code=202)
async def dependencies_check() -> dict[str, bool]:
    if not deps.enabled():
        raise HTTPException(409, "The dependency check is turned off in Settings")
    if deps.JOB not in jobs.running:
        spawn(deps.scheduled_check())
        await asyncio.sleep(0.05)
    return {"ok": True}


class IgnoreBody(BaseModel):
    key: str = Field(min_length=1, max_length=300)
    reason: str | None = Field(None, max_length=500)


@router.put("/system/dependencies/ignore", dependencies=auth)
def dependencies_ignore(body: IgnoreBody) -> dict[str, bool]:
    """Ignore a finding with a reason, so it can be revisited; a null reason alerts again."""
    reason = body.reason.strip() if body.reason is not None else None
    if reason == "":
        raise HTTPException(422, "Say why it's safe to ignore, so it can be revisited later")
    deps.set_ignore(body.key, reason)
    return {"ok": True}


@router.post("/system/ytdlp/check", dependencies=auth)
async def ytdlp_check(update: bool = False) -> dict[str, Any]:
    if update:
        # Updates can take a minute; run in background and let the UI poll /api/system.
        spawn(ytdlp_manager.check(update=True))
        await asyncio.sleep(0.1)
        return ytdlp_manager.state()
    return await ytdlp_manager.check(update=False)


@router.post("/system/throttle/clear", dependencies=auth)
def throttle_clear() -> dict[str, bool]:
    clear_throttle()
    queue.wake()
    return {"ok": True}


@router.get("/system/health", dependencies=auth)
def system_health(s: Session = Depends(get_session)) -> list[dict[str, Any]]:
    return health_svc.run_checks(s, scheduler_running=scheduler.scheduler.running)


# The Cleanup page shows when the cleanup job runs next, so its permission can read this too.
@router.get("/system/jobs", dependencies=[Depends(require_perm(Perm.CLEANUP))])
def system_jobs() -> list[dict[str, Any]]:
    last = jobs.last_runs()
    out = []
    for job_id, name in jobs.JOBS.items():
        j = scheduler.scheduler.get_job(job_id) if scheduler.scheduler.running else None
        out.append(
            {
                "id": job_id,
                "name": name,
                "running": job_id in jobs.running,
                "next_run": j.next_run_time.isoformat() if j and j.next_run_time else None,
                "last": last.get(job_id),
            }
        )
    return out


_RUNNERS = {
    "rss": poller.poll_rss,
    "full_sync": lambda: poller.full_sync(force=True),
    "ytdlp_update": ytdlp_manager.scheduled_check,
    deps.JOB: deps.scheduled_check,
    "cleanup": cleanup.scheduled_run,
    "plex_sync": plex_sync.scheduled_sync,
    "recommendations": recommend.scheduled_refresh,
    "backup": backup.run_backup,
}


@router.post(
    "/system/jobs/{job_id}/run",
    dependencies=[Depends(require_perm(Perm.CLEANUP))],
    status_code=202,
)
async def run_job(
    job_id: str, me: User = Depends(require_user), s: Session = Depends(get_session)
) -> dict[str, bool]:
    """Admins run any job; the Cleanup permission runs only the cleanup job."""
    if me.role != Role.ADMIN and not (
        job_id == "cleanup" and Perm.CLEANUP in permissions.of(s, me)
    ):
        raise HTTPException(403, "You don't have permission to do that")
    if job_id not in _RUNNERS:
        raise HTTPException(404, "No such job")
    if job_id in jobs.running:
        raise HTTPException(409, "That job is already running")
    spawn(_RUNNERS[job_id]())
    await asyncio.sleep(0.05)
    return {"ok": True}


# ---- database backups (admin only: they hold every user's account and the Plex token) ----


@router.get("/system/backups", dependencies=auth)
def list_backups() -> dict[str, Any]:
    return {
        "dir": str(backup.backup_dir()),
        "running": "backup" in jobs.running,
        "items": backup.listing(),
    }


@router.post("/system/backups", dependencies=auth, status_code=202)
async def create_backup() -> dict[str, bool]:
    if "backup" in jobs.running:
        raise HTTPException(409, "A backup is already running")
    spawn(backup.run_backup())
    await asyncio.sleep(0.05)
    return {"ok": True}


@router.get("/system/backups/{name}", dependencies=auth)
def download_backup(name: str) -> FileResponse:
    path = backup.path_of(name)
    if path is None:
        raise HTTPException(404, "No such backup")
    return FileResponse(path, media_type="application/zip", filename=name)
