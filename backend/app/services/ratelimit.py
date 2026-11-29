"""Fixed-window rate limits counted in Redis, shared by every API process.

Each key counts hits in the current window and expires with it. Fixed windows let a client send
up to twice the limit across a window boundary, which is fine for slowing down password guessing
and upload floods; it is not meant as exact quota accounting.

If Redis is unreachable the check is skipped: a Redis outage should not lock everyone out.
"""

import contextlib
import logging
from dataclasses import dataclass

from redis.asyncio import Redis
from redis.exceptions import RedisError

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Verdict:
    allowed: bool
    retry_after: int = 0  # seconds until the window resets, when not allowed


class RateLimiter:
    def __init__(self, redis: Redis, prefix: str) -> None:
        self.redis = redis
        self.prefix = prefix

    async def hit(self, key: str, limit: int, window_seconds: int) -> Verdict:
        """Counts one hit on `key`. Not allowed once there are more than `limit` in the window."""
        if limit <= 0:
            return Verdict(True)
        name = f"{self.prefix}:{key}"
        try:
            async with self.redis.pipeline(transaction=True) as pipe:
                pipe.incr(name)
                pipe.ttl(name)
                count, ttl = await pipe.execute()
            if ttl < 0:
                # First hit of the window (EXPIRE NX would do this in one step, but needs Redis 7).
                await self.redis.expire(name, window_seconds)
                ttl = window_seconds
        except (RedisError, OSError, TimeoutError) as exc:
            log.warning("rate limit check skipped, Redis unavailable: %s", exc)
            return Verdict(True)
        if count > limit:
            return Verdict(False, max(int(ttl), 1))
        return Verdict(True)

    async def clear(self, key: str) -> None:
        with contextlib.suppress(RedisError, OSError, TimeoutError):
            await self.redis.delete(f"{self.prefix}:{key}")
