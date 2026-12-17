"""Unit, concurrency, expiry, HTTP 429, Redis-failure, and optional live-Redis rate limit tests."""

import asyncio
import math
import os
from collections.abc import AsyncIterator
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import Request
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core.config import Settings, get_settings
from app.core.exceptions import RateLimitExceededError, ServiceUnavailableError
from app.infrastructure.database import get_db_session
from app.infrastructure.rate_limit import (
    RateLimitBucket,
    RedisRateLimiter,
    build_auth_buckets,
    extract_client_ip,
)
from app.main import create_app
from app.modules.identity.auth_router import get_auth_rate_limiter


class AtomicInMemoryRedisEval:
    """Deterministic in-memory simulator of SLIDING_WINDOW_LUA with asyncio.Lock atomicity."""

    def __init__(self) -> None:
        self.sets: dict[str, list[tuple[int, str]]] = {}
        self._lock = asyncio.Lock()

    async def eval(self, script: str, numkeys: int, *keys_and_args: Any) -> list[int]:
        assert numkeys == 1
        key = str(keys_and_args[0])
        now_ms = int(keys_and_args[1])
        window_ms = int(keys_and_args[2])
        limit = int(keys_and_args[3])
        member = str(keys_and_args[4])
        cutoff = now_ms - window_ms

        async with self._lock:
            entries = [(ts, m) for ts, m in self.sets.get(key, []) if ts > cutoff]
            if len(entries) >= limit:
                oldest_ts = min(ts for ts, _ in entries)
                retry_ms = max(1000, (oldest_ts + window_ms) - now_ms)
                self.sets[key] = entries
                return [0, len(entries), retry_ms]
            entries.append((now_ms, member))
            self.sets[key] = entries
            return [1, len(entries), 0]


class BrokenRedisClient:
    async def eval(self, script: str, numkeys: int, *keys_and_args: Any) -> Any:
        raise RedisConnectionError("Simulated Redis connection failure")


def _fake_request(peer_ip: str, xff: str | None = None) -> Request:
    headers = []
    if xff is not None:
        headers.append((b"x-forwarded-for", xff.encode("utf-8")))
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/auth/login",
        "headers": headers,
        "client": (peer_ip, 54321),
    }
    return Request(scope)


def test_extract_client_ip_ignores_untrusted_forwarded_header() -> None:
    req = _fake_request("203.0.113.10", xff="198.51.100.99")
    assert extract_client_ip(req, trusted_proxy_cidrs=[]) == "203.0.113.10"
    assert extract_client_ip(req, trusted_proxy_cidrs=["10.0.0.0/8"]) == "203.0.113.10"


def test_extract_client_ip_uses_rightmost_untrusted_hop_for_trusted_proxy() -> None:
    req = _fake_request("10.0.0.5", xff="1.2.3.4, 198.51.100.77, 10.0.0.2")
    assert extract_client_ip(req, trusted_proxy_cidrs=["10.0.0.0/8"]) == "198.51.100.77"


def test_auth_buckets_hash_pii_and_tokens() -> None:
    settings = Settings(app_env="test")
    login_buckets = build_auth_buckets(
        action="login",
        client_ip="203.0.113.9",
        identifier="Alice@Example.com",
        settings=settings,
    )
    assert all("alice" not in b.key.lower() for b in login_buckets)
    assert all("203.0.113.9" not in b.key for b in login_buckets)

    reset_buckets = build_auth_buckets(
        action="reset_password",
        client_ip="203.0.113.9",
        identifier="super-secret-reset-token-value",
        settings=settings,
    )
    assert all("super-secret" not in b.key for b in reset_buckets)


async def test_sliding_window_limit_and_expiry() -> None:
    fake_redis = AtomicInMemoryRedisEval()
    now = [1_700_000_000_000]
    limiter = RedisRateLimiter(redis_client=fake_redis, clock_ms=lambda: now[0])
    bucket = RateLimitBucket(key="ubp:sys:rl:test:exp", limit=3, window_seconds=10)

    for _ in range(3):
        await limiter.enforce([bucket])

    with pytest.raises(RateLimitExceededError) as exc_info:
        await limiter.enforce([bucket])
    assert exc_info.value.status_code == 429
    assert exc_info.value.retry_after_seconds == 10

    # Advance 10.1 seconds -> window expired, requests allowed again
    now[0] += 10_100
    await limiter.enforce([bucket])


async def test_concurrent_requests_respect_exact_limit() -> None:
    fake_redis = AtomicInMemoryRedisEval()
    limiter = RedisRateLimiter(redis_client=fake_redis, clock_ms=lambda: 1_700_000_000_000)
    bucket = RateLimitBucket(key="ubp:sys:rl:test:concurrent", limit=5, window_seconds=60)

    async def _attempt() -> bool:
        try:
            await limiter.enforce([bucket])
            return True
        except RateLimitExceededError:
            return False

    results = await asyncio.gather(*[_attempt() for _ in range(25)])
    assert sum(results) == 5
    assert results.count(False) == 20


async def test_redis_failure_modes_fail_open_and_fail_closed() -> None:
    bucket = RateLimitBucket(key="ubp:sys:rl:test:down", limit=5, window_seconds=60)

    open_limiter = RedisRateLimiter(redis_client=BrokenRedisClient(), fail_mode="fail_open")
    await open_limiter.enforce([bucket])  # Must not raise

    closed_limiter = RedisRateLimiter(redis_client=BrokenRedisClient(), fail_mode="fail_closed")
    with pytest.raises(ServiceUnavailableError) as exc_info:
        await closed_limiter.enforce([bucket])
    assert exc_info.value.status_code == 503


async def test_auth_endpoints_return_429_with_retry_after_header() -> None:
    fake_redis = AtomicInMemoryRedisEval()
    settings = Settings(
        app_env="test",
        auth_rate_limit_enabled=True,
        auth_login_ip_limit=10,
        auth_login_email_limit=2,
        auth_login_window_seconds=60,
        auth_forgot_ip_limit=10,
        auth_forgot_email_limit=2,
        auth_forgot_window_seconds=300,
        auth_reset_ip_limit=10,
        auth_reset_token_limit=2,
        auth_reset_window_seconds=300,
    )
    app = create_app(settings)
    limiter = RedisRateLimiter(redis_client=fake_redis, clock_ms=lambda: 1_700_000_000_000)

    # Lightweight stub DB session so rate limiting is exercised before/without real DB rows
    stub_session = AsyncMock()
    stub_session.add = MagicMock()
    stub_session.add_all = MagicMock()
    stub_result = AsyncMock()
    stub_result.scalar_one_or_none = lambda: None
    stub_session.execute = AsyncMock(return_value=stub_result)

    async def _override_db() -> AsyncIterator[Any]:
        yield stub_session

    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_auth_rate_limiter] = lambda: limiter
    app.dependency_overrides[get_db_session] = _override_db

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        # 1. /auth/login throttles after 2 attempts for the same email (nonexistent account)
        for _ in range(2):
            r = await client.post(
                "/api/v1/auth/login",
                json={"email": "unknown@ubp-corp.com", "password": "SomePassword123!"},
            )
            assert r.status_code == 401
        r_429 = await client.post(
            "/api/v1/auth/login",
            json={"email": "unknown@ubp-corp.com", "password": "SomePassword123!"},
        )
        assert r_429.status_code == 429
        assert r_429.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
        assert int(r_429.headers["Retry-After"]) >= 1

        # 2. /auth/forgot-password throttles after 2 attempts
        for _ in range(2):
            r = await client.post(
                "/api/v1/auth/forgot-password",
                json={"email": "nobody@ubp-corp.com"},
            )
            assert r.status_code == 200
        f_429 = await client.post(
            "/api/v1/auth/forgot-password",
            json={"email": "nobody@ubp-corp.com"},
        )
        assert f_429.status_code == 429
        assert f_429.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
        assert int(f_429.headers["Retry-After"]) >= 1

        # 3. /auth/reset-password throttles after 2 attempts for the same token
        for _ in range(2):
            r = await client.post(
                "/api/v1/auth/reset-password",
                json={
                    "token": "a-valid-length-invalid-token-1234",
                    "new_password": "NewPassword123!",
                },
            )
            assert r.status_code == 400
        rp_429 = await client.post(
            "/api/v1/auth/reset-password",
            json={"token": "a-valid-length-invalid-token-1234", "new_password": "NewPassword123!"},
        )
        assert rp_429.status_code == 429
        assert rp_429.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
        assert int(rp_429.headers["Retry-After"]) >= 1


TEST_REDIS_URL = os.getenv("TEST_REDIS_URL", "")


@pytest.mark.skipif(not TEST_REDIS_URL, reason="Set TEST_REDIS_URL to run live Redis Lua test.")
async def test_live_redis_sliding_window_lua_script() -> None:
    client = Redis.from_url(TEST_REDIS_URL, decode_responses=True)
    key = "ubp:sys:rl:test:live_lua"
    try:
        await client.delete(key)
        limiter = RedisRateLimiter(redis_client=client, fail_mode="fail_closed")
        bucket = RateLimitBucket(key=key, limit=2, window_seconds=5)
        await limiter.enforce([bucket])
        await limiter.enforce([bucket])
        with pytest.raises(RateLimitExceededError) as exc_info:
            await limiter.enforce([bucket])
        assert 1 <= exc_info.value.retry_after_seconds <= math.ceil(5)
    finally:
        await client.delete(key)
        await client.aclose()
