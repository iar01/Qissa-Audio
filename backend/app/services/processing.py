"""The background half of an upload: queueing it, running it, and announcing the result.

The API enqueues one job per upload that needs the slow check (fingerprint, near-duplicate
search, chapter decision). The worker (`app/worker.py`) runs it. Both sides are safe to repeat:
the job id is derived from the upload id, so a second enqueue of a waiting job is ignored, and
`UploadService.settle` leaves an upload alone once it is no longer `processing`.
"""

import logging
import uuid
from datetime import UTC, datetime, timedelta

from arq import ArqRedis
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.analysis.fingerprint import Fingerprinter
from app.config import Settings
from app.db.models import Upload
from app.events import EventPublisher
from app.observability import request_id_var
from app.services.upload_service import Settled, UploadService
from app.storage import LocalStorage

logger = logging.getLogger(__name__)

JOB_NAME = "process_upload"
RECORDING_JOB_NAME = "finish_recording"


def job_id(upload_id: uuid.UUID | str) -> str:
    return f"upload:{upload_id}"


class JobQueue:
    """Puts uploads on the Redis queue. Best effort: if Redis is down the upload stays
    `processing` and the worker's sweep queues it again once Redis is back."""

    def __init__(self, redis: ArqRedis) -> None:
        self.redis = redis

    async def enqueue(self, upload_id: uuid.UUID) -> bool:
        try:
            await self.redis.enqueue_job(
                JOB_NAME, str(upload_id), request_id=request_id_var.get(), _job_id=job_id(upload_id)
            )
            return True
        except (RedisError, OSError) as exc:
            logger.warning("Could not queue upload %s (%s); the sweep will retry it", upload_id, exc)
            return False

    async def enqueue_recording(self, recording_id: uuid.UUID) -> bool:
        """Queues the join-and-encode step of a finished recording. Same rules as uploads."""
        try:
            await self.redis.enqueue_job(
                RECORDING_JOB_NAME,
                str(recording_id),
                request_id=request_id_var.get(),
                _job_id=f"recording:{recording_id}",
            )
            return True
        except (RedisError, OSError) as exc:
            logger.warning("Could not queue recording %s (%s); the sweep will retry it", recording_id, exc)
            return False


def processed_event(settled: Settled) -> dict[str, object]:
    upload, review = settled.upload, settled.review
    return {
        "upload_id": str(upload.id),
        "book_id": upload.book_id,
        "chapter_number": upload.chapter_number,
        "filename": upload.original_filename,
        "status": upload.status,
        "review_id": str(review.id) if review else None,
        "match_type": settled.near.match_type if settled.near else None,
    }


async def process_upload(
    sessionmaker: async_sessionmaker[AsyncSession],
    storage: LocalStorage,
    settings: Settings,
    fingerprinter: Fingerprinter | None,
    events: EventPublisher | None,
    upload_id: uuid.UUID,
) -> Settled | None:
    """Runs the background check for one upload and publishes `upload.processed`.

    Returns None when there was nothing to do (already settled, or unknown upload).
    """
    async with sessionmaker() as session:
        settled = await UploadService(session, storage, settings, fingerprinter).settle(upload_id)
    if settled is not None and events is not None:
        await events.publish("upload.processed", **processed_event(settled))
    return settled


async def stale_uploads(
    sessionmaker: async_sessionmaker[AsyncSession], older_than_seconds: int, limit: int = 500
) -> list[uuid.UUID]:
    """Uploads still `processing` after the given time: their job was lost or never queued."""
    cutoff = datetime.now(UTC) - timedelta(seconds=older_than_seconds)
    async with sessionmaker() as session:
        rows = await session.execute(
            select(Upload.id)
            .where(Upload.status == "processing", Upload.created_at < cutoff)
            .order_by(Upload.created_at)
            .limit(limit)
        )
        return list(rows.scalars())
