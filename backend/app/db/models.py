"""Database tables. The README (Architecture) explains the design.

authors:     writers, with an optional bio and website; books link to one.
books:       a book, created on its own or by its first upload. Holds its chapters' uploads.
audio_files: one row per unique piece of content (unique SHA-256). Holds the analysis.
uploads:     one row per upload attempt, including duplicates, so the history is complete.
audio_levels: loudness, peaks, noise floor and room tone of an audio file (retail checks).
take_features: voice features of an audio file, for finding the same chapter read again.
recordings:  a chapter being recorded in the browser, saved chunk by chunk while it is read.
deliveries:  where a book stands with each retailer: sent, in review, live or rejected.
users:       the people who can sign in.
user_sessions: one row per signed-in browser, keyed by the SHA-256 of its cookie token.
"""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, ClassVar

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    Numeric,
    PrimaryKeyConstraint,
    SmallInteger,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# Predictable constraint names, so migrations stay readable.
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

UPLOAD_STATUSES = ("processing", "active", "pending_review", "superseded", "rejected", "duplicate")
BITRATE_MODES = ("CBR", "VBR", "ABR", "UNKNOWN")
REVIEW_REASONS = ("near_duplicate", "chapter_slot_taken")
REVIEW_STATUSES = ("open", "resolved")
REVIEW_DECISIONS = ("new", "existing", "both")
REVIEW_MATCH_TYPES = ("near", "partial", "retake")
RECORDING_STATUSES = ("recording", "finishing", "finished", "failed")
DELIVERY_STATUSES = ("sent", "in_review", "live", "rejected", "needs_resend")
USER_ROLES = ("admin", "member")


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))


def _created_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


SLUG_CHECK = "~ '^[a-z0-9]+(-[a-z0-9]+)*$'"


class Author(Base):
    """A writer. Books link to one by author_id, made from the name (see catalog.slugify)."""

    __tablename__ = "authors"
    __mapper_args__: ClassVar[dict[str, Any]] = {"eager_defaults": True}
    __table_args__ = (CheckConstraint(f"id {SLUG_CHECK}", name="id_slug"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    bio: Mapped[str | None] = mapped_column(Text)
    website: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = _created_at()


class Book(Base):
    __tablename__ = "books"
    __mapper_args__: ClassVar[dict[str, Any]] = {"eager_defaults": True}
    __table_args__ = (
        CheckConstraint(f"id {SLUG_CHECK}", name="id_slug"),
        Index("ix_books_author", text("lower(author)"), postgresql_where=text("author IS NOT NULL")),
        Index("ix_books_author_id", "author_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    # Null only for books created by an upload that gave no title.
    title: Mapped[str | None] = mapped_column(String(200))
    # The name as shown on the book, and the author record it belongs to.
    author: Mapped[str | None] = mapped_column(String(200))
    author_id: Mapped[str | None] = mapped_column(ForeignKey("authors.id", ondelete="SET NULL"))
    # Cover image file name under <audio_dir>/covers, content-addressed like the audio.
    cover_key: Mapped[str | None] = mapped_column(String(80))
    # Retail metadata, all optional and edited on the book page (creating a book needs a title only).
    narrator: Mapped[str | None] = mapped_column(String(200))
    publisher: Mapped[str | None] = mapped_column(String(200))
    language: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'en'"))
    isbn: Mapped[str | None] = mapped_column(String(17))
    created_at: Mapped[datetime] = _created_at()


class AudioFile(Base):
    __tablename__ = "audio_files"
    # Read server-generated values (id, created_at) back with RETURNING on insert.
    __mapper_args__: ClassVar[dict[str, Any]] = {"eager_defaults": True}
    __table_args__ = (
        CheckConstraint("quality_score BETWEEN 1 AND 10", name="quality_score_range"),
        CheckConstraint(f"bitrate_mode IN {BITRATE_MODES}", name="bitrate_mode_valid"),
        Index("ix_audio_files_duration_s", "duration_s"),
        Index(
            "ux_audio_files_audio_sha256",
            "audio_sha256",
            unique=True,
            postgresql_where=text("audio_sha256 IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    # The audio frames only, without ID3/APE tags (app/analysis/tags.py), so a re-tagged copy is
    # an exact duplicate. Null for a later copy among files stored before this existed.
    audio_sha256: Mapped[str | None] = mapped_column(String(64))
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    duration_s: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False)
    bitrate_kbps: Mapped[int] = mapped_column(Integer, nullable=False)
    bitrate_mode: Mapped[str] = mapped_column(String(8), nullable=False)
    sample_rate_hz: Mapped[int] = mapped_column(Integer, nullable=False)
    channels: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    quality_score: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    quality_issues: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    meets_retail_spec: Mapped[bool] = mapped_column(Boolean, nullable=False)
    # False while the score covers the file format only; true once the sound levels (loudness,
    # peaks, noise floor, room tone) are measured and counted in (app/analysis/quality.py).
    sound_checked: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    raw_metadata: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Chromaprint codes (signed 32-bit). Null when fpcalc was unavailable.
    fingerprint: Mapped[list[int] | None] = mapped_column(ARRAY(Integer))
    created_at: Mapped[datetime] = _created_at()

    uploads: Mapped[list["Upload"]] = relationship(back_populates="audio_file")


class Upload(Base):
    __tablename__ = "uploads"
    __mapper_args__: ClassVar[dict[str, Any]] = {"eager_defaults": True}
    __table_args__ = (
        CheckConstraint(f"status IN {UPLOAD_STATUSES}", name="status_valid"),
        CheckConstraint("chapter_number >= 1", name="chapter_number_positive"),
        CheckConstraint("book_id ~ '^[a-z0-9]+(-[a-z0-9]+)*$'", name="book_id_slug"),
        Index("ix_uploads_created_at", text("created_at DESC")),
        Index("ix_uploads_audio_file_id", "audio_file_id", "created_at"),
        Index("ix_uploads_book_id", "book_id", "created_at", postgresql_where=text("book_id IS NOT NULL")),
        Index("ix_uploads_processing", "created_at", postgresql_where=text("status = 'processing'")),
        Index(
            "ix_uploads_retired",
            "status_changed_at",
            postgresql_where=text("status IN ('superseded', 'rejected')"),
        ),
        # At most one active file per chapter of a book.
        Index(
            "ux_uploads_active_chapter",
            "book_id",
            "chapter_number",
            unique=True,
            postgresql_where=text("status = 'active' AND book_id IS NOT NULL AND chapter_number IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    audio_file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audio_files.id"), nullable=False)
    original_filename: Mapped[str] = mapped_column(Text, nullable=False)
    book_id: Mapped[str | None] = mapped_column(ForeignKey("books.id"))
    book_title: Mapped[str | None] = mapped_column(String(200))
    chapter_number: Mapped[int | None] = mapped_column(Integer)
    chapter_title: Mapped[str | None] = mapped_column(String(200))
    is_duplicate: Mapped[bool] = mapped_column(Boolean, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    is_outlier: Mapped[bool] = mapped_column(Boolean, nullable=False)
    outlier_reason: Mapped[str | None] = mapped_column(Text)
    # The chapter file this one is a longer version of (audio added at the end). Settling it
    # supersedes that file instead of opening a review against it.
    replaces_upload_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("uploads.id", ondelete="SET NULL")
    )
    # Who sent it. Null for uploads made before sign-in existed, or by a deleted user.
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = _created_at()
    # Set by a database trigger whenever the status changes (migration 0017). The cleanup uses it
    # to find files superseded or rejected long ago.
    status_changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    audio_file: Mapped[AudioFile] = relationship(back_populates="uploads")


class DuplicateReview(Base):
    """A "which one to keep" decision between a new upload and the chapter's current file."""

    __tablename__ = "duplicate_reviews"
    __mapper_args__: ClassVar[dict[str, Any]] = {"eager_defaults": True}
    __table_args__ = (
        CheckConstraint(f"reason IN {REVIEW_REASONS}", name="reason_valid"),
        CheckConstraint(f"status IN {REVIEW_STATUSES}", name="status_valid"),
        CheckConstraint("recommended_keep IN ('new', 'existing')", name="recommended_keep_valid"),
        CheckConstraint(f"decision IS NULL OR decision IN {REVIEW_DECISIONS}", name="decision_valid"),
        CheckConstraint("(status = 'open') = (decision IS NULL)", name="decision_matches_status"),
        CheckConstraint(f"match_type IS NULL OR match_type IN {REVIEW_MATCH_TYPES}", name="match_type_valid"),
        Index("ix_duplicate_reviews_open", "created_at", postgresql_where=text("status = 'open'")),
        Index("ix_duplicate_reviews_new_upload_id", "new_upload_id"),
        Index("ix_duplicate_reviews_existing_upload_id", "existing_upload_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    new_upload_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("uploads.id"), nullable=False)
    existing_upload_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("uploads.id"), nullable=False)
    reason: Mapped[str] = mapped_column(String(24), nullable=False)
    similarity: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    recommended_keep: Mapped[str] = mapped_column(String(8), nullable=False)
    # Where the two recordings match and differ: see app/analysis/alignment.py Comparison.as_dict.
    comparison: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # How the files matched: "near" (same recording), "partial" (revised recording) or
    # "retake" (the same text read again, app/analysis/voice.py). Null for a taken chapter slot.
    match_type: Mapped[str | None] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(8), nullable=False, server_default=text("'open'"))
    decision: Mapped[str | None] = mapped_column(String(8))
    resolved_by: Mapped[str | None] = mapped_column(String(100))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created_at()

    new_upload: Mapped[Upload] = relationship(foreign_keys=[new_upload_id])
    existing_upload: Mapped[Upload] = relationship(foreign_keys=[existing_upload_id])


class Recording(Base):
    """A chapter recorded in the browser. Chunks arrive every few seconds while it is read; on
    finish they are joined into one MP3, which becomes an ordinary upload (`upload_id`).

    A recording has one or more segments: each time the narrator comes back to it (after a
    closed tab or a lost connection) the browser starts a new one, because a media stream
    cannot be continued from another session. Segments are joined in order.
    """

    __tablename__ = "recordings"
    __mapper_args__: ClassVar[dict[str, Any]] = {"eager_defaults": True}
    __table_args__ = (
        CheckConstraint(f"status IN {RECORDING_STATUSES}", name="status_valid"),
        CheckConstraint("chapter_number >= 1", name="chapter_number_positive"),
        CheckConstraint("channels IN (1, 2)", name="channels_valid"),
        Index("ix_recordings_book_id", "book_id", "created_at"),
        Index("ix_recordings_finishing", "updated_at", postgresql_where=text("status = 'finishing'")),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    book_id: Mapped[str] = mapped_column(ForeignKey("books.id", ondelete="CASCADE"), nullable=False)
    chapter_number: Mapped[int | None] = mapped_column(Integer)
    chapter_title: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default=text("'recording'"))
    # What the browser records in, e.g. audio/webm;codecs=opus or audio/mp4.
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    channels: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default=text("1"))
    # Recorded time the server holds, as the browser reported it with the latest chunk.
    saved_ms: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    # SHA-256 of the joined MP3, kept so a retried finish finds the upload it already made.
    audio_sha256: Mapped[str | None] = mapped_column(String(64))
    upload_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("uploads.id", ondelete="SET NULL"))
    # A recording that adds to the end of this finished chapter.
    extends_upload_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("uploads.id", ondelete="SET NULL"))
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class RecordingChunk(Base):
    """One piece of a recording, as the browser sent it. The file is at
    <audio_dir>/recordings/<recording_id>/<segment>-<seq>.part until the recording is finished."""

    __tablename__ = "recording_chunks"
    __table_args__ = (
        PrimaryKeyConstraint("recording_id", "segment", "seq", name="pk_recording_chunks"),
        CheckConstraint("segment >= 0 AND seq >= 0", name="position_valid"),
    )

    recording_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("recordings.id", ondelete="CASCADE"), nullable=False
    )
    segment: Mapped[int] = mapped_column(Integer, nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    # Recorded time of the whole recording at the end of this chunk, pauses excluded.
    elapsed_ms: Mapped[int | None] = mapped_column(Integer)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class TakeFeatures(Base):
    """What was said in an audio file, as compact voice features (app/analysis/voice.py).
    Computed once per file and kept, so comparing a new take with a book is fast."""

    __tablename__ = "take_features"

    audio_file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("audio_files.id", ondelete="CASCADE"), primary_key=True
    )
    version: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    speech_seconds: Mapped[Decimal] = mapped_column(Numeric(10, 1), nullable=False)
    # float16 MFCC steps, 13 per 100 ms of speech: about 0.5 MB for a 30-minute chapter.
    steps: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = _created_at()


class AudioLevels(Base):
    """What app/analysis/levels.py measured for an audio file. Measured once and kept."""

    __tablename__ = "audio_levels"

    audio_file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("audio_files.id", ondelete="CASCADE"), primary_key=True
    )
    version: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    peak_db: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    rms_db: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    noise_floor_db: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    head_silence_s: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False)
    tail_silence_s: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False)
    created_at: Mapped[datetime] = _created_at()


class Delivery(Base):
    """A book with one retailer. Uploading happens in the retailer's portal, so the status is
    what the person reports back; `status` is null until they mark the book sent. Ready or not
    ready is not stored: the readiness check works it out from the book as it is now."""

    __tablename__ = "deliveries"
    __mapper_args__: ClassVar[dict[str, Any]] = {"eager_defaults": True}
    __table_args__ = (
        CheckConstraint(f"status IN {DELIVERY_STATUSES}", name="status_valid"),
        Index("ux_deliveries_book_retailer", "book_id", "retailer", unique=True),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    book_id: Mapped[str] = mapped_column(ForeignKey("books.id", ondelete="CASCADE"), nullable=False)
    retailer: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str | None] = mapped_column(String(16))
    # The latest note, for example the reason a retailer gave for a rejection.
    note: Mapped[str | None] = mapped_column(Text)
    # Which of the retailer's upload steps (by index) the person has ticked off.
    steps_done: Mapped[list[int]] = mapped_column(
        ARRAY(SmallInteger), nullable=False, server_default=text("'{}'")
    )
    # Every change, oldest first: {"at", "event", "status", "note", "issues"}.
    history: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    package_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # How many checks failed when the latest package was downloaded (0 when it was ready).
    package_issues: Mapped[int | None] = mapped_column(SmallInteger)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class User(Base):
    """Someone who can sign in. `email` is stored lowercased; `password_hash` is scrypt."""

    __tablename__ = "users"
    __mapper_args__: ClassVar[dict[str, Any]] = {"eager_defaults": True}
    __table_args__ = (
        CheckConstraint(f"role IN {USER_ROLES}", name="role_valid"),
        CheckConstraint("email = lower(email)", name="email_lowercase"),
        Index("ux_users_email", "email", unique=True),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False, server_default="member")
    created_at: Mapped[datetime] = _created_at()
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UserSession(Base):
    """A signed-in browser. The cookie carries a random token and only its SHA-256 is kept here,
    so reading this table does not let anyone sign in."""

    __tablename__ = "user_sessions"
    __table_args__ = (
        Index("ix_user_sessions_user_id", "user_id"),
        Index("ix_user_sessions_expires_at", "expires_at"),
    )

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    created_at: Mapped[datetime] = _created_at()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    user_agent: Mapped[str | None] = mapped_column(String(200))
