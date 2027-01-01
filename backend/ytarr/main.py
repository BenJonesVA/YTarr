from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from ytarr import __version__, scheduler
from ytarr.api import (
    auth_routes,
    cast,
    channels,
    cleanup,
    extension,
    notifications,
    plex,
    queue_routes,
    recommendations,
    requests,
    stats,
    system,
    users,
    videos,
)
from ytarr.auth import SESSION_FOR
from ytarr.config import Env, get_env
from ytarr.db.session import init_engine
from ytarr.headers import SecurityHeaders
from ytarr.logs import get_logger, setup_logging
from ytarr.plex import provider as plex_provider
from ytarr.services import pot
from ytarr.services.queue import queue

log = get_logger(__name__)
PKG_DIR = Path(__file__).resolve().parent


def run_migrations(env: Env) -> None:
    cfg = Config()
    cfg.set_main_option("script_location", str(PKG_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{env.db_path}")
    command.upgrade(cfg, "head")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    env = get_env()
    init_engine(env.db_path)
    run_migrations(env)
    setup_logging(env.log_level, env.log_json)  # after alembic, which reconfigures logging
    log.info(
        "ytarr starting",
        version=__version__,
        config_dir=str(env.config_dir),
        media_dir=str(env.media_dir),
    )
    if not env.disable_scheduler:
        queue.start()
        scheduler.start()
        pot.server.start()
    yield
    scheduler.shutdown()
    await queue.stop()
    await pot.server.stop()


def create_app() -> FastAPI:
    env = get_env()
    env.ensure_dirs()
    setup_logging(env.log_level, env.log_json)
    app = FastAPI(
        title="YTarr",
        version=__version__,
        lifespan=lifespan,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        redoc_url=None,
    )
    app.add_middleware(
        SessionMiddleware,
        secret_key=env.secret_key(),
        session_cookie="ytarr_session",
        max_age=int(SESSION_FOR.total_seconds()),
        same_site="lax",
        https_only=False,
    )
    app.add_middleware(SecurityHeaders)
    for r in (
        # Before queue_routes: its POST /api/videos/{id}/{action} would swallow /progress
        # and /cast.
        videos.router,
        cast.router,
        auth_routes.router,
        channels.router,
        cleanup.router,
        extension.router,
        plex.router,
        plex_provider.router,
        queue_routes.router,
        recommendations.router,
        notifications.router,
        requests.router,
        stats.router,
        system.router,
        users.router,
    ):
        app.include_router(r)
    _mount_spa(app, env.static_dir or PKG_DIR.parent / "static")
    return app


def _mount_spa(app: FastAPI, static: Path) -> None:
    index = static / "index.html"
    if (static / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=static / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str, request: Request) -> FileResponse:
        if path.startswith(("api/", "plex-provider/")):
            raise HTTPException(404)
        candidate = (static / path).resolve()
        if path and candidate.is_file() and static.resolve() in candidate.parents:
            return FileResponse(candidate)
        if not index.exists():
            raise HTTPException(404, "UI not built. Run `npm run build` in frontend/.")
        return FileResponse(index, headers={"Cache-Control": "no-cache"})


def run() -> None:
    import uvicorn

    env = get_env()
    uvicorn.run(
        "ytarr.main:create_app",
        factory=True,
        host=env.host,
        port=env.port,
        proxy_headers=True,
        forwarded_allow_ips=env.trusted_proxies,
        log_config=None,
    )
