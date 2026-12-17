"""Celery background tasks for transactional outbox processing, email & SMS delivery."""

import asyncio
import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import structlog
from celery.signals import worker_process_shutdown, worker_shutting_down
from sqlalchemy import text

from app.core.config import get_settings
from app.infrastructure import database as db_infra
from app.infrastructure.celery_app import celery_app
from app.infrastructure.database import dispose_db_engine, get_session_factory
from app.infrastructure.redis import close_redis_client, get_redis_client, system_redis_key
from app.modules.notifications.outbox_service import OutboxDeliveryService

logger = structlog.get_logger(__name__)
HEARTBEAT_KEY = system_redis_key("celery_heartbeat", "notifications")


@worker_shutting_down.connect
def _on_worker_shutdown(**_kwargs: Any) -> None:
    logger.info("celery_notifications_worker_shutting_down")


@worker_process_shutdown.connect
def _on_worker_process_shutdown(**_kwargs: Any) -> None:
    logger.info("celery_worker_process_stopped")


async def _record_worker_heartbeat(worker_id: str) -> None:
    """Publish a lightweight non-secret heartbeat to Redis for operational monitoring."""
    try:
        redis = get_redis_client()
        payload = json.dumps(
            {
                "worker_id": worker_id,
                "queue": "notifications",
                "status": "ok",
                "timestamp": datetime.now(UTC).isoformat(),
            }
        )
        await redis.set(HEARTBEAT_KEY, payload, ex=120)
    except Exception as exc:
        logger.debug("celery_heartbeat_skipped", error=type(exc).__name__)


async def _run_process_outbox(
    *,
    worker_id: str,
    batch_size: int | None = None,
    only_event_id: str | None = None,
) -> dict[str, int]:
    settings = get_settings()
    uses_default_factory = get_session_factory is db_infra.get_session_factory
    factory = get_session_factory()
    try:
        await _record_worker_heartbeat(worker_id)
        async with factory() as session:
            # Worker runs under ubp_app internal delivery scope inside the current transaction
            await session.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
            service = OutboxDeliveryService(session, settings)
            event_uuid = UUID(only_event_id) if only_event_id else None
            stats = await service.process_due_events(
                worker_id=worker_id, batch_size=batch_size, only_event_id=event_uuid
            )
            await session.commit()
            return stats
    finally:
        # Clean loop-bound connections on worker task exit before asyncio.run closes the loop.
        await close_redis_client()
        if uses_default_factory:
            await dispose_db_engine()


async def _run_health_ping(worker_id: str = "celery:ping") -> dict[str, str]:
    try:
        await _record_worker_heartbeat(worker_id)
        return {"status": "ok", "queue": "notifications"}
    finally:
        await close_redis_client()


@celery_app.task(name="app.modules.notifications.tasks.process_outbox_batch", bind=True)
def process_outbox_batch(self: Any, batch_size: int | None = None) -> dict[str, int]:
    """Claim and deliver a batch of due outbox notification events."""
    worker_id = f"celery:{getattr(self.request, 'id', 'local')}"
    return asyncio.run(_run_process_outbox(worker_id=worker_id, batch_size=batch_size))


@celery_app.task(name="app.modules.notifications.tasks.deliver_outbox_event", bind=True)
def deliver_outbox_event(self: Any, outbox_event_id: str) -> dict[str, int]:
    """Process a specific durable outbox event ID (never passes raw tokens/secrets)."""
    worker_id = f"celery:{getattr(self.request, 'id', 'local')}"
    return asyncio.run(_run_process_outbox(worker_id=worker_id, only_event_id=outbox_event_id))


@celery_app.task(name="app.modules.notifications.tasks.worker_health_ping", bind=True)
def worker_health_ping(self: Any) -> dict[str, str]:
    """Health ping task for Celery worker operational monitoring."""
    worker_id = f"celery:{getattr(self.request, 'id', 'ping')}"
    return asyncio.run(_run_health_ping(worker_id=worker_id))
