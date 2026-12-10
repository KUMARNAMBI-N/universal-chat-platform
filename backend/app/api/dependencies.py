from collections.abc import AsyncIterator, Callable, Coroutine
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends, Header
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.exceptions import ForbiddenError, UnauthorizedError
from app.core.security import PrincipalScope, decode_access_token
from app.core.tenant_context import TenantContext, apply_tenant_rls_context, set_tenant_context
from app.infrastructure.database import get_db_session
from app.modules.identity.models import User, UserSession
from app.modules.identity.service import RBACService
from app.modules.tenants.models import Tenant, TenantMembership

_bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthenticatedPrincipal:
    user_id: UUID
    scope: PrincipalScope
    tenant_id: UUID | None
    roles: tuple[str, ...]
    session_id: UUID | None = None


async def get_current_principal(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthenticatedPrincipal:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise UnauthorizedError("Missing Bearer authentication token.")

    payload = decode_access_token(credentials.credentials, settings)
    try:
        user_id = UUID(str(payload["sub"]))
        tenant_id = UUID(str(payload["tid"])) if payload.get("tid") else None
        session_id = UUID(str(payload["sid"])) if payload.get("sid") else None
    except ValueError as exc:
        raise UnauthorizedError("Invalid principal identifier in token.") from exc

    scope = payload["scope"]
    if scope not in ("internal", "tenant"):
        raise UnauthorizedError("Unsupported principal scope.")

    return AuthenticatedPrincipal(
        user_id=user_id,
        scope=scope,
        tenant_id=tenant_id,
        roles=tuple(str(r) for r in payload.get("roles", [])),
        session_id=session_id,
    )


async def get_active_principal(
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> AuthenticatedPrincipal:
    """Verify the user account and backing session are active and unrevoked in PostgreSQL."""
    if principal.session_id is None:
        raise UnauthorizedError("Access token is missing a valid session identifier.")

    user_session = await session.get(UserSession, principal.session_id)
    now = datetime.now(UTC)
    if (
        user_session is None
        or user_session.user_id != principal.user_id
        or user_session.tenant_id != principal.tenant_id
        or user_session.revoked_at is not None
        or user_session.rotated_at is not None
        or user_session.expires_at <= now
    ):
        raise UnauthorizedError("Session has been revoked or expired.")

    user = await session.get(User, principal.user_id)
    if user is None or user.deleted_at is not None or not user.is_active or user.status != "active":
        raise ForbiddenError("Account is inactive or suspended.")
    return principal


async def require_internal_principal(
    principal: Annotated[AuthenticatedPrincipal, Depends(get_active_principal)],
) -> AuthenticatedPrincipal:
    """Enforce Plane 1 (Internal ERP) access boundary."""
    if principal.scope != "internal":
        raise ForbiddenError("Internal ERP scope required.")
    return principal


def require_permissions(
    *required_permissions: str,
    scope: PrincipalScope = "internal",
) -> Callable[..., Coroutine[Any, Any, AuthenticatedPrincipal]]:
    """Dependency factory enforcing persistent database RBAC permissions."""

    async def _checker(
        principal: Annotated[AuthenticatedPrincipal, Depends(get_active_principal)],
        session: Annotated[AsyncSession, Depends(get_db_session)],
    ) -> AuthenticatedPrincipal:
        if principal.scope != scope:
            raise ForbiddenError(f"Scope '{scope}' is required for this resource.")

        rbac = RBACService(session)
        _, effective_permissions = await rbac.get_user_roles_and_permissions(
            user_id=principal.user_id,
            scope=scope,
            tenant_id=principal.tenant_id if scope == "tenant" else None,
        )
        missing = [p for p in required_permissions if p not in effective_permissions]
        if missing:
            raise ForbiddenError(f"Missing required permission(s): {', '.join(missing)}")
        return principal

    return _checker


async def require_tenant_principal(
    principal: Annotated[AuthenticatedPrincipal, Depends(get_active_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    x_tenant_id: Annotated[str | None, Header(alias="X-Tenant-ID")] = None,
) -> tuple[AuthenticatedPrincipal, UUID]:
    """Resolve and server-verify active tenant membership. Never trusts unverified headers."""
    if principal.scope != "tenant" or principal.tenant_id is None:
        raise ForbiddenError("Tenant-scoped authentication is required.")

    if x_tenant_id and str(principal.tenant_id) != x_tenant_id:
        raise ForbiddenError("Token is not authorized for the requested tenant.")

    tenant = await session.get(Tenant, principal.tenant_id)
    if tenant is None or tenant.deleted_at is not None or tenant.status != "active":
        raise ForbiddenError("Tenant is suspended or unavailable.")

    await apply_tenant_rls_context(session, tenant_id=principal.tenant_id, scope="tenant")
    membership = (
        await session.execute(
            select(TenantMembership).where(
                TenantMembership.tenant_id == principal.tenant_id,
                TenantMembership.user_id == principal.user_id,
                TenantMembership.status == "active",
            )
        )
    ).scalar_one_or_none()
    if membership is None:
        raise ForbiddenError("User does not have active membership in this tenant.")

    set_tenant_context(
        TenantContext(scope="tenant", tenant_id=principal.tenant_id, actor_id=principal.user_id)
    )
    return principal, principal.tenant_id


async def get_tenant_scoped_session(
    tenant_auth: Annotated[tuple[AuthenticatedPrincipal, UUID], Depends(require_tenant_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> AsyncIterator[tuple[AsyncSession, AuthenticatedPrincipal, UUID]]:
    """Provide a DB session with transaction-local PostgreSQL RLS bound to the verified tenant."""
    principal, tenant_id = tenant_auth
    await apply_tenant_rls_context(session, tenant_id=tenant_id, scope="tenant")
    yield session, principal, tenant_id
