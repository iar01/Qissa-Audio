"""delivery status per book and retailer

One row per book and retailer once the person downloads a package or reports a status: sent,
in review, live, rejected (with the reason) or needs resend, the upload steps ticked off in
the portal, and the history of every change.

Revision ID: 0014
Revises: 0013
Create Date: 2026-11-29 15:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "deliveries",
        sa.Column("id", UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("book_id", sa.String(64), nullable=False),
        sa.Column("retailer", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("steps_done", ARRAY(sa.SmallInteger()), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("history", JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("package_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("package_issues", sa.SmallInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "status IN ('sent', 'in_review', 'live', 'rejected', 'needs_resend')",
            name=op.f("ck_deliveries_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["book_id"], ["books.id"], name=op.f("fk_deliveries_book_id_books"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_deliveries")),
    )
    op.create_index("ux_deliveries_book_retailer", "deliveries", ["book_id", "retailer"], unique=True)


def downgrade() -> None:
    op.drop_index("ux_deliveries_book_retailer", table_name="deliveries")
    op.drop_table("deliveries")
