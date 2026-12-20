from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlmodel import SQLModel

from ytarr.config import Env, get_env
from ytarr.db.models import Channel
from ytarr.db.session import get_engine, init_engine, session_scope

CID = "UCSMOQeBJ2RAnuFungnQOxLg"


@pytest.fixture(autouse=True)
def _fresh_rate_limits() -> Iterator[None]:
    from ytarr import auth

    auth._failures.clear()
    yield
    auth._failures.clear()


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Env]:
    monkeypatch.setenv("YTARR_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("YTARR_MEDIA_DIR", str(tmp_path / "media"))
    monkeypatch.setenv("YTARR_DISABLE_SCHEDULER", "1")
    monkeypatch.setenv("YTARR_LOG_JSON", "0")
    get_env.cache_clear()
    e = get_env()
    e.ensure_dirs()
    (e.media_dir / ".mounted").write_text("")
    yield e
    get_env.cache_clear()


@pytest.fixture
def db(env: Env) -> Env:
    """Tables created directly (the API tests get them from the app's migrations instead)."""
    init_engine(env.db_path)
    SQLModel.metadata.create_all(get_engine())
    return env


@pytest.fixture
def channel(db: Env) -> Channel:
    ch = Channel(
        id=CID, name="Blender", folder_name=f"Blender [youtube-{CID}]", initial_sync_done=True
    )
    with session_scope() as s:
        s.add(ch)
    return ch
