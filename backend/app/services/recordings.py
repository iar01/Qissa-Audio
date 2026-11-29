"""Recording a chapter in the browser, saved while it is read.

The browser's MediaRecorder hands over a chunk every few seconds and sends each one at once,
so a closed tab or a crash loses only the last few seconds. Each chunk is addressed by its
segment and sequence number, which makes a re-send harmless: the same position is simply
written again.

A segment is one continuous browser session. Pausing keeps the segment; coming back after the
tab was closed starts the next one, because a WebM or MP4 stream cannot be continued from a
different session. Finishing checks that no chunk is missing, then the worker joins each
segment's chunks in order, encodes one MP3 with ffmpeg (app/analysis/encode.py) and hands it
to the normal upload flow, so a recorded chapter gets every check an uploaded one gets.

Checkpoints: a segment's chunks are usable up to the first one missing (a later chunk cannot be
decoded without the ones before it). That point, the checkpoint, is how far the recording is
safely saved. When a chunk is lost for good (the tab closed while offline and the browser's copy
is gone too), `trim` drops what came after it, so the narrator keeps everything up to the
checkpoint and records on from there instead of starting over.

Adding to a finished chapter: a recording made with `extends_upload_id` is joined after that
chapter's audio (with a short crossfade) and the result replaces the chapter, while the old
file is kept as superseded. It works the same for a chapter that was uploaded as an MP3.
"""

import hashlib
import logging
import os
import shutil
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.concurrency import run_in_threadpool

from app.analysis.encode import EncodeError, EncodeSpec, cut_mp3, decoded_seconds, encode_mp3
from app.analysis.fingerprint import Fingerprinter
from app.api.errors import AppError
from app.config import Settings
from app.db.models import AudioFile, Book, Recording, RecordingChunk, Upload
from app.events import EventPublisher
from app.services import library
from app.services.processing import process_upload
from app.services.upload_service import UploadFields, UploadService
from app.storage import LocalStorage

logger = logging.getLogger(__name__)

# The overlap at the join when audio is added to the end of a chapter: long enough to hide a
# click, short enough not to swallow a syllable.
JOIN_CROSSFADE_S = 0.05

# What MediaRecorder produces in current browsers. Anything else is refused up front, rather
# than failing at the end of an hour of reading.
ALLOWED_MIME_PREFIXES = ("audio/webm", "audio/ogg", "audio/mp4", "audio/mpeg", "audio/wav")


@dataclass(frozen=True)
class SegmentInfo:
    segment: int
    chunks: int
    last_seq: int
    bytes: int
    # Chunks from 0 with none missing: the part of the segment that can be used.
    saved_chunks: int = 0
    # Recorded time at the end of the last of those chunks, when the browser reported it.
    saved_until_ms: int | None = None
    # Recorded time at the end of the last chunk the server holds, gap or not.
    last_ms: int | None = None

    @property
    def complete(self) -> bool:
        """No gap: sequence numbers run from 0 to last_seq."""
        return self.chunks == self.last_seq + 1


@dataclass(frozen=True)
class RecordingState:
    recording: Recording
    segments: list[SegmentInfo]

    @property
    def total_bytes(self) -> int:
        return sum(s.bytes for s in self.segments)

    @property
    def next_segment(self) -> int:
        """The segment a new browser session should record into."""
        return max((s.segment for s in self.segments), default=-1) + 1

    @property
    def has_gaps(self) -> bool:
        return any(not s.complete for s in self.segments)

    @property
    def checkpoint_ms(self) -> int:
        """Recorded time saved with no gap, the point a new session continues from."""
        usable = [s for s in self.segments if s.saved_chunks]
        if usable and usable[-1].saved_until_ms is not None:
            return usable[-1].saved_until_ms
        return self.recording.saved_ms

    @property
    def lost_ms(self) -> int:
        """Recorded time after a gap, which `trim` would drop. 0 without a gap or without times."""
        lost = 0
        for s in self.segments:
            if not s.complete and s.last_ms is not None and s.saved_until_ms is not None:
                lost += max(0, s.last_ms - s.saved_until_ms)
        return lost


class ChunkFiles:
    """Chunk files on the audio volume: <audio_dir>/recordings/<id>/<segment>-<seq>.part."""

    def __init__(self, audio_dir: Path) -> None:
        self.root = audio_dir / "recordings"

    def folder(self, recording_id: uuid.UUID) -> Path:
        return self.root / str(recording_id)

    def path_for(self, recording_id: uuid.UUID, segment: int, seq: int) -> Path:
        return self.folder(recording_id) / f"{segment:04d}-{seq:06d}.part"

    async def write(self, recording_id: uuid.UUID, segment: int, seq: int, data: bytes) -> None:
        await run_in_threadpool(self._write_sync, self.path_for(recording_id, segment, seq), data)

    @staticmethod
    def _write_sync(path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{uuid.uuid4().hex}.tmp")
        tmp.write_bytes(data)
        # Atomic: a re-sent chunk never leaves half a file behind.
        os.replace(tmp, path)

    def join_segment(self, recording_id: uuid.UUID, segment: int, chunks: int, out: Path) -> None:
        """Concatenates one segment's chunks. MediaRecorder chunks are pieces of one stream, so
        joined in order they are a complete file again."""
        with out.open("wb") as target:
            for seq in range(chunks):
                with self.path_for(recording_id, segment, seq).open("rb") as source:
                    shutil.copyfileobj(source, target, 1024 * 1024)

    def remove(self, recording_id: uuid.UUID) -> None:
        shutil.rmtree(self.folder(recording_id), ignore_errors=True)


class RecordingService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings
        self.files = ChunkFiles(settings.audio_dir)

    async def create(
        self,
        book_id: str,
        mime_type: str,
        channels: int = 1,
        chapter_number: int | None = None,
        chapter_title: str | None = None,
        extends_upload_id: uuid.UUID | None = None,
    ) -> RecordingState:
        if not await self.session.scalar(select(Book.id).where(Book.id == book_id)):
            raise AppError(404, "book_not_found", f"There is no book with the ID '{book_id}'.")
        if extends_upload_id is not None:
            chapter = await self.session.get(Upload, extends_upload_id)
            if chapter is None or chapter.book_id != book_id:
                raise AppError(404, "chapter_not_found", "This book has no such chapter.")
            if chapter.status != "active":
                raise AppError(
                    409,
                    "chapter_not_settled",
                    "Settle this chapter first (make the waiting choice), then add to it.",
                )
            # The addition stays in the chapter it extends.
            chapter_number, chapter_title = chapter.chapter_number, chapter.chapter_title
        if not mime_type.lower().startswith(ALLOWED_MIME_PREFIXES):
            raise AppError(
                422,
                "unsupported_recording_format",
                f"This browser records as {mime_type}, which is not supported.",
            )
        recording = Recording(
            book_id=book_id,
            mime_type=mime_type,
            channels=channels,
            chapter_number=chapter_number,
            chapter_title=chapter_title,
            extends_upload_id=extends_upload_id,
        )
        self.session.add(recording)
        await self.session.commit()
        return RecordingState(recording, [])

    async def rename(self, recording_id: uuid.UUID, chapter_title: str | None) -> RecordingState:
        """Names the chapter at any point. Once finished, the chapter it became is renamed too."""
        recording = await self._locked(recording_id)
        if recording.status == "finishing":
            raise AppError(
                409,
                "recording_finishing",
                "The chapter is being saved. Rename it in a moment, once it is done.",
            )
        recording.chapter_title = chapter_title
        if recording.upload_id is not None:
            upload = await self.session.get(Upload, recording.upload_id, with_for_update=True)
            if upload is not None:
                upload.chapter_title = chapter_title
        await self.session.commit()
        return await self.get(recording_id)

    async def get(self, recording_id: uuid.UUID) -> RecordingState:
        recording = await self.session.get(Recording, recording_id, populate_existing=True)
        if recording is None:
            raise AppError(404, "recording_not_found", "There is no such recording.")
        return RecordingState(recording, await self._segments(recording_id))

    async def list_for_book(self, book_id: str, *, unfinished_only: bool = True) -> list[RecordingState]:
        query = select(Recording).where(Recording.book_id == book_id).order_by(Recording.created_at.desc())
        if unfinished_only:
            query = query.where(Recording.status != "finished")
        recordings = (await self.session.scalars(query)).all()
        return [RecordingState(r, await self._segments(r.id)) for r in recordings]

    async def put_chunk(
        self, recording_id: uuid.UUID, segment: int, seq: int, data: bytes, elapsed_ms: int | None
    ) -> RecordingState:
        """Stores one chunk. Sending the same position again replaces it, so retries are safe."""
        if not data:
            raise AppError(400, "empty_chunk", "The chunk has no audio in it.")
        recording = await self._locked(recording_id)
        if recording.status != "recording":
            raise AppError(
                409, "recording_closed", "This recording is already finished, so it takes no more audio."
            )
        await self.files.write(recording_id, segment, seq, data)
        await self.session.execute(
            insert(RecordingChunk)
            .values(
                recording_id=recording_id,
                segment=segment,
                seq=seq,
                size_bytes=len(data),
                elapsed_ms=elapsed_ms,
            )
            .on_conflict_do_update(
                index_elements=[RecordingChunk.recording_id, RecordingChunk.segment, RecordingChunk.seq],
                set_={"size_bytes": len(data), "elapsed_ms": elapsed_ms, "received_at": func.now()},
            )
        )
        if elapsed_ms is not None and elapsed_ms > recording.saved_ms:
            recording.saved_ms = elapsed_ms
        recording.updated_at = func.now()
        await self.session.commit()
        return await self.get(recording_id)

    async def finish(
        self, recording_id: uuid.UUID, expected_chunks: list[int], elapsed_ms: int | None = None
    ) -> RecordingState:
        """Closes the recording for encoding. `expected_chunks[n]` is how many chunks the browser
        sent for segment n; a missing one is refused with its position, so the browser can send
        it again from its own copy first. Repeating finish on a closed recording is harmless."""
        recording = await self._locked(recording_id)
        if recording.status in ("finishing", "finished"):
            await self.session.rollback()
            return await self.get(recording_id)
        segments = {s.segment: s for s in await self._segments(recording_id)}
        missing: list[str] = []
        for segment, count in enumerate(expected_chunks):
            have = segments.get(segment)
            if count == 0:
                continue
            if have is None or have.chunks < count or not have.complete:
                missing.append(f"segment {segment}")
        if missing:
            raise AppError(
                409,
                "recording_incomplete",
                f"Some of the recording has not reached the server yet ({', '.join(missing)}). "
                "Keep this page open while it is sent again, or keep what is saved and go on from there.",
            )
        if not any(s.chunks for s in segments.values()):
            raise AppError(409, "recording_empty", "Nothing was recorded yet.")
        if elapsed_ms is not None and elapsed_ms > recording.saved_ms:
            recording.saved_ms = elapsed_ms
        recording.status = "finishing"
        recording.error = None
        await self.session.commit()
        return await self.get(recording_id)

    async def trim(self, recording_id: uuid.UUID) -> RecordingState:
        """Keeps each segment up to its first missing chunk and drops the chunks after it, so
        the recording can be continued or finished from its checkpoint."""
        recording = await self._locked(recording_id)
        if recording.status not in ("recording", "failed"):
            raise AppError(409, "recording_closed", "This recording is already being saved as a chapter.")
        state = RecordingState(recording, await self._segments(recording_id))
        dropped: list[tuple[int, int]] = []
        for info in state.segments:
            if info.complete:
                continue
            rows = (
                await self.session.scalars(
                    select(RecordingChunk.seq).where(
                        RecordingChunk.recording_id == recording_id,
                        RecordingChunk.segment == info.segment,
                        RecordingChunk.seq >= info.saved_chunks,
                    )
                )
            ).all()
            dropped += [(info.segment, seq) for seq in rows]
            await self.session.execute(
                delete(RecordingChunk).where(
                    RecordingChunk.recording_id == recording_id,
                    RecordingChunk.segment == info.segment,
                    RecordingChunk.seq >= info.saved_chunks,
                )
            )
        recording.saved_ms = state.checkpoint_ms
        recording.status = "recording"
        recording.error = None
        recording.updated_at = func.now()
        await self.session.commit()
        for segment, seq in dropped:
            self.files.path_for(recording_id, segment, seq).unlink(missing_ok=True)
        return await self.get(recording_id)

    async def tail(self, recording_id: uuid.UUID, seconds: float, out: Path) -> bool:
        """Writes the last `seconds` of the saved audio to `out` as MP3, so the narrator can
        hear where they stopped. False when nothing is saved yet."""
        state = await self.get(recording_id)
        usable = [s for s in state.segments if s.saved_chunks]
        if state.recording.status not in ("recording", "failed"):
            return False
        if not usable:
            # Nothing recorded yet for an addition: the end of the chapter it adds to.
            chapter = await self._extended_audio(state.recording)
            if chapter is None:
                return False
            path, length_s = chapter
            await cut_mp3(self.settings.ffmpeg_path, path, out, length_s - seconds, seconds)
            return True
        last = usable[-1]
        joined = out.with_suffix(".in")
        try:
            await run_in_threadpool(
                self.files.join_segment, recording_id, last.segment, last.saved_chunks, joined
            )
            length_s = await decoded_seconds(self.settings.ffmpeg_path, joined)
            await cut_mp3(self.settings.ffmpeg_path, joined, out, length_s - seconds, seconds)
        finally:
            joined.unlink(missing_ok=True)
        return True

    async def discard(self, recording_id: uuid.UUID) -> None:
        recording = await self._locked(recording_id)
        if recording.status == "finishing":
            raise AppError(
                409, "recording_finishing", "This recording is being saved as a chapter right now."
            )
        await self.session.delete(recording)
        await self.session.commit()
        await run_in_threadpool(self.files.remove, recording_id)

    async def reopen(self, recording_id: uuid.UUID) -> RecordingState:
        """A failed recording goes back to `recording`, so the narrator can add to it or retry."""
        recording = await self._locked(recording_id)
        if recording.status != "failed":
            raise AppError(409, "recording_not_failed", "Only a recording that failed can be reopened.")
        recording.status = "recording"
        await self.session.commit()
        return await self.get(recording_id)

    async def _extended_audio(self, recording: Recording) -> tuple[Path, float] | None:
        """The file and length of the chapter this recording adds to, while it is still the chapter."""
        if recording.extends_upload_id is None:
            return None
        row = (
            await self.session.execute(
                select(Upload, AudioFile)
                .join(AudioFile, AudioFile.id == Upload.audio_file_id)
                .where(Upload.id == recording.extends_upload_id)
            )
        ).first()
        if row is None or row[0].status != "active":
            return None
        return LocalStorage(self.settings.audio_dir).path_for(row[1].storage_key), float(row[1].duration_s)

    async def _locked(self, recording_id: uuid.UUID) -> Recording:
        recording = await self.session.get(
            Recording, recording_id, with_for_update=True, populate_existing=True
        )
        if recording is None:
            raise AppError(404, "recording_not_found", "There is no such recording.")
        return recording

    async def _segments(self, recording_id: uuid.UUID) -> list[SegmentInfo]:
        rows = (
            await self.session.execute(
                select(
                    RecordingChunk.segment,
                    RecordingChunk.seq,
                    RecordingChunk.size_bytes,
                    RecordingChunk.elapsed_ms,
                )
                .where(RecordingChunk.recording_id == recording_id)
                .order_by(RecordingChunk.segment, RecordingChunk.seq)
            )
        ).all()
        by_segment: dict[int, list[tuple[int, int, int | None]]] = {}
        for segment, seq, size, elapsed in rows:
            by_segment.setdefault(segment, []).append((seq, size, elapsed))
        segments = []
        for segment, chunks in by_segment.items():
            saved = 0
            while saved < len(chunks) and chunks[saved][0] == saved:
                saved += 1
            segments.append(
                SegmentInfo(
                    segment=segment,
                    chunks=len(chunks),
                    last_seq=chunks[-1][0],
                    bytes=sum(size for _, size, _ in chunks),
                    saved_chunks=saved,
                    saved_until_ms=chunks[saved - 1][2] if saved else None,
                    last_ms=chunks[-1][2],
                )
            )
        return segments


# Background step -------------------------------------------------------------------------------


@dataclass(frozen=True)
class FinishResult:
    recording: Recording
    upload_id: uuid.UUID | None


async def finish_recording(
    sessionmaker: async_sessionmaker[AsyncSession],
    storage: LocalStorage,
    settings: Settings,
    fingerprinter: Fingerprinter | None,
    events: EventPublisher | None,
    recording_id: uuid.UUID,
) -> FinishResult | None:
    """Joins and encodes a finishing recording, then uploads it as the book's chapter.

    Safe to repeat. A recording that is not `finishing` is left alone, and the MP3's hash is
    saved before the upload, so a retry after a crash links the upload it already made instead
    of uploading the same audio again as a duplicate of itself.
    """
    files = ChunkFiles(settings.audio_dir)
    async with sessionmaker() as session:
        recording = await session.get(Recording, recording_id)
        if recording is None or recording.status != "finishing":
            return None
        segments = [s for s in await RecordingService(session, settings)._segments(recording_id) if s.chunks]

        work = settings.audio_dir / "tmp" / f"rec-{recording_id.hex}"
        work.mkdir(parents=True, exist_ok=True)
        try:
            inputs = []
            crossfade = 0.0
            if recording.extends_upload_id is not None:
                chapter = await RecordingService(session, settings)._extended_audio(recording)
                if chapter is None:
                    return await _fail(
                        session,
                        events,
                        recording,
                        "The chapter this was adding to was replaced or deleted meanwhile, so the new"
                        " part could not be joined to it. Discard this recording, or record it as a new"
                        " chapter.",
                    )
                inputs.append(chapter[0])
                crossfade = JOIN_CROSSFADE_S
            for info in segments:
                path = work / f"segment-{info.segment:04d}.in"
                await run_in_threadpool(files.join_segment, recording_id, info.segment, info.chunks, path)
                inputs.append(path)
            output = work / "chapter.mp3"
            try:
                await encode_mp3(
                    settings.ffmpeg_path,
                    inputs,
                    output,
                    EncodeSpec(
                        settings.recording_sample_rate_hz, settings.recording_bitrate_kbps, recording.channels
                    ),
                    title=recording.chapter_title,
                    timeout_seconds=settings.recording_timeout_seconds,
                    crossfade_s=crossfade,
                )
            except EncodeError as exc:
                return await _fail(session, events, recording, str(exc))

            sha = await run_in_threadpool(_sha256, output)
            upload_id = await _existing_upload(session, recording, sha)
            needs_processing = False
            if upload_id is None:
                recording.audio_sha256 = sha
                await session.commit()
                extending = recording.extends_upload_id is not None
                number = (
                    recording.chapter_number
                    if extending
                    else recording.chapter_number or await _next_chapter(session, recording.book_id)
                )
                try:
                    with output.open("rb") as source:
                        outcome = await UploadService(session, storage, settings, fingerprinter).handle(
                            source,
                            UploadFields(
                                filename=_filename(recording, number),
                                book_id=recording.book_id,
                                chapter_number=number,
                                chapter_title=recording.chapter_title,
                                replaces_upload_id=recording.extends_upload_id,
                            ),
                        )
                except AppError as exc:
                    await session.rollback()
                    # A rollback expires every loaded row; reload before writing the failure.
                    await session.refresh(recording)
                    return await _fail(session, events, recording, exc.message)
                upload_id = outcome.body.upload_id
                needs_processing = outcome.needs_processing
        finally:
            shutil.rmtree(work, ignore_errors=True)

        recording.upload_id = upload_id
        recording.status = "finished"
        await session.commit()
    await run_in_threadpool(files.remove, recording_id)

    if needs_processing:
        # The same background check an uploaded chapter gets: fingerprint, duplicates, chapter slot.
        await process_upload(sessionmaker, storage, settings, fingerprinter, events, upload_id)
    if events is not None:
        await events.publish(
            "recording.finished",
            recording_id=str(recording_id),
            book_id=recording.book_id,
            upload_id=str(upload_id),
        )
    return FinishResult(recording, upload_id)


async def mark_failed(
    sessionmaker: async_sessionmaker[AsyncSession],
    events: EventPublisher | None,
    recording_id: uuid.UUID,
    reason: str,
) -> None:
    """Used by the worker when it runs out of retries. The chunks stay, so nothing is lost."""
    async with sessionmaker() as session:
        recording = await session.get(Recording, recording_id)
        if recording is not None and recording.status == "finishing":
            await _fail(session, events, recording, reason)


async def stale_recordings(
    sessionmaker: async_sessionmaker[AsyncSession], older_than_seconds: int, limit: int = 100
) -> list[uuid.UUID]:
    """Recordings still `finishing` after the given time: their job was lost or never queued."""
    async with sessionmaker() as session:
        rows = await session.execute(
            select(Recording.id)
            .where(
                Recording.status == "finishing",
                Recording.updated_at < datetime.now(UTC) - timedelta(seconds=older_than_seconds),
            )
            .order_by(Recording.updated_at)
            .limit(limit)
        )
        return list(rows.scalars())


async def _fail(
    session: AsyncSession, events: EventPublisher | None, recording: Recording, reason: str
) -> FinishResult:
    recording.status = "failed"
    recording.error = reason
    await session.commit()
    if events is not None:
        await events.publish(
            "recording.failed", recording_id=str(recording.id), book_id=recording.book_id, error=reason
        )
    return FinishResult(recording, None)


async def _existing_upload(session: AsyncSession, recording: Recording, sha: str) -> uuid.UUID | None:
    """The upload an earlier try of this finish already made, if it got that far."""
    if recording.audio_sha256 != sha:
        return None
    return await session.scalar(
        select(Upload.id)
        .join(AudioFile, AudioFile.id == Upload.audio_file_id)
        .where(
            AudioFile.sha256 == sha,
            Upload.book_id == recording.book_id,
            Upload.created_at >= recording.created_at,
        )
        .order_by(Upload.created_at)
        .limit(1)
    )


async def _next_chapter(session: AsyncSession, book_id: str) -> int:
    summary = await library.get_book(session, book_id)
    return summary.next_chapter_number if summary else 1


def _filename(recording: Recording, number: int | None) -> str:
    chapter = f"chapter-{number:02d}" if number is not None else "chapter"
    kind = "extended" if recording.extends_upload_id is not None else "recorded"
    return f"{recording.book_id}-{chapter}-{kind}.mp3"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while block := source.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()
