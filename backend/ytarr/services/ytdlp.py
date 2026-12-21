"""Parent-side access to yt-dlp: run operations in subprocesses, manage cookies and throttling."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ytarr.config import get_env
from ytarr.db.session import session_scope
from ytarr.logs import get_logger
from ytarr.services import pot
from ytarr.services import settings as settings_svc
from ytarr.services.errors import ErrorKind, classify, throttle_backoff

log = get_logger(__name__)
_THROTTLE_KEY = "throttle"


class YtdlpError(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.classified = classify(message)


class Throttled(YtdlpError):
    """YouTube is blocking us right now; all traffic is paused until ``until``."""

    def __init__(self, until: datetime):
        super().__init__(f"YouTube traffic paused until {until.isoformat()} (bot check / 429)")
        self.until = until


# ---- global throttle (bot checks are per IP, so one hit pauses everything) ----


def throttle_state() -> dict[str, Any]:
    with session_scope() as s:
        return settings_svc.get_value(s, _THROTTLE_KEY, {"until": None, "count": 0})


def paused_until() -> datetime | None:
    until = throttle_state().get("until")
    if not until:
        return None
    dt = datetime.fromisoformat(until)
    return dt if dt > datetime.now(UTC) else None


def report_throttle() -> datetime:
    with session_scope() as s:
        st = settings_svc.get_value(s, _THROTTLE_KEY, {"until": None, "count": 0})
        count = int(st.get("count") or 0) + 1
        until = datetime.now(UTC) + throttle_backoff(count)
        settings_svc.set_value(s, _THROTTLE_KEY, {"until": until.isoformat(), "count": count})
    log.warning(
        "youtube throttled; pausing all yt-dlp traffic", until=until.isoformat(), consecutive=count
    )
    return until


def report_ok() -> None:
    st = throttle_state()
    if st.get("count"):
        with session_scope() as s:
            settings_svc.set_value(s, _THROTTLE_KEY, {"until": None, "count": 0})


def clear_throttle() -> None:
    report_ok()


# ---- cookies: every run gets its own throwaway copy (yt-dlp rewrites the file on exit) ----


@asynccontextmanager
async def private_cookies(content: str | None = None) -> AsyncIterator[str | None]:
    """A throwaway cookies file: a copy of the uploaded one, or ``content`` (one user's cookies)."""
    src = get_env().cookies_path
    if content is None and not src.exists():
        yield None
        return
    fd, tmp = tempfile.mkstemp(prefix="cookies-", suffix=".txt", dir=get_env().temp_dir)
    os.close(fd)
    try:
        os.chmod(tmp, 0o600)
        if content is None:
            shutil.copyfile(src, tmp)
        else:
            Path(tmp).write_text(content)
        yield tmp
    except OSError:
        log.error("could not copy cookies file; running without cookies")
        yield None
    finally:
        Path(tmp).unlink(missing_ok=True)


def subprocess_env() -> dict[str, str]:
    env = dict(os.environ)
    env["YTARR_CONFIG_DIR"] = str(get_env().config_dir)
    env["PYTHONUNBUFFERED"] = "1"
    return env


async def run_op(
    op: str, timeout: float = 300, *, user_cookies: str | None = None, **params: Any
) -> Any:
    """Run a ytdlp_ops operation in a fresh subprocess; raises YtdlpError / Throttled.

    ``user_cookies``: one person's cookies.txt, used instead of the shared cookies file.
    """
    if (until := paused_until()) is not None:
        raise Throttled(until)
    with session_scope() as s:
        app = settings_svc.load_settings(s)
    async with private_cookies(user_cookies) as cookiefile:
        req = {
            "op": op,
            "cookiefile": cookiefile,
            "sleep_requests": app.sleep_requests_seconds,
            "pot": pot.server.request_config(app),
            **params,
        }
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "ytarr.ytdlp_ops",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=subprocess_env(),
        )
        try:
            out, _err = await asyncio.wait_for(proc.communicate(json.dumps(req).encode()), timeout)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            raise YtdlpError(f"yt-dlp {op} timed out after {timeout:.0f}s") from None
    try:
        resp = json.loads(out.decode().strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError):
        # Never log raw stderr: yt-dlp can echo cookie lines into it.
        raise YtdlpError(f"yt-dlp {op} crashed (exit {proc.returncode})") from None
    if not resp.get("ok"):
        e = YtdlpError(resp.get("error") or "unknown yt-dlp error")
        if e.classified.kind == ErrorKind.THROTTLED:
            raise Throttled(report_throttle())
        raise e
    report_ok()
    return resp["result"]
