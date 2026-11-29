"""Finding a re-recorded take of a chapter already in the book.

Runs in the background step of an upload (UploadService.settle), after the Chromaprint check
found no match. Voice features are computed once per audio file and stored in take_features,
so each later comparison only reads them back.
"""

import logging
from dataclasses import dataclass

from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.analysis.voice import (
    FEATURE_VERSION,
    MAX_PACE_RATIO,
    DecodeError,
    TakeMatch,
    VoiceFeatures,
    compare,
    features_for,
)
from app.config import Settings
from app.db.models import AudioFile, TakeFeatures, Upload
from app.storage import LocalStorage

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RetakeMatch:
    upload: Upload
    audio: AudioFile
    match: TakeMatch


class TakeMatcher:
    def __init__(self, session: AsyncSession, storage: LocalStorage, settings: Settings) -> None:
        self.session = session
        self.storage = storage
        self.settings = settings

    async def features(self, audio: AudioFile) -> VoiceFeatures | None:
        """The file's voice features: stored ones if current, otherwise computed and stored.
        None if the file cannot be decoded (the check is then skipped, never the upload)."""
        stored = await self.session.get(TakeFeatures, audio.id)
        if stored is not None and stored.version == FEATURE_VERSION:
            return VoiceFeatures.from_bytes(stored.steps)
        path = self.storage.path_for(audio.storage_key)
        try:
            computed = await run_in_threadpool(features_for, path, self.settings.ffmpeg_path)
        except DecodeError as exc:
            logger.warning("Could not read %s for take matching: %s", audio.storage_key, exc)
            return None
        values = {
            "version": FEATURE_VERSION,
            "speech_seconds": round(computed.speech_seconds, 1),
            "steps": computed.to_bytes(),
        }
        await self.session.execute(
            insert(TakeFeatures)
            .values(audio_file_id=audio.id, **values)
            .on_conflict_do_update(index_elements=[TakeFeatures.audio_file_id], set_=values)
        )
        return computed

    async def best_match(self, audio: AudioFile, upload: Upload) -> RetakeMatch | None:
        """The active chapter of the same book that this file most likely re-reads, if any."""
        if not self.settings.take_matching or not upload.book_id:
            return None
        new = await self.features(audio)
        if new is None or len(new.steps) == 0:
            return None
        seconds = float(audio.duration_s)
        order = [func.abs(AudioFile.duration_s - seconds)]
        if upload.chapter_number is not None:
            order.insert(0, case((Upload.chapter_number == upload.chapter_number, 0), else_=1))
        rows = await self.session.execute(
            select(Upload, AudioFile)
            .join(AudioFile, AudioFile.id == Upload.audio_file_id)
            .where(
                Upload.book_id == upload.book_id,
                Upload.status == "active",
                AudioFile.id != audio.id,
                # Pauses differ between takes, so allow a wider gap than in speech time.
                AudioFile.duration_s.between(
                    seconds / (MAX_PACE_RATIO * 1.25), seconds * MAX_PACE_RATIO * 1.25
                ),
            )
            .order_by(*order, Upload.created_at)
            .limit(self.settings.retake_candidates)
        )
        candidates = []
        for other_upload, other_audio in rows:
            old = await self.features(other_audio)
            if old is not None:
                candidates.append((other_upload, other_audio, old))
        if not candidates:
            return None

        def compare_all() -> list[TakeMatch | None]:
            return [compare(old, new) for _, _, old in candidates]

        results = await run_in_threadpool(compare_all)
        scored = [(r, c) for r, c in zip(results, candidates, strict=True) if r is not None]
        if not scored:
            return None
        best, (match_upload, match_audio, _) = max(scored, key=lambda pair: pair[0].similarity)
        if best.similarity < self.settings.retake_threshold:
            return None
        return RetakeMatch(match_upload, match_audio, best)
