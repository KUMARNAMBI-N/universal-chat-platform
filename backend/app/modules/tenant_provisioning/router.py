"""Module 6 Client Onboarding & Tenant Provisioning Routers."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    AuthenticatedPrincipal,
    get_tenant_scoped_session,
    require_permissions,
)
from app.core.config import Settings, get_settings
from app.infrastructure.database import get_db_session
from app.modules.tenant_provisioning.models import (
    TenantProvisioningRequest,
    TenantProvisioningStep,
)
from app.modules.tenant_provisioning.runtime_service import TenantRuntimeService
from app.modules.tenant_provisioning.schemas import (
    BillingSubscriptionWebhookRequest,
    ProvisioningRequestCreate,
    ProvisioningRequestResponse,
    ProvisioningStepResponse,
    TenantConfigurationUpsertRequest,
    TenantDeletionCreateRequest,
    TenantDeletionResponse,
    TenantDomainRegisterRequest,
    TenantEntitlementUpdateRequest,
    TenantLifecycleTransitionRequest,
    TenantQuotaUpdateRequest,
    TenantStorageUploadRequest,
)
from app.modules.tenant_provisioning.service import TenantProvisioningService
from app.modules.tenants.schemas import TenantDomainResponse, TenantResponse
from app.shared.schemas import APIResponse, ResponseMeta

internal_provisioning_router = APIRouter(
    prefix="/provisioning", tags=["Internal Platform — Tenant Provisioning"]
)
tenant_provisioning_router = APIRouter(
    prefix="/provisioning", tags=["Tenant Runtime — Config, Domains & Storage"]
)
billing_webhook_router = APIRouter(
    prefix="/webhooks/billing", tags=["Webhooks — Billing Subscriptions"]
)


def _meta(request: Request) -> ResponseMeta:
    return ResponseMeta(request_id=getattr(request.state, "request_id", None))


# --- Internal Provisioning & Lifecycle Endpoints ---


@internal_provisioning_router.post(
    "/requests",
    response_model=APIResponse[ProvisioningRequestResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_provisioning_request(
    payload: ProvisioningRequestCreate,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("provisioning:create"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ProvisioningRequestResponse]:
    req = await TenantProvisioningService(session).create_provisioning_request(
        payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ProvisioningRequestResponse.model_validate(req), meta=_meta(request))


@internal_provisioning_router.get(
    "/requests/{request_id}",
    response_model=APIResponse[dict[str, Any]],
)
async def get_provisioning_request(
    request_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("provisioning:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[dict[str, Any]]:
    req = await session.get(TenantProvisioningRequest, request_id)
    steps = (
        (
            await session.execute(
                select(TenantProvisioningStep)
                .where(TenantProvisioningStep.request_id == request_id)
                .order_by(TenantProvisioningStep.step_order.asc())
            )
        )
        .scalars()
        .all()
    )
    return APIResponse(
        data={
            "request": ProvisioningRequestResponse.model_validate(req) if req else None,
            "steps": [ProvisioningStepResponse.model_validate(s) for s in steps],
        },
        meta=_meta(request),
    )


@internal_provisioning_router.post(
    "/requests/{request_id}/approve",
    response_model=APIResponse[ProvisioningRequestResponse],
)
async def approve_provisioning_request(
    request_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("provisioning:approve"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ProvisioningRequestResponse]:
    req = await TenantProvisioningService(session).approve_request(
        request_id, actor_id=principal.user_id
    )
    await session.commit()
    await session.refresh(req)
    return APIResponse(data=ProvisioningRequestResponse.model_validate(req), meta=_meta(request))


@internal_provisioning_router.post(
    "/requests/{request_id}/execute",
    response_model=APIResponse[ProvisioningRequestResponse],
)
async def execute_provisioning_request(
    request_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("provisioning:execute"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    simulate_fail_step: Annotated[str | None, Query()] = None,
) -> APIResponse[ProvisioningRequestResponse]:
    req = await TenantProvisioningService(session).execute_provisioning(
        request_id, actor_id=principal.user_id, simulate_fail_step=simulate_fail_step
    )
    await session.commit()
    await session.refresh(req)
    return APIResponse(data=ProvisioningRequestResponse.model_validate(req), meta=_meta(request))


@internal_provisioning_router.post(
    "/requests/{request_id}/rollback",
    response_model=APIResponse[ProvisioningRequestResponse],
)
async def rollback_provisioning_request(
    request_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("provisioning:recover"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    reason: Annotated[str, Query()] = "Provisioning rollback requested",
) -> APIResponse[ProvisioningRequestResponse]:
    req = await TenantProvisioningService(session).rollback_failed_provisioning(
        request_id, reason=reason, actor_id=principal.user_id
    )
    await session.commit()
    await session.refresh(req)
    return APIResponse(data=ProvisioningRequestResponse.model_validate(req), meta=_meta(request))


@internal_provisioning_router.post(
    "/tenants/{tenant_id}/lifecycle",
    response_model=APIResponse[TenantResponse],
)
async def transition_tenant_lifecycle(
    tenant_id: UUID,
    payload: TenantLifecycleTransitionRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("tenants:lifecycle:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[TenantResponse]:
    tenant = await TenantProvisioningService(session).transition_tenant_lifecycle(
        tenant_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    await session.refresh(tenant)
    return APIResponse(data=TenantResponse.model_validate(tenant), meta=_meta(request))


@internal_provisioning_router.post(
    "/tenants/{tenant_id}/domains/verify",
    response_model=APIResponse[TenantDomainResponse],
    status_code=status.HTTP_201_CREATED,
)
async def register_and_verify_tenant_domain(
    tenant_id: UUID,
    payload: TenantDomainRegisterRequest,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("tenants:domain:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[TenantDomainResponse]:
    dom = await TenantProvisioningService(session).register_and_verify_domain(tenant_id, payload)
    await session.commit()
    return APIResponse(data=TenantDomainResponse.model_validate(dom), meta=_meta(request))


@internal_provisioning_router.put(
    "/tenants/{tenant_id}/entitlements",
    response_model=APIResponse[dict[str, Any]],
)
async def update_tenant_entitlements(
    tenant_id: UUID,
    payload: TenantEntitlementUpdateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("tenants:entitlements:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[dict[str, Any]]:
    ent = await TenantProvisioningService(session).update_entitlements(
        tenant_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(
        data={
            "tenant_id": str(ent.tenant_id),
            "package_code": ent.package_code,
            "verified_by_billing": ent.verified_by_billing,
            "entitled_modules": ent.entitled_modules_json,
        },
        meta=_meta(request),
    )


@internal_provisioning_router.put(
    "/tenants/{tenant_id}/quotas",
    response_model=APIResponse[dict[str, Any]],
)
async def update_tenant_quotas(
    tenant_id: UUID,
    payload: TenantQuotaUpdateRequest,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("tenants:resources:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[dict[str, Any]]:
    alloc = await TenantProvisioningService(session).update_quotas(tenant_id, payload)
    await session.commit()
    return APIResponse(
        data={
            "tenant_id": str(alloc.tenant_id),
            "storage_quota_mb": alloc.storage_quota_mb,
            "api_rate_limit_per_min": alloc.api_rate_limit_per_min,
            "max_users": alloc.max_users,
        },
        meta=_meta(request),
    )


@internal_provisioning_router.post(
    "/tenants/{tenant_id}/deletion-requests",
    response_model=APIResponse[TenantDeletionResponse],
    status_code=status.HTTP_201_CREATED,
)
async def request_tenant_deletion(
    tenant_id: UUID,
    payload: TenantDeletionCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("tenants:deletion:request"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[TenantDeletionResponse]:
    del_req = await TenantProvisioningService(session).request_deletion(
        tenant_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=TenantDeletionResponse.model_validate(del_req), meta=_meta(request))


@internal_provisioning_router.post(
    "/deletion-requests/{deletion_id}/approve-execute",
    response_model=APIResponse[TenantDeletionResponse],
)
async def approve_execute_tenant_deletion(
    deletion_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("tenants:deletion:approve"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    force_immediate: Annotated[bool, Query()] = False,
) -> APIResponse[TenantDeletionResponse]:
    del_req = await TenantProvisioningService(session).approve_and_execute_deletion(
        deletion_id, actor_id=principal.user_id, force_immediate=force_immediate
    )
    await session.commit()
    await session.refresh(del_req)
    return APIResponse(data=TenantDeletionResponse.model_validate(del_req), meta=_meta(request))


@internal_provisioning_router.get("/monitoring", response_model=APIResponse[dict[str, Any]])
async def get_provisioning_monitoring(
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("provisioning:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[dict[str, Any]]:
    data = await TenantProvisioningService(session).get_monitoring_summary()
    return APIResponse(data=data, meta=_meta(request))


# --- Tenant Runtime Endpoints (Strictly RLS-scoped via get_tenant_scoped_session) ---


@tenant_provisioning_router.get("/config", response_model=APIResponse[dict[str, Any]])
async def get_my_tenant_config(
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("tenant:config:read", scope="tenant")),
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
) -> APIResponse[dict[str, Any]]:
    session, _, tenant_id = tenant_ctx
    cfg = await TenantRuntimeService(session).get_latest_configuration(tenant_id)
    return APIResponse(
        data={
            "version_number": cfg.version_number,
            "general_settings": cfg.general_settings,
            "branding_json": cfg.branding_json,
            "regional_json": cfg.regional_json,
        },
        meta=_meta(request),
    )


@tenant_provisioning_router.post(
    "/config",
    response_model=APIResponse[dict[str, Any]],
    status_code=status.HTTP_201_CREATED,
)
async def create_my_tenant_config_version(
    payload: TenantConfigurationUpsertRequest,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("tenant:config:update", scope="tenant")),
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
) -> APIResponse[dict[str, Any]]:
    session, principal, tenant_id = tenant_ctx
    cfg = await TenantRuntimeService(session).create_configuration_version(
        tenant_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data={"version_number": cfg.version_number}, meta=_meta(request))


@tenant_provisioning_router.post(
    "/storage/upload",
    response_model=APIResponse[dict[str, Any]],
    status_code=status.HTTP_201_CREATED,
)
async def create_my_tenant_storage_upload(
    payload: TenantStorageUploadRequest,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("tenant:storage:write", scope="tenant")),
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[dict[str, Any]]:
    session, principal, tenant_id = tenant_ctx
    res = await TenantRuntimeService(session, settings=settings).create_storage_upload(
        tenant_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    obj = res["object"]
    return APIResponse(
        data={
            "object_id": str(obj.id),
            "object_key": obj.object_key,
            "upload_url": res["upload_url"],
        },
        meta=_meta(request),
    )


@tenant_provisioning_router.get(
    "/storage/{object_id}/download", response_model=APIResponse[dict[str, Any]]
)
async def get_my_tenant_storage_download(
    object_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("tenant:storage:read", scope="tenant")),
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[dict[str, Any]]:
    session, _, tenant_id = tenant_ctx
    res = await TenantRuntimeService(session, settings=settings).get_storage_download(
        tenant_id, object_id
    )
    return APIResponse(
        data={"object_key": res["object"].object_key, "download_url": res["download_url"]},
        meta=_meta(request),
    )


# --- Billing Subscription Webhook ---


@billing_webhook_router.post("/subscription-events", response_model=APIResponse[dict[str, Any]])
async def receive_billing_subscription_event(
    payload: BillingSubscriptionWebhookRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[dict[str, Any]]:
    res = await TenantRuntimeService(session).handle_billing_webhook(payload)
    await session.commit()
    return APIResponse(data=res, meta=_meta(request))
