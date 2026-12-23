"""Classify yt-dlp failures so the queue knows whether to retry, give up, or back off globally."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum


class ErrorKind(StrEnum):
    THROTTLED = "throttled"  # bot check / 429: back off ALL YouTube traffic (it's per IP)
    PERMANENT = "permanent"  # retrying won't help (private, removed, geo...)
    MEMBERS_ONLY = "members_only"  # permanent too, but expected when not a member: skipped
    UPCOMING = "upcoming"  # premiere / live not started yet: try again later, no penalty
    LIVE_NOW = "live_now"  # currently live: wait for the VOD
    TRANSIENT = "transient"  # network, 403 mid-stream, ffmpeg hiccup: retry with backoff
    DISK = "disk"  # out of space: pause the queue


@dataclass(frozen=True)
class Classified:
    kind: ErrorKind
    summary: str


_APOS = "['\u2019]"  # YouTube sends a curly apostrophe in the bot-check text
_RULES: list[tuple[re.Pattern[str], ErrorKind, str]] = [
    (
        re.compile(rf"Sign in to confirm you{_APOS}re not a bot", re.I),
        ErrorKind.THROTTLED,
        "YouTube bot check: backing off. Uploading cookies can help.",
    ),
    (
        re.compile(r"HTTP Error 429|Too Many Requests|rate.?limit", re.I),
        ErrorKind.THROTTLED,
        "YouTube rate limited this server: backing off.",
    ),
    (re.compile(r"No space left on device", re.I), ErrorKind.DISK, "Disk full"),
    (
        re.compile(r"Premieres? in|This live event will begin|Scheduled for", re.I),
        ErrorKind.UPCOMING,
        "Not released yet",
    ),
    (
        re.compile(r"is live|currently live|live stream (?:is )?in progress", re.I),
        ErrorKind.LIVE_NOW,
        "Live right now; will download the recording later",
    ),
    (re.compile(r"Private video", re.I), ErrorKind.PERMANENT, "Private video"),
    (
        re.compile(r"members[- ]only|Join this channel", re.I),
        ErrorKind.MEMBERS_ONLY,
        "Members-only video (needs cookies from a member account)",
    ),
    (
        re.compile(r"confirm your age|age[- ]restricted|inappropriate for some users", re.I),
        ErrorKind.PERMANENT,
        "Age-restricted (needs cookies)",
    ),
    (
        re.compile(
            r"removed by the uploader|has been removed|account .* terminated|"
            r"Video unavailable|This video is unavailable|does not exist",
            re.I,
        ),
        ErrorKind.PERMANENT,
        "Video unavailable or removed",
    ),
    (
        re.compile(r"not available in your country|geo.?restrict", re.I),
        ErrorKind.PERMANENT,
        "Not available in this country",
    ),
]


def classify(message: str) -> Classified:
    for pattern, kind, summary in _RULES:
        if pattern.search(message):
            return Classified(kind, summary)
    return Classified(ErrorKind.TRANSIENT, _first_error_line(message))


def _first_error_line(message: str) -> str:
    for line in message.splitlines():
        if line.startswith("ERROR:"):
            return line[6:].strip()[:300]
    return message.strip().splitlines()[0][:300] if message.strip() else "Unknown error"


MAX_ATTEMPTS = 5


def retry_delay(attempt: int) -> timedelta:
    """Backoff after the Nth failed attempt (1-based): 5m, 20m, 80m, 5h20m, capped at 12h."""
    return min(timedelta(minutes=5 * 4 ** (attempt - 1)), timedelta(hours=12))


def throttle_backoff(consecutive: int) -> timedelta:
    """Global pause after a bot check / 429: 1h, 2h, 4h ... capped at 24h."""
    return min(timedelta(hours=2 ** max(consecutive - 1, 0)), timedelta(hours=24))
