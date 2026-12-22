"""The API's one Redis connection pool (rate limits today).

The background worker (`app/worker.py`) opens its own connection through
arq, from the same `REDIS_URL`.
"""

from functools import lru_cache

from redis.asyncio import Redis

from app.core.config import settings


@lru_cache
def get_redis() -> Redis:
    if not settings.redis_url:
        raise RuntimeError("REDIS_URL is not set")

    return Redis.from_url(settings.redis_url)
