"""Module 4 CRM Growth Schemas: Accounts, Contacts, Scoring, Campaigns, Territories & Teams."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

# --- Accounts & Contacts Extended ---


class AccountTeamMemberAddRequest(BaseModel):
    employee_id: UUID
    team_role: str = Field(default="account_executive", max_length=48)
    access_level: Literal["read", "read_write", "owner"] = "read_write"


class AccountTeamMemberResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    prospect_id: UUID
    employee_id: UUID
    team_role: str
    access_level: str


class AccountNoteCreateRequest(BaseModel):
    contact_id: UUID | None = None
    title: str = Field(min_length=2, max_length=180)
    body: str = Field(min_length=1)
    is_pinned: bool = False


class AccountNoteResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    prospect_id: UUID
    contact_id: UUID | None
    title: str
    body: str
    is_pinned: bool
    created_at: datetime


class AccountMergeRequest(BaseModel):
    source_prospect_id: UUID
    target_prospect_id: UUID
    reason: str = Field(min_length=2, max_length=300)


class ContactRelationshipCreateRequest(BaseModel):
    related_contact_id: UUID
    relationship_type: str = Field(min_length=2, max_length=64)
    notes: str | None = Field(default=None, max_length=300)


class ContactRelationshipResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    contact_id: UUID
    related_contact_id: UUID
    relationship_type: str
    notes: str | None


class ContactSensitiveResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    display_name: str
    email: str | None
    phone: str | None
    additional_phones: list[str]
    additional_emails: list[str]
    sensitive_metadata: dict[str, Any]


class ContactMergeRequest(BaseModel):
    source_contact_id: UUID
    target_contact_id: UUID
    reason: str = Field(min_length=2, max_length=300)


# --- Public Lead Capture, Merge, Disqualification & Scoring ---


class PublicLeadCaptureRequest(BaseModel):
    company_code: str = Field(min_length=2, max_length=64)
    title: str = Field(min_length=2, max_length=200)
    contact_name: str = Field(min_length=1, max_length=160)
    contact_email: EmailStr
    contact_phone: str | None = Field(default=None, max_length=40)
    prospect_name: str | None = Field(default=None, max_length=200)
    source_code: str = Field(default="website", max_length=64)
    campaign_code: str | None = Field(default=None, max_length=64)
    description: str | None = Field(default=None, max_length=2000)


class PublicLeadCaptureResponse(BaseModel):
    lead_number: str
    captured: bool = True


class LeadDisqualifyOrLostRequest(BaseModel):
    status: Literal["unqualified", "archived"]
    reason: str = Field(min_length=2, max_length=300)
    is_lost: bool = False


class LeadMergeRequest(BaseModel):
    source_lead_id: UUID
    target_lead_id: UUID
    reason: str = Field(min_length=2, max_length=300)


class ScoringRuleCreateRequest(BaseModel):
    company_id: UUID
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=160)
    category: Literal[
        "explicit", "demographic", "company_fit", "engagement", "source", "negative"
    ] = "demographic"
    field_name: str = Field(min_length=2, max_length=80)
    operator: Literal["equals", "contains", "gte", "exists"] = "equals"
    expected_value: str = Field(min_length=1, max_length=200)
    points_delta: int = Field(ge=-500, le=500)
    qualification_threshold: int | None = Field(default=None, ge=1)


class ScoringRuleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    code: str
    name: str
    category: str
    field_name: str
    operator: str
    expected_value: str
    points_delta: int
    qualification_threshold: int | None
    is_active: bool


class LeadManualScoreAdjustRequest(BaseModel):
    delta: int = Field(ge=-500, le=500)
    reason: str = Field(min_length=2, max_length=300)


class LeadScoreHistoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    lead_id: UUID
    previous_score: int
    new_score: int
    delta: int
    reason: str
    changed_at: datetime


class AssignmentRuleCreateRequest(BaseModel):
    company_id: UUID
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=160)
    assignment_mode: Literal["round_robin", "rule", "territory"] = "round_robin"
    criteria_json: dict[str, Any] = Field(default_factory=dict)
    candidate_employee_ids: list[UUID] = Field(default_factory=list)
    territory_id: UUID | None = None
    priority_order: int = Field(default=1, ge=1, le=100)


class AssignmentRuleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    code: str
    name: str
    assignment_mode: str
    round_robin_cursor: int
    priority_order: int
    is_active: bool


# --- Campaigns & Attribution ---


class CampaignCreateRequest(BaseModel):
    company_id: UUID
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=200)
    campaign_type: str = Field(default="email", max_length=48)
    objective: str | None = Field(default=None, max_length=300)
    budget_amount: Decimal = Field(default=Decimal("0.00"), ge=0)
    actual_cost: Decimal = Field(default=Decimal("0.00"), ge=0)
    currency: str = Field(default="USD", max_length=12)
    start_date: date | None = None
    end_date: date | None = None
    owner_employee_id: UUID | None = None


class CampaignResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    code: str
    name: str
    campaign_type: str
    status: str
    budget_amount: Decimal
    actual_cost: Decimal
    currency: str
    start_date: date | None
    end_date: date | None


class CampaignMemberAddRequest(BaseModel):
    lead_id: UUID | None = None
    contact_id: UUID | None = None
    response_status: str = Field(default="sent", max_length=32)


class CampaignAttributionCreateRequest(BaseModel):
    campaign_id: UUID
    lead_id: UUID | None = None
    opportunity_id: UUID | None = None
    attribution_model: Literal["first_touch", "last_touch", "multi_touch"] = "multi_touch"
    touch_weight: Decimal = Field(default=Decimal("1.0000"), gt=0, le=1)


# --- Territories & Sales Teams ---


class TerritoryCreateRequest(BaseModel):
    company_id: UUID
    parent_territory_id: UUID | None = None
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=160)
    territory_type: Literal["geographic", "account_based", "hybrid"] = "geographic"
    region_rules: dict[str, Any] = Field(default_factory=dict)
    owner_employee_id: UUID | None = None


class TerritoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    parent_territory_id: UUID | None
    code: str
    name: str
    territory_type: str
    is_active: bool


class TerritoryAssignEmployeeRequest(BaseModel):
    employee_id: UUID
    role_label: str = Field(default="rep", max_length=48)


class SalesTeamCreateRequest(BaseModel):
    company_id: UUID
    org_team_id: UUID | None = None
    territory_id: UUID | None = None
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=160)
    leader_employee_id: UUID | None = None


class SalesTeamResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    org_team_id: UUID | None
    territory_id: UUID | None
    code: str
    name: str
    leader_employee_id: UUID | None
    is_active: bool


class SalesTeamMemberAddRequest(BaseModel):
    employee_id: UUID
    member_role: str = Field(default="rep", max_length=48)


# --- Pipeline Cloning ---


class PipelineCloneRequest(BaseModel):
    new_name: str = Field(min_length=2, max_length=160)
