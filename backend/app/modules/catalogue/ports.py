"""Typed integration ports and controlled adapters for Module 7 Service Catalogue."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, NotFoundError
from app.modules.catalogue.models import (
    CatalogueFeature,
    CatalogueOfferingFeature,
    CataloguePackage,
    CatalogueProduct,
    CatalogueService,
)
from app.modules.tenant_provisioning.models import TenantEntitlement


@dataclass(frozen=True)
class OfferingQuoteResolution:
    offering_type: str
    offering_id: UUID
    offering_code: str
    offering_name: str
    version_number: int
    currency: str
    unit_price: Decimal
    setup_fee: Decimal
    quantity: int
    discount_amount: Decimal
    net_total: Decimal
    tax_classification_code: str | None
    accounting_code: str | None
    price_source: str


@dataclass(frozen=True)
class ServiceDeliverySpec:
    service_id: UUID
    service_code: str
    name: str
    version_number: int
    delivery_model: str
    estimated_duration_days: int | None
    prerequisites: list[str]
    required_capabilities: list[str]
    deliverables: list[dict[str, Any]]
    acceptance_criteria: list[str]
    sla_definition_id: UUID | None


class CatalogueCommercialLookupPort(Protocol):
    """Contract for Future Module 8 (Proposals, Quotations & Contracts)."""

    async def resolve_offering_quote(
        self,
        *,
        company_id: UUID,
        offering_type: str,
        offering_id: UUID,
        quantity: int = 1,
        target_currency: str | None = None,
        client_id: UUID | None = None,
        price_book_id: UUID | None = None,
        discount_code: str | None = None,
        as_of: date | None = None,
    ) -> OfferingQuoteResolution: ...


class ServiceDeliverySpecPort(Protocol):
    """Contract for Future Module 9 (Project & Delivery Management)."""

    async def get_service_delivery_spec(
        self, *, company_id: UUID, service_id: UUID
    ) -> ServiceDeliverySpec: ...


class CatalogueEntitlementPort(Protocol):
    """Contract for Module 6 Tenant Entitlement synchronization."""

    async def sync_package_features_to_entitlements(
        self, *, tenant_id: UUID, package_id: UUID
    ) -> dict[str, Any]: ...


class Module7ServiceDeliveryAdapter:
    """Reads published service deliverables & prerequisites for downstream delivery modules."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_service_delivery_spec(
        self, *, company_id: UUID, service_id: UUID
    ) -> ServiceDeliverySpec:
        svc = (
            await self.session.execute(
                select(CatalogueService).where(
                    CatalogueService.id == service_id,
                    CatalogueService.company_id == company_id,
                    CatalogueService.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if svc is None:
            raise NotFoundError("Catalogue service not found.")
        return ServiceDeliverySpec(
            service_id=svc.id,
            service_code=svc.service_code,
            name=svc.name,
            version_number=svc.current_version_number,
            delivery_model=svc.delivery_model,
            estimated_duration_days=svc.estimated_duration_days,
            prerequisites=list(svc.prerequisites_json),
            required_capabilities=list(svc.required_capabilities_json),
            deliverables=list(svc.deliverables_json),
            acceptance_criteria=list(svc.acceptance_criteria_json),
            sla_definition_id=svc.sla_definition_id,
        )


class Module7TenantEntitlementAdapter:
    """Integrates Catalogue Package features with existing Module 6 core.tenant_entitlements."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def sync_package_features_to_entitlements(
        self, *, tenant_id: UUID, package_id: UUID
    ) -> dict[str, Any]:
        pkg = await self.session.get(CataloguePackage, package_id)
        if pkg is None or pkg.deleted_at is not None:
            raise NotFoundError("Catalogue package not found.")
        if pkg.status != "published":
            raise AppError(
                "PACKAGE_NOT_PUBLISHED", "Only published packages can sync entitlements."
            )

        entitlement = (
            await self.session.execute(
                select(TenantEntitlement).where(TenantEntitlement.tenant_id == tenant_id)
            )
        ).scalar_one_or_none()
        if entitlement is None:
            raise NotFoundError("Tenant entitlement record not found.")

        rows = (
            await self.session.execute(
                select(CatalogueOfferingFeature, CatalogueFeature)
                .join(
                    CatalogueFeature,
                    CatalogueFeature.id == CatalogueOfferingFeature.feature_id,
                )
                .where(
                    CatalogueOfferingFeature.offering_type == "package",
                    CatalogueOfferingFeature.offering_id == package_id,
                    CatalogueOfferingFeature.is_included.is_(True),
                )
            )
        ).all()

        flags = dict(entitlement.feature_flags_json or {})
        limits = dict(entitlement.limits_json or {})
        modules = set(entitlement.entitled_modules_json or [])

        for link, feat in rows:
            val = (link.value_json or {}).get("value")
            if val is None:
                val = (feat.default_value_json or {}).get("value")
            if feat.value_type == "numeric" and isinstance(val, int):
                limits[feat.feature_code] = val
            else:
                flags[feat.feature_code] = True if val is None else val
            if feat.module_code_ref:
                modules.add(feat.module_code_ref)

        entitlement.package_code = pkg.package_code
        entitlement.feature_flags_json = flags
        entitlement.limits_json = limits
        entitlement.entitled_modules_json = sorted(modules)
        await self.session.flush()
        return {
            "tenant_id": str(tenant_id),
            "package_code": pkg.package_code,
            "feature_flags": flags,
            "limits": limits,
            "entitled_modules": entitlement.entitled_modules_json,
        }


async def ensure_offering_exists(
    session: AsyncSession, *, company_id: UUID, offering_type: str, offering_id: UUID
) -> tuple[str, str, int, str | None, str | None]:
    """Verify offering exists in company and return (code, name, version, tax_code, acct_code)."""
    if offering_type == "product":
        prod = (
            await session.execute(
                select(CatalogueProduct).where(
                    CatalogueProduct.id == offering_id,
                    CatalogueProduct.company_id == company_id,
                    CatalogueProduct.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if prod is None:
            raise NotFoundError("Catalogue product not found.")
        return (
            prod.sku,
            prod.name,
            prod.current_version_number,
            prod.tax_classification_code,
            prod.accounting_code,
        )
    if offering_type == "service":
        svc = (
            await session.execute(
                select(CatalogueService).where(
                    CatalogueService.id == offering_id,
                    CatalogueService.company_id == company_id,
                    CatalogueService.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if svc is None:
            raise NotFoundError("Catalogue service not found.")
        return (
            svc.service_code,
            svc.name,
            svc.current_version_number,
            svc.tax_classification_code,
            svc.accounting_code,
        )
    if offering_type == "package":
        pkg = (
            await session.execute(
                select(CataloguePackage).where(
                    CataloguePackage.id == offering_id,
                    CataloguePackage.company_id == company_id,
                    CataloguePackage.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if pkg is None:
            raise NotFoundError("Catalogue package not found.")
        return pkg.package_code, pkg.name, pkg.current_version_number, None, None
    raise AppError("INVALID_OFFERING_TYPE", f"Unsupported offering_type: {offering_type}")
