"""Loudness, peaks, noise floor and room tone of a chapter, measured with one ffmpeg pass.

These are the numbers retailers check before accepting an audiobook (ACX publishes them as its
audio submission requirements): peaks below -3 dB, an average (RMS) level between -23 and
-18 dB, a noise floor of -60 dB or quieter, and a little room tone at the start and end of each
file. ffmpeg's `astats` filter gives the levels and `silencedetect` the quiet stretches, without
loading the audio into memory, so a two-hour chapter costs a few seconds.
"""

import math
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

# A stretch quieter than this counts as room tone / silence.
SILENCE_DB = -50
MIN_SILENCE_SECONDS = 0.2
# The noise floor is the quietest window of this length (ACX measures it in pauses).
FLOOR_WINDOW_SECONDS = 0.25
# Bumped whenever the measurement changes, so stored levels are measured again.
LEVELS_VERSION = 1


class LevelsError(Exception):
    pass


@dataclass(frozen=True)
class Levels:
    peak_db: float
    rms_db: float
    noise_floor_db: float
    head_silence_s: float  # room tone before the first sound
    tail_silence_s: float  # room tone after the last sound


def _number(text: str) -> float:
    value = float(text)
    return -120.0 if math.isinf(value) or math.isnan(value) else max(-120.0, value)


def parse(stderr: str, duration_s: float) -> Levels:
    """Reads the ffmpeg output. Separate from `measure` so it can be tested without ffmpeg."""
    overall = stderr[stderr.rfind("Overall") :] if "Overall" in stderr else stderr

    def stat(name: str) -> float:
        found = re.search(rf"{re.escape(name)}:\s*(-?(?:inf|nan|[\d.]+))", overall)
        if not found:
            raise LevelsError(f"ffmpeg did not report '{name}'.")
        return _number(found.group(1))

    starts = [float(v) for v in re.findall(r"silence_start:\s*(-?[\d.]+)", stderr)]
    ends = [float(v) for v in re.findall(r"silence_end:\s*([\d.]+)", stderr)]
    head = tail = 0.0
    if starts:
        whole_file = starts[0] <= 0.05 and (not ends or ends[0] >= duration_s - 0.05)
        if whole_file:
            head = duration_s  # nothing but silence
        else:
            if starts[0] <= 0.05:
                head = ends[0]
            # The last quiet stretch reaches the end: it has no end of its own, or ffmpeg ends
            # it at the end of the file.
            if len(ends) < len(starts) or ends[-1] >= duration_s - 0.05:
                tail = max(0.0, duration_s - starts[-1])
    return Levels(
        peak_db=round(stat("Peak level dB"), 2),
        rms_db=round(stat("RMS level dB"), 2),
        noise_floor_db=round(stat("RMS trough dB"), 2),
        head_silence_s=round(head, 2),
        tail_silence_s=round(tail, 2),
    )


def measure(path: Path, duration_s: float, ffmpeg: str = "ffmpeg", timeout: float = 600) -> Levels:
    """The file's levels. Blocking: run it in a thread."""
    filters = (
        f"astats=metadata=0:reset=0:length={FLOOR_WINDOW_SECONDS}:measure_perchannel=none,"
        f"silencedetect=n={SILENCE_DB}dB:d={MIN_SILENCE_SECONDS}"
    )
    try:
        result = subprocess.run(
            [ffmpeg, "-hide_banner", "-nostdin", "-i", str(path), "-af", filters, "-f", "null", "-"],
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        raise LevelsError(str(exc)) from exc
    stderr = result.stderr.decode(errors="replace")
    if result.returncode != 0:
        raise LevelsError(stderr.strip()[-200:])
    return parse(stderr, duration_s)
