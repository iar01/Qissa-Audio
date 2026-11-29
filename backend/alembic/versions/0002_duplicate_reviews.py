"""duplicate reviews

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-29 03:20:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "duplicate_reviews",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("new_upload_id", sa.UUID(), nullable=False),
        sa.Column("existing_upload_id", sa.UUID(), nullable=False),
        sa.Column("reason", sa.String(length=24), nullable=False),
        sa.Column("similarity", sa.Numeric(precision=4, scale=3), nullable=True),
        sa.Column("recommended_keep", sa.String(length=8), nullable=False),
        sa.Column("status", sa.String(length=8), server_default=sa.text("'open'"), nullable=False),
        sa.Column("decision", sa.String(length=8), nullable=True),
        sa.Column("resolved_by", sa.String(length=100), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "reason IN ('near_duplicate', 'chapter_slot_taken')",
            name=op.f("ck_duplicate_reviews_reason_valid"),
        ),
        sa.CheckConstraint("status IN ('open', 'resolved')", name=op.f("ck_duplicate_reviews_status_valid")),
        sa.CheckConstraint(
            "recommended_keep IN ('new', 'existing')",
            name=op.f("ck_duplicate_reviews_recommended_keep_valid"),
        ),
        sa.CheckConstraint(
            "decision IS NULL OR decision IN ('new', 'existing', 'both')",
            name=op.f("ck_duplicate_reviews_decision_valid"),
        ),
        sa.CheckConstraint(
            "(status = 'open') = (decision IS NULL)",
            name=op.f("ck_duplicate_reviews_decision_matches_status"),
        ),
        sa.ForeignKeyConstraint(
            ["new_upload_id"], ["uploads.id"], name=op.f("fk_duplicate_reviews_new_upload_id_uploads")
        ),
        sa.ForeignKeyConstraint(
            ["existing_upload_id"],
            ["uploads.id"],
            name=op.f("fk_duplicate_reviews_existing_upload_id_uploads"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_duplicate_reviews")),
    )
    op.create_index(
        "ix_duplicate_reviews_open",
        "duplicate_reviews",
        ["created_at"],
        unique=False,
        postgresql_where=sa.text("status = 'open'"),
    )
    op.create_index(
        "ix_duplicate_reviews_new_upload_id", "duplicate_reviews", ["new_upload_id"], unique=False
    )
    op.create_index(
        "ix_duplicate_reviews_existing_upload_id", "duplicate_reviews", ["existing_upload_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_duplicate_reviews_existing_upload_id", table_name="duplicate_reviews")
    op.drop_index("ix_duplicate_reviews_new_upload_id", table_name="duplicate_reviews")
    op.drop_index(
        "ix_duplicate_reviews_open",
        table_name="duplicate_reviews",
        postgresql_where=sa.text("status = 'open'"),
    )
    op.drop_table("duplicate_reviews")
