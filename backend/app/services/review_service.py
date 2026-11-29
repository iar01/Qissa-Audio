"""Opening and resolving "which one to keep" reviews.

Every chapter has at most one active file. A different recording for a taken chapter waits
as `pending_review` until a person chooses; the losing file is kept on disk for the audit trail.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.analysis.alignment import Comparison
from app.api.errors import AppError
from app.db.models import AudioFile, DuplicateReview, Upload

Keep = Literal["new", "existing"]
Reason = Literal["near_duplicate", "chapter_slot_taken"]
Decision = Literal["new", "existing", "both"]


@dataclass(frozen=True)
class Candidate:
    """The facts the recommendation looks at, for one side of a review."""

    quality_score: int
    meets_retail_spec: bool
    uploaded_at: datetime


@dataclass(frozen=True)
class Recommendation:
    keep: Keep
    reason: str


def recommend_keeper(new: Candidate, existing: Candidate) -> Recommendation:
    """Higher quality score wins, then the one that meets the retail spec, then the newer file."""
    if new.quality_score != existing.quality_score:
        keep: Keep = "new" if new.quality_score > existing.quality_score else "existing"
        high, low = sorted((new.quality_score, existing.quality_score), reverse=True)
        return Recommendation(keep, f"Higher quality score ({high}/10 against {low}/10).")
    if new.meets_retail_spec != existing.meets_retail_spec:
        keep = "new" if new.meets_retail_spec else "existing"
        return Recommendation(keep, "Meets the retail audio spec. The other file does not.")
    if new.uploaded_at >= existing.uploaded_at:
        return Recommendation("new", "Same quality. The newer upload is usually the corrected take.")
    return Recommendation("existing", "Same quality. The newer upload is usually the corrected take.")


def same_chapter(a: Upload, b: Upload) -> bool:
    """Both claim the same chapter of the same book, so only one of them can ship."""
    return (
        a.book_id is not None
        and a.chapter_number is not None
        and (a.book_id, a.chapter_number)
        == (
            b.book_id,
            b.chapter_number,
        )
    )


def _candidate(upload: Upload, audio: AudioFile) -> Candidate:
    return Candidate(audio.quality_score, audio.meets_retail_spec, upload.created_at)


@dataclass(frozen=True)
class ReviewView:
    """A review with both uploads and their analysis loaded."""

    review: DuplicateReview
    new: tuple[Upload, AudioFile]
    existing: tuple[Upload, AudioFile]

    @property
    def recommendation(self) -> Recommendation:
        return recommend_keeper(_candidate(*self.new), _candidate(*self.existing))


class ReviewService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # Opening ---------------------------------------------------------------------------------

    async def open(
        self,
        new: Upload,
        new_audio: AudioFile,
        existing: Upload,
        existing_audio: AudioFile,
        reason: Reason,
        similarity: float | None = None,
        comparison: Comparison | None = None,
        match_type: str | None = None,
    ) -> DuplicateReview:
        """Records a review between a waiting upload and an active one. Caller commits.

        `comparison` says where the two recordings differ, for the person deciding.
        """
        recommendation = recommend_keeper(_candidate(new, new_audio), _candidate(existing, existing_audio))
        review = DuplicateReview(
            new_upload_id=new.id,
            existing_upload_id=existing.id,
            reason=reason,
            similarity=round(similarity, 3) if similarity is not None else None,
            recommended_keep=recommendation.keep,
            comparison=comparison.as_dict() if comparison is not None else None,
            match_type=match_type,
        )
        self.session.add(review)
        await self.session.flush()
        return review

    # Reading ---------------------------------------------------------------------------------

    async def list_reviews(self, status: Literal["open", "resolved", "all"]) -> list[ReviewView]:
        stmt = self._select_views()
        if status != "all":
            stmt = stmt.where(DuplicateReview.status == status)
        order = DuplicateReview.created_at if status == "open" else DuplicateReview.created_at.desc()
        rows = await self.session.execute(stmt.order_by(order, DuplicateReview.id))
        return [self._view(row) for row in rows]

    async def get(self, review_id: uuid.UUID) -> ReviewView:
        row = (
            await self.session.execute(self._select_views().where(DuplicateReview.id == review_id))
        ).first()
        if row is None:
            raise AppError(404, "review_not_found", "No review with this id.")
        return self._view(row)

    # Resolving -------------------------------------------------------------------------------

    async def resolve(self, review_id: uuid.UUID, keep: Decision, resolved_by: str | None) -> ReviewView:
        """Applies the decision in one transaction.

        The review row is locked with SELECT ... FOR UPDATE, so two people choosing at the same
        time cannot both win: the second waits, then sees the review is already resolved.
        """
        review = (
            await self.session.execute(
                select(DuplicateReview).where(DuplicateReview.id == review_id).with_for_update()
            )
        ).scalar_one_or_none()
        if review is None:
            raise AppError(404, "review_not_found", "No review with this id.")
        if review.status != "open":
            raise AppError(409, "review_already_resolved", "Someone has already made this choice.")
        new = await self._lock_upload(review.new_upload_id)
        existing = await self._lock_upload(review.existing_upload_id)
        if keep == "both" and same_chapter(new, existing):
            raise AppError(
                409,
                "keep_both_not_allowed",
                "Both files claim the same chapter, and a chapter can only have one file. Keep one of them.",
            )

        if keep == "new":
            await self._make_active(new, retire=existing)
        elif keep == "existing":
            new.status = "rejected"
        else:  # both: a false match between two different chapters
            await self._activate(new)

        review.status = "resolved"
        review.decision = keep
        review.resolved_by = (resolved_by or "").strip() or None
        review.resolved_at = datetime.now(UTC)
        await self.session.flush()
        await self.session.commit()
        return await self.get(review_id)

    async def _make_active(self, new: Upload, retire: Upload) -> None:
        """Makes `new` the chosen file. Retires the file it was compared with and whatever file
        holds its chapter now, then points other open reviews of those files at `new`, so they
        compare against what is live."""
        retired = [retire] if retire.status == "active" else []
        current = await self._active_in_chapter(new)
        if current is not None and current.id != retire.id:
            retired.append(current)
        for upload in retired:
            upload.status = "superseded"
        # Flush first: the partial unique index allows only one active file per chapter.
        await self.session.flush()
        await self._activate(new)

        retired_ids = [upload.id for upload in retired]
        if retired_ids:
            await self.session.execute(
                update(DuplicateReview)
                .where(
                    DuplicateReview.status == "open",
                    DuplicateReview.existing_upload_id.in_(retired_ids),
                    DuplicateReview.new_upload_id != new.id,
                )
                .values(existing_upload_id=new.id)
            )
            await self._refresh_recommendations(new.id)

    async def _activate(self, upload: Upload) -> None:
        """Marks an upload active. Fails cleanly if its chapter got a file in the meantime."""
        try:
            async with self.session.begin_nested():
                upload.status = "active"
                await self.session.flush()
        except IntegrityError as exc:
            upload.status = "pending_review"
            raise AppError(
                409,
                "chapter_taken",
                f"Chapter {upload.chapter_number} already has a file. Settle that chapter's review first.",
            ) from exc

    async def _active_in_chapter(self, upload: Upload) -> Upload | None:
        if upload.book_id is None or upload.chapter_number is None:
            return None
        return (
            await self.session.execute(
                select(Upload)
                .where(
                    Upload.book_id == upload.book_id,
                    Upload.chapter_number == upload.chapter_number,
                    Upload.status == "active",
                    Upload.id != upload.id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()

    async def _refresh_recommendations(self, existing_upload_id: uuid.UUID) -> None:
        for view in await self.list_reviews("open"):
            if view.review.existing_upload_id == existing_upload_id:
                view.review.recommended_keep = view.recommendation.keep

    async def _lock_upload(self, upload_id: uuid.UUID) -> Upload:
        return (
            await self.session.execute(select(Upload).where(Upload.id == upload_id).with_for_update())
        ).scalar_one()

    # Helpers ---------------------------------------------------------------------------------

    @staticmethod
    def _select_views():
        new_u, existing_u = aliased(Upload), aliased(Upload)
        new_a, existing_a = aliased(AudioFile), aliased(AudioFile)
        return (
            select(DuplicateReview, new_u, new_a, existing_u, existing_a)
            .join(new_u, new_u.id == DuplicateReview.new_upload_id)
            .join(new_a, new_a.id == new_u.audio_file_id)
            .join(existing_u, existing_u.id == DuplicateReview.existing_upload_id)
            .join(existing_a, existing_a.id == existing_u.audio_file_id)
            .execution_options(populate_existing=True)
        )

    @staticmethod
    def _view(row) -> ReviewView:
        review, new_u, new_a, existing_u, existing_a = row
        return ReviewView(review=review, new=(new_u, new_a), existing=(existing_u, existing_a))
