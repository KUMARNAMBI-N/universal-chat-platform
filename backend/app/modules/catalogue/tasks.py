"""Module 7 Celery Background Tasks: Scheduled Publication, Expiry & Completeness Checks."""

import asyncio
from datetime import date
from typing import Any

import structlog
from sqlalchemy import select

from app.core.tenant_context import apply_tenant_rls_context
from app.infrastructure.celery_app import celery_app
from app.infrastructure.database import get_session_factory
from app.modules.catalogue.models import Catalogue, CatalogueProduct
from app.modules.catalogue.models_pricing import PriceBook

logger = structlog.get_logger(__name__)


async def _run_scheduled_catalogue_maintenance() -> dict[str, int]:
    today = date.today()
    published_count = 0
    expired_pb_count = 0

    factory = get_session_factory()
    async with factory() as session:
        await apply_tenant_rls_context(session, scope="internal", tenant_id=None)
        due_cats = (
            (
                await session.execute(
                    select(Catalogue).where(
                        Catalogue.status == "approved",
                        Catalogue.deleted_at.is_(None),
                        Catalogue.effective_from.is_not(None),
                        Catalogue.effective_from <= today,
                    )
                )
            )
            .scalars()
            .all()
        )
        for cat in due_cats:
            cat.status = "published"
            published_count += 1

        expired_pbs = (
            (
                await session.execute(
                    select(PriceBook).where(
                        PriceBook.status == "published",
                        PriceBook.effective_to.is_not(None),
                        PriceBook.effective_to < today,
                    )
                )
            )
            .scalars()
            .all()
        )
        for pb in expired_pbs:
            pb.status = "archived"
            expired_pb_count += 1

        await session.commit()

    return {"published_catalogues": published_count, "expired_price_books": expired_pb_count}


async def _run_catalogue_completeness_audit() -> dict[str, int]:
    factory = get_session_factory()
    async with factory() as session:
        await apply_tenant_rls_context(session, scope="internal", tenant_id=None)
        missing_cat = (
            (
                await session.execute(
                    select(CatalogueProduct).where(
                        CatalogueProduct.deleted_at.is_(None),
                        CatalogueProduct.category_id.is_(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        return {"products_missing_category": len(missing_cat)}


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.modules.catalogue.tasks.run_scheduled_catalogue_maintenance",
    bind=True,
    max_retries=3,
    default_retry_delay=60,
)
def run_scheduled_catalogue_maintenance(self: Any) -> dict[str, int]:
    try:
        result = asyncio.run(_run_scheduled_catalogue_maintenance())
        logger.info("catalogue.maintenance_completed", **result)
        return result
    except Exception as exc:
        logger.error("catalogue.maintenance_failed", error=str(exc))
        raise self.retry(exc=exc) from exc


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.modules.catalogue.tasks.run_catalogue_completeness_audit",
    bind=True,
    max_retries=3,
    default_retry_delay=60,
)
def run_catalogue_completeness_audit(self: Any) -> dict[str, int]:
    try:
        result = asyncio.run(_run_catalogue_completeness_audit())
        logger.info("catalogue.completeness_audit_completed", **result)
        return result
    except Exception as exc:
        logger.error("catalogue.completeness_audit_failed", error=str(exc))
        raise self.retry(exc=exc) from exc
