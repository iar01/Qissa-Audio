from dataclasses import replace

import pytest

from app.analysis.levels import Levels
from app.analysis.metadata import AudioMeta
from app.analysis.quality import score_quality, sound_issues, with_sound


def meta(**overrides) -> AudioMeta:
    """A 30-minute chapter that meets the retail spec, with consistent size."""
    base = AudioMeta(
        duration_s=1800.0,
        bitrate_kbps=192,
        bitrate_mode="CBR",
        sample_rate_hz=44_100,
        channels=1,
        mpeg_version="1",
        layer=3,
        size_bytes=43_200_000,
        audio_bytes=43_200_000,
        encoder="LAME",
    )
    return replace(base, **overrides)


def test_retail_spec_file_scores_ten_with_no_issues() -> None:
    result = score_quality(meta())

    assert result.score == 10
    assert result.meets_retail_spec is True
    assert result.issues == []


@pytest.mark.parametrize(
    ("kbps", "expected"),
    [(320, 10), (192, 10), (160, 9), (128, 8), (96, 7), (64, 6)],
)
def test_bitrate_bands(kbps: int, expected: int) -> None:
    size = int(kbps * 1000 / 8 * 1800)
    assert score_quality(meta(bitrate_kbps=kbps, size_bytes=size, audio_bytes=size)).score == expected


def test_low_bitrate_fails_retail_spec_with_a_clear_issue() -> None:
    size = int(128 * 1000 / 8 * 1800)
    result = score_quality(meta(bitrate_kbps=128, size_bytes=size, audio_bytes=size))

    assert result.meets_retail_spec is False
    assert result.issues == ["Bitrate is 128 kbps. Retailers require at least 192 kbps."]


def test_48khz_loses_a_point_and_fails_spec() -> None:
    result = score_quality(meta(sample_rate_hz=48_000))

    assert result.score == 9
    assert result.meets_retail_spec is False
    assert "48 kHz" in result.issues[0]


def test_vbr_is_flagged_because_retailers_require_cbr() -> None:
    result = score_quality(meta(bitrate_mode="VBR"))

    assert result.score == 9  # 4 + 3 + 0.5 + 1 = 8.5, rounded half up
    assert result.meets_retail_spec is False
    assert any("constant bitrate" in issue for issue in result.issues)


def test_unknown_mode_is_treated_as_probably_cbr() -> None:
    result = score_quality(meta(bitrate_mode="UNKNOWN"))

    assert result.meets_retail_spec is True
    assert result.issues == []


def test_truncated_file_is_caught_by_size_mismatch() -> None:
    result = score_quality(meta(size_bytes=10_000_000, audio_bytes=10_000_000))

    assert result.score == 9
    assert any("truncated" in issue for issue in result.issues)


def test_cover_art_in_id3_tag_does_not_count_as_size_mismatch() -> None:
    result = score_quality(meta(size_bytes=43_200_000 + 5_000_000))  # audio_bytes unchanged

    assert result.issues == []


def test_score_never_drops_below_one() -> None:
    result = score_quality(
        meta(bitrate_kbps=8, sample_rate_hz=8_000, bitrate_mode="VBR", mpeg_version="2.5", layer=3)
    )

    assert result.score == 1


# Sound levels, counted in once the background step has measured them.

GOOD_SOUND = Levels(peak_db=-4.7, rms_db=-20.0, noise_floor_db=-78.0, head_silence_s=0.7, tail_silence_s=2.4)


def test_sound_within_acx_rules_keeps_the_score() -> None:
    result = with_sound(score_quality(meta()), GOOD_SOUND)

    assert result.score == 10
    assert result.meets_retail_spec is True
    assert result.issues == []


def test_each_broken_sound_rule_costs_two_points_and_the_retail_spec() -> None:
    loud_no_room_tone = replace(GOOD_SOUND, peak_db=-0.5, head_silence_s=0.0)

    result = with_sound(score_quality(meta()), loud_no_room_tone)

    assert result.score == 6
    assert result.meets_retail_spec is False
    assert len(result.issues) == 2
    assert "Peaks reach -0.5 dB" in result.issues[0]
    assert "Room tone is 0.0 s at the start" in result.issues[1]


def test_sound_never_takes_the_score_below_one() -> None:
    bad = Levels(peak_db=0.0, rms_db=-10.0, noise_floor_db=-20.0, head_silence_s=0.0, tail_silence_s=0.0)

    result = with_sound(score_quality(meta(bitrate_kbps=64, sample_rate_hz=22_050)), bad)

    assert result.score == 1
    assert len(sound_issues(bad)) == 4
