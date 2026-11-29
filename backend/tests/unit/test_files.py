"""MP3 reading, streaming hash and content-addressed storage."""

import hashlib
import io
from pathlib import Path

import pytest

from app.analysis.formatting import format_duration
from app.analysis.metadata import NotMp3Error, read_mp3
from app.storage import FileTooLargeError, LocalStorage

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [(0, "0:00"), (75, "1:15"), (1834.6, "30:35"), (3725, "1:02:05")],
)
def test_format_duration(seconds: float, expected: str) -> None:
    assert format_duration(seconds) == expected


def test_reads_cbr_mp3_headers() -> None:
    meta = read_mp3(FIXTURES / "good_192k_cbr.mp3")

    assert meta.bitrate_kbps == 192
    assert meta.bitrate_mode == "CBR"
    assert meta.sample_rate_hz == 44_100
    assert meta.channels == 1
    assert (meta.mpeg_version, meta.layer) == ("1", 3)
    assert 5.9 < meta.duration_s < 6.2


def test_reads_vbr_mode() -> None:
    assert read_mp3(FIXTURES / "vbr_44khz.mp3").bitrate_mode == "VBR"


def test_text_file_named_mp3_is_rejected() -> None:
    with pytest.raises(NotMp3Error):
        read_mp3(FIXTURES / "not_audio.mp3")


async def test_streamed_hash_matches_whole_file_hash(tmp_path: Path) -> None:
    data = (FIXTURES / "good_192k_cbr.mp3").read_bytes()
    storage = LocalStorage(tmp_path)

    staged = await storage.stage(io.BytesIO(data), max_bytes=10_000_000)

    assert staged.sha256 == hashlib.sha256(data).hexdigest()
    assert staged.size_bytes == len(data)


async def test_size_limit_is_enforced_while_streaming(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)

    with pytest.raises(FileTooLargeError):
        await storage.stage(io.BytesIO(b"x" * 3_000_000), max_bytes=2_000_000)

    assert list((tmp_path / "tmp").iterdir()) == []  # partial file removed


async def test_same_content_is_stored_once(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    data = b"same bytes"

    key1 = await storage.commit(await storage.stage(io.BytesIO(data), 1000))
    key2 = await storage.commit(await storage.stage(io.BytesIO(data), 1000))

    sha = hashlib.sha256(data).hexdigest()
    assert key1 == key2 == f"{sha[:2]}/{sha[2:4]}/{sha}.mp3"
    assert storage.path_for(key1).read_bytes() == data
    assert list((tmp_path / "tmp").iterdir()) == []


def test_cover_size_is_read_from_the_header() -> None:
    from app.services.covers import image_size

    png = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + (2400).to_bytes(4, "big") + (1800).to_bytes(4, "big")
    jpeg = (
        b"\xff\xd8"
        + b"\xff\xe0\x00\x04\x00\x00"  # an APP0 segment to skip
        + b"\xff\xc0\x00\x11\x08"
        + (3000).to_bytes(2, "big")  # height
        + (3000).to_bytes(2, "big")  # width
        + b"\x03" + b"\x00" * 12
    )  # fmt: skip

    assert image_size(png) == (2400, 1800)
    assert image_size(jpeg) == (3000, 3000)
    assert image_size(b"not an image") is None
