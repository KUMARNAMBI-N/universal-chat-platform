"""Atomic Redis-backed sliding-window rate limiter for authentication endpoints."""

import hashlib
import inspect
import ipaddress
import math
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal, Protocol
from uuid import uuid4

import structlog
from fastapi import Request
from redis.exceptions import RedisError

from app.core.config import Settings
from app.core.exceptions import RateLimitExceededError, ServiceUnavailableError
from app.infrastructure.redis import get_redis_client, system_redis_key

logger = structlog.get_logger(__name__)

# Atomic sliding-window Lua script:
# KEYS[1] = rate limit sorted-set key
# ARGV[1] = current timestamp in ms
# ARGV[2] = window size in ms
# ARGV[3] = max allowed requests in window
# ARGV[4] = unique member id for this request
# Returns: {allowed (1|0), current_count, retry_after_ms}
SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]
local cutoff = now - window

redis.call('ZREMRANGEBYSCORE', key, '-inf', cutoff)
local count = redis.call('ZCARD', key)
if count >= limit then
    local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
    local retry_ms = window
    if oldest and oldest[2] then
        retry_ms = math.max(1000, (tonumber(oldest[2]) + window) - now)
    end
    return {0, count, retry_ms}
end
redis.call('ZADD', key, now, member)
redis.call('PEXPIRE', key, window)
return {1, count + 1, 0}
"""


class AsyncRedisEvalClient(Protocol):
    def eval(self, script: str, numkeys: int, *keys_and_args: Any) -> Awaitable[Any] | Any: ...


@dataclass(frozen=True)
class RateLimitBucket:
    key: str
    limit: int
    window_seconds: int


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    current_count: int
    retry_after_seconds: int


def hash_rate_limit_identifier(raw_value: str) -> str:
    """Hash email/token identifiers with SHA-256 so raw PII/secrets never enter Redis or logs."""
    normalized = raw_value.strip().lower().encode("utf-8")
    return hashlib.sha256(normalized).hexdigest()[:24]


def _is_trusted_proxy(ip_str: str, trusted_cidrs: list[str]) -> bool:
    if not trusted_cidrs:
        return False
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    for cidr in trusted_cidrs:
        try:
            network = ipaddress.ip_network(cidr, strict=False)
            if addr in network:
                return True
        except ValueError:
            continue
    return False


def extract_client_ip(request: Request, trusted_proxy_cidrs: list[str]) -> str:
    """Extract client IP safely without trusting arbitrary spoofed X-Forwarded-For headers.

    Only inspects X-Forwarded-For (walking right-to-left to the first untrusted hop)
    when the immediate TCP peer IP is inside `trusted_proxy_cidrs`.
    """
    peer_ip = request.client.host if request.client and request.client.host else "unknown"
    if not trusted_proxy_cidrs or not _is_trusted_proxy(peer_ip, trusted_proxy_cidrs):
        return peer_ip

    xff = request.headers.get("X-Forwarded-For", "")
    if not xff:
        return peer_ip

    hops = [part.strip() for part in xff.split(",") if part.strip()]
    for hop in reversed(hops):
        if not _is_trusted_proxy(hop, trusted_proxy_cidrs):
            try:
                ipaddress.ip_address(hop)
                return hop
            except ValueError:
                return peer_ip
    return peer_ip


class RedisRateLimiter:
    """Atomic Redis sliding-window rate limiter with explicit Redis failure policy."""

    def __init__(
        self,
        *,
        redis_client: AsyncRedisEvalClient,
        fail_mode: Literal["fail_open", "fail_closed"] = "fail_open",
        clock_ms: Callable[[], int] | None = None,
    ) -> None:
        self._redis = redis_client
        self._fail_mode = fail_mode
        self._clock_ms = clock_ms or (lambda: int(time.time() * 1000))

    async def check_bucket(self, bucket: RateLimitBucket) -> RateLimitDecision:
        now_ms = self._clock_ms()
        window_ms = bucket.window_seconds * 1000
        member = f"{now_ms}:{uuid4().hex}"
        try:
            raw_result = self._redis.eval(
                SLIDING_WINDOW_LUA,
                1,
                bucket.key,
                str(now_ms),
                str(window_ms),
                str(bucket.limit),
                member,
            )
            result = await raw_result if inspect.isawaitable(raw_result) else raw_result
            allowed = bool(int(result[0]) == 1)
            current_count = int(result[1])
            retry_after_ms = int(result[2])
            retry_after_seconds = max(1, math.ceil(retry_after_ms / 1000)) if not allowed else 0
            return RateLimitDecision(
                allowed=allowed,
                current_count=current_count,
                retry_after_seconds=retry_after_seconds,
            )
        except (RedisError, OSError, TimeoutError) as exc:
            logger.warning(
                "auth_rate_limiter_redis_unavailable",
                fail_mode=self._fail_mode,
                error_type=type(exc).__name__,
            )
            if self._fail_mode == "fail_closed":
                raise ServiceUnavailableError() from exc
            return RateLimitDecision(allowed=True, current_count=0, retry_after_seconds=0)

    async def enforce(self, buckets: list[RateLimitBucket]) -> None:
        """Evaluate all buckets and raise HTTP 429 if any bucket is exceeded."""
        max_retry = 0
        exceeded = False
        for bucket in buckets:
            decision = await self.check_bucket(bucket)
            if not decision.allowed:
                exceeded = True
                max_retry = max(max_retry, decision.retry_after_seconds)
        if exceeded:
            raise RateLimitExceededError(retry_after_seconds=max_retry)


def build_auth_rate_limiter(settings: Settings) -> RedisRateLimiter:
    return RedisRateLimiter(
        redis_client=get_redis_client(),
        fail_mode=settings.auth_rate_limit_fail_mode,
    )


def build_auth_buckets(
    *,
    action: Literal[
        "login",
        "forgot_password",
        "reset_password",
        "mfa_verify",
        "verify_resend",
        "passwordless_request",
    ],
    client_ip: str,
    identifier: str,
    settings: Settings,
) -> list[RateLimitBucket]:
    ip_hash = hash_rate_limit_identifier(client_ip)
    id_hash = hash_rate_limit_identifier(identifier)

    if action == "login":
        return [
            RateLimitBucket(
                key=system_redis_key("rl:auth:login:ip", ip_hash),
                limit=settings.auth_login_ip_limit,
                window_seconds=settings.auth_login_window_seconds,
            ),
            RateLimitBucket(
                key=system_redis_key("rl:auth:login:acct", id_hash),
                limit=settings.auth_login_email_limit,
                window_seconds=settings.auth_login_window_seconds,
            ),
        ]
    if action == "forgot_password":
        return [
            RateLimitBucket(
                key=system_redis_key("rl:auth:forgot:ip", ip_hash),
                limit=settings.auth_forgot_ip_limit,
                window_seconds=settings.auth_forgot_window_seconds,
            ),
            RateLimitBucket(
                key=system_redis_key("rl:auth:forgot:acct", id_hash),
                limit=settings.auth_forgot_email_limit,
                window_seconds=settings.auth_forgot_window_seconds,
            ),
        ]
    if action == "mfa_verify":
        return [
            RateLimitBucket(
                key=system_redis_key("rl:auth:mfa:ip", ip_hash),
                limit=settings.auth_mfa_ip_limit,
                window_seconds=settings.auth_mfa_window_seconds,
            ),
            RateLimitBucket(
                key=system_redis_key("rl:auth:mfa:user", id_hash),
                limit=settings.auth_mfa_user_limit,
                window_seconds=settings.auth_mfa_window_seconds,
            ),
        ]
    if action in ("verify_resend", "passwordless_request"):
        return [
            RateLimitBucket(
                key=system_redis_key(f"rl:auth:{action}:ip", ip_hash),
                limit=settings.auth_verify_resend_ip_limit,
                window_seconds=settings.auth_verify_resend_window_seconds,
            ),
            RateLimitBucket(
                key=system_redis_key(f"rl:auth:{action}:acct", id_hash),
                limit=settings.auth_verify_resend_email_limit,
                window_seconds=settings.auth_verify_resend_window_seconds,
            ),
        ]
    return [
        RateLimitBucket(
            key=system_redis_key("rl:auth:reset:ip", ip_hash),
            limit=settings.auth_reset_ip_limit,
            window_seconds=settings.auth_reset_window_seconds,
        ),
        RateLimitBucket(
            key=system_redis_key("rl:auth:reset:tok", id_hash),
            limit=settings.auth_reset_token_limit,
            window_seconds=settings.auth_reset_window_seconds,
        ),
    ]
