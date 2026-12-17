"""Module 2 IAM & Security routers for Internal ERP and Tenant planes."""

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
from app.modules.identity.iam_service import (
    AccountAdminService,
    ExternalIdentityService,
    MFAService,
    SecurityPolicyService,
    ServiceAccountService,
)
from app.modules.identity.schemas import (
    AccountActionReasonRequest,
    APIKeyCreatedResponse,
    APIKeyCreateRequest,
    APIKeyResponse,
    AssignRoleRequest,
    CreateRoleRequest,
    ExternalIdPCreateRequest,
    ExternalIdPResponse,
    ExternalIdPUpdateRequest,
    RoleResponse,
    SAMLCertificateCreateRequest,
    SAMLMetadataImportRequest,
    SecurityEventResponse,
    SecurityPolicyResponse,
    SecurityPolicyUpdateRequest,
    ServiceAccountCreateRequest,
    ServiceAccountResponse,
    SessionResponse,
    SSODomainMappingCreateRequest,
    SSODomainMappingResponse,
    SSOHealthResponse,
    SSORoleMappingCreateRequest,
    SSORoleMappingResponse,
    UpdateRoleRequest,
    UpdateUserRequest,
    UserProfileResponse,
)
from app.modules.identity.service import RBACService
from app.modules.identity.sso_oidc import OIDCService
from app.modules.identity.sso_saml import SAMLService
from app.modules.identity.sso_unified import UnifiedSSOService
from app.shared.schemas import (
    APIResponse,
    PaginatedResponse,
    ResponseMeta,
    make_pagination_meta,
)

internal_identity_router = APIRouter(prefix="/identity", tags=["Internal Identity & Access"])
internal_security_router = APIRouter(prefix="/security", tags=["Internal Security & API Keys"])
tenant_identity_router = APIRouter(prefix="/identity", tags=["Tenant Identity & RBAC"])
tenant_security_router = APIRouter(prefix="/security", tags=["Tenant Security & API Keys"])


def _meta(request: Request) -> ResponseMeta:
    return ResponseMeta(request_id=getattr(request.state, "request_id", None))


# ==================================================================
# INTERNAL IDENTITY (/api/v1/internal/identity/*)
# ==================================================================


@internal_identity_router.get("/users", response_model=PaginatedResponse[UserProfileResponse])
async def list_users_paginated(
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("identity:user:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
    account_type: str | None = None,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    q: str | None = None,
) -> PaginatedResponse[UserProfileResponse]:
    items, total = await AccountAdminService(session).list_users_paginated(
        page=page, page_size=page_size, account_type=account_type, status_filter=status_filter, q=q
    )
    return PaginatedResponse(
        data=[UserProfileResponse.model_validate(u) for u in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


@internal_identity_router.get("/users/{user_id}", response_model=APIResponse[UserProfileResponse])
async def get_user_detail(
    user_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("identity:user:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[UserProfileResponse]:
    user = await AccountAdminService(session).get_user(user_id)
    return APIResponse(data=UserProfileResponse.model_validate(user), meta=_meta(request))


@internal_identity_router.patch("/users/{user_id}", response_model=APIResponse[UserProfileResponse])
async def update_user_profile(
    user_id: UUID,
    payload: UpdateUserRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("identity:user:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[UserProfileResponse]:
    user = await AccountAdminService(session).update_user_profile(
        user_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=UserProfileResponse.model_validate(user), meta=_meta(request))


@internal_identity_router.post(
    "/users/{user_id}/deactivate", response_model=APIResponse[UserProfileResponse]
)
async def deactivate_user(
    user_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("identity:user:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    payload: AccountActionReasonRequest | None = None,
) -> APIResponse[UserProfileResponse]:
    user = await AccountAdminService(session).deactivate_user(
        user_id, actor_id=principal.user_id, reason=payload.reason if payload else None
    )
    await session.commit()
    return APIResponse(data=UserProfileResponse.model_validate(user), meta=_meta(request))


@internal_identity_router.post(
    "/users/{user_id}/reactivate", response_model=APIResponse[UserProfileResponse]
)
async def reactivate_user(
    user_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("identity:user:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[UserProfileResponse]:
    user = await RBACService(session).set_user_status(
        user_id=user_id, active=True, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=UserProfileResponse.model_validate(user), meta=_meta(request))


@internal_identity_router.post(
    "/users/{user_id}/archive", response_model=APIResponse[UserProfileResponse]
)
async def archive_user(
    user_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("identity:user:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    payload: AccountActionReasonRequest | None = None,
) -> APIResponse[UserProfileResponse]:
    user = await AccountAdminService(session).archive_user(
        user_id, actor_id=principal.user_id, reason=payload.reason if payload else None
    )
    await session.commit()
    return APIResponse(data=UserProfileResponse.model_validate(user), meta=_meta(request))


@internal_identity_router.get(
    "/users/{user_id}/sessions", response_model=APIResponse[list[SessionResponse]]
)
async def admin_list_user_sessions(
    user_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("identity:session:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[list[SessionResponse]]:
    rows = await AccountAdminService(session).list_user_sessions(user_id)
    return APIResponse(data=[SessionResponse.model_validate(r) for r in rows], meta=_meta(request))


@internal_identity_router.delete(
    "/users/{user_id}/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def admin_revoke_user_session(
    user_id: UUID,
    session_id: UUID,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("identity:session:revoke"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> None:
    await AccountAdminService(session).admin_revoke_session(
        user_id=user_id, session_id=session_id, actor_id=principal.user_id
    )
    await session.commit()


@internal_identity_router.post(
    "/users/{user_id}/mfa/reset", response_model=APIResponse[dict[str, str]]
)
async def admin_reset_user_mfa(
    user_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("identity:mfa:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    payload: AccountActionReasonRequest | None = None,
) -> APIResponse[dict[str, str]]:
    await MFAService(session, settings).admin_reset_mfa(
        target_user_id=user_id,
        actor_id=principal.user_id,
        reason=payload.reason if payload else None,
    )
    await session.commit()
    return APIResponse(data={"status": "mfa_reset"}, meta=_meta(request))


@internal_identity_router.get("/providers", response_model=APIResponse[list[ExternalIdPResponse]])
async def list_internal_providers(
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("identity:idp:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[list[ExternalIdPResponse]]:
    rows = await ExternalIdentityService(session, settings).list_providers(tenant_id=None)
    return APIResponse(
        data=[ExternalIdPResponse.model_validate(r) for r in rows], meta=_meta(request)
    )


@internal_identity_router.post(
    "/providers",
    response_model=APIResponse[ExternalIdPResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_internal_provider(
    payload: ExternalIdPCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("identity:idp:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[ExternalIdPResponse]:
    row = await ExternalIdentityService(session, settings).create_provider(
        payload, tenant_id=None, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ExternalIdPResponse.model_validate(row), meta=_meta(request))


@internal_identity_router.patch(
    "/providers/{provider_id}", response_model=APIResponse[ExternalIdPResponse]
)
async def update_internal_provider(
    provider_id: UUID,
    payload: ExternalIdPUpdateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("identity:idp:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[ExternalIdPResponse]:
    row = await ExternalIdentityService(session, settings).update_provider(
        provider_id, payload, tenant_id=None, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ExternalIdPResponse.model_validate(row), meta=_meta(request))


@internal_identity_router.post(
    "/providers/{provider_id}/disable", response_model=APIResponse[ExternalIdPResponse]
)
async def disable_internal_provider(
    provider_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("identity:idp:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[ExternalIdPResponse]:
    row = await ExternalIdentityService(session, settings).set_provider_active(
        provider_id, active=False, tenant_id=None, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ExternalIdPResponse.model_validate(row), meta=_meta(request))


@internal_identity_router.post(
    "/providers/{provider_id}/enable", response_model=APIResponse[ExternalIdPResponse]
)
async def enable_internal_provider(
    provider_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("identity:idp:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[ExternalIdPResponse]:
    row = await ExternalIdentityService(session, settings).set_provider_active(
        provider_id, active=True, tenant_id=None, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ExternalIdPResponse.model_validate(row), meta=_meta(request))


@internal_identity_router.post(
    "/providers/{provider_id}/saml/import-metadata",
    response_model=APIResponse[ExternalIdPResponse],
)
async def import_internal_saml_metadata(
    provider_id: UUID,
    payload: SAMLMetadataImportRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("identity:idp:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[ExternalIdPResponse]:
    row = await SAMLService(session, settings).import_idp_metadata(
        provider_id=provider_id,
        tenant_id=None,
        actor_id=principal.user_id,
        metadata_xml=payload.metadata_xml,
        metadata_url=payload.metadata_url,
    )
    await session.commit()
    return APIResponse(data=ExternalIdPResponse.model_validate(row), meta=_meta(request))


@internal_identity_router.post(
    "/providers/{provider_id}/saml/certificates",
    response_model=APIResponse[ExternalIdPResponse],
)
async def add_internal_saml_certificate(
    provider_id: UUID,
    payload: SAMLCertificateCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("identity:idp:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[ExternalIdPResponse]:
    row = await SAMLService(session, settings).add_idp_certificate(
        provider_id=provider_id,
        tenant_id=None,
        actor_id=principal.user_id,
        certificate_pem=payload.certificate_pem,
        is_primary=payload.is_primary,
    )
    await session.commit()
    return APIResponse(data=ExternalIdPResponse.model_validate(row), meta=_meta(request))


@internal_identity_router.post(
    "/providers/{provider_id}/saml/rotate-sp-keypair",
    response_model=APIResponse[ExternalIdPResponse],
)
async def rotate_internal_saml_sp_keypair(
    provider_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("identity:idp:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[ExternalIdPResponse]:
    row = await SAMLService(session, settings).rotate_sp_keypair(
        provider_id=provider_id, tenant_id=None, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ExternalIdPResponse.model_validate(row), meta=_meta(request))


@internal_identity_router.get(
    "/providers/{provider_id}/domains",
    response_model=APIResponse[list[SSODomainMappingResponse]],
)
async def list_internal_sso_domains(
    provider_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("identity:idp:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[list[SSODomainMappingResponse]]:
    rows = await UnifiedSSOService(session, settings).list_domain_mappings(
        provider_id=provider_id, tenant_id=None
    )
    return APIResponse(
        data=[SSODomainMappingResponse.model_validate(r) for r in rows], meta=_meta(request)
    )


@internal_identity_router.post(
    "/providers/{provider_id}/domains",
    response_model=APIResponse[SSODomainMappingResponse],
    status_code=status.HTTP_201_CREATED,
)
async def add_internal_sso_domain(
    provider_id: UUID,
    payload: SSODomainMappingCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("identity:idp:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[SSODomainMappingResponse]:
    row = await UnifiedSSOService(session, settings).add_domain_mapping(
        provider_id=provider_id,
        domain=payload.domain,
        tenant_id=None,
        actor_id=principal.user_id,
        is_verified=payload.is_verified,
    )
    await session.commit()
    return APIResponse(data=SSODomainMappingResponse.model_validate(row), meta=_meta(request))


@internal_identity_router.get(
    "/providers/{provider_id}/role-mappings",
    response_model=APIResponse[list[SSORoleMappingResponse]],
)
async def list_internal_sso_role_mappings(
    provider_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("identity:idp:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[list[SSORoleMappingResponse]]:
    rows = await UnifiedSSOService(session, settings).list_role_mappings(
        provider_id=provider_id, tenant_id=None
    )
    return APIResponse(
        data=[SSORoleMappingResponse.model_validate(r) for r in rows], meta=_meta(request)
    )


@internal_identity_router.post(
    "/providers/{provider_id}/role-mappings",
    response_model=APIResponse[SSORoleMappingResponse],
    status_code=status.HTTP_201_CREATED,
)
async def add_internal_sso_role_mapping(
    provider_id: UUID,
    payload: SSORoleMappingCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("identity:idp:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[SSORoleMappingResponse]:
    row = await UnifiedSSOService(session, settings).add_role_mapping(
        provider_id=provider_id,
        tenant_id=None,
        external_attribute_name=payload.external_attribute_name,
        external_attribute_value=payload.external_attribute_value,
        role_id=payload.role_id,
        actor_id=principal.user_id,
    )
    await session.commit()
    return APIResponse(data=SSORoleMappingResponse.model_validate(row), meta=_meta(request))


@internal_identity_router.post(
    "/providers/{provider_id}/health-check", response_model=APIResponse[SSOHealthResponse]
)
async def check_internal_sso_provider_health(
    provider_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("identity:idp:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[SSOHealthResponse]:
    provider = await ExternalIdentityService(session, settings)._require_scoped_provider(
        provider_id, tenant_id=None
    )
    if provider.protocol == "oidc":
        health_status, last_error = await OIDCService(session, settings).check_health(provider)
    else:
        health_status, last_error = await SAMLService(session, settings).check_health(provider)
    await session.commit()
    return APIResponse(
        data=SSOHealthResponse(
            provider_id=provider.id,
            protocol=provider.protocol,
            health_status=health_status,
            last_error=last_error,
        ),
        meta=_meta(request),
    )


# ==================================================================
# INTERNAL SECURITY (/api/v1/internal/security/*)
# ==================================================================


@internal_security_router.get(
    "/service-accounts", response_model=APIResponse[list[ServiceAccountResponse]]
)
async def list_internal_service_accounts(
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("security:service_accounts:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[list[ServiceAccountResponse]]:
    rows = await ServiceAccountService(session).list_service_accounts(
        scope="internal", tenant_id=None
    )
    return APIResponse(
        data=[ServiceAccountResponse.model_validate(r) for r in rows], meta=_meta(request)
    )


@internal_security_router.post(
    "/service-accounts",
    response_model=APIResponse[ServiceAccountResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_internal_service_account(
    payload: ServiceAccountCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("security:service_accounts:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ServiceAccountResponse]:
    row = await ServiceAccountService(session).create_service_account(
        payload, scope="internal", tenant_id=None, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ServiceAccountResponse.model_validate(row), meta=_meta(request))


@internal_security_router.post(
    "/service-accounts/{sa_id}/revoke", response_model=APIResponse[ServiceAccountResponse]
)
async def revoke_internal_service_account(
    sa_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("security:service_accounts:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ServiceAccountResponse]:
    row = await ServiceAccountService(session).revoke_service_account(
        sa_id, scope="internal", tenant_id=None, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ServiceAccountResponse.model_validate(row), meta=_meta(request))


@internal_security_router.get(
    "/service-accounts/{sa_id}/api-keys", response_model=APIResponse[list[APIKeyResponse]]
)
async def list_internal_api_keys(
    sa_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("security:service_accounts:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[list[APIKeyResponse]]:
    rows = await ServiceAccountService(session).list_api_keys(
        sa_id, scope="internal", tenant_id=None
    )
    return APIResponse(data=[APIKeyResponse.model_validate(r) for r in rows], meta=_meta(request))


@internal_security_router.post(
    "/service-accounts/{sa_id}/api-keys",
    response_model=APIResponse[APIKeyCreatedResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_internal_api_key(
    sa_id: UUID,
    payload: APIKeyCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("security:service_accounts:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[APIKeyCreatedResponse]:
    created = await ServiceAccountService(session).create_api_key(
        sa_id, payload, scope="internal", tenant_id=None, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=created, meta=_meta(request))


@internal_security_router.post(
    "/api-keys/{key_id}/rotate", response_model=APIResponse[APIKeyCreatedResponse]
)
async def rotate_internal_api_key(
    key_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("security:service_accounts:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[APIKeyCreatedResponse]:
    rotated = await ServiceAccountService(session).rotate_api_key(
        key_id, scope="internal", tenant_id=None, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=rotated, meta=_meta(request))


@internal_security_router.post(
    "/api-keys/{key_id}/revoke", response_model=APIResponse[APIKeyResponse]
)
async def revoke_internal_api_key(
    key_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("security:service_accounts:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[APIKeyResponse]:
    revoked = await ServiceAccountService(session).revoke_api_key(
        key_id, scope="internal", tenant_id=None, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=APIKeyResponse.model_validate(revoked), meta=_meta(request))


@internal_security_router.get("/policies", response_model=APIResponse[SecurityPolicyResponse])
async def get_platform_security_policy(
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("security:policies:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[SecurityPolicyResponse]:
    policy = await SecurityPolicyService(session).get_effective_policy(tenant_id=None)
    return APIResponse(data=policy, meta=_meta(request))


@internal_security_router.put("/policies", response_model=APIResponse[SecurityPolicyResponse])
async def update_platform_security_policy(
    payload: SecurityPolicyUpdateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("security:policies:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[SecurityPolicyResponse]:
    row = await SecurityPolicyService(session).update_policy(
        payload, actor_id=principal.user_id, tenant_id=None
    )
    await session.commit()
    return APIResponse(data=SecurityPolicyResponse.model_validate(row), meta=_meta(request))


@internal_security_router.get("/events", response_model=PaginatedResponse[SecurityEventResponse])
async def list_internal_security_events(
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("security:events:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    tenant_id: UUID | None = None,
    event_type: str | None = None,
    severity: str | None = None,
    target_user_id: UUID | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
) -> PaginatedResponse[SecurityEventResponse]:
    items, total = await AccountAdminService(session).list_security_events(
        tenant_id=tenant_id,
        event_type=event_type,
        severity=severity,
        target_user_id=target_user_id,
        page=page,
        page_size=page_size,
    )
    return PaginatedResponse(
        data=[SecurityEventResponse.model_validate(e) for e in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


@internal_security_router.get("/monitoring/overview")
async def get_security_monitoring_overview(
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("security:events:read", "security:deliveries:read")),
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[dict[str, object]]:
    from app.modules.notifications.outbox_service import OutboxDeliveryService

    overview = await OutboxDeliveryService(session, settings).get_operational_overview()
    return APIResponse(data=overview.model_dump(), meta=_meta(request))


# ==================================================================
# TENANT IDENTITY (/api/v1/tenant/identity/*) — RLS-ISOLATED
# ==================================================================


@tenant_identity_router.get("/roles", response_model=APIResponse[list[RoleResponse]])
async def list_tenant_roles(
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("tenant:roles:read", scope="tenant"))
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
) -> APIResponse[list[RoleResponse]]:
    session, _, tenant_id = tenant_ctx
    roles = await RBACService(session).list_roles(scope="tenant", tenant_id=tenant_id)
    return APIResponse(data=roles, meta=_meta(request))


@tenant_identity_router.post(
    "/roles", response_model=APIResponse[RoleResponse], status_code=status.HTTP_201_CREATED
)
async def create_tenant_role(
    payload: CreateRoleRequest,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("tenant:roles:manage", scope="tenant"))
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
) -> APIResponse[RoleResponse]:
    session, principal, tenant_id = tenant_ctx
    # Never trust client-supplied scope or tenant_id; always bind to verified tenant
    scoped_payload = CreateRoleRequest(
        code=payload.code,
        name=payload.name,
        description=payload.description,
        scope="tenant",
        tenant_id=tenant_id,
        permission_codes=payload.permission_codes,
    )
    role = await RBACService(session).create_role(scoped_payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=role, meta=_meta(request))


@tenant_identity_router.patch("/roles/{role_id}", response_model=APIResponse[RoleResponse])
async def update_tenant_role(
    role_id: UUID,
    payload: UpdateRoleRequest,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("tenant:roles:manage", scope="tenant"))
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
) -> APIResponse[RoleResponse]:
    session, principal, tenant_id = tenant_ctx
    existing = await RBACService(session).get_role(role_id)
    if existing.scope != "tenant" or existing.tenant_id != tenant_id:
        from app.core.exceptions import NotFoundError

        raise NotFoundError("Role not found.")
    role = await RBACService(session).update_role(role_id, payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=role, meta=_meta(request))


@tenant_identity_router.post("/users/{user_id}/roles", response_model=APIResponse[dict[str, str]])
async def assign_tenant_role(
    user_id: UUID,
    payload: AssignRoleRequest,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("tenant:roles:manage", scope="tenant"))
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
) -> APIResponse[dict[str, str]]:
    session, principal, tenant_id = tenant_ctx
    await RBACService(session).assign_role(
        user_id=user_id, role_id=payload.role_id, tenant_id=tenant_id, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data={"status": "assigned"}, meta=_meta(request))


@tenant_identity_router.get("/providers", response_model=APIResponse[list[ExternalIdPResponse]])
async def list_tenant_providers(
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("tenant:security:read", scope="tenant"))
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[list[ExternalIdPResponse]]:
    session, _, tenant_id = tenant_ctx
    rows = await ExternalIdentityService(session, settings).list_providers(tenant_id=tenant_id)
    return APIResponse(
        data=[ExternalIdPResponse.model_validate(r) for r in rows], meta=_meta(request)
    )


@tenant_identity_router.post(
    "/providers",
    response_model=APIResponse[ExternalIdPResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_tenant_provider(
    payload: ExternalIdPCreateRequest,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("tenant:security:manage", scope="tenant")),
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[ExternalIdPResponse]:
    session, principal, tenant_id = tenant_ctx
    row = await ExternalIdentityService(session, settings).create_provider(
        payload, tenant_id=tenant_id, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ExternalIdPResponse.model_validate(row), meta=_meta(request))


@tenant_identity_router.patch(
    "/providers/{provider_id}", response_model=APIResponse[ExternalIdPResponse]
)
async def update_tenant_provider(
    provider_id: UUID,
    payload: ExternalIdPUpdateRequest,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("tenant:security:manage", scope="tenant")),
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[ExternalIdPResponse]:
    session, principal, tenant_id = tenant_ctx
    row = await ExternalIdentityService(session, settings).update_provider(
        provider_id, payload, tenant_id=tenant_id, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ExternalIdPResponse.model_validate(row), meta=_meta(request))


@tenant_identity_router.post(
    "/providers/{provider_id}/disable", response_model=APIResponse[ExternalIdPResponse]
)
async def disable_tenant_provider(
    provider_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("tenant:security:manage", scope="tenant")),
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[ExternalIdPResponse]:
    session, principal, tenant_id = tenant_ctx
    row = await ExternalIdentityService(session, settings).set_provider_active(
        provider_id, active=False, tenant_id=tenant_id, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ExternalIdPResponse.model_validate(row), meta=_meta(request))


@tenant_identity_router.post(
    "/providers/{provider_id}/enable", response_model=APIResponse[ExternalIdPResponse]
)
async def enable_tenant_provider(
    provider_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("tenant:security:manage", scope="tenant")),
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[ExternalIdPResponse]:
    session, principal, tenant_id = tenant_ctx
    row = await ExternalIdentityService(session, settings).set_provider_active(
        provider_id, active=True, tenant_id=tenant_id, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ExternalIdPResponse.model_validate(row), meta=_meta(request))


@tenant_identity_router.post(
    "/providers/{provider_id}/saml/import-metadata",
    response_model=APIResponse[ExternalIdPResponse],
)
async def import_tenant_saml_metadata(
    provider_id: UUID,
    payload: SAMLMetadataImportRequest,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("tenant:security:manage", scope="tenant")),
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[ExternalIdPResponse]:
    session, principal, tenant_id = tenant_ctx
    row = await SAMLService(session, settings).import_idp_metadata(
        provider_id=provider_id,
        tenant_id=tenant_id,
        actor_id=principal.user_id,
        metadata_xml=payload.metadata_xml,
        metadata_url=payload.metadata_url,
    )
    await session.commit()
    return APIResponse(data=ExternalIdPResponse.model_validate(row), meta=_meta(request))


@tenant_identity_router.post(
    "/providers/{provider_id}/saml/certificates",
    response_model=APIResponse[ExternalIdPResponse],
)
async def add_tenant_saml_certificate(
    provider_id: UUID,
    payload: SAMLCertificateCreateRequest,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("tenant:security:manage", scope="tenant")),
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[ExternalIdPResponse]:
    session, principal, tenant_id = tenant_ctx
    row = await SAMLService(session, settings).add_idp_certificate(
        provider_id=provider_id,
        tenant_id=tenant_id,
        actor_id=principal.user_id,
        certificate_pem=payload.certificate_pem,
        is_primary=payload.is_primary,
    )
    await session.commit()
    return APIResponse(data=ExternalIdPResponse.model_validate(row), meta=_meta(request))


@tenant_identity_router.post(
    "/providers/{provider_id}/saml/rotate-sp-keypair",
    response_model=APIResponse[ExternalIdPResponse],
)
async def rotate_tenant_saml_sp_keypair(
    provider_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("tenant:security:manage", scope="tenant")),
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[ExternalIdPResponse]:
    session, principal, tenant_id = tenant_ctx
    row = await SAMLService(session, settings).rotate_sp_keypair(
        provider_id=provider_id, tenant_id=tenant_id, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ExternalIdPResponse.model_validate(row), meta=_meta(request))


@tenant_identity_router.get(
    "/providers/{provider_id}/domains",
    response_model=APIResponse[list[SSODomainMappingResponse]],
)
async def list_tenant_sso_domains(
    provider_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("tenant:security:read", scope="tenant")),
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[list[SSODomainMappingResponse]]:
    session, _, tenant_id = tenant_ctx
    rows = await UnifiedSSOService(session, settings).list_domain_mappings(
        provider_id=provider_id, tenant_id=tenant_id
    )
    return APIResponse(
        data=[SSODomainMappingResponse.model_validate(r) for r in rows], meta=_meta(request)
    )


@tenant_identity_router.post(
    "/providers/{provider_id}/domains",
    response_model=APIResponse[SSODomainMappingResponse],
    status_code=status.HTTP_201_CREATED,
)
async def add_tenant_sso_domain(
    provider_id: UUID,
    payload: SSODomainMappingCreateRequest,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("tenant:security:manage", scope="tenant")),
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[SSODomainMappingResponse]:
    session, principal, tenant_id = tenant_ctx
    row = await UnifiedSSOService(session, settings).add_domain_mapping(
        provider_id=provider_id,
        domain=payload.domain,
        tenant_id=tenant_id,
        actor_id=principal.user_id,
        is_verified=payload.is_verified,
    )
    await session.commit()
    return APIResponse(data=SSODomainMappingResponse.model_validate(row), meta=_meta(request))


@tenant_identity_router.get(
    "/providers/{provider_id}/role-mappings",
    response_model=APIResponse[list[SSORoleMappingResponse]],
)
async def list_tenant_sso_role_mappings(
    provider_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("tenant:security:read", scope="tenant")),
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[list[SSORoleMappingResponse]]:
    session, _, tenant_id = tenant_ctx
    rows = await UnifiedSSOService(session, settings).list_role_mappings(
        provider_id=provider_id, tenant_id=tenant_id
    )
    return APIResponse(
        data=[SSORoleMappingResponse.model_validate(r) for r in rows], meta=_meta(request)
    )


@tenant_identity_router.post(
    "/providers/{provider_id}/role-mappings",
    response_model=APIResponse[SSORoleMappingResponse],
    status_code=status.HTTP_201_CREATED,
)
async def add_tenant_sso_role_mapping(
    provider_id: UUID,
    payload: SSORoleMappingCreateRequest,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("tenant:security:manage", scope="tenant")),
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[SSORoleMappingResponse]:
    session, principal, tenant_id = tenant_ctx
    row = await UnifiedSSOService(session, settings).add_role_mapping(
        provider_id=provider_id,
        tenant_id=tenant_id,
        external_attribute_name=payload.external_attribute_name,
        external_attribute_value=payload.external_attribute_value,
        role_id=payload.role_id,
        actor_id=principal.user_id,
    )
    await session.commit()
    return APIResponse(data=SSORoleMappingResponse.model_validate(row), meta=_meta(request))


@tenant_identity_router.post(
    "/providers/{provider_id}/health-check", response_model=APIResponse[SSOHealthResponse]
)
async def check_tenant_sso_provider_health(
    provider_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("tenant:security:read", scope="tenant")),
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[SSOHealthResponse]:
    session, _, tenant_id = tenant_ctx
    provider = await ExternalIdentityService(session, settings)._require_scoped_provider(
        provider_id, tenant_id=tenant_id
    )
    if provider.protocol == "oidc":
        health_status, last_error = await OIDCService(session, settings).check_health(provider)
    else:
        health_status, last_error = await SAMLService(session, settings).check_health(provider)
    await session.commit()
    return APIResponse(
        data=SSOHealthResponse(
            provider_id=provider.id,
            protocol=provider.protocol,
            health_status=health_status,
            last_error=last_error,
        ),
        meta=_meta(request),
    )


# ==================================================================
# TENANT SECURITY (/api/v1/tenant/security/*) — RLS-ISOLATED
# ==================================================================


@tenant_security_router.get(
    "/service-accounts", response_model=APIResponse[list[ServiceAccountResponse]]
)
async def list_tenant_service_accounts(
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("tenant:service_accounts:read", scope="tenant")),
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
) -> APIResponse[list[ServiceAccountResponse]]:
    session, _, tenant_id = tenant_ctx
    rows = await ServiceAccountService(session).list_service_accounts(
        scope="tenant", tenant_id=tenant_id
    )
    return APIResponse(
        data=[ServiceAccountResponse.model_validate(r) for r in rows], meta=_meta(request)
    )


@tenant_security_router.post(
    "/service-accounts",
    response_model=APIResponse[ServiceAccountResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_tenant_service_account(
    payload: ServiceAccountCreateRequest,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("tenant:service_accounts:manage", scope="tenant")),
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
) -> APIResponse[ServiceAccountResponse]:
    session, principal, tenant_id = tenant_ctx
    row = await ServiceAccountService(session).create_service_account(
        payload, scope="tenant", tenant_id=tenant_id, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ServiceAccountResponse.model_validate(row), meta=_meta(request))


@tenant_security_router.post(
    "/service-accounts/{sa_id}/api-keys",
    response_model=APIResponse[APIKeyCreatedResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_tenant_api_key(
    sa_id: UUID,
    payload: APIKeyCreateRequest,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("tenant:service_accounts:manage", scope="tenant")),
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
) -> APIResponse[APIKeyCreatedResponse]:
    session, principal, tenant_id = tenant_ctx
    created = await ServiceAccountService(session).create_api_key(
        sa_id, payload, scope="tenant", tenant_id=tenant_id, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=created, meta=_meta(request))


@tenant_security_router.post(
    "/api-keys/{key_id}/rotate", response_model=APIResponse[APIKeyCreatedResponse]
)
async def rotate_tenant_api_key(
    key_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("tenant:service_accounts:manage", scope="tenant")),
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
) -> APIResponse[APIKeyCreatedResponse]:
    session, principal, tenant_id = tenant_ctx
    rotated = await ServiceAccountService(session).rotate_api_key(
        key_id, scope="tenant", tenant_id=tenant_id, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=rotated, meta=_meta(request))


@tenant_security_router.post(
    "/api-keys/{key_id}/revoke", response_model=APIResponse[APIKeyResponse]
)
async def revoke_tenant_api_key(
    key_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("tenant:service_accounts:manage", scope="tenant")),
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
) -> APIResponse[APIKeyResponse]:
    session, principal, tenant_id = tenant_ctx
    revoked = await ServiceAccountService(session).revoke_api_key(
        key_id, scope="tenant", tenant_id=tenant_id, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=APIKeyResponse.model_validate(revoked), meta=_meta(request))


@tenant_security_router.get("/policies", response_model=APIResponse[SecurityPolicyResponse])
async def get_tenant_security_policy(
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("tenant:security:read", scope="tenant"))
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
) -> APIResponse[SecurityPolicyResponse]:
    session, _, tenant_id = tenant_ctx
    policy = await SecurityPolicyService(session).get_effective_policy(tenant_id=tenant_id)
    return APIResponse(data=policy, meta=_meta(request))


@tenant_security_router.put("/policies", response_model=APIResponse[SecurityPolicyResponse])
async def update_tenant_security_policy(
    payload: SecurityPolicyUpdateRequest,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("tenant:security:manage", scope="tenant")),
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
) -> APIResponse[SecurityPolicyResponse]:
    session, principal, tenant_id = tenant_ctx
    row = await SecurityPolicyService(session).update_policy(
        payload, actor_id=principal.user_id, tenant_id=tenant_id
    )
    await session.commit()
    return APIResponse(data=SecurityPolicyResponse.model_validate(row), meta=_meta(request))


@tenant_security_router.get("/events", response_model=PaginatedResponse[SecurityEventResponse])
async def list_tenant_security_events(
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("tenant:security:read", scope="tenant"))
    ],
    tenant_ctx: Annotated[
        tuple[AsyncSession, AuthenticatedPrincipal, UUID], Depends(get_tenant_scoped_session)
    ],
    event_type: str | None = None,
    severity: str | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
) -> PaginatedResponse[SecurityEventResponse]:
    session, _, tenant_id = tenant_ctx
    items, total = await AccountAdminService(session).list_security_events(
        tenant_id=tenant_id,
        event_type=event_type,
        severity=severity,
        page=page,
        page_size=page_size,
    )
    return PaginatedResponse(
        data=[SecurityEventResponse.model_validate(e) for e in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )
