from ytarr.worker import build_opts

JOB = {"video_id": "abcdefghijk", "out_dir": "/tmp/x"}


def keys(opts: dict) -> list[str]:
    return [p["key"] for p in opts["postprocessors"]]


def test_sponsorblock_off_adds_nothing() -> None:
    assert "ModifyChapters" not in keys(build_opts(JOB))
    assert "ModifyChapters" not in keys(build_opts(JOB | {"sponsorblock": "off"}))


def test_sponsorblock_mark_and_remove_run_before_metadata() -> None:
    cats = ["sponsor"]
    mark = build_opts(JOB | {"sponsorblock": "mark", "sponsorblock_categories": cats})
    assert keys(mark).index("ModifyChapters") < keys(mark).index("FFmpegMetadata")
    assert "remove_sponsor_segments" not in mark["postprocessors"][1]
    cut = build_opts(JOB | {"sponsorblock": "remove", "sponsorblock_categories": cats})
    assert cut["postprocessors"][1]["remove_sponsor_segments"] == cats
    assert keys(cut).index("ModifyChapters") < keys(cut).index("FFmpegMetadata")


def test_sponsorblock_outage_never_fails_the_download() -> None:
    import yt_dlp
    from yt_dlp.utils import PostProcessingError

    from ytarr.worker import add_sponsorblock

    with yt_dlp.YoutubeDL({"quiet": True}) as ydl:
        add_sponsorblock(
            ydl, JOB | {"sponsorblock": "mark", "sponsorblock_categories": ["sponsor"]}
        )
        (pp,) = ydl._pps["after_filter"]

        def down(*_a: object, **_k: object) -> None:
            raise PostProcessingError("Unable to communicate with SponsorBlock API")

        pp._get_sponsor_segments = down
        info = {"extractor_key": "Youtube", "id": "abcdefghijk", "duration": 10}
        assert pp.run(info) == ([], info)
        assert pp.PP_NAME == "SponsorBlock"
