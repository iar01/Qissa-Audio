import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.schemas import UploadOut
from app.services.history import History, StatusFilter

router = APIRouter(tags=["history"])

BOOK_ID_PATTERN = r"^[a-z0-9]+(-[a-z0-9]+)*$"


class UploadPage(BaseModel):
    items: list[UploadOut]
    next_cursor: str | None = Field(description="Pass as `cursor` for the next page. Null on the last page.")


@router.get("/uploads", response_model=UploadPage, summary="Upload history, newest first")
async def list_uploads(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    book_id: Annotated[str | None, Query(max_length=64, pattern=BOOK_ID_PATTERN)] = None,
    status: Annotated[StatusFilter, Query()] = "all",
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> UploadPage:
    """Every upload attempt, including duplicates and files that were not kept, each with the
    same analysis the upload returned."""
    items, next_cursor = await History(session, request.app.state.settings).page(
        book_id, status, limit, cursor
    )
    return UploadPage(items=items, next_cursor=next_cursor)


@router.get(
    "/uploads/{upload_id}",
    response_model=UploadOut,
    summary="One upload's full result",
    responses={404: {"description": "Unknown upload"}},
)
async def get_upload(
    upload_id: uuid.UUID, request: Request, session: Annotated[AsyncSession, Depends(get_session)]
) -> UploadOut:
    return await History(session, request.app.state.settings).one(upload_id)
