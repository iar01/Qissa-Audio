"""Finding the same chapter read twice: a re-recorded take.

Chromaprint (app/analysis/alignment.py) recognises the same *recording*, even edited. It cannot
recognise a second *reading* of the same text: different room noise, a higher or lower voice,
a faster or slower pace all change the sound completely. This module compares what was said,
in a way that ignores those differences:

1. Decode to 16 kHz mono.
2. Remove steady background noise (spectral gating): the quietest level of each frequency is
   taken as the noise and subtracted, so a fan or hum leaves little behind.
3. Keep only speech: frames well above that noise floor. Pauses of any length drop out, so a
   take with longer pauses still lines up.
4. Describe each 10 ms of speech by its MFCCs: the shape of the mouth, not the pitch of the
   voice, so a higher or lower delivery gives similar numbers. The first coefficient
   (loudness) is dropped, and each coefficient is normalised over the file (CMVN), which
   removes the colouring of a microphone or a room.
5. Average into 100 ms steps and compare two files with dynamic time warping (DTW), which lets
   one reading run faster or slower than the other and still line up sound for sound.

Two different chapters read by the same voice also look alike on average, so the raw DTW cost
is compared with a baseline: the cost of aligning the same files with one of them played
backwards, which has the same voice and room but no matching content. A real re-take costs far
less than its baseline; two different texts cost about the same. See `compare`.

Everything here is plain numpy, with no model to download and no network.

Experimental. The evidence for RETAKE_THRESHOLD is thin, so a match only opens a review for a
person to listen to; nothing is decided or removed on the score alone. What it rests on:
- Real speech: 3 same-text pairs from one narrator, on one laptop microphone, in English
  (0.26 to 0.57), against different texts by the same voice (0.01 at most).
- Synthetic speech (scripts/calibrate_takes.py): noise, pitch and pace changes, 0.37 to 0.85.
Not measured: other narrators, two narrators reading the same text, other languages, studio
against home recordings, and chapters that share long passages (series recaps, front matter).
A pitch shift that moves the formants is missed. Before relying on it, score a few dozen real
re-takes and different chapters per narrator (scripts/explain_takes.py prints every pair of a
book) and set the threshold from those; TAKE_MATCHING=0 turns it off.
"""

import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np

SAMPLE_RATE = 16_000
FRAME = 400  # 25 ms
HOP = 160  # 10 ms
N_FFT = 512
N_MELS = 40
N_COEFFS = 13  # MFCC 1..13; MFCC 0 (loudness) is dropped
POOL = 10  # frames per feature step: 100 ms
STEPS_PER_SECOND = SAMPLE_RATE / HOP / POOL
# Bumped whenever the features change, so stored ones are recomputed.
FEATURE_VERSION = 1

# Fewer speech steps than this (3 seconds) is too little to compare.
MIN_STEPS = 30
# Two takes of one chapter rarely differ in speech time by more than this factor.
MAX_PACE_RATIO = 1.6


class DecodeError(Exception):
    pass


@dataclass(frozen=True)
class VoiceFeatures:
    """One file's speech, as unit-length MFCC vectors every 100 ms (silence removed)."""

    steps: np.ndarray  # float32, shape (n, N_COEFFS)

    @property
    def speech_seconds(self) -> float:
        return len(self.steps) / STEPS_PER_SECOND

    def to_bytes(self) -> bytes:
        return self.steps.astype(np.float16).tobytes()

    @classmethod
    def from_bytes(cls, data: bytes) -> "VoiceFeatures":
        steps = np.frombuffer(data, dtype=np.float16).astype(np.float32).reshape(-1, N_COEFFS)
        return cls(steps)


@dataclass(frozen=True)
class TakeMatch:
    similarity: float  # 0 to 1: how much better than chance the two readings line up
    cost: float  # mean DTW distance along the best alignment
    baseline: float  # the same, with one file reversed (no shared content)
    pace_ratio: float  # speech time of the longer take over the shorter


# Decoding ------------------------------------------------------------------------------------


def decode(path: Path, ffmpeg: str = "ffmpeg", timeout: float = 300) -> np.ndarray:
    """The file as 16 kHz mono float32 samples."""
    try:
        result = subprocess.run(
            [
                ffmpeg,
                "-v",
                "error",
                "-nostdin",
                "-i",
                str(path),
                "-ac",
                "1",
                "-ar",
                str(SAMPLE_RATE),
                "-f",
                "f32le",
                "-",
            ],
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        raise DecodeError(str(exc)) from exc
    if result.returncode != 0:
        raise DecodeError(result.stderr.decode(errors="replace").strip()[-200:])
    return np.frombuffer(result.stdout, dtype=np.float32)


# Features ------------------------------------------------------------------------------------


def _mel_filterbank() -> np.ndarray:
    def hz_to_mel(hz: np.ndarray | float) -> np.ndarray:
        return 2595 * np.log10(1 + np.asarray(hz) / 700)

    def mel_to_hz(mel: np.ndarray) -> np.ndarray:
        return 700 * (10 ** (mel / 2595) - 1)

    edges = mel_to_hz(np.linspace(hz_to_mel(80), hz_to_mel(7600), N_MELS + 2))
    bins = np.floor((N_FFT + 1) * edges / SAMPLE_RATE).astype(int)
    bank = np.zeros((N_FFT // 2 + 1, N_MELS), dtype=np.float32)
    for m in range(1, N_MELS + 1):
        left, centre, right = bins[m - 1], bins[m], bins[m + 1]
        for k in range(left, centre):
            bank[k, m - 1] = (k - left) / max(1, centre - left)
        for k in range(centre, right):
            bank[k, m - 1] = (right - k) / max(1, right - centre)
    return bank


def _dct_matrix() -> np.ndarray:
    """Orthonormal DCT-II rows 1..N_COEFFS over the mel bands."""
    n = np.arange(N_MELS)
    k = np.arange(1, N_COEFFS + 1)[:, None]
    return (np.sqrt(2 / N_MELS) * np.cos(np.pi * k * (2 * n + 1) / (2 * N_MELS))).T.astype(np.float32)


MEL_BANK = _mel_filterbank()
DCT = _dct_matrix()
WINDOW = np.hamming(FRAME).astype(np.float32)


def _frames(samples: np.ndarray) -> np.ndarray:
    """A view of the pre-emphasised signal as 25 ms frames every 10 ms (no copy)."""
    emphasised = np.append(samples[:1], samples[1:] - 0.97 * samples[:-1]).astype(np.float32)
    if len(emphasised) < FRAME:
        return np.zeros((0, FRAME), dtype=np.float32)
    return np.lib.stride_tricks.sliding_window_view(emphasised, FRAME)[::HOP]


def _power(frames: np.ndarray) -> np.ndarray:
    return (np.abs(np.fft.rfft(frames * WINDOW, N_FFT)) ** 2).astype(np.float32)


def extract(samples: np.ndarray, block: int = 20_000) -> VoiceFeatures:
    """Noise-gated, silence-free, normalised MFCCs in 100 ms steps.

    Works through the file a block at a time and keeps only 40 mel values per frame, so a
    two-hour chapter needs tens of megabytes, not gigabytes.
    """
    empty = VoiceFeatures(np.zeros((0, N_COEFFS), dtype=np.float32))
    frames = _frames(samples)
    if len(frames) == 0:
        return empty

    # Steady noise: the 10th percentile of each frequency, from about 5,000 frames spread over
    # the file. Twice that is subtracted, keeping a small floor so the log below stays finite.
    noise = np.percentile(_power(frames[:: max(1, len(frames) // 5000)]), 10, axis=0)
    floor_db = 10 * np.log10(noise.sum() + 1e-10)

    mels, energies = [], []
    for start in range(0, len(frames), block):
        power = _power(frames[start : start + block])
        gated = np.maximum(power - 2.0 * noise, 0.02 * power)
        energies.append(10 * np.log10(gated.sum(axis=1) + 1e-10))
        mels.append(np.log(gated @ MEL_BANK + 1e-8))
    energy = np.concatenate(energies)
    mel = np.concatenate(mels)

    # Speech: frames well above the noise, plus a short hangover so word edges are kept.
    loud = np.percentile(energy, 95)
    speech = (energy > max(floor_db + 6, loud - 35)).astype(np.float32)
    speech = np.convolve(speech, np.ones(9, dtype=np.float32), mode="same") > 0

    mfcc = mel[speech] @ DCT
    if len(mfcc) < POOL * MIN_STEPS:
        return empty

    mfcc = (mfcc - mfcc.mean(axis=0)) / (mfcc.std(axis=0) + 1e-6)
    usable = len(mfcc) // POOL * POOL
    steps = mfcc[:usable].reshape(-1, POOL, N_COEFFS).mean(axis=1)
    steps /= np.linalg.norm(steps, axis=1, keepdims=True) + 1e-6
    return VoiceFeatures(steps.astype(np.float32))


def features_for(path: Path, ffmpeg: str = "ffmpeg") -> VoiceFeatures:
    return extract(decode(path, ffmpeg))


# Comparison ----------------------------------------------------------------------------------


def _dtw_cost(rows: np.ndarray, cols: np.ndarray, band: float) -> float:
    """Mean cosine distance along the cheapest monotonic alignment of two step sequences.

    `rows` is the longer sequence. Each row is matched to exactly one column, moving 0, 1 or 2
    columns per row, so one reading may be up to twice as fast as the other locally. The search
    stays within `band` (a share of the columns) of the straight diagonal. The alignment may
    start and end a little off the corners, so a few seconds of extra room tone or an extra
    sentence at either end does not spoil it.
    """
    n, m = len(rows), len(cols)
    width = max(10, int(band * m))
    slack = max(3, m // 20)
    inf = np.float32(np.inf)
    previous = np.full(m + 2, inf, dtype=np.float32)  # two padding cells for the j-2 step
    for i in range(n):
        centre = int(i * (m - 1) / max(1, n - 1))
        lo, hi = max(0, centre - width), min(m, centre + width + 1)
        cost = 1.0 - cols[lo:hi] @ rows[i]
        current = np.full(m + 2, inf, dtype=np.float32)
        if i == 0:
            best = np.where(np.arange(lo, hi) < slack, 0.0, inf)
        else:
            stay = previous[lo + 2 : hi + 2]
            one = previous[lo + 1 : hi + 1]
            two = previous[lo:hi]
            best = np.minimum(np.minimum(stay, one), two)
        current[lo + 2 : hi + 2] = best + cost
        previous = current
    end = previous[2:][max(0, m - slack) :]
    total = float(end.min())
    return total / n if np.isfinite(total) else 2.0


def compare(old: VoiceFeatures, new: VoiceFeatures, band: float = 0.2) -> TakeMatch | None:
    """How likely two files are readings of the same text. None when either is too short or
    their speech times are too different to be the same chapter."""
    a, b = old.steps, new.steps
    if len(a) < MIN_STEPS or len(b) < MIN_STEPS:
        return None
    rows, cols = (a, b) if len(a) >= len(b) else (b, a)
    pace = len(rows) / len(cols)
    if pace > MAX_PACE_RATIO:
        return None
    cost = _dtw_cost(rows, cols, band)
    baseline = _dtw_cost(rows, cols[::-1].copy(), band)
    similarity = 0.0 if baseline <= 0 else max(0.0, min(1.0, 1 - cost / baseline))
    return TakeMatch(similarity=similarity, cost=cost, baseline=baseline, pace_ratio=pace)
