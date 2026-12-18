"""Module 7 Service Layer: Catalogues, Categories, Products, Services, Packages & Features."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, ConflictError, ForbiddenError, NotFoundError
from app.modules.audit.service import record_audit_event
from app.modules.catalogue.models import (
    Catalogue,
    CatalogueCategory,
    CatalogueFeature,
    CatalogueFeatureRule,
    CatalogueOfferingFeature,
    CatalogueOfferingRelationship,
    CataloguePackage,
    CataloguePackageComponent,
    CataloguePackageVersion,
    CatalogueProduct,
    CatalogueProductVersion,
    CatalogueService,
    CatalogueServiceVersion,
    CatalogueVersion,
    ServiceLevelDefinition,
)
from app.modules.catalogue.models_pricing import (
    CatalogueApprovalRecord,
    CatalogueChangeHistory,
)
from app.modules.catalogue.ports import ensure_offering_exists
from app.modules.catalogue.schemas import (
    CatalogueCreateRequest,
    CatalogueUpdateRequest,
    CategoryCreateRequest,
    CategoryUpdateRequest,
    FeatureCreateRequest,
    LifecycleActionRequest,
    OfferingFeatureAssignRequest,
    OfferingRelationshipCreateRequest,
    PackageComponentAddRequest,
    PackageCreateRequest,
    ProductCreateRequest,
    ProductUpdateRequest,
    ServiceCreateRequest,
    ServiceUpdateRequest,
    SLACreateRequest,
)
from app.modules.catalogue.schemas_pricing import ApprovalDecisionRequest

_VALID_LIFECYCLE_TRANSITIONS: dict[str, set[str]] = {
    "draft": {"in_review", "archived"},
    "in_review": {"approved", "draft", "archived"},
    "approved": {"published", "draft", "archived"},
    "published": {"suspended", "deprecated", "archived"},
    "suspended": {"published", "deprecated", "archived"},
    "deprecated": {"archived"},
    "archived": set(),
}


def _assert_transition(current: str, target: str) -> None:
    if target not in _VALID_LIFECYCLE_TRANSITIONS.get(current, set()):
        raise AppError(
            "INVALID_LIFECYCLE_TRANSITION",
            f"Cannot transition from '{current}' to '{target}'.",
            status_code=409,
        )


class CatalogueCoreService:
    """Service layer for Catalogues, Categories, Products, Services, Packages, Features & SLAs."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _record_history(
        self,
        *,
        company_id: UUID,
        entity_type: str,
        entity_id: UUID,
        version_number: int,
        change_type: str,
        diff: dict[str, Any],
        actor_id: UUID,
    ) -> None:
        self.session.add(
            CatalogueChangeHistory(
                company_id=company_id,
                entity_type=entity_type,
                entity_id=entity_id,
                version_number=version_number,
                change_type=change_type,
                diff_json=diff,
                actor_id=actor_id,
            )
        )

    # ------------------------------------------------------------------
    # Catalogues
    # ------------------------------------------------------------------
    async def create_catalogue(self, data: CatalogueCreateRequest, *, actor_id: UUID) -> Catalogue:
        cat = Catalogue(
            company_id=data.company_id,
            owner_department_id=data.owner_department_id,
            code=data.code.strip().upper(),
            name=data.name.strip(),
            description=data.description,
            catalogue_type=data.catalogue_type,
            visibility=data.visibility,
            is_default=data.is_default,
            effective_from=data.effective_from,
            effective_to=data.effective_to,
            config_json=data.config_json,
            created_by=actor_id,
            updated_by=actor_id,
        )
        self.session.add(cat)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Catalogue code already exists for this company.") from exc

        await self._record_history(
            company_id=cat.company_id,
            entity_type="catalogue",
            entity_id=cat.id,
            version_number=cat.current_version_number,
            change_type="created",
            diff={"code": cat.code, "name": cat.name},
            actor_id=actor_id,
        )
        await record_audit_event(
            self.session,
            action="catalogue.created",
            resource_type="catalogue",
            resource_id=str(cat.id),
            actor_id=actor_id,
            metadata={"code": cat.code, "company_id": str(cat.company_id)},
        )
        return cat

    async def get_catalogue(self, catalogue_id: UUID) -> Catalogue:
        cat = await self.session.get(Catalogue, catalogue_id)
        if cat is None or cat.deleted_at is not None:
            raise NotFoundError("Catalogue not found.")
        return cat

    async def list_catalogues(
        self,
        *,
        company_id: UUID,
        status: str | None = None,
        visibility: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Catalogue]:
        stmt = select(Catalogue).where(
            Catalogue.company_id == company_id, Catalogue.deleted_at.is_(None)
        )
        if status:
            stmt = stmt.where(Catalogue.status == status)
        if visibility:
            stmt = stmt.where(Catalogue.visibility == visibility)
        stmt = stmt.order_by(Catalogue.created_at.desc()).limit(limit).offset(offset)
        return list((await self.session.execute(stmt)).scalars().all())

    async def update_catalogue(
        self, catalogue_id: UUID, data: CatalogueUpdateRequest, *, actor_id: UUID
    ) -> Catalogue:
        cat = await self.get_catalogue(catalogue_id)
        if cat.status == "published":
            raise ConflictError(
                "Published catalogue is immutable; create a new version before editing."
            )
        if cat.version != data.version:
            raise ConflictError("Optimistic concurrency conflict on catalogue.")

        updates: dict[str, Any] = {}
        for field in (
            "name",
            "description",
            "visibility",
            "is_default",
            "effective_from",
            "effective_to",
            "config_json",
        ):
            val = getattr(data, field)
            if val is not None:
                setattr(cat, field, val)
                updates[field] = str(val) if isinstance(val, (UUID,)) else val
        cat.version += 1
        cat.updated_by = actor_id
        await self.session.flush()
        await self._record_history(
            company_id=cat.company_id,
            entity_type="catalogue",
            entity_id=cat.id,
            version_number=cat.current_version_number,
            change_type="updated",
            diff=updates,
            actor_id=actor_id,
        )
        return cat

    async def transition_catalogue(
        self,
        catalogue_id: UUID,
        *,
        target_status: str,
        payload: LifecycleActionRequest,
        actor_id: UUID,
    ) -> Catalogue:
        cat = await self.get_catalogue(catalogue_id)
        _assert_transition(cat.status, target_status)

        if target_status == "in_review":
            self.session.add(
                CatalogueApprovalRecord(
                    company_id=cat.company_id,
                    entity_type="catalogue",
                    entity_id=cat.id,
                    action_requested="publish",
                    status="pending",
                    requested_by=actor_id,
                )
            )
        elif target_status == "approved":
            pending = (
                await self.session.execute(
                    select(CatalogueApprovalRecord)
                    .where(
                        CatalogueApprovalRecord.entity_type == "catalogue",
                        CatalogueApprovalRecord.entity_id == cat.id,
                        CatalogueApprovalRecord.status == "pending",
                    )
                    .order_by(CatalogueApprovalRecord.requested_at.desc())
                )
            ).scalar_one_or_none()
            if pending is not None:
                if pending.requested_by == actor_id:
                    raise ForbiddenError(
                        "Separation of duties violation: requester cannot approve own submission."
                    )
                pending.status = "approved"
                pending.decided_by = actor_id
                pending.decided_at = datetime.now(UTC)
                pending.decision_notes = payload.reason
        elif target_status == "published":
            snapshot = {
                "code": cat.code,
                "name": cat.name,
                "catalogue_type": cat.catalogue_type,
                "visibility": cat.visibility,
                "config": cat.config_json,
            }
            self.session.add(
                CatalogueVersion(
                    catalogue_id=cat.id,
                    version_number=cat.current_version_number,
                    status="published",
                    snapshot_json=snapshot,
                    change_summary=payload.change_summary,
                    effective_from=cat.effective_from,
                    effective_to=cat.effective_to,
                    published_at=datetime.now(UTC),
                    published_by=actor_id,
                    created_by=actor_id,
                )
            )

        cat.status = target_status
        cat.updated_by = actor_id
        cat.version += 1
        await self.session.flush()
        await self._record_history(
            company_id=cat.company_id,
            entity_type="catalogue",
            entity_id=cat.id,
            version_number=cat.current_version_number,
            change_type=f"status_{target_status}",
            diff={"reason": payload.reason},
            actor_id=actor_id,
        )
        await record_audit_event(
            self.session,
            action=f"catalogue.{target_status}",
            resource_type="catalogue",
            resource_id=str(cat.id),
            actor_id=actor_id,
            metadata={"version": cat.current_version_number},
        )
        return cat

    async def create_new_catalogue_version(
        self, catalogue_id: UUID, *, actor_id: UUID
    ) -> Catalogue:
        cat = await self.get_catalogue(catalogue_id)
        if cat.status not in ("published", "suspended", "deprecated"):
            raise ConflictError("New version can only be branched from a published catalogue.")
        cat.current_version_number += 1
        cat.status = "draft"
        cat.updated_by = actor_id
        cat.version += 1
        await self.session.flush()
        await self._record_history(
            company_id=cat.company_id,
            entity_type="catalogue",
            entity_id=cat.id,
            version_number=cat.current_version_number,
            change_type="new_version_drafted",
            diff={"version_number": cat.current_version_number},
            actor_id=actor_id,
        )
        return cat

    # ------------------------------------------------------------------
    # Categories (Cycle-Protected)
    # ------------------------------------------------------------------
    async def create_category(
        self, data: CategoryCreateRequest, *, actor_id: UUID
    ) -> CatalogueCategory:
        if data.parent_id is not None:
            parent = await self.session.get(CatalogueCategory, data.parent_id)
            if parent is None or parent.company_id != data.company_id:
                raise NotFoundError("Parent category not found in company.")
            if parent.domain_type != data.domain_type:
                raise AppError("INVALID_CATEGORY_DOMAIN", "Parent domain_type mismatch.")

        cat = CatalogueCategory(
            company_id=data.company_id,
            domain_type=data.domain_type,
            parent_id=data.parent_id,
            code=data.code.strip().upper(),
            name=data.name.strip(),
            description=data.description,
            sort_order=data.sort_order,
            attributes_schema_json=data.attributes_schema_json,
            metadata_json=data.metadata_json,
        )
        self.session.add(cat)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Category code already exists for this domain.") from exc
        await record_audit_event(
            self.session,
            action="catalogue.category_created",
            resource_type="catalogue_category",
            resource_id=str(cat.id),
            actor_id=actor_id,
            metadata={"code": cat.code, "domain": cat.domain_type},
        )
        return cat

    async def update_category(
        self, category_id: UUID, data: CategoryUpdateRequest, *, actor_id: UUID
    ) -> CatalogueCategory:
        cat = await self.session.get(CatalogueCategory, category_id)
        if cat is None:
            raise NotFoundError("Category not found.")
        if data.parent_id is not None:
            if data.parent_id == cat.id:
                raise ConflictError("Category cannot be its own parent.")
            parent = await self.session.get(CatalogueCategory, data.parent_id)
            if parent is None or parent.company_id != cat.company_id:
                raise NotFoundError("Parent category not found in company.")
            cat.parent_id = data.parent_id
        for field in (
            "name",
            "description",
            "sort_order",
            "status",
            "attributes_schema_json",
            "metadata_json",
        ):
            val = getattr(data, field)
            if val is not None:
                setattr(cat, field, val)
        try:
            await self.session.flush()
        except DBAPIError as exc:
            raise ConflictError("Hierarchy cycle detected for category.") from exc
        await record_audit_event(
            self.session,
            action="catalogue.category_updated",
            resource_type="catalogue_category",
            resource_id=str(cat.id),
            actor_id=actor_id,
        )
        return cat

    async def list_categories(
        self, *, company_id: UUID, domain_type: str | None = None
    ) -> list[CatalogueCategory]:
        stmt = select(CatalogueCategory).where(CatalogueCategory.company_id == company_id)
        if domain_type:
            stmt = stmt.where(CatalogueCategory.domain_type == domain_type)
        stmt = stmt.order_by(CatalogueCategory.sort_order.asc(), CatalogueCategory.name.asc())
        return list((await self.session.execute(stmt)).scalars().all())

    # ------------------------------------------------------------------
    # SLAs
    # ------------------------------------------------------------------
    async def create_sla(self, data: SLACreateRequest, *, actor_id: UUID) -> ServiceLevelDefinition:
        sla = ServiceLevelDefinition(
            company_id=data.company_id,
            sla_code=data.sla_code.strip().upper(),
            name=data.name.strip(),
            support_tier=data.support_tier,
            availability_target_percent=data.availability_target_percent,
            response_time_minutes=data.response_time_minutes,
            resolution_time_minutes=data.resolution_time_minutes,
            support_hours=data.support_hours,
            coverage_regions_json=data.coverage_regions_json,
            priority_matrix_json=data.priority_matrix_json,
            escalation_policy_ref=data.escalation_policy_ref,
            exclusions_json=data.exclusions_json,
        )
        self.session.add(sla)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("SLA code already exists for this company.") from exc
        await record_audit_event(
            self.session,
            action="catalogue.sla_created",
            resource_type="service_level_definition",
            resource_id=str(sla.id),
            actor_id=actor_id,
        )
        return sla

    async def list_slas(self, *, company_id: UUID) -> list[ServiceLevelDefinition]:
        stmt = select(ServiceLevelDefinition).where(ServiceLevelDefinition.company_id == company_id)
        return list((await self.session.execute(stmt)).scalars().all())

    # ------------------------------------------------------------------
    # Products
    # ------------------------------------------------------------------
    async def create_product(
        self, data: ProductCreateRequest, *, actor_id: UUID
    ) -> CatalogueProduct:
        cat = await self.get_catalogue(data.catalogue_id)
        if cat.company_id != data.company_id:
            raise AppError("COMPANY_MISMATCH", "Catalogue does not belong to company.")
        if data.category_id is not None:
            category = await self.session.get(CatalogueCategory, data.category_id)
            if (
                category is None
                or category.company_id != data.company_id
                or category.domain_type != "product"
            ):
                raise AppError("INVALID_CATEGORY", "Invalid product category.")

        prod = CatalogueProduct(
            company_id=data.company_id,
            catalogue_id=data.catalogue_id,
            category_id=data.category_id,
            sku=data.sku.strip().upper(),
            name=data.name.strip(),
            short_description=data.short_description,
            detailed_description=data.detailed_description,
            product_type=data.product_type,
            brand_owner=data.brand_owner,
            tags_json=data.tags_json,
            attributes_json=data.attributes_json,
            supported_regions_json=data.supported_regions_json,
            supported_currencies_json=[c.upper() for c in data.supported_currencies_json],
            available_from=data.available_from,
            available_to=data.available_to,
            tax_classification_code=data.tax_classification_code,
            accounting_code=data.accounting_code,
            internal_cost_amount=data.internal_cost_amount,
            internal_cost_currency=(
                data.internal_cost_currency.upper() if data.internal_cost_currency else None
            ),
            supplier_ref=data.supplier_ref,
            created_by=actor_id,
        )
        self.session.add(prod)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Product SKU already exists for this company.") from exc
        await self._record_history(
            company_id=prod.company_id,
            entity_type="product",
            entity_id=prod.id,
            version_number=prod.current_version_number,
            change_type="created",
            diff={"sku": prod.sku, "name": prod.name},
            actor_id=actor_id,
        )
        return prod

    async def get_product(self, product_id: UUID) -> CatalogueProduct:
        prod = await self.session.get(CatalogueProduct, product_id)
        if prod is None or prod.deleted_at is not None:
            raise NotFoundError("Product not found.")
        return prod

    async def list_products(
        self,
        *,
        company_id: UUID,
        catalogue_id: UUID | None = None,
        status: str | None = None,
        product_type: str | None = None,
        category_id: UUID | None = None,
        search: str | None = None,
        tag: str | None = None,
        currency: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[CatalogueProduct]:
        stmt = select(CatalogueProduct).where(
            CatalogueProduct.company_id == company_id,
            CatalogueProduct.deleted_at.is_(None),
        )
        if catalogue_id:
            stmt = stmt.where(CatalogueProduct.catalogue_id == catalogue_id)
        if status:
            stmt = stmt.where(CatalogueProduct.status == status)
        if product_type:
            stmt = stmt.where(CatalogueProduct.product_type == product_type)
        if category_id:
            stmt = stmt.where(CatalogueProduct.category_id == category_id)
        if search:
            q = f"%{search.strip()}%"
            stmt = stmt.where(
                or_(
                    CatalogueProduct.name.ilike(q),
                    CatalogueProduct.sku.ilike(q),
                    CatalogueProduct.short_description.ilike(q),
                )
            )
        if tag:
            stmt = stmt.where(CatalogueProduct.tags_json.contains([tag]))
        if currency:
            stmt = stmt.where(
                CatalogueProduct.supported_currencies_json.contains([currency.upper()])
            )
        stmt = stmt.order_by(CatalogueProduct.created_at.desc()).limit(limit).offset(offset)
        return list((await self.session.execute(stmt)).scalars().all())

    async def update_product(
        self, product_id: UUID, data: ProductUpdateRequest, *, actor_id: UUID
    ) -> CatalogueProduct:
        prod = await self.get_product(product_id)
        if prod.status == "published":
            raise ConflictError(
                "Published product version is immutable; create a new version to modify."
            )
        if prod.version != data.version:
            raise ConflictError("Optimistic concurrency conflict on product.")

        for field in (
            "category_id",
            "name",
            "short_description",
            "detailed_description",
            "tags_json",
            "attributes_json",
            "supported_regions_json",
            "supported_currencies_json",
            "available_from",
            "available_to",
            "tax_classification_code",
            "accounting_code",
            "internal_cost_amount",
            "internal_cost_currency",
        ):
            val = getattr(data, field)
            if val is not None:
                setattr(prod, field, val)
        prod.version += 1
        await self.session.flush()
        await self._record_history(
            company_id=prod.company_id,
            entity_type="product",
            entity_id=prod.id,
            version_number=prod.current_version_number,
            change_type="updated",
            diff={"version": prod.version},
            actor_id=actor_id,
        )
        return prod

    async def transition_product(
        self,
        product_id: UUID,
        *,
        target_status: str,
        payload: LifecycleActionRequest,
        actor_id: UUID,
    ) -> CatalogueProduct:
        prod = await self.get_product(product_id)
        _assert_transition(prod.status, target_status)
        if target_status == "deprecated" and payload.replacement_id is not None:
            prod.replacement_product_id = payload.replacement_id
        if target_status == "published":
            self.session.add(
                CatalogueProductVersion(
                    product_id=prod.id,
                    version_number=prod.current_version_number,
                    status="published",
                    snapshot_json={
                        "sku": prod.sku,
                        "name": prod.name,
                        "product_type": prod.product_type,
                        "attributes": prod.attributes_json,
                        "supported_currencies": prod.supported_currencies_json,
                        "tax_classification_code": prod.tax_classification_code,
                    },
                    change_impact_summary=payload.change_summary,
                    deprecation_notice=payload.deprecation_notice,
                    effective_from=prod.available_from,
                    effective_to=prod.available_to,
                    published_at=datetime.now(UTC),
                    published_by=actor_id,
                    created_by=actor_id,
                )
            )
        prod.status = target_status
        prod.version += 1
        await self.session.flush()
        await self._record_history(
            company_id=prod.company_id,
            entity_type="product",
            entity_id=prod.id,
            version_number=prod.current_version_number,
            change_type=f"status_{target_status}",
            diff={"reason": payload.reason},
            actor_id=actor_id,
        )
        return prod

    async def create_new_product_version(
        self, product_id: UUID, *, actor_id: UUID
    ) -> CatalogueProduct:
        prod = await self.get_product(product_id)
        if prod.status not in ("published", "suspended", "deprecated"):
            raise ConflictError("New version can only be created from published/deprecated state.")
        prod.current_version_number += 1
        prod.status = "draft"
        prod.version += 1
        await self.session.flush()
        return prod

    async def delete_product(self, product_id: UUID, *, actor_id: UUID) -> None:
        prod = await self.get_product(product_id)
        comp_refs = (
            await self.session.execute(
                select(func.count())
                .select_from(CataloguePackageComponent)
                .where(
                    CataloguePackageComponent.component_type == "product",
                    CataloguePackageComponent.component_id == prod.id,
                )
            )
        ).scalar_one()
        if comp_refs > 0 or prod.status == "published":
            raise ConflictError(
                "Cannot delete product that is published or referenced by packages; archive it."
            )
        prod.deleted_at = datetime.now(UTC)
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="catalogue.product_deleted",
            resource_type="catalogue_product",
            resource_id=str(prod.id),
            actor_id=actor_id,
        )

    # ------------------------------------------------------------------
    # Services
    # ------------------------------------------------------------------
    async def create_service(
        self, data: ServiceCreateRequest, *, actor_id: UUID
    ) -> CatalogueService:
        cat = await self.get_catalogue(data.catalogue_id)
        if cat.company_id != data.company_id:
            raise AppError("COMPANY_MISMATCH", "Catalogue does not belong to company.")
        if data.category_id is not None:
            category = await self.session.get(CatalogueCategory, data.category_id)
            if (
                category is None
                or category.company_id != data.company_id
                or category.domain_type != "service"
            ):
                raise AppError("INVALID_CATEGORY", "Invalid service category.")

        svc = CatalogueService(
            company_id=data.company_id,
            catalogue_id=data.catalogue_id,
            category_id=data.category_id,
            service_code=data.service_code.strip().upper(),
            name=data.name.strip(),
            short_description=data.short_description,
            detailed_description=data.detailed_description,
            service_type=data.service_type,
            delivery_model=data.delivery_model,
            owner_employee_id=data.owner_employee_id,
            responsible_department_id=data.responsible_department_id,
            responsible_team_id=data.responsible_team_id,
            estimated_duration_days=data.estimated_duration_days,
            complexity_level=data.complexity_level,
            supported_regions_json=data.supported_regions_json,
            prerequisites_json=data.prerequisites_json,
            required_capabilities_json=data.required_capabilities_json,
            deliverables_json=data.deliverables_json,
            acceptance_criteria_json=data.acceptance_criteria_json,
            exclusions_json=data.exclusions_json,
            sla_definition_id=data.sla_definition_id,
            tags_json=data.tags_json,
            attributes_json=data.attributes_json,
            tax_classification_code=data.tax_classification_code,
            accounting_code=data.accounting_code,
            internal_cost_amount=data.internal_cost_amount,
            internal_cost_currency=(
                data.internal_cost_currency.upper() if data.internal_cost_currency else None
            ),
            created_by=actor_id,
        )
        self.session.add(svc)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Service code already exists for this company.") from exc
        await self._record_history(
            company_id=svc.company_id,
            entity_type="service",
            entity_id=svc.id,
            version_number=svc.current_version_number,
            change_type="created",
            diff={"service_code": svc.service_code, "name": svc.name},
            actor_id=actor_id,
        )
        return svc

    async def get_service(self, service_id: UUID) -> CatalogueService:
        svc = await self.session.get(CatalogueService, service_id)
        if svc is None or svc.deleted_at is not None:
            raise NotFoundError("Catalogue service not found.")
        return svc

    async def list_services(
        self,
        *,
        company_id: UUID,
        catalogue_id: UUID | None = None,
        status: str | None = None,
        service_type: str | None = None,
        search: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[CatalogueService]:
        stmt = select(CatalogueService).where(
            CatalogueService.company_id == company_id,
            CatalogueService.deleted_at.is_(None),
        )
        if catalogue_id:
            stmt = stmt.where(CatalogueService.catalogue_id == catalogue_id)
        if status:
            stmt = stmt.where(CatalogueService.status == status)
        if service_type:
            stmt = stmt.where(CatalogueService.service_type == service_type)
        if search:
            q = f"%{search.strip()}%"
            stmt = stmt.where(
                or_(
                    CatalogueService.name.ilike(q),
                    CatalogueService.service_code.ilike(q),
                    CatalogueService.short_description.ilike(q),
                )
            )
        stmt = stmt.order_by(CatalogueService.created_at.desc()).limit(limit).offset(offset)
        return list((await self.session.execute(stmt)).scalars().all())

    async def update_service(
        self, service_id: UUID, data: ServiceUpdateRequest, *, actor_id: UUID
    ) -> CatalogueService:
        svc = await self.get_service(service_id)
        if svc.status == "published":
            raise ConflictError(
                "Published service version is immutable; create a new version to modify."
            )
        if svc.version != data.version:
            raise ConflictError("Optimistic concurrency conflict on service.")
        for field in (
            "category_id",
            "name",
            "short_description",
            "detailed_description",
            "delivery_model",
            "estimated_duration_days",
            "complexity_level",
            "deliverables_json",
            "acceptance_criteria_json",
            "sla_definition_id",
            "tags_json",
            "attributes_json",
            "internal_cost_amount",
            "internal_cost_currency",
        ):
            val = getattr(data, field)
            if val is not None:
                setattr(svc, field, val)
        svc.version += 1
        await self.session.flush()
        return svc

    async def transition_service(
        self,
        service_id: UUID,
        *,
        target_status: str,
        payload: LifecycleActionRequest,
        actor_id: UUID,
    ) -> CatalogueService:
        svc = await self.get_service(service_id)
        _assert_transition(svc.status, target_status)
        if target_status == "deprecated" and payload.replacement_id is not None:
            svc.replacement_service_id = payload.replacement_id
        if target_status == "published":
            self.session.add(
                CatalogueServiceVersion(
                    service_id=svc.id,
                    version_number=svc.current_version_number,
                    status="published",
                    snapshot_json={
                        "service_code": svc.service_code,
                        "name": svc.name,
                        "service_type": svc.service_type,
                        "delivery_model": svc.delivery_model,
                        "deliverables": svc.deliverables_json,
                        "sla_definition_id": (
                            str(svc.sla_definition_id) if svc.sla_definition_id else None
                        ),
                    },
                    change_impact_summary=payload.change_summary,
                    deprecation_notice=payload.deprecation_notice,
                    published_at=datetime.now(UTC),
                    published_by=actor_id,
                    created_by=actor_id,
                )
            )
        svc.status = target_status
        svc.version += 1
        await self.session.flush()
        await self._record_history(
            company_id=svc.company_id,
            entity_type="service",
            entity_id=svc.id,
            version_number=svc.current_version_number,
            change_type=f"status_{target_status}",
            diff={"reason": payload.reason},
            actor_id=actor_id,
        )
        return svc

    async def create_new_service_version(
        self, service_id: UUID, *, actor_id: UUID
    ) -> CatalogueService:
        svc = await self.get_service(service_id)
        if svc.status not in ("published", "suspended", "deprecated"):
            raise ConflictError("New version can only be created from published/deprecated state.")
        svc.current_version_number += 1
        svc.status = "draft"
        svc.version += 1
        await self.session.flush()
        return svc

    # ------------------------------------------------------------------
    # Offering Relationships
    # ------------------------------------------------------------------
    async def add_relationship(
        self, data: OfferingRelationshipCreateRequest, *, actor_id: UUID
    ) -> CatalogueOfferingRelationship:
        if data.source_type == data.target_type and data.source_id == data.target_id:
            raise AppError("SELF_RELATIONSHIP", "Offering cannot relate to itself.")
        await ensure_offering_exists(
            self.session,
            company_id=data.company_id,
            offering_type=data.source_type,
            offering_id=data.source_id,
        )
        await ensure_offering_exists(
            self.session,
            company_id=data.company_id,
            offering_type=data.target_type,
            offering_id=data.target_id,
        )
        rel = CatalogueOfferingRelationship(
            company_id=data.company_id,
            source_type=data.source_type,
            source_id=data.source_id,
            target_type=data.target_type,
            target_id=data.target_id,
            relationship_type=data.relationship_type,
            notes=data.notes,
        )
        self.session.add(rel)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Offering relationship already exists.") from exc
        return rel

    # ------------------------------------------------------------------
    # Packages & Circular Composition Prevention
    # ------------------------------------------------------------------
    async def create_package(
        self, data: PackageCreateRequest, *, actor_id: UUID
    ) -> CataloguePackage:
        cat = await self.get_catalogue(data.catalogue_id)
        if cat.company_id != data.company_id:
            raise AppError("COMPANY_MISMATCH", "Catalogue does not belong to company.")
        pkg = CataloguePackage(
            company_id=data.company_id,
            catalogue_id=data.catalogue_id,
            package_code=data.package_code.strip().upper(),
            name=data.name.strip(),
            description=data.description,
            is_customizable=data.is_customizable,
            bundle_discount_percent=data.bundle_discount_percent,
            effective_from=data.effective_from,
            effective_to=data.effective_to,
            eligibility_metadata_json=data.eligibility_metadata_json,
            created_by=actor_id,
        )
        self.session.add(pkg)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Package code already exists for this company.") from exc
        return pkg

    async def get_package(self, package_id: UUID) -> CataloguePackage:
        pkg = await self.session.get(CataloguePackage, package_id)
        if pkg is None or pkg.deleted_at is not None:
            raise NotFoundError("Catalogue package not found.")
        return pkg

    async def _detect_package_cycle(self, root_package_id: UUID, candidate_id: UUID) -> bool:
        if root_package_id == candidate_id:
            return True
        visited: set[UUID] = set()
        queue: list[UUID] = [candidate_id]
        while queue:
            curr = queue.pop(0)
            if curr == root_package_id:
                return True
            if curr in visited:
                continue
            visited.add(curr)
            children = (
                (
                    await self.session.execute(
                        select(CataloguePackageComponent.component_id).where(
                            CataloguePackageComponent.package_id == curr,
                            CataloguePackageComponent.component_type == "package",
                        )
                    )
                )
                .scalars()
                .all()
            )
            queue.extend(children)
        return False

    async def add_package_component(
        self, package_id: UUID, data: PackageComponentAddRequest, *, actor_id: UUID
    ) -> CataloguePackageComponent:
        pkg = await self.get_package(package_id)
        if pkg.status == "published":
            raise ConflictError(
                "Published package is immutable; create a new package version before modifying."
            )
        await ensure_offering_exists(
            self.session,
            company_id=pkg.company_id,
            offering_type=data.component_type,
            offering_id=data.component_id,
        )
        if data.component_type == "package" and await self._detect_package_cycle(
            pkg.id, data.component_id
        ):
            raise ConflictError("Circular package composition is not allowed.")
        if data.max_quantity is not None and data.max_quantity < data.min_quantity:
            raise AppError("INVALID_QUANTITY_RANGE", "max_quantity must be >= min_quantity.")

        comp = CataloguePackageComponent(
            package_id=pkg.id,
            component_type=data.component_type,
            component_id=data.component_id,
            is_required=data.is_required,
            default_quantity=data.default_quantity,
            min_quantity=data.min_quantity,
            max_quantity=data.max_quantity,
            price_override_amount=data.price_override_amount,
            price_override_currency=(
                data.price_override_currency.upper() if data.price_override_currency else None
            ),
            discount_percent=data.discount_percent,
            sort_order=data.sort_order,
        )
        self.session.add(comp)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Component already exists in package.") from exc
        return comp

    async def transition_package(
        self,
        package_id: UUID,
        *,
        target_status: str,
        payload: LifecycleActionRequest,
        actor_id: UUID,
    ) -> CataloguePackage:
        pkg = await self.get_package(package_id)
        _assert_transition(pkg.status, target_status)
        if target_status == "published":
            comps = (
                (
                    await self.session.execute(
                        select(CataloguePackageComponent).where(
                            CataloguePackageComponent.package_id == pkg.id
                        )
                    )
                )
                .scalars()
                .all()
            )
            self.session.add(
                CataloguePackageVersion(
                    package_id=pkg.id,
                    version_number=pkg.current_version_number,
                    status="published",
                    snapshot_json={
                        "package_code": pkg.package_code,
                        "name": pkg.name,
                        "bundle_discount_percent": str(pkg.bundle_discount_percent),
                        "components": [
                            {
                                "component_type": c.component_type,
                                "component_id": str(c.component_id),
                                "is_required": c.is_required,
                                "default_quantity": c.default_quantity,
                                "discount_percent": str(c.discount_percent),
                            }
                            for c in comps
                        ],
                    },
                    published_at=datetime.now(UTC),
                    published_by=actor_id,
                    created_by=actor_id,
                )
            )
        pkg.status = target_status
        pkg.version += 1
        await self.session.flush()
        return pkg

    async def create_new_package_version(
        self, package_id: UUID, *, actor_id: UUID
    ) -> CataloguePackage:
        pkg = await self.get_package(package_id)
        if pkg.status not in ("published", "suspended", "deprecated"):
            raise ConflictError(
                "New package version requires published/suspended/deprecated state."
            )
        pkg.current_version_number += 1
        pkg.status = "draft"
        pkg.version += 1
        await self.session.flush()
        return pkg

    # ------------------------------------------------------------------
    # Features & Capabilities
    # ------------------------------------------------------------------
    async def create_feature(
        self, data: FeatureCreateRequest, *, actor_id: UUID
    ) -> CatalogueFeature:
        feat = CatalogueFeature(
            company_id=data.company_id,
            feature_code=data.feature_code.strip().lower(),
            name=data.name.strip(),
            category=data.category.strip(),
            description=data.description,
            value_type=data.value_type,
            default_value_json=data.default_value_json,
            allowed_values_json=data.allowed_values_json,
            unit_label=data.unit_label,
            is_configurable=data.is_configurable,
            module_code_ref=data.module_code_ref,
        )
        self.session.add(feat)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Feature code already exists for this company.") from exc
        return feat

    async def assign_feature_to_offering(
        self,
        *,
        company_id: UUID,
        offering_type: str,
        offering_id: UUID,
        data: OfferingFeatureAssignRequest,
    ) -> CatalogueOfferingFeature:
        await ensure_offering_exists(
            self.session,
            company_id=company_id,
            offering_type=offering_type,
            offering_id=offering_id,
        )
        feat = await self.session.get(CatalogueFeature, data.feature_id)
        if feat is None or feat.company_id != company_id:
            raise NotFoundError("Feature not found in company.")

        # Validate feature exclusion rules against already-assigned features
        existing_links = (
            (
                await self.session.execute(
                    select(CatalogueOfferingFeature.feature_id).where(
                        CatalogueOfferingFeature.offering_type == offering_type,
                        CatalogueOfferingFeature.offering_id == offering_id,
                    )
                )
            )
            .scalars()
            .all()
        )
        if existing_links:
            exclusions = (
                (
                    await self.session.execute(
                        select(CatalogueFeatureRule).where(
                            CatalogueFeatureRule.rule_type == "excludes",
                            or_(
                                (CatalogueFeatureRule.feature_id == feat.id)
                                & (CatalogueFeatureRule.target_feature_id.in_(existing_links)),
                                (CatalogueFeatureRule.target_feature_id == feat.id)
                                & (CatalogueFeatureRule.feature_id.in_(existing_links)),
                            ),
                        )
                    )
                )
                .scalars()
                .all()
            )
            if exclusions:
                raise ConflictError("Feature conflicts with an excluded feature on this offering.")

        link = CatalogueOfferingFeature(
            offering_type=offering_type,
            offering_id=offering_id,
            feature_id=feat.id,
            value_json=data.value_json,
            is_included=data.is_included,
        )
        self.session.add(link)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Feature already assigned to this offering.") from exc
        return link

    # ------------------------------------------------------------------
    # Governance Approvals (Separation of Duties)
    # ------------------------------------------------------------------
    async def decide_approval(
        self, approval_id: UUID, data: ApprovalDecisionRequest, *, actor_id: UUID
    ) -> CatalogueApprovalRecord:
        rec = await self.session.get(CatalogueApprovalRecord, approval_id)
        if rec is None:
            raise NotFoundError("Approval record not found.")
        if rec.status != "pending":
            raise ConflictError("Approval record has already been decided.")
        if rec.requested_by == actor_id:
            raise ForbiddenError(
                "Separation of duties violation: requester cannot approve or reject own request."
            )
        rec.status = data.decision
        rec.decided_by = actor_id
        rec.decision_notes = data.decision_notes
        rec.decided_at = datetime.now(UTC)
        await self.session.flush()
        await record_audit_event(
            self.session,
            action=f"catalogue.approval_{data.decision}",
            resource_type=rec.entity_type,
            resource_id=str(rec.entity_id),
            actor_id=actor_id,
        )
        return rec
