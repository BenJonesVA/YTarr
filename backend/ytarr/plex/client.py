"""A small async client for the Plex Media Server API (JSON responses)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote

import httpx

from ytarr import __version__
from ytarr.plex.config import PlexSettings

TIMEOUT = httpx.Timeout(15.0, connect=5.0)
PAGE = 500

# Tests swap this for an httpx.MockTransport.
transport: httpx.AsyncBaseTransport | None = None


class PlexError(Exception):
    pass


def headers(cfg: PlexSettings) -> dict[str, str]:
    h = {
        "Accept": "application/json",
        "X-Plex-Product": "YTarr",
        "X-Plex-Version": __version__,
        "X-Plex-Client-Identifier": cfg.client_id,
    }
    if cfg.token:
        h["X-Plex-Token"] = cfg.token
    return h


class Plex:
    def __init__(self, cfg: PlexSettings) -> None:
        if not cfg.url:
            raise PlexError("Plex URL is not set")
        self.cfg = cfg
        self._c = httpx.AsyncClient(
            base_url=cfg.url, headers=headers(cfg), timeout=TIMEOUT, transport=transport
        )
        self._machine: str | None = None

    async def __aenter__(self) -> Plex:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self._c.aclose()

    async def _req(self, method: str, path: str, **kw: Any) -> dict[str, Any]:
        try:
            r = await self._c.request(method, path, **kw)
        except httpx.HTTPError as e:
            raise PlexError(f"Can't reach Plex at {self.cfg.url}: {type(e).__name__}") from e
        if r.status_code == 401:
            raise PlexError("Plex refused the token (401). Sign in again or check the token.")
        if r.status_code >= 400:
            raise PlexError(f"Plex answered {r.status_code} for {method} {path}")
        if not r.content:
            return {}
        try:
            data = r.json()
        except ValueError as e:
            raise PlexError("Plex sent something that isn't JSON. Is the URL right?") from e
        return data.get("MediaContainer", {}) if isinstance(data, dict) else {}

    # Server

    async def server(self) -> dict[str, Any]:
        """Name, version and machine id. Fails when the token isn't accepted."""
        root = await self._req("GET", "/")
        self._machine = root.get("machineIdentifier")
        return {
            "name": root.get("friendlyName"),
            "version": root.get("version"),
            "machine_id": self._machine,
        }

    async def machine_id(self) -> str:
        if not self._machine:
            await self.server()
        if not self._machine:
            raise PlexError("Plex didn't report its machine id")
        return self._machine

    async def sections(self) -> list[dict[str, Any]]:
        mc = await self._req("GET", "/library/sections")
        return [
            {
                "id": str(d["key"]),
                "title": d.get("title"),
                "type": d.get("type"),
                "agent": d.get("agent"),
                "locations": [loc.get("path") for loc in d.get("Location", [])],
            }
            for d in mc.get("Directory", [])
        ]

    async def scan(self, section_id: str, path: str | None = None) -> None:
        params = {"path": path} if path else None
        await self._req("GET", f"/library/sections/{section_id}/refresh", params=params)

    async def episodes(self, section_id: str) -> AsyncIterator[dict[str, Any]]:
        """Every episode in the section, with file paths and the owner's watch state."""
        start = 0
        while True:
            mc = await self._req(
                "GET",
                f"/library/sections/{section_id}/all",
                params={
                    "type": 4,
                    "X-Plex-Container-Start": start,
                    "X-Plex-Container-Size": PAGE,
                },
            )
            items = mc.get("Metadata", [])
            for m in items:
                yield m
            start += len(items)
            total = mc.get("totalSize", mc.get("size", 0))
            if not items or start >= total:
                return

    async def progress(self, rating_key: str, offset_ms: int, duration_ms: int | None) -> None:
        """Set the token owner's resume point for an episode."""
        params: dict[str, Any] = {
            "key": rating_key,
            "identifier": "com.plexapp.plugins.library",
            "time": offset_ms,
            "state": "stopped",
        }
        if duration_ms:
            params["duration"] = duration_ms
        await self._req("GET", "/:/progress", params=params)

    async def scrobble(self, rating_key: str) -> None:
        """Mark an episode watched for the token owner."""
        await self._req(
            "GET",
            "/:/scrobble",
            params={"key": rating_key, "identifier": "com.plexapp.plugins.library"},
        )

    async def history(
        self, section_id: str, account_id: int, since: int, limit: int = 2000
    ) -> AsyncIterator[dict[str, Any]]:
        """One account's plays in the section since a unix time, newest first.

        The server owner is account 1; people the server is shared with use their plex.tv id.
        """
        start = 0
        while start < limit:
            mc = await self._req(
                "GET",
                "/status/sessions/history/all",
                params={
                    "accountID": account_id,
                    "librarySectionID": section_id,
                    "viewedAt>": since,
                    "sort": "viewedAt:desc",
                    "X-Plex-Container-Start": start,
                    "X-Plex-Container-Size": min(PAGE, limit - start),
                },
            )
            items = mc.get("Metadata", [])
            for m in items:
                yield m
            start += len(items)
            total = mc.get("totalSize", mc.get("size", 0))
            if not items or start >= total:
                return

    # Collections

    def _uri(self, machine: str, keys: list[str]) -> str:
        return f"server://{machine}/com.plexapp.plugins.library/library/metadata/{','.join(keys)}"

    async def find_collection(self, section_id: str, title: str) -> str | None:
        mc = await self._req("GET", f"/library/sections/{section_id}/collections")
        for m in mc.get("Metadata", []):
            if m.get("title") == title:
                return str(m["ratingKey"])
        return None

    async def collection_items(self, key: str) -> set[str]:
        mc = await self._req("GET", f"/library/collections/{key}/children")
        return {str(m["ratingKey"]) for m in mc.get("Metadata", [])}

    async def create_collection(self, section_id: str, title: str, keys: list[str]) -> str:
        uri = self._uri(await self.machine_id(), keys)
        mc = await self._req(
            "POST",
            "/library/collections",
            params={"type": 4, "title": title, "smart": 0, "sectionId": section_id, "uri": uri},
        )
        made = mc.get("Metadata", [])
        if not made:
            raise PlexError("Plex didn't create the collection")
        return str(made[0]["ratingKey"])

    async def add_to_collection(self, key: str, keys: list[str]) -> None:
        uri = self._uri(await self.machine_id(), keys)
        await self._req("PUT", f"/library/collections/{key}/items", params={"uri": uri})

    async def remove_from_collection(self, key: str, item: str) -> None:
        await self._req("DELETE", f"/library/collections/{key}/items/{quote(item)}")

    async def delete_collection(self, key: str) -> None:
        await self._req("DELETE", f"/library/collections/{quote(key)}")

    # Metadata providers (custom agents)

    async def providers(self) -> list[dict[str, Any]]:
        mc = await self._req("GET", "/media/providers/metadata")
        return list(mc.get("MetadataAgentProvider", []))

    async def add_provider(self, uri: str, provider_id: int | None = None) -> None:
        """Register a provider by URL (Plex fetches it to learn its identifier), or re-point one."""
        if provider_id is None:
            await self._req("POST", "/media/providers/metadata", params={"uri": uri})
        else:
            await self._req("PUT", f"/media/providers/metadata/{provider_id}", params={"uri": uri})

    async def agents(self) -> list[dict[str, Any]]:
        """Agents ("metadata agent provider groups") that libraries can use."""
        mc = await self._req("GET", "/media/providers/metadata/group")
        return list(mc.get("MetadataAgentProviderGroup", []))

    async def add_agent(self, title: str, primary: str) -> None:
        await self._req(
            "POST",
            "/media/providers/metadata/group",
            params={"title": title, "primaryIdentifier": primary},
        )
