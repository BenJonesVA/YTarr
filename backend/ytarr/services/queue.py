"""The download queue: picks queued videos, runs one worker subprocess per download, handles
outcomes (retry with backoff, permanent failure, global throttle), and finalizes files."""

from __future__ import annotations

import asyncio
import contextlib
import json
import shutil
import sys
import time
from collections import deque
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import or_
from sqlmodel import select

from ytarr.config import get_env
from ytarr.db.models import Channel, Video, VideoKind, VideoStatus, utcnow
from ytarr.db.session import session_scope
from ytarr.logs import get_logger
from ytarr.services import activity, hub, library, naming, notify, pot
from ytarr.services import settings as settings_svc
from ytarr.services.channels import effective
from ytarr.services.errors import MAX_ATTEMPTS, ErrorKind, classify, retry_delay
from ytarr.services.filters import MEMBERS_ONLY
from ytarr.services.ytdlp import (
    paused_until,
    private_cookies,
    report_ok,
    report_throttle,
    subprocess_env,
)

log = get_logger(__name__)
MIN_FREE_BYTES = 2 * 1024**3


class DownloadQueue:
    def __init__(self) -> None:
        self._wake = asyncio.Event()
        self._stop = False
        self._task: asyncio.Task[None] | None = None
        self.running: dict[str, asyncio.Task[None]] = {}
        self._procs: dict[str, asyncio.subprocess.Process] = {}
        self._last_start = 0.0
        self.paused_reason: str | None = None

    # ---- lifecycle ----

    def start(self) -> None:
        recover_interrupted()
        self._task = asyncio.create_task(self._loop(), name="download-queue")

    async def stop(self) -> None:
        self._stop = True
        self.wake()
        for vid in list(self._procs):
            self.cancel(vid)
        if self.running:
            await asyncio.gather(*self.running.values(), return_exceptions=True)
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    def wake(self) -> None:
        self._wake.set()

    def cancel(self, video_id: str) -> bool:
        proc = self._procs.get(video_id)
        if proc and proc.returncode is None:
            proc.kill()
            return True
        return False

    # ---- dispatch ----

    async def _loop(self) -> None:
        while not self._stop:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), timeout=10)
            self._wake.clear()
            try:
                await self._dispatch()
            except Exception:
                log.exception("queue dispatch failed")

    async def _dispatch(self) -> None:
        if self._stop:
            return
        if (until := paused_until()) is not None:
            self.paused_reason = f"YouTube is throttling this server; resuming {until:%H:%M} UTC"
            return
        with session_scope() as s:
            app = settings_svc.load_settings(s)
        try:
            free = library.media_size_free(app)
        except OSError:
            free = MIN_FREE_BYTES
        if free < MIN_FREE_BYTES:
            if self.paused_reason is None or "disk" not in self.paused_reason:
                with session_scope() as s:
                    activity.record(
                        s,
                        "queue",
                        "Downloads paused: less than 2 GB free on the media disk",
                        level="warning",
                    )
            self.paused_reason = "Low disk space (under 2 GB free)"
            return
        self.paused_reason = None
        while len(self.running) < app.concurrency:
            wait = app.download_gap_seconds - (time.monotonic() - self._last_start)
            if wait > 0:
                asyncio.get_running_loop().call_later(wait, self.wake)
                return
            vid = self._claim_next()
            if vid is None:
                return
            self._last_start = time.monotonic()
            self.running[vid] = asyncio.create_task(self._run(vid), name=f"download-{vid}")

    def _claim_next(self) -> str | None:
        now = utcnow()
        with session_scope() as s:
            v = s.exec(
                select(Video)
                .join(Channel)
                .where(
                    Video.status == VideoStatus.QUEUED,
                    or_(Video.next_attempt_at == None, Video.next_attempt_at <= now),  # noqa: E711
                    Channel.paused == False,  # noqa: E712
                    Video.id.not_in(list(self.running)),  # type: ignore[attr-defined]
                )
                .order_by(Video.priority.desc(), Video.published_at.desc())  # type: ignore[attr-defined]
                .limit(1)
            ).first()
            if v is None:
                return None
            v.status = VideoStatus.DOWNLOADING
            s.add(v)
            vid = v.id
        hub.publish({"type": "video", "id": vid, "status": "downloading"})
        return vid

    # ---- one download ----

    async def _run(self, video_id: str) -> None:
        tmp = get_env().temp_dir / f"dl-{video_id}"
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        try:
            outcome = await self._spawn(video_id, tmp)
            await self._handle(video_id, outcome, tmp)
        except Exception as e:
            log.exception("download crashed", video_id=video_id)
            self._fail(video_id, f"internal error: {e}", ErrorKind.TRANSIENT)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)  # failed merges leave big fragments
            self.running.pop(video_id, None)
            self._procs.pop(video_id, None)
            hub.progress.pop(video_id, None)
            self.wake()

    async def _spawn(self, video_id: str, tmp: Any) -> dict[str, Any]:
        with session_scope() as s:
            v = s.get(Video, video_id)
            assert v is not None
            ch = s.get(Channel, v.channel_id)
            assert ch is not None
            app = settings_svc.load_settings(s)
            eff = effective(ch, app)
            title = v.title
        job = {
            "video_id": video_id,
            "out_dir": str(tmp),
            "max_height": eff.max_height,
            "container": eff.container,
            "subtitles": app.write_subtitles,
            "subtitle_langs": app.subtitle_langs,
            "rate_limit": app.rate_limit,
            "sponsorblock": eff.sponsorblock,
            "sponsorblock_categories": app.sponsorblock_categories,
            "sleep_requests": app.sleep_requests_seconds,
            "pot": pot.server.request_config(app),
        }
        hub.progress[video_id] = {
            "id": video_id,
            "title": title,
            "channel": ch.name,
            "status": "starting",
        }
        hub.publish({"type": "progress", **hub.progress[video_id]})
        stderr_tail: deque[str] = deque(maxlen=40)
        result: dict[str, Any] = {}
        async with private_cookies() as cookiefile:
            job["cookiefile"] = cookiefile
            proc = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "ytarr.worker",
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=subprocess_env(),
                limit=2**20,
            )
            self._procs[video_id] = proc
            assert proc.stdin and proc.stdout and proc.stderr
            proc.stdin.write(json.dumps(job).encode())
            proc.stdin.close()

            async def read_err() -> None:
                assert proc.stderr
                async for line in proc.stderr:
                    stderr_tail.append(line.decode(errors="replace").rstrip())

            err_task = asyncio.create_task(read_err())
            async for raw in proc.stdout:
                try:
                    ev = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if ev["type"] == "progress":
                    p = hub.progress.setdefault(video_id, {"id": video_id})
                    p.update(
                        status=ev.get("status") or "downloading",
                        downloaded=ev.get("downloaded"),
                        total=ev.get("total"),
                        speed=ev.get("speed"),
                        eta=ev.get("eta"),
                    )
                    hub.publish({"type": "progress", **p})
                elif ev["type"] == "start":
                    result["version"] = ev.get("version")
                else:
                    result.update(ev)
            await proc.wait()
            await err_task
        if "type" not in result:
            msg = "\n".join(stderr_tail) or f"worker exited with code {proc.returncode}"
            result = {"type": "error", "message": msg, "killed": proc.returncode in (-9, 137)}
        return result

    async def _handle(self, video_id: str, outcome: dict[str, Any], tmp: Any) -> None:
        kind = outcome["type"]
        if kind == "done":
            self._finish(video_id, outcome, tmp)
            report_ok()
        elif kind == "live":
            rel = outcome.get("release_timestamp")
            when = datetime.fromtimestamp(rel, UTC) + timedelta(minutes=10) if rel else None
            when = max(when or utcnow(), utcnow() + timedelta(hours=1))
            self._requeue(
                video_id,
                when,
                kind=VideoKind.LIVE if outcome.get("live_status") != "is_upcoming" else None,
                note="Live or upcoming; will retry after it ends",
            )
        elif outcome.get("killed"):
            with session_scope() as s:
                v = s.get(Video, video_id)
                if v and v.status == VideoStatus.DOWNLOADING:  # killed by shutdown, not the user
                    v.status = VideoStatus.QUEUED
                    s.add(v)
        else:
            c = classify(outcome.get("message") or "")
            if c.kind == ErrorKind.THROTTLED:
                until = report_throttle()
                self._requeue(video_id, until, note=c.summary)
                with session_scope() as s:
                    activity.record(
                        s,
                        "throttle",
                        f"{c.summary} Paused until {until:%Y-%m-%d %H:%M} UTC.",
                        level="warning",
                        video_id=video_id,
                    )
            elif c.kind in (ErrorKind.UPCOMING, ErrorKind.LIVE_NOW):
                self._requeue(video_id, utcnow() + timedelta(hours=1), note=c.summary)
            elif c.kind == ErrorKind.DISK:
                self._requeue(video_id, utcnow() + timedelta(minutes=30), note=c.summary)
            elif c.kind == ErrorKind.MEMBERS_ONLY and self._skip_members_only(video_id):
                pass
            else:
                self._fail(video_id, c.summary, c.kind)
        with session_scope() as s:
            v = s.get(Video, video_id)
            status = v.status if v else None
        hub.publish({"type": "video", "id": video_id, "status": status})

    def _finish(self, video_id: str, outcome: dict[str, Any], tmp: Any) -> None:
        info = outcome.get("info") or {}
        with session_scope() as s:
            v = s.get(Video, video_id)
            assert v is not None
            ch = s.get(Channel, v.channel_id)
            assert ch is not None
            if v.status != VideoStatus.DOWNLOADING:
                return  # deleted/ignored while downloading
            app = settings_svc.load_settings(s)
            published, exact = library.published_from_info(info)
            published = published or v.published_at or utcnow()
            v.published_at, v.published_exact = published, exact
            v.title = info.get("title") or v.title
            v.description = info.get("description") or v.description
            v.duration = info.get("duration") or v.duration
            v.height = info.get("height")
            if info.get("media_type") == "short":
                v.kind = VideoKind.SHORT
            elif info.get("was_live"):
                v.kind = VideoKind.LIVE
            season, _ep, seq = library.assign_episode(s, v, published)
            basename = naming.episode_basename(ch.name, published, seq, v.title, v.id)
            dest = library.channel_dir(ch, app) / naming.season_folder(season)
            fin = library.finalize_files(
                temp_dir=tmp,
                video_id=v.id,
                dest_dir=dest,
                basename=basename,
                media_root=get_env().media_dir,
            )
            # A re-download may land under a new name (the title changed): drop the old files.
            if stale := [f for f in (v.files or []) if f not in fin.files]:
                library.delete_paths(stale)
            v.file_path, v.files, v.size_bytes = fin.rel_path, fin.files, fin.size_bytes
            v.status, v.error, v.downloaded_at = VideoStatus.DOWNLOADED, None, utcnow()
            v.ytdlp_version = outcome.get("version")
            v.next_attempt_at = None
            s.add(v)
            activity.record(
                s, "download", f"Downloaded {ch.name}: {v.title}", channel_id=ch.id, video_id=v.id
            )
            if not v.backlog:  # a new channel's back catalog would be a flood
                notify.emit(
                    notify.Event.DOWNLOAD,
                    ch.name,
                    f"{v.title}\nhttps://www.youtube.com/watch?v={v.id}",
                    image=f"https://i.ytimg.com/vi/{v.id}/hqdefault.jpg",
                )

    def _requeue(
        self, video_id: str, when: datetime, *, note: str, kind: VideoKind | None = None
    ) -> None:
        with session_scope() as s:
            v = s.get(Video, video_id)
            if v and v.status == VideoStatus.DOWNLOADING:
                v.status, v.next_attempt_at, v.error = VideoStatus.QUEUED, when, note
                if kind:
                    v.kind = kind
                s.add(v)

    def _skip_members_only(self, video_id: str) -> bool:
        """Skip a members-only video the listing didn't mark, if you aren't a member. One that
        someone asked for by hand fails instead, so they see why it didn't arrive."""
        with session_scope() as s:
            v = s.get(Video, video_id)
            if not v or v.status != VideoStatus.DOWNLOADING or v.priority > 0 or _has_file(v):
                return False
            ch = s.get(Channel, v.channel_id)
            if ch is None or ch.member:
                return False
            v.status, v.skip_reason = VideoStatus.SKIPPED, MEMBERS_ONLY
            v.attempts, v.next_attempt_at, v.error = 0, None, None
            s.add(v)
            activity.record(
                s,
                "download",
                f"Skipped {v.title}: it's for channel members only",
                channel_id=v.channel_id,
                video_id=v.id,
            )
            return True

    def _fail(self, video_id: str, summary: str, kind: ErrorKind) -> None:
        with session_scope() as s:
            v = s.get(Video, video_id)
            if not v or v.status != VideoStatus.DOWNLOADING:
                return
            v.attempts += 1
            v.error = summary
            permanent = kind in (ErrorKind.PERMANENT, ErrorKind.MEMBERS_ONLY)
            give_up = permanent or v.attempts >= MAX_ATTEMPTS
            if give_up and _has_file(v):
                # A failed re-download: the old copy is still there, so keep it.
                v.status, v.next_attempt_at = VideoStatus.DOWNLOADED, None
                v.error = f"Re-download failed: {summary}"
                activity.record(
                    s,
                    "download",
                    f"Re-download failed, kept the existing file: {v.title}: {summary}",
                    level="warning",
                    channel_id=v.channel_id,
                    video_id=v.id,
                )
            elif give_up:
                v.status, v.next_attempt_at = VideoStatus.FAILED, None
                activity.record(
                    s,
                    "download",
                    f"Failed: {v.title}: {summary}",
                    level="error",
                    channel_id=v.channel_id,
                    video_id=v.id,
                )
                notify.emit(
                    notify.Event.FAILED,
                    "Download failed",
                    f"{v.title}\n{summary}",
                    line=f"{v.title}: {summary}",
                )
            else:
                v.status = VideoStatus.QUEUED
                v.next_attempt_at = utcnow() + retry_delay(v.attempts)
                activity.record(
                    s,
                    "download",
                    f"Attempt {v.attempts} failed for {v.title}: {summary}. Retrying at "
                    f"{v.next_attempt_at:%H:%M} UTC.",
                    level="warning",
                    channel_id=v.channel_id,
                    video_id=v.id,
                )
            s.add(v)


def _has_file(v: Video) -> bool:
    return bool(v.file_path) and (get_env().media_dir / v.file_path).is_file()  # type: ignore[operator]


def recover_interrupted() -> None:
    """Downloads cut off by a restart go back to the queue."""
    with session_scope() as s:
        rows = s.exec(select(Video).where(Video.status == VideoStatus.DOWNLOADING)).all()
        for v in rows:
            v.status = VideoStatus.QUEUED
            s.add(v)
    shutil.rmtree(get_env().temp_dir, ignore_errors=True)
    get_env().temp_dir.mkdir(parents=True, exist_ok=True)


queue = DownloadQueue()
