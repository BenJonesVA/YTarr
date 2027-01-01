"""Channels and playlists set to ignore watching (e.g. music videos).

What's stored about their videos is kept, so turning the option off brings it back, but nothing
shows it, counts it or acts on it.
"""

from __future__ import annotations

from sqlmodel import Session, col, select

from ytarr.db.models import Channel, Video

_IGNORED = select(Channel.id).where(col(Channel.ignore_watching))

# Condition on Video: its channel's watch state counts.
TRACKED = col(Video.channel_id).not_in(_IGNORED)


def ignored(s: Session) -> set[str]:
    return set(s.exec(_IGNORED).all())
