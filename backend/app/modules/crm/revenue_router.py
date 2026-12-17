"""CRM Revenue Router: FX, Deal Ops, Email/Calendar, Targets, Forecasts, Commissions & Reports."""

from datetime import date
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import AuthenticatedPrincipal, require_permissions
from app.core.config import Settings, get_settings
from app.infrastructure.database import get_db_session
from app.modules.crm.ports import ControlledTestExchangeRateProvider
from app.modules.crm.revenue_service import (
    CRMCommunicationsService,
    CRMReportingService,
    CurrencyService,
    OpportunityDealService,
    SequenceAutomationDataService,
    TargetForecastCommissionService,
)
from app.modules.crm.schemas import OpportunityResponse
from app.modules.crm.schemas_revenue import (
    AutomationRuleCreateRequest,
    BulkCSVImportRequest,
    CalendarConnectionResponse,
    CalendarConnectRequest,
    CalendarEventResponse,
    CalendarEventUpsertRequest,
    CommissionCalculateRequest,
    CommissionCalculationResponse,
    CommissionPeriodCreateRequest,
    CommissionPlanCreateRequest,
    CRMEmailMessageResponse,
    CRMEmailTemplateCreateRequest,
    CRMImportExportJobResponse,
    CRMSendEmailRequest,
    CRMSuppressionRequest,
    ExchangeRateCreateRequest,
    ExchangeRateResponse,
    ForecastGenerateRequest,
    ForecastSnapshotResponse,
    OpportunityCommercialLinkRequest,
    OpportunityCommercialLinkResponse,
    OpportunityLineItemCreateRequest,
    OpportunityLineItemResponse,
    OpportunityMergeRequest,
    OpportunitySplitCreateRequest,
    SalesSequenceCreateRequest,
    SalesTargetCreateRequest,
    SalesTargetResponse,
    SequenceEnrollmentResponse,
    SequenceEnrollRequest,
)
from app.shared.schemas import APIResponse, ResponseMeta

router = APIRouter()


def _meta(request: Request) -> ResponseMeta:
    return ResponseMeta(request_id=getattr(request.state, "request_id", None))


# --- FX / Multi-Currency ---


@router.post(
    "/exchange-rates",
    response_model=APIResponse[ExchangeRateResponse],
    status_code=status.HTTP_201_CREATED,
)
async def set_exchange_rate(
    payload: ExchangeRateCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:currencies:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ExchangeRateResponse]:
    row = await CurrencyService(session).set_rate(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=ExchangeRateResponse.model_validate(row), meta=_meta(request))


@router.post(
    "/exchange-rates/fetch",
    response_model=APIResponse[ExchangeRateResponse],
    status_code=status.HTTP_201_CREATED,
)
async def fetch_exchange_rate(
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:currencies:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    company_id: Annotated[UUID, Query()],
    from_currency: Annotated[str, Query()],
    to_currency: Annotated[str, Query()],
    as_of: Annotated[date | None, Query()] = None,
) -> APIResponse[ExchangeRateResponse]:
    row = await CurrencyService(session, ControlledTestExchangeRateProvider()).fetch_from_provider(
        company_id,
        from_currency=from_currency,
        to_currency=to_currency,
        as_of=as_of or date.today(),
        actor_id=principal.user_id,
    )
    await session.commit()
    return APIResponse(data=ExchangeRateResponse.model_validate(row), meta=_meta(request))


# --- Opportunity Deal Extensions (M7/M8/Splits/Clone/Merge) ---


@router.post(
    "/opportunities/{opportunity_id}/line-items",
    response_model=APIResponse[OpportunityLineItemResponse],
    status_code=status.HTTP_201_CREATED,
)
async def add_opportunity_line_item(
    opportunity_id: UUID,
    payload: OpportunityLineItemCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:opportunities:update"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[OpportunityLineItemResponse]:
    item = await OpportunityDealService(session).add_line_item(
        opportunity_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=OpportunityLineItemResponse.model_validate(item), meta=_meta(request))


@router.post(
    "/opportunities/{opportunity_id}/commercial-links",
    response_model=APIResponse[OpportunityCommercialLinkResponse],
    status_code=status.HTTP_201_CREATED,
)
async def link_commercial_document(
    opportunity_id: UUID,
    payload: OpportunityCommercialLinkRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:opportunities:update"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[OpportunityCommercialLinkResponse]:
    link = await OpportunityDealService(session).link_commercial_document(
        opportunity_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(
        data=OpportunityCommercialLinkResponse.model_validate(link), meta=_meta(request)
    )


@router.post("/opportunities/{opportunity_id}/splits", status_code=status.HTTP_201_CREATED)
async def add_opportunity_split(
    opportunity_id: UUID,
    payload: OpportunitySplitCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:opportunities:update"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[dict[str, str]]:
    sp = await OpportunityDealService(session).add_split(
        opportunity_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data={"split_id": str(sp.id)}, meta=_meta(request))


@router.post(
    "/opportunities/{opportunity_id}/clone",
    response_model=APIResponse[OpportunityResponse],
    status_code=status.HTTP_201_CREATED,
)
async def clone_opportunity(
    opportunity_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:opportunities:create"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    new_number: Annotated[str, Query()],
) -> APIResponse[OpportunityResponse]:
    clone = await OpportunityDealService(session).clone_opportunity(
        opportunity_id, new_number=new_number, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=OpportunityResponse.model_validate(clone), meta=_meta(request))


@router.post("/opportunities/merge", response_model=APIResponse[OpportunityResponse])
async def merge_opportunities(
    payload: OpportunityMergeRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:opportunities:update"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[OpportunityResponse]:
    tgt = await OpportunityDealService(session).merge_opportunities(
        payload, actor_id=principal.user_id
    )
    await session.commit()
    await session.refresh(tgt)
    return APIResponse(data=OpportunityResponse.model_validate(tgt), meta=_meta(request))


# --- Email Integration & Suppression + Calendar Sync ---


@router.post("/emails/templates", status_code=status.HTTP_201_CREATED)
async def create_crm_email_template(
    payload: CRMEmailTemplateCreateRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:emails:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[dict[str, str]]:
    tpl = await CRMCommunicationsService(session).create_email_template(
        payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data={"template_id": str(tpl.id), "code": tpl.code}, meta=_meta(request))


@router.post("/emails/suppress", status_code=status.HTTP_201_CREATED)
async def suppress_crm_email(
    payload: CRMSuppressionRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:emails:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[dict[str, str]]:
    ent = await CRMCommunicationsService(session).suppress_email(
        payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(
        data={"suppression_id": str(ent.id), "email": ent.email}, meta=_meta(request)
    )


@router.post("/emails/send", response_model=APIResponse[CRMEmailMessageResponse])
async def send_crm_email(
    payload: CRMSendEmailRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:emails:send"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[CRMEmailMessageResponse]:
    msg = await CRMCommunicationsService(session, settings).send_email(
        payload, actor_id=principal.user_id
    )
    await session.commit()
    await session.refresh(msg)
    return APIResponse(data=CRMEmailMessageResponse.model_validate(msg), meta=_meta(request))


@router.post(
    "/emails/messages/{message_id}/bounce",
    response_model=APIResponse[CRMEmailMessageResponse],
)
async def record_email_bounce(
    message_id: UUID,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:emails:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    reason: Annotated[str, Query()] = "550 5.1.1 User unknown",
) -> APIResponse[CRMEmailMessageResponse]:
    msg = await CRMCommunicationsService(session).record_bounce(
        message_id, reason=reason, actor_id=principal.user_id
    )
    await session.commit()
    await session.refresh(msg)
    return APIResponse(data=CRMEmailMessageResponse.model_validate(msg), meta=_meta(request))


@router.post("/calendar/connections", response_model=APIResponse[CalendarConnectionResponse])
async def connect_calendar(
    payload: CalendarConnectRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:calendar:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[CalendarConnectionResponse]:
    conn = await CRMCommunicationsService(session, settings).connect_calendar(
        payload, actor_id=principal.user_id
    )
    await session.commit()
    await session.refresh(conn)
    return APIResponse(data=CalendarConnectionResponse.model_validate(conn), meta=_meta(request))


@router.post(
    "/calendar/connections/{connection_id}/disconnect",
    response_model=APIResponse[CalendarConnectionResponse],
)
async def disconnect_calendar(
    connection_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:calendar:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[CalendarConnectionResponse]:
    conn = await CRMCommunicationsService(session).disconnect_calendar(
        connection_id, actor_id=principal.user_id
    )
    await session.commit()
    await session.refresh(conn)
    return APIResponse(data=CalendarConnectionResponse.model_validate(conn), meta=_meta(request))


@router.post("/calendar/events", response_model=APIResponse[CalendarEventResponse])
async def sync_calendar_event(
    payload: CalendarEventUpsertRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:calendar:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[CalendarEventResponse]:
    evt = await CRMCommunicationsService(session, settings).sync_calendar_event(
        payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=CalendarEventResponse.model_validate(evt), meta=_meta(request))


# --- Targets, Forecasts & Commissions ---


@router.post(
    "/targets",
    response_model=APIResponse[SalesTargetResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_sales_target(
    payload: SalesTargetCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:targets:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[SalesTargetResponse]:
    tgt = await TargetForecastCommissionService(session).create_target(
        payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=SalesTargetResponse.model_validate(tgt), meta=_meta(request))


@router.post(
    "/forecasts/snapshot",
    response_model=APIResponse[ForecastSnapshotResponse],
    status_code=status.HTTP_201_CREATED,
)
async def generate_forecast_snapshot(
    payload: ForecastGenerateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:forecasts:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ForecastSnapshotResponse]:
    snap = await TargetForecastCommissionService(session).generate_forecast_snapshot(
        payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ForecastSnapshotResponse.model_validate(snap), meta=_meta(request))


@router.post("/commissions/plans", status_code=status.HTTP_201_CREATED)
async def create_commission_plan(
    payload: CommissionPlanCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:commissions:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[dict[str, str]]:
    plan = await TargetForecastCommissionService(session).create_commission_plan(
        payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data={"plan_id": str(plan.id), "code": plan.code}, meta=_meta(request))


@router.post("/commissions/periods", status_code=status.HTTP_201_CREATED)
async def create_commission_period(
    payload: CommissionPeriodCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:commissions:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[dict[str, str]]:
    period = await TargetForecastCommissionService(session).create_commission_period(
        payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(
        data={"period_id": str(period.id), "period_code": period.period_code}, meta=_meta(request)
    )


@router.post(
    "/commissions/periods/{period_id}/calculate",
    response_model=APIResponse[list[CommissionCalculationResponse]],
)
async def calculate_commissions(
    period_id: UUID,
    payload: CommissionCalculateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:commissions:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[list[CommissionCalculationResponse]]:
    rows = await TargetForecastCommissionService(session).calculate_commissions(
        period_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(
        data=[CommissionCalculationResponse.model_validate(r) for r in rows], meta=_meta(request)
    )


@router.post(
    "/commissions/periods/{period_id}/finalize", response_model=APIResponse[dict[str, Any]]
)
async def finalize_commissions(
    period_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:commissions:approve"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[dict[str, Any]]:
    batch = await TargetForecastCommissionService(session).finalize_commission_period(
        period_id, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=batch, meta=_meta(request))


# --- Sales Sequences, Automation, Bulk Import/Export & Reporting ---


@router.post("/sequences", status_code=status.HTTP_201_CREATED)
async def create_sequence(
    payload: SalesSequenceCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:sequences:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[dict[str, str]]:
    seq = await SequenceAutomationDataService(session).create_sequence(
        payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data={"sequence_id": str(seq.id), "code": seq.code}, meta=_meta(request))


@router.post(
    "/sequences/{sequence_id}/enroll",
    response_model=APIResponse[SequenceEnrollmentResponse],
    status_code=status.HTTP_201_CREATED,
)
async def enroll_sequence(
    sequence_id: UUID,
    payload: SequenceEnrollRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:sequences:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[SequenceEnrollmentResponse]:
    enr = await SequenceAutomationDataService(session).enroll_in_sequence(
        sequence_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=SequenceEnrollmentResponse.model_validate(enr), meta=_meta(request))


@router.post("/automation/rules", status_code=status.HTTP_201_CREATED)
async def create_automation_rule(
    payload: AutomationRuleCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:automation:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[dict[str, str]]:
    rule = await SequenceAutomationDataService(session).create_automation_rule(
        payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data={"rule_id": str(rule.id), "code": rule.code}, meta=_meta(request))


@router.post("/data/import-csv", response_model=APIResponse[CRMImportExportJobResponse])
async def import_csv_records(
    payload: BulkCSVImportRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:data:import"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[CRMImportExportJobResponse]:
    job = await SequenceAutomationDataService(session).run_bulk_csv_import(
        payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=CRMImportExportJobResponse.model_validate(job), meta=_meta(request))


@router.get("/data/export-leads", response_model=APIResponse[dict[str, Any]])
async def export_leads_csv(
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:data:export"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    company_id: Annotated[UUID, Query()],
    include_sensitive: Annotated[bool, Query()] = False,
) -> APIResponse[dict[str, Any]]:
    # Restrict sensitive PII field export unless caller holds crm:contacts:sensitive_read
    from app.core.exceptions import ForbiddenError
    from app.modules.identity.service import RBACService

    if include_sensitive:
        _, perms = await RBACService(session).get_user_roles_and_permissions(
            user_id=principal.user_id, scope="internal", tenant_id=None
        )
        if "crm:contacts:sensitive_read" not in perms:
            raise ForbiddenError(
                "Permission 'crm:contacts:sensitive_read' required for PII export."
            )
    out = await SequenceAutomationDataService(session).export_leads_csv(
        company_id=company_id, include_sensitive=include_sensitive, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=out, meta=_meta(request))


@router.get("/reports/operational", response_model=APIResponse[dict[str, Any]])
async def get_crm_operational_reports(
    request: Request,
    _principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("crm:reports:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    company_id: Annotated[UUID, Query()],
) -> APIResponse[dict[str, Any]]:
    data = await CRMReportingService(session).get_operational_analytics(company_id)
    return APIResponse(data=data, meta=_meta(request))


@router.get("/reports/financial", response_model=APIResponse[dict[str, Any]])
async def get_crm_financial_reports(
    request: Request,
    _principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("crm:reports:financial_read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    company_id: Annotated[UUID, Query()],
    base_currency: Annotated[str, Query()] = "USD",
) -> APIResponse[dict[str, Any]]:
    data = await CRMReportingService(session).get_financial_revenue_analytics(
        company_id, base_currency=base_currency
    )
    return APIResponse(data=data, meta=_meta(request))
