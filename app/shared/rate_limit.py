"""A small fixed-window rate limiter, used as a FastAPI dependency.

    @router.post("/login", dependencies=[Depends(rate_limit("login", 10, 60))])

Counts live in Redis when `REDIS_URL` is set, so every API process and
server shares them. Without it they live in this process's memory, which is
only right for a single process (and for tests).
"""

import logging
import time
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from functools import lru_cache

from fastapi import Depends, Request
from redis.exceptions import RedisError

from app.core.config import settings
from app.shared.exceptions import TooManyRequestsException
from app.shared.redis import get_redis

logger = logging.getLogger(__name__)


class RateLimitStore(ABC):

    @abstractmethod
    async def hit(self, key: str, window_seconds: int) -> tuple[int, int]:
        """Count one request against `key`.

        Returns (requests in the current window, seconds until it resets).
        A window starts with the first request after the last one ended.
        """


class MemoryRateLimitStore(RateLimitStore):

    def __init__(self):
        # key -> (window start, hits in that window)
        self._hits: dict[str, tuple[float, int]] = {}

    async def hit(self, key: str, window_seconds: int) -> tuple[int, int]:
        now = time.monotonic()

        window_start, count = self._hits.get(key, (0.0, 0))

        if now - window_start >= window_seconds:
            window_start, count = now, 0

        self._hits[key] = (window_start, count + 1)

        return count + 1, int(window_seconds - (now - window_start)) + 1


class RedisRateLimitStore(RateLimitStore):

    async def hit(self, key: str, window_seconds: int) -> tuple[int, int]:
        redis = get_redis()

        # One round trip: count the hit, start the window's clock if this
        # is its first hit (NX leaves a running clock alone), read the clock.
        async with redis.pipeline(transaction=True) as pipe:
            pipe.incr(key)
            pipe.expire(key, window_seconds, nx=True)
            pipe.ttl(key)
            count, _, ttl = await pipe.execute()

        return count, max(ttl, 1)


@lru_cache
def get_rate_limit_store() -> RateLimitStore:
    if settings.redis_url:
        return RedisRateLimitStore()

    return MemoryRateLimitStore()


def rate_limit(
    scope: str,
    max_requests: int,
    window_seconds: int,
) -> Callable[..., Awaitable[None]]:
    """Allow `max_requests` per client IP per `window_seconds` for `scope`."""

    async def dependency(
        request: Request,
        store: RateLimitStore = Depends(get_rate_limit_store),
    ) -> None:

        # Behind a proxy/load balancer this is the proxy's IP; run uvicorn
        # with --proxy-headers there so it reflects the real client.
        client = request.client.host if request.client else "unknown"

        try:
            count, retry_after = await store.hit(
                f"rate-limit:{scope}:{client}",
                window_seconds,
            )
        except RedisError:
            # Fail open: a Redis outage shouldn't lock everyone out of
            # logging in. It's logged so the outage gets noticed.
            logger.exception("Rate limiter unavailable; allowing request")
            return

        if count > max_requests:
            raise TooManyRequestsException(
                f"Too many attempts. Try again in {retry_after} seconds."
            )

    return dependency
