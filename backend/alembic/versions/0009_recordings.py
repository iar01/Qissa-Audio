"""chapters recorded in the browser

A recording is saved while the narrator reads: the browser sends a chunk every few seconds,
and each chunk is a row here plus a file on the audio volume. Finishing joins the chunks
into one MP3 that goes through the normal upload checks.

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-29 08:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "recordings",
        sa.Column("id", UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("book_id", sa.String(64), nullable=False),
        sa.Column("chapter_number", sa.Integer(), nullable=True),
        sa.Column("chapter_title", sa.String(200), nullable=True),
        sa.Column("status", sa.String(12), server_default=sa.text("'recording'"), nullable=False),
        sa.Column("mime_type", sa.String(100), nullable=False),
        sa.Column("channels", sa.SmallInteger(), server_default=sa.text("1"), nullable=False),
        sa.Column("saved_ms", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("audio_sha256", sa.String(64), nullable=True),
        sa.Column("upload_id", UUID(as_uuid=True), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "status IN ('recording', 'finishing', 'finished', 'failed')",
            name=op.f("ck_recordings_status_valid"),
        ),
        sa.CheckConstraint("chapter_number >= 1", name=op.f("ck_recordings_chapter_number_positive")),
        sa.CheckConstraint("channels IN (1, 2)", name=op.f("ck_recordings_channels_valid")),
        sa.ForeignKeyConstraint(
            ["book_id"], ["books.id"], name=op.f("fk_recordings_book_id_books"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["upload_id"], ["uploads.id"], name=op.f("fk_recordings_upload_id_uploads"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recordings")),
    )
    op.create_index("ix_recordings_book_id", "recordings", ["book_id", "created_at"])
    op.create_index(
        "ix_recordings_finishing",
        "recordings",
        ["updated_at"],
        postgresql_where=sa.text("status = 'finishing'"),
    )
    op.create_table(
        "recording_chunks",
        sa.Column("recording_id", UUID(as_uuid=True), nullable=False),
        sa.Column("segment", sa.Integer(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("segment >= 0 AND seq >= 0", name=op.f("ck_recording_chunks_position_valid")),
        sa.ForeignKeyConstraint(
            ["recording_id"],
            ["recordings.id"],
            name=op.f("fk_recording_chunks_recording_id_recordings"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("recording_id", "segment", "seq", name=op.f("pk_recording_chunks")),
    )


def downgrade() -> None:
    op.drop_table("recording_chunks")
    op.drop_index("ix_recordings_finishing", table_name="recordings")
    op.drop_index("ix_recordings_book_id", table_name="recordings")
    op.drop_table("recordings")
