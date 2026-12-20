from __future__ import annotations

from sqlmodel import Session

from ytarr.db.models import ActivityEvent
from ytarr.logs import get_logger
from ytarr.services import hub

log = get_logger(__name__)


def record(
    session: Session,
    kind: str,
    message: str,
    *,
    level: str = "info",
    channel_id: str | None = None,
    video_id: str | None = None,
) -> None:
    """Add a line to the activity log (shown in the UI) and to the structured log."""
    ev = ActivityEvent(
        kind=kind, message=message, level=level, channel_id=channel_id, video_id=video_id
    )
    session.add(ev)
    getattr(log, level if level in ("info", "warning", "error") else "info")(
        message, kind=kind, channel_id=channel_id, video_id=video_id
    )
    hub.publish(
        {
            "type": "activity",
            "kind": kind,
            "level": level,
            "message": message,
            "channel_id": channel_id,
            "video_id": video_id,
        }
    )
