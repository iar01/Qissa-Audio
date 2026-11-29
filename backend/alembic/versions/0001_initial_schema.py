"""initial schema

Revision ID: 0001
Revises:
Create Date: 2026-11-28 21:30:59.487752
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "audio_files",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("duration_s", sa.Numeric(precision=10, scale=3), nullable=False),
        sa.Column("bitrate_kbps", sa.Integer(), nullable=False),
        sa.Column("bitrate_mode", sa.String(length=8), nullable=False),
        sa.Column("sample_rate_hz", sa.Integer(), nullable=False),
        sa.Column("channels", sa.SmallInteger(), nullable=False),
        sa.Column("quality_score", sa.SmallInteger(), nullable=False),
        sa.Column(
            "quality_issues",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("meets_retail_spec", sa.Boolean(), nullable=False),
        sa.Column("raw_metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "bitrate_mode IN ('CBR', 'VBR', 'ABR', 'UNKNOWN')", name=op.f("ck_audio_files_bitrate_mode_valid")
        ),
        sa.CheckConstraint("quality_score BETWEEN 1 AND 10", name=op.f("ck_audio_files_quality_score_range")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audio_files")),
        sa.UniqueConstraint("sha256", name=op.f("uq_audio_files_sha256")),
    )
    op.create_index("ix_audio_files_duration_s", "audio_files", ["duration_s"], unique=False)
    op.create_table(
        "uploads",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("audio_file_id", sa.UUID(), nullable=False),
        sa.Column("original_filename", sa.Text(), nullable=False),
        sa.Column("book_id", sa.String(length=64), nullable=True),
        sa.Column("book_title", sa.String(length=200), nullable=True),
        sa.Column("chapter_number", sa.Integer(), nullable=True),
        sa.Column("chapter_title", sa.String(length=200), nullable=True),
        sa.Column("is_duplicate", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("is_outlier", sa.Boolean(), nullable=False),
        sa.Column("outlier_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("book_id ~ '^[a-z0-9]+(-[a-z0-9]+)*$'", name=op.f("ck_uploads_book_id_slug")),
        sa.CheckConstraint(
            "status IN ('active', 'pending_review', 'superseded', 'rejected', 'duplicate')",
            name=op.f("ck_uploads_status_valid"),
        ),
        sa.CheckConstraint("chapter_number >= 1", name=op.f("ck_uploads_chapter_number_positive")),
        sa.ForeignKeyConstraint(
            ["audio_file_id"], ["audio_files.id"], name=op.f("fk_uploads_audio_file_id_audio_files")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_uploads")),
    )
    op.create_index("ix_uploads_audio_file_id", "uploads", ["audio_file_id", "created_at"], unique=False)
    op.create_index(
        "ix_uploads_book_id",
        "uploads",
        ["book_id", "created_at"],
        unique=False,
        postgresql_where=sa.text("book_id IS NOT NULL"),
    )
    op.create_index("ix_uploads_created_at", "uploads", [sa.literal_column("created_at DESC")], unique=False)
    op.create_index(
        "ux_uploads_active_chapter",
        "uploads",
        ["book_id", "chapter_number"],
        unique=True,
        postgresql_where=sa.text("status = 'active' AND book_id IS NOT NULL AND chapter_number IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "ux_uploads_active_chapter",
        table_name="uploads",
        postgresql_where=sa.text("status = 'active' AND book_id IS NOT NULL AND chapter_number IS NOT NULL"),
    )
    op.drop_index("ix_uploads_created_at", table_name="uploads")
    op.drop_index("ix_uploads_book_id", table_name="uploads", postgresql_where=sa.text("book_id IS NOT NULL"))
    op.drop_index("ix_uploads_audio_file_id", table_name="uploads")
    op.drop_table("uploads")
    op.drop_index("ix_audio_files_duration_s", table_name="audio_files")
    op.drop_table("audio_files")
