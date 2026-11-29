"""Turns what a browser recorded into one retail-spec MP3, with ffmpeg.

Browsers record Opus in WebM (Chrome, Edge, Firefox) or AAC in MP4 (Safari). Retailers want
MP3 at 44.1 kHz and a constant bit rate of at least 192 kbps (ACX's spec), so every recording
is decoded and encoded once, here. Several segments (the narrator came back to the recording
in a new session) are joined end to end in the same run.
"""

import asyncio
import contextlib
import logging
import re
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)


class EncodeError(Exception):
    """ffmpeg could not read the recording, or is missing."""


@dataclass(frozen=True)
class EncodeSpec:
    sample_rate_hz: int = 44100
    bitrate_kbps: int = 192
    channels: int = 1


def ffmpeg_args(
    ffmpeg: str,
    inputs: list[Path],
    output: Path,
    spec: EncodeSpec,
    title: str | None,
    crossfade_s: float = 0,
) -> list[str]:
    """The ffmpeg command line. Kept separate so the unit tests can check it without ffmpeg.

    With `crossfade_s`, the first input (a chapter being added to) runs into the rest with a
    short crossfade, so the join has no click."""
    if not inputs:
        raise ValueError("at least one input is needed")
    args = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y"]
    for path in inputs:
        args += ["-i", str(path)]
    if crossfade_s > 0 and len(inputs) > 1:
        rest = "".join(f"[{i}:a]" for i in range(1, len(inputs)))
        joined = f"{rest}concat=n={len(inputs) - 1}:v=0:a=1[new];" if len(inputs) > 2 else ""
        new = "[new]" if len(inputs) > 2 else "[1:a]"
        graph = f"{joined}[0:a]{new}acrossfade=d={crossfade_s:g}:c1=tri:c2=tri[out]"
        args += ["-filter_complex", graph, "-map", "[out]"]
    elif len(inputs) > 1:
        streams = "".join(f"[{i}:a]" for i in range(len(inputs)))
        args += ["-filter_complex", f"{streams}concat=n={len(inputs)}:v=0:a=1[out]", "-map", "[out]"]
    else:
        args += ["-map", "0:a"]
    args += [
        "-vn",
        "-ac", str(spec.channels),
        "-ar", str(spec.sample_rate_hz),
        "-c:a", "libmp3lame",
        # With a bit rate and no -q:a, LAME encodes constant bit rate, which ACX requires.
        "-b:a", f"{spec.bitrate_kbps}k",
        "-id3v2_version", "3",
    ]  # fmt: skip
    if title:
        args += ["-metadata", f"title={title}"]
    args.append(str(output))
    return args


async def encode_mp3(
    ffmpeg: str,
    inputs: list[Path],
    output: Path,
    spec: EncodeSpec,
    *,
    title: str | None = None,
    timeout_seconds: float = 600,
    crossfade_s: float = 0,
) -> None:
    """Decodes the inputs in order and writes one MP3 to `output`. Raises EncodeError."""
    await _run(ffmpeg_args(ffmpeg, inputs, output, spec, title, crossfade_s), output, timeout_seconds)


async def cut_mp3(
    ffmpeg: str, source: Path, output: Path, start_s: float, seconds: float, *, timeout_seconds: float = 120
) -> None:
    """A short MP3 of `seconds` from `start_s` in `source`, to play back. Seeks by decoding, so it
    works on a browser recording that has no index or duration in it."""
    args = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", str(source),
        "-ss", f"{max(0.0, start_s):.2f}", "-t", f"{seconds:.2f}",
        "-vn", "-ac", "1", "-ar", "44100", "-c:a", "libmp3lame", "-b:a", "128k", str(output),
    ]  # fmt: skip
    await _run(args, output, timeout_seconds)


async def decoded_seconds(ffmpeg: str, source: Path, *, timeout_seconds: float = 120) -> float:
    """How long `source` plays, found by decoding it. A browser recording carries no duration,
    so this is the reliable way to know where its end is."""
    try:
        process = await asyncio.create_subprocess_exec(
            ffmpeg, "-hide_banner", "-nostdin", "-i", str(source), "-map", "0:a", "-f", "null", "-",
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
        )  # fmt: skip
    except FileNotFoundError as exc:
        raise EncodeError(f"ffmpeg was not found at '{ffmpeg}'.") from exc
    try:
        _, stderr = await asyncio.wait_for(process.communicate(), timeout_seconds)
    except TimeoutError as exc:
        with contextlib.suppress(ProcessLookupError):
            process.kill()
        await process.wait()
        raise EncodeError(f"Reading took longer than {timeout_seconds:.0f} seconds.") from exc
    times = re.findall(r"time=(\d+):(\d+):(\d+(?:\.\d+)?)", stderr.decode(errors="replace"))
    if process.returncode != 0 or not times:
        raise EncodeError("The recording could not be read. It may be empty or damaged.")
    hours, minutes, secs = times[-1]
    return int(hours) * 3600 + int(minutes) * 60 + float(secs)


async def _run(args: list[str], output: Path, timeout_seconds: float) -> None:
    ffmpeg = args[0]
    try:
        process = await asyncio.create_subprocess_exec(
            *args, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE
        )
    except FileNotFoundError as exc:
        raise EncodeError(f"ffmpeg was not found at '{ffmpeg}'.") from exc
    try:
        _, stderr = await asyncio.wait_for(process.communicate(), timeout_seconds)
    except TimeoutError as exc:
        with contextlib.suppress(ProcessLookupError):
            process.kill()
        await process.wait()
        raise EncodeError(f"Encoding took longer than {timeout_seconds:.0f} seconds.") from exc
    if process.returncode != 0 or not _has_audio(output):
        detail = stderr.decode(errors="replace").strip().splitlines()[-1:] or ["no output"]
        logger.warning("ffmpeg failed (%s): %s", process.returncode, detail[0])
        raise EncodeError("The recording could not be read. It may be empty or damaged.")


def _has_audio(path: Path) -> bool:
    return path.is_file() and path.stat().st_size > 0
