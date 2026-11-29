"""remove book series

Books are no longer grouped into series: the series table goes, with books.series_id and
books.series_position, their indexes and constraints. Which series a book was in is lost;
the books themselves and their chapters are untouched. Downgrading brings the empty table and
columns back.

Revision ID: 0018
Revises: 0017
Create Date: 2026-11-29 23:50:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SLUG = "~ '^[a-z0-9]+(-[a-z0-9]+)*$'"


def upgrade() -> None:
    op.drop_index("ux_books_series_position", table_name="books")
    op.drop_index("ix_books_series_id", table_name="books")
    # Dropping the columns drops their foreign key and check constraints with them.
    op.drop_column("books", "series_position")
    op.drop_column("books", "series_id")
    op.drop_table("series")


def downgrade() -> None:
    op.create_table(
        "series",
        sa.Column("id", sa.String(64), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(f"id {SLUG}", name=op.f("ck_series_id_slug")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_series")),
    )
    op.add_column("books", sa.Column("series_id", sa.String(64), nullable=True))
    op.add_column("books", sa.Column("series_position", sa.Integer(), nullable=True))
    op.create_foreign_key(
        op.f("fk_books_series_id_series"), "books", "series", ["series_id"], ["id"], ondelete="SET NULL"
    )
    op.create_check_constraint(op.f("ck_books_series_position_positive"), "books", "series_position >= 1")
    op.create_check_constraint(
        op.f("ck_books_position_needs_series"), "books", "series_position IS NULL OR series_id IS NOT NULL"
    )
    op.create_index("ix_books_series_id", "books", ["series_id", "series_position"])
    op.create_index(
        "ux_books_series_position",
        "books",
        ["series_id", "series_position"],
        unique=True,
        postgresql_where=sa.text("series_id IS NOT NULL AND series_position IS NOT NULL"),
    )
