"""A Plex Custom Metadata Provider serving YTarr's own channel and video details.

Plex adds it under Settings > Metadata Agents from the URL ``{base}/plex-provider/{token}``. A
channel is a show, an upload year a season, a video an episode (numbered as in the file names).
Plex can't log in, so the secret token in the URL is the access check. Everything comes from the
database and the files on disk; nothing is fetched from YouTube.

Rating keys: ``c-{channel id}``, ``s-{year}-{channel id}``, ``v-{video id}``.
"""

from __future__ import annotations

import re
import secrets
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy import func
from sqlmodel import Session, col, select

from ytarr import __version__
from ytarr.config import get_env
from ytarr.db.models import Channel, Video, VideoStatus
from ytarr.db.session import get_session
from ytarr.plex import config
from ytarr.services import library
from ytarr.services import settings as settings_svc

IDENTIFIER = "tv.plex.agents.custom.ytarr"
PREFIX = "/plex-provider"
DEFAULT_PAGE = 20

_CHANNEL_IN_PATH = re.compile(r"\[youtube-((?:UC|PL|EC|OLAK5uy_)[A-Za-z0-9_-]+)\]")
_VIDEO_IN_PATH = re.compile(r"\[([A-Za-z0-9_-]{11})\]\.[A-Za-z0-9]+$")
_SEASON_KEY = re.compile(r"^s-(\d{1,4})-(.+)$")


def check_token(token: str, s: Session = Depends(get_session)) -> str:
    if not secrets.compare_digest(token.encode(), config.load(s).provider_token.encode()):
        raise HTTPException(404, "Not found")
    return token


router = APIRouter(
    prefix=PREFIX + "/{token}", tags=["plex-provider"], dependencies=[Depends(check_token)]
)


def guid(kind: str, key: str) -> str:
    return f"{IDENTIFIER}://{kind}/{key}"


def container(items: list[dict[str, Any]], total: int | None = None, offset: int = 0) -> dict:
    return {
        "MediaContainer": {
            "offset": offset,
            "totalSize": len(items) if total is None else total,
            "identifier": IDENTIFIER,
            "size": len(items),
            "Metadata": items,
        }
    }


class Ctx:
    """Per-request helpers: absolute image URLs (Plex fetches them) and library paths."""

    def __init__(self, request: Request, token: str, s: Session) -> None:
        self.base = str(request.base_url).rstrip("/") + f"{PREFIX}/{token}"
        self.s = s
        self.app = settings_svc.load_settings(s)

    def channel_image(self, ch: Channel, name: str) -> str | None:
        p = library.channel_dir(ch, self.app) / f"{name}.jpg"
        return f"{self.base}/images/c/{ch.id}/{name}.jpg" if p.is_file() else None

    def video_image(self, v: Video) -> str | None:
        return f"{self.base}/images/v/{v.id}.jpg" if _thumb_path(v) else None


def _thumb_path(v: Video) -> Path | None:
    for rel in v.files or []:
        if rel.endswith(".jpg"):
            p = get_env().media_dir / rel
            if p.is_file():
                return p
    return None


def _date(d: datetime | None) -> str | None:
    return d.date().isoformat() if d else None


def _downloaded(s: Session, channel_id: str, season: int | None = None) -> Any:
    q = select(Video).where(
        Video.channel_id == channel_id,
        Video.status == VideoStatus.DOWNLOADED,
        col(Video.season).is_not(None),
    )
    if season is not None:
        q = q.where(Video.season == season)
    return q


def _seasons(s: Session, channel_id: str) -> list[int]:
    rows = s.exec(
        select(Video.season)
        .where(
            Video.channel_id == channel_id,
            Video.status == VideoStatus.DOWNLOADED,
            col(Video.season).is_not(None),
        )
        .distinct()
        .order_by(Video.season)
    ).all()
    return [r for r in rows if r is not None]


# Metadata objects


def show_md(ctx: Ctx, ch: Channel, *, children: bool = False) -> dict[str, Any]:
    first = ctx.s.exec(
        select(func.min(Video.published_at)).where(
            Video.channel_id == ch.id, Video.status == VideoStatus.DOWNLOADED
        )
    ).one()
    aired = first or ch.added_at
    key = f"c-{ch.id}"
    poster, art = ctx.channel_image(ch, "show"), ctx.channel_image(ch, "background")
    md: dict[str, Any] = {
        "type": "show",
        "ratingKey": key,
        "key": f"/library/metadata/{key}",
        "guid": guid("show", key),
        "title": ch.name,
        "summary": ch.description or "",
        "originallyAvailableAt": _date(aired),
        "year": aired.year,
        "studio": "YouTube",
        "Network": [{"tag": "YouTube"}],
        "Genre": [{"tag": "YouTube"}],
        "Image": [
            *([{"type": "coverPoster", "url": poster, "alt": ch.name}] if poster else []),
            *([{"type": "background", "url": art, "alt": ch.name}] if art else []),
        ],
    }
    if poster:
        md["thumb"] = poster
    if art:
        md["art"] = art
    if children:
        seasons = [season_md(ctx, ch, y) for y in _seasons(ctx.s, ch.id)]
        md["Children"] = {"size": len(seasons), "Metadata": seasons}
    return md


def season_md(ctx: Ctx, ch: Channel, year: int, *, children: bool = False) -> dict[str, Any]:
    key, parent = f"s-{year}-{ch.id}", f"c-{ch.id}"
    poster = ctx.channel_image(ch, "show")
    md: dict[str, Any] = {
        "type": "season",
        "ratingKey": key,
        "key": f"/library/metadata/{key}",
        "guid": guid("season", key),
        "title": f"Season {year}",
        "index": year,
        "originallyAvailableAt": f"{year}-01-01",
        "year": year,
        "parentRatingKey": parent,
        "parentKey": f"/library/metadata/{parent}",
        "parentGuid": guid("show", parent),
        "parentType": "show",
        "parentTitle": ch.name,
    }
    if poster:
        md["thumb"] = md["parentThumb"] = poster
        md["Image"] = [{"type": "coverPoster", "url": poster, "alt": ch.name}]
    if children:
        eps = ctx.s.exec(_downloaded(ctx.s, ch.id, year).order_by(Video.episode)).all()
        items = [episode_md(ctx, ch, v) for v in eps]
        md["Children"] = {"size": len(items), "Metadata": items}
    return md


def episode_md(ctx: Ctx, ch: Channel, v: Video) -> dict[str, Any]:
    key = f"v-{v.id}"
    season = f"s-{v.season}-{ch.id}"
    show = f"c-{ch.id}"
    md: dict[str, Any] = {
        "type": "episode",
        "ratingKey": key,
        "key": f"/library/metadata/{key}",
        "guid": guid("episode", key),
        "title": v.title,
        "summary": v.description or "",
        "originallyAvailableAt": _date(v.published_at),
        "year": v.published_at.year if v.published_at else v.season,
        "index": v.episode,
        "parentIndex": v.season,
        "parentRatingKey": season,
        "parentKey": f"/library/metadata/{season}",
        "parentGuid": guid("season", season),
        "parentType": "season",
        "parentTitle": f"Season {v.season}",
        "grandparentRatingKey": show,
        "grandparentKey": f"/library/metadata/{show}",
        "grandparentGuid": guid("show", show),
        "grandparentType": "show",
        "grandparentTitle": ch.name,
    }
    if v.duration:
        md["duration"] = v.duration * 1000
    if thumb := ctx.video_image(v):
        md["thumb"] = thumb
        md["Image"] = [{"type": "snapshot", "url": thumb, "alt": v.title}]
    if poster := ctx.channel_image(ch, "show"):
        md["grandparentThumb"] = poster
    return md


# Lookups


def _resolve(s: Session, key: str) -> tuple[str, Channel, Any]:
    """('show', channel, None) | ('season', channel, year) | ('episode', channel, video)."""
    if key.startswith("v-"):
        v = s.get(Video, key[2:])
        if v and v.status == VideoStatus.DOWNLOADED and v.season:
            ch = s.get(Channel, v.channel_id)
            if ch:
                return "episode", ch, v
    elif key.startswith("c-"):
        ch = s.get(Channel, key[2:])
        if ch:
            return "show", ch, None
    elif m := _SEASON_KEY.match(key):
        ch = s.get(Channel, m.group(2))
        if ch:
            return "season", ch, int(m.group(1))
    raise HTTPException(404, "Not found")


def _norm(t: str) -> str:
    t = _CHANNEL_IN_PATH.sub("", t)
    return re.sub(r"[^\w]+", " ", t).strip().casefold()


def _find_channels(s: Session, title: str | None, filename: str | None, manual: bool) -> list:
    for text in (filename, title):
        if text and (m := _CHANNEL_IN_PATH.search(text)):
            ch = s.get(Channel, m.group(1))
            if ch:
                return [ch]
    if not title:
        return []
    want = _norm(title)
    channels = s.exec(select(Channel).order_by(Channel.name)).all()
    exact = [c for c in channels if want in (_norm(c.name), _norm(c.folder_name))]
    if exact or not manual:
        return exact[:1] if not manual else exact
    return [c for c in channels if want and want in _norm(c.name)]


def _int(v: Any) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _page(request: Request) -> tuple[int, int]:
    def get(name: str) -> int | None:
        return _int(request.headers.get(name) or request.query_params.get(name))

    start = max(get("X-Plex-Container-Start") or 0, 0)
    size = get("X-Plex-Container-Size")
    return start, DEFAULT_PAGE if size is None or size < 0 else size


def _flag(v: Any) -> bool:
    return str(v).lower() in ("1", "true")


# Routes


@router.get("")
@router.get("/")
def provider_root() -> dict[str, Any]:
    scheme = [{"scheme": IDENTIFIER}]
    return {
        "MediaProvider": {
            "identifier": IDENTIFIER,
            "title": "YTarr",
            "version": __version__,
            "Types": [{"type": t, "Scheme": scheme} for t in (2, 3, 4)],
            "Feature": [
                {"type": "metadata", "key": "/library/metadata"},
                {"type": "match", "key": "/library/metadata/matches"},
            ],
        }
    }


@router.post("/library/metadata/matches")
async def match(request: Request, token: str, s: Session = Depends(get_session)) -> dict:
    try:
        body = await request.json()
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        raise HTTPException(400, "Expected a JSON object")
    hints: dict[str, Any] = {**request.query_params, **body}
    kind = _int(hints.get("type"))
    if kind not in (2, 3, 4):
        raise HTTPException(400, "type must be 2, 3 or 4")
    ctx = Ctx(request, token, s)
    manual = _flag(hints.get("manual"))
    children = _flag(hints.get("includeChildren"))
    filename = hints.get("filename")

    if kind == 4 and filename and (m := _VIDEO_IN_PATH.search(str(filename))):
        v = s.get(Video, m.group(1))
        ch = s.get(Channel, v.channel_id) if v else None
        if v and ch and v.season and v.status == VideoStatus.DOWNLOADED:
            return container([episode_md(ctx, ch, v)])

    title = hints.get({2: "title", 3: "parentTitle", 4: "grandparentTitle"}[kind])
    channels = _find_channels(s, title, filename, manual)
    out: list[dict[str, Any]] = []
    for ch in channels:
        if kind == 2:
            out.append(show_md(ctx, ch, children=children))
        elif kind == 3:
            year = _int(hints.get("index"))
            if year in _seasons(s, ch.id):
                out.append(season_md(ctx, ch, year, children=children))  # type: ignore[arg-type]
        else:
            v = _episode_by_hints(s, ch, hints)
            if v:
                out.append(episode_md(ctx, ch, v))
    return container(out)


def _episode_by_hints(s: Session, ch: Channel, hints: dict[str, Any]) -> Video | None:
    season, index = _int(hints.get("parentIndex")), _int(hints.get("index"))
    q = _downloaded(s, ch.id)
    if season is not None and index is not None:
        return s.exec(q.where(Video.season == season, Video.episode == index)).first()
    if date := hints.get("date"):
        try:
            day = datetime.fromisoformat(str(date)[:10]).date()
        except ValueError:
            return None
        same_day = (v for v in s.exec(q).all() if v.published_at and v.published_at.date() == day)
        return next(same_day, None)
    return None


@router.get("/library/metadata/{key}")
def metadata(
    key: str, request: Request, token: str, s: Session = Depends(get_session)
) -> dict[str, Any]:
    kind, ch, extra = _resolve(s, key)
    ctx = Ctx(request, token, s)
    children = _flag(request.query_params.get("includeChildren"))
    if kind == "show":
        return container([show_md(ctx, ch, children=children)])
    if kind == "season":
        return container([season_md(ctx, ch, extra, children=children)])
    return container([episode_md(ctx, ch, extra)])


@router.get("/library/metadata/{key}/children")
def children(
    key: str, request: Request, token: str, s: Session = Depends(get_session)
) -> dict[str, Any]:
    kind, ch, extra = _resolve(s, key)
    ctx = Ctx(request, token, s)
    start, size = _page(request)
    if kind == "show":
        years = _seasons(s, ch.id)
        return container(
            [season_md(ctx, ch, y) for y in years[start : start + size]], len(years), start
        )
    if kind == "season":
        return _episodes_page(ctx, ch, _downloaded(s, ch.id, extra), start, size)
    raise HTTPException(404, "Episodes have no children")


@router.get("/library/metadata/{key}/grandchildren")
def grandchildren(
    key: str, request: Request, token: str, s: Session = Depends(get_session)
) -> dict[str, Any]:
    kind, ch, _ = _resolve(s, key)
    if kind != "show":
        raise HTTPException(404, "Only shows have grandchildren")
    start, size = _page(request)
    return _episodes_page(Ctx(request, token, s), ch, _downloaded(s, ch.id), start, size)


def _episodes_page(ctx: Ctx, ch: Channel, q: Any, start: int, size: int) -> dict[str, Any]:
    total = ctx.s.exec(select(func.count()).select_from(q.subquery())).one()
    rows = ctx.s.exec(q.order_by(Video.season, Video.episode).offset(start).limit(size)).all()
    return container([episode_md(ctx, ch, v) for v in rows], total, start)


@router.get("/library/metadata/{key}/extras")
def extras(key: str, s: Session = Depends(get_session)) -> dict[str, Any]:
    """Trailers and the like: YouTube channels have none."""
    _resolve(s, key)
    return container([])


@router.get("/library/metadata/{key}/images")
def images(
    key: str, request: Request, token: str, s: Session = Depends(get_session)
) -> dict[str, Any]:
    kind, ch, extra = _resolve(s, key)
    ctx = Ctx(request, token, s)
    md = {
        "show": lambda: show_md(ctx, ch),
        "season": lambda: season_md(ctx, ch, extra),
        "episode": lambda: episode_md(ctx, ch, extra),
    }[kind]()
    imgs = md.get("Image", [])
    return {
        "MediaContainer": {
            "offset": 0,
            "totalSize": len(imgs),
            "identifier": IDENTIFIER,
            "size": len(imgs),
            "Image": imgs,
        }
    }


@router.get("/images/c/{channel_id}/{name}.jpg")
def channel_image(channel_id: str, name: str, s: Session = Depends(get_session)) -> FileResponse:
    ch = s.get(Channel, channel_id)
    if ch is None or name not in ("show", "background"):
        raise HTTPException(404, "Not found")
    p = library.channel_dir(ch, settings_svc.load_settings(s)) / f"{name}.jpg"
    if not p.is_file():
        raise HTTPException(404, "Not found")
    return FileResponse(p, media_type="image/jpeg")


@router.get("/images/v/{video_id}.jpg")
def video_image(video_id: str, s: Session = Depends(get_session)) -> FileResponse:
    v = s.get(Video, video_id)
    p = _thumb_path(v) if v else None
    if p is None:
        raise HTTPException(404, "Not found")
    return FileResponse(p, media_type="image/jpeg")
