"""when an upload last changed status, so old superseded files can be cleaned up

uploads.status_changed_at is set by a trigger whenever the status changes, so no code path can
forget it. Existing rows start from now: a file superseded before this migration gets the full
retention period from today, not from its upload date.

Revision ID: 0017
Revises: 0016
Create Date: 2026-11-29 20:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "uploads",
        sa.Column(
            "status_changed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.execute(
        """
        CREATE FUNCTION uploads_status_changed() RETURNS trigger AS $$
        BEGIN
            NEW.status_changed_at := now();
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER uploads_status_changed
        BEFORE UPDATE OF status ON uploads
        FOR EACH ROW WHEN (OLD.status IS DISTINCT FROM NEW.status)
        EXECUTE FUNCTION uploads_status_changed()
        """
    )
    # The cleanup looks for old superseded and rejected uploads only.
    op.create_index(
        "ix_uploads_retired",
        "uploads",
        ["status_changed_at"],
        postgresql_where=sa.text("status IN ('superseded', 'rejected')"),
    )


def downgrade() -> None:
    op.drop_index("ix_uploads_retired", table_name="uploads")
    op.execute("DROP TRIGGER uploads_status_changed ON uploads")
    op.execute("DROP FUNCTION uploads_status_changed()")
    op.drop_column("uploads", "status_changed_at")
