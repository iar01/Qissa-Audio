"""Write side for books: create them ahead of any upload, edit them, order their chapters.

Books still appear by themselves when a chapter is uploaded with a new book ID (see
UploadService._ensure_book); this is for planning a book first and for tidying up later.
"""

import re
import unicodedata
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.errors import AppError
from app.db.models import Author, Book, DuplicateReview, Upload

MAX_SLUG = 64


def slugify(value: str) -> str:
    """The same rule as the frontend: "Café: Part II" -> "cafe-part-ii"."""
    ascii_text = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")
    return slug[:MAX_SLUG].rstrip("-")


@dataclass(frozen=True)
class BookInput:
    title: str
    book_id: str | None = None
    author: str | None = None


class Catalog:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # Books ---------------------------------------------------------------------------------

    async def create_book(self, data: BookInput) -> Book:
        book_id = data.book_id or slugify(data.title)
        if not book_id:
            raise AppError(422, "invalid_book_id", "Give the book a title with letters or numbers in it.")
        if await self.session.get(Book, book_id) is not None:
            raise AppError(409, "book_exists", f"A book with the ID '{book_id}' already exists.")
        book = Book(
            id=book_id,
            title=data.title,
            author=data.author,
            author_id=await self.link_author(data.author),
        )
        self.session.add(book)
        await self.session.commit()
        return book

    async def update_book(self, book_id: str, changes: dict[str, Any]) -> Book:
        """Applies only the fields that were sent."""
        book = await self.session.get(Book, book_id, with_for_update=True)
        if book is None:
            raise AppError(404, "book_not_found", f"There is no book with the ID '{book_id}'.")
        if "title" in changes:
            book.title = changes["title"]
        if "author" in changes:
            book.author = changes["author"]
            book.author_id = await self.link_author(changes["author"])
        for name in ("narrator", "publisher", "language", "isbn"):
            if name in changes:
                setattr(book, name, changes[name])
        await self.session.commit()
        return book

    async def link_author(self, name: str | None) -> str | None:
        """The author record for a name, created on first use. Same letters, same author."""
        author_id = slugify(name) if name else ""
        if not author_id:
            return None
        await self.session.execute(
            insert(Author).values(id=author_id, name=name).on_conflict_do_nothing(index_elements=[Author.id])
        )
        return author_id

    async def update_author(self, author_id: str, changes: dict[str, Any]) -> Author:
        """A new spelling of the name is shown on every one of the author's books."""
        author = await self.session.get(Author, author_id)
        if author is None:
            raise AppError(404, "author_not_found", f"There is no author with the ID '{author_id}'.")
        if "name" in changes:
            author.name = changes["name"]
            await self.session.execute(
                update(Book).where(Book.author_id == author_id).values(author=changes["name"])
            )
        if "bio" in changes:
            author.bio = changes["bio"]
        if "website" in changes:
            author.website = changes["website"]
        await self.session.commit()
        return author

    async def restore_previous(self, book_id: str, upload_id: uuid.UUID) -> None:
        """Undoes an addition: the chapter's previous file takes its place again, and the longer
        version is kept as superseded."""
        current = await self.session.get(Upload, upload_id, with_for_update=True)
        if current is None or current.book_id != book_id or current.status != "active":
            raise AppError(404, "chapter_not_found", "This book has no such chapter.")
        previous = (
            await self.session.get(Upload, current.replaces_upload_id, with_for_update=True)
            if current.replaces_upload_id
            else None
        )
        if previous is None or previous.book_id != book_id or previous.status != "superseded":
            raise AppError(409, "no_previous_version", "This chapter has no earlier version to go back to.")
        waiting = await self.session.scalar(
            select(func.count())
            .select_from(DuplicateReview)
            .where(DuplicateReview.existing_upload_id == current.id, DuplicateReview.status == "open")
        )
        if waiting:
            raise AppError(
                409, "book_has_open_decisions", "Settle the waiting choice for this chapter first."
            )
        current.status = "superseded"
        await self.session.flush()
        previous.chapter_number = current.chapter_number
        previous.chapter_title = current.chapter_title
        previous.status = "active"
        await self.session.commit()

    async def rename_chapter(self, book_id: str, upload_id: uuid.UUID, title: str | None) -> None:
        upload = await self.session.get(Upload, upload_id, with_for_update=True)
        if upload is None or upload.book_id != book_id:
            raise AppError(404, "chapter_not_found", "This book has no such chapter.")
        upload.chapter_title = title
        await self.session.commit()

    async def reorder_chapters(self, book_id: str, upload_ids: list[uuid.UUID]) -> None:
        """Renumbers the book's chapters: upload_ids[0] becomes chapter 1.

        Lists every chapter in the book (its active uploads). Refused while a file of the book is
        still being checked or waiting for a choice, because those decisions are tied to a number.
        """
        book = await self.session.get(Book, book_id, with_for_update=True)
        if book is None:
            raise AppError(404, "book_not_found", f"There is no book with the ID '{book_id}'.")
        busy = await self.session.scalar(
            select(func.count())
            .select_from(Upload)
            .where(Upload.book_id == book_id, Upload.status.in_(("processing", "pending_review")))
        )
        if busy:
            raise AppError(
                409,
                "book_has_open_decisions",
                "Settle the waiting choices for this book first, then rearrange its chapters.",
            )
        chapters = (
            await self.session.scalars(
                select(Upload).where(Upload.book_id == book_id, Upload.status == "active").with_for_update()
            )
        ).all()
        by_id = {u.id: u for u in chapters}
        if set(by_id) != set(upload_ids) or len(set(upload_ids)) != len(upload_ids):
            raise AppError(
                422, "order_must_list_every_chapter", "List each chapter of the book exactly once, in order."
            )
        # Clear first, so no two chapters hold the same number halfway through.
        for upload in chapters:
            upload.chapter_number = None
        await self.session.flush()
        for number, upload_id in enumerate(upload_ids, start=1):
            by_id[upload_id].chapter_number = number
        await self.session.commit()
