"""Structured security event logging and transactional outbox notifications."""

from typing import Any, Literal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import redact_sensitive_dict
from app.core.tenant_context import apply_tenant_rls_context
from app.modules.audit.models import OutboxEvent
from app.modules.identity.models import SecurityEvent

SecuritySeverity = Literal["info", "warning", "high", "critical"]
SecurityResult = Literal["success", "failure", "blocked"]


async def _ensure_event_rls_context(session: AsyncSession, tenant_id: UUID | None) -> None:
    if tenant_id is None:
        return
    current_scope: str = (
        await session.execute(
            text("SELECT COALESCE(current_setting('app.current_scope', true), '')")
        )
    ).scalar_one()
    if current_scope != "internal":
        await apply_tenant_rls_context(session, tenant_id=tenant_id, scope="tenant")


async def record_security_event(
    session: AsyncSession,
    *,
    event_type: str,
    severity: SecuritySeverity = "info",
    result: SecurityResult = "success",
    actor_id: UUID | None = None,
    target_user_id: UUID | None = None,
    tenant_id: UUID | None = None,
    correlation_id: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    details: dict[str, Any] | None = None,
) -> SecurityEvent:
    """Persist a redacted, append-only security event record."""
    await _ensure_event_rls_context(session, tenant_id)
    event = SecurityEvent(
        tenant_id=tenant_id,
        actor_id=actor_id,
        target_user_id=target_user_id,
        event_type=event_type,
        severity=severity,
        result=result,
        correlation_id=correlation_id,
        ip_address=ip_address,
        user_agent=user_agent[:255] if user_agent else None,
        details=redact_sensitive_dict(details or {}),
    )
    session.add(event)
    await session.flush()
    return event


async def enqueue_security_outbox_event(
    session: AsyncSession,
    *,
    event_name: str,
    payload: dict[str, Any],
    tenant_id: UUID | None = None,
) -> OutboxEvent:
    """Persist a transactional outbox event for downstream notification workers."""
    await _ensure_event_rls_context(session, tenant_id)
    entry = OutboxEvent(
        tenant_id=tenant_id,
        channel="audit",
        event_name=event_name,
        payload=redact_sensitive_dict(payload),
        status="pending",
    )
    session.add(entry)
    await session.flush()
    return entry
