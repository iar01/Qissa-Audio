from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.books import BOOK_ID_PATTERN, ERROR_EXAMPLE, BookOut, Title, book_out
from app.api.errors import AppError
from app.db.models import Author
from app.db.session import get_session
from app.services import library
from app.services.catalog import Catalog

router = APIRouter(tags=["authors"])

Bio = Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)]
Website = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=300, pattern=r"^(https?://\S+)?$")
]
AuthorId = Annotated[str, Path(max_length=64, pattern=BOOK_ID_PATTERN)]


class AuthorOut(BaseModel):
    author_id: str
    name: str
    bio: str | None
    website: str | None
    book_count: int


class AuthorDetailOut(AuthorOut):
    books: list[BookOut] = Field(description="A to Z by title.")


class AuthorPatch(BaseModel):
    name: Title | None = None
    bio: Bio | None = None
    website: Website | None = Field(default=None, description="Starts with http:// or https://.")


def _out(author: Author, book_count: int) -> AuthorOut:
    return AuthorOut(
        author_id=author.id, name=author.name, bio=author.bio, website=author.website, book_count=book_count
    )


@router.get("/authors", response_model=list[AuthorOut], summary="Authors with at least one book, A to Z")
async def list_authors(session: Annotated[AsyncSession, Depends(get_session)]) -> list[AuthorOut]:
    return [_out(a.author, a.book_count) for a in await library.list_authors(session)]


async def _detail_or_404(session: AsyncSession, author_id: str) -> AuthorDetailOut:
    found = await library.get_author(session, author_id)
    if found is None:
        raise AppError(404, "author_not_found", f"There is no author with the ID '{author_id}'.")
    author, books = found
    return AuthorDetailOut(**_out(author, len(books)).model_dump(), books=[book_out(b) for b in books])


@router.get(
    "/authors/{author_id}",
    response_model=AuthorDetailOut,
    summary="An author's details and books",
    responses={404: {"description": "Unknown author", "content": ERROR_EXAMPLE}},
)
async def get_author(
    author_id: AuthorId, session: Annotated[AsyncSession, Depends(get_session)]
) -> AuthorDetailOut:
    return await _detail_or_404(session, author_id)


@router.patch(
    "/authors/{author_id}",
    response_model=AuthorDetailOut,
    summary="Edit an author's name, bio or website",
    responses={404: {"description": "Unknown author", "content": ERROR_EXAMPLE}},
)
async def update_author(
    author_id: AuthorId,
    body: AuthorPatch,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> AuthorDetailOut:
    changes = body.model_dump(exclude_unset=True)
    if "name" in changes and changes["name"] is None:
        raise AppError(422, "name_required", "An author needs a name.")
    for key in ("bio", "website"):
        if key in changes:
            changes[key] = changes[key] or None
    await Catalog(session).update_author(author_id, changes)
    await request.app.state.events.publish("book.changed", book_id=None, author_id=author_id)
    return await _detail_or_404(session, author_id)
