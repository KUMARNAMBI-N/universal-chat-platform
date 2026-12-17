from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import AuthenticatedPrincipal, require_permissions
from app.infrastructure.database import get_db_session
from app.modules.organization.schemas import (
    BranchCreateRequest,
    BranchResponse,
    BranchStructureResponse,
    BranchTreeNode,
    BranchUpdateRequest,
    CompanyCreateRequest,
    CompanyHierarchyNode,
    CompanyResponse,
    CompanyStructureResponse,
    CompanyUpdateRequest,
    DepartmentCreateRequest,
    DepartmentResponse,
    DepartmentTreeNode,
    DepartmentUpdateRequest,
    DesignationCreateRequest,
    DesignationResponse,
    DesignationTreeNode,
    DesignationUpdateRequest,
    EffectiveOrganizationSettingsResponse,
    LifecycleReasonRequest,
    OrganizationHistoryResponse,
    OrganizationSettingsHistoryResponse,
    OrganizationSettingsResponse,
    OrganizationSettingsUpdateRequest,
    OrgStructureSearchItem,
    TeamCreateRequest,
    TeamMemberAddRequest,
    TeamMemberRemoveRequest,
    TeamMembershipResponse,
    TeamResponse,
    TeamUpdateRequest,
)
from app.modules.organization.service import OrganizationService
from app.shared.schemas import (
    APIResponse,
    PaginatedResponse,
    ResponseMeta,
    make_pagination_meta,
)

router = APIRouter(prefix="/organization", tags=["Internal ERP — Organization"])


def _meta(request: Request) -> ResponseMeta:
    return ResponseMeta(request_id=getattr(request.state, "request_id", None))


# ------------------------------------------------------------------
# Companies
# ------------------------------------------------------------------


@router.post(
    "/companies",
    response_model=APIResponse[CompanyResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Create an internal operating company or subsidiary",
)
async def create_company(
    payload: CompanyCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:companies:create"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[CompanyResponse]:
    company = await OrganizationService(session).create_company(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=CompanyResponse.model_validate(company), meta=_meta(request))


@router.get(
    "/companies",
    response_model=PaginatedResponse[CompanyResponse],
    summary="List internal companies with pagination, filtering, search, and sorting",
)
async def list_companies(
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:companies:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    parent_company_id: UUID | None = None,
    country: str | None = None,
    q: str | None = None,
    sort: str | None = None,
) -> PaginatedResponse[CompanyResponse]:
    items, total = await OrganizationService(session).list_companies(
        page=page,
        page_size=page_size,
        status_filter=status_filter,
        parent_company_id=parent_company_id,
        country=country,
        q=q,
        sort=sort,
    )
    return PaginatedResponse(
        data=[CompanyResponse.model_validate(c) for c in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


@router.get(
    "/companies/hierarchy",
    response_model=APIResponse[list[CompanyHierarchyNode]],
    summary="Retrieve full company and subsidiary hierarchy forest",
)
async def get_company_hierarchy(
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("organization:companies:read", "organization:structure:read")),
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    include_archived: bool = False,
) -> APIResponse[list[CompanyHierarchyNode]]:
    tree = await OrganizationService(session).get_company_hierarchy(
        include_archived=include_archived
    )
    return APIResponse(data=tree, meta=_meta(request))


@router.get(
    "/companies/{company_id}",
    response_model=APIResponse[CompanyResponse],
    summary="Get internal company details",
)
async def get_company(
    company_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:companies:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[CompanyResponse]:
    company = await OrganizationService(session).get_company(company_id)
    return APIResponse(data=CompanyResponse.model_validate(company), meta=_meta(request))


@router.patch(
    "/companies/{company_id}",
    response_model=APIResponse[CompanyResponse],
    summary="Update internal company details (supports expected_version locking)",
)
async def update_company(
    company_id: UUID,
    payload: CompanyUpdateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:companies:update"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[CompanyResponse]:
    company = await OrganizationService(session).update_company(
        company_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=CompanyResponse.model_validate(company), meta=_meta(request))


@router.post(
    "/companies/{company_id}/activate",
    response_model=APIResponse[CompanyResponse],
    summary="Activate a suspended, inactive, or deactivated company",
)
async def activate_company(
    company_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:companies:activate"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    payload: LifecycleReasonRequest | None = None,
) -> APIResponse[CompanyResponse]:
    company = await OrganizationService(session).activate_company(
        company_id, actor_id=principal.user_id, reason=payload.reason if payload else None
    )
    await session.commit()
    return APIResponse(data=CompanyResponse.model_validate(company), meta=_meta(request))


@router.post(
    "/companies/{company_id}/suspend",
    response_model=APIResponse[CompanyResponse],
    summary="Suspend an internal company",
)
async def suspend_company(
    company_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:companies:suspend"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    payload: LifecycleReasonRequest | None = None,
) -> APIResponse[CompanyResponse]:
    company = await OrganizationService(session).suspend_company(
        company_id, actor_id=principal.user_id, reason=payload.reason if payload else None
    )
    await session.commit()
    return APIResponse(data=CompanyResponse.model_validate(company), meta=_meta(request))


@router.post(
    "/companies/{company_id}/deactivate",
    response_model=APIResponse[CompanyResponse],
    summary="Deactivate an internal company",
)
async def deactivate_company(
    company_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:companies:deactivate"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    payload: LifecycleReasonRequest | None = None,
) -> APIResponse[CompanyResponse]:
    company = await OrganizationService(session).deactivate_company(
        company_id, actor_id=principal.user_id, reason=payload.reason if payload else None
    )
    await session.commit()
    return APIResponse(data=CompanyResponse.model_validate(company), meta=_meta(request))


@router.post(
    "/companies/{company_id}/archive",
    response_model=APIResponse[CompanyResponse],
    summary="Archive an internal company (blocked if active dependencies exist)",
)
async def archive_company(
    company_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:companies:archive"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    payload: LifecycleReasonRequest | None = None,
) -> APIResponse[CompanyResponse]:
    company = await OrganizationService(session).archive_company(
        company_id, actor_id=principal.user_id, reason=payload.reason if payload else None
    )
    await session.commit()
    return APIResponse(data=CompanyResponse.model_validate(company), meta=_meta(request))


@router.post(
    "/companies/{company_id}/restore",
    response_model=APIResponse[CompanyResponse],
    summary="Restore an archived company to active status",
)
async def restore_company(
    company_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:companies:restore"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    payload: LifecycleReasonRequest | None = None,
) -> APIResponse[CompanyResponse]:
    company = await OrganizationService(session).restore_company(
        company_id, actor_id=principal.user_id, reason=payload.reason if payload else None
    )
    await session.commit()
    return APIResponse(data=CompanyResponse.model_validate(company), meta=_meta(request))


@router.get(
    "/companies/{company_id}/history",
    response_model=PaginatedResponse[OrganizationHistoryResponse],
    summary="Get lifecycle and change history for a company",
)
async def get_company_history(
    company_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:companies:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
) -> PaginatedResponse[OrganizationHistoryResponse]:
    items, total = await OrganizationService(session).list_entity_history(
        "company", company_id, page=page, page_size=page_size
    )
    return PaginatedResponse(
        data=[OrganizationHistoryResponse.model_validate(h) for h in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


@router.get(
    "/companies/{company_id}/settings",
    response_model=APIResponse[OrganizationSettingsResponse],
    summary="Get structured configuration settings for a company",
)
async def get_company_settings(
    company_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:settings:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[OrganizationSettingsResponse]:
    settings_resp = await OrganizationService(session).get_settings("company", company_id)
    return APIResponse(data=settings_resp, meta=_meta(request))


@router.put(
    "/companies/{company_id}/settings",
    response_model=APIResponse[OrganizationSettingsResponse],
    summary="Replace structured configuration settings for a company (versioned)",
)
async def update_company_settings(
    company_id: UUID,
    payload: OrganizationSettingsUpdateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:settings:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[OrganizationSettingsResponse]:
    row = await OrganizationService(session).update_settings(
        "company", company_id, payload, actor_id=principal.user_id, replace=True
    )
    await session.commit()
    return APIResponse(data=OrganizationSettingsResponse.model_validate(row), meta=_meta(request))


@router.patch(
    "/companies/{company_id}/settings",
    response_model=APIResponse[OrganizationSettingsResponse],
    summary="Patch or reset specific configuration fields for a company (versioned)",
)
async def patch_company_settings(
    company_id: UUID,
    payload: OrganizationSettingsUpdateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:settings:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[OrganizationSettingsResponse]:
    row = await OrganizationService(session).update_settings(
        "company", company_id, payload, actor_id=principal.user_id, replace=False
    )
    await session.commit()
    return APIResponse(data=OrganizationSettingsResponse.model_validate(row), meta=_meta(request))


@router.get(
    "/companies/{company_id}/settings/effective",
    response_model=APIResponse[EffectiveOrganizationSettingsResponse],
    summary="Get effective resolved settings with source provenance for a company",
)
async def get_company_effective_settings(
    company_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:settings:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[EffectiveOrganizationSettingsResponse]:
    effective = await OrganizationService(session).get_effective_settings("company", company_id)
    return APIResponse(data=effective, meta=_meta(request))


@router.get(
    "/companies/{company_id}/settings/history",
    response_model=PaginatedResponse[OrganizationSettingsHistoryResponse],
    summary="Get versioned configuration history for a company",
)
async def get_company_settings_history(
    company_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:settings:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
) -> PaginatedResponse[OrganizationSettingsHistoryResponse]:
    items, total = await OrganizationService(session).list_settings_history(
        "company", company_id, page=page, page_size=page_size
    )
    return PaginatedResponse(
        data=[OrganizationSettingsHistoryResponse.model_validate(h) for h in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


# ------------------------------------------------------------------
# Branches
# ------------------------------------------------------------------


@router.post(
    "/companies/{company_id}/branches",
    response_model=APIResponse[BranchResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Create a branch under a company",
)
async def create_branch(
    company_id: UUID,
    payload: BranchCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:branches:create"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[BranchResponse]:
    branch = await OrganizationService(session).create_branch(
        company_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=BranchResponse.model_validate(branch), meta=_meta(request))


@router.get(
    "/companies/{company_id}/branches",
    response_model=PaginatedResponse[BranchResponse],
    summary="List branches for a company",
)
async def list_branches(
    company_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:branches:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    branch_type: str | None = None,
    parent_branch_id: UUID | None = None,
    q: str | None = None,
    sort: str | None = None,
) -> PaginatedResponse[BranchResponse]:
    items, total = await OrganizationService(session).list_branches(
        company_id,
        page=page,
        page_size=page_size,
        status_filter=status_filter,
        branch_type=branch_type,
        parent_branch_id=parent_branch_id,
        q=q,
        sort=sort,
    )
    return PaginatedResponse(
        data=[BranchResponse.model_validate(b) for b in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


@router.get(
    "/companies/{company_id}/branches/hierarchy",
    response_model=APIResponse[list[BranchTreeNode]],
    summary="Retrieve hierarchical branch tree for a company",
)
async def get_branch_hierarchy(
    company_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("organization:branches:read", "organization:structure:read")),
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    include_archived: bool = False,
) -> APIResponse[list[BranchTreeNode]]:
    tree = await OrganizationService(session).get_branch_hierarchy(
        company_id, include_archived=include_archived
    )
    return APIResponse(data=tree, meta=_meta(request))


@router.get(
    "/branches/{branch_id}",
    response_model=APIResponse[BranchResponse],
    summary="Get branch details",
)
async def get_branch(
    branch_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:branches:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[BranchResponse]:
    branch = await OrganizationService(session).get_branch(branch_id)
    return APIResponse(data=BranchResponse.model_validate(branch), meta=_meta(request))


@router.patch(
    "/branches/{branch_id}",
    response_model=APIResponse[BranchResponse],
    summary="Update branch details or hierarchy",
)
async def update_branch(
    branch_id: UUID,
    payload: BranchUpdateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:branches:update"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[BranchResponse]:
    branch = await OrganizationService(session).update_branch(
        branch_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=BranchResponse.model_validate(branch), meta=_meta(request))


@router.post(
    "/branches/{branch_id}/activate",
    response_model=APIResponse[BranchResponse],
    summary="Activate a suspended or inactive branch",
)
async def activate_branch(
    branch_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:branches:activate"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    payload: LifecycleReasonRequest | None = None,
) -> APIResponse[BranchResponse]:
    branch = await OrganizationService(session).activate_branch(
        branch_id, actor_id=principal.user_id, reason=payload.reason if payload else None
    )
    await session.commit()
    return APIResponse(data=BranchResponse.model_validate(branch), meta=_meta(request))


@router.post(
    "/branches/{branch_id}/suspend",
    response_model=APIResponse[BranchResponse],
    summary="Suspend a branch",
)
async def suspend_branch(
    branch_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:branches:suspend"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    payload: LifecycleReasonRequest | None = None,
) -> APIResponse[BranchResponse]:
    branch = await OrganizationService(session).suspend_branch(
        branch_id, actor_id=principal.user_id, reason=payload.reason if payload else None
    )
    await session.commit()
    return APIResponse(data=BranchResponse.model_validate(branch), meta=_meta(request))


@router.post(
    "/branches/{branch_id}/archive",
    response_model=APIResponse[BranchResponse],
    summary="Archive a branch (blocked if active dependencies exist)",
)
async def archive_branch(
    branch_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:branches:archive"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    payload: LifecycleReasonRequest | None = None,
) -> APIResponse[BranchResponse]:
    branch = await OrganizationService(session).archive_branch(
        branch_id, actor_id=principal.user_id, reason=payload.reason if payload else None
    )
    await session.commit()
    return APIResponse(data=BranchResponse.model_validate(branch), meta=_meta(request))


@router.get(
    "/branches/{branch_id}/structure",
    response_model=APIResponse[BranchStructureResponse],
    summary="Retrieve branch-specific organizational structure",
)
async def get_branch_structure(
    branch_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("organization:branches:read", "organization:structure:read")),
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    include_archived: bool = False,
) -> APIResponse[BranchStructureResponse]:
    structure = await OrganizationService(session).get_branch_structure(
        branch_id, include_archived=include_archived
    )
    return APIResponse(data=structure, meta=_meta(request))


@router.get(
    "/branches/{branch_id}/history",
    response_model=PaginatedResponse[OrganizationHistoryResponse],
    summary="Get lifecycle and change history for a branch",
)
async def get_branch_history(
    branch_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:branches:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
) -> PaginatedResponse[OrganizationHistoryResponse]:
    items, total = await OrganizationService(session).list_entity_history(
        "branch", branch_id, page=page, page_size=page_size
    )
    return PaginatedResponse(
        data=[OrganizationHistoryResponse.model_validate(h) for h in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


@router.get(
    "/branches/{branch_id}/settings",
    response_model=APIResponse[OrganizationSettingsResponse],
    summary="Get structured configuration settings for a branch",
)
async def get_branch_settings(
    branch_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:settings:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[OrganizationSettingsResponse]:
    settings_resp = await OrganizationService(session).get_settings("branch", branch_id)
    return APIResponse(data=settings_resp, meta=_meta(request))


@router.put(
    "/branches/{branch_id}/settings",
    response_model=APIResponse[OrganizationSettingsResponse],
    summary="Replace structured configuration overrides for a branch (versioned)",
)
async def update_branch_settings(
    branch_id: UUID,
    payload: OrganizationSettingsUpdateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:settings:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[OrganizationSettingsResponse]:
    row = await OrganizationService(session).update_settings(
        "branch", branch_id, payload, actor_id=principal.user_id, replace=True
    )
    await session.commit()
    return APIResponse(data=OrganizationSettingsResponse.model_validate(row), meta=_meta(request))


@router.patch(
    "/branches/{branch_id}/settings",
    response_model=APIResponse[OrganizationSettingsResponse],
    summary="Patch or reset specific configuration overrides for a branch (versioned)",
)
async def patch_branch_settings(
    branch_id: UUID,
    payload: OrganizationSettingsUpdateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:settings:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[OrganizationSettingsResponse]:
    row = await OrganizationService(session).update_settings(
        "branch", branch_id, payload, actor_id=principal.user_id, replace=False
    )
    await session.commit()
    return APIResponse(data=OrganizationSettingsResponse.model_validate(row), meta=_meta(request))


@router.get(
    "/branches/{branch_id}/settings/effective",
    response_model=APIResponse[EffectiveOrganizationSettingsResponse],
    summary="Get effective resolved settings (Company -> Branch) with provenance",
)
async def get_branch_effective_settings(
    branch_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:settings:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[EffectiveOrganizationSettingsResponse]:
    effective = await OrganizationService(session).get_effective_settings("branch", branch_id)
    return APIResponse(data=effective, meta=_meta(request))


@router.get(
    "/branches/{branch_id}/settings/history",
    response_model=PaginatedResponse[OrganizationSettingsHistoryResponse],
    summary="Get versioned configuration history for a branch",
)
async def get_branch_settings_history(
    branch_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:settings:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
) -> PaginatedResponse[OrganizationSettingsHistoryResponse]:
    items, total = await OrganizationService(session).list_settings_history(
        "branch", branch_id, page=page, page_size=page_size
    )
    return PaginatedResponse(
        data=[OrganizationSettingsHistoryResponse.model_validate(h) for h in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


# ------------------------------------------------------------------
# Departments
# ------------------------------------------------------------------


@router.post(
    "/companies/{company_id}/departments",
    response_model=APIResponse[DepartmentResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Create a department under a company",
)
async def create_department(
    company_id: UUID,
    payload: DepartmentCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:departments:create"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[DepartmentResponse]:
    dept = await OrganizationService(session).create_department(
        company_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=DepartmentResponse.model_validate(dept), meta=_meta(request))


@router.get(
    "/companies/{company_id}/departments",
    response_model=PaginatedResponse[DepartmentResponse],
    summary="List departments for a company",
)
async def list_departments(
    company_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:departments:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    branch_id: UUID | None = None,
    parent_department_id: UUID | None = None,
    q: str | None = None,
    sort: str | None = None,
) -> PaginatedResponse[DepartmentResponse]:
    items, total = await OrganizationService(session).list_departments(
        company_id,
        page=page,
        page_size=page_size,
        status_filter=status_filter,
        branch_id=branch_id,
        parent_department_id=parent_department_id,
        q=q,
        sort=sort,
    )
    return PaginatedResponse(
        data=[DepartmentResponse.model_validate(d) for d in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


@router.get(
    "/departments/{department_id}",
    response_model=APIResponse[DepartmentResponse],
    summary="Get department details",
)
async def get_department(
    department_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:departments:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[DepartmentResponse]:
    dept = await OrganizationService(session).get_department(department_id)
    return APIResponse(data=DepartmentResponse.model_validate(dept), meta=_meta(request))


@router.patch(
    "/departments/{department_id}",
    response_model=APIResponse[DepartmentResponse],
    summary="Update department details or parent hierarchy (prevents cycles)",
)
async def update_department(
    department_id: UUID,
    payload: DepartmentUpdateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:departments:update"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[DepartmentResponse]:
    dept = await OrganizationService(session).update_department(
        department_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=DepartmentResponse.model_validate(dept), meta=_meta(request))


@router.post(
    "/departments/{department_id}/activate",
    response_model=APIResponse[DepartmentResponse],
    summary="Activate a suspended or inactive department",
)
async def activate_department(
    department_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:departments:activate"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    payload: LifecycleReasonRequest | None = None,
) -> APIResponse[DepartmentResponse]:
    dept = await OrganizationService(session).activate_department(
        department_id, actor_id=principal.user_id, reason=payload.reason if payload else None
    )
    await session.commit()
    return APIResponse(data=DepartmentResponse.model_validate(dept), meta=_meta(request))


@router.post(
    "/departments/{department_id}/suspend",
    response_model=APIResponse[DepartmentResponse],
    summary="Suspend a department",
)
async def suspend_department(
    department_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:departments:suspend"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    payload: LifecycleReasonRequest | None = None,
) -> APIResponse[DepartmentResponse]:
    dept = await OrganizationService(session).suspend_department(
        department_id, actor_id=principal.user_id, reason=payload.reason if payload else None
    )
    await session.commit()
    return APIResponse(data=DepartmentResponse.model_validate(dept), meta=_meta(request))


@router.post(
    "/departments/{department_id}/archive",
    response_model=APIResponse[DepartmentResponse],
    summary="Archive a department (blocked if active dependencies exist)",
)
async def archive_department(
    department_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:departments:archive"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    payload: LifecycleReasonRequest | None = None,
) -> APIResponse[DepartmentResponse]:
    dept = await OrganizationService(session).archive_department(
        department_id, actor_id=principal.user_id, reason=payload.reason if payload else None
    )
    await session.commit()
    return APIResponse(data=DepartmentResponse.model_validate(dept), meta=_meta(request))


@router.get(
    "/departments/{department_id}/hierarchy",
    response_model=APIResponse[DepartmentTreeNode],
    summary="Retrieve department subtree with child departments, teams, and placed employees",
)
async def get_department_hierarchy(
    department_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(
            require_permissions("organization:departments:read", "organization:structure:read")
        ),
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    include_archived: bool = False,
) -> APIResponse[DepartmentTreeNode]:
    node = await OrganizationService(session).get_department_hierarchy(
        department_id, include_archived=include_archived
    )
    return APIResponse(data=node, meta=_meta(request))


@router.get(
    "/departments/{department_id}/history",
    response_model=PaginatedResponse[OrganizationHistoryResponse],
    summary="Get lifecycle and change history for a department",
)
async def get_department_history(
    department_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:departments:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
) -> PaginatedResponse[OrganizationHistoryResponse]:
    items, total = await OrganizationService(session).list_entity_history(
        "department", department_id, page=page, page_size=page_size
    )
    return PaginatedResponse(
        data=[OrganizationHistoryResponse.model_validate(h) for h in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


@router.get(
    "/departments/{department_id}/settings",
    response_model=APIResponse[OrganizationSettingsResponse],
    summary="Get structured configuration settings for a department",
)
async def get_department_settings(
    department_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:settings:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[OrganizationSettingsResponse]:
    settings_resp = await OrganizationService(session).get_settings("department", department_id)
    return APIResponse(data=settings_resp, meta=_meta(request))


@router.put(
    "/departments/{department_id}/settings",
    response_model=APIResponse[OrganizationSettingsResponse],
    summary="Replace structured configuration overrides for a department (versioned)",
)
async def update_department_settings(
    department_id: UUID,
    payload: OrganizationSettingsUpdateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:settings:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[OrganizationSettingsResponse]:
    row = await OrganizationService(session).update_settings(
        "department", department_id, payload, actor_id=principal.user_id, replace=True
    )
    await session.commit()
    return APIResponse(data=OrganizationSettingsResponse.model_validate(row), meta=_meta(request))


@router.patch(
    "/departments/{department_id}/settings",
    response_model=APIResponse[OrganizationSettingsResponse],
    summary="Patch or reset specific configuration overrides for a department (versioned)",
)
async def patch_department_settings(
    department_id: UUID,
    payload: OrganizationSettingsUpdateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:settings:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[OrganizationSettingsResponse]:
    row = await OrganizationService(session).update_settings(
        "department", department_id, payload, actor_id=principal.user_id, replace=False
    )
    await session.commit()
    return APIResponse(data=OrganizationSettingsResponse.model_validate(row), meta=_meta(request))


@router.get(
    "/departments/{department_id}/settings/effective",
    response_model=APIResponse[EffectiveOrganizationSettingsResponse],
    summary="Get effective resolved settings (Company -> Branch -> Department) with provenance",
)
async def get_department_effective_settings(
    department_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:settings:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[EffectiveOrganizationSettingsResponse]:
    effective = await OrganizationService(session).get_effective_settings(
        "department", department_id
    )
    return APIResponse(data=effective, meta=_meta(request))


@router.get(
    "/departments/{department_id}/settings/history",
    response_model=PaginatedResponse[OrganizationSettingsHistoryResponse],
    summary="Get versioned configuration history for a department",
)
async def get_department_settings_history(
    department_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:settings:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
) -> PaginatedResponse[OrganizationSettingsHistoryResponse]:
    items, total = await OrganizationService(session).list_settings_history(
        "department", department_id, page=page, page_size=page_size
    )
    return PaginatedResponse(
        data=[OrganizationSettingsHistoryResponse.model_validate(h) for h in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


# ------------------------------------------------------------------
# Teams & Team Memberships
# ------------------------------------------------------------------


@router.post(
    "/companies/{company_id}/teams",
    response_model=APIResponse[TeamResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Create an operational team under a company",
)
async def create_team(
    company_id: UUID,
    payload: TeamCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:teams:create"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[TeamResponse]:
    team = await OrganizationService(session).create_team(
        company_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=TeamResponse.model_validate(team), meta=_meta(request))


@router.get(
    "/companies/{company_id}/teams",
    response_model=PaginatedResponse[TeamResponse],
    summary="List teams for a company",
)
async def list_teams(
    company_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("organization:teams:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    branch_id: UUID | None = None,
    department_id: UUID | None = None,
    parent_team_id: UUID | None = None,
    q: str | None = None,
    sort: str | None = None,
) -> PaginatedResponse[TeamResponse]:
    items, total = await OrganizationService(session).list_teams(
        company_id,
        page=page,
        page_size=page_size,
        status_filter=status_filter,
        branch_id=branch_id,
        department_id=department_id,
        parent_team_id=parent_team_id,
        q=q,
        sort=sort,
    )
    return PaginatedResponse(
        data=[TeamResponse.model_validate(t) for t in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


@router.get(
    "/teams/{team_id}",
    response_model=APIResponse[TeamResponse],
    summary="Get team details",
)
async def get_team(
    team_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("organization:teams:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[TeamResponse]:
    team = await OrganizationService(session).get_team(team_id)
    return APIResponse(data=TeamResponse.model_validate(team), meta=_meta(request))


@router.patch(
    "/teams/{team_id}",
    response_model=APIResponse[TeamResponse],
    summary="Update team details, hierarchy, or department assignment",
)
async def update_team(
    team_id: UUID,
    payload: TeamUpdateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:teams:update"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[TeamResponse]:
    team = await OrganizationService(session).update_team(
        team_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=TeamResponse.model_validate(team), meta=_meta(request))


@router.post(
    "/teams/{team_id}/activate",
    response_model=APIResponse[TeamResponse],
    summary="Activate a suspended or inactive team",
)
async def activate_team(
    team_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:teams:activate"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    payload: LifecycleReasonRequest | None = None,
) -> APIResponse[TeamResponse]:
    team = await OrganizationService(session).activate_team(
        team_id, actor_id=principal.user_id, reason=payload.reason if payload else None
    )
    await session.commit()
    return APIResponse(data=TeamResponse.model_validate(team), meta=_meta(request))


@router.post(
    "/teams/{team_id}/suspend",
    response_model=APIResponse[TeamResponse],
    summary="Suspend a team",
)
async def suspend_team(
    team_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:teams:suspend"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    payload: LifecycleReasonRequest | None = None,
) -> APIResponse[TeamResponse]:
    team = await OrganizationService(session).suspend_team(
        team_id, actor_id=principal.user_id, reason=payload.reason if payload else None
    )
    await session.commit()
    return APIResponse(data=TeamResponse.model_validate(team), meta=_meta(request))


@router.post(
    "/teams/{team_id}/archive",
    response_model=APIResponse[TeamResponse],
    summary="Archive a team (blocked if active sub-teams, members, or assignments exist)",
)
async def archive_team(
    team_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:teams:archive"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    payload: LifecycleReasonRequest | None = None,
) -> APIResponse[TeamResponse]:
    team = await OrganizationService(session).archive_team(
        team_id, actor_id=principal.user_id, reason=payload.reason if payload else None
    )
    await session.commit()
    return APIResponse(data=TeamResponse.model_validate(team), meta=_meta(request))


@router.get(
    "/teams/{team_id}/history",
    response_model=PaginatedResponse[OrganizationHistoryResponse],
    summary="Get lifecycle and membership history for a team",
)
async def get_team_history(
    team_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("organization:teams:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
) -> PaginatedResponse[OrganizationHistoryResponse]:
    items, total = await OrganizationService(session).list_entity_history(
        "team", team_id, page=page, page_size=page_size
    )
    return PaginatedResponse(
        data=[OrganizationHistoryResponse.model_validate(h) for h in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


@router.get(
    "/teams/{team_id}/members",
    response_model=PaginatedResponse[TeamMembershipResponse],
    summary="List active or historical members of a team",
)
async def list_team_members(
    team_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:teams:members_read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    active_only: bool = True,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
) -> PaginatedResponse[TeamMembershipResponse]:
    items, total = await OrganizationService(session).list_team_members(
        team_id, active_only=active_only, page=page, page_size=page_size
    )
    return PaginatedResponse(
        data=[TeamMembershipResponse.model_validate(m) for m in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


@router.post(
    "/teams/{team_id}/members",
    response_model=APIResponse[TeamMembershipResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Add an active HR employee to a team",
)
async def add_team_member(
    team_id: UUID,
    payload: TeamMemberAddRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:teams:members_manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[TeamMembershipResponse]:
    membership = await OrganizationService(session).add_team_member(
        team_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=TeamMembershipResponse.model_validate(membership), meta=_meta(request))


@router.delete(
    "/teams/{team_id}/members/{employee_id}",
    response_model=APIResponse[TeamMembershipResponse],
    summary="Remove an employee from a team while preserving membership history",
)
async def remove_team_member(
    team_id: UUID,
    employee_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:teams:members_manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    effective_end_date: date | None = None,
    reason: str | None = None,
) -> APIResponse[TeamMembershipResponse]:
    membership = await OrganizationService(session).remove_team_member(
        team_id,
        employee_id,
        TeamMemberRemoveRequest(effective_end_date=effective_end_date, reason=reason),
        actor_id=principal.user_id,
    )
    await session.commit()
    return APIResponse(data=TeamMembershipResponse.model_validate(membership), meta=_meta(request))


# ------------------------------------------------------------------
# Designations
# ------------------------------------------------------------------


@router.post(
    "/companies/{company_id}/designations",
    response_model=APIResponse[DesignationResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Create a reusable designation under a company",
)
async def create_designation(
    company_id: UUID,
    payload: DesignationCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:designations:create"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[DesignationResponse]:
    desig = await OrganizationService(session).create_designation(
        company_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=DesignationResponse.model_validate(desig), meta=_meta(request))


@router.get(
    "/companies/{company_id}/designations",
    response_model=PaginatedResponse[DesignationResponse],
    summary="List designations for a company",
)
async def list_designations(
    company_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:designations:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    level: int | None = None,
    job_grade: str | None = None,
    parent_designation_id: UUID | None = None,
    q: str | None = None,
    sort: str | None = None,
) -> PaginatedResponse[DesignationResponse]:
    items, total = await OrganizationService(session).list_designations(
        company_id,
        page=page,
        page_size=page_size,
        status_filter=status_filter,
        level=level,
        job_grade=job_grade,
        parent_designation_id=parent_designation_id,
        q=q,
        sort=sort,
    )
    return PaginatedResponse(
        data=[DesignationResponse.model_validate(d) for d in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


@router.get(
    "/companies/{company_id}/designations/hierarchy",
    response_model=APIResponse[list[DesignationTreeNode]],
    summary="Retrieve hierarchical designation tree for a company",
)
async def get_designation_hierarchy(
    company_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(
            require_permissions("organization:designations:read", "organization:structure:read")
        ),
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    include_archived: bool = False,
) -> APIResponse[list[DesignationTreeNode]]:
    tree = await OrganizationService(session).get_designation_hierarchy(
        company_id, include_archived=include_archived
    )
    return APIResponse(data=tree, meta=_meta(request))


@router.get(
    "/designations/{designation_id}",
    response_model=APIResponse[DesignationResponse],
    summary="Get designation details",
)
async def get_designation(
    designation_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:designations:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[DesignationResponse]:
    desig = await OrganizationService(session).get_designation(designation_id)
    return APIResponse(data=DesignationResponse.model_validate(desig), meta=_meta(request))


@router.patch(
    "/designations/{designation_id}",
    response_model=APIResponse[DesignationResponse],
    summary="Update designation details or hierarchy",
)
async def update_designation(
    designation_id: UUID,
    payload: DesignationUpdateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:designations:update"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[DesignationResponse]:
    desig = await OrganizationService(session).update_designation(
        designation_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=DesignationResponse.model_validate(desig), meta=_meta(request))


@router.post(
    "/designations/{designation_id}/activate",
    response_model=APIResponse[DesignationResponse],
    summary="Activate a suspended or inactive designation",
)
async def activate_designation(
    designation_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:designations:activate"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    payload: LifecycleReasonRequest | None = None,
) -> APIResponse[DesignationResponse]:
    desig = await OrganizationService(session).activate_designation(
        designation_id, actor_id=principal.user_id, reason=payload.reason if payload else None
    )
    await session.commit()
    return APIResponse(data=DesignationResponse.model_validate(desig), meta=_meta(request))


@router.post(
    "/designations/{designation_id}/suspend",
    response_model=APIResponse[DesignationResponse],
    summary="Suspend a designation",
)
async def suspend_designation(
    designation_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:designations:suspend"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    payload: LifecycleReasonRequest | None = None,
) -> APIResponse[DesignationResponse]:
    desig = await OrganizationService(session).suspend_designation(
        designation_id, actor_id=principal.user_id, reason=payload.reason if payload else None
    )
    await session.commit()
    return APIResponse(data=DesignationResponse.model_validate(desig), meta=_meta(request))


@router.post(
    "/designations/{designation_id}/archive",
    response_model=APIResponse[DesignationResponse],
    summary="Archive a designation",
)
async def archive_designation(
    designation_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:designations:archive"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    payload: LifecycleReasonRequest | None = None,
) -> APIResponse[DesignationResponse]:
    desig = await OrganizationService(session).archive_designation(
        designation_id, actor_id=principal.user_id, reason=payload.reason if payload else None
    )
    await session.commit()
    return APIResponse(data=DesignationResponse.model_validate(desig), meta=_meta(request))


@router.get(
    "/designations/{designation_id}/history",
    response_model=PaginatedResponse[OrganizationHistoryResponse],
    summary="Get lifecycle and change history for a designation",
)
async def get_designation_history(
    designation_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:designations:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
) -> PaginatedResponse[OrganizationHistoryResponse]:
    items, total = await OrganizationService(session).list_entity_history(
        "designation", designation_id, page=page, page_size=page_size
    )
    return PaginatedResponse(
        data=[OrganizationHistoryResponse.model_validate(h) for h in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


# ------------------------------------------------------------------
# Organization Structure & Search Engine
# ------------------------------------------------------------------


@router.get(
    "/companies/{company_id}/structure",
    response_model=APIResponse[CompanyStructureResponse],
    summary="Retrieve full company structure (subsidiaries, branches, depts, teams, placements)",
)
async def get_company_structure(
    company_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(
            require_permissions(
                "organization:companies:read",
                "organization:departments:read",
                "organization:teams:read",
            )
        ),
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    include_archived: bool = False,
) -> APIResponse[CompanyStructureResponse]:
    structure = await OrganizationService(session).get_company_structure(
        company_id, include_archived=include_archived
    )
    return APIResponse(data=structure, meta=_meta(request))


@router.get(
    "/companies/{company_id}/structure/search",
    response_model=APIResponse[list[OrgStructureSearchItem]],
    summary="Search and filter across branches, departments, teams, designations, and employees",
)
async def search_company_structure(
    company_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("organization:companies:read", "organization:structure:read")),
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    q: str | None = None,
    entity_type: Literal["branch", "department", "team", "designation", "employee"] | None = None,
    branch_id: UUID | None = None,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> APIResponse[list[OrgStructureSearchItem]]:
    items = await OrganizationService(session).search_company_structure(
        company_id,
        q=q,
        entity_type=entity_type,
        branch_id=branch_id,
        status_filter=status_filter,
        limit=limit,
    )
    return APIResponse(data=items, meta=_meta(request))
