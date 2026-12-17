"""Protected internal and tenant APIs for Email/SMS delivery status, retry, and provider config."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    AuthenticatedPrincipal,
    get_tenant_scoped_session,
    require_permissions,
)
from app.core.config import Settings, get_settings
from app.infrastructure.database import get_db_session
from app.modules.notifications.outbox_service import OutboxDeliveryService
from app.modules.notifications.schemas import (
    DeliveryAttemptResponse,
    DeliveryStatsResponse,
    NotificationProviderCreateRequest,
    NotificationProviderResponse,
    OutboxDeliveryResponse,
    ProviderHealthCheckResponse,
)
from app.shared.schemas import (
    APIResponse,
    PaginatedResponse,
    ResponseMeta,
    make_pagination_meta,
)

internal_delivery_router = APIRouter(
    prefix="/security/deliveries", tags=["Internal Delivery & Notifications"]
)
tenant_delivery_router = APIRouter(
    prefix="/security/deliveries", tags=["Tenant Delivery & Notifications"]
)


def _meta(request: Request) -> ResponseMeta:
    return ResponseMeta(request_id=getattr(request.state, "request_id", None))


# ==================================================================
# INTERNAL DELIVERY ADMIN (/api/v1/internal/security/deliveries/*)
# ==================================================================


@internal_delivery_router.get("", response_model=PaginatedResponse[OutboxDeliveryResponse])
async def list_internal_deliveries(
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("security:deliveries:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    channel: str | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
) -> PaginatedResponse[OutboxDeliveryResponse]:
    items, total = await OutboxDeliveryService(session, settings).list_deliveries(
        tenant_id=None, status_filter=status_filter, channel=channel, page=page, page_size=page_size
    )
    return PaginatedResponse(
        data=[OutboxDeliveryResponse.model_validate(i) for i in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


@internal_delivery_router.get("/stats", response_model=APIResponse[DeliveryStatsResponse])
async def get_internal_delivery_stats(
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("security:deliveries:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[DeliveryStatsResponse]:
    stats = await OutboxDeliveryService(session, settings).get_stats(tenant_id=None)
    return APIResponse(data=stats, meta=_meta(request))


@internal_delivery_router.get(
    "/providers", response_model=APIResponse[list[NotificationProviderResponse]]
)
async def list_internal_notification_providers(
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("security:deliveries:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[list[NotificationProviderResponse]]:
    rows = await OutboxDeliveryService(session, settings).list_providers(tenant_id=None)
    return APIResponse(
        data=[NotificationProviderResponse.model_validate(r) for r in rows], meta=_meta(request)
    )


@internal_delivery_router.post(
    "/providers",
    response_model=APIResponse[NotificationProviderResponse],
    status_code=status.HTTP_201_CREATED,
)
async def configure_internal_notification_provider(
    payload: NotificationProviderCreateRequest,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("security:deliveries:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[NotificationProviderResponse]:
    row = await OutboxDeliveryService(session, settings).configure_provider(payload, tenant_id=None)
    await session.commit()
    return APIResponse(data=NotificationProviderResponse.model_validate(row), meta=_meta(request))


@internal_delivery_router.get(
    "/providers/health", response_model=APIResponse[list[ProviderHealthCheckResponse]]
)
async def check_internal_providers_health(
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("security:deliveries:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[list[ProviderHealthCheckResponse]]:
    checks = await OutboxDeliveryService(session, settings).check_providers_health(tenant_id=None)
    return APIResponse(data=checks, meta=_meta(request))


@internal_delivery_router.post("/process-due", response_model=APIResponse[dict[str, int]])
async def trigger_internal_outbox_processing(
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("security:deliveries:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[dict[str, int]]:
    stats = await OutboxDeliveryService(session, settings).process_due_events(
        worker_id="api-manual"
    )
    await session.commit()
    return APIResponse(data=stats, meta=_meta(request))


@internal_delivery_router.get(
    "/{outbox_event_id}/attempts", response_model=APIResponse[list[DeliveryAttemptResponse]]
)
async def list_internal_delivery_attempts(
    outbox_event_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("security:deliveries:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[list[DeliveryAttemptResponse]]:
    rows = await OutboxDeliveryService(session, settings).list_attempts(
        outbox_event_id=outbox_event_id, tenant_id=None
    )
    return APIResponse(
        data=[DeliveryAttemptResponse.model_validate(r) for r in rows], meta=_meta(request)
    )


@internal_delivery_router.post(
    "/{outbox_event_id}/retry", response_model=APIResponse[OutboxDeliveryResponse]
)
async def retry_internal_delivery(
    outbox_event_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("security:deliveries:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[OutboxDeliveryResponse]:
    row = await OutboxDeliveryService(session, settings).retry_delivery(
        outbox_event_id=outbox_event_id, tenant_id=None
    )
    await session.commit()
    return APIResponse(data=OutboxDeliveryResponse.model_validate(row), meta=_meta(request))


# ==================================================================
# TENANT DELIVERY ADMIN (/api/v1/tenant/security/deliveries/*)
# ==================================================================


@tenant_delivery_router.get("", response_model=PaginatedResponse[OutboxDeliveryResponse])
async def list_tenant_deliveries(
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("tenant:deliveries:read", scope="tenant")),
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
    settings: Annotated[Settings, Depends(get_settings)],
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    channel: str | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
) -> PaginatedResponse[OutboxDeliveryResponse]:
    session, _, tenant_id = tenant_ctx
    items, total = await OutboxDeliveryService(session, settings).list_deliveries(
        tenant_id=tenant_id,
        status_filter=status_filter,
        channel=channel,
        page=page,
        page_size=page_size,
    )
    return PaginatedResponse(
        data=[OutboxDeliveryResponse.model_validate(i) for i in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


@tenant_delivery_router.get("/stats", response_model=APIResponse[DeliveryStatsResponse])
async def get_tenant_delivery_stats(
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("tenant:deliveries:read", scope="tenant")),
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[DeliveryStatsResponse]:
    session, _, tenant_id = tenant_ctx
    stats = await OutboxDeliveryService(session, settings).get_stats(tenant_id=tenant_id)
    return APIResponse(data=stats, meta=_meta(request))


@tenant_delivery_router.post(
    "/providers",
    response_model=APIResponse[NotificationProviderResponse],
    status_code=status.HTTP_201_CREATED,
)
async def configure_tenant_notification_provider(
    payload: NotificationProviderCreateRequest,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("tenant:deliveries:manage", scope="tenant")),
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[NotificationProviderResponse]:
    session, _, tenant_id = tenant_ctx
    row = await OutboxDeliveryService(session, settings).configure_provider(
        payload, tenant_id=tenant_id
    )
    await session.commit()
    return APIResponse(data=NotificationProviderResponse.model_validate(row), meta=_meta(request))


@tenant_delivery_router.post(
    "/{outbox_event_id}/retry", response_model=APIResponse[OutboxDeliveryResponse]
)
async def retry_tenant_delivery(
    outbox_event_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("tenant:deliveries:manage", scope="tenant")),
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[OutboxDeliveryResponse]:
    session, _, tenant_id = tenant_ctx
    row = await OutboxDeliveryService(session, settings).retry_delivery(
        outbox_event_id=outbox_event_id, tenant_id=tenant_id
    )
    await session.commit()
    return APIResponse(data=OutboxDeliveryResponse.model_validate(row), meta=_meta(request))
