"""Module 5 Client Operations & Intelligence Schemas."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

# --- Onboarding & Module 6 Handoff ---


class ClientOnboardingInitRequest(BaseModel):
    onboarding_manager_employee_id: UUID | None = None
    required_info_json: dict[str, Any] = Field(default_factory=dict)
    tasks: list[dict[str, Any]] = Field(default_factory=list)


class ClientOnboardingTaskVerifyRequest(BaseModel):
    verification_status: Literal["pending", "completed", "verified", "rejected"]
    notes: str | None = Field(default=None, max_length=500)


class ClientOnboardingProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    client_id: UUID
    onboarding_manager_employee_id: UUID | None
    status: str
    checklist_progress_percent: int
    missing_info_json: list[str]
    handoff_reference: str | None
    handoff_status: str | None
    approved_at: datetime | None
    completed_at: datetime | None


class ClientOnboardingTaskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    profile_id: UUID
    client_id: UUID
    title: str
    category: str
    is_milestone: bool
    is_required: bool
    verification_status: str
    due_date: date | None
    completed_at: datetime | None


# --- Service Relationships ---


class ClientServiceCreateRequest(BaseModel):
    item_type: Literal["service", "product", "package"] = "service"
    external_catalogue_item_id: UUID
    item_code: str = Field(min_length=1, max_length=64)
    item_name: str = Field(min_length=2, max_length=200)
    external_contract_id: UUID | None = None
    owner_employee_id: UUID | None = None
    delivery_team_id: UUID | None = None
    start_date: date
    end_date: date | None = None
    renewal_date: date | None = None
    tier_or_plan: str | None = Field(default=None, max_length=80)
    notes: str | None = None


class ClientServiceTransitionRequest(BaseModel):
    action: Literal["activate", "suspend", "upgrade", "downgrade", "cancel"]
    tier_or_plan: str | None = Field(default=None, max_length=80)
    reason: str = Field(min_length=2, max_length=500)


class ClientServiceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    client_id: UUID
    item_type: str
    external_catalogue_item_id: UUID
    item_code: str
    item_name: str
    external_contract_id: UUID | None
    status: str
    tier_or_plan: str | None
    start_date: date
    end_date: date | None
    renewal_date: date | None
    version: int


# --- Communications, Documents, Notes & Activities ---


class ClientCommunicationCreateRequest(BaseModel):
    related_contact_id: UUID | None = None
    related_service_id: UUID | None = None
    external_project_id: UUID | None = None
    direction: Literal["inbound", "outbound", "internal"] = "outbound"
    channel: Literal["email", "call", "meeting", "message", "note"] = "email"
    subject: str = Field(min_length=2, max_length=240)
    body: str = Field(min_length=1)
    to_email: EmailStr | None = None
    participants_json: list[str] = Field(default_factory=list)
    dispatch_via_outbox: bool = False


class ClientCommunicationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    client_id: UUID
    direction: str
    channel: str
    status: str
    subject: str
    outbox_event_id: UUID | None
    consent_verified: bool
    occurred_at: datetime


class ClientDocumentCreateRequest(BaseModel):
    category: Literal[
        "registration",
        "tax",
        "identity",
        "agreement",
        "compliance",
        "technical",
        "correspondence",
    ]
    title: str = Field(min_length=2, max_length=200)
    file_name: str = Field(min_length=1, max_length=255)
    mime_type: str = Field(default="application/pdf", max_length=120)
    file_size_bytes: int = Field(ge=0)
    expiry_date: date | None = None
    retention_until: date | None = None
    access_level: Literal["standard", "restricted"] = "standard"


class ClientDocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    client_id: UUID
    category: str
    title: str
    file_name: str
    storage_key: str
    mime_type: str
    file_size_bytes: int
    current_version: int
    expiry_date: date | None
    access_level: str
    verification_status: str


class ClientNoteCreateRequest(BaseModel):
    category: str = Field(default="general", max_length=48)
    visibility: Literal["shared_team", "private_internal"] = "shared_team"
    is_pinned: bool = False
    title: str = Field(min_length=2, max_length=200)
    body: str = Field(min_length=1)
    related_contact_id: UUID | None = None
    related_service_id: UUID | None = None
    external_project_id: UUID | None = None


class ClientNoteUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=200)
    body: str | None = Field(default=None, min_length=1)
    is_pinned: bool | None = None


class ClientNoteResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    client_id: UUID
    category: str
    visibility: str
    is_pinned: bool
    title: str
    body: str
    author_id: UUID | None
    created_at: datetime


class ClientActivityCreateRequest(BaseModel):
    activity_type: Literal["task", "follow_up", "meeting", "call", "reminder", "review"] = "task"
    subject: str = Field(min_length=2, max_length=200)
    description: str | None = None
    due_date: date | None = None
    reminder_at: datetime | None = None
    assigned_employee_id: UUID | None = None


class ClientActivityResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    client_id: UUID
    activity_type: str
    subject: str
    due_date: date | None
    assigned_employee_id: UUID | None
    status: str
    completed_at: datetime | None
    outcome: str | None


# --- Health, Feedback, Renewals, Segments, Approvals, Settings, Import ---


class ClientHealthRuleCreateRequest(BaseModel):
    company_id: UUID
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=160)
    data_source: Literal[
        "engagement",
        "service_utilization",
        "support",
        "renewal",
        "satisfaction",
        "financial_verified",
    ]
    weight_percent: Decimal = Field(ge=0, le=100)
    criteria_json: dict[str, Any] = Field(default_factory=dict)


class ClientHealthScoreResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    client_id: UUID
    overall_score: int
    engagement_score: int
    service_score: int
    support_score: int
    renewal_risk_score: int
    satisfaction_score: int
    risk_classification: str
    is_dormant: bool
    escalation_recommended: bool
    contributing_sources_json: list[str]
    explanation_json: dict[str, Any]
    calculated_at: datetime


class ClientFeedbackCreateRequest(BaseModel):
    contact_id: UUID | None = None
    feedback_type: Literal["nps", "csat", "general"] = "csat"
    category: str = Field(default="service", max_length=48)
    rating: int = Field(ge=0, le=10)
    comments: str | None = None
    owner_employee_id: UUID | None = None
    external_survey_id: UUID | None = None


class ClientFeedbackResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    client_id: UUID
    feedback_type: str
    category: str
    rating: int
    comments: str | None
    response_text: str | None
    resolution_status: str
    submitted_at: datetime


class ClientRenewalCreateRequest(BaseModel):
    service_relationship_id: UUID | None = None
    renewal_date: date
    renewal_owner_employee_id: UUID | None = None
    crm_opportunity_id: UUID | None = None
    external_contract_id: UUID | None = None
    churn_risk_level: Literal["low", "medium", "high", "critical"] = "low"


class ClientRenewalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    client_id: UUID
    service_relationship_id: UUID | None
    renewal_date: date
    status: str
    churn_risk_level: str
    churn_reason: str | None


class ClientSegmentCreateRequest(BaseModel):
    company_id: UUID
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=160)
    segmentation_mode: Literal["manual", "rule_based"] = "rule_based"
    rules_json: dict[str, Any] = Field(default_factory=dict)


class ClientApprovalCreateRequest(BaseModel):
    approval_type: Literal[
        "activation",
        "suspension",
        "closure",
        "high_risk",
        "ownership_transfer",
        "sensitive_document",
        "onboarding_completion",
    ]
    payload_json: dict[str, Any] = Field(default_factory=dict)


class ClientApprovalDecisionRequest(BaseModel):
    decision: Literal["approved", "rejected"]
    decision_reason: str = Field(min_length=2, max_length=500)


class ClientApprovalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    client_id: UUID
    approval_type: str
    requested_by: UUID
    approver_user_id: UUID | None
    status: str
    decision_reason: str | None
    decided_at: datetime | None


class ClientBulkImportRequest(BaseModel):
    company_id: UUID
    csv_content: str = Field(min_length=5)
    preview_only: bool = False
    skip_duplicates: bool = True


class ClientImportExportJobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    job_type: str
    status: str
    total_rows: int
    processed_rows: int
    error_rows: int
    errors_json: list[dict[str, Any]]
    duplicate_suggestions_json: list[dict[str, Any]]
    created_at: datetime


class ClientSettingsUpsertRequest(BaseModel):
    number_prefix: str = Field(default="CLI", min_length=2, max_length=24)
    dormant_after_days: int = Field(default=60, ge=7, le=365)
    default_visibility_scope: Literal["company", "team", "owner"] = "company"
    classifications_json: list[str] = Field(default_factory=list)
    contact_roles_json: list[str] = Field(default_factory=list)
    document_categories_json: list[str] = Field(default_factory=list)
    custom_fields_schema_json: dict[str, Any] = Field(default_factory=dict)
