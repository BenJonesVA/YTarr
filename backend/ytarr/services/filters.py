"""Decide whether a discovered video should be downloaded."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from ytarr.db.models import VideoKind

MEMBERS_ONLY = "members only"


class InvalidPattern(ValueError):
    pass


@lru_cache(maxsize=256)
def compile_pattern(pattern: str) -> re.Pattern[str]:
    try:
        return re.compile(pattern, re.IGNORECASE)
    except re.error as e:
        raise InvalidPattern(f"Invalid regex {pattern!r}: {e}") from e


def validate_pattern(pattern: str | None) -> None:
    if pattern:
        compile_pattern(pattern)


@dataclass(frozen=True)
class FilterSettings:
    include_shorts: bool
    include_lives: bool
    title_include: str | None = None
    title_exclude: str | None = None
    min_minutes: int | None = None  # None or 0: no limit
    max_minutes: int | None = None
    member: bool = False  # a member of the channel, so its members-only videos can be fetched


def skip_reason(
    title: str,
    kind: VideoKind,
    f: FilterSettings,
    duration: int | None = None,
    members_only: bool = False,
) -> str | None:
    """None if the video passes, else a short human-readable reason.

    The length limits don't apply to Shorts (they have their own switch) or to videos whose
    length isn't known yet."""
    if kind == VideoKind.UPCOMING:
        return "upcoming"
    if members_only and not f.member:
        return MEMBERS_ONLY
    if kind == VideoKind.SHORT and not f.include_shorts:
        return "short"
    if kind == VideoKind.LIVE and not f.include_lives:
        return "livestream"
    if f.title_include and not compile_pattern(f.title_include).search(title):
        return "title filter"
    if f.title_exclude and compile_pattern(f.title_exclude).search(title):
        return "title filter"
    if duration is not None and kind != VideoKind.SHORT:
        if f.min_minutes and duration < f.min_minutes * 60:
            return "too short"
        if f.max_minutes and duration > f.max_minutes * 60:
            return "too long"
    return None
