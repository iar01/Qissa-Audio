"""finding the same chapter read again

take_features keeps each audio file's voice features (app/analysis/voice.py), so a new take
is compared with a book's chapters without decoding them again. duplicate_reviews.match_type
records how a review's files matched; before this it was worked out from the similarity,
which cannot tell a re-recorded take from a revised recording.

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-29 09:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "take_features",
        sa.Column("audio_file_id", UUID(as_uuid=True), nullable=False),
        sa.Column("version", sa.SmallInteger(), nullable=False),
        sa.Column("speech_seconds", sa.Numeric(10, 1), nullable=False),
        sa.Column("steps", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["audio_file_id"],
            ["audio_files.id"],
            name=op.f("fk_take_features_audio_file_id_audio_files"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("audio_file_id", name=op.f("pk_take_features")),
    )
    op.add_column("duplicate_reviews", sa.Column("match_type", sa.String(8), nullable=True))
    op.create_check_constraint(
        op.f("ck_duplicate_reviews_match_type_valid"),
        "duplicate_reviews",
        "match_type IS NULL OR match_type IN ('near', 'partial', 'retake')",
    )
    # Earlier reviews: the type their similarity stood for (0.95 was the near-duplicate line).
    op.execute(
        "UPDATE duplicate_reviews"
        " SET match_type = CASE WHEN similarity >= 0.95 THEN 'near' ELSE 'partial' END"
        " WHERE similarity IS NOT NULL"
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_duplicate_reviews_match_type_valid"), "duplicate_reviews", type_="check")
    op.drop_column("duplicate_reviews", "match_type")
    op.drop_table("take_features")
