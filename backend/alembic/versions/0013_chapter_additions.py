"""adding to the end of a chapter

A recording can extend a finished chapter (recordings.extends_upload_id). When it is done, the
chapter's audio and the new part are joined into a new upload that replaces the chapter
(uploads.replaces_upload_id): the old upload is kept, superseded, so the addition can be undone.

Revision ID: 0013
Revises: 0012
Create Date: 2026-11-29 13:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("uploads", sa.Column("replaces_upload_id", UUID(as_uuid=True), nullable=True))
    op.create_foreign_key(
        op.f("fk_uploads_replaces_upload_id_uploads"),
        "uploads",
        "uploads",
        ["replaces_upload_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column("recordings", sa.Column("extends_upload_id", UUID(as_uuid=True), nullable=True))
    op.create_foreign_key(
        op.f("fk_recordings_extends_upload_id_uploads"),
        "recordings",
        "uploads",
        ["extends_upload_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("fk_recordings_extends_upload_id_uploads"), "recordings", type_="foreignkey")
    op.drop_column("recordings", "extends_upload_id")
    op.drop_constraint(op.f("fk_uploads_replaces_upload_id_uploads"), "uploads", type_="foreignkey")
    op.drop_column("uploads", "replaces_upload_id")
