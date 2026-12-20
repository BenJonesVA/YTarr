"""In-process pub/sub that feeds the UI's server-sent events stream."""

from __future__ import annotations

import asyncio
from typing import Any

_subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
# Latest progress per video id that's downloading, replayed to new subscribers.
progress: dict[str, dict[str, Any]] = {}


def publish(event: dict[str, Any]) -> None:
    for q in list(_subscribers):
        if q.qsize() > 500:  # a stalled client; drop rather than grow without bound
            continue
        q.put_nowait(event)


def subscribe() -> asyncio.Queue[dict[str, Any]]:
    q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    _subscribers.add(q)
    return q


def unsubscribe(q: asyncio.Queue[dict[str, Any]]) -> None:
    _subscribers.discard(q)
