from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

LeadType = Literal["company", "individual"]
LeadStatus = Literal["new", "contacted", "qualified", "unqualified", "converted", "archived"]
LeadRating = Literal["hot", "warm", "cold"]
LeadPriority = Literal["low", "medium", "high", "urgent"]
QualificationStatus = Literal["unqualified", "in_review", "qualified", "disqualified"]
ProspectStatus = Literal["active", "inactive", "archived"]
ContactType = Literal["decision_maker", "influencer", "technical", "billing", "general"]
StageCategory = Literal["open", "won", "lost"]
OpportunityStatus = Literal["open", "won", "lost"]
ActivityType = Literal["call", "meeting", "email", "note", "task", "follow_up"]
ActivityStatus = Literal["open", "completed", "cancelled"]


# --- Lead Sources ---


class LeadSourceCreateRequest(BaseModel):
    company_id: UUID | None = None
    code: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    name: str = Field(min_length=2, max_length=120)


class LeadSourceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID | None
    code: str
    name: str
    is_active: bool
    created_at: datetime


# --- Prospects ---


class ProspectCreateRequest(BaseModel):
    company_id: UUID
    name: str = Field(min_length=2, max_length=200)
    website: str | None = Field(default=None, max_length=255)
    industry: str | None = Field(default=None, max_length=120)
    company_size: str | None = Field(default=None, max_length=64)
    address: str | None = Field(default=None, max_length=255)
    country: str | None = Field(default=None, max_length=80)
    phone: str | None = Field(default=None, max_length=40)
    email: EmailStr | None = None
    source_id: UUID | None = None
    owner_employee_id: UUID | None = None
    parent_prospect_id: UUID | None = None
    account_classification: str = Field(default="standard", max_length=48)
    registration_number: str | None = Field(default=None, max_length=80)
    tax_id: str | None = Field(default=None, max_length=80)
    billing_address: dict[str, Any] = Field(default_factory=dict)
    shipping_address: dict[str, Any] = Field(default_factory=dict)
    additional_phones: list[str] = Field(default_factory=list)
    additional_emails: list[str] = Field(default_factory=list)
    social_profiles: dict[str, str] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)
    custom_fields: dict[str, Any] = Field(default_factory=dict)
    visibility_scope: Literal["company", "team", "owner"] = "company"
    notes: str | None = None


class ProspectUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    website: str | None = Field(default=None, max_length=255)
    industry: str | None = Field(default=None, max_length=120)
    company_size: str | None = Field(default=None, max_length=64)
    address: str | None = Field(default=None, max_length=255)
    country: str | None = Field(default=None, max_length=80)
    phone: str | None = Field(default=None, max_length=40)
    email: EmailStr | None = None
    owner_employee_id: UUID | None = None
    parent_prospect_id: UUID | None = None
    account_classification: str | None = Field(default=None, max_length=48)
    registration_number: str | None = Field(default=None, max_length=80)
    tax_id: str | None = Field(default=None, max_length=80)
    billing_address: dict[str, Any] | None = None
    shipping_address: dict[str, Any] | None = None
    additional_phones: list[str] | None = None
    additional_emails: list[str] | None = None
    social_profiles: dict[str, str] | None = None
    tags: list[str] | None = None
    custom_fields: dict[str, Any] | None = None
    visibility_scope: Literal["company", "team", "owner"] | None = None
    status: ProspectStatus | None = None
    notes: str | None = None
    expected_version: int | None = Field(default=None, ge=1)


class ProspectResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    name: str
    website: str | None
    industry: str | None
    company_size: str | None
    address: str | None
    country: str | None
    phone: str | None
    email: str | None
    source_id: UUID | None
    owner_employee_id: UUID | None
    parent_prospect_id: UUID | None = None
    account_classification: str = "standard"
    registration_number: str | None = None
    tax_id: str | None = None
    tags: list[str] = Field(default_factory=list)
    status: str
    notes: str | None
    version: int
    created_by: UUID | None
    created_at: datetime
    updated_at: datetime


# --- Contacts ---


class ContactCreateRequest(BaseModel):
    company_id: UUID
    prospect_id: UUID | None = None
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    display_name: str | None = Field(default=None, max_length=200)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=40)
    job_title: str | None = Field(default=None, max_length=160)
    contact_type: ContactType = "general"
    decision_authority: str | None = Field(default=None, max_length=48)
    is_primary: bool = False
    additional_phones: list[str] = Field(default_factory=list)
    additional_emails: list[str] = Field(default_factory=list)
    social_profiles: dict[str, str] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)
    custom_fields: dict[str, Any] = Field(default_factory=dict)
    sensitive_metadata: dict[str, Any] = Field(default_factory=dict)
    notes: str | None = None


class ContactUpdateRequest(BaseModel):
    prospect_id: UUID | None = None
    first_name: str | None = Field(default=None, min_length=1, max_length=100)
    last_name: str | None = Field(default=None, min_length=1, max_length=100)
    display_name: str | None = Field(default=None, max_length=200)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=40)
    job_title: str | None = Field(default=None, max_length=160)
    contact_type: ContactType | None = None
    is_primary: bool | None = None
    notes: str | None = None
    status: ProspectStatus | None = None
    expected_version: int | None = Field(default=None, ge=1)


class ContactResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    prospect_id: UUID | None
    first_name: str
    last_name: str
    display_name: str
    email: str | None
    phone: str | None
    job_title: str | None
    contact_type: str
    is_primary: bool
    notes: str | None
    status: str
    version: int
    created_by: UUID | None
    created_at: datetime
    updated_at: datetime


# --- Leads ---


class LeadCreateRequest(BaseModel):
    company_id: UUID
    lead_number: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
    title: str = Field(min_length=2, max_length=200)
    lead_type: LeadType = "company"
    contact_name: str | None = Field(default=None, max_length=160)
    contact_email: EmailStr | None = None
    contact_phone: str | None = Field(default=None, max_length=40)
    prospect_name: str | None = Field(default=None, max_length=200)
    source_id: UUID | None = None
    rating: LeadRating | None = None
    priority: LeadPriority = "medium"
    industry: str | None = Field(default=None, max_length=120)
    estimated_value: Decimal | None = Field(default=None, ge=0)
    currency: str = Field(default="USD", min_length=3, max_length=12)
    assigned_employee_id: UUID | None = None
    qualification_status: QualificationStatus = "unqualified"
    next_follow_up_date: date | None = None
    description: str | None = None


class LeadUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=200)
    lead_type: LeadType | None = None
    contact_name: str | None = Field(default=None, max_length=160)
    contact_email: EmailStr | None = None
    contact_phone: str | None = Field(default=None, max_length=40)
    prospect_name: str | None = Field(default=None, max_length=200)
    source_id: UUID | None = None
    status: Literal["new", "contacted", "qualified", "unqualified", "archived"] | None = None
    rating: LeadRating | None = None
    priority: LeadPriority | None = None
    industry: str | None = Field(default=None, max_length=120)
    estimated_value: Decimal | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, min_length=3, max_length=12)
    qualification_status: QualificationStatus | None = None
    next_follow_up_date: date | None = None
    description: str | None = None
    expected_version: int | None = Field(default=None, ge=1)


class LeadAssignRequest(BaseModel):
    assigned_employee_id: UUID
    reason: str = Field(min_length=2, max_length=500)


class LeadConvertRequest(BaseModel):
    idempotency_key: str | None = Field(default=None, min_length=4, max_length=120)
    existing_prospect_id: UUID | None = None
    prospect_name: str | None = Field(default=None, min_length=2, max_length=200)
    create_contact: bool = True
    contact_first_name: str | None = Field(default=None, min_length=1, max_length=100)
    contact_last_name: str | None = Field(default=None, min_length=1, max_length=100)
    create_opportunity: bool = True
    opportunity_number: str | None = Field(default=None, min_length=2, max_length=64)
    opportunity_title: str | None = Field(default=None, min_length=2, max_length=200)
    pipeline_id: UUID | None = None
    stage_id: UUID | None = None
    owner_employee_id: UUID | None = None


class LeadResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    lead_number: str
    title: str
    lead_type: str
    contact_name: str | None
    contact_email: str | None
    contact_phone: str | None
    prospect_name: str | None
    source_id: UUID | None
    status: str
    rating: str | None
    priority: str
    industry: str | None
    estimated_value: Decimal | None
    currency: str
    assigned_employee_id: UUID | None
    qualification_status: str
    next_follow_up_date: date | None
    description: str | None
    lead_score: int = 0
    lead_grade: str | None = None
    campaign_id: UUID | None = None
    territory_id: UUID | None = None
    capture_channel: str = "manual"
    converted_at: datetime | None
    converted_by: UUID | None
    converted_prospect_id: UUID | None
    converted_contact_id: UUID | None
    converted_opportunity_id: UUID | None
    version: int
    created_by: UUID | None
    created_at: datetime
    updated_at: datetime


class LeadAssignmentHistoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    lead_id: UUID
    previous_employee_id: UUID | None
    assigned_employee_id: UUID | None
    reason: str | None
    assigned_by: UUID | None
    assigned_at: datetime


class LeadConversionResponse(BaseModel):
    lead: LeadResponse
    prospect_id: UUID
    contact_id: UUID | None
    opportunity_id: UUID | None
    idempotent_replay: bool = False


# --- Pipelines & Stages ---


class PipelineCreateRequest(BaseModel):
    company_id: UUID
    name: str = Field(min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=500)
    is_default: bool = False


class PipelineUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=500)
    is_default: bool | None = None
    is_active: bool | None = None
    expected_version: int | None = Field(default=None, ge=1)


class PipelineStageCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    stage_order: int = Field(ge=1, le=1000)
    probability_percent: int = Field(ge=0, le=100)
    category: StageCategory = "open"
    required_fields: list[str] = Field(default_factory=list)
    entry_rules: dict[str, Any] = Field(default_factory=dict)
    exit_rules: dict[str, Any] = Field(default_factory=dict)
    stalled_after_days: int = Field(default=14, ge=1, le=365)


class PipelineStageUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    stage_order: int | None = Field(default=None, ge=1, le=1000)
    probability_percent: int | None = Field(default=None, ge=0, le=100)
    category: StageCategory | None = None
    is_active: bool | None = None


class PipelineStageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    pipeline_id: UUID
    name: str
    stage_order: int
    probability_percent: int
    category: str
    is_active: bool
    created_at: datetime


class PipelineResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    name: str
    description: str | None
    is_default: bool
    is_active: bool
    version: int
    created_at: datetime
    updated_at: datetime


# --- Opportunities ---


class OpportunityCreateRequest(BaseModel):
    company_id: UUID
    opportunity_number: str = Field(
        min_length=2, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$"
    )
    title: str = Field(min_length=2, max_length=200)
    prospect_id: UUID
    primary_contact_id: UUID | None = None
    pipeline_id: UUID
    stage_id: UUID
    owner_employee_id: UUID | None = None
    estimated_value: Decimal = Field(default=Decimal("0.00"), ge=0)
    currency: str = Field(default="USD", min_length=3, max_length=12)
    expected_close_date: date | None = None
    probability_percent: int | None = Field(default=None, ge=0, le=100)
    description: str | None = None


class OpportunityUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=200)
    primary_contact_id: UUID | None = None
    owner_employee_id: UUID | None = None
    estimated_value: Decimal | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, min_length=3, max_length=12)
    expected_close_date: date | None = None
    probability_percent: int | None = Field(default=None, ge=0, le=100)
    description: str | None = None
    expected_version: int | None = Field(default=None, ge=1)


class OpportunityStageChangeRequest(BaseModel):
    stage_id: UUID
    pipeline_id: UUID | None = None
    probability_percent: int | None = Field(default=None, ge=0, le=100)
    win_loss_reason: str | None = Field(default=None, max_length=500)
    reason: str = Field(min_length=2, max_length=500)
    expected_version: int | None = Field(default=None, ge=1)


class OpportunityResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    opportunity_number: str
    title: str
    prospect_id: UUID
    primary_contact_id: UUID | None
    pipeline_id: UUID
    stage_id: UUID
    owner_employee_id: UUID | None
    estimated_value: Decimal
    currency: str
    base_currency: str = "USD"
    normalized_value: Decimal | None = None
    exchange_rate_used: Decimal = Decimal("1.000000")
    forecast_category: str = "pipeline"
    expected_close_date: date | None
    probability_percent: int
    weighted_value: Decimal
    status: str
    win_loss_reason: str | None
    closed_at: datetime | None
    description: str | None
    version: int
    created_by: UUID | None
    created_at: datetime
    updated_at: datetime


class OpportunityStageHistoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    opportunity_id: UUID
    from_pipeline_id: UUID | None
    to_pipeline_id: UUID
    from_stage_id: UUID | None
    to_stage_id: UUID
    from_probability: int | None
    to_probability: int
    reason: str | None
    changed_by: UUID | None
    changed_at: datetime


# --- Activities ---


class ActivityCreateRequest(BaseModel):
    company_id: UUID
    activity_type: ActivityType
    subject: str = Field(min_length=2, max_length=200)
    description: str | None = None
    due_date: date | None = None
    start_time: datetime | None = None
    end_time: datetime | None = None
    assigned_employee_id: UUID | None = None
    lead_id: UUID | None = None
    contact_id: UUID | None = None
    prospect_id: UUID | None = None
    opportunity_id: UUID | None = None


class ActivityUpdateRequest(BaseModel):
    subject: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = None
    due_date: date | None = None
    start_time: datetime | None = None
    end_time: datetime | None = None
    assigned_employee_id: UUID | None = None
    status: ActivityStatus | None = None
    outcome: str | None = Field(default=None, max_length=500)


class ActivityResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    activity_type: str
    subject: str
    description: str | None
    due_date: date | None
    start_time: datetime | None
    end_time: datetime | None
    assigned_employee_id: UUID | None
    lead_id: UUID | None
    contact_id: UUID | None
    prospect_id: UUID | None
    opportunity_id: UUID | None
    status: str
    completed_at: datetime | None
    outcome: str | None
    created_by: UUID | None
    created_at: datetime
    updated_at: datetime


# --- Bulk Reassignment (HR Termination Integration) & Summary ---


class EmployeeWorkloadReassignRequest(BaseModel):
    company_id: UUID
    from_employee_id: UUID
    to_employee_id: UUID
    reason: str = Field(min_length=2, max_length=500)


class EmployeeWorkloadReassignResponse(BaseModel):
    reassigned_leads: int
    reassigned_opportunities: int
    reassigned_activities: int


class CRMSummaryResponse(BaseModel):
    company_id: UUID
    total_leads: int
    open_leads: int
    converted_leads: int
    total_prospects: int
    open_opportunities: int
    won_opportunities: int
    lost_opportunities: int
    total_pipeline_value: Decimal
    weighted_pipeline_value: Decimal
    base_currency: str = "USD"
    currency_breakdown: dict[str, Decimal] = Field(default_factory=dict)
    overdue_activities: int
