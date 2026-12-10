from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import AuthenticatedPrincipal, require_permissions
from app.infrastructure.database import get_db_session
from app.modules.identity.schemas import (
    AssignRoleRequest,
    CreateRoleRequest,
    CreateUserRequest,
    PermissionResponse,
    RoleResponse,
    UpdateRoleRequest,
    UserProfileResponse,
)
from app.modules.identity.service import RBACService
from app.shared.schemas import APIResponse, ResponseMeta

router = APIRouter(tags=["Internal RBAC & Users"])


def _meta(request: Request) -> ResponseMeta:
    return ResponseMeta(request_id=getattr(request.state, "request_id", None))


@router.get("/permissions", response_model=APIResponse[list[PermissionResponse]])
async def list_permissions(
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("identity:permission:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[list[PermissionResponse]]:
    perms = await RBACService(session).list_permissions()
    return APIResponse(
        data=[PermissionResponse.model_validate(p) for p in perms],
        meta=_meta(request),
    )


@router.get("/roles", response_model=APIResponse[list[RoleResponse]])
async def list_roles(
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("identity:role:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    scope: str | None = None,
    tenant_id: UUID | None = None,
) -> APIResponse[list[RoleResponse]]:
    roles = await RBACService(session).list_roles(scope=scope, tenant_id=tenant_id)
    return APIResponse(data=roles, meta=_meta(request))


@router.post(
    "/roles", response_model=APIResponse[RoleResponse], status_code=status.HTTP_201_CREATED
)
async def create_role(
    payload: CreateRoleRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("identity:role:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[RoleResponse]:
    role = await RBACService(session).create_role(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=role, meta=_meta(request))


@router.patch("/roles/{role_id}", response_model=APIResponse[RoleResponse])
async def update_role(
    role_id: UUID,
    payload: UpdateRoleRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("identity:role:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[RoleResponse]:
    role = await RBACService(session).update_role(role_id, payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=role, meta=_meta(request))


@router.delete("/roles/{role_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_role(
    role_id: UUID,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("identity:role:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> None:
    await RBACService(session).delete_role(role_id, actor_id=principal.user_id)
    await session.commit()


@router.get("/users", response_model=APIResponse[list[UserProfileResponse]])
async def list_users(
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("identity:user:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[list[UserProfileResponse]]:
    users = await RBACService(session).list_users()
    return APIResponse(
        data=[UserProfileResponse.model_validate(u) for u in users],
        meta=_meta(request),
    )


@router.post(
    "/users",
    response_model=APIResponse[UserProfileResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_user(
    payload: CreateUserRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("identity:user:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[UserProfileResponse]:
    user = await RBACService(session).create_user(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=UserProfileResponse.model_validate(user), meta=_meta(request))


@router.post("/users/{user_id}/activate", response_model=APIResponse[UserProfileResponse])
async def activate_user(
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


@router.post("/users/{user_id}/suspend", response_model=APIResponse[UserProfileResponse])
async def suspend_user(
    user_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("identity:user:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[UserProfileResponse]:
    user = await RBACService(session).set_user_status(
        user_id=user_id, active=False, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=UserProfileResponse.model_validate(user), meta=_meta(request))


@router.post("/users/{user_id}/roles", response_model=APIResponse[dict[str, str]])
async def assign_role_to_user(
    user_id: UUID,
    payload: AssignRoleRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("identity:role:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[dict[str, str]]:
    await RBACService(session).assign_role(
        user_id=user_id,
        role_id=payload.role_id,
        tenant_id=payload.tenant_id,
        actor_id=principal.user_id,
    )
    await session.commit()
    return APIResponse(data={"status": "assigned"}, meta=_meta(request))


@router.delete("/users/{user_id}/roles/{role_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_role_from_user(
    user_id: UUID,
    role_id: UUID,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("identity:role:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    tenant_id: UUID | None = None,
) -> None:
    await RBACService(session).remove_role(
        user_id=user_id,
        role_id=role_id,
        tenant_id=tenant_id,
        actor_id=principal.user_id,
    )
    await session.commit()
