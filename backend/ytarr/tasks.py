"""Fire-and-forget background tasks that are kept referenced until they finish."""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from typing import Any

from anyio.from_thread import run_sync

_tasks: set[asyncio.Task[Any]] = set()


def spawn(coro: Coroutine[Any, Any, Any]) -> None:
    """Start ``coro`` on the event loop. Safe from sync routes, which run in worker threads."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        run_sync(spawn, coro)  # hop onto the event loop thread
        return
    t = loop.create_task(coro)
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
