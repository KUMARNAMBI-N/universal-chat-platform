from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import AuthenticatedPrincipal, get_active_principal
from app.core.config import Settings, get_settings
from app.core.exceptions import AppError, NotFoundError
from app.infrastructure.database import get_db_session
from app.infrastructure.rate_limit import (
    RedisRateLimiter,
    build_auth_buckets,
    build_auth_rate_limiter,
    extract_client_ip,
)
from app.modules.identity.models import User
from app.modules.identity.schemas import (
    AuthTokenResponse,
    ForgotPasswordRequest,
    ForgotPasswordResponse,
    LoginRequest,
    LogoutRequest,
    MeResponse,
    RefreshRequest,
    ResetPasswordRequest,
    SessionResponse,
    UserProfileResponse,
    VerifyEmailRequest,
)
from app.modules.identity.service import AuthService, RBACService
from app.shared.schemas import APIResponse, ResponseMeta

router = APIRouter(prefix="/auth", tags=["Authentication"])


def get_auth_rate_limiter(
    settings: Annotated[Settings, Depends(get_settings)],
) -> RedisRateLimiter:
    return build_auth_rate_limiter(settings)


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
