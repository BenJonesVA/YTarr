"""Signing out people who can no longer open the Plex server."""

from __future__ import annotations

from sqlmodel import col, select

from ytarr import auth
from ytarr.db.models import LoginSession, User
from ytarr.db.session import session_scope
from ytarr.logs import get_logger
from ytarr.plex import tv
from ytarr.plex.config import PlexSettings
from ytarr.services import activity

log = get_logger(__name__)


async def check(cfg: PlexSettings) -> int:
    """End the sessions of Plex accounts the server isn't shared with any more; returns how many
    people that was. Does nothing unless plex.tv gives the owner's full answer. People who have
    a YTarr password, and the server's owner, don't depend on a share."""
    if not cfg.token or not cfg.machine_id:
        return 0
    try:
        if await tv.server_access(cfg, cfg.token, cfg.machine_id) != "owner":
            return 0  # only the owner's token can list everyone it is shared with
        shared = {u["id"] for u in await tv.shared_users(cfg, cfg.machine_id)}
    except tv.PlexTvError as e:
        log.warning("couldn't check who the Plex server is shared with", error=str(e))
        return 0
    with session_scope() as s:
        signed_in = set(s.exec(select(LoginSession.user_id)).all())
        gone = [
            u
            for u in s.exec(
                select(User).where(
                    col(User.plex_id).is_not(None),
                    col(User.password_hash).is_(None),
                    col(User.plex_owner).is_(False),
                )
            ).all()
            if u.plex_id not in shared
            and (u.id in signed_in or u.ext_token_hash or u.ext_next_hash)
        ]
        for u in gone:
            auth.cut_off(s, u)
            activity.record(
                s, "users", f"{u.username} was signed out: no longer has access to Plex"
            )
    return len(gone)
