"""Module 4 CRM Revenue Schemas: Deals, Comms, FX, Targets, Forecasts, Commissions & Import."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

# --- Opportunity Extensions ---


class OpportunityLineItemCreateRequest(BaseModel):
    item_type: Literal["product", "service"] = "service"
    external_item_id: UUID
    item_code: str = Field(min_length=1, max_length=64)
    item_name: str = Field(min_length=2, max_length=200)
    quantity: Decimal = Field(default=Decimal("1.00"), gt=0)
    unit_price: Decimal = Field(ge=0)
    discount_percent: Decimal = Field(default=Decimal("0.00"), ge=0, le=100)
    tax_rate_percent: Decimal = Field(default=Decimal("0.00"), ge=0, le=100)
    currency: str = Field(default="USD", max_length=12)
    sync_opportunity_amount: bool = True


class OpportunityLineItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    opportunity_id: UUID
    item_type: str
    external_item_id: UUID
    item_code: str
    item_name: str
    quantity: Decimal
    unit_price: Decimal
    line_total: Decimal
    currency: str


class OpportunityCommercialLinkRequest(BaseModel):
    doc_type: Literal["quote", "proposal", "contract"]
    external_doc_id: UUID
    doc_reference: str = Field(min_length=2, max_length=80)
    version_number: int = Field(default=1, ge=1)
    commercial_status: str = Field(default="draft", max_length=32)
    approval_status: str = Field(default="pending", max_length=32)
    commercial_value: Decimal = Field(default=Decimal("0.00"), ge=0)
    currency: str = Field(default="USD", max_length=12)


class OpportunityCommercialLinkResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    opportunity_id: UUID
    doc_type: str
    external_doc_id: UUID
    doc_reference: str
    version_number: int
    commercial_status: str
    approval_status: str
    commercial_value: Decimal
    currency: str


class OpportunitySplitCreateRequest(BaseModel):
    employee_id: UUID
    split_percent: Decimal = Field(gt=0, le=100)
    split_type: Literal["revenue", "overlay"] = "revenue"


class OpportunityMergeRequest(BaseModel):
    source_opportunity_id: UUID
    target_opportunity_id: UUID
    reason: str = Field(min_length=2, max_length=300)


# --- Exchange Rates & Multi-Currency ---


class ExchangeRateCreateRequest(BaseModel):
    company_id: UUID
    from_currency: str = Field(min_length=3, max_length=12)
    to_currency: str = Field(min_length=3, max_length=12)
    rate: Decimal = Field(gt=0)
    rate_date: date
    effective_from: date
    effective_to: date | None = None
    source: str = Field(default="manual", max_length=48)


class ExchangeRateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    from_currency: str
    to_currency: str
    rate: Decimal
    rate_date: date
    source: str


# --- Email Integration & Suppression ---


class CRMEmailTemplateCreateRequest(BaseModel):
    company_id: UUID
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=160)
    subject_template: str = Field(min_length=2, max_length=300)
    body_html: str = Field(min_length=1)
    body_text: str = Field(min_length=1)


class CRMSendEmailRequest(BaseModel):
    company_id: UUID
    to_email: EmailStr
    from_email: EmailStr | None = None
    template_code: str | None = None
    variables: dict[str, Any] = Field(default_factory=dict)
    subject: str | None = Field(default=None, max_length=300)
    body_text: str | None = None
    body_html: str | None = None
    thread_id: str | None = Field(default=None, max_length=120)
    prospect_id: UUID | None = None
    contact_id: UUID | None = None
    lead_id: UUID | None = None
    opportunity_id: UUID | None = None


class CRMEmailMessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    direction: str
    thread_id: str
    message_id: str
    to_email: str
    from_email: str
    subject: str
    delivery_status: str
    outbox_event_id: UUID | None
    bounce_reason: str | None
    created_at: datetime


class CRMSuppressionRequest(BaseModel):
    company_id: UUID
    email: EmailStr
    reason: Literal["unsubscribed", "opted_out", "hard_bounce", "spam_complaint"] = "unsubscribed"


# --- Calendar Integration ---


class CalendarConnectRequest(BaseModel):
    company_id: UUID
    employee_id: UUID
    provider: Literal["google", "microsoft", "controlled_test"] = "controlled_test"
    account_email: EmailStr
    access_token: str = Field(min_length=4)
    refresh_token: str | None = None


class CalendarConnectionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    employee_id: UUID
    provider: str
    account_email: str
    status: str
    sync_cursor: str | None
    last_synced_at: datetime | None


class CalendarEventUpsertRequest(BaseModel):
    connection_id: UUID
    activity_id: UUID | None = None
    title: str = Field(min_length=2, max_length=200)
    start_time: datetime
    end_time: datetime
    attendees: list[EmailStr] = Field(default_factory=list)
    description: str | None = None


class CalendarEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    connection_id: UUID
    external_event_id: str
    title: str
    start_time: datetime
    end_time: datetime
    meeting_link: str | None
    sync_status: str


# --- Targets, Forecasts & Commissions ---


class SalesTargetCreateRequest(BaseModel):
    company_id: UUID
    target_scope: Literal["employee", "team", "territory"]
    employee_id: UUID | None = None
    sales_team_id: UUID | None = None
    territory_id: UUID | None = None
    period_type: Literal["monthly", "quarterly", "annual"] = "quarterly"
    period_start: date
    period_end: date
    target_amount: Decimal = Field(gt=0)
    currency: str = Field(default="USD", max_length=12)


class SalesTargetResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    target_scope: str
    period_type: str
    period_start: date
    period_end: date
    target_amount: Decimal
    currency: str


class ForecastGenerateRequest(BaseModel):
    company_id: UUID
    period_start: date
    period_end: date
    reporting_currency: str = Field(default="USD", max_length=12)
    adjusted_commit_amount: Decimal | None = Field(default=None, ge=0)
    adjustment_reason: str | None = Field(default=None, max_length=300)


class ForecastSnapshotResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    period_start: date
    period_end: date
    reporting_currency: str
    pipeline_amount: Decimal
    best_case_amount: Decimal
    commit_amount: Decimal
    weighted_amount: Decimal
    won_amount: Decimal
    target_amount: Decimal
    adjusted_commit_amount: Decimal | None
    snapshot_at: datetime


class CommissionPlanCreateRequest(BaseModel):
    company_id: UUID
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=160)
    basis: Literal["revenue", "margin"] = "revenue"
    tiers_json: list[dict[str, Any]] = Field(default_factory=list)
    default_rate_percent: Decimal = Field(default=Decimal("5.000"), ge=0, le=100)
    currency: str = Field(default="USD", max_length=12)


class CommissionPeriodCreateRequest(BaseModel):
    company_id: UUID
    period_code: str = Field(min_length=3, max_length=48)
    start_date: date
    end_date: date
    reporting_currency: str = Field(default="USD", max_length=12)


class CommissionCalculateRequest(BaseModel):
    plan_id: UUID
    clawback_amount: Decimal = Field(default=Decimal("0.00"), ge=0)


class CommissionCalculationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    period_id: UUID
    plan_id: UUID
    employee_id: UUID
    eligible_revenue: Decimal
    commission_rate_percent: Decimal
    commission_amount: Decimal
    clawback_amount: Decimal
    net_commission: Decimal
    currency: str
    status: str
    payout_status: str


# --- Sales Sequences, Automation & Import/Export ---


class SequenceStepInput(BaseModel):
    step_order: int = Field(ge=1, le=50)
    step_type: Literal["email", "task", "call", "wait"]
    wait_days: int = Field(default=1, ge=0, le=90)
    template_id: UUID | None = None
    subject_or_title: str | None = Field(default=None, max_length=200)


class SalesSequenceCreateRequest(BaseModel):
    company_id: UUID
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=160)
    business_days_only: bool = True
    steps: list[SequenceStepInput] = Field(min_length=1)


class SequenceEnrollRequest(BaseModel):
    lead_id: UUID | None = None
    contact_id: UUID | None = None


class SequenceEnrollmentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    sequence_id: UUID
    lead_id: UUID | None
    contact_id: UUID | None
    current_step_order: int
    status: str
    next_run_at: datetime | None


class AutomationRuleCreateRequest(BaseModel):
    company_id: UUID
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=160)
    trigger_event: str = Field(min_length=2, max_length=64)
    conditions_json: dict[str, Any] = Field(default_factory=dict)
    action_type: Literal["create_task", "update_score", "flag_stalled"] = "create_task"
    action_config: dict[str, Any] = Field(default_factory=dict)


class BulkCSVImportRequest(BaseModel):
    company_id: UUID
    entity_type: Literal["leads", "contacts"] = "leads"
    csv_content: str = Field(min_length=5)
    preview_only: bool = False
    skip_duplicates: bool = True


class CRMImportExportJobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    job_type: str
    entity_type: str
    status: str
    total_rows: int
    processed_rows: int
    error_rows: int
    errors_json: list[dict[str, Any]]
    created_at: datetime
