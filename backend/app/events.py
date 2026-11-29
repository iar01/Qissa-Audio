"""Live events over Redis pub/sub, fanned out to browsers as Server-Sent Events.

Events are published after the database commit, so a browser never hears about a change
that might still roll back. Every API worker process keeps one Redis subscription
(`EventHub`) and copies each event to the SSE clients it serves, so a thousand open tabs
cost one Redis connection per process.

Events are hints, not the source of truth: a client that misses one (for example while
reconnecting) refetches from the REST API, which always has the full state.
"""

import asyncio
import contextlib
import json
import logging
from collections.abc import AsyncIterator
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)

CHANNEL = "qissa:events"
# A client that stops reading is dropped rather than holding memory without bound.
MAX_BUFFERED = 200


class EventPublisher:
    """Publishes events. Best effort: a Redis outage must never fail an upload or a decision."""

    def __init__(self, redis: Redis, channel: str = CHANNEL) -> None:
        self.redis = redis
        self.channel = channel

    async def publish(self, event_type: str, **data: Any) -> None:
        payload = json.dumps({"type": event_type, **data}, default=str)
        try:
            await self.redis.publish(self.channel, payload)
        except (RedisError, OSError) as exc:
            logger.warning("Could not publish %s event: %s", event_type, exc)


class EventHub:
    """One Redis subscription per process, shared by every SSE client in it. Reconnects on loss."""

    def __init__(self, redis: Redis, channel: str = CHANNEL, retry_seconds: float = 3.0) -> None:
        self.redis = redis
        self.channel = channel
        self._retry = retry_seconds
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._task: asyncio.Task[None] | None = None
        self.connected = asyncio.Event()

    def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name="event-hub")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    @contextlib.asynccontextmanager
    async def subscribe(self) -> AsyncIterator[asyncio.Queue[dict[str, Any]]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(MAX_BUFFERED)
        self._subscribers.add(queue)
        try:
            yield queue
        finally:
            self._subscribers.discard(queue)

    def _deliver(self, event: dict[str, Any]) -> None:
        for queue in list(self._subscribers):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                self._subscribers.discard(queue)

    async def _run(self) -> None:
        while True:
            pubsub = self.redis.pubsub(ignore_subscribe_messages=True)
            try:
                await pubsub.subscribe(self.channel)
                self.connected.set()
                logger.info("Listening for live events on %s", self.channel)
                async for message in pubsub.listen():
                    try:
                        self._deliver(json.loads(message["data"]))
                    except (ValueError, TypeError):
                        logger.warning("Ignoring malformed event")
            except asyncio.CancelledError:
                raise
            except (RedisError, OSError) as exc:
                logger.warning("Live events unavailable (%s); retrying", exc)
            finally:
                self.connected.clear()
                with contextlib.suppress(Exception):
                    await pubsub.aclose()
            await asyncio.sleep(self._retry)
