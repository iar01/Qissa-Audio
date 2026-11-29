"""fuzzy book search with trigrams

pg_trgm compares text by its three-letter pieces, so "hary poter" still finds
"Harry Potter" and "rowlng" finds "J. K. Rowling". It ships with Postgres (contrib), needs
no model or service, and its GIN indexes keep the search fast on a large catalogue.

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-29 05:40:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute("CREATE INDEX ix_books_title_trgm ON books USING gin (lower(title) gin_trgm_ops)")
    op.execute("CREATE INDEX ix_books_author_trgm ON books USING gin (lower(author) gin_trgm_ops)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_books_author_trgm")
    op.execute("DROP INDEX IF EXISTS ix_books_title_trgm")
    # The extension stays: dropping it could break anything else that came to use it.
