from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlmodel import Session, create_engine

from ytarr.config import make_private

_engine: Engine | None = None


def _sqlite_pragmas(dbapi_conn, _record) -> None:  # type: ignore[no-untyped-def]
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA synchronous=NORMAL")
    cur.execute("PRAGMA foreign_keys=ON")
    cur.execute("PRAGMA busy_timeout=10000")
    cur.close()


def make_engine(url: str) -> Engine:
    engine = create_engine(url, connect_args={"check_same_thread": False})
    if url.startswith("sqlite"):
        event.listen(engine, "connect", _sqlite_pragmas)
    return engine


def init_engine(db_path: Path | None = None, url: str | None = None) -> Engine:
    global _engine
    if db_path is not None:
        # It holds the Plex token. SQLite gives the files it adds the database's permissions.
        db_path.touch(0o600)
        for suffix in ("", "-wal", "-shm"):
            make_private(db_path.with_name(db_path.name + suffix))
    _engine = make_engine(url or f"sqlite:///{db_path}")
    return _engine


def get_engine() -> Engine:
    if _engine is None:
        raise RuntimeError("database engine not initialised")
    return _engine


@contextmanager
def session_scope() -> Iterator[Session]:
    """A session that commits on success. Objects stay usable after the block."""
    with Session(get_engine(), expire_on_commit=False) as s:
        yield s
        s.commit()


def get_session() -> Iterator[Session]:
    """FastAPI dependency."""
    with Session(get_engine(), expire_on_commit=False) as s:
        yield s
