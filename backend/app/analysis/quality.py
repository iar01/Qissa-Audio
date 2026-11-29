"""Quality score from 1 to 10, against the ACX/Audible spec.

It is built in two steps, so the upload can answer at once and the score still agrees with the
retail readiness check in the end:

1. Format, on upload, from the header only (no decoding): MP3, 192 kbps or more, constant
   bitrate, 44.1 kHz. Retailers reject on exactly these properties.

       Bitrate          0 to 4   192+: 4, 160+: 3, 128+: 2, 96+: 1, below: 0
       Sample rate      0 to 3   44.1 kHz: 3, 48 kHz: 2, 32 kHz+: 1, below: 0
       Bitrate mode     0 to 2   CBR: 2, unknown: 1.5, VBR/ABR: 0.5
       Encoding sanity  0 to 1   MPEG-1 Layer III and size matches bitrate x duration within 15%

2. Sound, once the background step has measured the levels (app/analysis/levels.py): each of
   ACX's four sound rules the file breaks (peaks, average loudness, noise floor, room tone)
   takes SOUND_PENALTY points off, and the file no longer meets the retail spec. A file that
   scores 10 has nothing a retailer's audio QA would reject.
"""

import math
from dataclasses import dataclass, field

from app.analysis.levels import Levels
from app.analysis.metadata import AudioMeta

RETAIL_MIN_BITRATE_KBPS = 192
RETAIL_SAMPLE_RATE_HZ = 44_100
SIZE_TOLERANCE = 0.15
SOUND_PENALTY = 2

# ACX's sound rules (the same numbers as app/services/retailers.py, which Spotify follows too).
PEAK_MAX_DB = -3.0
RMS_RANGE_DB = (-23.0, -18.0)
NOISE_FLOOR_MAX_DB = -60.0
HEAD_ROOM_TONE_S = (0.5, 1.0)
TAIL_ROOM_TONE_S = (1.0, 5.0)


@dataclass(frozen=True)
class QualityResult:
    score: int
    meets_retail_spec: bool
    issues: list[str] = field(default_factory=list)


def _bitrate_points(kbps: int) -> float:
    for floor, points in ((192, 4), (160, 3), (128, 2), (96, 1)):
        if kbps >= floor:
            return points
    return 0


def _sample_rate_points(hz: int) -> float:
    if hz == RETAIL_SAMPLE_RATE_HZ:
        return 3
    if hz == 48_000:
        return 2
    return 1 if hz >= 32_000 else 0


def _mode_points(mode: str) -> float:
    # Mutagen reports UNKNOWN for CBR files written without an Info header, so it is
    # treated as "probably CBR" rather than as a failure.
    return {"CBR": 2, "UNKNOWN": 1.5}.get(mode, 0.5)


def _size_matches(meta: AudioMeta) -> bool:
    expected = meta.bitrate_kbps * 1000 / 8 * meta.duration_s
    return expected > 0 and abs(meta.audio_bytes - expected) / expected <= SIZE_TOLERANCE


def score_quality(meta: AudioMeta) -> QualityResult:
    issues: list[str] = []

    if meta.bitrate_kbps < RETAIL_MIN_BITRATE_KBPS:
        issues.append(
            f"Bitrate is {meta.bitrate_kbps} kbps. Retailers require at least {RETAIL_MIN_BITRATE_KBPS} kbps."
        )
    if meta.sample_rate_hz != RETAIL_SAMPLE_RATE_HZ:
        issues.append(f"Sample rate is {meta.sample_rate_hz / 1000:g} kHz. Retailers require 44.1 kHz.")
    if meta.bitrate_mode in ("VBR", "ABR"):
        issues.append(f"Bitrate is variable ({meta.bitrate_mode}). Retailers require constant bitrate (CBR).")

    well_formed = meta.mpeg_version == "1" and meta.layer == 3
    if not well_formed:
        issues.append(f"Encoded as MPEG-{meta.mpeg_version} Layer {meta.layer}. Expected MPEG-1 Layer III.")
    size_ok = _size_matches(meta)
    if not size_ok:
        issues.append(
            "File size does not match its bitrate and length. The file may be truncated or corrupt."
        )

    total = (
        _bitrate_points(meta.bitrate_kbps)
        + _sample_rate_points(meta.sample_rate_hz)
        + _mode_points(meta.bitrate_mode)
        + (1 if well_formed and size_ok else 0)
    )
    score = min(10, max(1, math.floor(total + 0.5)))  # round half up

    meets_spec = (
        meta.bitrate_kbps >= RETAIL_MIN_BITRATE_KBPS
        and meta.sample_rate_hz == RETAIL_SAMPLE_RATE_HZ
        and meta.bitrate_mode in ("CBR", "UNKNOWN")
        and well_formed
    )
    return QualityResult(score=score, meets_retail_spec=meets_spec, issues=issues)


def sound_issues(levels: Levels) -> list[str]:
    """What breaks ACX's sound rules, one line per rule."""
    issues = []
    if levels.peak_db > PEAK_MAX_DB:
        issues.append(f"Peaks reach {levels.peak_db:.1f} dB. Retailers allow {PEAK_MAX_DB:g} dB at most.")
    low, high = RMS_RANGE_DB
    if not low <= levels.rms_db <= high:
        issues.append(f"Average level is {levels.rms_db:.1f} dB. Retailers require {low:g} to {high:g} dB.")
    if levels.noise_floor_db > NOISE_FLOOR_MAX_DB:
        issues.append(
            f"Noise floor is {levels.noise_floor_db:.1f} dB."
            f" Retailers require {NOISE_FLOOR_MAX_DB:g} dB or quieter."
        )
    (head_lo, head_hi), (tail_lo, tail_hi) = HEAD_ROOM_TONE_S, TAIL_ROOM_TONE_S
    if not (head_lo <= levels.head_silence_s <= head_hi and tail_lo <= levels.tail_silence_s <= tail_hi):
        issues.append(
            f"Room tone is {levels.head_silence_s:.1f} s at the start"
            f" and {levels.tail_silence_s:.1f} s at the end."
            f" Retailers require {head_lo:g} to {head_hi:g} s and {tail_lo:g} to {tail_hi:g} s."
        )
    return issues


def with_sound(format_result: QualityResult, levels: Levels) -> QualityResult:
    """The format score with the sound rules counted in."""
    issues = sound_issues(levels)
    return QualityResult(
        score=max(1, format_result.score - SOUND_PENALTY * len(issues)),
        meets_retail_spec=format_result.meets_retail_spec and not issues,
        issues=[*format_result.issues, *issues],
    )
