import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, Path, Query, Request, Response, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

from app.analysis.formatting import format_duration
from app.api.errors import AppError
from app.api.paging import Limit, Offset, page_headers
from app.db.models import Book
from app.db.session import get_session
from app.schemas import MatchType, UploadStatus
from app.services import library
from app.services.bookinfo import LANGUAGES, normalize_isbn
from app.services.catalog import BookInput, Catalog
from app.services.covers import MAX_COVER_BYTES, CoverStorage, media_type, sniff
from app.services.deletion import Deletion
from app.storage import LocalStorage

router = APIRouter(tags=["books"])

BOOK_ID_PATTERN = r"^[a-z0-9]+(-[a-z0-9]+)*$"
ERROR_EXAMPLE = {"application/json": {"example": {"error": {"code": "book_not_found", "message": "..."}}}}


class BookOut(BaseModel):
    book_id: str
    title: str | None
    author: str | None
    author_id: str | None = Field(description="Links to GET /api/authors/{author_id}.")
    cover_url: str | None = Field(description="Changes whenever the cover changes, so it can be cached.")
    narrator: str | None
    publisher: str | None
    language: str = Field(description="BCP 47 code, e.g. en or en-GB.")
    isbn: str | None
    chapter_count: int
    total_duration_s: float
    total_duration: str
    needs_attention: int
    pending_reviews: int
    next_chapter_number: int = Field(description="The chapter number a new upload should start at.")
    created_at: datetime
    last_upload_at: datetime | None


class ChapterMatchOut(BaseModel):
    """The chapter a file waiting for a choice was matched against."""

    upload_id: uuid.UUID
    chapter_number: int | None
    chapter_title: str | None
    filename: str
    reason: Literal["near_duplicate", "chapter_slot_taken"]
    match_type: MatchType | None


class ChapterOut(BaseModel):
    upload_id: uuid.UUID
    chapter_number: int | None
    chapter_title: str | None
    filename: str
    status: UploadStatus
    duration_s: float
    duration: str
    quality_score: int
    meets_retail_spec: bool
    issues: list[str]
    is_outlier: bool
    outlier_reason: str | None
    uploaded_at: datetime
    audio_url: str
    review_id: uuid.UUID | None
    matches: ChapterMatchOut | None = Field(
        default=None, description="For a file waiting for a choice: the chapter it was matched against."
    )
    replaces_upload_id: uuid.UUID | None = Field(
        default=None,
        description="The earlier version this chapter grew from (audio added at its end), restorable.",
    )


class BookDetailOut(BookOut):
    chapters: list[ChapterOut]


Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Text200 = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
Slug = Annotated[str, StringConstraints(max_length=64, pattern=BOOK_ID_PATTERN)]


class BookIn(BaseModel):
    title: Title
    book_id: Slug | None = Field(default=None, description="Made from the title when left out.")
    author: Text200 | None = None


Language = Literal["en", "ur", "ar", "hi", "es", "fr", "de", "pt", "zh", "tr"]  # see bookinfo.LANGUAGES
Isbn = Annotated[str, StringConstraints(strip_whitespace=True, max_length=30)]


class BookPatch(BaseModel):
    """Send only what changes."""

    title: Title | None = None
    author: Text200 | None = None
    narrator: Text200 | None = None
    publisher: Text200 | None = None
    language: Language | None = None
    isbn: Isbn | None = None


class LanguageOut(BaseModel):
    code: str = Field(description="BCP 47, stored on the book and sent to retailers.")
    name: str


@router.get("/languages", response_model=list[LanguageOut], summary="The languages a book can be in")
async def list_languages() -> list[LanguageOut]:
    return [LanguageOut(code=code, name=name) for code, name in LANGUAGES.items()]


def book_out(book: library.BookSummary) -> BookOut:
    return BookOut(**_book_fields(book))


def _book_fields(book: library.BookSummary) -> dict[str, Any]:
    return {
        "book_id": book.book_id,
        "title": book.title,
        "author": book.author,
        "author_id": book.author_id,
        "cover_url": f"/api/books/{book.book_id}/cover?v={book.cover_key[:12]}" if book.cover_key else None,
        "narrator": book.narrator,
        "publisher": book.publisher,
        "language": book.language,
        "isbn": book.isbn,
        "chapter_count": book.chapter_count,
        "total_duration_s": book.total_duration_s,
        "total_duration": format_duration(book.total_duration_s),
        "needs_attention": book.needs_attention,
        "pending_reviews": book.pending_reviews,
        "next_chapter_number": book.next_chapter_number,
        "created_at": book.created_at,
        "last_upload_at": book.last_upload_at,
    }


def _empty_text(value: str | None) -> str | None:
    return value or None


@router.get("/books", response_model=list[BookOut], summary="Every book, including ones with no chapters yet")
async def list_books(
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
    q: Annotated[str | None, Query(max_length=200, description="Part of a title, author or book ID")] = None,
    author: Annotated[str | None, Query(max_length=200, description="Exact author name, any case")] = None,
    author_id: Annotated[str | None, Query(max_length=64)] = None,
    sort: Annotated[library.BookSort, Query()] = "recent",
    limit: Limit = 100,
    offset: Offset = 0,
) -> list[BookOut]:
    """**recent**: latest upload first (a new book with no chapters counts from its creation).
    **title**: A to Z. **created**: newest book first.

    One page of `limit` books; `X-Total-Count` says how many match in all."""
    books, total = await library.book_page(
        session, query=q, author=author, author_id=author_id, sort=sort, limit=limit, offset=offset
    )
    page_headers(request, response, total=total, limit=limit, offset=offset)
    return [book_out(book) for book in books]


@router.post(
    "/books",
    response_model=BookOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a book before uploading its chapters",
    responses={409: {"description": "The book ID is taken", "content": ERROR_EXAMPLE}},
)
async def create_book(
    body: BookIn, request: Request, session: Annotated[AsyncSession, Depends(get_session)]
) -> BookOut:
    book = await Catalog(session).create_book(
        BookInput(
            title=body.title,
            book_id=body.book_id,
            author=_empty_text(body.author),
        )
    )
    await request.app.state.events.publish("book.changed", book_id=book.id)
    return book_out(await _summary_or_404(session, book.id))


@router.get("/books/{book_id}", response_model=BookDetailOut, summary="A book and its chapters, in order")
async def get_book(
    book_id: Annotated[str, Path(max_length=64, pattern=BOOK_ID_PATTERN)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> BookDetailOut:
    summary = await _summary_or_404(session, book_id)
    rows = await library.book_chapters(session, book_id)
    chapters = [_chapter_out(row) for row in rows]
    return BookDetailOut(**_book_fields(summary), chapters=chapters)


def _chapter_out(row: library.BookChapter) -> ChapterOut:
    upload, audio, other = row.upload, row.audio, row.other
    return ChapterOut(
        upload_id=upload.id,
        chapter_number=upload.chapter_number,
        chapter_title=upload.chapter_title,
        filename=upload.original_filename,
        status=upload.status,
        duration_s=float(audio.duration_s),
        duration=format_duration(float(audio.duration_s)),
        quality_score=audio.quality_score,
        meets_retail_spec=audio.meets_retail_spec,
        issues=list(audio.quality_issues),
        is_outlier=upload.is_outlier,
        outlier_reason=upload.outlier_reason,
        uploaded_at=upload.created_at,
        audio_url=f"/api/uploads/{upload.id}/audio",
        review_id=row.review_id,
        replaces_upload_id=upload.replaces_upload_id,
        matches=ChapterMatchOut(
            upload_id=other.id,
            chapter_number=other.chapter_number,
            chapter_title=other.chapter_title,
            filename=other.original_filename,
            reason=row.review_reason,  # type: ignore[arg-type]
            match_type=row.match_type,  # type: ignore[arg-type]
        )
        if other is not None and row.review_reason
        else None,
    )


@router.patch(
    "/books/{book_id}",
    response_model=BookOut,
    summary="Edit a book's details",
    responses={404: {"description": "Unknown book", "content": ERROR_EXAMPLE}},
)
async def update_book(
    book_id: Annotated[str, Path(max_length=64, pattern=BOOK_ID_PATTERN)],
    body: BookPatch,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> BookOut:
    changes = body.model_dump(exclude_unset=True)
    if "title" in changes and changes["title"] is None:
        raise AppError(422, "title_required", "A book needs a title.")
    if "author" in changes:
        changes["author"] = _empty_text(changes["author"])
    for name in ("narrator", "publisher", "isbn"):
        if name in changes:
            changes[name] = _empty_text(changes[name])
    if changes.get("isbn"):
        changes["isbn"] = normalize_isbn(changes["isbn"])
    if "language" in changes and not changes["language"]:
        raise AppError(422, "language_required", "A book needs a language.")
    await Catalog(session).update_book(book_id, changes)
    await request.app.state.events.publish("book.changed", book_id=book_id)
    return book_out(await _summary_or_404(session, book_id))


@router.put(
    "/books/{book_id}/cover",
    response_model=BookOut,
    summary="Set the book's cover image (JPEG, PNG or WebP, up to 5 MB)",
    responses={
        400: {"description": "Not a JPEG, PNG or WebP image", "content": ERROR_EXAMPLE},
        404: {"description": "Unknown book", "content": ERROR_EXAMPLE},
        413: {"description": "Larger than 5 MB", "content": ERROR_EXAMPLE},
    },
)
async def set_cover(
    book_id: Annotated[str, Path(max_length=64, pattern=BOOK_ID_PATTERN)],
    file: Annotated[UploadFile, File(description="The cover image.")],
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> BookOut:
    book = await session.get(Book, book_id)
    if book is None:
        raise AppError(404, "book_not_found", f"There is no book with the ID '{book_id}'.")
    data = await file.read(MAX_COVER_BYTES + 1)
    if len(data) > MAX_COVER_BYTES:
        raise AppError(413, "cover_too_large", "The cover is larger than 5 MB.")
    ext = sniff(data)
    if ext is None:
        raise AppError(400, "not_an_image", "The cover must be a JPEG, PNG or WebP image.")
    book.cover_key = await CoverStorage(request.app.state.settings.audio_dir).save(data, ext)
    await session.commit()
    await request.app.state.events.publish("book.changed", book_id=book_id)
    return book_out(await _summary_or_404(session, book_id))


@router.delete("/books/{book_id}/cover", response_model=BookOut, summary="Remove the book's cover")
async def remove_cover(
    book_id: Annotated[str, Path(max_length=64, pattern=BOOK_ID_PATTERN)],
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> BookOut:
    book = await session.get(Book, book_id)
    if book is None:
        raise AppError(404, "book_not_found", f"There is no book with the ID '{book_id}'.")
    book.cover_key = None  # the image file stays; another book may use the same one
    await session.commit()
    await request.app.state.events.publish("book.changed", book_id=book_id)
    return book_out(await _summary_or_404(session, book_id))


@router.get(
    "/books/{book_id}/cover",
    response_class=FileResponse,
    summary="The book's cover image",
    responses={200: {"content": {"image/jpeg": {}, "image/png": {}, "image/webp": {}}}, 404: {}},
)
async def get_cover(
    book_id: Annotated[str, Path(max_length=64, pattern=BOOK_ID_PATTERN)],
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> FileResponse:
    book = await session.get(Book, book_id)
    path = (
        CoverStorage(request.app.state.settings.audio_dir).path_for(book.cover_key)
        if book and book.cover_key
        else None
    )
    if path is None or not path.is_file():
        raise AppError(404, "cover_not_found", "This book has no cover.")
    # The URL carries the image's hash, so browsers may keep it for a year.
    return FileResponse(
        path,
        media_type=media_type(path.name),
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


class ChapterOrderIn(BaseModel):
    upload_ids: list[uuid.UUID] = Field(min_length=1, description="Every chapter of the book, first to last.")


@router.put(
    "/books/{book_id}/chapters/order",
    response_model=BookDetailOut,
    summary="Rearrange a book's chapters; they are renumbered from 1",
    responses={
        404: {"description": "Unknown book", "content": ERROR_EXAMPLE},
        409: {"description": "A file of the book is waiting for a choice", "content": ERROR_EXAMPLE},
        422: {"description": "The list does not match the book's chapters", "content": ERROR_EXAMPLE},
    },
)
async def reorder_chapters(
    book_id: Annotated[str, Path(max_length=64, pattern=BOOK_ID_PATTERN)],
    body: ChapterOrderIn,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> BookDetailOut:
    await Catalog(session).reorder_chapters(book_id, body.upload_ids)
    await request.app.state.events.publish("book.changed", book_id=book_id)
    return await get_book(book_id, session)


class ChapterPatch(BaseModel):
    chapter_title: Text200 | None = Field(description="Empty or null removes the title.")


@router.patch(
    "/books/{book_id}/chapters/{upload_id}",
    response_model=BookDetailOut,
    summary="Rename a chapter",
    responses={404: {"description": "Unknown book or chapter", "content": ERROR_EXAMPLE}},
)
async def rename_chapter(
    book_id: Annotated[str, Path(max_length=64, pattern=BOOK_ID_PATTERN)],
    upload_id: uuid.UUID,
    body: ChapterPatch,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> BookDetailOut:
    """Works for any file of the book, including one waiting for a choice."""
    await Catalog(session).rename_chapter(book_id, upload_id, _empty_text(body.chapter_title))
    await request.app.state.events.publish("book.changed", book_id=book_id)
    return await get_book(book_id, session)


@router.post(
    "/books/{book_id}/chapters/{upload_id}/restore-previous",
    response_model=BookDetailOut,
    summary="Undo an addition: bring back the chapter's earlier version",
    responses={
        404: {"description": "Unknown book or chapter", "content": ERROR_EXAMPLE},
        409: {"description": "No earlier version, or a choice is waiting", "content": ERROR_EXAMPLE},
    },
)
async def restore_previous(
    book_id: Annotated[str, Path(max_length=64, pattern=BOOK_ID_PATTERN)],
    upload_id: uuid.UUID,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> BookDetailOut:
    """The longer version is kept as superseded, in the upload history."""
    await Catalog(session).restore_previous(book_id, upload_id)
    await request.app.state.events.publish("book.changed", book_id=book_id)
    return await get_book(book_id, session)


def _deletion(request: Request, session: AsyncSession) -> Deletion:
    audio_dir = request.app.state.settings.audio_dir
    return Deletion(session, LocalStorage(audio_dir), CoverStorage(audio_dir))


@router.delete(
    "/books/{book_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a book with all its chapters, for good",
    responses={
        404: {"description": "Unknown book", "content": ERROR_EXAMPLE},
        409: {"description": "A file of the book is still being checked", "content": ERROR_EXAMPLE},
    },
)
async def delete_book(
    book_id: Annotated[str, Path(max_length=64, pattern=BOOK_ID_PATTERN)],
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    """Removes the book, every upload made to it and their reviews. Audio files no other book
    uses are deleted from disk. This cannot be undone."""
    await _deletion(request, session).delete_book(book_id)
    await request.app.state.events.publish("book.changed", book_id=book_id)


@router.delete(
    "/books/{book_id}/chapters/{upload_id}",
    response_model=BookDetailOut,
    summary="Delete one chapter, for good; later chapters move up a number",
    responses={
        404: {"description": "Unknown book or chapter", "content": ERROR_EXAMPLE},
        409: {"description": "Still being checked, or waiting for a choice", "content": ERROR_EXAMPLE},
    },
)
async def delete_chapter(
    book_id: Annotated[str, Path(max_length=64, pattern=BOOK_ID_PATTERN)],
    upload_id: uuid.UUID,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> BookDetailOut:
    """Removes the upload and, if no other upload uses it, its audio file. **409** while the
    file is being checked or is part of an open "which one to keep" review."""
    await _deletion(request, session).delete_chapter(book_id, upload_id)
    await request.app.state.events.publish("book.changed", book_id=book_id)
    return await get_book(book_id, session)


async def _summary_or_404(session: AsyncSession, book_id: str) -> library.BookSummary:
    summary = await library.get_book(session, book_id)
    if summary is None:
        raise AppError(404, "book_not_found", f"There is no book with the ID '{book_id}'.")
    return summary


@router.get(
    "/uploads/{upload_id}/audio",
    response_class=FileResponse,
    summary="Stream an uploaded chapter for playback",
    responses={200: {"content": {"audio/mpeg": {}}}, 404: {"description": "Unknown upload"}},
)
async def stream_audio(
    upload_id: uuid.UUID,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> FileResponse:
    """Supports HTTP Range requests, so the browser can seek without downloading the whole file."""
    storage = LocalStorage(request.app.state.settings.audio_dir)
    found = await library.audio_path(session, storage, upload_id)
    if found is None or not found[0].is_file():
        raise AppError(404, "audio_not_found", "No audio file for this upload.")
    path, filename = found
    return FileResponse(path, media_type="audio/mpeg", filename=filename, content_disposition_type="inline")
