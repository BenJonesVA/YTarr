"""Structured logging with secret scrubbing.

Every log record passes through ``scrub_secrets``: values under sensitive keys are masked, and any
registered secret value (Plex token, admin password...) is masked wherever it appears in a string.
"""

from __future__ import annotations

import logging
import re
import sys
from typing import Any

import structlog

_SENSITIVE_KEY = re.compile(
    r"(token|password|passwd|secret|cookie|authorization|api[_-]?key)", re.I
)
_URL_TOKEN = re.compile(r"(?i)([?&](?:X-Plex-Token|token|api_key)=)[^&\s]+")
_registered: set[str] = set()
MASK = "***"


def register_secret(value: str | None) -> None:
    """Mask this exact value in all future log output (ignores short values)."""
    if value and len(value) >= 6:
        _registered.add(value)


def _scrub_str(s: str) -> str:
    s = _URL_TOKEN.sub(r"\1" + MASK, s)
    for secret in _registered:
        if secret in s:
            s = s.replace(secret, MASK)
    return s


def _scrub(value: Any, key: str | None = None) -> Any:
    if key is not None and _SENSITIVE_KEY.search(key) and value not in (None, "", False):
        return MASK
    if isinstance(value, str):
        return _scrub_str(value)
    if isinstance(value, dict):
        return {k: _scrub(v, str(k)) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return type(value)(_scrub(v) for v in value)
    return value


def scrub_secrets(_logger: Any, _method: str, event_dict: dict[str, Any]) -> dict[str, Any]:
    return {k: (_scrub(v, k) if k != "event" else _scrub(v)) for k, v in event_dict.items()}


def setup_logging(level: str = "INFO", json: bool = True) -> None:
    shared = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.stdlib.ExtraAdder(),
    ]
    renderer = (
        structlog.processors.JSONRenderer() if json else structlog.dev.ConsoleRenderer(colors=False)
    )
    structlog.configure(
        processors=[
            *shared,
            structlog.processors.format_exc_info,
            scrub_secrets,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )
    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=[*shared, scrub_secrets],
        processors=[structlog.stdlib.ProcessorFormatter.remove_processors_meta, renderer],
    )
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    for noisy in ("httpx", "httpcore", "apscheduler"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    logging.getLogger("uvicorn.access").addFilter(_DropQuietRequests())


class _DropQuietRequests(logging.Filter):
    """Keep out of the logs: the Docker healthcheck (every 30s), and the browser extension asking
    about each video a person opens, which would be a record of what they watch."""

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        return "/api/health" not in msg and "/api/extension/videos/" not in msg


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    return structlog.get_logger(name)
