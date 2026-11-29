"""Finding the same, changed, added and removed parts of two fingerprints.

Random 32-bit codes stand in for audio: unrelated recordings look random to each other, and a
re-encode flips a few bits of each code. About 8 codes make a second.
"""

import random

import pytest

from app.analysis.alignment import SECONDS_PER_CODE, compare
from app.analysis.fingerprint import to_signed


def codes(seed: int, length: int) -> list[int]:
    rng = random.Random(seed)
    return [to_signed(rng.getrandbits(32)) for _ in range(length)]


def flip_bits(values: list[int], per_code: int, seed: int = 0) -> list[int]:
    """Simulates re-encoding: a few bits of each code change."""
    rng = random.Random(seed)
    return [to_signed(v ^ sum(1 << b for b in rng.sample(range(32), per_code))) for v in values]


def kinds(result) -> list[str]:
    return [s.kind for s in result.segments]


def seconds(code_count: int) -> float:
    return code_count * SECONDS_PER_CODE


OLD = codes(1, 800)  # about 99 seconds
OTHER = codes(2, 800)


def test_identical_recordings_match_completely() -> None:
    result = compare(OLD, OLD)
    assert result.match_ratio == 1.0
    assert kinds(result) == ["same"]


def test_re_encoded_copy_still_matches_completely() -> None:
    result = compare(OLD, flip_bits(OLD, per_code=3))
    assert result.match_ratio >= 0.95
    assert result.differences == []


def test_unrelated_recordings_share_nothing() -> None:
    result = compare(OLD, OTHER)
    assert result.match_ratio == 0.0
    assert result.segments == []


def test_audio_added_in_the_middle_is_found_where_it_was_inserted() -> None:
    new = OLD[:400] + OTHER[:160] + OLD[400:]  # 20 seconds added after 50 seconds
    result = compare(OLD, new)

    assert kinds(result) == ["same", "added", "same"]
    added = result.segments[1]
    assert added.old_start == added.old_end == pytest.approx(seconds(400), abs=1)
    assert added.new_end - added.new_start == pytest.approx(seconds(160), abs=1)
    assert result.old_coverage == pytest.approx(1.0, abs=0.01)
    assert result.match_ratio == pytest.approx(2 * 800 / (800 + 960), abs=0.02)


def test_a_cut_in_the_middle_is_reported_as_removed() -> None:
    new = OLD[:300] + OLD[340:]  # 5 seconds cut
    result = compare(OLD, new)

    assert kinds(result) == ["same", "removed", "same"]
    removed = result.segments[1]
    assert removed.old_end - removed.old_start == pytest.approx(seconds(40), abs=1)
    assert removed.new_start == removed.new_end


def test_a_replaced_word_is_found() -> None:
    new = OLD[:500] + OTHER[:8] + OLD[508:]  # one second re-recorded
    result = compare(OLD, new)

    assert kinds(result) == ["same", "changed", "same"]
    changed = result.segments[1]
    assert changed.old_start == pytest.approx(seconds(500), abs=1)
    assert result.match_ratio > 0.98


def test_edits_at_both_ends() -> None:
    new = OLD[40:] + OTHER[:80]  # 5 seconds trimmed from the start, 10 added at the end
    result = compare(OLD, new)

    assert kinds(result) == ["removed", "same", "added"]
    assert result.segments[0].old_start == 0
    assert result.segments[-1].new_end == pytest.approx(seconds(840), abs=0.5)


def test_several_edits_anywhere() -> None:
    new = OLD[:100] + OTHER[:24] + OLD[124:400] + OLD[480:700] + OTHER[100:300] + OLD[700:]
    result = compare(OLD, new)

    assert kinds(result) == ["same", "changed", "same", "removed", "same", "added", "same"]


def test_half_rewritten_chapter_scores_about_half() -> None:
    new = OLD[:400] + OTHER[:400]
    result = compare(OLD, new)

    assert result.match_ratio == pytest.approx(0.5, abs=0.02)
    assert kinds(result) == ["same", "changed"]


def test_real_lengths_are_used_for_times() -> None:
    result = compare(OLD, OLD[:400] + OTHER[:160] + OLD[400:], old_seconds=600.0, new_seconds=720.0)
    assert result.old_seconds == 600.0
    assert result.segments[-1].new_end == 720.0


def test_empty_fingerprint_matches_nothing() -> None:
    assert compare([], OLD).match_ratio == 0.0
    assert compare(OLD, []).segments == []
