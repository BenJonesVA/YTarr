"""Database tables.

A Video row is never deleted: it doubles as the download archive, so a video that was deleted or
ignored is never downloaded again.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import Column, Index, UniqueConstraint
from sqlalchemy.types import JSON, DateTime, TypeDecorator
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(UTC)


class UTCDateTime(TypeDecorator):
    """Stores naive UTC in SQLite and always hands back aware UTC datetimes."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value, dialect):  # type: ignore[no-untyped-def]
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value, dialect):  # type: ignore[no-untyped-def]
        return None if value is None else value.replace(tzinfo=UTC)


class VideoStatus(StrEnum):
    DISCOVERED = "discovered"  # seen, not yet decided (transient)
    SKIPPED = "skipped"  # filtered out or before the backfill window; can be downloaded manually
    QUEUED = "queued"
    DOWNLOADING = "downloading"
    DOWNLOADED = "downloaded"
    FAILED = "failed"  # gave up after retries, or a permanent error
    DELETED = "deleted"  # file removed (by user or cleanup); never auto re-downloaded
    IGNORED = "ignored"  # user said never download


class VideoKind(StrEnum):
    VIDEO = "video"
    SHORT = "short"
    LIVE = "live"  # livestream VOD / premiere archive
    UPCOMING = "upcoming"  # scheduled live or premiere; not downloadable yet


class BackfillMode(StrEnum):
    NONE = "none"
    LAST_N = "last_n"
    SINCE = "since"
    ALL = "all"


class SourceKind(StrEnum):
    CHANNEL = "channel"
    PLAYLIST = "playlist"  # a followed playlist: its own show, whoever uploaded the videos


class Channel(SQLModel, table=True):
    """Something YTarr downloads from: a channel, or a playlist (see ``kind``)."""

    id: str = Field(primary_key=True, description="UC… channel id, or a playlist's id")
    kind: SourceKind = SourceKind.CHANNEL
    handle: str | None = None  # a playlist's: its owner's @handle
    owner_name: str | None = None  # a playlist's owner (the channel that made it)
    name: str
    description: str = ""
    folder_name: str = Field(description="Fixed at add time so renames never move files")
    avatar_url: str | None = None
    banner_url: str | None = None
    has_avatar: bool = False
    has_banner: bool = False

    # Per-channel overrides; None means "use the global default".
    max_height: int | None = None
    container: str | None = None
    include_shorts: bool | None = None
    include_lives: bool | None = None
    title_include: str | None = None
    title_exclude: str | None = None
    min_minutes: int | None = None  # 0 turns off a global limit for this channel
    max_minutes: int | None = None
    sponsorblock: str | None = None  # off / mark / remove

    backfill_mode: BackfillMode = BackfillMode.NONE
    backfill_value: str | None = None  # N for last_n, ISO date for since

    # You pay for this channel's membership (and the cookies are from that account). When False,
    # its members-only videos are skipped.
    member: bool = False
    # Don't track what's watched here (e.g. music videos); see ytarr.services.watching.
    ignore_watching: bool = False
    paused: bool = False
    # False for a channel added only for one-off videos: never checked for new uploads.
    followed: bool = True
    terminated: bool = False
    initial_sync_done: bool = False
    added_at: datetime = Field(default_factory=utcnow, sa_type=UTCDateTime)
    last_rss_at: datetime | None = Field(default=None, sa_type=UTCDateTime)
    last_sync_at: datetime | None = Field(default=None, sa_type=UTCDateTime)
    last_meta_at: datetime | None = Field(default=None, sa_type=UTCDateTime)
    listed_all_at: datetime | None = Field(
        default=None, sa_type=UTCDateTime, description="Last full listing of every video"
    )
    sync_error: str | None = None


class Video(SQLModel, table=True):
    __table_args__ = (
        Index("ix_video_status_next", "status", "next_attempt_at"),
        UniqueConstraint("channel_id", "season", "episode", name="uq_video_episode"),
    )

    id: str = Field(primary_key=True, description="11-char YouTube id")
    channel_id: str = Field(foreign_key="channel.id", index=True)
    title: str = ""
    description: str = ""
    published_at: datetime | None = Field(default=None, sa_type=UTCDateTime, index=True)
    published_exact: bool = False  # False when only an approximate date is known
    duration: int | None = None
    kind: VideoKind = VideoKind.VIDEO
    status: VideoStatus = Field(default=VideoStatus.DISCOVERED, index=True)
    skip_reason: str | None = None
    members_only: bool = False  # as marked in the last listing; some are made public later

    season: int | None = None
    episode: int | None = None
    file_path: str | None = None  # relative to the media root
    files: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    size_bytes: int = 0
    height: int | None = None

    discovered_at: datetime = Field(default_factory=utcnow, sa_type=UTCDateTime)
    # Found in the channel's back catalogue (first listing or a deeper rescan), not a new upload.
    backlog: bool = False
    downloaded_at: datetime | None = Field(default=None, sa_type=UTCDateTime)
    attempts: int = 0
    next_attempt_at: datetime | None = Field(default=None, sa_type=UTCDateTime)
    priority: int = 0  # higher first; manual "download now" bumps it
    error: str | None = None
    ytdlp_version: str | None = None

    # Cleanup (phase 3)
    pinned: bool = False  # never matched by cleanup rules
    leaving_at: datetime | None = Field(default=None, sa_type=UTCDateTime)  # "Leaving soon"
    leaving_rule_id: int | None = None  # the rule group that marked it (no FK: rules can go)
    removed_reason: str | None = None

    # Plex (phase 4): the owner's watch state, from the last sync. None = not seen in Plex.
    plex_rating_key: str | None = None
    plex_views: int | None = None
    plex_last_viewed_at: datetime | None = Field(default=None, sa_type=UTCDateTime)
    # Where the owner stopped part way through, in seconds (Plex's viewOffset, or the in-app
    # player). None when not started or finished.
    view_offset: int | None = None


class RuleGroup(SQLModel, table=True):
    """A cleanup rule: conditions picking downloaded videos to delete after a grace period."""

    id: int | None = Field(default=None, primary_key=True)
    name: str
    enabled: bool = True
    dry_run: bool = True  # only report what would happen
    channel_ids: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    conditions: dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    grace_days: int = 7
    created_at: datetime = Field(default_factory=utcnow, sa_type=UTCDateTime)
    updated_at: datetime = Field(default_factory=utcnow, sa_type=UTCDateTime)
    last_run_at: datetime | None = Field(default=None, sa_type=UTCDateTime)
    last_matched: int = 0
    last_matched_bytes: int = 0


class CleanupEvent(SQLModel, table=True):
    """One video removed by a cleanup rule. Kept after the rule or channel is gone."""

    id: int | None = Field(default=None, primary_key=True)
    ts: datetime = Field(default_factory=utcnow, sa_type=UTCDateTime, index=True)
    video_id: str
    channel_id: str
    channel_name: str
    title: str
    rule_id: int | None = None
    rule_name: str
    bytes_freed: int = 0


class Setting(SQLModel, table=True):
    key: str = Field(primary_key=True)
    value: str  # JSON-encoded


class Role(StrEnum):
    ADMIN = "admin"
    USER = "user"


class CustomRole(SQLModel, table=True):
    """A named set of permissions an admin can give regular users (see ytarr.permissions)."""

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(unique=True)
    permissions: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    created_at: datetime = Field(default_factory=utcnow, sa_type=UTCDateTime)


class User(SQLModel, table=True):
    """A person who can sign in: the local admin (password) or a Plex account."""

    id: int | None = Field(default=None, primary_key=True)
    username: str = Field(index=True)
    role: Role = Role.USER
    # A regular user's custom role; admins can do everything and ignore it.
    role_id: int | None = Field(default=None, foreign_key="customrole.id", ondelete="SET NULL")
    password_hash: str | None = None  # only the local admin account has one
    plex_id: int | None = Field(default=None, unique=True)
    plex_username: str | None = None
    plex_thumb: str | None = None
    plex_email: str | None = None  # an invite may name the Plex account by email
    invited_at: datetime | None = Field(default=None, sa_type=UTCDateTime)
    invited_by: str | None = None
    plex_owner: bool = False  # owns the Plex server (its history uses account id 1)
    # What they watch in Plex, from the last refresh: {"channels": {id: score}, "watched": [ids]}
    plex_watch: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    auto_approve: bool = False  # their channel requests are added without review
    yt_handle: str | None = None
    yt_channel_id: str | None = None
    yt_cookies_enc: str | None = None  # Fernet-encrypted cookies.txt, used only for their feeds
    yt_feed_ok_at: datetime | None = Field(default=None, sa_type=UTCDateTime)
    yt_feed_error: str | None = None
    recs_refreshed_at: datetime | None = Field(default=None, sa_type=UTCDateTime)
    # The YTarr browser extension: sha256 of its token, and when it last sent cookies.
    ext_token_hash: str | None = Field(default=None, unique=True)
    # The token inside a downloaded copy, which replaces the one above when it is first used.
    ext_next_hash: str | None = Field(default=None, unique=True)
    ext_browser: str | None = None
    ext_paired_at: datetime | None = Field(default=None, sa_type=UTCDateTime)
    ext_synced_at: datetime | None = Field(default=None, sa_type=UTCDateTime)
    created_at: datetime = Field(default_factory=utcnow, sa_type=UTCDateTime)
    last_login_at: datetime | None = Field(default=None, sa_type=UTCDateTime)


class LoginSession(SQLModel, table=True):
    """One signed-in browser. Its cookie works only while this row exists."""

    id: str = Field(primary_key=True)  # sha256 of the secret in the cookie
    user_id: int = Field(foreign_key="user.id", index=True, ondelete="CASCADE")
    created_at: datetime = Field(default_factory=utcnow, sa_type=UTCDateTime)


class RequestStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"  # approved, channel added
    DECLINED = "declined"
    ADDED = "added"  # YTarr already had the channel


class ChannelRequest(SQLModel, table=True):
    """A request for a channel, or for one video when video_id is set ("" for a channel)."""

    __table_args__ = (UniqueConstraint("user_id", "channel_id", "video_id"),)

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True, ondelete="CASCADE")
    channel_id: str
    video_id: str = ""
    video_title: str | None = None
    name: str  # the channel's name
    handle: str | None = None
    avatar_url: str | None = None
    status: RequestStatus = Field(default=RequestStatus.PENDING, index=True)
    note: str | None = None
    created_at: datetime = Field(default_factory=utcnow, sa_type=UTCDateTime)
    decided_at: datetime | None = Field(default=None, sa_type=UTCDateTime)
    decided_by: str | None = None


class Recommendation(SQLModel, table=True):
    """A channel suggested to one user, with the reasons it was suggested."""

    __table_args__ = (UniqueConstraint("user_id", "channel_id"),)

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True, ondelete="CASCADE")
    channel_id: str
    name: str = ""
    handle: str | None = None
    thumb_url: str | None = None
    score: float = 0
    reasons: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    videos: list[dict[str, Any]] = Field(
        default_factory=list, sa_column=Column(JSON, nullable=False)
    )  # a few sample videos: id, title, thumb
    refreshed_at: datetime = Field(default_factory=utcnow, sa_type=UTCDateTime)
    dismissed: bool = False


class ActivityEvent(SQLModel, table=True):
    """Human-readable activity log shown in the UI (downloads, failures, updates...)."""

    id: int | None = Field(default=None, primary_key=True)
    ts: datetime = Field(default_factory=utcnow, sa_type=UTCDateTime, index=True)
    level: str = "info"
    kind: str
    message: str
    channel_id: str | None = None
    video_id: str | None = None


class Notifier(SQLModel, table=True):
    """Somewhere to send notifications: an Apprise URL (Discord, ntfy, Telegram, email...)."""

    id: int | None = Field(default=None, primary_key=True)
    name: str
    url_enc: str  # the Apprise URL, encrypted: it holds webhook tokens and passwords
    events: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    enabled: bool = True
    created_at: datetime = Field(default_factory=utcnow, sa_type=UTCDateTime)
    last_sent_at: datetime | None = Field(default=None, sa_type=UTCDateTime)
    last_error: str | None = None


class StatSnapshot(SQLModel, table=True):
    """The library's size on a day (UTC), for the growth charts. Today's row is kept current."""

    day: str = Field(primary_key=True, description="YYYY-MM-DD")
    channels: int = 0
    videos: int = 0  # downloaded videos on disk
    bytes: int = 0
    watched: int = 0  # of those, watched in Plex
    free_bytes: int | None = None
