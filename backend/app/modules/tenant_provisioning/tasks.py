"""Module 6 Tenant Provisioning Celery Tasks."""

import asyncio
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select

from app.core.tenant_context import apply_tenant_rls_context
from app.infrastructure import database as db_infra
from app.infrastructure.celery_app import celery_app
from app.infrastructure.database import dispose_db_engine, get_session_factory
from app.infrastructure.redis import close_redis_client
from app.modules.tenant_provisioning.models import (
    TenantDeletionRequest,
    TenantProvisioningRequest,
    TenantResourceAllocation,
)
from app.modules.tenant_provisioning.ports import ControlledTestSSLProvider
from app.modules.tenant_provisioning.service import TenantProvisioningService
from app.modules.tenants.models import Tenant, TenantDomain


async def _execute_provisioning_async(request_id_str: str, actor_id_str: str) -> dict[str, Any]:
    uses_default_factory = get_session_factory is db_infra.get_session_factory
    factory = get_session_factory()
    try:
        async with factory() as session:
            await apply_tenant_rls_context(session, scope="internal", tenant_id=None)
            req = await TenantProvisioningService(session).execute_provisioning(
                UUID(request_id_str), actor_id=UUID(actor_id_str)
            )
            await session.commit()
            return {"request_id": str(req.id), "status": req.status}
    finally:
        if uses_default_factory:
            await close_redis_client()
            await dispose_db_engine()


async def _run_domain_and_ssl_checks() -> dict[str, int]:
    uses_default_factory = get_session_factory is db_infra.get_session_factory
    factory = get_session_factory()
    try:
        async with factory() as session:
            await apply_tenant_rls_context(session, scope="internal", tenant_id=None)
            pending_ssl = (
                (
                    await session.execute(
                        select(TenantDomain).where(
                            TenantDomain.is_verified.is_(True),
                            TenantDomain.ssl_status == "pending",
                        )
                    )
                )
                .scalars()
                .all()
            )
            ssl_provider = ControlledTestSSLProvider()
            updated = 0
            for dom in pending_ssl:
                res = await ssl_provider.provision_certificate(domain=dom.domain)
                dom.ssl_status = res.ssl_status
                dom.ssl_provider = res.provider
                dom.ssl_expires_at = res.expires_at
                updated += 1
            await session.commit()
            return {"ssl_checked": updated}
    finally:
        if uses_default_factory:
            await close_redis_client()
            await dispose_db_engine()


async def _run_deletion_and_quota_checks() -> dict[str, int]:
    uses_default_factory = get_session_factory is db_infra.get_session_factory
    factory = get_session_factory()
    try:
        async with factory() as session:
            await apply_tenant_rls_context(session, scope="internal", tenant_id=None)
            due_deletions = (
                (
                    await session.execute(
                        select(TenantDeletionRequest).where(
                            TenantDeletionRequest.status == "scheduled",
                            TenantDeletionRequest.legal_hold.is_(False),
                            TenantDeletionRequest.retention_until <= date.today(),
                        )
                    )
                )
                .scalars()
                .all()
            )
            deleted_count = 0
            for d in due_deletions:
                t = await session.get(Tenant, d.tenant_id)
                if t is not None and t.deleted_at is None:
                    t.status = "deleted"
                    t.deleted_at = datetime.now(UTC)
                d.status = "completed"
                d.completed_at = datetime.now(UTC)
                deleted_count += 1

            allocs = (await session.execute(select(TenantResourceAllocation))).scalars().all()
            alerts = sum(
                1
                for a in allocs
                if a.storage_quota_mb > 0
                and (a.storage_used_mb * 100 / a.storage_quota_mb) >= a.alert_threshold_percent
            )
            pending_prov = len(
                (
                    await session.execute(
                        select(TenantProvisioningRequest).where(
                            TenantProvisioningRequest.status == "failed"
                        )
                    )
                )
                .scalars()
                .all()
            )
            await session.commit()
            return {
                "deletions_completed": deleted_count,
                "quota_alerts": alerts,
                "failed_provisioning_count": pending_prov,
            }
    finally:
        if uses_default_factory:
            await close_redis_client()
            await dispose_db_engine()


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.modules.tenant_provisioning.tasks.execute_provisioning_request",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3,
)
def execute_provisioning_request(self: Any, request_id: str, actor_id: str) -> dict[str, Any]:
    _ = self
    return asyncio.run(_execute_provisioning_async(request_id, actor_id))


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.modules.tenant_provisioning.tasks.run_domain_and_ssl_checks",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3,
)
def run_domain_and_ssl_checks(self: Any) -> dict[str, int]:
    _ = self
    return asyncio.run(_run_domain_and_ssl_checks())


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.modules.tenant_provisioning.tasks.run_deletion_and_quota_checks",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3,
)
def run_deletion_and_quota_checks(self: Any) -> dict[str, int]:
    _ = self
    return asyncio.run(_run_deletion_and_quota_checks())
