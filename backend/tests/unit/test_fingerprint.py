"""Chromaprint codes as stored in Postgres. No audio or fpcalc needed."""

from app.analysis.fingerprint import to_signed


def test_codes_are_stored_as_signed_32_bit() -> None:
    assert to_signed(0xFFFFFFFF) == -1
    assert to_signed(2**31) == -(2**31)
    assert to_signed(123) == 123
