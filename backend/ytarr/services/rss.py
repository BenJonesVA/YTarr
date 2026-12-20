"""Cheap new-upload detection via YouTube's per-channel Atom feed (about the last 15 uploads).

The feed is down or truncated a good share of the time; a failure is "no information", never an
error worth alerting on. Rows are created by tab listings, which also tell shorts and lives apart.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import httpx
from defusedxml import ElementTree

from ytarr.services.youtube_urls import is_video_id

FEED_URL = "https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
# XML namespace identifiers, not URLs that get fetched; the spec fixes them as http://.
_NS = {
    "atom": "http://www.w3.org/2005/Atom",  # NOSONAR
    "yt": "http://www.youtube.com/xml/schemas/2015",  # NOSONAR
    "media": "http://search.yahoo.com/mrss/",  # NOSONAR
}


@dataclass(frozen=True)
class FeedEntry:
    video_id: str
    title: str
    published: datetime | None
    is_short: bool


class FeedUnavailable(Exception):
    pass


def parse_feed(xml: bytes | str, expected_channel_id: str | None = None) -> list[FeedEntry]:
    try:
        root = ElementTree.fromstring(xml)
    except Exception as e:  # defusedxml raises several types
        raise FeedUnavailable(f"unparseable feed: {e}") from e
    if expected_channel_id:
        cid = root.findtext("yt:channelId", namespaces=_NS)
        if cid and cid != expected_channel_id and "UC" + cid != expected_channel_id:
            raise FeedUnavailable("feed is for a different channel")
    out: list[FeedEntry] = []
    for e in root.findall("atom:entry", _NS):
        vid = e.findtext("yt:videoId", namespaces=_NS) or ""
        if not is_video_id(vid):
            continue
        pub = e.findtext("atom:published", namespaces=_NS)
        link = e.find("atom:link", _NS)
        href = link.get("href", "") if link is not None else ""
        out.append(
            FeedEntry(
                video_id=vid,
                title=e.findtext("atom:title", default="", namespaces=_NS),
                published=datetime.fromisoformat(pub) if pub else None,
                is_short="/shorts/" in href,
            )
        )
    return out


async def fetch_feed(client: httpx.AsyncClient, channel_id: str) -> list[FeedEntry]:
    try:
        r = await client.get(FEED_URL.format(channel_id=channel_id), timeout=20)
    except httpx.HTTPError as e:
        raise FeedUnavailable(str(e)) from e
    if r.status_code != 200:
        raise FeedUnavailable(f"HTTP {r.status_code}")
    return parse_feed(r.content, expected_channel_id=channel_id)
