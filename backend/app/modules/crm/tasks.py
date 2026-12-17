"""Celery background tasks for Module 4 CRM: sequence steps, score decay & bulk jobs."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import select

from app.core.tenant_context import apply_tenant_rls_context
from app.infrastructure import database as db_infra
from app.infrastructure.celery_app import celery_app
from app.infrastructure.database import dispose_db_engine, get_session_factory
from app.infrastructure.redis import close_redis_client
from app.modules.crm.models import Lead
from app.modules.crm.models_growth import LeadScoreHistory
from app.modules.crm.revenue_service import SequenceAutomationDataService
from app.modules.organization.models import Company

logger = structlog.get_logger(__name__)


async def _run_sequence_steps() -> dict[str, int]:
    uses_default_factory = get_session_factory is db_infra.get_session_factory
    factory = get_session_factory()
    try:
        async with factory() as session:
            await apply_tenant_rls_context(session, scope="internal", tenant_id=None)
            svc = SequenceAutomationDataService(session)
            executed = await svc.execute_due_sequence_steps()
            await session.commit()
            return {"executed_steps": executed}
    finally:
        if uses_default_factory:
            await close_redis_client()
            await dispose_db_engine()


async def _run_score_decay_and_stalled_alerts(
    *, decay_days: int = 30, decay_points: int = 5
) -> dict[str, int]:
    uses_default_factory = get_session_factory is db_infra.get_session_factory
    factory = get_session_factory()
    try:
        async with factory() as session:
            await apply_tenant_rls_context(session, scope="internal", tenant_id=None)
            cutoff = datetime.now(UTC) - timedelta(days=decay_days)
            stale_leads = (
                (
                    await session.execute(
                        select(Lead).where(
                            Lead.status.notin_(("converted", "archived")),
                            Lead.lead_score > 0,
                            Lead.updated_at < cutoff,
                        )
                    )
                )
                .scalars()
                .all()
            )
            decayed = 0
            for ld in stale_leads:
                prev = ld.lead_score
                new_score = max(0, prev - decay_points)
                if new_score != prev:
                    ld.lead_score = new_score
                    session.add(
                        LeadScoreHistory(
                            company_id=ld.company_id,
                            lead_id=ld.id,
                            previous_score=prev,
                            new_score=new_score,
                            delta=new_score - prev,
                            reason=f"Inactivity decay ({decay_days}d)",
                        )
                    )
                    decayed += 1

            companies = (
                (await session.execute(select(Company).where(Company.status == "active")))
                .scalars()
                .all()
            )
            svc = SequenceAutomationDataService(session)
            stalled_alerts = 0
            for co in companies:
                stalled = await svc.dispatch_automation_trigger(
                    company_id=co.id,
                    trigger_event="opportunity.stalled",
                    entity_id=co.id,
                    idempotency_key=f"stalled-{co.id}-{datetime.now(UTC).date().isoformat()}",
                )
                stalled_alerts += stalled

            await session.commit()
            return {"decayed_leads": decayed, "stalled_triggers": stalled_alerts}
    finally:
        if uses_default_factory:
            await close_redis_client()
            await dispose_db_engine()


@celery_app.task(name="app.modules.crm.tasks.run_crm_sequence_steps", bind=True)
def run_crm_sequence_steps(self: Any) -> dict[str, int]:
    """Execute due CRM sequence outreach steps honoring suppression rules."""
    return asyncio.run(_run_sequence_steps())


@celery_app.task(name="app.modules.crm.tasks.run_crm_score_decay_and_stalled_alerts", bind=True)
def run_crm_score_decay_and_stalled_alerts(
    self: Any, decay_days: int = 30, decay_points: int = 5
) -> dict[str, int]:
    """Apply lead inactivity score decay and dispatch stalled opportunity automations."""
    return asyncio.run(
        _run_score_decay_and_stalled_alerts(decay_days=decay_days, decay_points=decay_points)
    )
