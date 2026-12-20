"""Locate the active, self-updated yt-dlp install. Imports nothing heavy.

Layout under ``$YTARR_CONFIG_DIR/ytdlp``::

    versions/<version>/    pip --target install of yt-dlp[default]
    current                text file naming the active version directory

If ``current`` is missing or broken, the copy bundled in the image's venv is used.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def ytdlp_root(config_dir: Path | None = None) -> Path:
    base = config_dir or Path(os.environ.get("YTARR_CONFIG_DIR", "/config"))
    return base / "ytdlp"


def active_dir(config_dir: Path | None = None) -> Path | None:
    root = ytdlp_root(config_dir)
    try:
        name = (root / "current").read_text().strip()
    except OSError:
        return None
    if not name or "/" in name or name.startswith("."):
        return None
    path = root / "versions" / name
    return path if (path / "yt_dlp" / "__init__.py").exists() else None


def activate(config_dir: Path | None = None) -> Path | None:
    """Put the updated yt-dlp first on sys.path. Call before importing yt_dlp."""
    path = active_dir(config_dir)
    if path is not None and str(path) not in sys.path:
        sys.path.insert(0, str(path))
    return path
