"""where two recordings in a review match and differ

A review now stores the comparison behind it: how much audio the files share, and the
stretches that are the same, changed, added or removed, with times in each file.
Reviews opened before this have none, and the page shows them as before.

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-29 05:20:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("duplicate_reviews", sa.Column("comparison", JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("duplicate_reviews", "comparison")
