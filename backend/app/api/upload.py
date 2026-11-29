from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Request, Response, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app import metrics
from app.api.errors import AppError
from app.db.session import get_session
from app.schemas import UploadOut
from app.services.processing import processed_event
from app.services.upload_service import UploadFields, UploadService
from app.storage import LocalStorage

router = APIRouter(tags=["upload"])

BOOK_ID_PATTERN = r"^[a-z0-9]+(-[a-z0-9]+)*$"

ERROR_EXAMPLE = {"application/json": {"example": {"error": {"code": "not_mp3", "message": "..."}}}}


def _clean(value: str | None) -> str | None:
    value = (value or "").strip()
    return value or None


@router.post(
    "/upload",
    response_model=UploadOut,
    status_code=status.HTTP_201_CREATED,
    summary="Upload one chapter MP3 and get its analysis",
    responses={
        200: {
            "description": "Exact duplicate of an earlier upload. Nothing new is stored.",
            "model": UploadOut,
        },
        400: {"description": "Not a valid MP3, or empty", "content": ERROR_EXAMPLE},
        413: {"description": "Larger than MAX_UPLOAD_MB", "content": ERROR_EXAMPLE},
        401: {"description": "Not signed in", "content": ERROR_EXAMPLE},
        422: {"description": "Invalid form field", "content": ERROR_EXAMPLE},
        429: {"description": "Too many uploads this minute; see Retry-After", "content": ERROR_EXAMPLE},
    },
)
async def upload_chapter(
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
    file: Annotated[UploadFile, File(description="The chapter as an MP3 file.")],
    book_id: Annotated[
        str | None,
        Form(max_length=64, pattern=BOOK_ID_PATTERN, description="Lowercase slug, e.g. the-silent-river"),
    ] = None,
    book_title: Annotated[str | None, Form(max_length=200)] = None,
    chapter_number: Annotated[int | None, Form(ge=1)] = None,
    chapter_title: Annotated[str | None, Form(max_length=200)] = None,
    allow_other_book: Annotated[
        bool,
        Form(
            description="Add the file to this book even if the same audio is already in another"
            " book (an omnibus edition, shared credits). Without it such a file is reported as a"
            " duplicate and not added."
        ),
    ] = False,
) -> UploadOut:
    """Stores the file and returns duration, outlier flag, quality score and duplicate check.

    Returns **201** for new content and **200** for an exact duplicate (filename and tags
    ignored). Duplicates are found across every book; `duplicate.original_book_id` says where
    the original is. Audio a book shares with another on purpose is sent with
    `allow_other_book=true` and becomes a chapter of this book too (201), stored once.

    New content for a book comes back with `status: "processing"`: the near-duplicate check and
    the chapter decision run in the background worker, and `upload.processed` on
    `GET /api/events` says when they are done (or poll `GET /api/uploads/{id}`).
    """
    settings = request.app.state.settings
    service = UploadService(
        session, LocalStorage(settings.audio_dir), settings, request.app.state.fingerprinter
    )
    try:
        outcome = await service.handle(
            file.file,
            UploadFields(
                filename=file.filename or "upload.mp3",
                book_id=_clean(book_id),
                book_title=_clean(book_title),
                chapter_number=chapter_number,
                chapter_title=_clean(chapter_title),
                uploaded_by=request.state.user.id,
                allow_other_book=allow_other_book,
            ),
        )
    except AppError as exc:
        metrics.UPLOADS.labels(exc.code).inc()
        raise
    metrics.UPLOADS.labels("created" if outcome.created else "duplicate").inc()
    if not outcome.created:
        response.status_code = status.HTTP_200_OK
    if not outcome.needs_processing:
        return outcome.body

    upload_id = outcome.body.upload_id
    if settings.inline_jobs:
        # Tests and single-process setups: do the background step now and return its result.
        settled = await service.settle(upload_id)
        if settled is not None:
            await request.app.state.events.publish("upload.processed", **processed_event(settled))
            return UploadService.to_out(settled.upload, settled.audio, None, settled.near, settled.review)
        return outcome.body
    await request.app.state.jobs.enqueue(upload_id)
    return outcome.body
