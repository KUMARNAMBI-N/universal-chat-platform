from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import AuthenticatedPrincipal, require_permissions
from app.infrastructure.database import get_db_session
from app.modules.crm.growth_router import router as growth_router
from app.modules.crm.revenue_router import router as revenue_router
from app.modules.crm.schemas import (
    ActivityCreateRequest,
    ActivityResponse,
    ActivityUpdateRequest,
    ContactCreateRequest,
    ContactResponse,
    ContactUpdateRequest,
    CRMSummaryResponse,
    EmployeeWorkloadReassignRequest,
    EmployeeWorkloadReassignResponse,
    LeadAssignmentHistoryResponse,
    LeadAssignRequest,
    LeadConversionResponse,
    LeadConvertRequest,
    LeadCreateRequest,
    LeadResponse,
    LeadSourceCreateRequest,
    LeadSourceResponse,
    LeadUpdateRequest,
    OpportunityCreateRequest,
    OpportunityResponse,
    OpportunityStageChangeRequest,
    OpportunityStageHistoryResponse,
    OpportunityUpdateRequest,
    PipelineCreateRequest,
    PipelineResponse,
    PipelineStageCreateRequest,
    PipelineStageResponse,
    PipelineStageUpdateRequest,
    PipelineUpdateRequest,
    ProspectCreateRequest,
    ProspectResponse,
    ProspectUpdateRequest,
)
from app.modules.crm.service import CRMService
from app.modules.identity.service import RBACService
from app.shared.schemas import (
    APIResponse,
    PaginatedResponse,
    ResponseMeta,
    make_pagination_meta,
)

router = APIRouter(prefix="/crm", tags=["Internal ERP — CRM & Sales"])
router.include_router(growth_router)
router.include_router(revenue_router)


def _meta(request: Request) -> ResponseMeta:
    return ResponseMeta(request_id=getattr(request.state, "request_id", None))


# ------------------------------------------------------------------
# Lead Sources
# ------------------------------------------------------------------


@router.get("/lead-sources", response_model=APIResponse[list[LeadSourceResponse]])
async def list_lead_sources(
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:leads:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    company_id: UUID | None = None,
) -> APIResponse[list[LeadSourceResponse]]:
    items = await CRMService(session).list_lead_sources(company_id=company_id)
    return APIResponse(
        data=[LeadSourceResponse.model_validate(s) for s in items], meta=_meta(request)
    )


@router.post(
    "/lead-sources",
    response_model=APIResponse[LeadSourceResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_lead_source(
    payload: LeadSourceCreateRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:leads:create"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[LeadSourceResponse]:
    src = await CRMService(session).create_lead_source(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=LeadSourceResponse.model_validate(src), meta=_meta(request))


# ------------------------------------------------------------------
# Leads, Assignment & Conversion
# ------------------------------------------------------------------


@router.post(
    "/leads", response_model=APIResponse[LeadResponse], status_code=status.HTTP_201_CREATED
)
async def create_lead(
    payload: LeadCreateRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:leads:create"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[LeadResponse]:
    lead = await CRMService(session).create_lead(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=LeadResponse.model_validate(lead), meta=_meta(request))


@router.get("/leads", response_model=PaginatedResponse[LeadResponse])
async def list_leads(
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:leads:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
    company_id: UUID | None = None,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    assigned_employee_id: UUID | None = None,
    source_id: UUID | None = None,
    priority: str | None = None,
    q: str | None = None,
    sort: str | None = None,
) -> PaginatedResponse[LeadResponse]:
    items, total = await CRMService(session).list_leads(
        page=page,
        page_size=page_size,
        company_id=company_id,
        status_filter=status_filter,
        assigned_employee_id=assigned_employee_id,
        source_id=source_id,
        priority=priority,
        q=q,
        sort=sort,
    )
    return PaginatedResponse(
        data=[LeadResponse.model_validate(x) for x in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


@router.get("/leads/{lead_id}", response_model=APIResponse[LeadResponse])
async def get_lead(
    lead_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:leads:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[LeadResponse]:
    lead = await CRMService(session).get_lead(lead_id)
    return APIResponse(data=LeadResponse.model_validate(lead), meta=_meta(request))


@router.patch("/leads/{lead_id}", response_model=APIResponse[LeadResponse])
async def update_lead(
    lead_id: UUID,
    payload: LeadUpdateRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:leads:update"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[LeadResponse]:
    lead = await CRMService(session).update_lead(lead_id, payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=LeadResponse.model_validate(lead), meta=_meta(request))


@router.post("/leads/{lead_id}/assign", response_model=APIResponse[LeadResponse])
async def assign_lead(
    lead_id: UUID,
    payload: LeadAssignRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:leads:assign"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[LeadResponse]:
    lead = await CRMService(session).assign_lead(lead_id, payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=LeadResponse.model_validate(lead), meta=_meta(request))


@router.get(
    "/leads/{lead_id}/assignments",
    response_model=PaginatedResponse[LeadAssignmentHistoryResponse],
)
async def list_lead_assignments(
    lead_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:leads:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
) -> PaginatedResponse[LeadAssignmentHistoryResponse]:
    items, total = await CRMService(session).list_lead_assignments(
        lead_id, page=page, page_size=page_size
    )
    return PaginatedResponse(
        data=[LeadAssignmentHistoryResponse.model_validate(x) for x in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


@router.post("/leads/{lead_id}/convert", response_model=APIResponse[LeadConversionResponse])
async def convert_lead(
    lead_id: UUID,
    payload: LeadConvertRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:leads:convert"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[LeadConversionResponse]:
    result = await CRMService(session).convert_lead(lead_id, payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=result, meta=_meta(request))


# ------------------------------------------------------------------
# Prospects
# ------------------------------------------------------------------


@router.post(
    "/prospects",
    response_model=APIResponse[ProspectResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_prospect(
    payload: ProspectCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:prospects:create"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ProspectResponse]:
    prospect = await CRMService(session).create_prospect(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=ProspectResponse.model_validate(prospect), meta=_meta(request))


@router.get("/prospects", response_model=PaginatedResponse[ProspectResponse])
async def list_prospects(
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:prospects:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
    company_id: UUID | None = None,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    owner_employee_id: UUID | None = None,
    q: str | None = None,
    sort: str | None = None,
) -> PaginatedResponse[ProspectResponse]:
    items, total = await CRMService(session).list_prospects(
        page=page,
        page_size=page_size,
        company_id=company_id,
        status_filter=status_filter,
        owner_employee_id=owner_employee_id,
        q=q,
        sort=sort,
    )
    return PaginatedResponse(
        data=[ProspectResponse.model_validate(p) for p in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


@router.get("/prospects/{prospect_id}", response_model=APIResponse[ProspectResponse])
async def get_prospect(
    prospect_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:prospects:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ProspectResponse]:
    prospect = await CRMService(session).get_prospect(prospect_id)
    return APIResponse(data=ProspectResponse.model_validate(prospect), meta=_meta(request))


@router.patch("/prospects/{prospect_id}", response_model=APIResponse[ProspectResponse])
async def update_prospect(
    prospect_id: UUID,
    payload: ProspectUpdateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:prospects:update"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ProspectResponse]:
    prospect = await CRMService(session).update_prospect(
        prospect_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ProspectResponse.model_validate(prospect), meta=_meta(request))


# ------------------------------------------------------------------
# Contacts
# ------------------------------------------------------------------


@router.post(
    "/contacts", response_model=APIResponse[ContactResponse], status_code=status.HTTP_201_CREATED
)
async def create_contact(
    payload: ContactCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:contacts:create"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ContactResponse]:
    contact = await CRMService(session).create_contact(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=ContactResponse.model_validate(contact), meta=_meta(request))


@router.get("/contacts", response_model=PaginatedResponse[ContactResponse])
async def list_contacts(
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:contacts:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
    company_id: UUID | None = None,
    prospect_id: UUID | None = None,
    q: str | None = None,
    sort: str | None = None,
) -> PaginatedResponse[ContactResponse]:
    items, total = await CRMService(session).list_contacts(
        page=page,
        page_size=page_size,
        company_id=company_id,
        prospect_id=prospect_id,
        q=q,
        sort=sort,
    )
    return PaginatedResponse(
        data=[ContactResponse.model_validate(c) for c in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


@router.get("/contacts/{contact_id}", response_model=APIResponse[ContactResponse])
async def get_contact(
    contact_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:contacts:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ContactResponse]:
    contact = await CRMService(session).get_contact(contact_id)
    return APIResponse(data=ContactResponse.model_validate(contact), meta=_meta(request))


@router.patch("/contacts/{contact_id}", response_model=APIResponse[ContactResponse])
async def update_contact(
    contact_id: UUID,
    payload: ContactUpdateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:contacts:update"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ContactResponse]:
    contact = await CRMService(session).update_contact(
        contact_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ContactResponse.model_validate(contact), meta=_meta(request))


# ------------------------------------------------------------------
# Sales Pipelines & Stages
# ------------------------------------------------------------------


@router.post(
    "/pipelines",
    response_model=APIResponse[PipelineResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_pipeline(
    payload: PipelineCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:pipelines:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[PipelineResponse]:
    pipeline = await CRMService(session).create_pipeline(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=PipelineResponse.model_validate(pipeline), meta=_meta(request))


@router.get("/pipelines", response_model=PaginatedResponse[PipelineResponse])
async def list_pipelines(
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:pipelines:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    company_id: UUID | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
) -> PaginatedResponse[PipelineResponse]:
    items, total = await CRMService(session).list_pipelines(
        company_id=company_id, page=page, page_size=page_size
    )
    return PaginatedResponse(
        data=[PipelineResponse.model_validate(p) for p in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


@router.patch("/pipelines/{pipeline_id}", response_model=APIResponse[PipelineResponse])
async def update_pipeline(
    pipeline_id: UUID,
    payload: PipelineUpdateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:pipelines:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[PipelineResponse]:
    pipeline = await CRMService(session).update_pipeline(
        pipeline_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=PipelineResponse.model_validate(pipeline), meta=_meta(request))


@router.post(
    "/pipelines/{pipeline_id}/stages",
    response_model=APIResponse[PipelineStageResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_pipeline_stage(
    pipeline_id: UUID,
    payload: PipelineStageCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:pipelines:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[PipelineStageResponse]:
    stage = await CRMService(session).create_pipeline_stage(
        pipeline_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=PipelineStageResponse.model_validate(stage), meta=_meta(request))


@router.get(
    "/pipelines/{pipeline_id}/stages", response_model=APIResponse[list[PipelineStageResponse]]
)
async def list_pipeline_stages(
    pipeline_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:pipelines:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[list[PipelineStageResponse]]:
    stages = await CRMService(session).list_pipeline_stages(pipeline_id)
    return APIResponse(
        data=[PipelineStageResponse.model_validate(s) for s in stages], meta=_meta(request)
    )


@router.patch("/pipeline-stages/{stage_id}", response_model=APIResponse[PipelineStageResponse])
async def update_pipeline_stage(
    stage_id: UUID,
    payload: PipelineStageUpdateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:pipelines:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[PipelineStageResponse]:
    stage = await CRMService(session).update_pipeline_stage(
        stage_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=PipelineStageResponse.model_validate(stage), meta=_meta(request))


# ------------------------------------------------------------------
# Opportunities & Stage History
# ------------------------------------------------------------------


@router.post(
    "/opportunities",
    response_model=APIResponse[OpportunityResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_opportunity(
    payload: OpportunityCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:opportunities:create"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[OpportunityResponse]:
    opp = await CRMService(session).create_opportunity(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=OpportunityResponse.model_validate(opp), meta=_meta(request))


@router.get("/opportunities", response_model=PaginatedResponse[OpportunityResponse])
async def list_opportunities(
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:opportunities:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
    company_id: UUID | None = None,
    pipeline_id: UUID | None = None,
    stage_id: UUID | None = None,
    owner_employee_id: UUID | None = None,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    q: str | None = None,
    sort: str | None = None,
) -> PaginatedResponse[OpportunityResponse]:
    items, total = await CRMService(session).list_opportunities(
        page=page,
        page_size=page_size,
        company_id=company_id,
        pipeline_id=pipeline_id,
        stage_id=stage_id,
        owner_employee_id=owner_employee_id,
        status_filter=status_filter,
        q=q,
        sort=sort,
    )
    return PaginatedResponse(
        data=[OpportunityResponse.model_validate(o) for o in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


@router.get("/opportunities/{opportunity_id}", response_model=APIResponse[OpportunityResponse])
async def get_opportunity(
    opportunity_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:opportunities:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[OpportunityResponse]:
    opp = await CRMService(session).get_opportunity(opportunity_id)
    return APIResponse(data=OpportunityResponse.model_validate(opp), meta=_meta(request))


@router.patch("/opportunities/{opportunity_id}", response_model=APIResponse[OpportunityResponse])
async def update_opportunity(
    opportunity_id: UUID,
    payload: OpportunityUpdateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:opportunities:update"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[OpportunityResponse]:
    opp = await CRMService(session).update_opportunity(
        opportunity_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=OpportunityResponse.model_validate(opp), meta=_meta(request))


@router.post(
    "/opportunities/{opportunity_id}/stage", response_model=APIResponse[OpportunityResponse]
)
async def change_opportunity_stage(
    opportunity_id: UUID,
    payload: OpportunityStageChangeRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:opportunities:update"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[OpportunityResponse]:
    _, perms = await RBACService(session).get_user_roles_and_permissions(
        user_id=principal.user_id, scope="internal", tenant_id=None
    )
    opp = await CRMService(session).change_opportunity_stage(
        opportunity_id,
        payload,
        actor_id=principal.user_id,
        can_close="crm:opportunities:close" in perms,
    )
    await session.commit()
    return APIResponse(data=OpportunityResponse.model_validate(opp), meta=_meta(request))


@router.get(
    "/opportunities/{opportunity_id}/history",
    response_model=PaginatedResponse[OpportunityStageHistoryResponse],
)
async def list_opportunity_history(
    opportunity_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:opportunities:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
) -> PaginatedResponse[OpportunityStageHistoryResponse]:
    items, total = await CRMService(session).list_opportunity_history(
        opportunity_id, page=page, page_size=page_size
    )
    return PaginatedResponse(
        data=[OpportunityStageHistoryResponse.model_validate(h) for h in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


# ------------------------------------------------------------------
# Activities & Overdue Follow-ups
# ------------------------------------------------------------------


@router.post(
    "/activities",
    response_model=APIResponse[ActivityResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_activity(
    payload: ActivityCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:activities:create"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ActivityResponse]:
    act = await CRMService(session).create_activity(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=ActivityResponse.model_validate(act), meta=_meta(request))


@router.get("/activities", response_model=PaginatedResponse[ActivityResponse])
async def list_activities(
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:activities:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
    company_id: UUID | None = None,
    activity_type: str | None = None,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    assigned_employee_id: UUID | None = None,
    lead_id: UUID | None = None,
    opportunity_id: UUID | None = None,
    overdue_only: bool = False,
) -> PaginatedResponse[ActivityResponse]:
    items, total = await CRMService(session).list_activities(
        page=page,
        page_size=page_size,
        company_id=company_id,
        activity_type=activity_type,
        status_filter=status_filter,
        assigned_employee_id=assigned_employee_id,
        lead_id=lead_id,
        opportunity_id=opportunity_id,
        overdue_only=overdue_only,
    )
    return PaginatedResponse(
        data=[ActivityResponse.model_validate(a) for a in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


@router.patch("/activities/{activity_id}", response_model=APIResponse[ActivityResponse])
async def update_activity(
    activity_id: UUID,
    payload: ActivityUpdateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:activities:update"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ActivityResponse]:
    act = await CRMService(session).update_activity(
        activity_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ActivityResponse.model_validate(act), meta=_meta(request))


# ------------------------------------------------------------------
# Employee Reassignment (HR Integration) & Sales Summary
# ------------------------------------------------------------------


@router.post(
    "/employees/reassign-workload",
    response_model=APIResponse[EmployeeWorkloadReassignResponse],
)
async def reassign_employee_workload(
    payload: EmployeeWorkloadReassignRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("crm:leads:assign", "crm:opportunities:update")),
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[EmployeeWorkloadReassignResponse]:
    result = await CRMService(session).reassign_employee_workload(
        payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=result, meta=_meta(request))


@router.get("/companies/{company_id}/summary", response_model=APIResponse[CRMSummaryResponse])
async def get_crm_summary(
    company_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("crm:leads:read", "crm:opportunities:read")),
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    base_currency: Annotated[str | None, Query()] = None,
) -> APIResponse[CRMSummaryResponse]:
    summary = await CRMService(session).get_company_summary(
        company_id, base_currency=base_currency
    )
    return APIResponse(data=summary, meta=_meta(request))
