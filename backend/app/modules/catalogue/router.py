"""Module 7 FastAPI Routers: Internal & Tenant Service Catalogue."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    AuthenticatedPrincipal,
    require_permissions,
    require_tenant_principal,
)
from app.core.config import Settings, get_settings
from app.infrastructure.database import get_db_session
from app.modules.catalogue.models import Catalogue, CatalogueProduct, CatalogueService
from app.modules.catalogue.models_pricing import (
    ClientCatalogueAssignment,
    ClientCommercialOverride,
)
from app.modules.catalogue.ports import Module7TenantEntitlementAdapter
from app.modules.catalogue.pricing_service import CataloguePricingService
from app.modules.catalogue.schemas import (
    CatalogueCreateRequest,
    CatalogueOut,
    CatalogueUpdateRequest,
    CategoryCreateRequest,
    CategoryOut,
    CategoryUpdateRequest,
    FeatureCreateRequest,
    FeatureOut,
    LifecycleActionRequest,
    OfferingFeatureAssignRequest,
    OfferingRelationshipCreateRequest,
    PackageComponentAddRequest,
    PackageCreateRequest,
    PackageOut,
    ProductCreateRequest,
    ProductOut,
    ProductUpdateRequest,
    ServiceCreateRequest,
    ServiceOut,
    ServiceUpdateRequest,
    SLACreateRequest,
    SLAOut,
)
from app.modules.catalogue.schemas_pricing import (
    AddonCreateRequest,
    ApprovalDecisionRequest,
    ClientCatalogueAssignRequest,
    ClientOverrideCreateRequest,
    CSVImportRequest,
    DiscountCreateRequest,
    DocumentCreateRequest,
    PriceBookCreateRequest,
    PriceBookItemCreateRequest,
    PriceBookItemOut,
    PriceBookOut,
    PricingModelCreateRequest,
    PricingModelOut,
    QuoteResolveRequest,
    RuleCreateRequest,
    RuleEvaluateRequest,
)
from app.modules.catalogue.service import CatalogueCoreService
from app.modules.identity.service import RBACService

internal_catalogue_router = APIRouter(prefix="/catalogues", tags=["Service Catalogue"])
tenant_catalogue_router = APIRouter(prefix="/catalogue", tags=["Tenant Catalogue"])


async def _has_cost_permission(session: AsyncSession, principal: AuthenticatedPrincipal) -> bool:
    _, perms = await RBACService(session).get_user_roles_and_permissions(
        user_id=principal.user_id, scope="internal", tenant_id=None
    )
    return "catalogue:cost:read" in perms


def _redact_product(prod: CatalogueProduct, *, include_cost: bool) -> ProductOut:
    out = ProductOut.model_validate(prod)
    if not include_cost:
        out.internal_cost_amount = None
        out.internal_cost_currency = None
        out.supplier_ref = None
    return out


def _redact_service(svc: CatalogueService, *, include_cost: bool) -> ServiceOut:
    out = ServiceOut.model_validate(svc)
    if not include_cost:
        out.internal_cost_amount = None
        out.internal_cost_currency = None
    return out


# ======================================================================
# Catalogues
# ======================================================================
@internal_catalogue_router.post(
    "", response_model=CatalogueOut, status_code=status.HTTP_201_CREATED
)
async def create_catalogue(
    payload: CatalogueCreateRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("catalogue:create"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> CatalogueOut:
    cat = await CatalogueCoreService(session).create_catalogue(payload, actor_id=principal.user_id)
    await session.commit()
    await session.refresh(cat)
    return CatalogueOut.model_validate(cat)


@internal_catalogue_router.get("", response_model=list[CatalogueOut])
async def list_catalogues(
    company_id: Annotated[UUID, Query()],
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("catalogue:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    visibility: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[CatalogueOut]:
    rows = await CatalogueCoreService(session).list_catalogues(
        company_id=company_id,
        status=status_filter,
        visibility=visibility,
        limit=limit,
        offset=offset,
    )
    return [CatalogueOut.model_validate(r) for r in rows]


@internal_catalogue_router.get("/{catalogue_id}", response_model=CatalogueOut)
async def get_catalogue(
    catalogue_id: UUID,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("catalogue:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> CatalogueOut:
    cat = await CatalogueCoreService(session).get_catalogue(catalogue_id)
    return CatalogueOut.model_validate(cat)


@internal_catalogue_router.patch("/{catalogue_id}", response_model=CatalogueOut)
async def update_catalogue(
    catalogue_id: UUID,
    payload: CatalogueUpdateRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("catalogue:update"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> CatalogueOut:
    cat = await CatalogueCoreService(session).update_catalogue(
        catalogue_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    await session.refresh(cat)
    return CatalogueOut.model_validate(cat)


@internal_catalogue_router.post("/{catalogue_id}/submit-review", response_model=CatalogueOut)
async def submit_catalogue_review(
    catalogue_id: UUID,
    payload: LifecycleActionRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("catalogue:update"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> CatalogueOut:
    cat = await CatalogueCoreService(session).transition_catalogue(
        catalogue_id, target_status="in_review", payload=payload, actor_id=principal.user_id
    )
    await session.commit()
    await session.refresh(cat)
    return CatalogueOut.model_validate(cat)


@internal_catalogue_router.post("/{catalogue_id}/approve", response_model=CatalogueOut)
async def approve_catalogue(
    catalogue_id: UUID,
    payload: LifecycleActionRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("catalogue:approve"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> CatalogueOut:
    cat = await CatalogueCoreService(session).transition_catalogue(
        catalogue_id, target_status="approved", payload=payload, actor_id=principal.user_id
    )
    await session.commit()
    await session.refresh(cat)
    return CatalogueOut.model_validate(cat)


@internal_catalogue_router.post("/{catalogue_id}/publish", response_model=CatalogueOut)
async def publish_catalogue(
    catalogue_id: UUID,
    payload: LifecycleActionRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("catalogue:publish"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> CatalogueOut:
    cat = await CatalogueCoreService(session).transition_catalogue(
        catalogue_id, target_status="published", payload=payload, actor_id=principal.user_id
    )
    await session.commit()
    await session.refresh(cat)
    return CatalogueOut.model_validate(cat)


@internal_catalogue_router.post("/{catalogue_id}/archive", response_model=CatalogueOut)
async def archive_catalogue(
    catalogue_id: UUID,
    payload: LifecycleActionRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("catalogue:archive"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> CatalogueOut:
    cat = await CatalogueCoreService(session).transition_catalogue(
        catalogue_id, target_status="archived", payload=payload, actor_id=principal.user_id
    )
    await session.commit()
    await session.refresh(cat)
    return CatalogueOut.model_validate(cat)


@internal_catalogue_router.post("/{catalogue_id}/new-version", response_model=CatalogueOut)
async def new_catalogue_version(
    catalogue_id: UUID,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("catalogue:update"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> CatalogueOut:
    cat = await CatalogueCoreService(session).create_new_catalogue_version(
        catalogue_id, actor_id=principal.user_id
    )
    await session.commit()
    await session.refresh(cat)
    return CatalogueOut.model_validate(cat)


# ======================================================================
# Categories & SLAs
# ======================================================================
@internal_catalogue_router.post(
    "/categories", response_model=CategoryOut, status_code=status.HTTP_201_CREATED
)
async def create_category(
    payload: CategoryCreateRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("catalogue:create"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> CategoryOut:
    cat = await CatalogueCoreService(session).create_category(payload, actor_id=principal.user_id)
    await session.commit()
    await session.refresh(cat)
    return CategoryOut.model_validate(cat)


@internal_catalogue_router.patch("/categories/{category_id}", response_model=CategoryOut)
async def update_category(
    category_id: UUID,
    payload: CategoryUpdateRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("catalogue:update"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> CategoryOut:
    cat = await CatalogueCoreService(session).update_category(
        category_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    await session.refresh(cat)
    return CategoryOut.model_validate(cat)


@internal_catalogue_router.get("/categories", response_model=list[CategoryOut])
async def list_categories(
    company_id: Annotated[UUID, Query()],
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("catalogue:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    domain_type: Annotated[str | None, Query()] = None,
) -> list[CategoryOut]:
    rows = await CatalogueCoreService(session).list_categories(
        company_id=company_id, domain_type=domain_type
    )
    return [CategoryOut.model_validate(r) for r in rows]


@internal_catalogue_router.post("/slas", response_model=SLAOut, status_code=status.HTTP_201_CREATED)
async def create_sla(
    payload: SLACreateRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("catalogue:create"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> SLAOut:
    sla = await CatalogueCoreService(session).create_sla(payload, actor_id=principal.user_id)
    await session.commit()
    await session.refresh(sla)
    return SLAOut.model_validate(sla)


@internal_catalogue_router.get("/slas", response_model=list[SLAOut])
async def list_slas(
    company_id: Annotated[UUID, Query()],
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("catalogue:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> list[SLAOut]:
    rows = await CatalogueCoreService(session).list_slas(company_id=company_id)
    return [SLAOut.model_validate(r) for r in rows]


# ======================================================================
# Products
# ======================================================================
@internal_catalogue_router.post(
    "/products", response_model=ProductOut, status_code=status.HTTP_201_CREATED
)
async def create_product(
    payload: ProductCreateRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("products:create"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ProductOut:
    prod = await CatalogueCoreService(session).create_product(payload, actor_id=principal.user_id)
    include_cost = await _has_cost_permission(session, principal)
    await session.commit()
    await session.refresh(prod)
    return _redact_product(prod, include_cost=include_cost)


@internal_catalogue_router.get("/products", response_model=list[ProductOut])
async def list_products(
    company_id: Annotated[UUID, Query()],
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("products:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    catalogue_id: Annotated[UUID | None, Query()] = None,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    product_type: Annotated[str | None, Query()] = None,
    category_id: Annotated[UUID | None, Query()] = None,
    search: Annotated[str | None, Query()] = None,
    tag: Annotated[str | None, Query()] = None,
    currency: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[ProductOut]:
    rows = await CatalogueCoreService(session).list_products(
        company_id=company_id,
        catalogue_id=catalogue_id,
        status=status_filter,
        product_type=product_type,
        category_id=category_id,
        search=search,
        tag=tag,
        currency=currency,
        limit=limit,
        offset=offset,
    )
    include_cost = await _has_cost_permission(session, principal)
    return [_redact_product(r, include_cost=include_cost) for r in rows]


@internal_catalogue_router.get("/products/{product_id}", response_model=ProductOut)
async def get_product(
    product_id: UUID,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("products:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ProductOut:
    prod = await CatalogueCoreService(session).get_product(product_id)
    include_cost = await _has_cost_permission(session, principal)
    return _redact_product(prod, include_cost=include_cost)


@internal_catalogue_router.patch("/products/{product_id}", response_model=ProductOut)
async def update_product(
    product_id: UUID,
    payload: ProductUpdateRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("products:update"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ProductOut:
    prod = await CatalogueCoreService(session).update_product(
        product_id, payload, actor_id=principal.user_id
    )
    include_cost = await _has_cost_permission(session, principal)
    await session.commit()
    await session.refresh(prod)
    return _redact_product(prod, include_cost=include_cost)


@internal_catalogue_router.post("/products/{product_id}/transition", response_model=ProductOut)
async def transition_product(
    product_id: UUID,
    target_status: Annotated[str, Query()],
    payload: LifecycleActionRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("products:publish"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ProductOut:
    prod = await CatalogueCoreService(session).transition_product(
        product_id, target_status=target_status, payload=payload, actor_id=principal.user_id
    )
    include_cost = await _has_cost_permission(session, principal)
    await session.commit()
    await session.refresh(prod)
    return _redact_product(prod, include_cost=include_cost)


@internal_catalogue_router.post("/products/{product_id}/new-version", response_model=ProductOut)
async def new_product_version(
    product_id: UUID,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("products:update"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ProductOut:
    prod = await CatalogueCoreService(session).create_new_product_version(
        product_id, actor_id=principal.user_id
    )
    include_cost = await _has_cost_permission(session, principal)
    await session.commit()
    await session.refresh(prod)
    return _redact_product(prod, include_cost=include_cost)


@internal_catalogue_router.delete("/products/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_product(
    product_id: UUID,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("catalogue:delete"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> None:
    await CatalogueCoreService(session).delete_product(product_id, actor_id=principal.user_id)
    await session.commit()


# ======================================================================
# Services
# ======================================================================
@internal_catalogue_router.post(
    "/services", response_model=ServiceOut, status_code=status.HTTP_201_CREATED
)
async def create_service(
    payload: ServiceCreateRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("services:create"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ServiceOut:
    svc = await CatalogueCoreService(session).create_service(payload, actor_id=principal.user_id)
    include_cost = await _has_cost_permission(session, principal)
    await session.commit()
    await session.refresh(svc)
    return _redact_service(svc, include_cost=include_cost)


@internal_catalogue_router.get("/services", response_model=list[ServiceOut])
async def list_services(
    company_id: Annotated[UUID, Query()],
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("services:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    catalogue_id: Annotated[UUID | None, Query()] = None,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    service_type: Annotated[str | None, Query()] = None,
    search: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[ServiceOut]:
    rows = await CatalogueCoreService(session).list_services(
        company_id=company_id,
        catalogue_id=catalogue_id,
        status=status_filter,
        service_type=service_type,
        search=search,
        limit=limit,
        offset=offset,
    )
    include_cost = await _has_cost_permission(session, principal)
    return [_redact_service(r, include_cost=include_cost) for r in rows]


@internal_catalogue_router.patch("/services/{service_id}", response_model=ServiceOut)
async def update_service(
    service_id: UUID,
    payload: ServiceUpdateRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("services:update"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ServiceOut:
    svc = await CatalogueCoreService(session).update_service(
        service_id, payload, actor_id=principal.user_id
    )
    include_cost = await _has_cost_permission(session, principal)
    await session.commit()
    await session.refresh(svc)
    return _redact_service(svc, include_cost=include_cost)


@internal_catalogue_router.post("/services/{service_id}/transition", response_model=ServiceOut)
async def transition_service(
    service_id: UUID,
    target_status: Annotated[str, Query()],
    payload: LifecycleActionRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("services:publish"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ServiceOut:
    svc = await CatalogueCoreService(session).transition_service(
        service_id, target_status=target_status, payload=payload, actor_id=principal.user_id
    )
    include_cost = await _has_cost_permission(session, principal)
    await session.commit()
    await session.refresh(svc)
    return _redact_service(svc, include_cost=include_cost)


@internal_catalogue_router.post("/services/{service_id}/new-version", response_model=ServiceOut)
async def new_service_version(
    service_id: UUID,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("services:update"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ServiceOut:
    svc = await CatalogueCoreService(session).create_new_service_version(
        service_id, actor_id=principal.user_id
    )
    include_cost = await _has_cost_permission(session, principal)
    await session.commit()
    await session.refresh(svc)
    return _redact_service(svc, include_cost=include_cost)


# ======================================================================
# Relationships, Packages & Features
# ======================================================================
@internal_catalogue_router.post("/relationships", status_code=status.HTTP_201_CREATED)
async def create_relationship(
    payload: OfferingRelationshipCreateRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("catalogue:update"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    rel = await CatalogueCoreService(session).add_relationship(payload, actor_id=principal.user_id)
    await session.commit()
    return {"id": str(rel.id), "relationship_type": rel.relationship_type}


@internal_catalogue_router.post(
    "/packages", response_model=PackageOut, status_code=status.HTTP_201_CREATED
)
async def create_package(
    payload: PackageCreateRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("packages:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> PackageOut:
    pkg = await CatalogueCoreService(session).create_package(payload, actor_id=principal.user_id)
    await session.commit()
    await session.refresh(pkg)
    return PackageOut.model_validate(pkg)


@internal_catalogue_router.post(
    "/packages/{package_id}/components", status_code=status.HTTP_201_CREATED
)
async def add_package_component(
    package_id: UUID,
    payload: PackageComponentAddRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("packages:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    comp = await CatalogueCoreService(session).add_package_component(
        package_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return {"id": str(comp.id), "component_type": comp.component_type}


@internal_catalogue_router.post("/packages/{package_id}/transition", response_model=PackageOut)
async def transition_package(
    package_id: UUID,
    target_status: Annotated[str, Query()],
    payload: LifecycleActionRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("packages:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> PackageOut:
    pkg = await CatalogueCoreService(session).transition_package(
        package_id, target_status=target_status, payload=payload, actor_id=principal.user_id
    )
    await session.commit()
    await session.refresh(pkg)
    return PackageOut.model_validate(pkg)


@internal_catalogue_router.post("/packages/{package_id}/new-version", response_model=PackageOut)
async def new_package_version(
    package_id: UUID,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("packages:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> PackageOut:
    pkg = await CatalogueCoreService(session).create_new_package_version(
        package_id, actor_id=principal.user_id
    )
    await session.commit()
    await session.refresh(pkg)
    return PackageOut.model_validate(pkg)


@internal_catalogue_router.post("/packages/{package_id}/sync-entitlements/{tenant_id}")
async def sync_package_entitlements(
    package_id: UUID,
    tenant_id: UUID,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("tenants:entitlements:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    res = await Module7TenantEntitlementAdapter(session).sync_package_features_to_entitlements(
        tenant_id=tenant_id, package_id=package_id
    )
    await session.commit()
    return res


@internal_catalogue_router.post(
    "/features", response_model=FeatureOut, status_code=status.HTTP_201_CREATED
)
async def create_feature(
    payload: FeatureCreateRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("features:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> FeatureOut:
    feat = await CatalogueCoreService(session).create_feature(payload, actor_id=principal.user_id)
    await session.commit()
    await session.refresh(feat)
    return FeatureOut.model_validate(feat)


@internal_catalogue_router.post(
    "/offerings/{offering_type}/{offering_id}/features", status_code=status.HTTP_201_CREATED
)
async def assign_offering_feature(
    offering_type: str,
    offering_id: UUID,
    company_id: Annotated[UUID, Query()],
    payload: OfferingFeatureAssignRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("features:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    link = await CatalogueCoreService(session).assign_feature_to_offering(
        company_id=company_id,
        offering_type=offering_type,
        offering_id=offering_id,
        data=payload,
    )
    await session.commit()
    return {"id": str(link.id), "feature_id": str(link.feature_id)}


# ======================================================================
# Pricing Models, Price Books, Discounts, Add-ons, Rules & Quote Resolution
# ======================================================================
@internal_catalogue_router.post(
    "/pricing-models", response_model=PricingModelOut, status_code=status.HTTP_201_CREATED
)
async def create_pricing_model(
    payload: PricingModelCreateRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("pricing:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> PricingModelOut:
    pm = await CataloguePricingService(session).create_pricing_model(
        payload, actor_id=principal.user_id
    )
    await session.commit()
    return PricingModelOut.model_validate(pm)


@internal_catalogue_router.post(
    "/pricing-models/{pricing_model_id}/approve", response_model=PricingModelOut
)
async def approve_pricing_model(
    pricing_model_id: UUID,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("pricing:approve"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> PricingModelOut:
    pm = await CataloguePricingService(session).approve_pricing_model(
        pricing_model_id, actor_id=principal.user_id
    )
    await session.commit()
    return PricingModelOut.model_validate(pm)


@internal_catalogue_router.post(
    "/price-books", response_model=PriceBookOut, status_code=status.HTTP_201_CREATED
)
async def create_price_book(
    payload: PriceBookCreateRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("pricebooks:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> PriceBookOut:
    pb = await CataloguePricingService(session).create_price_book(
        payload, actor_id=principal.user_id
    )
    await session.commit()
    return PriceBookOut.model_validate(pb)


@internal_catalogue_router.post(
    "/price-books/{price_book_id}/items",
    response_model=PriceBookItemOut,
    status_code=status.HTTP_201_CREATED,
)
async def add_price_book_item(
    price_book_id: UUID,
    payload: PriceBookItemCreateRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("pricebooks:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> PriceBookItemOut:
    item = await CataloguePricingService(session).add_price_book_item(
        price_book_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return PriceBookItemOut.model_validate(item)


@internal_catalogue_router.post("/price-books/{price_book_id}/approve", response_model=PriceBookOut)
async def approve_price_book(
    price_book_id: UUID,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("pricing:approve"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> PriceBookOut:
    pb = await CataloguePricingService(session).approve_price_book(
        price_book_id, actor_id=principal.user_id
    )
    await session.commit()
    return PriceBookOut.model_validate(pb)


@internal_catalogue_router.post("/price-books/{price_book_id}/publish", response_model=PriceBookOut)
async def publish_price_book(
    price_book_id: UUID,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("pricebooks:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> PriceBookOut:
    pb = await CataloguePricingService(session).publish_price_book(
        price_book_id, actor_id=principal.user_id
    )
    await session.commit()
    return PriceBookOut.model_validate(pb)


@internal_catalogue_router.post(
    "/price-books/{price_book_id}/new-version", response_model=PriceBookOut
)
async def new_price_book_version(
    price_book_id: UUID,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("pricebooks:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> PriceBookOut:
    pb = await CataloguePricingService(session).create_new_price_book_version(
        price_book_id, actor_id=principal.user_id
    )
    await session.commit()
    return PriceBookOut.model_validate(pb)


@internal_catalogue_router.post("/discounts", status_code=status.HTTP_201_CREATED)
async def create_discount(
    payload: DiscountCreateRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("discounts:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    disc = await CataloguePricingService(session).create_discount(
        payload, actor_id=principal.user_id
    )
    await session.commit()
    return {"id": str(disc.id), "code": disc.code, "status": disc.status}


@internal_catalogue_router.post("/discounts/{discount_id}/approve")
async def approve_discount(
    discount_id: UUID,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("pricing:approve"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    disc = await CataloguePricingService(session).approve_discount(
        discount_id, actor_id=principal.user_id
    )
    await session.commit()
    return {"id": str(disc.id), "status": disc.status}


@internal_catalogue_router.post("/addons", status_code=status.HTTP_201_CREATED)
async def create_addon(
    payload: AddonCreateRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("features:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    addon = await CataloguePricingService(session).create_addon(payload, actor_id=principal.user_id)
    await session.commit()
    return {"id": str(addon.id), "addon_code": addon.addon_code}


@internal_catalogue_router.post("/rules", status_code=status.HTTP_201_CREATED)
async def create_rule(
    payload: RuleCreateRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("pricing:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    rule = await CataloguePricingService(session).create_rule(payload, actor_id=principal.user_id)
    await session.commit()
    return {"id": str(rule.id), "rule_code": rule.rule_code}


@internal_catalogue_router.post("/rules/evaluate")
async def evaluate_rules(
    payload: RuleEvaluateRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("catalogue:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    return await CataloguePricingService(session).evaluate_rules(payload)


@internal_catalogue_router.post("/quote-resolve")
async def resolve_quote(
    payload: QuoteResolveRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("pricing:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    q = await CataloguePricingService(session).resolve_offering_quote(
        company_id=payload.company_id,
        offering_type=payload.offering_type,
        offering_id=payload.offering_id,
        quantity=payload.quantity,
        target_currency=payload.target_currency,
        client_id=payload.client_id,
        price_book_id=payload.price_book_id,
        discount_code=payload.discount_code,
        as_of=payload.as_of,
    )
    return {
        "offering_type": q.offering_type,
        "offering_id": str(q.offering_id),
        "offering_code": q.offering_code,
        "offering_name": q.offering_name,
        "version_number": q.version_number,
        "currency": q.currency,
        "unit_price": str(q.unit_price),
        "setup_fee": str(q.setup_fee),
        "quantity": q.quantity,
        "discount_amount": str(q.discount_amount),
        "net_total": str(q.net_total),
        "tax_classification_code": q.tax_classification_code,
        "accounting_code": q.accounting_code,
        "price_source": q.price_source,
    }


# ======================================================================
# Client Assignments, Overrides, Approvals, Docs, Import/Export & Analytics
# ======================================================================
@internal_catalogue_router.post("/client-assignments", status_code=status.HTTP_201_CREATED)
async def assign_client_catalogue(
    payload: ClientCatalogueAssignRequest,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("client_catalogue:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    row = await CataloguePricingService(session).assign_client_catalogue(
        payload, actor_id=principal.user_id
    )
    await session.commit()
    return {"id": str(row.id), "client_id": str(row.client_id)}


@internal_catalogue_router.post("/client-overrides", status_code=status.HTTP_201_CREATED)
async def create_client_override(
    payload: ClientOverrideCreateRequest,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("client_catalogue:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    row = await CataloguePricingService(session).create_client_override(
        payload, actor_id=principal.user_id
    )
    await session.commit()
    return {"id": str(row.id), "status": row.status}


@internal_catalogue_router.post("/client-overrides/{override_id}/approve")
async def approve_client_override(
    override_id: UUID,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("pricing:approve"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    row = await CataloguePricingService(session).approve_client_override(
        override_id, actor_id=principal.user_id
    )
    await session.commit()
    return {"id": str(row.id), "status": row.status}


@internal_catalogue_router.post("/approvals/{approval_id}/decide")
async def decide_approval(
    approval_id: UUID,
    payload: ApprovalDecisionRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("catalogue:approve"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    rec = await CatalogueCoreService(session).decide_approval(
        approval_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return {"id": str(rec.id), "status": rec.status}


@internal_catalogue_router.post("/documents", status_code=status.HTTP_201_CREATED)
async def register_document(
    payload: DocumentCreateRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("catalogue:update"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    doc, upload = await CataloguePricingService(session, settings).register_document(
        payload, actor_id=principal.user_id
    )
    await session.commit()
    return {
        "id": str(doc.id),
        "storage_key": doc.storage_key,
        "upload_url": upload.upload_url if upload else None,
    }


@internal_catalogue_router.get("/documents/{document_id}/download-url")
async def get_document_download(
    document_id: UUID,
    company_id: Annotated[UUID, Query()],
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("catalogue:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    dl = await CataloguePricingService(session, settings).get_document_download_url(
        document_id, company_id=company_id
    )
    return {
        "object_key": dl.object_key,
        "download_url": dl.download_url,
        "expires_in_seconds": dl.expires_in_seconds,
    }


@internal_catalogue_router.post("/import/csv", status_code=status.HTTP_201_CREATED)
async def import_csv(
    payload: CSVImportRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("catalogue:import"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    job = await CataloguePricingService(session).import_csv(payload, actor_id=principal.user_id)
    await session.commit()
    return {
        "job_id": str(job.id),
        "dry_run": job.dry_run,
        "total_rows": job.total_rows,
        "valid_rows": job.valid_rows,
        "error_rows": job.error_rows,
        "errors": job.errors_json,
    }


@internal_catalogue_router.get("/export/products.csv", response_class=PlainTextResponse)
async def export_products_csv(
    company_id: Annotated[UUID, Query()],
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("catalogue:export"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> PlainTextResponse:
    include_cost = await _has_cost_permission(session, principal)
    csv_text = await CataloguePricingService(session).export_products_csv(
        company_id=company_id, include_internal_cost=include_cost
    )
    return PlainTextResponse(content=csv_text, media_type="text/csv")


@internal_catalogue_router.get("/analytics/summary")
async def analytics_summary(
    company_id: Annotated[UUID, Query()],
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("catalogue:analytics:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    return await CataloguePricingService(session).get_analytics_summary(company_id=company_id)


# ======================================================================
# Tenant-Scoped Published Catalogue & Overrides (RLS Enforced)
# ======================================================================
@tenant_catalogue_router.get("/published", response_model=list[CatalogueOut])
async def list_tenant_published_catalogues(
    principal: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("tenant:catalogue:read", scope="tenant")),
    ],
    scoped: Annotated[tuple[AuthenticatedPrincipal, UUID], Depends(require_tenant_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> list[CatalogueOut]:
    _, tenant_id = scoped
    assigned_ids = (
        (
            await session.execute(
                select(ClientCatalogueAssignment.catalogue_id).where(
                    ClientCatalogueAssignment.tenant_id == tenant_id,
                    ClientCatalogueAssignment.is_active.is_(True),
                )
            )
        )
        .scalars()
        .all()
    )
    stmt = select(Catalogue).where(
        Catalogue.status == "published",
        Catalogue.deleted_at.is_(None),
        (Catalogue.visibility == "public_published") | (Catalogue.id.in_(assigned_ids)),
    )
    rows = (await session.execute(stmt)).scalars().all()
    return [CatalogueOut.model_validate(r) for r in rows]


@tenant_catalogue_router.get("/overrides")
async def list_tenant_commercial_overrides(
    principal: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("tenant:catalogue:read", scope="tenant")),
    ],
    scoped: Annotated[tuple[AuthenticatedPrincipal, UUID], Depends(require_tenant_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> list[dict[str, Any]]:
    _, _tenant_id = scoped
    rows = (await session.execute(select(ClientCommercialOverride))).scalars().all()
    return [
        {
            "id": str(r.id),
            "offering_type": r.offering_type,
            "offering_id": str(r.offering_id),
            "is_available": r.is_available,
            "negotiated_price": str(r.negotiated_price) if r.negotiated_price is not None else None,
            "currency": r.currency,
            "discount_percent": str(r.discount_percent) if r.discount_percent is not None else None,
            "status": r.status,
        }
        for r in rows
    ]
