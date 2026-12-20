"""What a custom role can let a regular user do. Admins can do all of it, and more: the
Overview, System, Settings, Users, Plex and Notifications pages stay admin-only."""

from __future__ import annotations

from enum import StrEnum

from sqlmodel import Session

from ytarr.db.models import CustomRole, Role, User


class Perm(StrEnum):
    AUTO_APPROVE = "auto_approve"
    REQUESTS = "requests"
    CHANNELS = "channels"
    VIDEOS = "videos"
    QUEUE = "queue"
    CLEANUP = "cleanup"
    STATS = "stats"


# Shown on the Users page, in this order.
CATALOG: list[dict[str, str]] = [
    {
        "key": Perm.AUTO_APPROVE,
        "label": "Requests added automatically",
        "description": "Their channel requests are added without waiting for review.",
    },
    {
        "key": Perm.REQUESTS,
        "label": "Review requests",
        "description": "See everyone's channel requests and approve or decline them.",
    },
    {
        "key": Perm.CHANNELS,
        "label": "Manage channels",
        "description": "Add, import, edit, check and remove channels.",
    },
    {
        "key": Perm.VIDEOS,
        "label": "Manage videos",
        "description": "Download, re-download, keep, ignore and delete videos.",
    },
    {
        "key": Perm.QUEUE,
        "label": "Queue and activity",
        "description": "See the download queue and activity log, and retry failed downloads.",
    },
    {
        "key": Perm.CLEANUP,
        "label": "Cleanup",
        "description": "Edit cleanup rules and keep or delete videos that are leaving.",
    },
    {"key": Perm.STATS, "label": "Stats", "description": "See storage and download stats."},
]


def clean(perms: list[str]) -> list[str]:
    """Known permissions only, in catalogue order, without repeats."""
    wanted = set(perms)
    return [p.value for p in Perm if p.value in wanted]


def of(s: Session, u: User) -> set[str]:
    if u.role == Role.ADMIN:
        return {p.value for p in Perm}
    out: set[str] = set()
    if u.role_id is not None and (r := s.get(CustomRole, u.role_id)) is not None:
        out |= set(r.permissions)
    if u.auto_approve:
        out.add(Perm.AUTO_APPROVE.value)
    return out


def role_name(s: Session, u: User) -> str:
    if u.role == Role.ADMIN:
        return "Admin"
    if u.role_id is not None and (r := s.get(CustomRole, u.role_id)) is not None:
        return r.name
    return "User"
