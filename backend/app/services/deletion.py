"""Deleting a book or one chapter, for good.

Every upload of what is deleted goes, with its "which one to keep" reviews. An audio file is
removed from disk once no upload uses it any more, so the same file can be uploaded again later
as new. The database changes commit first; the files are removed after, so a failed commit
never leaves rows pointing at missing audio.
"""

import uuid
from dataclasses import dataclass, field

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.errors import AppError
from app.db.models import AudioFile, Book, DuplicateReview, Recording, Upload
from app.services.covers import CoverStorage
from app.services.recordings import ChunkFiles
from app.storage import LocalStorage


@dataclass
class Removed:
    """What a deletion took away, for the response and for cleaning up files."""

    uploads: int = 0
    audio_keys: list[str] = field(default_factory=list)
    cover_key: str | None = None
    # Recordings of a deleted book go with it (the database cascades); these are their chunk folders.
    recording_ids: list[uuid.UUID] = field(default_factory=list)


class Deletion:
    def __init__(self, session: AsyncSession, storage: LocalStorage, covers: CoverStorage) -> None:
        self.session = session
        self.storage = storage
        self.covers = covers

    async def delete_book(self, book_id: str) -> Removed:
        """The book, every file ever uploaded to it, and their reviews."""
        book = await self.session.get(Book, book_id, with_for_update=True)
        if book is None:
            raise AppError(404, "book_not_found", f"There is no book with the ID '{book_id}'.")
        uploads = (
            await self.session.scalars(select(Upload).where(Upload.book_id == book_id).with_for_update())
        ).all()
        if any(u.status == "processing" for u in uploads):
            raise AppError(
                409,
                "book_is_processing",
                "Some files of this book are still being checked. Try again in a moment.",
            )
        if await self.session.scalar(
            select(func.count())
            .select_from(Recording)
            .where(Recording.book_id == book_id, Recording.status == "finishing")
        ):
            raise AppError(
                409, "book_is_processing", "A recording of this book is being saved. Try again in a moment."
            )
        recording_ids = list(
            (await self.session.scalars(select(Recording.id).where(Recording.book_id == book_id))).all()
        )
        removed = await self.delete_uploads([u.id for u in uploads], [u.audio_file_id for u in uploads])
        removed.recording_ids = recording_ids
        cover_key = book.cover_key
        await self.session.delete(book)
        await self.session.flush()
        if cover_key and not await self.session.scalar(
            select(func.count()).select_from(Book).where(Book.cover_key == cover_key)
        ):
            removed.cover_key = cover_key
        await self.session.commit()
        self.remove_files(removed)
        return removed

    async def delete_chapter(self, book_id: str, upload_id: uuid.UUID) -> Removed:
        """One chapter of a book. The chapters after it move up a number, so none is skipped."""
        book = await self.session.get(Book, book_id, with_for_update=True)
        if book is None:
            raise AppError(404, "book_not_found", f"There is no book with the ID '{book_id}'.")
        upload = await self.session.get(Upload, upload_id, with_for_update=True)
        if upload is None or upload.book_id != book_id:
            raise AppError(404, "chapter_not_found", "This book has no such chapter.")
        if upload.status == "processing":
            raise AppError(
                409, "chapter_is_processing", "This file is still being checked. Try again in a moment."
            )
        open_review = await self.session.scalar(
            select(func.count())
            .select_from(DuplicateReview)
            .where(
                DuplicateReview.status == "open",
                or_(
                    DuplicateReview.new_upload_id == upload_id,
                    DuplicateReview.existing_upload_id == upload_id,
                ),
            )
        )
        if open_review:
            raise AppError(
                409,
                "chapter_has_open_review",
                "This chapter is waiting for a choice between two files. Make that choice first.",
            )

        number = upload.chapter_number if upload.status == "active" else None
        removed = await self.delete_uploads([upload.id], [upload.audio_file_id])
        if number is not None:
            await self._close_gap(book_id, number)
        await self.session.commit()
        self.remove_files(removed)
        return removed

    async def _close_gap(self, book_id: str, deleted_number: int) -> None:
        """Moves every later chapter up by one. One at a time in order, so the unique index on
        a chapter's number never sees two files holding the same one."""
        later = (
            await self.session.scalars(
                select(Upload)
                .where(
                    Upload.book_id == book_id,
                    Upload.status == "active",
                    Upload.chapter_number > deleted_number,
                )
                .order_by(Upload.chapter_number)
                .with_for_update()
            )
        ).all()
        for upload in later:
            upload.chapter_number = (upload.chapter_number or 1) - 1
            await self.session.flush()

    async def delete_uploads(self, upload_ids: list[uuid.UUID], audio_ids: list[uuid.UUID]) -> Removed:
        """Deletes the uploads and their reviews, and the audio rows nothing uses any more. Does not
        commit; call `remove_files` with the result after the commit."""
        removed = Removed(uploads=len(upload_ids))
        if not upload_ids:
            return removed
        await self.session.execute(
            delete(DuplicateReview).where(
                or_(
                    DuplicateReview.new_upload_id.in_(upload_ids),
                    DuplicateReview.existing_upload_id.in_(upload_ids),
                )
            )
        )
        await self.session.execute(delete(Upload).where(Upload.id.in_(upload_ids)))
        # Audio files that no other upload (in any book) still uses.
        still_used = select(Upload.audio_file_id).where(Upload.audio_file_id.in_(set(audio_ids)))
        orphans = (
            await self.session.execute(
                delete(AudioFile)
                .where(AudioFile.id.in_(set(audio_ids)), AudioFile.id.not_in(still_used))
                .returning(AudioFile.storage_key)
            )
        ).scalars()
        removed.audio_keys = list(orphans)
        return removed

    def remove_files(self, removed: Removed) -> None:
        for key in removed.audio_keys:
            self.storage.path_for(key).unlink(missing_ok=True)
        if removed.cover_key:
            self.covers.path_for(removed.cover_key).unlink(missing_ok=True)
        chunks = ChunkFiles(self.storage.root)
        for recording_id in removed.recording_ids:
            chunks.remove(recording_id)
