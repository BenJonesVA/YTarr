"""Evaluates a rule's condition tree against downloaded videos.

Candidates are walked oldest first. When one matches it is counted as gone from then on, so the
size properties (channel size, free disk) describe what would be left: "channel size more than
50 GB" picks old videos until the channel would be under 50 GB, and no further.
"""

from __future__ import annotations

import copy
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlmodel import Session, select

from ytarr.db.models import Video, VideoKind, VideoStatus
from ytarr.rules.schema import Cond, Group
from ytarr.services import watching
from ytarr.services.filters import compile_pattern


@dataclass
class State:
    """The parts of the world a match changes: what's on disk."""

    channel_bytes: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    disk_free: int = 0

    def remove(self, v: Video) -> None:
        self.channel_bytes[v.channel_id] -= v.size_bytes
        self.disk_free += v.size_bytes

    def copy(self) -> State:
        return copy.deepcopy(self)


@dataclass
class Library:
    """Downloaded videos (oldest first), each one's position in its channel, and disk state."""

    videos: list[Video]  # every downloaded video, pinned ones included
    rank: dict[str, int]
    state: State
    ignored: set[str]  # channels whose watch state is treated as unknown

    @property
    def candidates(self) -> list[Video]:
        return [v for v in self.videos if not v.pinned]


def _when(v: Video) -> datetime:
    return v.published_at or v.downloaded_at or v.discovered_at


def load(s: Session, disk_free: int) -> Library:
    rows = list(s.exec(select(Video).where(Video.status == VideoStatus.DOWNLOADED)).all())
    rows.sort(key=lambda v: (_when(v), v.id))
    state = State(disk_free=disk_free)
    per_channel: dict[str, list[Video]] = defaultdict(list)
    for v in rows:
        state.channel_bytes[v.channel_id] += v.size_bytes
        per_channel[v.channel_id].append(v)
    rank: dict[str, int] = {}
    for vids in per_channel.values():
        for i, v in enumerate(reversed(vids), start=1):
            rank[v.id] = i
    return Library(rows, rank, state, watching.ignored(s))


def _days(now: datetime, t: datetime | None) -> float | None:
    return None if t is None else (now - t).total_seconds() / 86400


def value(prop: str, v: Video, lib: Library, state: State, now: datetime) -> Any:
    if prop.startswith("plex_") and v.channel_id in lib.ignored:
        return None
    match prop:
        case "age_days":
            return _days(now, v.published_at)
        case "downloaded_days":
            return _days(now, v.downloaded_at)
        case "duration_min":
            return None if v.duration is None else v.duration / 60
        case "size_mb":
            return v.size_bytes / 1e6
        case "rank":
            return lib.rank.get(v.id)
        case "channel_size_gb":
            return state.channel_bytes[v.channel_id] / 1e9
        case "disk_free_gb":
            return state.disk_free / 1e9
        case "title":
            return v.title
        case "channel":
            return v.channel_id
        case "is_short":
            return v.kind == VideoKind.SHORT
        case "is_live":
            return v.kind == VideoKind.LIVE
        case "plex_watched":
            return None if v.plex_views is None else v.plex_views > 0
        case "plex_views":
            return v.plex_views
        case "plex_watched_days":
            return _days(now, v.plex_last_viewed_at)
    raise KeyError(prop)


def _test(c: Cond, x: Any) -> bool:
    if x is None:  # unknown (no publish date, no duration): never matches
        return False
    t = c.value
    match c.op:
        case "gt":
            return bool(x > t)
        case "gte":
            return bool(x >= t)
        case "lt":
            return bool(x < t)
        case "lte":
            return bool(x <= t)
        case "eq":
            return bool(x == t)
        case "contains":
            return t.casefold() in x.casefold()
        case "not_contains":
            return t.casefold() not in x.casefold()
        case "matches":
            return compile_pattern(t).search(x) is not None
        case "not_matches":
            return compile_pattern(t).search(x) is None
        case "is":
            return bool(x == t)
        case "in":
            return x in t
        case "not_in":
            return x not in t
    raise KeyError(c.op)


def matches(g: Group, v: Video, lib: Library, state: State, now: datetime) -> bool:
    results = (
        matches(i, v, lib, state, now)
        if isinstance(i, Group)
        else _test(i, value(i.prop, v, lib, state, now))
        for i in g.items
    )
    return all(results) if g.match == "all" else any(results)


def evaluate(
    g: Group,
    channel_ids: list[str],
    lib: Library,
    state: State,
    now: datetime,
    taken: set[str] | frozenset[str] = frozenset(),
) -> list[Video]:
    """Videos the rule picks, oldest first. Updates ``state`` as if they were gone.

    ``taken`` are videos an earlier rule already picked (and ``state`` already counts as gone)."""
    scope = set(channel_ids)
    picked: list[Video] = []
    for v in lib.candidates:
        if v.id in taken or (scope and v.channel_id not in scope):
            continue
        if matches(g, v, lib, state, now):
            picked.append(v)
            state.remove(v)
    return picked
