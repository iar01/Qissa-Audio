"""processing status for uploads waiting on the background worker

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-29 04:10:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_STATUSES = "('active', 'pending_review', 'superseded', 'rejected', 'duplicate')"
NEW_STATUSES = "('processing', 'active', 'pending_review', 'superseded', 'rejected', 'duplicate')"


def upgrade() -> None:
    op.drop_constraint(op.f("ck_uploads_status_valid"), "uploads", type_="check")
    op.create_check_constraint(op.f("ck_uploads_status_valid"), "uploads", f"status IN {NEW_STATUSES}")
    # The worker's sweep looks for uploads stuck in processing.
    op.create_index(
        "ix_uploads_processing",
        "uploads",
        ["created_at"],
        unique=False,
        postgresql_where=sa.text("status = 'processing'"),
    )


def downgrade() -> None:
    op.drop_index(
        "ix_uploads_processing", table_name="uploads", postgresql_where=sa.text("status = 'processing'")
    )
    op.execute("UPDATE uploads SET status = 'pending_review' WHERE status = 'processing'")
    op.drop_constraint(op.f("ck_uploads_status_valid"), "uploads", type_="check")
    op.create_check_constraint(op.f("ck_uploads_status_valid"), "uploads", f"status IN {OLD_STATUSES}")
