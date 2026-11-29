import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.analysis.formatting import format_duration
from app.config import Settings
from app.db.models import AudioFile, DuplicateReview, Upload
from app.db.session import get_session
from app.schemas import UploadStatus
from app.services.review_service import ReviewService, ReviewView, same_chapter

router = APIRouter(tags=["reviews"])

ERROR_EXAMPLE = {
    "application/json": {"example": {"error": {"code": "review_already_resolved", "message": "..."}}}
}


class ReviewSideOut(BaseModel):
    upload_id: uuid.UUID
    filename: str
    chapter_number: int | None
    chapter_title: str | None
    status: UploadStatus
    uploaded_at: datetime
    duration_s: float
    duration: str
    is_outlier: bool
    outlier_reason: str | None
    quality_score: int
    meets_retail_spec: bool
    issues: list[str]
    bitrate_kbps: int
    bitrate_mode: str
    sample_rate_hz: int
    channels: int
    size_bytes: int
    audio_url: str


class SegmentOut(BaseModel):
    kind: Literal["same", "changed", "added", "removed"] = Field(
        description="same: in both files. changed: different audio in each. added: only in the new "
        "file. removed: only in the old file."
    )
    old_start: float = Field(description="Seconds into the old file. For 'added', where it was inserted.")
    old_end: float
    new_start: float = Field(description="Seconds into the new file. For 'removed', where it was cut.")
    new_end: float


class ComparisonOut(BaseModel):
    match_ratio: float = Field(description="Audio the files share, over their average length: 0 to 1.")
    old_coverage: float = Field(description="Share of the old file that is also in the new one.")
    new_coverage: float = Field(description="Share of the new file that is also in the old one.")
    old_seconds: float
    new_seconds: float
    segments: list[SegmentOut] = Field(description="The files in order. Empty when they share nothing.")


class ReviewOut(BaseModel):
    review_id: uuid.UUID
    status: Literal["open", "resolved"]
    reason: Literal["near_duplicate", "chapter_slot_taken"]
    similarity: float | None
    match_type: Literal["near", "partial", "retake"] | None = Field(
        description="For near duplicates: 'near' is the same recording, 'partial' is a revised version,"
        " 'retake' is the same text read again (a new recording); that check is experimental, so"
        " its similarity is a score to listen against, not a probability."
    )
    comparison: ComparisonOut | None = Field(
        description="Where the two files match and differ. Null when either has no fingerprint."
    )
    book_id: str | None
    book_title: str | None
    chapter_number: int | None
    recommended_keep: Literal["new", "existing"]
    recommendation_reason: str
    can_keep_both: bool
    decision: Literal["new", "existing", "both"] | None
    resolved_by: str | None
    resolved_at: datetime | None
    created_at: datetime
    new: ReviewSideOut
    existing: ReviewSideOut


class ResolveIn(BaseModel):
    keep: Literal["new", "existing", "both"] = Field(description="Which file stays as the chapter's file.")
    resolved_by: str | None = Field(
        default=None, max_length=100, description="Free text until there are logins."
    )


def _side(upload: Upload, audio: AudioFile) -> ReviewSideOut:
    seconds = float(audio.duration_s)
    return ReviewSideOut(
        upload_id=upload.id,
        filename=upload.original_filename,
        chapter_number=upload.chapter_number,
        chapter_title=upload.chapter_title,
        status=upload.status,
        uploaded_at=upload.created_at,
        duration_s=seconds,
        duration=format_duration(seconds),
        is_outlier=upload.is_outlier,
        outlier_reason=upload.outlier_reason,
        quality_score=audio.quality_score,
        meets_retail_spec=audio.meets_retail_spec,
        issues=list(audio.quality_issues),
        bitrate_kbps=audio.bitrate_kbps,
        bitrate_mode=audio.bitrate_mode,
        sample_rate_hz=audio.sample_rate_hz,
        channels=audio.channels,
        size_bytes=audio.size_bytes,
        audio_url=f"/api/uploads/{upload.id}/audio",
    )


def _out(view: ReviewView, settings: Settings) -> ReviewOut:
    review = view.review
    new_upload, _ = view.new
    existing_upload, _ = view.existing
    recommendation = view.recommendation
    similarity = float(review.similarity) if review.similarity is not None else None
    match_type = review.match_type
    if match_type is None and similarity is not None:
        match_type = "near" if similarity >= settings.near_duplicate_threshold else "partial"
    return ReviewOut(
        review_id=review.id,
        status=review.status,
        reason=review.reason,
        similarity=similarity,
        match_type=match_type,
        comparison=ComparisonOut.model_validate(review.comparison) if review.comparison else None,
        book_id=new_upload.book_id,
        book_title=new_upload.book_title or existing_upload.book_title,
        chapter_number=new_upload.chapter_number,
        # The stored value is what the person saw; recompute only the wording.
        recommended_keep=review.recommended_keep,
        recommendation_reason=recommendation.reason,
        can_keep_both=not same_chapter(new_upload, existing_upload),
        decision=review.decision,
        resolved_by=review.resolved_by,
        resolved_at=review.resolved_at,
        created_at=review.created_at,
        new=_side(*view.new),
        existing=_side(*view.existing),
    )


@router.get("/reviews", response_model=list[ReviewOut], summary="Which-one-to-keep decisions")
async def list_reviews(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    status: Annotated[Literal["open", "resolved", "all"], Query()] = "open",
) -> list[ReviewOut]:
    """Open reviews come oldest first (a queue); resolved ones newest first."""
    settings = request.app.state.settings
    return [_out(view, settings) for view in await ReviewService(session).list_reviews(status)]


class ReviewSummaryOut(BaseModel):
    open: int = Field(description="Decisions waiting for a person.")
    processing: int = Field(description="Uploads whose background check has not finished yet.")


@router.get("/reviews/summary", response_model=ReviewSummaryOut, summary="Counts for the header badge")
async def review_summary(session: Annotated[AsyncSession, Depends(get_session)]) -> ReviewSummaryOut:
    open_count = await session.scalar(
        select(func.count()).select_from(DuplicateReview).where(DuplicateReview.status == "open")
    )
    processing = await session.scalar(
        select(func.count()).select_from(Upload).where(Upload.status == "processing")
    )
    return ReviewSummaryOut(open=open_count or 0, processing=processing or 0)


@router.get(
    "/reviews/{review_id}",
    response_model=ReviewOut,
    summary="Both uploads side by side, with the recommendation",
    responses={404: {"description": "Unknown review", "content": ERROR_EXAMPLE}},
)
async def get_review(
    review_id: uuid.UUID, request: Request, session: Annotated[AsyncSession, Depends(get_session)]
) -> ReviewOut:
    return _out(await ReviewService(session).get(review_id), request.app.state.settings)


@router.post(
    "/reviews/{review_id}/resolve",
    response_model=ReviewOut,
    summary="Choose which file to keep",
    responses={
        404: {"description": "Unknown review", "content": ERROR_EXAMPLE},
        409: {
            "description": "Already resolved, keep both not allowed, or chapter taken",
            "content": ERROR_EXAMPLE,
        },
    },
)
async def resolve_review(
    review_id: uuid.UUID,
    body: ResolveIn,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ReviewOut:
    """**new**: the new file becomes the chapter's file; the old one is kept as `superseded`.
    **existing**: the new file is kept as `rejected`. **both**: only for near-duplicates in
    different chapters. Files are never deleted. **409** if already resolved, if keep both is
    asked for one chapter, or if the chapter got another file in the meantime.
    """
    view = await ReviewService(session).resolve(review_id, body.keep, body.resolved_by)
    new_upload, _ = view.new
    await request.app.state.events.publish(
        "review.resolved",
        review_id=str(view.review.id),
        book_id=new_upload.book_id,
        chapter_number=new_upload.chapter_number,
        decision=view.review.decision,
    )
    return _out(view, request.app.state.settings)
