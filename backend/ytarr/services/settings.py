"""Runtime settings stored in the DB, with typed defaults."""

from __future__ import annotations

import json
import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator
from sqlmodel import Session

from ytarr.db.models import Setting
from ytarr.services.filters import validate_pattern

_KEY = "app"

# SponsorBlock segment categories that can be marked or cut (yt-dlp's names).
SPONSORBLOCK_CATEGORIES = (
    "sponsor",
    "selfpromo",
    "interaction",
    "intro",
    "outro",
    "preview",
    "hook",
    "filler",
    "music_offtopic",
)


class AppSettings(BaseModel):
    # Library
    library_subdir: str = Field("YouTube", description="Folder under the media root")

    # Download defaults (channels can override)
    max_height: int = 1080
    container: Literal["mp4", "mkv"] = "mp4"
    include_shorts: bool = False
    include_lives: bool = False
    title_include: str | None = None
    title_exclude: str | None = None
    # Length limits in minutes; None means no limit. Shorts are not affected.
    min_minutes: int | None = Field(None, ge=0, le=6000)
    max_minutes: int | None = Field(None, ge=0, le=6000)
    # SponsorBlock: mark segments as chapters, or cut them out of the file.
    sponsorblock: Literal["off", "mark", "remove"] = "off"
    sponsorblock_categories: list[str] = Field(
        default_factory=lambda: ["sponsor", "selfpromo", "interaction"]
    )
    write_subtitles: bool = False
    subtitle_langs: str = "en"

    # Scheduling
    rss_interval_minutes: int = Field(60, ge=10, le=1440)
    full_sync_hours: int = Field(24, ge=1, le=168)
    concurrency: int = Field(1, ge=1, le=4)
    # Pause between starting downloads, and between yt-dlp requests (polite, avoids bans)
    download_gap_seconds: int = Field(15, ge=0, le=3600)
    sleep_requests_seconds: float = Field(1.0, ge=0, le=30)
    rate_limit: str | None = Field(None, description="e.g. 5M; empty for unlimited")

    # Cleanup rules
    cleanup_interval_hours: int = Field(24, ge=1, le=168)

    # yt-dlp
    ytdlp_auto_update: bool = True
    # PO tokens for YouTube: the bundled provider, one you run yourself, or none.
    pot_provider: Literal["builtin", "external", "off"] = "builtin"
    pot_url: str | None = Field(None, description="External provider, e.g. http://bgutil:4416")
    # Ask GitHub once a day whether a newer YTarr release is out
    update_check: bool = True
    # Check the software YTarr runs against OSV.dev's vulnerability data once a day
    dependency_check: bool = True

    # Database backups in /config/backups
    backup_enabled: bool = True  # nightly
    backup_keep: int = Field(7, ge=1, le=90)

    @field_validator("title_include", "title_exclude")
    @classmethod
    def _regex(cls, v: str | None) -> str | None:
        v = v or None
        validate_pattern(v)
        return v

    @field_validator("min_minutes", "max_minutes")
    @classmethod
    def _minutes(cls, v: int | None) -> int | None:
        return v or None

    @field_validator("sponsorblock_categories")
    @classmethod
    def _categories(cls, v: list[str]) -> list[str]:
        if bad := set(v) - set(SPONSORBLOCK_CATEGORIES):
            raise ValueError(f"unknown SponsorBlock categories: {', '.join(sorted(bad))}")
        return [c for c in SPONSORBLOCK_CATEGORIES if c in v]

    @field_validator("rate_limit")
    @classmethod
    def _rate(cls, v: str | None) -> str | None:
        import re

        v = (v or "").strip() or None
        if v and not re.fullmatch(r"\d+(\.\d+)?[KMG]?", v, re.I):
            raise ValueError("rate limit looks like 500K or 5M")
        return v

    @field_validator("pot_url")
    @classmethod
    def _pot_url(cls, v: str | None) -> str | None:
        v = (v or "").strip().rstrip("/") or None
        if v and not re.fullmatch(r"https?://[^\s/?#]+(/[^\s?#]*)?", v):
            raise ValueError("the PO token server address looks like http://host:4416")
        return v

    @field_validator("library_subdir")
    @classmethod
    def _subdir(cls, v: str) -> str:
        v = v.strip().strip("/")
        if not v or ".." in v.split("/"):
            raise ValueError("invalid folder name")
        return v


def load_settings(session: Session) -> AppSettings:
    row = session.get(Setting, _KEY)
    data: dict[str, Any] = json.loads(row.value) if row else {}
    return AppSettings.model_validate(data)


def save_settings(session: Session, settings: AppSettings) -> None:
    row = session.get(Setting, _KEY) or Setting(key=_KEY, value="{}")
    row.value = settings.model_dump_json()
    session.add(row)


def get_value(session: Session, key: str, default: Any = None) -> Any:
    row = session.get(Setting, key)
    return json.loads(row.value) if row else default


def set_value(session: Session, key: str, value: Any) -> None:
    row = session.get(Setting, key) or Setting(key=key, value="null")
    row.value = json.dumps(value, default=str)
    session.add(row)
