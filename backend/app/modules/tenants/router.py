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
from app.modules.tenants.schemas import (
    TenantCreateRequest,
    TenantDomainCreateRequest,
    TenantDomainResponse,
    TenantInvitationCreateRequest,
    TenantInvitationResponse,
    TenantMemberAddRequest,
    TenantMemberResponse,
    TenantModuleResponse,
    TenantModuleUpdateRequest,
    TenantResponse,
    TenantUpdateRequest,
)
from app.modules.tenants.service import TenantService
from app.shared.schemas import (
    APIResponse,
    PaginatedResponse,
    ResponseMeta,
    make_pagination_meta,
)

internal_router = APIRouter(prefix="/tenants", tags=["Internal Tenant Management"])
tenant_runtime_router = APIRouter(prefix="/me", tags=["Tenant Runtime"])


def _meta(request: Request) -> ResponseMeta:
    return ResponseMeta(request_id=getattr(request.state, "request_id", None))


@internal_router.get("", response_model=PaginatedResponse[TenantResponse])
async def list_tenants(
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("tenants:tenant:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    q: str | None = None,
) -> PaginatedResponse[TenantResponse]:
    items, total = await TenantService(session).list_tenants(
        page=page, page_size=page_size, status_filter=status_filter, q=q
    )
    return PaginatedResponse(
        data=[TenantResponse.model_validate(t) for t in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


@internal_router.post(
    "",
    response_model=APIResponse[TenantResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_tenant(
    payload: TenantCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("tenants:tenant:create"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[TenantResponse]:
    tenant = await TenantService(session).create_tenant(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=TenantResponse.model_validate(tenant), meta=_meta(request))


@internal_router.get("/{tenant_id}", response_model=APIResponse[TenantResponse])
async def get_tenant(
    tenant_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("tenants:tenant:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[TenantResponse]:
    tenant = await TenantService(session).get_tenant(tenant_id)
    return APIResponse(data=TenantResponse.model_validate(tenant), meta=_meta(request))


@internal_router.patch("/{tenant_id}", response_model=APIResponse[TenantResponse])
async def update_tenant(
    tenant_id: UUID,
    payload: TenantUpdateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("tenants:tenant:update"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[TenantResponse]:
    tenant = await TenantService(session).update_tenant(
        tenant_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=TenantResponse.model_validate(tenant), meta=_meta(request))


@internal_router.post("/{tenant_id}/activate", response_model=APIResponse[TenantResponse])
async def activate_tenant(
    tenant_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("tenants:tenant:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[TenantResponse]:
    tenant = await TenantService(session).set_tenant_status(
        tenant_id, status_value="active", actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=TenantResponse.model_validate(tenant), meta=_meta(request))


@internal_router.post("/{tenant_id}/suspend", response_model=APIResponse[TenantResponse])
async def suspend_tenant(
    tenant_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("tenants:tenant:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[TenantResponse]:
    tenant = await TenantService(session).set_tenant_status(
        tenant_id, status_value="suspended", actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=TenantResponse.model_validate(tenant), meta=_meta(request))


@internal_router.delete("/{tenant_id}", status_code=status.HTTP_204_NO_CONTENT)
async def deactivate_tenant(
    tenant_id: UUID,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("tenants:tenant:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> None:
    await TenantService(session).deactivate_tenant(tenant_id, actor_id=principal.user_id)
    await session.commit()


@internal_router.get("/{tenant_id}/domains", response_model=APIResponse[list[TenantDomainResponse]])
async def list_tenant_domains(
    tenant_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("tenants:tenant:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[list[TenantDomainResponse]]:
    domains = await TenantService(session).list_domains(tenant_id)
    return APIResponse(
        data=[TenantDomainResponse.model_validate(d) for d in domains],
        meta=_meta(request),
    )


@internal_router.post(
    "/{tenant_id}/domains",
    response_model=APIResponse[TenantDomainResponse],
    status_code=status.HTTP_201_CREATED,
)
async def add_tenant_domain(
    tenant_id: UUID,
    payload: TenantDomainCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("tenants:domain:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[TenantDomainResponse]:
    domain = await TenantService(session).add_domain(tenant_id, payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=TenantDomainResponse.model_validate(domain), meta=_meta(request))


@internal_router.delete("/{tenant_id}/domains/{domain_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_tenant_domain(
    tenant_id: UUID,
    domain_id: UUID,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("tenants:domain:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> None:
    await TenantService(session).delete_domain(tenant_id, domain_id, actor_id=principal.user_id)
    await session.commit()


@internal_router.get("/{tenant_id}/modules", response_model=APIResponse[list[TenantModuleResponse]])
async def list_tenant_modules(
    tenant_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("tenants:tenant:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[list[TenantModuleResponse]]:
    items = await TenantService(session).list_tenant_modules(tenant_id)
    return APIResponse(data=items, meta=_meta(request))


@internal_router.put(
    "/{tenant_id}/modules/{module_code}", response_model=APIResponse[TenantModuleResponse]
)
async def update_tenant_module(
    tenant_id: UUID,
    module_code: str,
    payload: TenantModuleUpdateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("tenants:module:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[TenantModuleResponse]:
    result = await TenantService(session).set_tenant_module(
        tenant_id, module_code, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=result, meta=_meta(request))


@internal_router.get("/{tenant_id}/members", response_model=APIResponse[list[TenantMemberResponse]])
async def list_tenant_members(
    tenant_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("tenants:member:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[list[TenantMemberResponse]]:
    members = await TenantService(session).list_members(tenant_id)
    return APIResponse(data=members, meta=_meta(request))


@internal_router.post(
    "/{tenant_id}/members",
    response_model=APIResponse[TenantMemberResponse],
    status_code=status.HTTP_201_CREATED,
)
async def add_tenant_member(
    tenant_id: UUID,
    payload: TenantMemberAddRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("tenants:member:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[TenantMemberResponse]:
    member = await TenantService(session).add_member(tenant_id, payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=member, meta=_meta(request))


@internal_router.delete("/{tenant_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_tenant_member(
    tenant_id: UUID,
    user_id: UUID,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("tenants:member:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> None:
    await TenantService(session).remove_member(tenant_id, user_id, actor_id=principal.user_id)
    await session.commit()


@internal_router.get(
    "/{tenant_id}/invitations", response_model=APIResponse[list[TenantInvitationResponse]]
)
async def list_tenant_invitations(
    tenant_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("tenants:member:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[list[TenantInvitationResponse]]:
    invitations = await TenantService(session).list_invitations(tenant_id)
    items = [
        TenantInvitationResponse(
            id=inv.id,
            tenant_id=inv.tenant_id,
            email=inv.email,
            role_id=inv.role_id,
            status=inv.status,
            expires_at=inv.expires_at,
            created_at=inv.created_at,
        )
        for inv in invitations
    ]
    return APIResponse(data=items, meta=_meta(request))


@internal_router.post(
    "/{tenant_id}/invitations",
    response_model=APIResponse[TenantInvitationResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_tenant_invitation(
    tenant_id: UUID,
    payload: TenantInvitationCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("tenants:member:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[TenantInvitationResponse]:
    invitation, raw_token = await TenantService(session).create_invitation(
        tenant_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(
        data=TenantInvitationResponse(
            id=invitation.id,
            tenant_id=invitation.tenant_id,
            email=invitation.email,
            role_id=invitation.role_id,
            status=invitation.status,
            expires_at=invitation.expires_at,
            created_at=invitation.created_at,
            debug_invite_token=raw_token if settings.app_env in ("development", "test") else None,
        ),
        meta=_meta(request),
    )


# --- Tenant Runtime Endpoints (strictly RLS-scoped to caller's verified tenant) ---


@tenant_runtime_router.get("/domains", response_model=APIResponse[list[TenantDomainResponse]])
async def get_my_tenant_domains(
    request: Request,
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
) -> APIResponse[list[TenantDomainResponse]]:
    session, _, tenant_id = tenant_ctx
    domains = await TenantService(session).list_domains(tenant_id)
    return APIResponse(
        data=[TenantDomainResponse.model_validate(d) for d in domains],
        meta=_meta(request),
    )


@tenant_runtime_router.get("/members", response_model=APIResponse[list[TenantMemberResponse]])
async def get_my_tenant_members(
    request: Request,
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
) -> APIResponse[list[TenantMemberResponse]]:
    session, _, tenant_id = tenant_ctx
    members = await TenantService(session).list_members(tenant_id)
    return APIResponse(data=members, meta=_meta(request))
