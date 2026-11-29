"""Book cover images: checked by their first bytes, stored content-addressed next to the audio."""

import hashlib
import os
import uuid
from pathlib import Path

from starlette.concurrency import run_in_threadpool

MAX_COVER_BYTES = 5 * 1024 * 1024
MEDIA_TYPES = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}


def sniff(data: bytes) -> str | None:
    """The image type from its signature, whatever the file name or browser claims."""
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


class CoverStorage:
    """Covers live in <audio_dir>/covers/<sha256>.<ext>, so the same image is stored once."""

    def __init__(self, audio_dir: Path) -> None:
        self.root = audio_dir / "covers"

    def path_for(self, key: str) -> Path:
        return self.root / key

    async def save(self, data: bytes, ext: str) -> str:
        return await run_in_threadpool(self._save_sync, data, ext)

    def _save_sync(self, data: bytes, ext: str) -> str:
        key = f"{hashlib.sha256(data).hexdigest()}.{ext}"
        final = self.path_for(key)
        if final.exists():
            os.utime(final)  # in use again: keeps the cleanup away until the book row is saved
        else:
            self.root.mkdir(parents=True, exist_ok=True)
            tmp = self.root / f".{uuid.uuid4().hex}.part"
            tmp.write_bytes(data)
            os.replace(tmp, final)  # atomic: a reader never sees half an image
        return key


def media_type(key: str) -> str:
    return MEDIA_TYPES.get(key.rsplit(".", 1)[-1], "application/octet-stream")


def image_size(data: bytes) -> tuple[int, int] | None:
    """Width and height from the image header (JPEG, PNG or WebP), without an imaging library."""
    kind = sniff(data)
    if kind == "png" and len(data) >= 24:
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if kind == "webp" and len(data) >= 30:
        chunk = data[12:16]
        if chunk == b"VP8 ":
            return int.from_bytes(data[26:28], "little") & 0x3FFF, int.from_bytes(
                data[28:30], "little"
            ) & 0x3FFF
        if chunk == b"VP8L":
            bits = int.from_bytes(data[21:25], "little")
            return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
        if chunk == b"VP8X":
            return int.from_bytes(data[24:27], "little") + 1, int.from_bytes(data[27:30], "little") + 1
        return None
    if kind == "jpg":
        # Walk the markers to the first start-of-frame, which holds the size.
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                return None
            marker = data[i + 1]
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                i += 2
                continue
            length = int.from_bytes(data[i + 2 : i + 4], "big")
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                return int.from_bytes(data[i + 7 : i + 9], "big"), int.from_bytes(data[i + 5 : i + 7], "big")
            i += 2 + length
    return None
