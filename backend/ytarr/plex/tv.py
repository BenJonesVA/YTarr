"""plex.tv account calls: PIN sign-in, who a token belongs to, and which servers it can open."""

from __future__ import annotations

from typing import Any

import httpx
from defusedxml import ElementTree

from ytarr.plex import client
from ytarr.plex.config import PlexSettings

PLEX_TV = "https://plex.tv/api/v2"


class PlexTvError(Exception):
    pass


def _headers(cfg: PlexSettings, token: str = "") -> dict[str, str]:
    return client.headers(cfg.model_copy(update={"token": token}))


async def _call(method: str, path: str, cfg: PlexSettings, token: str = "", **kw: Any) -> Any:
    try:
        async with httpx.AsyncClient(timeout=15, transport=client.transport) as c:
            r = await c.request(method, f"{PLEX_TV}{path}", headers=_headers(cfg, token), **kw)
    except httpx.HTTPError as e:
        raise PlexTvError(f"Couldn't reach plex.tv: {type(e).__name__}") from e
    if r.status_code == 401:
        raise PlexTvError("plex.tv didn't accept the sign-in")
    if r.status_code >= 400:
        raise PlexTvError(f"plex.tv answered {r.status_code}")
    try:
        return r.json()
    except ValueError as e:
        raise PlexTvError("plex.tv sent something that isn't JSON") from e


async def start_pin(cfg: PlexSettings, product: str = "YTarr") -> dict[str, Any]:
    """A new PIN and the plex.tv page where the person approves it."""
    pin = await _call("POST", "/pins", cfg, params={"strong": "true"})
    fragment = httpx.QueryParams(
        {"clientID": cfg.client_id, "code": pin["code"], "context[device][product]": product}
    )
    url = httpx.URL("https://app.plex.tv/auth", fragment="?" + str(fragment))
    return {"id": int(pin["id"]), "auth_url": str(url)}


async def pin_token(cfg: PlexSettings, pin_id: int) -> str | None:
    """The account token once the person approved the PIN, else None."""
    data = await _call("GET", f"/pins/{pin_id}", cfg)
    return data.get("authToken") or None


async def account(cfg: PlexSettings, token: str) -> dict[str, Any]:
    """id, username and avatar of the account a token belongs to."""
    u = await _call("GET", "/user", cfg, token)
    return {
        "id": int(u["id"]),
        "username": u.get("username") or u.get("title") or f"plex-{u['id']}",
        "thumb": u.get("thumb"),
        "email": u.get("email"),
    }


async def shared_users(cfg: PlexSettings, machine_id: str = "") -> list[dict[str, Any]]:
    """People the owner shares Plex with (plex.tv's user list, XML), for picking whom to invite.

    With ``machine_id``, only those who can open that server (shares they've yet to accept
    included). plex.tv retired the JSON friends API (410), so this is the list Seerr uses too.
    """
    try:
        async with httpx.AsyncClient(timeout=15, transport=client.transport) as c:
            r = await c.get("https://plex.tv/api/users", headers=_headers(cfg, cfg.token))
    except httpx.HTTPError as e:
        raise PlexTvError(f"Couldn't reach plex.tv: {type(e).__name__}") from e
    if r.status_code >= 400:
        raise PlexTvError(f"plex.tv answered {r.status_code}")
    try:
        root = ElementTree.fromstring(r.content)
    except ElementTree.ParseError as e:
        raise PlexTvError("plex.tv sent a user list YTarr can't read") from e
    out = []
    for u in root.iter("User"):
        a = u.attrib
        servers = [srv.get("machineIdentifier") for srv in u.iter("Server")]
        if not a.get("id") or (machine_id and machine_id not in servers):
            continue
        out.append(
            {
                "id": int(a["id"]),
                "username": a.get("username") or a.get("title") or "",
                "email": a.get("email") or None,
                "thumb": a.get("thumb") or None,
            }
        )
    return out


async def server_access(cfg: PlexSettings, token: str, machine_id: str) -> str | None:
    """'owner' or 'shared' if this account can open the server with this id, else None."""
    resources = await _call("GET", "/resources", cfg, token, params={"includeHttps": "1"})
    for r in resources if isinstance(resources, list) else []:
        if r.get("clientIdentifier") == machine_id and "server" in (r.get("provides") or ""):
            return "owner" if r.get("owned") else "shared"
    return None
