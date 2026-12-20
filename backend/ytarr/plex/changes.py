"""What changed since Plex was last told: file paths, and whether "Leaving soon" did.

Kept free of other imports so the library and cleanup code can report changes cheaply."""

from __future__ import annotations

import threading

_lock = threading.Lock()
_touched: set[str] = set()  # media-root-relative paths added or removed
_leaving = False


def touched(rel_path: str) -> None:
    """A file under the media root was added or removed."""
    with _lock:
        _touched.add(rel_path)


def leaving_changed() -> None:
    """The set of "Leaving soon" videos may have changed."""
    global _leaving
    with _lock:
        _leaving = True


def take() -> tuple[set[str], bool]:
    """Everything noted so far, clearing it."""
    global _leaving
    with _lock:
        paths, leaving = set(_touched), _leaving
        _touched.clear()
        _leaving = False
    return paths, leaving
