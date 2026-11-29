"""books and series as their own records

Until now a book existed only as the book_id on its uploads. Books (and series of books) now
have rows of their own, so a book can be created before any chapter exists, edited, and given
a place in a series. Existing book_ids are copied into books with their latest title.

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-29 04:40:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SLUG = "~ '^[a-z0-9]+(-[a-z0-9]+)*$'"


def upgrade() -> None:
    op.create_table(
        "series",
        sa.Column("id", sa.String(64), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(f"id {SLUG}", name=op.f("ck_series_id_slug")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_series")),
    )
    op.create_table(
        "books",
        sa.Column("id", sa.String(64), nullable=False),
        sa.Column("title", sa.String(200), nullable=True),
        sa.Column("author", sa.String(200), nullable=True),
        sa.Column("series_id", sa.String(64), nullable=True),
        sa.Column("series_position", sa.Integer(), nullable=True),
        sa.Column("cover_key", sa.String(80), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(f"id {SLUG}", name=op.f("ck_books_id_slug")),
        sa.CheckConstraint("series_position >= 1", name=op.f("ck_books_series_position_positive")),
        sa.CheckConstraint(
            "series_position IS NULL OR series_id IS NOT NULL", name=op.f("ck_books_position_needs_series")
        ),
        sa.ForeignKeyConstraint(
            ["series_id"], ["series.id"], name=op.f("fk_books_series_id_series"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_books")),
    )
    op.create_index("ix_books_series_id", "books", ["series_id", "series_position"])
    op.create_index(
        "ix_books_author",
        "books",
        [sa.text("lower(author)")],
        postgresql_where=sa.text("author IS NOT NULL"),
    )
    op.create_index(
        "ux_books_series_position",
        "books",
        ["series_id", "series_position"],
        unique=True,
        postgresql_where=sa.text("series_id IS NOT NULL AND series_position IS NOT NULL"),
    )

    # One book per book_id already used, titled with the most recent title given for it.
    op.execute(
        """
        INSERT INTO books (id, title, created_at)
        SELECT book_id,
               (array_agg(book_title ORDER BY created_at DESC) FILTER (WHERE book_title IS NOT NULL))[1],
               min(created_at)
        FROM uploads
        WHERE book_id IS NOT NULL
        GROUP BY book_id
        """
    )
    op.create_foreign_key(op.f("fk_uploads_book_id_books"), "uploads", "books", ["book_id"], ["id"])


def downgrade() -> None:
    op.drop_constraint(op.f("fk_uploads_book_id_books"), "uploads", type_="foreignkey")
    op.drop_index("ux_books_series_position", table_name="books")
    op.drop_index("ix_books_author", table_name="books")
    op.drop_index("ix_books_series_id", table_name="books")
    op.drop_table("books")
    op.drop_table("series")
