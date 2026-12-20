"""Plex-friendly file and folder names.

Layout::

    {media}/YouTube/{Channel} [youtube-{UCid}]/
        show.jpg, background.jpg
        Season {YYYY}/{Channel} - s{YYYY}e{MMDD}{NN} - {Title} [{video_id}].{ext}

The episode number is ``MMDD`` followed by a two-digit sequence for that day, so two uploads on
the same day never collide (Plex's pure date-based naming merges them). Numbers are assigned once
and never reused or renumbered.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime

MAX_COMPONENT_BYTES = 200  # well under the 255-byte limit of ext4/APFS/NTFS, leaves room for ext
_WIN_RESERVED = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
_REPLACEMENTS = {
    ":": " -",
    "/": "-",
    "\\": "-",
    "|": "-",
    "?": "",
    "*": "",
    '"': "'",
    "<": "(",
    ">": ")",
}
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_SPACES = re.compile(r"\s+")


def sanitize(name: str, fallback: str = "Untitled") -> str:
    """Make a string safe as a single path component on Windows, macOS and Linux."""
    s = unicodedata.normalize("NFC", name)
    s = _CONTROL.sub("", s)
    for bad, good in _REPLACEMENTS.items():
        s = s.replace(bad, good)
    s = _SPACES.sub(" ", s).strip()
    s = s.rstrip(". ").lstrip(" ")  # Windows forbids trailing dots/spaces
    if s.startswith("."):
        s = "_" + s[1:]  # no hidden files
    if s.split(".")[0].upper() in _WIN_RESERVED:
        s = "_" + s
    return s or fallback


def truncate_bytes(s: str, max_bytes: int) -> str:
    """Cut to at most max_bytes of UTF-8 without splitting a character."""
    b = s.encode("utf-8")
    if len(b) <= max_bytes:
        return s
    return b[:max_bytes].decode("utf-8", errors="ignore").rstrip(". ")


def channel_folder(channel_name: str, channel_id: str) -> str:
    suffix = f" [youtube-{channel_id}]"
    return truncate_bytes(sanitize(channel_name), MAX_COMPONENT_BYTES - len(suffix)) + suffix


def season_folder(year: int) -> str:
    return f"Season {year}"


def episode_number(published: datetime, seq: int) -> int:
    if not 1 <= seq <= 99:
        raise ValueError("daily sequence must be 1-99")
    return int(f"{published.month:02d}{published.day:02d}{seq:02d}")


def episode_basename(
    channel_name: str, published: datetime, seq: int, title: str, video_id: str
) -> str:
    """Base filename (no extension). The trailing ``[video_id]`` is never truncated."""
    prefix = f"{sanitize(channel_name)} - s{published.year}e{episode_number(published, seq):06d} - "
    suffix = f" [{video_id}]"
    budget = MAX_COMPONENT_BYTES - len(suffix.encode()) - 16  # 16: room for ".en.srt" etc.
    prefix = truncate_bytes(prefix, budget // 2) if len(prefix.encode()) > budget // 2 else prefix
    title_part = truncate_bytes(sanitize(title), budget - len(prefix.encode()))
    return f"{prefix}{title_part}{suffix}"


_ID_IN_NAME = re.compile(r"\[([A-Za-z0-9_-]{11})\](?:\.[^.\[\]]+)+$")


def video_id_from_filename(name: str) -> str | None:
    m = _ID_IN_NAME.search(name)
    return m.group(1) if m else None
