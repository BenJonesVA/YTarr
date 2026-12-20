"""Decide whether a discovered video should be downloaded."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from ytarr.db.models import VideoKind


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


def skip_reason(title: str, kind: VideoKind, f: FilterSettings) -> str | None:
    """None if the video passes, else a short human-readable reason."""
    if kind == VideoKind.UPCOMING:
        return "upcoming"
    if kind == VideoKind.SHORT and not f.include_shorts:
        return "short"
    if kind == VideoKind.LIVE and not f.include_lives:
        return "livestream"
    if f.title_include and not compile_pattern(f.title_include).search(title):
        return "title filter"
    if f.title_exclude and compile_pattern(f.title_exclude).search(title):
        return "title filter"
    return None
