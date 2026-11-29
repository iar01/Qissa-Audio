"""recording checkpoints

Each chunk keeps the recorded time at its end, as the browser reported it. With it the server
knows how far a recording is saved without a gap (its checkpoint), can say which stretch was
lost when a chunk never arrived, and can play back the last seconds before the narrator
continues.

Revision ID: 0012
Revises: 0011
Create Date: 2026-11-29 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("recording_chunks", sa.Column("elapsed_ms", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("recording_chunks", "elapsed_ms")
