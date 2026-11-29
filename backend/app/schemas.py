"""Response models. The frontend mirrors these in frontend/lib/types.ts."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

UploadStatus = Literal["processing", "active", "pending_review", "superseded", "rejected", "duplicate"]
MatchType = Literal["exact", "near", "partial", "retake"]


class DurationOut(BaseModel):
    seconds: float = Field(examples=[1834.6])
    formatted: str = Field(examples=["30:34"])
    is_outlier: bool
    outlier_reason: str | None = None


class SignalsOut(BaseModel):
    bitrate_kbps: int
    bitrate_mode: Literal["CBR", "VBR", "ABR", "UNKNOWN"]
    sample_rate_hz: int
    channels: int
    mpeg_version: str
    layer: int
    size_bytes: int


class QualityOut(BaseModel):
    score: int = Field(ge=1, le=10)
    meets_retail_spec: bool
    issues: list[str]
    # False: the score covers the file format only; the sound levels are measured in the
    # background step for chapters of a book, and the score is then updated.
    sound_checked: bool = False
    signals: SignalsOut


class DuplicateOut(BaseModel):
    is_duplicate: bool
    match_type: MatchType | None = None
    similarity: float | None = None
    original_upload_id: uuid.UUID | None = None
    original_filename: str | None = None
    original_uploaded_at: datetime | None = None
    original_chapter_number: int | None = Field(
        default=None, description="The chapter it matches, if numbered."
    )
    original_chapter_title: str | None = None
    # The book the original is in. Exact copies are found across books; one meant for another
    # book as well can be sent again with allow_other_book=true.
    original_book_id: str | None = None
    original_book_title: str | None = None


class ReviewOut(BaseModel):
    required: bool
    review_id: uuid.UUID | None = None
    reason: Literal["near_duplicate", "chapter_slot_taken"] | None = None
    recommended_keep: Literal["new", "existing"] | None = None


class UploadOut(BaseModel):
    upload_id: uuid.UUID
    filename: str
    book_id: str | None
    book_title: str | None
    chapter_number: int | None
    chapter_title: str | None
    uploaded_at: datetime
    status: UploadStatus
    sha256: str
    duration: DurationOut
    quality: QualityOut
    duplicate: DuplicateOut
    review: ReviewOut
