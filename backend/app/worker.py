"""Background worker: runs the slow part of each upload off the request path.

Start it with `python -m app.worker` (Docker Compose runs it as the `worker` service). Run as
many worker containers as the CPU allows; Redis hands each job to exactly one of them, and the
database constraints still decide any race between two uploads for the same chapter.

Jobs:
- `process_upload(upload_id)`: fingerprint, near-duplicate search, chapter decision. Retried
  with backoff (2, 4, 8 s) on errors such as a dropped database connection.
- `finish_recording(recording_id)`: joins a browser recording's chunks, encodes the MP3 and
  uploads it as the chapter, which then gets the same check as above. Retried the same way.
- `sweep_stale` (every minute, and at start-up): re-queues uploads stuck in `processing` and
  recordings stuck in `finishing`, for example because Redis was down or lost its data.
- `clean_storage` (every night at 03:30 UTC): removes files nothing points to and chapters
  replaced more than `retired_retention_days` ago (app/services/cleanup.py). arq runs a cron
  job once per run across all worker containers.
"""

import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, ClassVar

from arq import Retry, cron, func
from arq.connections import RedisSettings
from arq.worker import run_worker
from prometheus_client import start_http_server

from app import metrics
from app.analysis.fingerprint import Fingerprinter
from app.config import get_settings
from app.db.session import create_engine, create_sessionmaker
from app.events import EventPublisher
from app.observability import configure_logging, job_var, request_id_var
from app.services.cleanup import Cleanup
from app.services.processing import (
    JOB_NAME,
    RECORDING_JOB_NAME,
    JobQueue,
    process_upload,
    stale_uploads,
)
from app.services.recordings import finish_recording, mark_failed, stale_recordings
from app.storage import LocalStorage

logger = logging.getLogger("app.worker")
settings = get_settings()


async def startup(ctx: dict[str, Any]) -> None:
    engine = create_engine(settings)
    ctx["engine"] = engine
    ctx["sessionmaker"] = create_sessionmaker(engine)
    ctx["storage"] = LocalStorage(settings.audio_dir)
    ctx["fingerprinter"] = Fingerprinter(
        settings.fpcalc_path,
        settings.fingerprint_seconds,
        settings.fingerprint_concurrency,
        settings.fingerprint_timeout_seconds,
    )
    # arq's own Redis connection publishes the events and re-queues stale jobs.
    ctx["events"] = EventPublisher(ctx["redis"], settings.events_channel)
    ctx["jobs"] = JobQueue(ctx["redis"])


async def shutdown(ctx: dict[str, Any]) -> None:
    await ctx["engine"].dispose()


@asynccontextmanager
async def observed(ctx: dict[str, Any], job: str, request_id: str | None) -> AsyncIterator[None]:
    """Log lines inside the job carry its ID and the request that queued it; the run is counted
    in the metrics as ok, retry or failed."""
    job_token = job_var.set(ctx.get("job_id") or job)
    request_token = request_id_var.set(request_id)
    start = time.perf_counter()
    result = "failed"
    try:
        yield
        result = "ok"
    except Retry:
        result = "retry"
        raise
    finally:
        metrics.JOBS.labels(job, result).inc()
        metrics.JOB_DURATION.labels(job).observe(time.perf_counter() - start)
        request_id_var.reset(request_token)
        job_var.reset(job_token)


async def run_process_upload(ctx: dict[str, Any], upload_id: str, request_id: str | None = None) -> str:
    async with observed(ctx, JOB_NAME, request_id):
        return await _process_upload(ctx, upload_id)


async def _process_upload(ctx: dict[str, Any], upload_id: str) -> str:
    try:
        settled = await process_upload(
            ctx["sessionmaker"],
            ctx["storage"],
            settings,
            ctx["fingerprinter"],
            ctx["events"],
            uuid.UUID(upload_id),
        )
    except Exception as exc:
        tries = ctx["job_try"]
        if tries < settings.job_max_tries:
            logger.warning("Upload %s failed on try %d (%s); retrying", upload_id, tries, exc)
            raise Retry(defer=2**tries) from exc
        # Out of tries. The upload stays `processing`, so the sweep picks it up again later.
        logger.exception("Upload %s failed %d times; leaving it for the sweep", upload_id, tries)
        raise
    return settled.upload.status if settled else "skipped"


async def run_finish_recording(ctx: dict[str, Any], recording_id: str, request_id: str | None = None) -> str:
    async with observed(ctx, RECORDING_JOB_NAME, request_id):
        return await _finish_recording(ctx, recording_id)


async def _finish_recording(ctx: dict[str, Any], recording_id: str) -> str:
    try:
        result = await finish_recording(
            ctx["sessionmaker"],
            ctx["storage"],
            settings,
            ctx["fingerprinter"],
            ctx["events"],
            uuid.UUID(recording_id),
        )
    except Exception as exc:
        tries = ctx["job_try"]
        if tries < settings.job_max_tries:
            logger.warning("Recording %s failed on try %d (%s); retrying", recording_id, tries, exc)
            raise Retry(defer=2**tries) from exc
        logger.exception("Recording %s failed %d times", recording_id, tries)
        # The chunks are kept, so the narrator can try again from the book page.
        await mark_failed(
            ctx["sessionmaker"],
            ctx["events"],
            uuid.UUID(recording_id),
            "Saving the recording failed. Try again.",
        )
        raise
    return result.recording.status if result else "skipped"


async def sweep_stale(ctx: dict[str, Any]) -> int:
    stale = await stale_uploads(ctx["sessionmaker"], settings.stale_processing_seconds)
    queued = 0
    for upload_id in stale:
        queued += await ctx["jobs"].enqueue(upload_id)
    if stale:
        logger.info("Sweep found %d stuck uploads and queued %d", len(stale), queued)
    # Encoding a long chapter takes a while, so wait the full job timeout before calling it stuck.
    recordings = await stale_recordings(ctx["sessionmaker"], settings.recording_timeout_seconds * 2)
    for recording_id in recordings:
        queued += await ctx["jobs"].enqueue_recording(recording_id)
    if recordings:
        logger.info("Sweep found %d stuck recordings", len(recordings))
    return queued


async def clean_storage(ctx: dict[str, Any]) -> str:
    async with observed(ctx, "clean_storage", None):
        report = await Cleanup(ctx["sessionmaker"], settings).run()
    for book_id in report.book_ids:
        await ctx["events"].publish("book.changed", book_id=book_id)
    return report.summary()


class WorkerSettings:
    # The API enqueues jobs by this name.
    functions: ClassVar = [
        func(run_process_upload, name=JOB_NAME),
        func(run_finish_recording, name=RECORDING_JOB_NAME, timeout=settings.recording_timeout_seconds + 60),
    ]
    cron_jobs: ClassVar = [
        cron(sweep_stale, second=0, run_at_startup=True, timeout=60),
        cron(clean_storage, hour=3, minute=30, second=0, timeout=1800),
    ]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    max_jobs = settings.worker_concurrency
    job_timeout = settings.job_timeout_seconds
    max_tries = settings.job_max_tries
    keep_result = 60
    health_check_interval = 30


if __name__ == "__main__":
    configure_logging(settings.log_format, settings.log_level)
    if settings.worker_metrics_port:
        start_http_server(settings.worker_metrics_port)  # this container's job metrics
    run_worker(WorkerSettings)  # type: ignore[arg-type]
