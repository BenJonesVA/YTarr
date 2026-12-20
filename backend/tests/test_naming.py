from datetime import UTC, datetime

import pytest

from ytarr.services import naming

D = datetime(2026, 3, 7, 15, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Hello: World?", "Hello - World"),
        ('a/b\\c|d*e"f<g>', "a-b-c-de'f(g)"),
        ("  trailing dots...  ", "trailing dots"),
        ("CON", "_CON"),
        ("nul.txt", "_nul.txt"),
        (".hidden", "_hidden"),
        ("tab\there\nnewline", "tabherenewline"),
        ("", "Untitled"),
        ("???", "Untitled"),
        ("Café ☕ 日本語", "Café ☕ 日本語"),
    ],
)
def test_sanitize(raw: str, expected: str) -> None:
    assert naming.sanitize(raw) == expected


def test_truncate_bytes_never_splits_characters() -> None:
    s = "日本語" * 50
    out = naming.truncate_bytes(s, 100)
    assert len(out.encode()) <= 100
    out.encode().decode()  # still valid UTF-8


def test_episode_number_and_basename() -> None:
    assert naming.episode_number(D, 1) == 30701
    name = naming.episode_basename("Blender", D, 2, "What's New: 5.3?", "pvUy69I_Xuk")
    assert name == "Blender - s2026e030702 - What's New - 5.3 [pvUy69I_Xuk]"


def test_episode_sequence_bounds() -> None:
    with pytest.raises(ValueError):
        naming.episode_number(D, 0)
    with pytest.raises(ValueError):
        naming.episode_number(D, 100)


def test_long_title_keeps_id_suffix() -> None:
    name = naming.episode_basename("Chan", D, 1, "x" * 1000, "abcdefghijk")
    assert name.endswith(" [abcdefghijk]")
    assert len(name.encode()) <= naming.MAX_COMPONENT_BYTES


def test_long_channel_name_keeps_id_suffix() -> None:
    name = naming.episode_basename("C" * 400, D, 1, "Title", "abcdefghijk")
    assert name.endswith(" [abcdefghijk]")
    assert len(name.encode()) <= naming.MAX_COMPONENT_BYTES


def test_channel_folder() -> None:
    cid = "UCSMOQeBJ2RAnuFungnQOxLg"
    assert naming.channel_folder("Blender: Official", cid) == f"Blender - Official [youtube-{cid}]"
    long = naming.channel_folder("x" * 500, cid)
    assert long.endswith(f"[youtube-{cid}]") and len(long.encode()) <= naming.MAX_COMPONENT_BYTES


def test_video_id_from_filename() -> None:
    assert naming.video_id_from_filename("A - s2026e030701 - T [pvUy69I_Xuk].mp4") == "pvUy69I_Xuk"
    assert naming.video_id_from_filename("A [pvUy69I_Xuk].en.srt") == "pvUy69I_Xuk"
    assert naming.video_id_from_filename("Title [short].mp4") is None
