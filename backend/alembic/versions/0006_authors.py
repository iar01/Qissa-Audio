"""authors as their own records, with a bio and website

Books keep the author's name as typed and gain author_id, the author record it belongs to.
Existing names are turned into authors here; names that differ only in case or punctuation
("Amna Rafiq", "amna rafiq") become one author.

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-29 04:55:00
"""

import re
import unicodedata
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _slugify(value: str) -> str:
    # A copy of app.services.catalog.slugify, so this migration never changes with the app.
    ascii_text = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")[:64].rstrip("-")


def upgrade() -> None:
    op.create_table(
        "authors",
        sa.Column("id", sa.String(64), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("bio", sa.Text(), nullable=True),
        sa.Column("website", sa.String(300), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("id ~ '^[a-z0-9]+(-[a-z0-9]+)*$'", name=op.f("ck_authors_id_slug")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_authors")),
    )
    op.add_column("books", sa.Column("author_id", sa.String(64), nullable=True))
    op.create_foreign_key(
        op.f("fk_books_author_id_authors"), "books", "authors", ["author_id"], ["id"], ondelete="SET NULL"
    )
    op.create_index("ix_books_author_id", "books", ["author_id"])

    conn = op.get_bind()
    names = conn.execute(sa.text("SELECT DISTINCT author FROM books WHERE author IS NOT NULL")).scalars()
    seen: set[str] = set()
    for name in names:
        author_id = _slugify(name)
        if not author_id:
            continue
        if author_id not in seen:
            seen.add(author_id)
            conn.execute(
                sa.text("INSERT INTO authors (id, name) VALUES (:id, :name) ON CONFLICT DO NOTHING"),
                {"id": author_id, "name": name},
            )
        conn.execute(
            sa.text("UPDATE books SET author_id = :id WHERE author = :name"), {"id": author_id, "name": name}
        )


def downgrade() -> None:
    op.drop_index("ix_books_author_id", table_name="books")
    op.drop_constraint(op.f("fk_books_author_id_authors"), "books", type_="foreignkey")
    op.drop_column("books", "author_id")
    op.drop_table("authors")
