"""Recording chapters in the browser. See app/services/recordings.py for how saving works."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Request, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.background import BackgroundTask

from app.analysis.encode import EncodeError
from app.api.errors import AppError
from app.db.session import get_session
from app.services.recordings import RecordingService, RecordingState, finish_recording
from app.storage import LocalStorage

router = APIRouter(tags=["recordings"])

BOOK_ID_PATTERN = r"^[a-z0-9]+(-[a-z0-9]+)*$"
ERROR_EXAMPLE = {
    "application/json": {"example": {"error": {"code": "recording_not_found", "message": "..."}}}
}

RecordingStatus = Literal["recording", "finishing", "finished", "failed"]


class SegmentOut(BaseModel):
    segment: int
    chunks: int = Field(description="Chunks the server holds for this segment.")
    bytes: int
    saved_chunks: int = Field(description="Chunks from the first with none missing: the usable part.")
    complete: bool = Field(description="False when a chunk is missing before the last one.")


class RecordingOut(BaseModel):
    recording_id: uuid.UUID
    book_id: str
    chapter_number: int | None
    chapter_title: str | None
    status: RecordingStatus
    mime_type: str
    channels: int
    saved_seconds: float = Field(description="Recorded time the server holds.")
    checkpoint_seconds: float = Field(
        description="Recorded time saved with no gap; a new session continues here."
    )
    has_gaps: bool = Field(description="A chunk never arrived. POST .../trim keeps what comes before it.")
    lost_seconds: float = Field(description="Recorded time after a gap, which trimming drops.")
    total_bytes: int
    segments: list[SegmentOut]
    next_segment: int = Field(description="The segment a new browser session records into.")
    upload_id: uuid.UUID | None = Field(description="The chapter upload this became, once finished.")
    extends_upload_id: uuid.UUID | None = Field(
        description="The finished chapter this adds to: the new audio is joined after it."
    )
    error: str | None
    created_at: datetime
    updated_at: datetime


class RecordingIn(BaseModel):
    book_id: Annotated[str, StringConstraints(max_length=64, pattern=BOOK_ID_PATTERN)]
    mime_type: Annotated[str, StringConstraints(min_length=1, max_length=100)]
    channels: Literal[1, 2] = 1
    chapter_number: int | None = Field(default=None, ge=1)
    chapter_title: Annotated[str | None, StringConstraints(strip_whitespace=True, max_length=200)] = None
    extends_upload_id: uuid.UUID | None = Field(
        default=None,
        description="Add to the end of this finished chapter. Its number and title are used.",
    )


class FinishIn(BaseModel):
    chunks_per_segment: list[Annotated[int, Field(ge=0)]] = Field(
        description="How many chunks the browser sent for each segment, from segment 0.", max_length=1000
    )
    elapsed_ms: int | None = Field(default=None, ge=0)


def _out(state: RecordingState) -> RecordingOut:
    r = state.recording
    return RecordingOut(
        recording_id=r.id,
        book_id=r.book_id,
        chapter_number=r.chapter_number,
        chapter_title=r.chapter_title,
        status=r.status,  # type: ignore[arg-type]
        mime_type=r.mime_type,
        channels=r.channels,
        saved_seconds=round(r.saved_ms / 1000, 1),
        total_bytes=state.total_bytes,
        checkpoint_seconds=round(state.checkpoint_ms / 1000, 1),
        has_gaps=state.has_gaps,
        lost_seconds=round(state.lost_ms / 1000, 1),
        segments=[
            SegmentOut(
                segment=s.segment,
                chunks=s.chunks,
                bytes=s.bytes,
                saved_chunks=s.saved_chunks,
                complete=s.complete,
            )
            for s in state.segments
        ],
        next_segment=state.next_segment,
        upload_id=r.upload_id,
        extends_upload_id=r.extends_upload_id,
        error=r.error,
        created_at=r.created_at,
        updated_at=r.updated_at,
    )


def _service(request: Request, session: AsyncSession) -> RecordingService:
    return RecordingService(session, request.app.state.settings)


@router.post(
    "/recordings",
    response_model=RecordingOut,
    status_code=status.HTTP_201_CREATED,
    summary="Start recording a chapter of a book",
    responses={404: {"description": "Unknown book", "content": ERROR_EXAMPLE}},
)
async def start_recording(
    body: RecordingIn, request: Request, session: Annotated[AsyncSession, Depends(get_session)]
) -> RecordingOut:
    state = await _service(request, session).create(
        body.book_id,
        body.mime_type,
        body.channels,
        body.chapter_number,
        body.chapter_title or None,
        body.extends_upload_id,
    )
    return _out(state)


@router.get(
    "/recordings",
    response_model=list[RecordingOut],
    summary="A book's recordings that are not finished yet, newest first",
)
async def list_recordings(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    book_id: Annotated[str, Query(max_length=64, pattern=BOOK_ID_PATTERN)],
) -> list[RecordingOut]:
    return [_out(s) for s in await _service(request, session).list_for_book(book_id)]


class RecordingPatch(BaseModel):
    chapter_title: Annotated[str | None, StringConstraints(strip_whitespace=True, max_length=200)] = Field(
        description="Empty or null removes the title."
    )


@router.patch(
    "/recordings/{recording_id}",
    response_model=RecordingOut,
    summary="Name the chapter, before, during or after recording",
    responses={409: {"description": "The chapter is being saved right now", "content": ERROR_EXAMPLE}},
)
async def rename_recording(
    recording_id: uuid.UUID,
    body: RecordingPatch,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> RecordingOut:
    """Once the recording is a chapter, the chapter is renamed as well."""
    state = await _service(request, session).rename(recording_id, body.chapter_title or None)
    if state.recording.upload_id is not None:
        await request.app.state.events.publish("book.changed", book_id=state.recording.book_id)
    return _out(state)


@router.get("/recordings/{recording_id}", response_model=RecordingOut, summary="One recording")
async def get_recording(
    recording_id: uuid.UUID, request: Request, session: Annotated[AsyncSession, Depends(get_session)]
) -> RecordingOut:
    return _out(await _service(request, session).get(recording_id))


@router.put(
    "/recordings/{recording_id}/segments/{segment}/chunks/{seq}",
    response_model=RecordingOut,
    summary="Save one chunk of audio while recording",
    responses={
        409: {"description": "The recording is already finished", "content": ERROR_EXAMPLE},
        413: {"description": "Chunk larger than RECORDING_CHUNK_MAX_MB", "content": ERROR_EXAMPLE},
    },
)
async def put_chunk(
    recording_id: uuid.UUID,
    segment: Annotated[int, Path(ge=0, le=999)],
    seq: Annotated[int, Path(ge=0, le=999_999)],
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    elapsed_ms: Annotated[
        int | None, Query(ge=0, description="Recorded time at the end of this chunk.")
    ] = None,
) -> RecordingOut:
    """The body is the raw chunk as MediaRecorder produced it. Sending the same segment and
    sequence number again replaces it, so the browser can retry freely."""
    limit = request.app.state.settings.recording_chunk_max_bytes
    data = bytearray()
    async for part in request.stream():
        data += part
        if len(data) > limit:
            raise AppError(413, "chunk_too_large", "That piece of the recording is too large.")
    state = await _service(request, session).put_chunk(recording_id, segment, seq, bytes(data), elapsed_ms)
    return _out(state)


@router.post(
    "/recordings/{recording_id}/finish",
    response_model=RecordingOut,
    summary="Finish recording: join the audio into an MP3 and add it as the chapter",
    responses={409: {"description": "Audio still missing, or nothing recorded", "content": ERROR_EXAMPLE}},
)
async def finish(
    recording_id: uuid.UUID,
    body: FinishIn,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> RecordingOut:
    """Returns at once with `status: "finishing"`. The worker encodes the MP3 and uploads it;
    `recording.finished` on `GET /api/events` says when, with the new upload's ID."""
    service = _service(request, session)
    state = await service.finish(recording_id, body.chunks_per_segment, body.elapsed_ms)
    if state.recording.status != "finishing":
        return _out(state)
    app = request.app
    if app.state.settings.inline_jobs:
        await finish_recording(
            app.state.sessionmaker,
            LocalStorage(app.state.settings.audio_dir),
            app.state.settings,
            app.state.fingerprinter,
            app.state.events,
            recording_id,
        )
        return _out(await service.get(recording_id))
    await app.state.jobs.enqueue_recording(recording_id)
    return _out(state)


@router.post(
    "/recordings/{recording_id}/trim",
    response_model=RecordingOut,
    summary="Keep what is saved up to the checkpoint and drop what came after a lost chunk",
    responses={409: {"description": "The recording is being saved as a chapter", "content": ERROR_EXAMPLE}},
)
async def trim(
    recording_id: uuid.UUID, request: Request, session: Annotated[AsyncSession, Depends(get_session)]
) -> RecordingOut:
    """For a recording with `has_gaps`: after this it can be continued (in `next_segment`) or
    finished from its checkpoint. Changes nothing on a recording without gaps."""
    return _out(await _service(request, session).trim(recording_id))


@router.get(
    "/recordings/{recording_id}/tail",
    response_class=FileResponse,
    summary="The last seconds of the saved audio, to hear before continuing",
    responses={
        200: {"content": {"audio/mpeg": {}}},
        404: {"description": "Unknown recording, or nothing saved yet", "content": ERROR_EXAMPLE},
    },
)
async def tail(
    recording_id: uuid.UUID,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    seconds: Annotated[float, Query(gt=0, le=30)] = 5,
) -> FileResponse:
    settings = request.app.state.settings
    out_dir = settings.audio_dir / "tmp"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"tail-{uuid.uuid4().hex}.mp3"
    try:
        made = await _service(request, session).tail(recording_id, seconds, out)
    except EncodeError as exc:
        out.unlink(missing_ok=True)
        raise AppError(422, "recording_unreadable", str(exc)) from exc
    if not made:
        raise AppError(404, "nothing_saved", "Nothing of this recording is saved yet.")
    return FileResponse(
        out,
        media_type="audio/mpeg",
        headers={"Cache-Control": "no-store"},
        background=BackgroundTask(out.unlink, missing_ok=True),
    )


@router.post(
    "/recordings/{recording_id}/reopen",
    response_model=RecordingOut,
    summary="Reopen a recording that failed to save, to add to it or finish it again",
)
async def reopen(
    recording_id: uuid.UUID, request: Request, session: Annotated[AsyncSession, Depends(get_session)]
) -> RecordingOut:
    return _out(await _service(request, session).reopen(recording_id))


@router.delete(
    "/recordings/{recording_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Throw a recording away, with all its audio",
)
async def discard(
    recording_id: uuid.UUID, request: Request, session: Annotated[AsyncSession, Depends(get_session)]
) -> None:
    await _service(request, session).discard(recording_id)
