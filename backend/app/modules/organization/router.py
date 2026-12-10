from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import AuthenticatedPrincipal, require_permissions
from app.infrastructure.database import get_db_session
from app.modules.organization.schemas import (
    CompanyCreateRequest,
    CompanyResponse,
    CompanyStructureResponse,
    CompanyUpdateRequest,
    DepartmentCreateRequest,
    DepartmentResponse,
    DepartmentUpdateRequest,
    DesignationCreateRequest,
    DesignationResponse,
    DesignationUpdateRequest,
    TeamCreateRequest,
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
    summary="Create an internal operating company",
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
    summary="List internal companies with pagination, filtering, and sorting",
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
    q: str | None = None,
    sort: str | None = None,
) -> PaginatedResponse[CompanyResponse]:
    items, total = await OrganizationService(session).list_companies(
        page=page, page_size=page_size, status_filter=status_filter, q=q, sort=sort
    )
    return PaginatedResponse(
        data=[CompanyResponse.model_validate(c) for c in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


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
) -> APIResponse[CompanyResponse]:
    company = await OrganizationService(session).archive_company(
        company_id, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=CompanyResponse.model_validate(company), meta=_meta(request))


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
    parent_department_id: UUID | None = None,
    q: str | None = None,
    sort: str | None = None,
) -> PaginatedResponse[DepartmentResponse]:
    items, total = await OrganizationService(session).list_departments(
        company_id,
        page=page,
        page_size=page_size,
        status_filter=status_filter,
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
    "/departments/{department_id}/archive",
    response_model=APIResponse[DepartmentResponse],
    summary="Archive a department (blocked if active child departments or teams exist)",
)
async def archive_department(
    department_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:departments:archive"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[DepartmentResponse]:
    dept = await OrganizationService(session).archive_department(
        department_id, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=DepartmentResponse.model_validate(dept), meta=_meta(request))


# ------------------------------------------------------------------
# Teams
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
    department_id: UUID | None = None,
    q: str | None = None,
    sort: str | None = None,
) -> PaginatedResponse[TeamResponse]:
    items, total = await OrganizationService(session).list_teams(
        company_id,
        page=page,
        page_size=page_size,
        status_filter=status_filter,
        department_id=department_id,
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
    summary="Update team details or department assignment",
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
    "/teams/{team_id}/archive",
    response_model=APIResponse[TeamResponse],
    summary="Archive a team",
)
async def archive_team(
    team_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("organization:teams:archive"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[TeamResponse]:
    team = await OrganizationService(session).archive_team(team_id, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=TeamResponse.model_validate(team), meta=_meta(request))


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
    q: str | None = None,
    sort: str | None = None,
) -> PaginatedResponse[DesignationResponse]:
    items, total = await OrganizationService(session).list_designations(
        company_id,
        page=page,
        page_size=page_size,
        status_filter=status_filter,
        level=level,
        q=q,
        sort=sort,
    )
    return PaginatedResponse(
        data=[DesignationResponse.model_validate(d) for d in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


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
    summary="Update designation details",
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
) -> APIResponse[DesignationResponse]:
    desig = await OrganizationService(session).archive_designation(
        designation_id, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=DesignationResponse.model_validate(desig), meta=_meta(request))


# ------------------------------------------------------------------
# Organization Structure Hierarchy
# ------------------------------------------------------------------


@router.get(
    "/companies/{company_id}/structure",
    response_model=APIResponse[CompanyStructureResponse],
    summary="Retrieve full company hierarchy (department tree, teams, heads, managers)",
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
