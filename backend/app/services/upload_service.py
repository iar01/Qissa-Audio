"""The upload workflow.

In the request (fast, header-only): stage, hash, read the MP3 header, score quality, check the
length, detect an exact duplicate, store, record. The response carries all of that at once.

In the background worker (`settle`): fingerprint the whole file, compare it with every chapter
of the same book to find the same recording or a revised version of one, then decide the
chapter: active, or waiting for a person to choose. Until then the upload's status is
`processing`.
"""

import uuid
from dataclasses import dataclass, replace
from typing import BinaryIO

from sqlalchemy import case, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.analysis.alignment import CodeIndex, Comparison, compare
from app.analysis.fingerprint import Fingerprinter
from app.analysis.formatting import format_duration
from app.analysis.metadata import AudioMeta, NotMp3Error, read_mp3
from app.analysis.outlier import OutlierRules, check_outlier
from app.analysis.quality import QualityResult, score_quality
from app.api.errors import AppError
from app.config import Settings
from app.db.models import AudioFile, Book, DuplicateReview, Upload
from app.schemas import DuplicateOut, DurationOut, QualityOut, ReviewOut, SignalsOut, UploadOut
from app.services.catalog import Catalog
from app.services.readiness import levels_for
from app.services.review_service import ReviewService
from app.services.takes import TakeMatcher
from app.storage import EmptyFileError, FileTooLargeError, LocalStorage, StagedFile

ACTIVE_CHAPTER_INDEX = "ux_uploads_active_chapter"
# Most chapters a new upload is compared with: its own chapter first, then the closest lengths.
MAX_CANDIDATES = 50


@dataclass(frozen=True)
class UploadFields:
    filename: str
    book_id: str | None = None
    book_title: str | None = None
    chapter_number: int | None = None
    chapter_title: str | None = None
    # A longer version of this chapter file (audio added at its end): it takes the file's place.
    replaces_upload_id: uuid.UUID | None = None
    # The signed-in user who sent the file.
    uploaded_by: uuid.UUID | None = None
    # An exact copy of audio that is in another book is normally refused (it is almost always
    # the wrong file). True adds it to this book as well, for audio a book really shares with
    # another, such as an omnibus edition or the same credits in every book of a series.
    allow_other_book: bool = False


@dataclass(frozen=True)
class NearMatch:
    """An active chapter in the same book that shares most of its audio with the new upload."""

    upload: Upload
    audio: AudioFile
    similarity: float  # share of audio in common, 0 to 1
    # "near" (the same recording), "partial" (a revised version) or "retake" (the same text
    # read again, found by app/analysis/voice.py)
    match_type: str
    comparison: Comparison | None


@dataclass(frozen=True)
class UploadOutcome:
    body: UploadOut
    created: bool  # False for an exact duplicate
    needs_processing: bool  # True when the background check still has to run


@dataclass(frozen=True)
class Settled:
    """What the background check decided for one upload."""

    upload: Upload
    audio: AudioFile
    near: NearMatch | None
    review: DuplicateReview | None


class UploadService:
    def __init__(
        self,
        session: AsyncSession,
        storage: LocalStorage,
        settings: Settings,
        fingerprinter: Fingerprinter | None = None,
    ) -> None:
        self.session = session
        self.storage = storage
        self.settings = settings
        self.fingerprinter = fingerprinter

    async def handle(self, source: BinaryIO, fields: UploadFields) -> UploadOutcome:
        staged = await self._stage(source)
        try:
            meta = await run_in_threadpool(read_mp3, staged.path)
        except NotMp3Error as exc:
            self.storage.discard(staged)
            raise AppError(400, "not_mp3", f"{fields.filename} is not a valid MP3 file.") from exc
        storage_key = await self.storage.commit(staged)

        quality = score_quality(meta)
        audio_file, is_new = await self._get_or_create_audio_file(staged, storage_key, meta, quality)
        if not is_new and audio_file.storage_key != storage_key:
            # The same audio with different tags: the earlier file is kept, this copy is not needed.
            # No row points at it, since a row with this exact file would have been found first.
            await run_in_threadpool(self.storage.remove, storage_key)

        other_durations = await self._book_durations(fields.book_id, exclude_audio_file=audio_file.id)
        outlier = check_outlier(float(audio_file.duration_s), other_durations, self._outlier_rules())

        # Exact duplicates are found across the whole library: the content is stored once.
        # The same audio for another book is refused unless the request says it is meant
        # (allow_other_book); then it becomes a chapter of this book too, sharing the file.
        original = None if is_new else await self._first_upload(audio_file)
        reuse = (
            not is_new
            and fields.allow_other_book
            and fields.book_id is not None
            and not await self._in_book(audio_file, fields.book_id)
        )
        if fields.book_id and (is_new or reuse):
            await self._ensure_book(fields.book_id, fields.book_title)
            if is_new and meta.author:
                await self._fill_author(fields.book_id, meta.author)
        elif fields.book_id and not await self._book_exists(fields.book_id):
            # An exact copy adds nothing, so it does not create the book it was sent to either.
            # The upload keeps the title it was sent with, for the history page.
            fields = replace(fields, book_id=None)
        upload = await self._record_upload(
            audio_file, fields, is_new, outlier.is_outlier, outlier.reason, reuse=reuse
        )
        if reuse:
            original = None  # added on purpose: it is this book's chapter now, not a refused copy
        original_book = await self._book_title(original.book_id) if original and original.book_id else None
        await self.session.commit()

        return UploadOutcome(
            body=self.to_out(upload, audio_file, original, None, None, original_book_title=original_book),
            created=is_new or reuse,
            needs_processing=upload.status == "processing",
        )

    # Background step ---------------------------------------------------------------------------

    async def settle(self, upload_id: uuid.UUID) -> Settled | None:
        """Fingerprints the upload and decides its chapter. Safe to run more than once: an upload
        that is no longer `processing` is left alone, so a retried or duplicated job is harmless.
        """
        row = (
            await self.session.execute(
                select(Upload, AudioFile)
                .join(AudioFile, AudioFile.id == Upload.audio_file_id)
                .where(Upload.id == upload_id)
            )
        ).first()
        if row is None or row[0].status != "processing":
            return None
        audio = row[1]

        # Fingerprint without holding any lock: it is the slow part.
        if audio.fingerprint is None and self.fingerprinter is not None:
            codes = await self.fingerprinter.compute(self.storage.path_for(audio.storage_key))
            if codes:
                audio.fingerprint = codes
                await self.session.commit()
        # Voice features for the re-recorded-take check: also slow, also before the lock.
        takes = TakeMatcher(self.session, self.storage, self.settings)
        if self.settings.take_matching and row[0].book_id:
            await takes.features(audio)
            await self.session.commit()
        # Loudness, peaks and room tone for the retail readiness check, measured once per file.
        if row[0].book_id:
            await levels_for(self.session, self.storage, self.settings, audio)
            await self.session.commit()

        # Lock the upload, then re-check: another worker may have settled it meanwhile.
        upload = (
            await self.session.execute(
                select(Upload)
                .where(Upload.id == upload_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one()
        if upload.status != "processing":
            await self.session.rollback()
            return None

        if upload.replaces_upload_id is not None and await self._replace(upload):
            await self.session.commit()
            return Settled(upload, audio, None, None)
        near = await self._near_match(audio, upload)
        if near is None:
            # Not the same recording. It may still be the same chapter read again.
            retake = await takes.best_match(audio, upload)
            if retake is not None:
                near = NearMatch(retake.upload, retake.audio, retake.match.similarity, "retake", None)
        if near is not None:
            review = await self._settle_near_duplicate(upload, audio, near)
        else:
            review = await self._settle_chapter(upload, audio)
        await self.session.commit()
        return Settled(upload, audio, near, review)

    async def _replace(self, upload: Upload) -> bool:
        """A longer version of a chapter takes its place, and the old file is kept as superseded
        so the addition can be undone. False when the old file is no longer the chapter (it was
        replaced or deleted meanwhile); then the upload is settled like any other."""
        old = (
            await self.session.execute(
                select(Upload).where(Upload.id == upload.replaces_upload_id).with_for_update()
            )
        ).scalar_one_or_none()
        if old is None or old.status != "active" or old.book_id != upload.book_id:
            return False
        # Free the slot first: the partial unique index allows one active file per chapter.
        old.status = "superseded"
        await self.session.flush()
        upload.chapter_number = old.chapter_number
        upload.status = "active"
        await self.session.flush()
        return True

    async def _near_match(self, audio_file: AudioFile, upload: Upload) -> NearMatch | None:
        """The active chapter of the same book that shares the most audio with this file, if any.

        Every chapter is a candidate whatever its length, because a revised chapter can be
        minutes longer or shorter. The chapter the upload names comes first, then the closest
        lengths. Unrelated chapters share no landmarks, so each costs a few milliseconds.
        """
        if not upload.book_id or not audio_file.fingerprint:
            return None
        seconds = float(audio_file.duration_s)
        same_slot = (
            Upload.chapter_number == upload.chapter_number if upload.chapter_number is not None else None
        )
        order = [func.abs(AudioFile.duration_s - seconds)]
        if same_slot is not None:
            order.insert(0, case((same_slot, 0), else_=1))
        rows = await self.session.execute(
            select(Upload, AudioFile)
            .join(AudioFile, AudioFile.id == Upload.audio_file_id)
            .where(
                Upload.book_id == upload.book_id,
                Upload.status == "active",
                AudioFile.id != audio_file.id,
                AudioFile.fingerprint.is_not(None),
            )
            .order_by(*order, Upload.created_at)
            .limit(MAX_CANDIDATES)
        )
        candidates = [(u, a) for u, a in rows]
        if not candidates:
            return None

        new_codes = audio_file.fingerprint

        def compare_all() -> list[Comparison]:
            index = CodeIndex(new_codes)
            return [compare(a.fingerprint or [], index, float(a.duration_s), seconds) for _, a in candidates]

        results = await run_in_threadpool(compare_all)
        best, (match_upload, match_audio) = max(
            zip(results, candidates, strict=True), key=lambda pair: pair[0].match_ratio
        )
        if best.match_ratio >= self.settings.near_duplicate_threshold:
            return NearMatch(match_upload, match_audio, best.match_ratio, "near", best)
        if best.match_ratio >= self.settings.partial_match_threshold:
            return NearMatch(match_upload, match_audio, best.match_ratio, "partial", best)
        return None

    async def _compare(self, new: AudioFile, old: AudioFile) -> Comparison | None:
        """Where two files differ, for a review that was not opened by a match."""
        if not new.fingerprint or not old.fingerprint:
            return None
        new_codes, old_codes = new.fingerprint, old.fingerprint
        return await run_in_threadpool(
            compare, old_codes, new_codes, float(old.duration_s), float(new.duration_s)
        )

    async def _stage(self, source: BinaryIO) -> StagedFile:
        try:
            return await self.storage.stage(source, self.settings.max_upload_bytes)
        except FileTooLargeError as exc:
            raise AppError(
                413, "file_too_large", f"The file is larger than the {self.settings.max_upload_mb} MB limit."
            ) from exc
        except EmptyFileError as exc:
            raise AppError(400, "empty_file", "The file is empty.") from exc

    async def _get_or_create_audio_file(
        self,
        staged: StagedFile,
        storage_key: str,
        meta: AudioMeta,
        quality: QualityResult,
    ) -> tuple[AudioFile, bool]:
        """One atomic statement decides new versus duplicate, even under parallel uploads.

        Content is the same if the file is byte for byte the same (sha256) or its audio is, with
        only the tags changed (audio_sha256). Both are unique, so if two such uploads race,
        Postgres makes the second INSERT wait for the first transaction; it then finds the
        conflict and returns no row.
        """
        stmt = (
            insert(AudioFile)
            .values(
                sha256=staged.sha256,
                audio_sha256=staged.audio_sha256,
                storage_key=storage_key,
                size_bytes=meta.size_bytes,
                duration_s=round(meta.duration_s, 3),
                bitrate_kbps=meta.bitrate_kbps,
                bitrate_mode=meta.bitrate_mode,
                sample_rate_hz=meta.sample_rate_hz,
                channels=meta.channels,
                quality_score=quality.score,
                quality_issues=quality.issues,
                meets_retail_spec=quality.meets_retail_spec,
                raw_metadata=meta.raw(),
            )
            .on_conflict_do_nothing()  # either unique index
            .returning(AudioFile.id)
        )
        new_id = (await self.session.execute(stmt)).scalar_one_or_none()
        audio_file = (
            await self.session.execute(
                select(AudioFile)
                .where(or_(AudioFile.sha256 == staged.sha256, AudioFile.audio_sha256 == staged.audio_sha256))
                # The exact file first, then the oldest copy of the same audio.
                .order_by(case((AudioFile.sha256 == staged.sha256, 0), else_=1), AudioFile.created_at)
                .limit(1)
            )
        ).scalar_one()
        return audio_file, new_id is not None

    async def _ensure_book(self, book_id: str, title: str | None) -> None:
        """Uploading to a book that does not exist yet creates it, as before books had rows.

        A title given with the upload names a book that has none; it never overwrites a title
        someone set on the book itself.
        """
        await self.session.execute(
            insert(Book).values(id=book_id, title=title).on_conflict_do_nothing(index_elements=[Book.id])
        )
        if title:
            await self.session.execute(
                update(Book).where(Book.id == book_id, Book.title.is_(None)).values(title=title)
            )

    async def _fill_author(self, book_id: str, name: str) -> None:
        """Takes the writer from the file's tag for a book that has no author yet. An author
        someone typed is never overwritten."""
        has_author = await self.session.scalar(select(Book.author).where(Book.id == book_id))
        if has_author:
            return
        author_id = await Catalog(self.session).link_author(name)
        await self.session.execute(
            update(Book)
            .where(Book.id == book_id, Book.author.is_(None))
            .values(author=name, author_id=author_id)
        )

    async def _book_exists(self, book_id: str) -> bool:
        return (await self.session.scalar(select(Book.id).where(Book.id == book_id))) is not None

    async def _book_durations(self, book_id: str | None, exclude_audio_file: uuid.UUID) -> list[float]:
        if not book_id:
            return []
        rows = await self.session.execute(
            select(AudioFile.duration_s)
            .join(Upload, Upload.audio_file_id == AudioFile.id)
            .where(Upload.book_id == book_id, Upload.status == "active", AudioFile.id != exclude_audio_file)
        )
        return [float(d) for d in rows.scalars()]

    async def _in_book(self, audio_file: AudioFile, book_id: str) -> bool:
        """Whether this audio is already a chapter of the book, or on its way to being one."""
        found = await self.session.scalar(
            select(Upload.id)
            .where(
                Upload.audio_file_id == audio_file.id,
                Upload.book_id == book_id,
                Upload.status.in_(("active", "processing", "pending_review")),
            )
            .limit(1)
        )
        return found is not None

    async def _book_title(self, book_id: str) -> str | None:
        return await self.session.scalar(select(func.coalesce(Book.title, Book.id)).where(Book.id == book_id))

    async def _record_upload(
        self,
        audio_file: AudioFile,
        fields: UploadFields,
        is_new: bool,
        is_outlier: bool,
        reason: str | None,
        *,
        reuse: bool = False,
    ) -> Upload:
        """Inserts the upload row with its first status.

        An exact copy is final at once, unless it is audio from another book added on purpose
        (reuse), which goes through the book's checks like new content. New content for a book
        waits for the background check, which compares it with the book's chapters. New content
        without a book has nothing to compare with, so it is active straight away.
        """
        if not is_new and not reuse:
            status = "duplicate"
        elif fields.book_id:
            status = "processing"
        else:
            status = "active"
        upload = Upload(
            audio_file_id=audio_file.id,
            original_filename=fields.filename,
            book_id=fields.book_id,
            book_title=fields.book_title,
            chapter_number=fields.chapter_number,
            chapter_title=fields.chapter_title,
            is_duplicate=not is_new,
            status=status,
            is_outlier=is_outlier,
            outlier_reason=reason,
            replaces_upload_id=fields.replaces_upload_id if is_new else None,
            uploaded_by=fields.uploaded_by,
        )
        self.session.add(upload)
        await self.session.flush()
        return upload

    async def _settle_chapter(self, upload: Upload, audio: AudioFile) -> DuplicateReview | None:
        """Makes the upload its chapter's file, or opens a review if the chapter already has one.

        The partial unique index on active chapters decides races between workers.
        """
        for _ in range(3):
            try:
                async with self.session.begin_nested():
                    upload.status = "active"
                    await self.session.flush()
                return None
            except IntegrityError as exc:
                if ACTIVE_CHAPTER_INDEX not in str(exc.orig):
                    raise
            # Rolling back the savepoint expired the upload. Reload it now: async code cannot
            # lazy-load an attribute when it is next read.
            await self.session.refresh(upload)
            existing = await self._active_in_slot(upload.book_id, upload.chapter_number)
            if existing is None:
                continue  # the chapter's file was replaced a moment ago; try the slot again
            upload.status = "pending_review"
            await self.session.flush()
            comparison = await self._compare(audio, existing[1])
            return await ReviewService(self.session).open(
                upload, audio, *existing, "chapter_slot_taken", comparison=comparison
            )
        raise RuntimeError(f"Chapter slot for upload {upload.id} kept changing; will retry")

    async def _settle_near_duplicate(
        self, upload: Upload, audio: AudioFile, near: NearMatch
    ) -> DuplicateReview:
        """A file that shares most of its audio with an existing chapter waits for a person,
        whatever its chapter.

        If its own chapter is already taken by a different file, that conflict is what the
        person must settle first, so the review compares against the chapter's file instead.
        """
        upload.status = "pending_review"
        await self.session.flush()
        slot = await self._active_in_slot(upload.book_id, upload.chapter_number)
        reviews = ReviewService(self.session)
        if slot is not None and slot[0].id != near.upload.id:
            comparison = await self._compare(audio, slot[1])
            return await reviews.open(upload, audio, *slot, "chapter_slot_taken", comparison=comparison)
        return await reviews.open(
            upload,
            audio,
            near.upload,
            near.audio,
            "near_duplicate",
            near.similarity,
            near.comparison,
            match_type=near.match_type,
        )

    async def _active_in_slot(
        self, book_id: str | None, chapter_number: int | None
    ) -> tuple[Upload, AudioFile] | None:
        if book_id is None or chapter_number is None:
            return None
        row = (
            await self.session.execute(
                select(Upload, AudioFile)
                .join(AudioFile, AudioFile.id == Upload.audio_file_id)
                .where(
                    Upload.book_id == book_id,
                    Upload.chapter_number == chapter_number,
                    Upload.status == "active",
                )
            )
        ).first()
        return None if row is None else (row[0], row[1])

    async def _first_upload(self, audio_file: AudioFile) -> Upload | None:
        return (
            await self.session.execute(
                select(Upload)
                .where(Upload.audio_file_id == audio_file.id, Upload.is_duplicate.is_(False))
                .order_by(Upload.created_at, Upload.id)
                .limit(1)
            )
        ).scalar_one_or_none()

    def _outlier_rules(self) -> OutlierRules:
        s = self.settings
        return OutlierRules(
            min_seconds=s.outlier_min_seconds,
            max_seconds=s.outlier_max_seconds,
            book_min_chapters=s.outlier_book_min_chapters,
            low_ratio=s.outlier_book_low_ratio,
            high_ratio=s.outlier_book_high_ratio,
        )

    @staticmethod
    def _duplicate_out(
        original: Upload | None, near: NearMatch | None, original_book_title: str | None = None
    ) -> DuplicateOut:
        """An exact copy points at the first upload of the content; a near match at the chapter
        it sounds like. Only an exact copy counts as a duplicate: a near match is a choice."""
        if original is not None:
            match, match_type, score = original, "exact", 1.0
        elif near is not None:
            match, match_type, score = near.upload, near.match_type, round(near.similarity, 3)
        else:
            return DuplicateOut(is_duplicate=False)
        return DuplicateOut(
            is_duplicate=match_type == "exact",
            match_type=match_type,
            similarity=score,
            original_upload_id=match.id,
            original_filename=match.original_filename,
            original_uploaded_at=match.created_at,
            original_chapter_number=match.chapter_number,
            original_chapter_title=match.chapter_title,
            original_book_id=match.book_id,
            original_book_title=original_book_title,
        )

    @staticmethod
    def to_out(
        upload: Upload,
        audio: AudioFile,
        original: Upload | None,
        near: NearMatch | None,
        review: DuplicateReview | None,
        *,
        original_book_title: str | None = None,
    ) -> UploadOut:
        raw = audio.raw_metadata or {}
        seconds = float(audio.duration_s)
        return UploadOut(
            upload_id=upload.id,
            filename=upload.original_filename,
            book_id=upload.book_id,
            book_title=upload.book_title,
            chapter_number=upload.chapter_number,
            chapter_title=upload.chapter_title,
            uploaded_at=upload.created_at,
            status=upload.status,
            sha256=audio.sha256,
            duration=DurationOut(
                seconds=seconds,
                formatted=format_duration(seconds),
                is_outlier=upload.is_outlier,
                outlier_reason=upload.outlier_reason,
            ),
            quality=QualityOut(
                score=audio.quality_score,
                sound_checked=audio.sound_checked,
                meets_retail_spec=audio.meets_retail_spec,
                issues=list(audio.quality_issues),
                signals=SignalsOut(
                    bitrate_kbps=audio.bitrate_kbps,
                    bitrate_mode=audio.bitrate_mode,
                    sample_rate_hz=audio.sample_rate_hz,
                    channels=audio.channels,
                    mpeg_version=str(raw.get("mpeg_version", "1")),
                    layer=int(raw.get("layer", 3)),
                    size_bytes=audio.size_bytes,
                ),
            ),
            duplicate=UploadService._duplicate_out(original, near, original_book_title),
            review=ReviewOut(
                required=review is not None and review.status == "open",
                review_id=review.id if review else None,
                reason=review.reason if review else None,
                recommended_keep=review.recommended_keep if review else None,
            ),
        )
