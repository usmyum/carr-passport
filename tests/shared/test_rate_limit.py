"""The Redis rate-limit store, against an in-process fake Redis."""

import fakeredis
import pytest
from httpx import AsyncClient
from redis.exceptions import ConnectionError as RedisConnectionError

from app.main import app
from app.shared import rate_limit
from app.shared.rate_limit import (
    RateLimitStore,
    RedisRateLimitStore,
    get_rate_limit_store,
)


@pytest.fixture
def fake_redis(monkeypatch) -> fakeredis.FakeAsyncRedis:
    redis = fakeredis.FakeAsyncRedis()
    monkeypatch.setattr(rate_limit, "get_redis", lambda: redis)

    return redis


async def test_redis_store_counts_within_a_window(fake_redis):
    store = RedisRateLimitStore()

    counts = [(await store.hit("k", 60))[0] for _ in range(3)]

    assert counts == [1, 2, 3]
    assert 0 < await fake_redis.ttl("k") <= 60


async def test_redis_store_keeps_the_window_clock(fake_redis):
    """Later hits must not push the reset further away."""

    store = RedisRateLimitStore()

    await store.hit("k", 60)
    await fake_redis.expire("k", 5)

    _, retry_after = await store.hit("k", 60)

    assert retry_after <= 5


async def test_login_limit_is_shared_through_redis(client: AsyncClient, fake_redis):
    """Two stores = two API processes; they see the same count."""

    processes = iter([RedisRateLimitStore(), RedisRateLimitStore()] * 6)
    app.dependency_overrides[get_rate_limit_store] = lambda: next(processes)

    payload = {"email": "nobody@example.com", "password": "wrong"}

    statuses = [
        (await client.post("/api/v1/auth/login", json=payload)).status_code
        for _ in range(11)
    ]

    assert statuses[-1] == 429


class DownStore(RateLimitStore):
    async def hit(self, key: str, window_seconds: int) -> tuple[int, int]:
        raise RedisConnectionError("redis is down")


async def test_redis_outage_fails_open(client: AsyncClient):
    """No Redis shouldn't mean nobody can log in."""

    app.dependency_overrides[get_rate_limit_store] = DownStore

    payload = {"email": "nobody@example.com", "password": "wrong"}

    statuses = {
        (await client.post("/api/v1/auth/login", json=payload)).status_code
        for _ in range(12)
    }

    assert statuses == {401}
