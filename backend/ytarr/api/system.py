from __future__ import annotations

import asyncio
import os
import shutil
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from pydantic import ValidationError
from sqlmodel import Session

from ytarr import __version__, scheduler
from ytarr.auth import require_user
from ytarr.config import get_env
from ytarr.db.session import get_session
from ytarr.services import activity, library, ytdlp_manager
from ytarr.services import settings as settings_svc
from ytarr.services.queue import queue
from ytarr.services.ytdlp import clear_throttle, paused_until

router = APIRouter(prefix="/api", tags=["system"])
auth = [Depends(require_user)]
MAX_COOKIES_BYTES = 1024 * 1024
_bg: set[asyncio.Task[Any]] = set()


@router.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, "version": __version__}


@router.get("/settings", dependencies=auth)
def get_settings(s: Session = Depends(get_session)) -> dict[str, Any]:
    return settings_svc.load_settings(s).model_dump() | {
        "cookies_present": get_env().cookies_path.exists()
    }


@router.put("/settings", dependencies=auth)
def put_settings(body: dict[str, Any], s: Session = Depends(get_session)) -> dict[str, Any]:
    body.pop("cookies_present", None)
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
        "ytdlp": ytdlp_manager.state(),
        "media_dir": str(env.media_dir),
        "library_dir": str(library.library_root(app)),
        "media_available": library.media_root_available(app),
        "disk": disk,
        "throttled_until": until.isoformat() if until else None,
        "queue_paused_reason": queue.paused_reason,
    }


@router.post("/system/ytdlp/check", dependencies=auth)
async def ytdlp_check(update: bool = False) -> dict[str, Any]:
    if update:
        # Updates can take a minute; run in background and let the UI poll /api/system.
        t = asyncio.create_task(ytdlp_manager.check(update=True))
        _bg.add(t)
        t.add_done_callback(_bg.discard)
        await asyncio.sleep(0.1)
        return ytdlp_manager.state()
    return await ytdlp_manager.check(update=False)


@router.post("/system/throttle/clear", dependencies=auth)
def throttle_clear() -> dict[str, bool]:
    clear_throttle()
    queue.wake()
    return {"ok": True}
