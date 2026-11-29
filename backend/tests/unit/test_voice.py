"""The take matcher's comparison, on made-up feature sequences (no audio needed)."""

import numpy as np

from app.analysis.voice import N_COEFFS, VoiceFeatures, compare


def speech(steps: int, seed: int) -> np.ndarray:
    """Smoothly varying unit vectors, like MFCC steps of continuous speech."""
    rng = np.random.default_rng(seed)
    walk = np.cumsum(rng.normal(size=(steps, N_COEFFS)), axis=0)
    # Same as mode="same" for long sequences, and still the right length for very short ones.
    trend = np.convolve(walk[:, 0], np.ones(15) / 15, mode="full")[7 : 7 + steps]
    walk = walk - trend[:, None]
    values = rng.normal(size=(steps, N_COEFFS)) + 0.3 * walk
    return (values / np.linalg.norm(values, axis=1, keepdims=True)).astype(np.float32)


def stretch(steps: np.ndarray, factor: float) -> np.ndarray:
    """The same sequence read `factor` times slower (nearest step)."""
    positions = np.minimum((np.arange(int(len(steps) * factor)) / factor).astype(int), len(steps) - 1)
    return steps[positions]


def noisy(steps: np.ndarray, amount: float, seed: int = 9) -> np.ndarray:
    values = steps + amount * np.random.default_rng(seed).normal(size=steps.shape).astype(np.float32)
    return values / np.linalg.norm(values, axis=1, keepdims=True)


def test_the_same_reading_slower_and_noisier_matches() -> None:
    take = speech(600, seed=1)
    retake = noisy(stretch(take, 1.2), 0.2)

    match = compare(VoiceFeatures(take), VoiceFeatures(retake))

    assert match is not None
    assert match.similarity > 0.4
    assert 1.15 < match.pace_ratio < 1.25


def test_different_readings_do_not_match() -> None:
    match = compare(VoiceFeatures(speech(600, seed=1)), VoiceFeatures(speech(620, seed=2)))

    assert match is not None
    assert match.similarity < 0.2


def test_too_short_or_too_different_in_length_is_not_compared() -> None:
    assert compare(VoiceFeatures(speech(10, 1)), VoiceFeatures(speech(600, 2))) is None
    assert compare(VoiceFeatures(speech(300, 1)), VoiceFeatures(speech(600, 2))) is None


def test_features_survive_storage() -> None:
    steps = speech(50, seed=3)

    back = VoiceFeatures.from_bytes(VoiceFeatures(steps).to_bytes())

    assert back.steps.shape == steps.shape
    assert np.allclose(back.steps, steps, atol=1e-2)
    assert back.speech_seconds == 5.0
