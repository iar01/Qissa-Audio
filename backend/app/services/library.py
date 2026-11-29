"""Read side: books, their chapters, and where a chapter's audio file lives."""

import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.db.models import AudioFile, Author, Book, DuplicateReview, Upload
from app.storage import LocalStorage

# How close a search has to be to a title or author (pg_trgm word similarity, 0 to 1). 0.4
# lets "hary poter" find "Harry Potter" and a dropped letter in a name still match, while
# unrelated words score near 0.
FUZZY_MATCH = 0.4

# A book shows its chosen chapters plus any waiting for a "which one to keep" choice.
VISIBLE_STATUSES = ("active", "pending_review")


@dataclass(frozen=True)
class BookSummary:
    book_id: str
    title: str | None
    author: str | None
    author_id: str | None
    cover_key: str | None
    narrator: str | None
    publisher: str | None
    language: str
    isbn: str | None
    chapter_count: int
    total_duration_s: float
    needs_attention: int
    pending_reviews: int
    next_chapter_number: int
    created_at: datetime
    last_upload_at: datetime | None


def _chapter_stats():
    """Per-book counts over the chapters a book shows, as a subquery keyed by book_id."""
    active = Upload.status == "active"
    problem = active & ((AudioFile.meets_retail_spec.is_(False)) | Upload.is_outlier.is_(True))
    # Numbers already used, including files still being checked, so a new batch starts after them.
    numbered = Upload.status.in_((*VISIBLE_STATUSES, "processing"))
    return (
        select(
            Upload.book_id.label("book_id"),
            func.count().filter(active).label("chapter_count"),
            func.coalesce(func.sum(AudioFile.duration_s).filter(active), 0).label("total_duration_s"),
            func.count().filter(problem).label("needs_attention"),
            func.count().filter(Upload.status == "pending_review").label("pending_reviews"),
            func.max(Upload.chapter_number).filter(numbered).label("last_chapter"),
            func.max(Upload.created_at).filter(Upload.status.in_(VISIBLE_STATUSES)).label("last_upload_at"),
        )
        .join(AudioFile, AudioFile.id == Upload.audio_file_id)
        .where(Upload.book_id.is_not(None))
        .group_by(Upload.book_id)
        .subquery()
    )


BookSort = Literal["recent", "title", "created"]


def _like(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


async def list_books(
    session: AsyncSession,
    *,
    book_id: str | None = None,
    query: str | None = None,
    author: str | None = None,
    author_id: str | None = None,
    sort: BookSort = "recent",
) -> list[BookSummary]:
    """Every matching book (see book_page). For an author or one book: lists that are small by
    nature."""
    books, _ = await book_page(
        session,
        book_id=book_id,
        query=query,
        author=author,
        author_id=author_id,
        sort=sort,
    )
    return books


async def book_page(
    session: AsyncSession,
    *,
    book_id: str | None = None,
    query: str | None = None,
    author: str | None = None,
    author_id: str | None = None,
    sort: BookSort = "recent",
    limit: int | None = None,
    offset: int = 0,
) -> tuple[list[BookSummary], int]:
    """Books, including ones with no chapters yet, and how many match in all.

    With a limit, only that many from `offset` on, in the same order (offset paging: the order
    is by computed values such as the latest upload, which a cursor could not follow cheaply).

    sort: "recent" (latest upload, or creation for a book with none), "title" (A to Z) or
    "created" (newest book first).
    query matches the title, author or book ID; author matches the author exactly (any case).
    """
    stats = _chapter_stats()
    stmt = select(Book, stats).outerjoin(stats, stats.c.book_id == Book.id)
    order = _order(sort, stats)
    if book_id is not None:
        stmt = stmt.where(Book.id == book_id)
    if author_id is not None:
        stmt = stmt.where(Book.author_id == author_id)
    if author and author.strip():
        stmt = stmt.where(func.lower(Book.author) == author.strip().lower())
    if query and query.strip():
        text = query.strip().lower()
        pattern = _like(text)
        # Closeness to the title or the author, whichever is better. Exact pieces still match
        # through ILIKE; misspellings match through the trigram score. Best matches first.
        score = func.greatest(
            func.word_similarity(text, func.lower(func.coalesce(Book.title, ""))),
            func.word_similarity(text, func.lower(func.coalesce(Book.author, ""))),
        )
        stmt = stmt.where(
            or_(
                Book.title.ilike(pattern),
                Book.author.ilike(pattern),
                Book.id.ilike(pattern),
                score >= FUZZY_MATCH,
            )
        )
        order = [score.desc(), *order]
    if limit is None:
        found = [_summary(row[0], row) for row in await session.execute(stmt.order_by(*order))]
        return found, len(found)
    # The total over every match, counted in the same query as the page.
    stmt = stmt.add_columns(func.count().over().label("total_matches"))
    rows = (await session.execute(stmt.order_by(*order).limit(limit).offset(offset))).all()
    if not rows:  # past the end (or nothing matches): count without the page
        total = 0 if offset == 0 else await session.scalar(select(func.count()).select_from(stmt.subquery()))
        return [], total or 0
    return [_summary(row[0], row) for row in rows], rows[0].total_matches


def _order(sort: BookSort, stats) -> list:
    if sort == "title":
        return [func.lower(func.coalesce(Book.title, Book.id)), Book.id]
    if sort == "created":
        return [Book.created_at.desc(), Book.id]
    return [func.coalesce(stats.c.last_upload_at, Book.created_at).desc(), Book.id]


def _summary(book: Book, row: Any) -> BookSummary:
    return BookSummary(
        book_id=book.id,
        title=book.title,
        author=book.author,
        author_id=book.author_id,
        cover_key=book.cover_key,
        narrator=book.narrator,
        publisher=book.publisher,
        language=book.language,
        isbn=book.isbn,
        chapter_count=row.chapter_count or 0,
        total_duration_s=float(row.total_duration_s or 0),
        needs_attention=row.needs_attention or 0,
        pending_reviews=row.pending_reviews or 0,
        next_chapter_number=(row.last_chapter or 0) + 1,
        created_at=book.created_at,
        last_upload_at=row.last_upload_at,
    )


async def get_book(session: AsyncSession, book_id: str) -> BookSummary | None:
    found = await list_books(session, book_id=book_id)
    return found[0] if found else None


@dataclass(frozen=True)
class AuthorSummary:
    author: Author
    book_count: int


async def list_authors(session: AsyncSession) -> list[AuthorSummary]:
    """Authors with at least one book, A to Z."""
    count = func.count(Book.id)
    rows = await session.execute(
        select(Author, count.label("book_count"))
        .join(Book, Book.author_id == Author.id)
        .group_by(Author.id)
        .order_by(func.lower(Author.name))
    )
    return [AuthorSummary(author, book_count) for author, book_count in rows]


async def get_author(session: AsyncSession, author_id: str) -> tuple[Author, list[BookSummary]] | None:
    author = await session.get(Author, author_id)
    if author is None:
        return None
    return author, await list_books(session, author_id=author_id, sort="title")


@dataclass(frozen=True)
class BookChapter:
    upload: Upload
    audio: AudioFile
    # For a chapter waiting for a choice: the open review, why it was opened, and the chapter
    # it was matched against.
    review_id: uuid.UUID | None
    review_reason: str | None
    match_type: str | None
    other: Upload | None


async def book_chapters(session: AsyncSession, book_id: str) -> list[BookChapter]:
    """Chapters in reading order: by chapter number, unnumbered last, then by upload time."""
    other = aliased(Upload)
    rows = await session.execute(
        select(
            Upload, AudioFile, DuplicateReview.id, DuplicateReview.reason, DuplicateReview.match_type, other
        )
        .join(AudioFile, AudioFile.id == Upload.audio_file_id)
        .outerjoin(
            DuplicateReview,
            (DuplicateReview.new_upload_id == Upload.id) & (DuplicateReview.status == "open"),
        )
        .outerjoin(other, other.id == DuplicateReview.existing_upload_id)
        .where(Upload.book_id == book_id, Upload.status.in_(VISIBLE_STATUSES))
        .order_by(Upload.chapter_number.asc().nulls_last(), Upload.status, Upload.created_at)
    )
    return [BookChapter(*row) for row in rows]


async def audio_path(
    session: AsyncSession, storage: LocalStorage, upload_id: uuid.UUID
) -> tuple[Path, str] | None:
    """The stored file for an upload, and the filename the narrator gave it."""
    row = (
        await session.execute(
            select(AudioFile.storage_key, Upload.original_filename)
            .join(Upload, Upload.audio_file_id == AudioFile.id)
            .where(Upload.id == upload_id)
        )
    ).first()
    if row is None:
        return None
    return storage.path_for(row.storage_key), row.original_filename
