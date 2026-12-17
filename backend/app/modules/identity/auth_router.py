from typing import Annotated
from urllib.parse import parse_qs
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    AuthenticatedAPIKeyPrincipal,
    AuthenticatedPrincipal,
    authenticate_api_key,
    get_active_principal,
)
from app.core.config import Settings, get_settings
from app.core.exceptions import AppError, NotFoundError
from app.infrastructure.database import get_db_session
from app.infrastructure.rate_limit import (
    RedisRateLimiter,
    build_auth_buckets,
    build_auth_rate_limiter,
    extract_client_ip,
)
from app.modules.identity.iam_service import ExternalIdentityService, MFAService
from app.modules.identity.models import User
from app.modules.identity.schemas import (
    APIKeyWhoAmIResponse,
    AuthTokenResponse,
    ChangePasswordRequest,
    ExternalIdentityLinkRequest,
    ExternalIdentityResponse,
    ForgotPasswordRequest,
    ForgotPasswordResponse,
    LoginRequest,
    LogoutRequest,
    MeResponse,
    MFAChallengeVerifyRequest,
    MFADisableRequest,
    MFAEnrollRequest,
    MFAEnrollResponse,
    MFAMethodResponse,
    MFARecoveryCodesResponse,
    MFAVerifySetupRequest,
    MFAVerifySetupResponse,
    OIDCCallbackRequest,
    PasswordlessRequest,
    PasswordlessRequestResponse,
    PasswordlessVerifyRequest,
    RefreshRequest,
    ResendVerificationRequest,
    ResendVerificationResponse,
    ResetPasswordRequest,
    SessionResponse,
    SSOAuthorizeResponse,
    SSODiscoveryRequest,
    SSODiscoveryResponse,
    UserProfileResponse,
    VerifyEmailRequest,
)
from app.modules.identity.service import AuthService, RBACService
from app.modules.identity.sso_oidc import OIDCService
from app.modules.identity.sso_saml import SAMLService
from app.modules.identity.sso_unified import UnifiedSSOService
from app.shared.schemas import APIResponse, ResponseMeta

router = APIRouter(prefix="/auth", tags=["Authentication"])


def get_auth_rate_limiter(
    settings: Annotated[Settings, Depends(get_settings)],
) -> RedisRateLimiter:
    return build_auth_rate_limiter(settings)


def get_oidc_service(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> OIDCService:
    return OIDCService(session, settings)


def get_saml_service(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> SAMLService:
    return SAMLService(session, settings)


def _client_ip(request: Request, settings: Settings) -> str:
    return extract_client_ip(request, settings.trusted_proxy_cidrs)


def _meta(request: Request) -> ResponseMeta:
    return ResponseMeta(request_id=getattr(request.state, "request_id", None))


@router.post("/login", response_model=APIResponse[AuthTokenResponse])
async def login(
    payload: LoginRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    rate_limiter: Annotated[RedisRateLimiter, Depends(get_auth_rate_limiter)],
) -> APIResponse[AuthTokenResponse]:
    client_ip = _client_ip(request, settings)
    if settings.auth_rate_limit_enabled:
        await rate_limiter.enforce(
            build_auth_buckets(
                action="login",
                client_ip=client_ip,
                identifier=payload.email,
                settings=settings,
            )
        )

    service = AuthService(session, settings)
    try:
        result = await service.login(
            email=payload.email,
            password=payload.password,
            tenant_id=payload.tenant_id,
            device_name=payload.device_name,
            user_agent=request.headers.get("User-Agent"),
            ip_address=client_ip,
        )
        await session.commit()
    except AppError:
        await session.commit()  # Persist security state (failed counter, lockout, audit)
        raise
    except Exception:
        await session.rollback()
        raise
    return APIResponse(data=result, meta=_meta(request))


@router.post("/refresh", response_model=APIResponse[AuthTokenResponse])
async def refresh_token(
    payload: RefreshRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[AuthTokenResponse]:
    service = AuthService(session, settings)
    try:
        result = await service.refresh(
            refresh_token=payload.refresh_token,
            user_agent=request.headers.get("User-Agent"),
            ip_address=_client_ip(request, settings),
        )
        await session.commit()
    except AppError:
        await session.commit()  # Persist intentional family revocation on reuse detection
        raise
    except Exception:
        await session.rollback()
        raise
    return APIResponse(data=result, meta=_meta(request))


@router.post("/logout", response_model=APIResponse[dict[str, str]])
async def logout(
    payload: LogoutRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_active_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[dict[str, str]]:
    service = AuthService(session, settings)
    await service.logout(
        user_id=principal.user_id,
        refresh_token=payload.refresh_token,
        session_id=principal.session_id,
        revoke_all=payload.revoke_all,
        ip_address=_client_ip(request, settings),
    )
    await session.commit()
    return APIResponse(data={"status": "logged_out"}, meta=_meta(request))


@router.post("/forgot-password", response_model=APIResponse[ForgotPasswordResponse])
async def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    rate_limiter: Annotated[RedisRateLimiter, Depends(get_auth_rate_limiter)],
) -> APIResponse[ForgotPasswordResponse]:
    client_ip = _client_ip(request, settings)
    if settings.auth_rate_limit_enabled:
        await rate_limiter.enforce(
            build_auth_buckets(
                action="forgot_password",
                client_ip=client_ip,
                identifier=payload.email,
                settings=settings,
            )
        )

    service = AuthService(session, settings)
    raw_token = await service.forgot_password(
        email=payload.email,
        ip_address=client_ip,
    )
    await session.commit()
    debug_token = raw_token if settings.app_env in ("development", "test") else None
    return APIResponse(
        data=ForgotPasswordResponse(
            message=(
                "If an active account matches that email, "
                "password reset instructions have been issued."
            ),
            debug_reset_token=debug_token,
        ),
        meta=_meta(request),
    )


@router.post("/reset-password", response_model=APIResponse[dict[str, str]])
async def reset_password(
    payload: ResetPasswordRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    rate_limiter: Annotated[RedisRateLimiter, Depends(get_auth_rate_limiter)],
) -> APIResponse[dict[str, str]]:
    client_ip = _client_ip(request, settings)
    if settings.auth_rate_limit_enabled:
        await rate_limiter.enforce(
            build_auth_buckets(
                action="reset_password",
                client_ip=client_ip,
                identifier=payload.token,
                settings=settings,
            )
        )

    service = AuthService(session, settings)
    await service.reset_password(
        token=payload.token,
        new_password=payload.new_password,
        ip_address=client_ip,
    )
    await session.commit()
    return APIResponse(data={"status": "password_reset"}, meta=_meta(request))


@router.post("/verify-email", response_model=APIResponse[dict[str, str]])
async def verify_email(
    payload: VerifyEmailRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[dict[str, str]]:
    service = AuthService(session, settings)
    await service.verify_email(token=payload.token)
    await session.commit()
    return APIResponse(data={"status": "email_verified"}, meta=_meta(request))


@router.get("/me", response_model=APIResponse[MeResponse])
async def get_me(
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_active_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[MeResponse]:
    user = await session.get(User, principal.user_id)
    if user is None:
        raise NotFoundError("User not found.")
    rbac = RBACService(session)
    roles, permissions = await rbac.get_user_roles_and_permissions(
        user_id=principal.user_id,
        scope=principal.scope,
        tenant_id=principal.tenant_id,
    )
    return APIResponse(
        data=MeResponse(
            user=UserProfileResponse.model_validate(user),
            scope=principal.scope,
            tenant_id=principal.tenant_id,
            roles=roles,
            permissions=permissions,
        ),
        meta=_meta(request),
    )


@router.get("/sessions", response_model=APIResponse[list[SessionResponse]])
async def list_sessions(
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_active_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[list[SessionResponse]]:
    service = AuthService(session, settings)
    rows = await service.list_active_sessions(user_id=principal.user_id)
    items = [
        SessionResponse(
            id=row.id,
            tenant_id=row.tenant_id,
            user_agent=row.user_agent,
            ip_address=row.ip_address,
            expires_at=row.expires_at,
            created_at=row.created_at,
            is_current=row.id == principal.session_id,
        )
        for row in rows
    ]
    return APIResponse(data=items, meta=_meta(request))


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_session(
    session_id: UUID,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_active_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    service = AuthService(session, settings)
    await service.logout(
        user_id=principal.user_id,
        session_id=session_id,
        ip_address=_client_ip(request, settings),
    )
    await session.commit()


@router.post("/change-password", response_model=APIResponse[dict[str, str]])
async def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_active_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[dict[str, str]]:
    service = AuthService(session, settings)
    await service.change_password(
        user_id=principal.user_id,
        current_password=payload.current_password,
        new_password=payload.new_password,
        current_session_id=principal.session_id,
        tenant_id=principal.tenant_id,
        ip_address=_client_ip(request, settings),
    )
    await session.commit()
    return APIResponse(data={"status": "password_changed"}, meta=_meta(request))


@router.post("/resend-verification", response_model=APIResponse[ResendVerificationResponse])
async def resend_verification(
    payload: ResendVerificationRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    rate_limiter: Annotated[RedisRateLimiter, Depends(get_auth_rate_limiter)],
) -> APIResponse[ResendVerificationResponse]:
    client_ip = _client_ip(request, settings)
    if settings.auth_rate_limit_enabled:
        await rate_limiter.enforce(
            build_auth_buckets(
                action="verify_resend",
                client_ip=client_ip,
                identifier=payload.email,
                settings=settings,
            )
        )
    raw_token = await AuthService(session, settings).resend_verification(
        email=payload.email, ip_address=client_ip
    )
    await session.commit()
    debug_token = raw_token if settings.app_env in ("development", "test") else None
    return APIResponse(
        data=ResendVerificationResponse(
            message=(
                "If an unverified active account matches that email, "
                "a verification link has been issued."
            ),
            debug_verification_token=debug_token,
        ),
        meta=_meta(request),
    )


@router.post("/passwordless/request", response_model=APIResponse[PasswordlessRequestResponse])
async def request_passwordless(
    payload: PasswordlessRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    rate_limiter: Annotated[RedisRateLimiter, Depends(get_auth_rate_limiter)],
) -> APIResponse[PasswordlessRequestResponse]:
    client_ip = _client_ip(request, settings)
    if settings.auth_rate_limit_enabled:
        await rate_limiter.enforce(
            build_auth_buckets(
                action="passwordless_request",
                client_ip=client_ip,
                identifier=payload.email,
                settings=settings,
            )
        )
    raw_token = await AuthService(session, settings).request_passwordless_login(
        email=payload.email, tenant_id=payload.tenant_id, ip_address=client_ip
    )
    await session.commit()
    debug_token = raw_token if settings.app_env in ("development", "test") else None
    return APIResponse(
        data=PasswordlessRequestResponse(
            message=(
                "If an active account matches that email, a single-use login link has been issued."
            ),
            debug_login_token=debug_token,
        ),
        meta=_meta(request),
    )


@router.post("/passwordless/verify", response_model=APIResponse[AuthTokenResponse])
async def verify_passwordless(
    payload: PasswordlessVerifyRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[AuthTokenResponse]:
    result = await AuthService(session, settings).verify_passwordless_login(
        token=payload.token,
        device_name=payload.device_name,
        user_agent=request.headers.get("User-Agent"),
        ip_address=_client_ip(request, settings),
    )
    await session.commit()
    return APIResponse(data=result, meta=_meta(request))


@router.post("/mfa/enroll", response_model=APIResponse[MFAEnrollResponse])
async def enroll_mfa(
    payload: MFAEnrollRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_active_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[MFAEnrollResponse]:
    res = await MFAService(session, settings).enroll_totp(
        user_id=principal.user_id, label=payload.label
    )
    await session.commit()
    return APIResponse(data=res, meta=_meta(request))


@router.post("/mfa/verify-setup", response_model=APIResponse[MFAVerifySetupResponse])
async def verify_mfa_setup(
    payload: MFAVerifySetupRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_active_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    rate_limiter: Annotated[RedisRateLimiter, Depends(get_auth_rate_limiter)],
) -> APIResponse[MFAVerifySetupResponse]:
    client_ip = _client_ip(request, settings)
    if settings.auth_rate_limit_enabled:
        await rate_limiter.enforce(
            build_auth_buckets(
                action="mfa_verify",
                client_ip=client_ip,
                identifier=str(principal.user_id),
                settings=settings,
            )
        )
    try:
        res = await MFAService(session, settings).verify_and_activate_totp(
            user_id=principal.user_id,
            method_id=payload.method_id,
            code=payload.code,
            ip_address=client_ip,
        )
        await session.commit()
    except AppError:
        await session.commit()
        raise
    return APIResponse(data=res, meta=_meta(request))


@router.post("/mfa/challenge", response_model=APIResponse[AuthTokenResponse])
async def verify_mfa_challenge(
    payload: MFAChallengeVerifyRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    rate_limiter: Annotated[RedisRateLimiter, Depends(get_auth_rate_limiter)],
) -> APIResponse[AuthTokenResponse]:
    client_ip = _client_ip(request, settings)
    if settings.auth_rate_limit_enabled:
        await rate_limiter.enforce(
            build_auth_buckets(
                action="mfa_verify",
                client_ip=client_ip,
                identifier=payload.mfa_challenge_token[:32],
                settings=settings,
            )
        )
    try:
        res = await AuthService(session, settings).complete_mfa_login(
            mfa_challenge_token=payload.mfa_challenge_token,
            code=payload.code,
            device_name=payload.device_name,
            user_agent=request.headers.get("User-Agent"),
            ip_address=client_ip,
        )
        await session.commit()
    except AppError:
        await session.commit()
        raise
    return APIResponse(data=res, meta=_meta(request))


@router.get("/mfa/methods", response_model=APIResponse[list[MFAMethodResponse]])
async def list_mfa_methods(
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_active_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[list[MFAMethodResponse]]:
    rows = await MFAService(session, settings).list_methods(user_id=principal.user_id)
    return APIResponse(
        data=[MFAMethodResponse.model_validate(m) for m in rows], meta=_meta(request)
    )


@router.post("/mfa/disable", response_model=APIResponse[dict[str, str]])
async def disable_mfa(
    payload: MFADisableRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_active_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[dict[str, str]]:
    await MFAService(session, settings).disable_mfa(
        user_id=principal.user_id,
        password=payload.password,
        code=payload.code,
        ip_address=_client_ip(request, settings),
    )
    await session.commit()
    return APIResponse(data={"status": "mfa_disabled"}, meta=_meta(request))


@router.post("/mfa/recovery-codes/regenerate", response_model=APIResponse[MFARecoveryCodesResponse])
async def regenerate_recovery_codes(
    payload: MFADisableRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_active_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[MFARecoveryCodesResponse]:
    codes = await MFAService(session, settings).regenerate_recovery_codes(
        user_id=principal.user_id, password=payload.password, code=payload.code
    )
    await session.commit()
    return APIResponse(data=MFARecoveryCodesResponse(recovery_codes=codes), meta=_meta(request))


@router.get("/external-identities", response_model=APIResponse[list[ExternalIdentityResponse]])
async def list_external_identities(
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_active_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[list[ExternalIdentityResponse]]:
    links = await ExternalIdentityService(session, settings).list_user_links(
        user_id=principal.user_id
    )
    return APIResponse(
        data=[ExternalIdentityResponse.model_validate(row) for row in links], meta=_meta(request)
    )


@router.post(
    "/external-identities/link",
    response_model=APIResponse[ExternalIdentityResponse],
    status_code=status.HTTP_201_CREATED,
)
async def link_external_identity(
    payload: ExternalIdentityLinkRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_active_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[ExternalIdentityResponse]:
    link = await ExternalIdentityService(session, settings).link_identity(
        payload, user_id=principal.user_id, tenant_id=principal.tenant_id
    )
    await session.commit()
    return APIResponse(data=ExternalIdentityResponse.model_validate(link), meta=_meta(request))


@router.delete(
    "/external-identities/{link_id}", response_model=APIResponse[ExternalIdentityResponse]
)
async def unlink_external_identity(
    link_id: UUID,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_active_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[ExternalIdentityResponse]:
    link = await ExternalIdentityService(session, settings).unlink_identity(
        link_id, user_id=principal.user_id, tenant_id=principal.tenant_id
    )
    await session.commit()
    return APIResponse(data=ExternalIdentityResponse.model_validate(link), meta=_meta(request))


@router.get("/api-key/whoami", response_model=APIResponse[APIKeyWhoAmIResponse])
async def api_key_whoami(
    request: Request,
    api_principal: Annotated[AuthenticatedAPIKeyPrincipal, Depends(authenticate_api_key)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[APIKeyWhoAmIResponse]:
    await session.commit()  # Persist last_used_at
    return APIResponse(
        data=APIKeyWhoAmIResponse(
            service_account_id=api_principal.service_account_id,
            api_key_id=api_principal.api_key_id,
            scope=api_principal.scope,
            tenant_id=api_principal.tenant_id,
            permissions=list(api_principal.permissions),
        ),
        meta=_meta(request),
    )


# ------------------------------------------------------------------
# Enterprise SSO (Discovery, OIDC & SAML 2.0)
# ------------------------------------------------------------------


@router.post("/sso/discover", response_model=APIResponse[SSODiscoveryResponse])
async def discover_sso_provider(
    payload: SSODiscoveryRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[SSODiscoveryResponse]:
    await session.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
    provider, _ = await UnifiedSSOService(session, settings).discover_provider_by_email(
        payload.email
    )
    if provider is None:
        return APIResponse(
            data=SSODiscoveryResponse(sso_required=False),
            meta=_meta(request),
        )
    return APIResponse(
        data=SSODiscoveryResponse(
            sso_required=True,
            provider_id=provider.id,
            protocol=provider.protocol,
            provider_name=provider.name,
            sso_enforced=provider.sso_enforced,
        ),
        meta=_meta(request),
    )


@router.get("/sso/oidc/{provider_id}/authorize", response_model=APIResponse[SSOAuthorizeResponse])
async def initiate_oidc_sso(
    provider_id: UUID,
    redirect_uri: Annotated[str, Query(min_length=8, max_length=500)],
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    oidc: Annotated[OIDCService, Depends(get_oidc_service)],
) -> APIResponse[SSOAuthorizeResponse]:
    result = await oidc.initiate_authorization(
        provider_id,
        redirect_uri=redirect_uri,
        ip_address=_client_ip(request, settings),
    )
    await session.commit()
    return APIResponse(data=SSOAuthorizeResponse(**result), meta=_meta(request))


@router.post("/sso/oidc/callback", response_model=APIResponse[AuthTokenResponse])
async def oidc_sso_callback(
    payload: OIDCCallbackRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    oidc: Annotated[OIDCService, Depends(get_oidc_service)],
) -> APIResponse[AuthTokenResponse]:
    token_response = await oidc.handle_callback(
        state=payload.state,
        code=payload.code,
        redirect_uri=payload.redirect_uri,
        ip_address=_client_ip(request, settings),
        user_agent=request.headers.get("user-agent"),
    )
    await session.commit()
    return APIResponse(data=token_response, meta=_meta(request))


@router.get("/sso/saml/{provider_id}/metadata")
async def get_saml_sp_metadata(
    provider_id: UUID,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    saml: Annotated[SAMLService, Depends(get_saml_service)],
) -> Response:
    from app.modules.identity.models import ExternalIdentityProvider

    await session.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
    provider = await session.get(ExternalIdentityProvider, provider_id)
    if provider is None or provider.protocol != "saml":
        raise NotFoundError("SAML provider not found.")
    base_url = str(request.base_url).rstrip("/")
    xml = await saml.generate_sp_metadata(provider, base_url=base_url)
    return Response(content=xml, media_type="application/samlmetadata+xml")


@router.get("/sso/saml/{provider_id}/authorize", response_model=APIResponse[SSOAuthorizeResponse])
async def initiate_saml_sso(
    provider_id: UUID,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    saml: Annotated[SAMLService, Depends(get_saml_service)],
    relay_state: str | None = None,
) -> APIResponse[SSOAuthorizeResponse]:
    base_url = str(request.base_url).rstrip("/")
    result = await saml.initiate_sso(
        provider_id,
        base_url=base_url,
        relay_state=relay_state,
        ip_address=_client_ip(request, settings),
    )
    await session.commit()
    return APIResponse(data=SSOAuthorizeResponse(**result), meta=_meta(request))


async def _extract_saml_post_fields(request: Request) -> tuple[str | None, str | None, str | None]:
    content_type = (request.headers.get("content-type") or "").lower()
    if "application/json" in content_type:
        body_json = await request.json()
        return (
            body_json.get("SAMLResponse") or body_json.get("saml_response"),
            body_json.get("RelayState") or body_json.get("relay_state"),
            body_json.get("SAMLRequest") or body_json.get("saml_request"),
        )
    raw = (await request.body()).decode("utf-8", errors="replace")
    parsed = parse_qs(raw, keep_blank_values=False)
    saml_resp = parsed.get("SAMLResponse", [""])[0] or None
    relay = parsed.get("RelayState", [""])[0] or None
    saml_req = parsed.get("SAMLRequest", [""])[0] or None
    return saml_resp, relay, saml_req


@router.post("/sso/saml/acs/{provider_id}", response_model=APIResponse[AuthTokenResponse])
async def saml_assertion_consumer_service(
    provider_id: UUID,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    saml: Annotated[SAMLService, Depends(get_saml_service)],
) -> APIResponse[AuthTokenResponse]:
    saml_response_b64, relay_state, _ = await _extract_saml_post_fields(request)
    if not saml_response_b64:
        raise AppError("INVALID_REQUEST", "SAMLResponse payload is required.")
    base_url = str(request.base_url).rstrip("/")
    expected_acs_url = f"{base_url}/api/v1/auth/sso/saml/acs/{provider_id}"
    token_response = await saml.process_acs_response(
        provider_id=provider_id,
        saml_response_b64=saml_response_b64,
        expected_acs_url=expected_acs_url,
        relay_state=relay_state,
        base_url=base_url,
        ip_address=_client_ip(request, settings),
        user_agent=request.headers.get("user-agent"),
    )
    await session.commit()
    return APIResponse(data=token_response, meta=_meta(request))


@router.post("/sso/saml/{provider_id}/slo", response_model=APIResponse[dict[str, int]])
async def saml_single_logout_service(
    provider_id: UUID,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    saml: Annotated[SAMLService, Depends(get_saml_service)],
) -> APIResponse[dict[str, int]]:
    _, _, saml_logout_req = await _extract_saml_post_fields(request)
    revoked = await saml.process_slo(
        provider_id=provider_id,
        saml_logout_request_b64=saml_logout_req,
        ip_address=_client_ip(request, settings),
    )
    await session.commit()
    return APIResponse(data={"revoked_sessions": revoked}, meta=_meta(request))
