"""Acoustic fingerprints with Chromaprint.

Chromaprint turns audio into a list of 32-bit codes, about 8 per second, built from the
spectrogram's pitch content. The same recording re-encoded at another bitrate, re-exported,
or trimmed by a moment keeps nearly the same codes. A different recording does not.
How two lists of codes line up, and where they differ, is in app/analysis/alignment.py.
"""

import asyncio
import json
import logging
import shutil
from pathlib import Path

logger = logging.getLogger(__name__)

_MASK = 0xFFFFFFFF


def to_signed(code: int) -> int:
    """fpcalc prints unsigned 32-bit codes; Postgres INTEGER is signed."""
    code &= _MASK
    return code - (1 << 32) if code >= 1 << 31 else code


class Fingerprinter:
    """Runs `fpcalc` as a subprocess, a few at a time per worker process.

    If fpcalc is not installed, `compute` returns None and near-duplicate checks are skipped,
    so the rest of the upload still works.
    """

    def __init__(
        self, binary: str = "fpcalc", seconds: int = 0, concurrency: int = 2, timeout: float = 240
    ) -> None:
        """`seconds` limits how much of each file is fingerprinted; 0 means the whole file."""
        self.binary = shutil.which(binary)
        self.seconds = seconds
        self.timeout = timeout
        self._slots = asyncio.Semaphore(concurrency)
        if self.binary is None:
            logger.warning("fpcalc not found: near-duplicate detection is off")

    @property
    def available(self) -> bool:
        return self.binary is not None

    async def compute(self, path: Path) -> list[int] | None:
        if self.binary is None:
            return None
        async with self._slots:
            process = await asyncio.create_subprocess_exec(
                self.binary,
                "-raw",
                "-json",
                "-length",
                str(self.seconds),
                str(path),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                out, err = await asyncio.wait_for(process.communicate(), self.timeout)
            except TimeoutError:
                process.kill()
                await process.wait()
                logger.warning("fpcalc timed out on %s", path.name)
                return None
        if process.returncode != 0:
            logger.warning("fpcalc failed on %s: %s", path.name, err.decode(errors="replace").strip())
            return None
        try:
            codes = json.loads(out)["fingerprint"]
        except (ValueError, KeyError):
            logger.warning("fpcalc gave unreadable output for %s", path.name)
            return None
        return [to_signed(int(code)) for code in codes] or None
