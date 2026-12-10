from uuid import UUID

from redis.asyncio import Redis

from app.core.config import get_settings

_redis_client: Redis | None = None


def get_redis_client() -> Redis:
    global _redis_client
    if _redis_client is None:
        settings = get_settings()
        _redis_client = Redis.from_url(
            settings.redis_url,
            decode_responses=True,
            socket_connect_timeout=1.0,
            socket_timeout=1.0,
        )
    return _redis_client


def tenant_redis_key(tenant_id: UUID, namespace: str, key: str) -> str:
    """Enforce mandatory tenant-scoped Redis key prefixing."""
    return f"ubp:t:{tenant_id}:{namespace}:{key}"


def system_redis_key(namespace: str, key: str) -> str:
    """System/internal-plane Redis key prefix."""
    return f"ubp:sys:{namespace}:{key}"


async def check_redis_health() -> bool:
    try:
        client = get_redis_client()
        return bool(await client.ping())
    except Exception:
        return False


async def close_redis_client() -> None:
    global _redis_client
    if _redis_client is not None:
        await _redis_client.aclose()
        _redis_client = None
