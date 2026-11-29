import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from mutagen import MutagenError
from mutagen.mp3 import MP3, BitrateMode


class NotMp3Error(ValueError):
    """The file has no readable MPEG audio frames, whatever its name says."""


@dataclass(frozen=True)
class AudioMeta:
    duration_s: float
    bitrate_kbps: int
    bitrate_mode: str  # CBR | VBR | ABR | UNKNOWN
    sample_rate_hz: int
    channels: int
    mpeg_version: str  # "1", "2" or "2.5"
    layer: int
    size_bytes: int
    # File size without the ID3 tag (cover art can be several MB).
    audio_bytes: int
    encoder: str
    # The writer, from the ID3 tag if the file has one. Audiobook files put it in the artist
    # field (TPE1), or in album artist (TPE2).
    author: str | None = None

    def raw(self) -> dict[str, Any]:
        return {
            "mpeg_version": self.mpeg_version,
            "layer": self.layer,
            "audio_bytes": self.audio_bytes,
            "encoder": self.encoder,
            "tag_author": self.author,
        }


_MODES = {
    BitrateMode.CBR: "CBR",
    BitrateMode.VBR: "VBR",
    BitrateMode.ABR: "ABR",
}


# ID3 frames that name the writer of an audiobook, best first.
_AUTHOR_FRAMES = ("TPE1", "TPE2")
# Placeholders some tools write instead of leaving the field empty.
_NOT_A_NAME = {"unknown", "unknown artist", "various", "various artists", "artist", "none", "n/a"}


def tag_author(tags: Any) -> str | None:
    """The first real name in the artist fields. "A / B" or "A; B" keeps only A."""
    if tags is None:
        return None
    for frame in _AUTHOR_FRAMES:
        found = tags.get(frame)
        for value in getattr(found, "text", None) or []:
            name = re.split(r"\s*[/;]\s*", str(value).strip())[0].strip()
            name = " ".join(name.split())[:200]
            if name and name.lower() not in _NOT_A_NAME:
                return name
    return None


def read_mp3(path: Path) -> AudioMeta:
    """Reads the MPEG frame headers. Blocking: call it in a thread from async code."""
    try:
        audio = MP3(path)
    except MutagenError as exc:
        raise NotMp3Error("The file is not a readable MP3.") from exc

    info = audio.info
    if info.length <= 0 or info.bitrate <= 0:
        raise NotMp3Error("The file has no playable MP3 audio.")

    size = path.stat().st_size
    tag_size = audio.tags.size if audio.tags is not None else 0
    version = info.version

    return AudioMeta(
        duration_s=float(info.length),
        bitrate_kbps=round(info.bitrate / 1000),
        bitrate_mode=_MODES.get(info.bitrate_mode, "UNKNOWN"),
        sample_rate_hz=int(info.sample_rate),
        channels=int(info.channels),
        mpeg_version=str(int(version)) if float(version).is_integer() else str(version),
        layer=int(info.layer),
        size_bytes=size,
        audio_bytes=max(0, size - tag_size),
        encoder=str(info.encoder_info or ""),
        author=tag_author(audio.tags),
    )
