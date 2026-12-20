import pytest

from ytarr.services.youtube_urls import (
    ChannelRef,
    InvalidChannelInput,
    parse_channel_input,
    tab_playlist_id,
)

CID = "UCSMOQeBJ2RAnuFungnQOxLg"
VID = "pvUy69I_Xuk"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (CID, ChannelRef("channel_id", CID)),
        ("@BlenderOfficial", ChannelRef("handle", "@BlenderOfficial")),
        ("https://www.youtube.com/@BlenderOfficial", ChannelRef("handle", "@BlenderOfficial")),
        (
            "https://www.youtube.com/@BlenderOfficial/videos",
            ChannelRef("handle", "@BlenderOfficial"),
        ),
        ("youtube.com/@BlenderOfficial", ChannelRef("handle", "@BlenderOfficial")),
        ("https://m.youtube.com/channel/" + CID, ChannelRef("channel_id", CID)),
        (f"https://www.youtube.com/channel/{CID}/shorts", ChannelRef("channel_id", CID)),
        (
            "https://www.youtube.com/c/BlenderFoundation",
            ChannelRef("legacy", "c/BlenderFoundation"),
        ),
        (
            "https://www.youtube.com/user/BlenderFoundation",
            ChannelRef("legacy", "user/BlenderFoundation"),
        ),
        (f"https://www.youtube.com/watch?v={VID}&t=10s", ChannelRef("video", VID)),
        (f"https://youtu.be/{VID}?si=abc", ChannelRef("video", VID)),
        (f"https://www.youtube.com/shorts/{VID}", ChannelRef("video", VID)),
        (f"https://www.youtube.com/live/{VID}", ChannelRef("video", VID)),
        ("  @Handle.With-Dots_1  ", ChannelRef("handle", "@Handle.With-Dots_1")),
    ],
)
def test_parse(raw: str, expected: ChannelRef) -> None:
    assert parse_channel_input(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "https://evil.example.com/@BlenderOfficial",
        "https://www.youtube.com.evil.com/@x",
        "file:///etc/passwd",
        "https://www.youtube.com/",
        "https://www.youtube.com/watch?v=short",
        "https://youtu.be/",
        "just some words",
    ],
)
def test_rejects(raw: str) -> None:
    with pytest.raises(InvalidChannelInput):
        parse_channel_input(raw)


def test_ytdlp_urls() -> None:
    assert ChannelRef("handle", "@x").ytdlp_url == "https://www.youtube.com/@x"
    assert ChannelRef("video", VID).ytdlp_url.endswith(VID)


def test_tab_playlists() -> None:
    assert tab_playlist_id(CID, "videos") == "UULF" + CID[2:]
    assert tab_playlist_id(CID, "shorts") == "UUSH" + CID[2:]
