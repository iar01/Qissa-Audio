"""retail metadata and audio levels

Books get the details retailers ask for (narrator, publisher, language, ISBN), all optional so
creating a book still takes only a title. audio_levels keeps each file's peak, average level,
noise floor and room tone (app/analysis/levels.py) for the readiness check.

Revision ID: 0011
Revises: 0010
Create Date: 2026-11-29 10:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("books", sa.Column("narrator", sa.String(200), nullable=True))
    op.add_column("books", sa.Column("publisher", sa.String(200), nullable=True))
    op.add_column(
        "books", sa.Column("language", sa.String(16), server_default=sa.text("'en'"), nullable=False)
    )
    op.add_column("books", sa.Column("isbn", sa.String(17), nullable=True))
    op.create_table(
        "audio_levels",
        sa.Column("audio_file_id", UUID(as_uuid=True), nullable=False),
        sa.Column("version", sa.SmallInteger(), nullable=False),
        sa.Column("peak_db", sa.Numeric(6, 2), nullable=False),
        sa.Column("rms_db", sa.Numeric(6, 2), nullable=False),
        sa.Column("noise_floor_db", sa.Numeric(6, 2), nullable=False),
        sa.Column("head_silence_s", sa.Numeric(8, 2), nullable=False),
        sa.Column("tail_silence_s", sa.Numeric(8, 2), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["audio_file_id"],
            ["audio_files.id"],
            name=op.f("fk_audio_levels_audio_file_id_audio_files"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("audio_file_id", name=op.f("pk_audio_levels")),
    )


def downgrade() -> None:
    op.drop_table("audio_levels")
    op.drop_column("books", "isbn")
    op.drop_column("books", "language")
    op.drop_column("books", "publisher")
    op.drop_column("books", "narrator")
