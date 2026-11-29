"""Read side for the upload history: every attempt, newest first, with cursor pagination."""

import base64
import binascii
import uuid
from datetime import datetime
from typing import Literal

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.api.errors import AppError
from app.config import Settings
from app.db.models import AudioFile, DuplicateReview, Upload
from app.schemas import UploadOut
from app.services.upload_service import NearMatch, UploadService

StatusFilter = Literal["all", "processing", "active", "pending_review", "superseded", "rejected", "duplicate"]


def encode_cursor(created_at: datetime, upload_id: uuid.UUID) -> str:
    raw = f"{created_at.isoformat()}|{upload_id}".encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        created_at, upload_id = raw.split("|")
        return datetime.fromisoformat(created_at), uuid.UUID(upload_id)
    except (binascii.Error, UnicodeDecodeError, ValueError) as exc:
        raise AppError(
            422, "invalid_cursor", "The cursor is not valid. Start again from the first page."
        ) from exc


class History:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings

    async def page(
        self, book_id: str | None, status: StatusFilter, limit: int, cursor: str | None
    ) -> tuple[list[UploadOut], str | None]:
        """One page of uploads plus the cursor for the next page (None on the last page).

        Keyset pagination on (created_at, id) stays fast however deep the history goes and never
        skips or repeats rows when new uploads arrive while someone is paging.
        """
        stmt = select(Upload, AudioFile).join(AudioFile, AudioFile.id == Upload.audio_file_id)
        if book_id:
            stmt = stmt.where(Upload.book_id == book_id)
        if status != "all":
            stmt = stmt.where(Upload.status == status)
        if cursor:
            created_at, upload_id = decode_cursor(cursor)
            stmt = stmt.where(
                or_(
                    Upload.created_at < created_at,
                    and_(Upload.created_at == created_at, Upload.id < upload_id),
                )
            )
        rows = (
            await self.session.execute(
                stmt.order_by(Upload.created_at.desc(), Upload.id.desc()).limit(limit + 1)
            )
        ).all()

        more = len(rows) > limit
        rows = rows[:limit]
        items = await self._present([(upload, audio) for upload, audio in rows])
        next_cursor = encode_cursor(rows[-1][0].created_at, rows[-1][0].id) if more and rows else None
        return items, next_cursor

    async def one(self, upload_id: uuid.UUID) -> UploadOut:
        row = (
            await self.session.execute(
                select(Upload, AudioFile)
                .join(AudioFile, AudioFile.id == Upload.audio_file_id)
                .where(Upload.id == upload_id)
            )
        ).first()
        if row is None:
            raise AppError(404, "upload_not_found", "No upload with this id.")
        return (await self._present([(row[0], row[1])]))[0]

    async def _present(self, rows: list[tuple[Upload, AudioFile]]) -> list[UploadOut]:
        """Builds the same response the upload endpoint returned, in three queries per page."""
        if not rows:
            return []
        originals = await self._originals({audio.id for upload, audio in rows if upload.is_duplicate})
        reviews = await self._reviews([upload.id for upload, _ in rows])

        items = []
        for upload, audio in rows:
            original = originals.get(audio.id) if upload.is_duplicate else None
            review, near = reviews.get(upload.id, (None, None))
            items.append(UploadService.to_out(upload, audio, original, near, review))
        return items

    async def _originals(self, audio_ids: set[uuid.UUID]) -> dict[uuid.UUID, Upload]:
        """The first upload of each piece of content, which exact duplicates point at."""
        if not audio_ids:
            return {}
        rows = await self.session.execute(
            select(Upload)
            .where(Upload.audio_file_id.in_(audio_ids), Upload.is_duplicate.is_(False))
            .order_by(Upload.audio_file_id, Upload.created_at, Upload.id)
            .distinct(Upload.audio_file_id)
        )
        return {upload.audio_file_id: upload for upload in rows.scalars()}

    async def _reviews(
        self, upload_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, tuple[DuplicateReview, NearMatch | None]]:
        """The review each upload opened, and for near duplicates the chapter it sounded like."""
        existing, existing_audio = aliased(Upload), aliased(AudioFile)
        rows = await self.session.execute(
            select(DuplicateReview, existing, existing_audio)
            .join(existing, existing.id == DuplicateReview.existing_upload_id)
            .join(existing_audio, existing_audio.id == existing.audio_file_id)
            .where(DuplicateReview.new_upload_id.in_(upload_ids))
        )
        found: dict[uuid.UUID, tuple[DuplicateReview, NearMatch | None]] = {}
        for review, upload, audio in rows:
            near = None
            if review.similarity is not None:
                score = float(review.similarity)
                kind = review.match_type or (
                    "near" if score >= self.settings.near_duplicate_threshold else "partial"
                )
                near = NearMatch(upload, audio, score, kind, None)
            found[review.new_upload_id] = (review, near)
        return found
