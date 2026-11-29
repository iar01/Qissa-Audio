from pathlib import Path

import pytest

from app.analysis.encode import EncodeSpec, ffmpeg_args


def test_one_segment_is_encoded_to_the_retail_spec() -> None:
    args = ffmpeg_args("ffmpeg", [Path("a.webm")], Path("out.mp3"), EncodeSpec(), "Chapter 1")

    assert args[args.index("-c:a") + 1] == "libmp3lame"
    assert args[args.index("-b:a") + 1] == "192k"
    assert args[args.index("-ar") + 1] == "44100"
    assert args[args.index("-ac") + 1] == "1"
    assert "-filter_complex" not in args
    assert "title=Chapter 1" in args
    assert args[-1] == "out.mp3"


def test_segments_are_joined_in_order() -> None:
    inputs = [Path("s0.webm"), Path("s1.webm"), Path("s2.mp4")]
    args = ffmpeg_args("ffmpeg", inputs, Path("out.mp3"), EncodeSpec(channels=2), None)

    assert [args[i + 1] for i, a in enumerate(args) if a == "-i"] == ["s0.webm", "s1.webm", "s2.mp4"]
    assert args[args.index("-filter_complex") + 1] == "[0:a][1:a][2:a]concat=n=3:v=0:a=1[out]"
    assert args[args.index("-ac") + 1] == "2"


def test_nothing_to_encode_is_an_error() -> None:
    with pytest.raises(ValueError):
        ffmpeg_args("ffmpeg", [], Path("out.mp3"), EncodeSpec(), None)


def test_an_addition_crossfades_into_the_chapter() -> None:
    one = ffmpeg_args("ffmpeg", [Path("ch.mp3"), Path("s0.webm")], Path("out.mp3"), EncodeSpec(), None, 0.05)
    assert one[one.index("-filter_complex") + 1] == "[0:a][1:a]acrossfade=d=0.05:c1=tri:c2=tri[out]"

    inputs = [Path("ch.mp3"), Path("s0.webm"), Path("s1.webm")]
    two = ffmpeg_args("ffmpeg", inputs, Path("out.mp3"), EncodeSpec(), None, 0.05)
    assert two[two.index("-filter_complex") + 1] == (
        "[1:a][2:a]concat=n=2:v=0:a=1[new];[0:a][new]acrossfade=d=0.05:c1=tri:c2=tri[out]"
    )
