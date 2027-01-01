"""Per-user channel recommendations.

Signals, strongest first:
- YouTube, with the user's own cookies: their Home feed (YouTube's algorithm), the channels
  they subscribe to, the videos they liked, and their YouTube watch history. Subscriptions are
  kept as their own list (all of them), not mixed into the top recommendations.
- Their public YouTube profile (@handle): channels in their public playlists.
- What they watch in Plex: channels they play most, then channels those channels point to
  (@mentions in video descriptions, and creators in those channels' public playlists).

Candidates already in YTarr, already requested, or dismissed are left out.
"""

from __future__ import annotations

import asyncio
import math
import re
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlmodel import Session, col, select

from ytarr.db.models import (
    Channel,
    ChannelRequest,
    Recommendation,
    User,
    Video,
    VideoStatus,
    utcnow,
)
from ytarr.db.session import session_scope
from ytarr.logs import get_logger
from ytarr.plex import config as plex_config
from ytarr.plex.client import Plex, PlexError
from ytarr.services import crypto, hub, jobs, watching
from ytarr.services import settings as settings_svc
from ytarr.services.youtube_urls import is_channel_id
from ytarr.services.ytdlp import Throttled, YtdlpError, run_op

log = get_logger(__name__)

KEEP = 40  # recommendations kept per user
SUBS_KEEP = 500  # YouTube subscriptions not in YTarr, kept per user
SUBSCRIBED = "You subscribe on YouTube"
HOME = "In your YouTube Home feed"
LIKED = "You liked their videos on YouTube"
WATCHED = "You watched them on YouTube"
ACCOUNT_REASONS = (SUBSCRIBED, HOME, LIKED, WATCHED)  # these need the user's cookies
RESOLVE_MAX = 12  # channel look-ups per refresh (each is a yt-dlp call)
SEEDS = 3  # most-watched channels mined for related channels
HISTORY_DAYS = 180
REFRESH_COOLDOWN = timedelta(minutes=10)
_META_KEY = "channel_meta_cache"
_MENTION = re.compile(r"(?<![\w/@.])@([A-Za-z0-9._-]{3,30})\b")
_lock = asyncio.Lock()


class FeedAuthError(Exception):
    """YouTube didn't treat the user's cookies as signed in."""


@dataclass
class Cand:
    channel_id: str | None = None
    handle: str | None = None
    name: str = ""
    thumb: str | None = None
    score: float = 0.0
    reasons: Counter[str] = field(default_factory=Counter)
    videos: list[dict[str, Any]] = field(default_factory=list)


class Pool:
    """Candidates keyed by channel id, or by @handle until the id is known."""

    def __init__(self) -> None:
        self.by_key: dict[str, Cand] = {}
        # Reasons whose source couldn't be read this time: what they gave before is kept.
        self.unread: set[str] = set()

    def add(
        self,
        *,
        channel_id: str | None,
        handle: str | None,
        name: str | None,
        weight: float,
        reason: str,
        video: dict[str, Any] | None = None,
        thumb: str | None = None,
    ) -> None:
        if channel_id and not is_channel_id(channel_id):
            channel_id = None
        key = channel_id or (handle.lower() if handle else None)
        if not key:
            return
        c = self.by_key.get(key)
        if c is None and channel_id and handle:  # merge an earlier handle-only entry
            c = self.by_key.pop(handle.lower(), None)
            if c:
                self.by_key[key] = c
        if c is None:
            c = self.by_key[key] = Cand()
        c.channel_id = c.channel_id or channel_id
        c.handle = c.handle or handle
        c.name = c.name or (name or "")
        c.thumb = c.thumb or thumb
        c.score += weight
        c.reasons[reason] += 1
        if video and len(c.videos) < 4 and all(v["id"] != video["id"] for v in c.videos):
            c.videos.append(video)

    def attach_video(self, channel_id: str | None, video: dict[str, Any]) -> bool:
        """Add a sample video to a known candidate, without counting it as a signal."""
        c = self.by_key.get(channel_id or "")
        if c is None:
            return False
        if len(c.videos) < 4 and all(v["id"] != video["id"] for v in c.videos):
            c.videos.append(video)
        return True

    def merge_resolved(self, key: str, meta: dict[str, Any]) -> None:
        c = self.by_key.pop(key)
        cid = meta["id"]
        if other := self.by_key.get(cid):
            other.score += c.score
            other.reasons.update(c.reasons)
            other.videos = (other.videos + c.videos)[:4]
            c = other
        c.channel_id, c.name = cid, meta.get("name") or c.name
        c.handle = meta.get("handle") or c.handle
        c.thumb = meta.get("thumb") or c.thumb
        self.by_key[cid] = c


def _video(e: dict[str, Any]) -> dict[str, Any]:
    return {"id": e["id"], "title": e.get("title") or "", "thumb": e.get("thumb")}


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


# ---- sources ----


async def _feed(url: str, limit: int, cookies: str | None = None) -> list[dict[str, Any]]:
    res = await run_op("feed", url=url, limit=limit, timeout=180, user_cookies=cookies)
    return list(res.get("entries") or [])


async def _optional_feed(url: str, limit: int, cookies: str) -> list[dict[str, Any]] | None:
    """A feed that may fail on its own (YouTube changes pages) without spoiling the rest."""
    try:
        return await _feed(url, limit, cookies)
    except Throttled:
        raise
    except YtdlpError as e:
        log.info("youtube feed failed", url=url, error=e.classified.summary)
        return None


async def youtube_account(pool: Pool, cookies: str) -> dict[str, int]:
    """The user's YouTube Home feed, subscriptions, likes and history (needs their cookies)."""
    rec = await _feed(":ytrec", 120, cookies)
    if not rec:
        raise FeedAuthError("YouTube didn't recognise these cookies as signed in")
    counts: Counter[str] = Counter()
    for e in rec:
        if e["kind"] == "video":
            pool.add(
                channel_id=e.get("channel_id"),
                handle=e.get("handle"),
                name=e.get("channel"),
                weight=3,
                reason=HOME,
                video=_video(e),
            )
            counts["home"] += 1

    # Every channel they subscribe to (the "All subscriptions" page).
    subscribed: set[str] = set()
    channels = await _optional_feed("https://www.youtube.com/feed/channels", SUBS_KEEP, cookies)
    for e in channels or []:
        if e["kind"] == "channel" and e["channel_id"] not in subscribed:
            subscribed.add(e["channel_id"])
            pool.add(
                channel_id=e["channel_id"],
                handle=e.get("handle"),
                name=e.get("title") or e.get("channel"),
                weight=5,
                reason=SUBSCRIBED,
                thumb=e.get("thumb"),
            )
    # Their recent uploads: sample videos for those channels, and the subscriptions themselves
    # if the full list couldn't be read.
    uploads = await _optional_feed(":ytsubs", 150, cookies)
    # The uploads feed only has channels that posted lately, so it can't stand in for the full
    # list. An empty list is believed only if there are no uploads either.
    if channels is None or (not channels and uploads != []):
        pool.unread.add(SUBSCRIBED)
    for e in uploads or []:
        if e["kind"] != "video":
            continue
        cid = e.get("channel_id")
        if cid in subscribed:
            pool.attach_video(cid, _video(e))
        elif key := cid or e.get("handle"):
            subscribed.add(key)
            pool.add(
                channel_id=cid,
                handle=e.get("handle"),
                name=e.get("channel"),
                weight=5,
                reason=SUBSCRIBED,
                video=_video(e),
            )
    counts["subs"] = len(subscribed)

    likes = await _optional_feed(":ytfav", 200, cookies)
    if likes is None:
        pool.unread.add(LIKED)
    for e in likes or []:
        if e["kind"] == "video":
            pool.add(
                channel_id=e.get("channel_id"),
                handle=e.get("handle"),
                name=e.get("channel"),
                weight=2.5,
                reason=LIKED,
                video=_video(e),
            )
            counts["likes"] += 1
    history = await _optional_feed(":ythis", 150, cookies)
    if history is None:
        pool.unread.add(WATCHED)
    for e in history or []:
        if e["kind"] == "video":
            pool.add(
                channel_id=e.get("channel_id"),
                handle=e.get("handle"),
                name=e.get("channel"),
                weight=2,
                reason=WATCHED,
                video=_video(e),
            )
            counts["history"] += 1
    return {k: counts[k] for k in ("home", "subs", "likes", "history")}


async def public_playlists(
    pool: Pool, channel: str, owner_name: str, *, weight: float, max_lists: int = 3
) -> None:
    """Channels whose videos appear in a channel's public playlists (``channel``: UC id/@x)."""
    base = (
        f"https://www.youtube.com/channel/{channel}"
        if is_channel_id(channel)
        else f"https://www.youtube.com/{channel}"
    )
    try:
        lists = [e for e in await _feed(f"{base}/playlists", max_lists) if e["kind"] == "playlist"]
    except Throttled:
        raise
    except YtdlpError as e:
        log.info("no public playlists", channel=channel, error=e.classified.summary)
        return
    for pl in lists:
        try:
            entries = await _feed(
                pl.get("url") or f"https://www.youtube.com/playlist?list={pl['id']}", 40
            )
        except Throttled:
            raise
        except YtdlpError:
            continue
        for e in entries:
            if e["kind"] != "video":
                continue
            pool.add(
                channel_id=e.get("channel_id"),
                handle=e.get("handle"),
                name=e.get("channel"),
                weight=weight,
                reason=f"In {owner_name} playlist “{pl.get('title') or 'untitled'}”",
                video=_video(e),
            )


def mentions(pool: Pool, s: Session, channel: Channel) -> None:
    """@handles named in the descriptions of a channel's recent videos (collabs, shout-outs)."""
    own = (channel.handle or "").lstrip("@").lower()
    rows = s.exec(
        select(Video.description)
        .where(Video.channel_id == channel.id)
        .order_by(col(Video.published_at).desc())
        .limit(60)
    ).all()
    seen: Counter[str] = Counter()
    for desc in rows:
        for h in set(_MENTION.findall(desc or "")):
            if h.lower() != own and not h.lower().endswith((".com", ".net", ".org")):
                seen[h] += 1
    for h, n in seen.most_common(15):
        if n >= 2 or len(rows) < 10:  # a one-off mention in a big channel is usually noise
            pool.add(
                channel_id=None,
                handle=f"@{h}",
                name=None,
                weight=1.5 * min(n, 4),
                reason=f"Mentioned by {channel.name}",
            )


async def plex_watch(user: User) -> dict[str, Any] | None:
    """Channel scores from this user's Plex plays (recent plays count more), or None."""
    with session_scope() as s:
        cfg = plex_config.load(s)
    if not (cfg.configured and (user.plex_id or user.plex_owner)):
        return None
    account = 1 if user.plex_owner else int(user.plex_id or 0)
    since = int(time.time()) - HISTORY_DAYS * 86400
    keys: list[tuple[str, int]] = []
    async with Plex(cfg) as plex:
        async for h in plex.history(cfg.section_id or "", account, since):
            if h.get("ratingKey"):
                keys.append((str(h["ratingKey"]), int(h.get("viewedAt") or 0)))
    with session_scope() as s:
        by_key = {
            v.plex_rating_key: v
            for v in s.exec(select(Video).where(col(Video.plex_rating_key).is_not(None))).all()
        }
    now = time.time()
    channels: dict[str, float] = defaultdict(float)
    watched: list[str] = []
    for key, viewed in keys:
        v = by_key.get(key)
        if v is None:
            continue
        channels[v.channel_id] += 0.5 ** ((now - viewed) / (30 * 86400))  # 30-day half-life
        if v.id not in watched:
            watched.append(v.id)
    top = dict(sorted(channels.items(), key=lambda kv: -kv[1])[:50])
    return {"channels": {k: round(v, 3) for k, v in top.items()}, "watched": watched[:1000]}


# ---- channel details (cached across users) ----


def _meta_cache(s: Session) -> dict[str, Any]:
    return settings_svc.get_value(s, _META_KEY, {}) or {}


async def _lookup(ref: str) -> dict[str, Any] | None:
    try:
        meta = await run_op("channel_info", url=ref, is_video=False, timeout=120)
    except Throttled:
        raise
    except YtdlpError as e:
        log.info("channel look-up failed", ref=ref, error=e.classified.summary)
        return None
    if not meta.get("id") or not is_channel_id(meta["id"]):
        return None
    return {
        "id": meta["id"],
        "name": meta.get("name") or "",
        "handle": meta.get("handle"),
        "thumb": meta.get("avatar_url"),
    }


async def resolve(pool: Pool, cache: dict[str, Any], excluded: set[str]) -> None:
    """Fill in ids and avatars for the top candidates, using the cache before yt-dlp."""
    budget = RESOLVE_MAX
    ranked = [kv for kv in pool.by_key.items() if kv[1].channel_id not in excluded]
    # Discoveries first: subscriptions usually arrive complete, and there can be hundreds.
    ranked.sort(key=lambda kv: (SUBSCRIBED in kv[1].reasons, -kv[1].score))
    for key, c in ranked[: KEEP * 2 + SUBS_KEEP]:
        if key not in pool.by_key:
            continue  # merged away
        ref = c.channel_id or (c.handle or "").lower()
        meta = cache.get(ref)
        complete = bool(c.channel_id and c.name and c.thumb)  # nothing a look-up would add
        if meta is None and budget > 0 and not complete:
            budget -= 1
            url = (
                f"https://www.youtube.com/channel/{c.channel_id}"
                if c.channel_id
                else f"https://www.youtube.com/{c.handle}"
            )
            meta = await _lookup(url)
            if meta:
                meta["at"] = utcnow().isoformat()
                cache[meta["id"]] = meta
                if meta.get("handle"):
                    cache[meta["handle"].lower()] = meta
                if not c.channel_id and c.handle:
                    cache[c.handle.lower()] = meta
        if meta:
            pool.merge_resolved(key, meta)


# ---- refresh ----


def _excluded(s: Session, user_id: int) -> set[str]:
    have = set(s.exec(select(Channel.id)).all())
    asked = set(s.exec(select(ChannelRequest.channel_id).where(ChannelRequest.user_id == user_id)))
    dismissed = set(
        s.exec(
            select(Recommendation.channel_id).where(
                Recommendation.user_id == user_id, col(Recommendation.dismissed).is_(True)
            )
        ).all()
    )
    user = s.get(User, user_id)
    own = {user.yt_channel_id} if user and user.yt_channel_id else set()
    return have | asked | dismissed | own


def _reason_text(reasons: Counter[str]) -> list[str]:
    out = [SUBSCRIBED] if SUBSCRIBED in reasons else []  # always shown: it decides the list
    for r, n in reasons.most_common():
        if len(out) == 4:
            break
        if r == SUBSCRIBED:
            continue
        if r in (HOME, WATCHED, LIKED) and n > 1:
            out.append(f"{r} ({_plural(n, 'video')})")
        else:
            out.append(r)
    return out


def _score(c: Cand) -> float:
    # Several different reasons beat one loud one.
    return round(c.score * (1 + 0.25 * (len(c.reasons) - 1)), 2)


def save(user_id: int, pool: Pool) -> int:
    with session_scope() as s:
        excluded = _excluded(s, user_id)
        cands = [
            c
            for c in pool.by_key.values()
            if c.channel_id and c.channel_id not in excluded and c.name
        ]
        cands.sort(key=lambda c: -_score(c))
        # Discoveries compete for the top spots; subscriptions are all kept, as their own list.
        subs = [c for c in cands if SUBSCRIBED in c.reasons][:SUBS_KEEP]
        others = [c for c in cands if SUBSCRIBED not in c.reasons][:KEEP]
        keep = {c.channel_id: c for c in others + subs}
        existing = {
            r.channel_id: r
            for r in s.exec(select(Recommendation).where(Recommendation.user_id == user_id)).all()
        }
        # What an unreadable source said last time still stands: {channel id: its reasons}.
        unread = tuple(pool.unread)
        stale = {
            cid: old
            for cid, r in existing.items()
            if cid not in excluded and (old := [x for x in r.reasons if x.startswith(unread)])
        }
        for cid, r in existing.items():
            if not r.dismissed and cid not in keep and cid not in stale:
                s.delete(r)
        now = utcnow()
        for cid, c in keep.items():
            r = existing.get(cid) or Recommendation(user_id=user_id, channel_id=cid)
            r.name, r.handle = c.name, c.handle
            r.thumb_url = c.thumb or r.thumb_url
            score, reasons, videos = _score(c), _reason_text(c.reasons), c.videos
            if old := stale.get(cid):
                score = max(score, r.score)
                reasons = [*old, *(x for x in reasons if x not in old)][:4]
                videos = videos or r.videos
            r.score, r.reasons, r.videos = score, reasons, videos
            r.refreshed_at = now
            s.add(r)
        return len(keep.keys() | stale.keys())


async def refresh_user(user_id: int) -> str:
    """Rebuild one user's recommendations. Returns a one-line summary."""
    with session_scope() as s:
        user = s.get(User, user_id)
        if user is None:
            return "user gone"
        cookies = crypto.decrypt(user.yt_cookies_enc) if user.yt_cookies_enc else None
        cache = _meta_cache(s)
    pool = Pool()
    notes: list[str] = []

    if cookies:
        try:
            got = await youtube_account(pool, cookies)
            notes.append(
                f"YouTube: {got['home']} home, {got['subs']} subs, {got['likes']} liked,"
                f" {got['history']} watched"
            )
            _set_feed_state(user_id, None)
        except Throttled:
            raise
        except FeedAuthError as e:
            pool.unread.update(ACCOUNT_REASONS)
            _set_feed_state(
                user_id, f"{e}. Sign in to YouTube again with the extension, or upload new cookies."
            )
            notes.append("YouTube cookies expired")
        except YtdlpError as e:
            pool.unread.update(ACCOUNT_REASONS)
            _set_feed_state(user_id, e.classified.summary)
            notes.append("YouTube feed failed")
    elif user.yt_cookies_enc:
        pool.unread.update(ACCOUNT_REASONS)
        _set_feed_state(
            user_id, "Saved cookies can't be read (the secret key changed). Upload again."
        )

    if user.yt_handle or user.yt_channel_id:
        await public_playlists(
            pool, user.yt_channel_id or user.yt_handle or "", "your", weight=2, max_lists=4
        )

    watch: dict[str, Any] | None = None
    try:
        watch = await plex_watch(user)
    except PlexError as e:
        notes.append(f"Plex history failed: {e}")
    if watch is not None:
        with session_scope() as s:
            u = s.get(User, user_id)
            if u:
                u.plex_watch = watch
                s.add(u)
        notes.append(f"Plex: {len(watch['watched'])} videos watched")

    # Channels this user likes most, from Plex and YouTube, that YTarr already has.
    with session_scope() as s:
        have = {c.id: c for c in s.exec(select(Channel)).all()}
    affinity: Counter[str] = Counter()
    for cid, v in ((watch or {}).get("channels") or {}).items():
        affinity[cid] += v
    for c in pool.by_key.values():
        if c.channel_id in have:
            affinity[c.channel_id] += c.reasons[WATCHED] * 0.5
    seeds = [have[cid] for cid, _ in affinity.most_common() if cid in have][:SEEDS]
    with session_scope() as s:
        for ch in seeds:
            mentions(pool, s, ch)
    for ch in seeds:
        await public_playlists(pool, ch.id, f"{ch.name}’s", weight=1, max_lists=2)

    with session_scope() as s:
        excluded = _excluded(s, user_id)
    await resolve(pool, cache, excluded)
    with session_scope() as s:
        settings_svc.set_value(s, _META_KEY, _trim_cache(cache))
    kept = save(user_id, pool)
    with session_scope() as s:
        u = s.get(User, user_id)
        if u:
            u.recs_refreshed_at = utcnow()
            s.add(u)
    hub.publish({"type": "recommendations", "user_id": user_id})
    return f"{kept} channels" + (f" ({'; '.join(notes)})" if notes else "")


def _trim_cache(cache: dict[str, Any], keep: int = 3000) -> dict[str, Any]:
    if len(cache) <= keep:
        return cache
    items = sorted(cache.items(), key=lambda kv: kv[1].get("at") or "", reverse=True)
    return dict(items[:keep])


def _set_feed_state(user_id: int, error: str | None) -> None:
    with session_scope() as s:
        u = s.get(User, user_id)
        if u is None:
            return
        u.yt_feed_error = error
        if error is None:
            u.yt_feed_ok_at = utcnow()
        s.add(u)


_started: dict[int, datetime] = {}  # last refresh start per user, so failures count too


def can_refresh(user: User) -> datetime | None:
    """None if a manual refresh is allowed now, else when it will be."""
    times = [t for t in (user.recs_refreshed_at, _started.get(user.id or 0)) if t]
    last = max(times) if times else None
    if last and utcnow() - last < REFRESH_COOLDOWN:
        return last + REFRESH_COOLDOWN
    return None


refreshing: set[int] = set()


async def refresh_one(user_id: int) -> str:
    refreshing.add(user_id)
    _started[user_id] = utcnow()
    hub.publish({"type": "recommendations", "user_id": user_id})
    try:
        async with _lock:  # one refresh at a time: they share yt-dlp's rate limits
            return await refresh_user(user_id)
    except Exception:
        log.exception("recommendation refresh failed", user_id=user_id)
        raise
    finally:
        refreshing.discard(user_id)
        hub.publish({"type": "recommendations", "user_id": user_id})


async def scheduled_refresh() -> None:
    with session_scope() as s:
        # Not people invited who haven't signed in yet: there's nothing to go on.
        ids = [
            u
            for u in s.exec(select(User.id).where(col(User.last_login_at).is_not(None))).all()
            if u is not None
        ]
    with jobs.track("recommendations") as run:
        done = 0
        for uid in ids:
            try:
                await refresh_one(uid)
                done += 1
            except Throttled:
                run.summary = f"stopped by YouTube rate limit after {done} users"
                return
        run.summary = f"refreshed {_plural(done, 'user')}"


# ---- "Up next": what to watch from what's already downloaded ----


def up_next(s: Session, user: User, limit: int = 12) -> list[dict[str, Any]]:
    """Newest unwatched downloads from the channels this user watches most in Plex."""
    channels: dict[str, float] = (user.plex_watch or {}).get("channels") or {}
    if not channels:
        return []
    watched = set((user.plex_watch or {}).get("watched") or [])
    cutoff = utcnow() - timedelta(days=120)
    rows = s.exec(
        select(Video, Channel)
        .join(Channel, col(Channel.id) == col(Video.channel_id))
        .where(
            col(Video.channel_id).in_(list(channels)),
            Video.status == VideoStatus.DOWNLOADED,
            watching.TRACKED,
            col(Video.published_at) >= cutoff,
        )
        .order_by(col(Video.published_at).desc())
        .limit(400)
    ).all()
    scored = []
    for v, ch in rows:
        if v.id in watched or (user.plex_owner and v.plex_views):
            continue
        published = v.published_at or cutoff
        age_days = max((utcnow() - published.astimezone(UTC)).days, 0)
        score = channels[v.channel_id] * math.exp(-age_days / 30)
        scored.append((score, v, ch))
    scored.sort(key=lambda t: -t[0])
    return [
        {
            "id": v.id,
            "title": v.title,
            "channel_id": ch.id,
            "channel_name": ch.name,
            "published_at": v.published_at,
            "duration": v.duration,
        }
        for _, v, ch in scored[:limit]
    ]
