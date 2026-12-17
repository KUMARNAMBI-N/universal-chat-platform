"""CRM Growth Router: Accounts, Contacts, Scoring, Assignment Rules, Campaigns & Territories."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import AuthenticatedPrincipal, require_permissions
from app.infrastructure.database import get_db_session
from app.modules.crm.growth_service import CRMGrowthService
from app.modules.crm.models import Contact
from app.modules.crm.models_growth import LeadScoreHistory
from app.modules.crm.schemas import (
    LeadResponse,
    OpportunityResponse,
    PipelineResponse,
    ProspectResponse,
)
from app.modules.crm.schemas_growth import (
    AccountMergeRequest,
    AccountNoteCreateRequest,
    AccountNoteResponse,
    AccountTeamMemberAddRequest,
    AccountTeamMemberResponse,
    AssignmentRuleCreateRequest,
    AssignmentRuleResponse,
    CampaignAttributionCreateRequest,
    CampaignCreateRequest,
    CampaignMemberAddRequest,
    CampaignResponse,
    ContactMergeRequest,
    ContactRelationshipCreateRequest,
    ContactRelationshipResponse,
    ContactSensitiveResponse,
    LeadDisqualifyOrLostRequest,
    LeadManualScoreAdjustRequest,
    LeadMergeRequest,
    LeadScoreHistoryResponse,
    PipelineCloneRequest,
    SalesTeamCreateRequest,
    SalesTeamMemberAddRequest,
    SalesTeamResponse,
    ScoringRuleCreateRequest,
    ScoringRuleResponse,
    TerritoryAssignEmployeeRequest,
    TerritoryCreateRequest,
    TerritoryResponse,
)
from app.shared.schemas import APIResponse, ResponseMeta

router = APIRouter()


def _meta(request: Request) -> ResponseMeta:
    return ResponseMeta(request_id=getattr(request.state, "request_id", None))


# --- Accounts (Prospects) ---


@router.post(
    "/prospects/{prospect_id}/team",
    response_model=APIResponse[AccountTeamMemberResponse],
    status_code=status.HTTP_201_CREATED,
)
async def add_account_team_member(
    prospect_id: UUID,
    payload: AccountTeamMemberAddRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:prospects:update"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[AccountTeamMemberResponse]:
    m = await CRMGrowthService(session).add_account_team_member(
        prospect_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=AccountTeamMemberResponse.model_validate(m), meta=_meta(request))


@router.post(
    "/prospects/{prospect_id}/notes",
    response_model=APIResponse[AccountNoteResponse],
    status_code=status.HTTP_201_CREATED,
)
async def add_account_note(
    prospect_id: UUID,
    payload: AccountNoteCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:prospects:update"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[AccountNoteResponse]:
    note = await CRMGrowthService(session).add_account_note(
        prospect_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=AccountNoteResponse.model_validate(note), meta=_meta(request))


@router.post("/prospects/merge", response_model=APIResponse[ProspectResponse])
async def merge_accounts(
    payload: AccountMergeRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:prospects:merge"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ProspectResponse]:
    tgt = await CRMGrowthService(session).merge_accounts(payload, actor_id=principal.user_id)
    await session.commit()
    await session.refresh(tgt)
    return APIResponse(data=ProspectResponse.model_validate(tgt), meta=_meta(request))


# --- Contacts ---


@router.get(
    "/contacts/{contact_id}/sensitive", response_model=APIResponse[ContactSensitiveResponse]
)
async def get_contact_sensitive(
    contact_id: UUID,
    request: Request,
    _principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:contacts:sensitive_read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ContactSensitiveResponse]:
    from app.core.exceptions import NotFoundError

    c = await session.get(Contact, contact_id)
    if c is None:
        raise NotFoundError("Contact not found.")
    return APIResponse(data=ContactSensitiveResponse.model_validate(c), meta=_meta(request))


@router.post(
    "/contacts/{contact_id}/relationships",
    response_model=APIResponse[ContactRelationshipResponse],
    status_code=status.HTTP_201_CREATED,
)
async def add_contact_relationship(
    contact_id: UUID,
    payload: ContactRelationshipCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:contacts:update"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ContactRelationshipResponse]:
    rel = await CRMGrowthService(session).add_contact_relationship(
        contact_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ContactRelationshipResponse.model_validate(rel), meta=_meta(request))


@router.post("/contacts/merge", response_model=APIResponse[dict[str, str]])
async def merge_contacts(
    payload: ContactMergeRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:contacts:merge"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[dict[str, str]]:
    tgt = await CRMGrowthService(session).merge_contacts(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data={"merged_into_id": str(tgt.id)}, meta=_meta(request))


# --- Leads Extended: Disqualify, Re-engage, Merge, Scoring & Auto-Assign ---


@router.post("/leads/{lead_id}/disqualify", response_model=APIResponse[LeadResponse])
async def disqualify_lead(
    lead_id: UUID,
    payload: LeadDisqualifyOrLostRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:leads:update"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[LeadResponse]:
    ld = await CRMGrowthService(session).disqualify_or_lose_lead(
        lead_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    await session.refresh(ld)
    return APIResponse(data=LeadResponse.model_validate(ld), meta=_meta(request))


@router.post("/leads/{lead_id}/reengage", response_model=APIResponse[LeadResponse])
async def reengage_lead(
    lead_id: UUID,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:leads:update"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[LeadResponse]:
    ld = await CRMGrowthService(session).reengage_lead(lead_id, actor_id=principal.user_id)
    await session.commit()
    await session.refresh(ld)
    return APIResponse(data=LeadResponse.model_validate(ld), meta=_meta(request))


@router.post("/leads/merge", response_model=APIResponse[LeadResponse])
async def merge_leads(
    payload: LeadMergeRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:leads:merge"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[LeadResponse]:
    ld = await CRMGrowthService(session).merge_leads(payload, actor_id=principal.user_id)
    await session.commit()
    await session.refresh(ld)
    return APIResponse(data=LeadResponse.model_validate(ld), meta=_meta(request))


@router.post(
    "/scoring/rules",
    response_model=APIResponse[ScoringRuleResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_scoring_rule(
    payload: ScoringRuleCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:leads:scoring_manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ScoringRuleResponse]:
    rule = await CRMGrowthService(session).create_scoring_rule(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=ScoringRuleResponse.model_validate(rule), meta=_meta(request))


@router.post("/leads/{lead_id}/score/evaluate", response_model=APIResponse[LeadResponse])
async def evaluate_lead_score(
    lead_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:leads:scoring_manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[LeadResponse]:
    ld = await CRMGrowthService(session).evaluate_lead_score(lead_id, actor_id=principal.user_id)
    await session.commit()
    await session.refresh(ld)
    return APIResponse(data=LeadResponse.model_validate(ld), meta=_meta(request))


@router.post("/leads/{lead_id}/score/adjust", response_model=APIResponse[LeadResponse])
async def adjust_lead_score(
    lead_id: UUID,
    payload: LeadManualScoreAdjustRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:leads:scoring_manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[LeadResponse]:
    ld = await CRMGrowthService(session).adjust_lead_score(
        lead_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    await session.refresh(ld)
    return APIResponse(data=LeadResponse.model_validate(ld), meta=_meta(request))


@router.get(
    "/leads/{lead_id}/score-history", response_model=APIResponse[list[LeadScoreHistoryResponse]]
)
async def list_lead_score_history(
    lead_id: UUID,
    request: Request,
    _principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:leads:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[list[LeadScoreHistoryResponse]]:
    rows = (
        (
            await session.execute(
                select(LeadScoreHistory)
                .where(LeadScoreHistory.lead_id == lead_id)
                .order_by(LeadScoreHistory.changed_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return APIResponse(
        data=[LeadScoreHistoryResponse.model_validate(r) for r in rows], meta=_meta(request)
    )


@router.post(
    "/assignment-rules",
    response_model=APIResponse[AssignmentRuleResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_assignment_rule(
    payload: AssignmentRuleCreateRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:leads:assign"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[AssignmentRuleResponse]:
    rule = await CRMGrowthService(session).create_assignment_rule(
        payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=AssignmentRuleResponse.model_validate(rule), meta=_meta(request))


@router.post("/leads/{lead_id}/auto-assign", response_model=APIResponse[LeadResponse])
async def auto_assign_lead(
    lead_id: UUID,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:leads:assign"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[LeadResponse]:
    ld = await CRMGrowthService(session).auto_assign_lead(lead_id, actor_id=principal.user_id)
    await session.commit()
    await session.refresh(ld)
    return APIResponse(data=LeadResponse.model_validate(ld), meta=_meta(request))


# --- Campaigns & Attribution ---


@router.post(
    "/campaigns",
    response_model=APIResponse[CampaignResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_campaign(
    payload: CampaignCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:campaigns:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[CampaignResponse]:
    c = await CRMGrowthService(session).create_campaign(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=CampaignResponse.model_validate(c), meta=_meta(request))


@router.post("/campaigns/{campaign_id}/members", status_code=status.HTTP_201_CREATED)
async def add_campaign_member(
    campaign_id: UUID,
    payload: CampaignMemberAddRequest,
    request: Request,
    _principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:campaigns:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[dict[str, str]]:
    m = await CRMGrowthService(session).add_campaign_member(campaign_id, payload)
    await session.commit()
    return APIResponse(data={"member_id": str(m.id)}, meta=_meta(request))


@router.post("/campaigns/attributions", status_code=status.HTTP_201_CREATED)
async def record_attribution(
    payload: CampaignAttributionCreateRequest,
    request: Request,
    _principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:campaigns:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[dict[str, str]]:
    attr = await CRMGrowthService(session).record_attribution(payload)
    await session.commit()
    return APIResponse(
        data={"attribution_id": str(attr.id), "model": attr.attribution_model}, meta=_meta(request)
    )


@router.get("/campaigns/{campaign_id}/roi", response_model=APIResponse[dict[str, Any]])
async def get_campaign_roi(
    campaign_id: UUID,
    request: Request,
    _principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:campaigns:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[dict[str, Any]]:
    roi = await CRMGrowthService(session).get_campaign_roi(campaign_id)
    return APIResponse(data=roi, meta=_meta(request))


# --- Territories, Sales Teams & Pipelines Clone/Stalled ---


@router.post(
    "/territories",
    response_model=APIResponse[TerritoryResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_territory(
    payload: TerritoryCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:territories:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[TerritoryResponse]:
    ter = await CRMGrowthService(session).create_territory(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=TerritoryResponse.model_validate(ter), meta=_meta(request))


@router.post("/territories/{territory_id}/assign", status_code=status.HTTP_201_CREATED)
async def assign_employee_territory(
    territory_id: UUID,
    payload: TerritoryAssignEmployeeRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:territories:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[dict[str, str]]:
    row = await CRMGrowthService(session).assign_employee_to_territory(
        territory_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data={"assignment_id": str(row.id)}, meta=_meta(request))


@router.post(
    "/sales-teams",
    response_model=APIResponse[SalesTeamResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_sales_team(
    payload: SalesTeamCreateRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:teams:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[SalesTeamResponse]:
    st = await CRMGrowthService(session).create_sales_team(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=SalesTeamResponse.model_validate(st), meta=_meta(request))


@router.post("/sales-teams/{sales_team_id}/members", status_code=status.HTTP_201_CREATED)
async def add_sales_team_member(
    sales_team_id: UUID,
    payload: SalesTeamMemberAddRequest,
    request: Request,
    _principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:teams:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[dict[str, str]]:
    m = await CRMGrowthService(session).add_sales_team_member(sales_team_id, payload)
    await session.commit()
    return APIResponse(data={"member_id": str(m.id)}, meta=_meta(request))


@router.post("/pipelines/{pipeline_id}/clone", response_model=APIResponse[PipelineResponse])
async def clone_pipeline(
    pipeline_id: UUID,
    payload: PipelineCloneRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:pipelines:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[PipelineResponse]:
    clone = await CRMGrowthService(session).clone_pipeline(
        pipeline_id, new_name=payload.new_name, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=PipelineResponse.model_validate(clone), meta=_meta(request))


@router.get("/opportunities/stalled", response_model=APIResponse[list[OpportunityResponse]])
async def list_stalled_opportunities(
    request: Request,
    _principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:opportunities:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    company_id: Annotated[UUID, Query()],
) -> APIResponse[list[OpportunityResponse]]:
    rows = await CRMGrowthService(session).list_stalled_opportunities(company_id)
    return APIResponse(
        data=[OpportunityResponse.model_validate(o) for o in rows], meta=_meta(request)
    )
