"""Module 5 Client Management Celery tasks: onboarding/renewal reminders, health & doc expiry."""

import asyncio
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import select

from app.core.tenant_context import apply_tenant_rls_context
from app.infrastructure import database as db_infra
from app.infrastructure.celery_app import celery_app
from app.infrastructure.database import dispose_db_engine, get_session_factory
from app.infrastructure.redis import close_redis_client
from app.modules.clients.intelligence_service import ClientIntelligenceService
from app.modules.clients.models import Client
from app.modules.clients.models_intelligence import ClientRenewal
from app.modules.clients.models_operations import ClientDocument, ClientOnboardingProfile


async def _run_onboarding_and_renewal_reminders() -> dict[str, int]:
    uses_default_factory = get_session_factory is db_infra.get_session_factory
    factory = get_session_factory()
    try:
        async with factory() as session:
            await apply_tenant_rls_context(session, scope="internal", tenant_id=None)
            pending_onboarding = int(
                len(
                    (
                        await session.execute(
                            select(ClientOnboardingProfile).where(
                                ClientOnboardingProfile.status == "in_progress"
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
            )
            soon = date.today() + timedelta(days=30)
            renewals = (
                (
                    await session.execute(
                        select(ClientRenewal).where(
                            ClientRenewal.status == "upcoming",
                            ClientRenewal.renewal_date <= soon,
                        )
                    )
                )
                .scalars()
                .all()
            )
            now = datetime.now(UTC)
            for ren in renewals:
                ren.status = "reminded"
                ren.last_reminded_at = now
            await session.commit()
            return {"pending_onboarding": pending_onboarding, "reminded_renewals": len(renewals)}
    finally:
        if uses_default_factory:
            await close_redis_client()
            await dispose_db_engine()


async def _run_dormancy_and_health_recalculation() -> dict[str, int]:
    uses_default_factory = get_session_factory is db_infra.get_session_factory
    factory = get_session_factory()
    try:
        async with factory() as session:
            await apply_tenant_rls_context(session, scope="internal", tenant_id=None)
            clients = (
                (
                    await session.execute(
                        select(Client).where(
                            Client.deleted_at.is_(None),
                            Client.status.in_(("active", "onboarding", "at_risk")),
                        )
                    )
                )
                .scalars()
                .all()
            )
            svc = ClientIntelligenceService(session)
            recalculated = 0
            dormant_flagged = 0
            for c in clients:
                hs = await svc.calculate_client_health(c.id)
                recalculated += 1
                if hs.is_dormant:
                    dormant_flagged += 1
            await session.commit()
            return {"recalculated": recalculated, "dormant_flagged": dormant_flagged}
    finally:
        if uses_default_factory:
            await close_redis_client()
            await dispose_db_engine()


async def _run_document_expiry_alerts() -> dict[str, int]:
    uses_default_factory = get_session_factory is db_infra.get_session_factory
    factory = get_session_factory()
    try:
        async with factory() as session:
            await apply_tenant_rls_context(session, scope="internal", tenant_id=None)
            soon = date.today() + timedelta(days=30)
            expiring = (
                (
                    await session.execute(
                        select(ClientDocument).where(
                            ClientDocument.deleted_at.is_(None),
                            ClientDocument.expiry_date.is_not(None),
                            ClientDocument.expiry_date <= soon,
                        )
                    )
                )
                .scalars()
                .all()
            )
            return {"expiring_documents": len(expiring)}
    finally:
        if uses_default_factory:
            await close_redis_client()
            await dispose_db_engine()


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.modules.clients.tasks.run_onboarding_and_renewal_reminders",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3,
)
def run_onboarding_and_renewal_reminders(self: Any) -> dict[str, int]:
    _ = self
    return asyncio.run(_run_onboarding_and_renewal_reminders())


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.modules.clients.tasks.run_dormancy_and_health_recalculation",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3,
)
def run_dormancy_and_health_recalculation(self: Any) -> dict[str, int]:
    _ = self
    return asyncio.run(_run_dormancy_and_health_recalculation())


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.modules.clients.tasks.run_document_expiry_alerts",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3,
)
def run_document_expiry_alerts(self: Any) -> dict[str, int]:
    _ = self
    return asyncio.run(_run_document_expiry_alerts())
