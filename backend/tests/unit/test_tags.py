"""The audio-only hash: tags at either end of an MP3 do not change it."""

import hashlib
import struct

from app.analysis.tags import TAIL_HOLD, AudioDigest, audio_sha256, id3v2_size, trailing_tags_size

AUDIO = bytes(range(256)) * 4000  # stands in for the MPEG frames; about 1 MB


def id3v2(payload: bytes, *, footer: bool = False) -> bytes:
    size = len(payload)
    synchsafe = bytes([(size >> 21) & 0x7F, (size >> 14) & 0x7F, (size >> 7) & 0x7F, size & 0x7F])
    tag = b"ID3\x04\x00" + bytes([0x10 if footer else 0]) + synchsafe + payload
    return tag + (b"3DI\x04\x00\x10" + synchsafe if footer else b"")


def id3v1(title: bytes) -> bytes:
    return b"TAG" + title.ljust(125, b"\x00")


def ape(items: bytes, *, with_header: bool = True) -> bytes:
    size = len(items) + 32  # items plus footer
    flags = 0x80000000 if with_header else 0
    header = b"APETAGEX" + struct.pack("<IIII", 2000, size, 1, flags | 0x20000000) + bytes(8)
    footer = b"APETAGEX" + struct.pack("<IIII", 2000, size, 1, flags) + bytes(8)
    return (header if with_header else b"") + items + footer


def test_plain_audio_hashes_like_sha256() -> None:
    assert audio_sha256(AUDIO) == hashlib.sha256(AUDIO).hexdigest()


def test_tags_at_either_end_are_left_out() -> None:
    plain = audio_sha256(AUDIO)

    assert audio_sha256(id3v2(b"title and cover art" * 50) + AUDIO) == plain
    assert audio_sha256(AUDIO + id3v1(b"Chapter 1")) == plain
    assert audio_sha256(AUDIO + ape(b"Title\x00Chapter 1")) == plain
    assert audio_sha256(AUDIO + ape(b"x" * 40, with_header=False) + id3v1(b"both")) == plain
    assert audio_sha256(id3v2(b"t" * 30, footer=True) + AUDIO + id3v1(b"c")) == plain


def test_different_audio_still_differs() -> None:
    assert audio_sha256(id3v2(b"same tag") + AUDIO) != audio_sha256(id3v2(b"same tag") + AUDIO[:-1])


def test_streamed_in_odd_chunks_gives_the_same_hash() -> None:
    data = id3v2(b"cover" * 100_000) + AUDIO + id3v1(b"end")  # the ID3v2 block spans chunks
    digest = AudioDigest()
    for start in range(0, len(data), 7_777):
        digest.update(data[start : start + 7_777])

    assert digest.hexdigest() == audio_sha256(AUDIO)
    assert len(data) > 2 * TAIL_HOLD


def test_header_parsing_rejects_lookalikes() -> None:
    assert id3v2_size(b"ID3\x03\x00\x00\x00\x00\x02\x01") == 10 + 257
    assert id3v2_size(b"ID3\x03\x00\x00\x80\x00\x00\x00") == 0  # not synchsafe
    assert id3v2_size(b"RIFF") == 0
    assert trailing_tags_size(b"no tags here" * 20) == 0


def test_a_tag_added_in_front_of_an_existing_tag_is_left_out_too() -> None:
    original = id3v2(b"the publisher's tag") + AUDIO

    assert audio_sha256(id3v2(b"a tool's own tag") + original) == audio_sha256(original)
