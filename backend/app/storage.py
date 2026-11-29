"""Content-addressed file storage on a local volume.

Files live at  <root>/ab/cd/<sha256>.mp3, so the same content always lands at the same
path. Duplicates are never stored twice, and a file written just before a failed
database insert is harmless: the next upload of that content reuses it, and the nightly cleanup
(app/services/cleanup.py) removes it if nothing ever does.

One machine only. Every API and worker container mounts the same `audio_data` volume, so all of
them must run on the one Docker host that holds it. To run on several machines, the files move to
object storage (S3, or MinIO when self-hosted), and this class is the only code that changes:
- `stage` streams the upload to a local temp file while hashing, as now.
- `commit` uploads it to the content-addressed key (skipping the upload when the key exists),
  instead of `os.replace`.
- `path_for` callers (ffmpeg, fpcalc, the packages) download the object to a temp file first,
  or read it through a presigned URL; the player and the downloads redirect to presigned URLs.
- The cleanup lists keys with the bucket's list API instead of walking folders, and recording
  chunks and the temp folder stay on each machine's local disk.
"""

import hashlib
import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from starlette.concurrency import run_in_threadpool

from app.analysis.tags import AudioDigest

CHUNK_SIZE = 1024 * 1024


class FileTooLargeError(Exception):
    pass


class EmptyFileError(Exception):
    pass


@dataclass(frozen=True)
class StagedFile:
    path: Path
    sha256: str  # the whole file: names it on disk
    size_bytes: int
    # The audio frames only, without ID3/APE tags: decides whether it is a duplicate.
    audio_sha256: str = ""


class LocalStorage:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.tmp_dir = root / "tmp"

    @staticmethod
    def key_for(sha256: str) -> str:
        return f"{sha256[:2]}/{sha256[2:4]}/{sha256}.mp3"

    def path_for(self, key: str) -> Path:
        return self.root / key

    async def stage(self, source: BinaryIO, max_bytes: int) -> StagedFile:
        """Copies the upload to a temp file in 1 MB chunks, hashing as it goes. Runs in a thread."""
        return await run_in_threadpool(self._stage_sync, source, max_bytes)

    def _stage_sync(self, source: BinaryIO, max_bytes: int) -> StagedFile:
        self.tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = self.tmp_dir / f"{uuid.uuid4().hex}.part"
        digest = hashlib.sha256()
        audio_digest = AudioDigest()
        size = 0
        try:
            with tmp_path.open("wb") as out:
                while chunk := source.read(CHUNK_SIZE):
                    size += len(chunk)
                    if size > max_bytes:
                        raise FileTooLargeError
                    digest.update(chunk)
                    audio_digest.update(chunk)
                    out.write(chunk)
            if size == 0:
                raise EmptyFileError
        except BaseException:
            tmp_path.unlink(missing_ok=True)
            raise
        return StagedFile(
            path=tmp_path, sha256=digest.hexdigest(), size_bytes=size, audio_sha256=audio_digest.hexdigest()
        )

    async def commit(self, staged: StagedFile) -> str:
        """Moves a staged file to its content-addressed path and returns the storage key."""
        return await run_in_threadpool(self._commit_sync, staged)

    def _commit_sync(self, staged: StagedFile) -> str:
        key = self.key_for(staged.sha256)
        final = self.path_for(key)
        if final.exists():
            staged.path.unlink(missing_ok=True)
            # A fresh mtime tells the cleanup this file is in use again, even before the
            # database row that points to it is written.
            os.utime(final)
        else:
            final.parent.mkdir(parents=True, exist_ok=True)
            # Atomic on the same filesystem: readers never see half a file.
            os.replace(staged.path, final)
        return key

    def remove(self, key: str) -> None:
        """Deletes a stored file. Only for a file no database row points to."""
        self.path_for(key).unlink(missing_ok=True)

    @staticmethod
    def discard(staged: StagedFile) -> None:
        staged.path.unlink(missing_ok=True)
