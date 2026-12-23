from datetime import timedelta

import pytest

from ytarr.db.models import VideoKind
from ytarr.services.errors import ErrorKind, classify, retry_delay, throttle_backoff
from ytarr.services.filters import FilterSettings, InvalidPattern, skip_reason, validate_pattern
from ytarr.services.rss import FeedUnavailable, parse_feed

F = FilterSettings(include_shorts=False, include_lives=False)


def test_filters() -> None:
    assert skip_reason("x", VideoKind.VIDEO, F) is None
    assert skip_reason("x", VideoKind.SHORT, F) == "short"
    assert skip_reason("x", VideoKind.LIVE, F) == "livestream"
    assert skip_reason("x", VideoKind.UPCOMING, F) == "upcoming"
    both = FilterSettings(True, True)
    assert skip_reason("x", VideoKind.SHORT, both) is None
    inc = FilterSettings(False, False, title_include=r"blender\s+today")
    assert skip_reason("Blender Today LIVE", VideoKind.VIDEO, inc) is None
    assert skip_reason("Other", VideoKind.VIDEO, inc) == "title filter"
    exc = FilterSettings(False, False, title_exclude="(?i)#shorts|trailer")
    assert skip_reason("Movie TRAILER", VideoKind.VIDEO, exc) == "title filter"


def test_length_filters() -> None:
    f = FilterSettings(True, True, min_minutes=5, max_minutes=60)
    assert skip_reason("x", VideoKind.VIDEO, f, 120) == "too short"
    assert skip_reason("x", VideoKind.LIVE, f, 4 * 3600) == "too long"
    assert skip_reason("x", VideoKind.VIDEO, f, 600) is None
    assert skip_reason("x", VideoKind.VIDEO, f, None) is None  # length unknown: let it through
    assert skip_reason("x", VideoKind.SHORT, f, 30) is None  # Shorts have their own switch
    off = FilterSettings(True, True, min_minutes=0, max_minutes=0)
    assert skip_reason("x", VideoKind.VIDEO, off, 5) is None


def test_invalid_regex() -> None:
    with pytest.raises(InvalidPattern):
        validate_pattern("(unclosed")


@pytest.mark.parametrize(
    ("msg", "kind"),
    [
        ("ERROR: [youtube] x: Sign in to confirm you\u2019re not a bot", ErrorKind.THROTTLED),
        ("ERROR: [youtube] x: Sign in to confirm you're not a bot", ErrorKind.THROTTLED),
        (
            "ERROR: unable to download video data: HTTP Error 429: Too Many Requests",
            ErrorKind.THROTTLED,
        ),
        (
            "ERROR: [youtube] x: Private video. Sign in if you've been granted access",
            ErrorKind.PERMANENT,
        ),
        (
            "ERROR: [youtube] x: Join this channel to get access to members-only content",
            ErrorKind.MEMBERS_ONLY,
        ),
        ("ERROR: [youtube] x: This video is unavailable", ErrorKind.PERMANENT),
        ("ERROR: [youtube] x: Premieres in 2 hours", ErrorKind.UPCOMING),
        ("OSError: [Errno 28] No space left on device", ErrorKind.DISK),
        ("ERROR: unable to download video data: HTTP Error 403: Forbidden", ErrorKind.TRANSIENT),
    ],
)
def test_classify(msg: str, kind: ErrorKind) -> None:
    assert classify(msg).kind == kind


def test_backoffs() -> None:
    assert retry_delay(1) == timedelta(minutes=5)
    assert retry_delay(2) == timedelta(minutes=20)
    assert retry_delay(10) == timedelta(hours=12)
    assert throttle_backoff(1) == timedelta(hours=1)
    assert throttle_backoff(3) == timedelta(hours=4)
    assert throttle_backoff(20) == timedelta(hours=24)


FEED = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" xmlns:media="http://search.yahoo.com/mrss/" xmlns="http://www.w3.org/2005/Atom">
 <yt:channelId>UCSMOQeBJ2RAnuFungnQOxLg</yt:channelId>
 <title>Blender</title>
 <entry>
  <id>yt:video:pvUy69I_Xuk</id>
  <yt:videoId>pvUy69I_Xuk</yt:videoId>
  <title>What's New in Blender 5.3!</title>
  <link rel="alternate" href="https://www.youtube.com/watch?v=pvUy69I_Xuk"/>
  <published>2026-11-20T16:00:05+00:00</published>
 </entry>
 <entry>
  <yt:videoId>ljj8nhLYt6A</yt:videoId>
  <title>Fundraiser</title>
  <link rel="alternate" href="https://www.youtube.com/shorts/ljj8nhLYt6A"/>
  <published>2026-11-17T12:24:39+00:00</published>
 </entry>
 <entry><yt:videoId>bad id with spaces</yt:videoId></entry>
</feed>"""


def test_parse_feed() -> None:
    entries = parse_feed(FEED, expected_channel_id="UCSMOQeBJ2RAnuFungnQOxLg")
    assert [e.video_id for e in entries] == ["pvUy69I_Xuk", "ljj8nhLYt6A"]
    assert entries[0].published and entries[0].published.year == 2026
    assert [e.is_short for e in entries] == [False, True]


def test_feed_failures() -> None:
    with pytest.raises(FeedUnavailable):
        parse_feed("<html>oops")
    with pytest.raises(FeedUnavailable):
        parse_feed(FEED, expected_channel_id="UCxxxxxxxxxxxxxxxxxxxxxx")
    bomb = '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><feed>&a;</feed>'
    with pytest.raises(FeedUnavailable):
        parse_feed(bomb)
