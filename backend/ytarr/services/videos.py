"""User actions on videos: download now, re-download, delete the file, ignore."""

from __future__ import annotations

from enum import StrEnum

from sqlmodel import Session

from ytarr.db.models import Video, VideoStatus
from ytarr.plex import changes as plex_changes
from ytarr.services import activity, library
from ytarr.services.queue import queue


class Action(StrEnum):
    DOWNLOAD = "download"  # queue at the front: skipped, failed, ignored, deleted
    REDOWNLOAD = "redownload"  # fetch a downloaded video again; old files go once the new ones land
    DELETE = "delete"  # remove the files; never downloaded again automatically
    IGNORE = "ignore"  # never download
    PIN = "pin"  # keep: cleanup rules never pick it
    UNPIN = "unpin"


class NotAllowed(Exception):
    pass


def allowed(v: Video, action: Action) -> str | None:
    """None if the action applies to the video, else why not."""
    st = v.status
    if action == Action.DOWNLOAD and st in (
        VideoStatus.DOWNLOADING,
        VideoStatus.DOWNLOADED,
    ):
        return f"Video is already {st.value}"
    if action == Action.DOWNLOAD and st == VideoStatus.QUEUED and v.priority > 0:
        return "Video is already at the front of the queue"
    if action == Action.REDOWNLOAD and st != VideoStatus.DOWNLOADED:
        return "Only downloaded videos can be re-downloaded"
    if action == Action.DELETE and st != VideoStatus.DOWNLOADED:
        return "Only downloaded videos have files to delete"
    if action == Action.PIN and v.pinned:
        return "Video is already kept"
    if action == Action.UNPIN and not v.pinned:
        return "Video isn't kept"
    if action == Action.IGNORE and st in (VideoStatus.DOWNLOADED, VideoStatus.IGNORED):
        return "Delete the downloaded file instead" if st == VideoStatus.DOWNLOADED else None
    return None


def apply(s: Session, v: Video, action: Action, *, log: bool = True) -> int:
    """Apply one action. Returns bytes freed (delete only). Raises NotAllowed."""
    if why := allowed(v, action):
        raise NotAllowed(why)
    freed = 0
    if action in (Action.PIN, Action.UNPIN):
        v.pinned = action == Action.PIN
        if v.pinned:
            v.leaving_at, v.leaving_rule_id = None, None
        msg = ("Keeping" if v.pinned else "No longer keeping") + f": {v.title}"
    elif action in (Action.DOWNLOAD, Action.REDOWNLOAD):
        v.status, v.priority, v.attempts = VideoStatus.QUEUED, 10, 0
        v.next_attempt_at, v.error, v.removed_reason = None, None, None
        if action == Action.DOWNLOAD:
            v.skip_reason = None
        msg = ("Re-download" if action == Action.REDOWNLOAD else "Queued manually") + f": {v.title}"
        queue.wake()
    elif action == Action.DELETE:
        freed = library.delete_files(v)
        v.status, v.removed_reason = VideoStatus.DELETED, "manual"
        v.file_path, v.files, v.size_bytes = None, [], 0
        v.leaving_at, v.leaving_rule_id = None, None
        msg = f"Deleted {v.title} ({freed / 1e6:.0f} MB)"
    else:
        if v.status == VideoStatus.IGNORED:
            return 0
        queue.cancel(v.id)
        v.status, v.next_attempt_at = VideoStatus.IGNORED, None
        msg = f"Ignored {v.title}"
    if action in (Action.PIN, Action.DELETE):
        plex_changes.leaving_changed()  # either can take a video off "Leaving soon"
    s.add(v)
    if log:
        activity.record(s, "video", msg, channel_id=v.channel_id, video_id=v.id)
    return freed
