"""Storage cleanup: removes what nothing points to, and old replaced chapters.

The worker runs it every night (app/worker.py); `scripts/cleanup.py` runs it by hand, with
`--dry-run` to only count. It is safe to run while uploads come in:

- A file younger than `cleanup_grace_seconds` is never touched, so a file whose database row is
  still being written survives. Storing content that already exists refreshes the file's mtime
  (LocalStorage.commit, CoverStorage.save), so an old orphan picked up again counts as young.
- Database rows are removed in a committed transaction first and their files after, the same
  order as deleting a book (app/services/deletion.py): a failure leaves a stray file for the
  next run, never a row pointing at a missing file.

What it removes:
1. Superseded and rejected uploads whose status changed more than `retired_retention_days` ago,
   with their resolved reviews, and their audio file when no other upload uses it. Until then a
   replaced chapter can still be restored. Skipped entirely when the setting is 0.
2. Audio files on disk with no `audio_files` row (an upload that failed after the file was
   saved, or a database restored from an older backup).
3. Covers no book uses (a replaced or removed cover).
4. Recording chunk folders of recordings that are finished or gone.
5. Anything in the temp folder older than the grace period: half-received uploads from a
   process that died, previews and packages that were never downloaded.
"""

import logging
import shutil
import time
import uuid
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.concurrency import run_in_threadpool

from app.config import Settings
from app.db.models import AudioFile, Book, DuplicateReview, Recording, Upload
from app.services.covers import CoverStorage
from app.services.deletion import Deletion
from app.services.recordings import ChunkFiles
from app.storage import LocalStorage

logger = logging.getLogger("app.cleanup")

RETIRED_STATUSES = ("superseded", "rejected")
BATCH = 500


@dataclass
class CleanupReport:
    retired_uploads: int = 0
    audio_files: int = 0  # files removed from disk, retired or orphaned
    covers: int = 0
    recording_folders: int = 0
    temp_entries: int = 0
    freed_bytes: int = 0
    dry_run: bool = False
    # Books that lost a replaced chapter, so their pages can refresh.
    book_ids: set[str] = field(default_factory=set)

    def summary(self) -> str:
        verb = "Would remove" if self.dry_run else "Removed"
        return (
            f"{verb} {self.retired_uploads} old replaced uploads, {self.audio_files} audio files,"
            f" {self.covers} covers, {self.recording_folders} recording folders and"
            f" {self.temp_entries} temp entries ({self.freed_bytes / 1_000_000:.1f} MB)."
        )


def _size(path: Path) -> int:
    try:
        if path.is_dir():
            return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())
        return path.stat().st_size
    except OSError:
        return 0


def _older_than(path: Path, cutoff: float) -> bool:
    try:
        return path.stat().st_mtime < cutoff
    except OSError:
        return False  # gone already


def _remove(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    else:
        path.unlink(missing_ok=True)


def _batches(items: Iterable[str]) -> Iterator[list[str]]:
    batch: list[str] = []
    for item in items:
        batch.append(item)
        if len(batch) == BATCH:
            yield batch
            batch = []
    if batch:
        yield batch


class Cleanup:
    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings) -> None:
        self.sessionmaker = sessionmaker
        self.settings = settings
        self.storage = LocalStorage(settings.audio_dir)
        self.covers = CoverStorage(settings.audio_dir)
        self.chunks = ChunkFiles(settings.audio_dir)

    async def run(self, *, dry_run: bool = False) -> CleanupReport:
        report = CleanupReport(dry_run=dry_run)
        cutoff = time.time() - self.settings.cleanup_grace_seconds
        if self.settings.retired_retention_days > 0:
            await self._retired_uploads(report)
        await self._orphan_audio(report, cutoff)
        await self._orphan_covers(report, cutoff)
        await self._finished_recordings(report, cutoff)
        await run_in_threadpool(self._temp, report, cutoff)
        logger.info(report.summary())
        return report

    def _drop(self, report: CleanupReport, path: Path) -> None:
        report.freed_bytes += _size(path)
        if not report.dry_run:
            _remove(path)

    # 1. Old replaced chapters -----------------------------------------------------------------

    async def _retired_uploads(self, report: CleanupReport) -> None:
        before = datetime.now(UTC) - timedelta(days=self.settings.retired_retention_days)
        in_open_review = select(DuplicateReview.id).where(
            DuplicateReview.status == "open",
            or_(DuplicateReview.new_upload_id == Upload.id, DuplicateReview.existing_upload_id == Upload.id),
        )
        query = (
            select(Upload)
            .where(
                Upload.status.in_(RETIRED_STATUSES),
                Upload.status_changed_at < before,
                ~in_open_review.exists(),
            )
            .order_by(Upload.status_changed_at)
        )
        if report.dry_run:
            async with self.sessionmaker() as session:
                rows = (await session.scalars(query)).all()
                report.retired_uploads = len(rows)
                audio_ids = {u.audio_file_id for u in rows}
                upload_ids = {u.id for u in rows}
                kept = select(Upload.audio_file_id).where(
                    Upload.audio_file_id.in_(audio_ids), Upload.id.not_in(upload_ids)
                )
                files = (
                    await session.scalars(
                        select(AudioFile).where(AudioFile.id.in_(audio_ids), AudioFile.id.not_in(kept))
                    )
                ).all()
                report.audio_files += len(files)
                report.freed_bytes += sum(f.size_bytes for f in files)
            return

        while True:
            async with self.sessionmaker() as session:
                uploads = (await session.scalars(query.limit(BATCH).with_for_update(skip_locked=True))).all()
                if not uploads:
                    return
                deletion = Deletion(session, self.storage, self.covers)
                removed = await deletion.delete_uploads(
                    [u.id for u in uploads], [u.audio_file_id for u in uploads]
                )
                report.book_ids.update(u.book_id for u in uploads if u.book_id)
                await session.commit()
            report.retired_uploads += removed.uploads
            for key in removed.audio_keys:
                report.audio_files += 1
                await run_in_threadpool(self._drop, report, self.storage.path_for(key))
            if len(uploads) < BATCH:
                return

    # 2. Audio files no row points to ----------------------------------------------------------

    async def _orphan_audio(self, report: CleanupReport, cutoff: float) -> None:
        root = self.storage.root

        def candidates() -> list[str]:
            return [
                path.relative_to(root).as_posix()
                for path in root.glob("??/??/*.mp3")
                if _older_than(path, cutoff)
            ]

        keys = await run_in_threadpool(candidates)
        for batch in _batches(keys):
            async with self.sessionmaker() as session:
                known = set(
                    await session.scalars(
                        select(AudioFile.storage_key).where(AudioFile.storage_key.in_(batch))
                    )
                )
            for key in batch:
                if key not in known:
                    report.audio_files += 1
                    await run_in_threadpool(self._drop, report, self.storage.path_for(key))

    # 3. Covers no book uses -------------------------------------------------------------------

    async def _orphan_covers(self, report: CleanupReport, cutoff: float) -> None:
        root = self.covers.root

        def candidates() -> list[Path]:
            if not root.is_dir():
                return []
            return [p for p in root.iterdir() if p.is_file() and _older_than(p, cutoff)]

        files = await run_in_threadpool(candidates)
        leftovers = [p for p in files if p.name.startswith(".")]  # half-written saves
        named = {p.name: p for p in files if not p.name.startswith(".")}
        for batch in _batches(named):
            async with self.sessionmaker() as session:
                used = set(await session.scalars(select(Book.cover_key).where(Book.cover_key.in_(batch))))
            leftovers.extend(named[name] for name in batch if name not in used)
        for path in leftovers:
            report.covers += 1
            await run_in_threadpool(self._drop, report, path)

    # 4. Chunks of finished or deleted recordings ----------------------------------------------

    async def _finished_recordings(self, report: CleanupReport, cutoff: float) -> None:
        root = self.chunks.root

        def candidates() -> dict[uuid.UUID, Path]:
            found: dict[uuid.UUID, Path] = {}
            if not root.is_dir():
                return found
            for folder in root.iterdir():
                try:
                    recording_id = uuid.UUID(folder.name)
                except ValueError:
                    continue  # not ours
                if folder.is_dir() and _older_than(folder, cutoff):
                    found[recording_id] = folder
            return found

        folders = await run_in_threadpool(candidates)
        ids = list(folders)
        for start in range(0, len(ids), BATCH):
            batch = ids[start : start + BATCH]
            async with self.sessionmaker() as session:
                # Recordings still in progress, finishing or failed keep their chunks: the
                # narrator can carry on, or retry.
                live = set(
                    await session.scalars(
                        select(Recording.id).where(Recording.id.in_(batch), Recording.status != "finished")
                    )
                )
            for recording_id in batch:
                if recording_id not in live:
                    report.recording_folders += 1
                    await run_in_threadpool(self._drop, report, folders[recording_id])

    # 5. Temp folder ---------------------------------------------------------------------------

    def _temp(self, report: CleanupReport, cutoff: float) -> None:
        tmp = self.storage.tmp_dir
        if not tmp.is_dir():
            return
        packages = tmp / "packages"
        entries = [p for p in tmp.iterdir() if p != packages]
        if packages.is_dir():
            entries.extend(packages.iterdir())
        for entry in entries:
            if _older_than(entry, cutoff):
                report.temp_entries += 1
                self._drop(report, entry)
