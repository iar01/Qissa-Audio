"""The queued path: the API answers `processing`, the worker settles the upload later.

The rest of the suite runs the background step inside the request (`inline_jobs=True`).
These tests switch that off, catch the job instead of sending it to Redis, and run it by hand
the way the worker would. The live-event tests need Redis and are skipped without it.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.config import Settings
from app.events import EventHub, EventPublisher
from app.main import create_app
from app.services.processing import process_upload, stale_uploads
from app.storage import LocalStorage
from tests.conftest import signed_in_client


class RecordingQueue:
    """Stands in for the Redis queue: remembers what was enqueued."""

    def __init__(self) -> None:
        self.queued: list[uuid.UUID] = []

    async def enqueue(self, upload_id: uuid.UUID) -> bool:
        self.queued.append(upload_id)
        return True


@pytest.fixture
async def queued_app(app: FastAPI, settings: Settings) -> AsyncIterator[FastAPI]:
    # Depending on `app` empties the tables first.
    application = create_app(settings.model_copy(update={"inline_jobs": False}))
    async with application.router.lifespan_context(application):
        application.state.jobs = RecordingQueue()
        yield application


@pytest.fixture
async def queued_client(queued_app: FastAPI, user_token: str) -> AsyncIterator[httpx.AsyncClient]:
    # Both apps share the database, so the session made for `app` works here too.
    async with signed_in_client(queued_app, user_token) as http:
        yield http


async def post(client: httpx.AsyncClient, fixture_bytes, name: str, **fields: str) -> httpx.Response:
    return await client.post(
        "/api/upload", files={"file": (name, fixture_bytes(name), "audio/mpeg")}, data=fields
    )


async def run_job(app: FastAPI, upload_id: str, events: EventPublisher | None = None):
    state = app.state
    return await process_upload(
        state.sessionmaker,
        LocalStorage(state.settings.audio_dir),
        state.settings,
        state.fingerprinter,
        events,
        uuid.UUID(upload_id),
    )


async def test_new_chapter_is_processing_and_queued(queued_app, queued_client, fixture_bytes) -> None:
    response = await post(queued_client, fixture_bytes, "book_ch1.mp3", book_id="river", chapter_number="1")

    body = response.json()
    assert response.status_code == 201
    assert body["status"] == "processing"
    # Everything the request can know is already there.
    assert body["duration"]["seconds"] > 0
    assert 1 <= body["quality"]["score"] <= 10
    assert body["duplicate"]["is_duplicate"] is False
    assert body["review"]["required"] is False
    assert queued_app.state.jobs.queued == [uuid.UUID(body["upload_id"])]

    shown = (await queued_client.get(f"/api/uploads/{body['upload_id']}")).json()
    assert shown["status"] == "processing"


async def test_upload_without_a_book_is_final_at_once(queued_app, queued_client, fixture_bytes) -> None:
    response = await post(queued_client, fixture_bytes, "good_192k_cbr.mp3")

    assert response.json()["status"] == "active"
    assert queued_app.state.jobs.queued == []


async def test_exact_copy_is_final_at_once(queued_app, queued_client, fixture_bytes) -> None:
    await post(queued_client, fixture_bytes, "book_ch1.mp3", book_id="river", chapter_number="1")
    copy = await post(queued_client, fixture_bytes, "book_ch1.mp3", book_id="river", chapter_number="1")

    assert copy.status_code == 200
    assert copy.json()["status"] == "duplicate"
    assert len(queued_app.state.jobs.queued) == 1  # only the first one needs the check


async def test_job_settles_the_upload_once(queued_app, queued_client, fixture_bytes) -> None:
    body = (
        await post(queued_client, fixture_bytes, "book_ch1.mp3", book_id="river", chapter_number="1")
    ).json()

    settled = await run_job(queued_app, body["upload_id"])
    again = await run_job(queued_app, body["upload_id"])

    assert settled is not None and settled.upload.status == "active"
    assert again is None  # a retried or duplicated job changes nothing
    shown = (await queued_client.get(f"/api/uploads/{body['upload_id']}")).json()
    assert shown["status"] == "active"


async def test_job_opens_a_review_when_the_chapter_is_taken(queued_app, queued_client, fixture_bytes) -> None:
    first = (
        await post(queued_client, fixture_bytes, "book_ch1.mp3", book_id="river", chapter_number="1")
    ).json()
    await run_job(queued_app, first["upload_id"])
    second = (
        await post(queued_client, fixture_bytes, "good_192k_cbr.mp3", book_id="river", chapter_number="1")
    ).json()

    settled = await run_job(queued_app, second["upload_id"])

    assert settled is not None and settled.upload.status == "pending_review"
    assert settled.review is not None
    summary = (await queued_client.get("/api/reviews/summary")).json()
    assert summary == {"open": 1, "processing": 0}


async def test_parallel_jobs_for_one_chapter_pick_one_file(queued_app, queued_client, fixture_bytes) -> None:
    a = (await post(queued_client, fixture_bytes, "book_ch1.mp3", book_id="river", chapter_number="1")).json()
    b = (
        await post(queued_client, fixture_bytes, "good_192k_cbr.mp3", book_id="river", chapter_number="1")
    ).json()

    results = await asyncio.gather(run_job(queued_app, a["upload_id"]), run_job(queued_app, b["upload_id"]))

    statuses = sorted(r.upload.status for r in results if r is not None)
    assert statuses == ["active", "pending_review"]


async def test_sweep_finds_only_uploads_still_processing(queued_app, queued_client, fixture_bytes) -> None:
    body = (
        await post(queued_client, fixture_bytes, "book_ch1.mp3", book_id="river", chapter_number="1")
    ).json()
    upload_id = uuid.UUID(body["upload_id"])
    sessionmaker = queued_app.state.sessionmaker

    assert await stale_uploads(sessionmaker, older_than_seconds=3600) == []  # too recent to count
    assert await stale_uploads(sessionmaker, older_than_seconds=-60) == [upload_id]
    await run_job(queued_app, body["upload_id"])
    assert await stale_uploads(sessionmaker, older_than_seconds=-60) == []


# Live events ------------------------------------------------------------------------------------


@pytest.fixture
async def redis(settings: Settings) -> AsyncIterator[Redis]:
    client = Redis.from_url(settings.redis_url, socket_connect_timeout=1)
    try:
        await client.ping()
    except (RedisError, OSError):
        await client.aclose()
        pytest.skip(f"Redis is not reachable at {settings.redis_url}")
    yield client
    await client.aclose()


@pytest.fixture
async def hub(redis: Redis, settings: Settings) -> AsyncIterator[EventHub]:
    event_hub = EventHub(redis, settings.events_channel)
    event_hub.start()
    await asyncio.wait_for(event_hub.connected.wait(), 5)
    yield event_hub
    await event_hub.stop()


async def test_finished_job_announces_the_result(
    hub: EventHub, redis: Redis, settings: Settings, queued_app, queued_client, fixture_bytes
) -> None:
    body = (
        await post(queued_client, fixture_bytes, "book_ch1.mp3", book_id="river", chapter_number="1")
    ).json()

    async with hub.subscribe() as queue:
        await run_job(queued_app, body["upload_id"], EventPublisher(redis, settings.events_channel))
        event = await asyncio.wait_for(queue.get(), 5)

    assert event["type"] == "upload.processed"
    assert event["upload_id"] == body["upload_id"]
    assert event["status"] == "active"
    assert event["review_id"] is None


async def test_publishing_without_redis_does_not_fail() -> None:
    unreachable = Redis.from_url("redis://127.0.0.1:1/0", socket_connect_timeout=0.5)
    try:
        await EventPublisher(unreachable).publish("upload.processed", upload_id="x")  # no exception
    finally:
        await unreachable.aclose()
