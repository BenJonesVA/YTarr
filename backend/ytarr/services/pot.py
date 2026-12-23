"""PO token provider: runs the bgutil server inside the container, or points at an external one.

YouTube wants a proof-of-origin (PO) token on video stream requests from some clients; without
one, downloads can fail with 403s or drop to low quality. The ``bgutil-ytdlp-pot-provider`` yt-dlp
plugin (a Python dependency) asks a small HTTP server for tokens. The image bundles that server
(``YTARR_POT_SERVER_DIR``) and this module runs it with Deno on 127.0.0.1, restarting it if it
dies. Each yt-dlp subprocess gets the server's address through ``request_config``.

Modes (Settings → ``pot_provider``):
- ``builtin``: run the bundled server. If it isn't bundled (native dev), behaves like ``off``.
- ``external``: use a server the user runs elsewhere (``pot_url``), e.g. the bgutil container.
- ``off``: tell yt-dlp never to fetch PO tokens.
"""

from __future__ import annotations

import asyncio
import contextlib
import shutil
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import httpx

from ytarr.config import get_env
from ytarr.db.models import utcnow
from ytarr.db.session import session_scope
from ytarr.logs import get_logger
from ytarr.services import settings as settings_svc

log = get_logger(__name__)

Status = Literal["off", "missing", "starting", "running", "unreachable", "failed"]

START_TIMEOUT = 90.0  # first start compiles TypeScript; slow on small ARM boxes
PING_EVERY = 60.0
RESTART_BACKOFF = (5, 15, 60, 300)


def server_dir() -> Path | None:
    d = get_env().pot_server_dir
    return d if d and (d / "src" / "main.ts").is_file() else None


def builtin_url() -> str:
    return f"http://127.0.0.1:{get_env().pot_port}"


class PotServer:
    def __init__(self) -> None:
        self.mode: str = "off"
        self.status: Status = "off"
        self.version: str | None = None
        self.error: str | None = None
        self.since: datetime | None = None
        self.url: str | None = None
        self._proc: asyncio.subprocess.Process | None = None
        self._task: asyncio.Task[None] | None = None
        self._wake = asyncio.Event()
        self._stop = False
        self._drain_task: asyncio.Task[None] | None = None
        self._tail: deque[str] = deque(maxlen=20)

    # ---- public ----

    def start(self) -> None:
        self._stop = False
        self._wake = asyncio.Event()
        self._task = asyncio.create_task(self._loop(), name="pot-server")

    async def stop(self) -> None:
        self._stop = True
        self._wake.set()
        await self._kill()
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    def wake(self) -> None:
        """Re-read settings now (after they change). Safe from any thread."""
        try:
            loop = self._task.get_loop() if self._task else None
        except RuntimeError:
            loop = None
        if loop and not loop.is_closed():
            loop.call_soon_threadsafe(self._wake.set)

    def state(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "status": self.status,
            "version": self.version,
            "error": self.error,
            "since": self.since.isoformat() if self.since else None,
            "url": self.url,
            "bundled": server_dir() is not None,
        }

    def request_config(self, app: settings_svc.AppSettings) -> dict[str, Any]:
        """What a yt-dlp subprocess needs to know: a server URL, or that tokens are off."""
        if app.pot_provider == "external" and app.pot_url:
            return {"base_url": app.pot_url}
        if app.pot_provider == "builtin" and server_dir() is not None:
            return {"base_url": builtin_url()}
        return {"off": True}

    # ---- supervisor ----

    def _set(self, status: Status, error: str | None = None) -> None:
        if status != self.status:
            self.since = utcnow()
            level = log.warning if status in ("failed", "unreachable") else log.info
            level("po token provider", status=status, mode=self.mode, error=error)
        self.status = status
        self.error = error

    async def _loop(self) -> None:
        failures = 0
        while not self._stop:
            with session_scope() as s:
                app = settings_svc.load_settings(s)
            self.mode = app.pot_provider
            wait = PING_EVERY
            if app.pot_provider == "builtin":
                if self._proc is None or self._proc.returncode is not None:
                    if server_dir() is None:
                        self.url = None
                        self.version = None
                        self._set("missing", "The PO token server isn't bundled with this install")
                    elif await self._spawn():
                        failures = 0
                    else:
                        wait = RESTART_BACKOFF[min(failures, len(RESTART_BACKOFF) - 1)]
                        failures += 1
                else:
                    await self._check(builtin_url())
            else:
                await self._kill()
                if app.pot_provider == "external" and app.pot_url:
                    if self.url != app.pot_url or self.status in ("off", "missing"):
                        self._set("starting")  # shown as "checking" until the first ping
                    self.url = app.pot_url
                    await self._check(app.pot_url)
                    wait = PING_EVERY * 5
                else:
                    self.url = None
                    self.version = None
                    self._set("off")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), timeout=wait)
            self._wake.clear()

    async def _spawn(self) -> bool:
        d = server_dir()
        assert d is not None
        deno = shutil.which("deno")
        if deno is None:
            self._set("failed", "Deno is not installed")
            return False
        env = get_env()
        self.url = builtin_url()
        self._set("starting")
        self._tail.clear()
        modules = d / "node_modules"
        self._proc = await asyncio.create_subprocess_exec(
            deno,
            "run",
            "--no-lock",  # npm's lockfile decides what's in node_modules
            "--allow-env",
            "--allow-net",
            f"--allow-ffi={modules}",
            f"--allow-read={modules}",
            str(d / "src" / "main.ts"),
            "--host",
            "127.0.0.1",
            "--port",
            str(env.pot_port),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            cwd=str(d),
            env=_deno_env(d),
        )
        self._drain_task = asyncio.create_task(self._drain(self._proc))
        deadline = asyncio.get_running_loop().time() + START_TIMEOUT
        while asyncio.get_running_loop().time() < deadline:
            if self._proc.returncode is not None:
                break
            if await self._ping(self.url):
                self._set("running")
                return True
            await asyncio.sleep(1)
        last = next((ln for ln in reversed(self._tail) if ln.strip()), None)
        await self._kill()
        self._set("failed", f"The PO token server didn't start{f': {last}' if last else ''}")
        return False

    async def _drain(self, proc: asyncio.subprocess.Process) -> None:
        assert proc.stdout
        async for raw in proc.stdout:
            # Kept only to explain a failed start; never logged, as it prints the tokens it mints.
            self._tail.append(raw.decode(errors="replace").rstrip()[:300])
        await proc.wait()
        if proc is self._proc and not self._stop:
            self._wake.set()  # it died: restart now, not at the next ping

    async def _check(self, url: str) -> None:
        if await self._ping(url):
            self._set("running")
        else:
            self._set("unreachable", f"No answer from the PO token server at {url}")

    async def _ping(self, url: str) -> bool:
        try:
            async with httpx.AsyncClient(timeout=5, trust_env=False) as c:
                r = await c.get(f"{url.rstrip('/')}/ping")
            r.raise_for_status()
            self.version = str(r.json().get("version") or "") or None
            return True
        except (httpx.HTTPError, ValueError):
            return False

    async def _kill(self) -> None:
        proc, self._proc = self._proc, None
        if proc is None or proc.returncode is not None:
            return
        proc.terminate()
        try:
            await asyncio.wait_for(proc.wait(), 10)
        except TimeoutError:
            proc.kill()
            await proc.wait()


def _deno_env(d: Path) -> dict[str, str]:
    import os

    env = {k: v for k, v in os.environ.items() if not k.startswith("YTARR_")}
    # The image pre-caches the server's dependencies here; fall back to the shared cache.
    cache = d / ".cache" / "deno"
    if cache.is_dir():
        env["DENO_DIR"] = str(cache)
    env |= {"DENO_NO_UPDATE_CHECK": "1", "DENO_NO_PROMPT": "1", "NO_COLOR": "1"}
    return env


server = PotServer()
