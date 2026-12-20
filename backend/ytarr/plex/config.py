"""Plex settings, stored apart from the app settings because they hold a token."""

from __future__ import annotations

import secrets
import uuid

from pydantic import BaseModel, Field, field_validator
from sqlmodel import Session

from ytarr.logs import register_secret
from ytarr.services import settings as settings_svc

_KEY = "plex"


class PlexSettings(BaseModel):
    enabled: bool = False
    url: str = Field("", description="How YTarr reaches Plex, e.g. http://192.168.1.10:32400")
    token: str = ""  # X-Plex-Token; may be empty for servers that allow this network
    section_id: str | None = None  # the TV library holding YTarr's folder
    # Where Plex sees YTarr's library folder (the "YouTube" folder), e.g. /data/YouTube.
    library_path: str = ""
    # How Plex reaches YTarr, for the metadata provider URL; empty: the address in the browser.
    ytarr_url: str = ""

    scan_after_changes: bool = True
    sync_minutes: int = Field(60, ge=5, le=1440)
    leaving_collection: bool = True
    collection_name: str = Field("Leaving Soon", min_length=1, max_length=100)

    # Sign-in: people the Plex server is shared with may sign in to YTarr (as regular users),
    # and, with invite_only, only once an admin has invited them.
    allow_shared_users: bool = True
    invite_only: bool = True
    # Plex is the only way in: the password form is refused (YTARR_PASSWORD_LOGIN=1 undoes it).
    plex_only: bool = False
    machine_id: str = ""  # the server's id, remembered for sign-in when Plex is briefly down

    # Plex calls the metadata provider without logging in; this secret in its URL stands in.
    provider_token: str = Field(default_factory=lambda: secrets.token_urlsafe(18))
    client_id: str = Field(default_factory=lambda: str(uuid.uuid4()))

    @field_validator("url", "ytarr_url")
    @classmethod
    def _url(cls, v: str) -> str:
        v = v.strip().rstrip("/")
        if v and not v.startswith(("http://", "https://")):
            v = "http://" + v
        return v

    @field_validator("library_path")
    @classmethod
    def _path(cls, v: str) -> str:
        v = v.strip()
        return v.rstrip("/\\") if len(v) > 1 else v

    @field_validator("collection_name")
    @classmethod
    def _name(cls, v: str) -> str:
        return v.strip()

    @property
    def configured(self) -> bool:
        return self.enabled and bool(self.url) and bool(self.section_id)


def load(s: Session) -> PlexSettings:
    data = settings_svc.get_value(s, _KEY)
    cfg = PlexSettings.model_validate(data or {})
    if data is None or "provider_token" not in data:
        # Pin the generated secrets now, even on a read-only request, or they'd change each time.
        save(s, cfg)
        s.commit()
    register_secret(cfg.token)
    register_secret(cfg.provider_token)
    return cfg


def save(s: Session, cfg: PlexSettings) -> None:
    settings_svc.set_value(s, _KEY, cfg.model_dump())
    register_secret(cfg.token)
    register_secret(cfg.provider_token)
