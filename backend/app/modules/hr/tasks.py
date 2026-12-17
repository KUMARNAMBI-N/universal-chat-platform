"""Celery background tasks for Module 3 HR automation: future assignments, reminders & accruals."""

import asyncio
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import select, text

from app.core.config import get_settings
from app.infrastructure import database as db_infra
from app.infrastructure.celery_app import celery_app
from app.infrastructure.database import dispose_db_engine, get_session_factory
from app.infrastructure.redis import close_redis_client
from app.modules.hr.models import Employee, EmploymentContract
from app.modules.hr.models_talent import EmployeeCertification, OnboardingTask
from app.modules.hr.schemas_workforce import LeaveBalanceAccrueRequest
from app.modules.hr.service import HRService
from app.modules.hr.workforce_service import LeaveService
from app.modules.notifications.outbox_service import enqueue_notification_outbox
from app.modules.organization.models import Company

logger = structlog.get_logger(__name__)
SYSTEM_AUTOMATION_ACTOR_ID = UUID("00000000-0000-0000-0000-000000000001")


async def _run_activate_due_assignments(effective_date: date | None = None) -> dict[str, int]:
    uses_default_factory = get_session_factory is db_infra.get_session_factory
    factory = get_session_factory()
    try:
        async with factory() as session:
            await session.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
            activated = await HRService(session, get_settings()).activate_due_future_assignments(
                as_of_date=effective_date or date.today(),
            )
            await session.commit()
            return {"activated_assignments": activated}
    finally:
        if uses_default_factory:
            await close_redis_client()
            await dispose_db_engine()


async def _run_daily_hr_reminders(within_days: int = 30) -> dict[str, int]:
    settings = get_settings()
    uses_default_factory = get_session_factory is db_infra.get_session_factory
    factory = get_session_factory()
    try:
        async with factory() as session:
            await session.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
            today = date.today()
            cutoff = today + timedelta(days=within_days)
            queued = 0

            # 1. Expiring employment contracts
            contracts = (
                (
                    await session.execute(
                        select(EmploymentContract).where(
                            EmploymentContract.status.in_(("active", "approved")),
                            EmploymentContract.end_date.is_not(None),
                            EmploymentContract.end_date <= cutoff,
                            EmploymentContract.end_date >= today,
                        )
                    )
                )
                .scalars()
                .all()
            )
            for contract in contracts:
                emp = await session.get(Employee, contract.employee_id)
                if emp and emp.work_email:
                    await enqueue_notification_outbox(
                        session,
                        settings=settings,
                        channel="email",
                        event_name="hr.contract.expiring",
                        template_code="email_verification",
                        recipient=emp.work_email,
                        variables={
                            "full_name": emp.display_name,
                            "action": (
                                f"Contract {contract.contract_number} expires {contract.end_date}"
                            ),
                        },
                        idempotency_key=f"hr-contract-exp-{contract.id}-{today.isoformat()}",
                    )
                    queued += 1

            # 2. Expiring employee certifications
            certs = (
                (
                    await session.execute(
                        select(EmployeeCertification).where(
                            EmployeeCertification.expiry_date.is_not(None),
                            EmployeeCertification.expiry_date <= cutoff,
                            EmployeeCertification.expiry_date >= today,
                        )
                    )
                )
                .scalars()
                .all()
            )
            for cert in certs:
                emp = await session.get(Employee, cert.employee_id)
                if emp and emp.work_email:
                    await enqueue_notification_outbox(
                        session,
                        settings=settings,
                        channel="email",
                        event_name="hr.certification.expiring",
                        template_code="email_verification",
                        recipient=emp.work_email,
                        variables={
                            "full_name": emp.display_name,
                            "action": (
                                f"Certification '{cert.certification_name}'"
                                f" expires {cert.expiry_date}"
                            ),
                        },
                        idempotency_key=f"hr-cert-exp-{cert.id}-{today.isoformat()}",
                    )
                    queued += 1

            # 3. Overdue onboarding tasks count
            overdue_tasks = (
                (
                    await session.execute(
                        select(OnboardingTask).where(
                            OnboardingTask.status != "completed",
                            OnboardingTask.due_date.is_not(None),
                            OnboardingTask.due_date < today,
                        )
                    )
                )
                .scalars()
                .all()
            )
            await session.commit()
            return {
                "queued_reminders": queued,
                "overdue_onboarding_tasks": len(overdue_tasks),
                "ran_at": int(datetime.now(UTC).timestamp()),
            }
    finally:
        if uses_default_factory:
            await close_redis_client()
            await dispose_db_engine()


async def _run_monthly_leave_accruals(year: int | None = None) -> dict[str, int]:
    uses_default_factory = get_session_factory is db_infra.get_session_factory
    factory = get_session_factory()
    try:
        async with factory() as session:
            await session.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
            companies = (
                (await session.execute(select(Company).where(Company.status == "active")))
                .scalars()
                .all()
            )
            target_year = year or date.today().year
            leave_svc = LeaveService(session)
            total_accrued = 0
            for comp in companies:
                try:
                    updated = await leave_svc.accrue_balances(
                        LeaveBalanceAccrueRequest(company_id=comp.id, balance_year=target_year),
                        actor_id=SYSTEM_AUTOMATION_ACTOR_ID,
                    )
                    total_accrued += len(updated)
                except Exception as exc:
                    logger.debug(
                        "company_leave_accrual_skipped", company_id=str(comp.id), error=str(exc)
                    )
            await session.commit()
            return {"accrued_balances": total_accrued}
    finally:
        if uses_default_factory:
            await close_redis_client()
            await dispose_db_engine()


@celery_app.task(name="app.modules.hr.tasks.activate_due_future_assignments", bind=True)
def activate_due_future_assignments(self: Any, effective_date: str | None = None) -> dict[str, int]:
    """Activate future-dated employee assignments whose effective_start_date has arrived."""
    parsed = date.fromisoformat(effective_date) if effective_date else None
    return asyncio.run(_run_activate_due_assignments(parsed))


@celery_app.task(name="app.modules.hr.tasks.run_daily_hr_reminders", bind=True)
def run_daily_hr_reminders(self: Any, within_days: int = 30) -> dict[str, int]:
    """Queue outbox alerts for expiring contracts/certifications and inspect overdue tasks."""
    return asyncio.run(_run_daily_hr_reminders(within_days=within_days))


@celery_app.task(name="app.modules.hr.tasks.accrue_monthly_leave_balances", bind=True)
def accrue_monthly_leave_balances(self: Any, balance_year: int | None = None) -> dict[str, int]:
    """Run monthly leave balance accruals across active companies."""
    return asyncio.run(_run_monthly_leave_accruals(year=balance_year))
