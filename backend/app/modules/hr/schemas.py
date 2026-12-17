"""Core HR Pydantic v2 schemas: Employee profiles, lifecycle, contracts, documents & approvals."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

EmploymentStatus = Literal[
    "draft",
    "pending_onboarding",
    "active",
    "probation",
    "confirmed",
    "on_leave",
    "suspended",
    "notice_period",
    "terminated",
    "retired",
    "contract_expired",
    "archived",
]
EmploymentType = Literal["full_time", "part_time", "contract", "intern", "consultant"]
ContractType = Literal[
    "permanent", "fixed_term", "temporary", "probationary", "internship", "consultant", "contractor"
]
VerificationStatus = Literal["pending", "verified", "rejected"]


# --- Employees ---


class EmployeeCreateRequest(BaseModel):
    company_id: UUID
    branch_id: UUID | None = None
    tenant_id: UUID | None = None
    employee_number: str | None = Field(
        default=None, min_length=2, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$"
    )
    user_id: UUID | None = None
    first_name: str = Field(min_length=1, max_length=100)
    middle_name: str | None = Field(default=None, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    preferred_name: str | None = Field(default=None, max_length=120)
    display_name: str | None = Field(default=None, max_length=200)
    work_email: EmailStr | None = None
    work_phone: str | None = Field(default=None, max_length=40)
    work_location: str | None = Field(default=None, max_length=160)
    employee_category: str = Field(default="staff", max_length=64)
    address_metadata: dict[str, Any] = Field(default_factory=dict)
    identification_metadata: dict[str, Any] = Field(default_factory=dict)
    personal_contact_metadata: dict[str, Any] = Field(default_factory=dict)
    date_of_birth: date | None = None
    gender: str | None = Field(default=None, max_length=32)
    employment_status: Literal["draft", "pending_onboarding", "probation", "active"] = "draft"
    employment_type: EmploymentType = "full_time"
    joining_date: date | None = None
    probation_end_date: date | None = None
    confirmation_date: date | None = None
    notice_period_days: int | None = Field(default=None, ge=0, le=365)


class EmployeeUpdateRequest(BaseModel):
    user_id: UUID | None = None
    clear_user_id: bool = False
    branch_id: UUID | None = None
    first_name: str | None = Field(default=None, min_length=1, max_length=100)
    middle_name: str | None = Field(default=None, max_length=100)
    last_name: str | None = Field(default=None, min_length=1, max_length=100)
    preferred_name: str | None = Field(default=None, max_length=120)
    display_name: str | None = Field(default=None, max_length=200)
    work_email: EmailStr | None = None
    work_phone: str | None = Field(default=None, max_length=40)
    work_location: str | None = Field(default=None, max_length=160)
    employee_category: str | None = Field(default=None, max_length=64)
    profile_photo_key: str | None = Field(default=None, max_length=512)
    address_metadata: dict[str, Any] | None = None
    identification_metadata: dict[str, Any] | None = None
    personal_contact_metadata: dict[str, Any] | None = None
    date_of_birth: date | None = None
    gender: str | None = Field(default=None, max_length=32)
    employment_type: EmploymentType | None = None
    employment_status: Literal["on_leave", "notice_period"] | None = None
    joining_date: date | None = None
    probation_end_date: date | None = None
    confirmation_date: date | None = None
    notice_period_days: int | None = Field(default=None, ge=0, le=365)
    last_working_date: date | None = None
    expected_version: int | None = Field(default=None, ge=1)


class EmployeeLifecycleRequest(BaseModel):
    effective_date: date | None = None
    reason: str | None = Field(default=None, max_length=500)


class EmployeeTransferPromoteRequest(BaseModel):
    action_type: Literal["transfer", "promotion", "demotion"]
    new_branch_id: UUID | None = None
    new_department_id: UUID | None = None
    new_team_id: UUID | None = None
    new_designation_id: UUID | None = None
    new_job_title: str = Field(min_length=2, max_length=160)
    new_reporting_manager_id: UUID | None = None
    effective_date: date
    reason: str = Field(min_length=2, max_length=500)


class EmployeeTerminateRequest(BaseModel):
    termination_date: date | None = None
    last_working_date: date | None = None
    reason: str = Field(min_length=2, max_length=500)
    revoke_user_access: bool = True


class EmployeeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID | None = None
    company_id: UUID
    branch_id: UUID | None = None
    employee_number: str
    user_id: UUID | None
    first_name: str
    middle_name: str | None
    last_name: str
    preferred_name: str | None = None
    display_name: str
    work_email: str | None
    work_phone: str | None
    work_location: str | None = None
    employee_category: str = "staff"
    employment_status: str
    employment_type: str
    joining_date: date | None
    probation_end_date: date | None
    confirmation_date: date | None
    notice_period_days: int | None
    last_working_date: date | None
    termination_date: date | None
    employment_end_date: date | None = None
    archived_at: datetime | None = None
    version: int
    created_by: UUID | None
    created_at: datetime
    updated_at: datetime


class EmployeeSensitiveProfileResponse(EmployeeResponse):
    address_metadata: dict[str, Any] = Field(default_factory=dict)
    identification_metadata: dict[str, Any] = Field(default_factory=dict)
    personal_contact_metadata: dict[str, Any] = Field(default_factory=dict)
    date_of_birth: date | None = None
    gender: str | None = None


# --- Assignments & History ---


class EmployeeAssignmentCreateRequest(BaseModel):
    branch_id: UUID | None = None
    assignment_type: Literal["primary", "secondary"] = "primary"
    job_title: str = Field(min_length=2, max_length=160)
    department_id: UUID | None = None
    team_id: UUID | None = None
    designation_id: UUID | None = None
    reporting_manager_id: UUID | None = None
    employment_type: EmploymentType = "full_time"
    employment_status: EmploymentStatus = "active"
    effective_start_date: date
    effective_end_date: date | None = None
    change_reason: str = Field(min_length=2, max_length=500)


class EmployeeAssignmentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    employee_id: UUID
    company_id: UUID
    branch_id: UUID | None = None
    assignment_type: str = "primary"
    job_title: str
    department_id: UUID | None
    team_id: UUID | None
    designation_id: UUID | None
    reporting_manager_id: UUID | None
    employment_type: str
    employment_status: str
    effective_start_date: date
    effective_end_date: date | None
    is_current: bool
    change_reason: str | None
    changed_by: UUID | None
    created_at: datetime
    updated_at: datetime


class EmployeeHistoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    employee_id: UUID
    company_id: UUID
    event_type: str
    effective_date: date
    previous_values: dict[str, Any]
    new_values: dict[str, Any]
    reason: str | None
    changed_by: UUID | None
    created_at: datetime


# --- Reporting ---


class ReportingUpdateRequest(BaseModel):
    manager_id: UUID
    effective_start_date: date | None = None
    reason: str = Field(min_length=2, max_length=500)


class ReportingRelationshipResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    employee_id: UUID
    manager_id: UUID
    effective_start_date: date
    effective_end_date: date | None
    is_current: bool
    reason: str | None
    changed_by: UUID | None
    created_at: datetime


class EmployeeReportingSummaryResponse(BaseModel):
    employee_id: UUID
    current_manager_id: UUID | None
    history: list[ReportingRelationshipResponse]


# --- Documents ---


class EmployeeDocumentCreateRequest(BaseModel):
    document_type: str = Field(min_length=2, max_length=64)
    category: str = Field(default="general", min_length=2, max_length=64)
    document_name: str = Field(min_length=2, max_length=255)
    filename: str = Field(min_length=1, max_length=200)
    mime_type: str = Field(min_length=3, max_length=120)
    file_size_bytes: int = Field(ge=1, le=104_857_600)
    parent_document_id: UUID | None = None
    expires_at: date | None = None
    retention_until: date | None = None


class EmployeeDocumentVerifyRequest(BaseModel):
    status: Literal["verified", "rejected"]
    rejection_reason: str | None = Field(default=None, max_length=500)


class EmployeeDocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    employee_id: UUID
    document_type: str
    category: str = "general"
    document_name: str
    storage_key: str
    mime_type: str
    file_size_bytes: int
    version_number: int = 1
    parent_document_id: UUID | None = None
    uploaded_at: datetime
    expires_at: date | None
    retention_until: date | None = None
    verification_status: str
    rejection_reason: str | None = None
    verified_by: UUID | None
    verified_at: datetime | None
    uploaded_by: UUID | None
    created_at: datetime


class DocumentPresignedUrlResponse(BaseModel):
    object_key: str
    url: str
    expires_in_seconds: int
    method: Literal["PUT", "GET"]


# --- Emergency Contacts ---


class EmergencyContactCreateRequest(BaseModel):
    contact_name: str = Field(min_length=2, max_length=160)
    relationship: str = Field(min_length=2, max_length=80)
    phone: str = Field(min_length=5, max_length=40)
    email: EmailStr | None = None
    is_primary: bool = False


class EmergencyContactUpdateRequest(BaseModel):
    contact_name: str | None = Field(default=None, min_length=2, max_length=160)
    relationship: str | None = Field(default=None, min_length=2, max_length=80)
    phone: str | None = Field(default=None, min_length=5, max_length=40)
    email: EmailStr | None = None
    is_primary: bool | None = None


class EmergencyContactResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    employee_id: UUID
    contact_name: str
    relationship: str
    phone: str
    email: str | None
    is_primary: bool
    created_at: datetime
    updated_at: datetime


# --- Employment Contracts ---


class EmploymentContractCreateRequest(BaseModel):
    employee_id: UUID
    contract_number: str = Field(min_length=2, max_length=64)
    contract_type: ContractType
    start_date: date
    end_date: date | None = None
    probation_end_date: date | None = None
    notice_period_days: int = Field(default=30, ge=0, le=365)
    work_location: str | None = Field(default=None, max_length=160)
    base_salary: Decimal = Field(default=Decimal("0.00"), ge=0)
    currency: str = Field(default="USD", min_length=3, max_length=12)
    terms_json: dict[str, Any] = Field(default_factory=dict)
    document_id: UUID | None = None


class EmploymentContractAmendRequest(BaseModel):
    end_date: date | None = None
    work_location: str | None = Field(default=None, max_length=160)
    base_salary: Decimal | None = Field(default=None, ge=0)
    notice_period_days: int | None = Field(default=None, ge=0, le=365)
    terms_json: dict[str, Any] | None = None
    reason: str = Field(min_length=2, max_length=500)


class EmploymentContractResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    employee_id: UUID
    contract_number: str
    contract_type: str
    status: str
    start_date: date
    end_date: date | None
    probation_end_date: date | None
    notice_period_days: int
    work_location: str | None
    base_salary: Decimal
    currency: str
    terms_json: dict[str, Any]
    document_id: UUID | None
    version: int
    approved_by: UUID | None
    approved_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ContractVersionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    contract_id: UUID
    version_number: int
    change_type: str
    snapshot: dict[str, Any]
    reason: str | None
    changed_by: UUID | None
    created_at: datetime


# --- Centralized Approvals & Announcements ---


class HRApprovalCreateRequest(BaseModel):
    company_id: UUID
    request_type: str = Field(min_length=2, max_length=64)
    resource_type: str = Field(min_length=2, max_length=64)
    resource_id: UUID
    requester_employee_id: UUID | None = None
    approver_user_ids: list[UUID] = Field(min_length=1, max_length=5)
    payload_summary: dict[str, Any] = Field(default_factory=dict)
    due_at: datetime | None = None


class HRApprovalDecisionRequest(BaseModel):
    decision: Literal["approved", "rejected"]
    notes: str | None = Field(default=None, max_length=500)
    delegate_to_user_id: UUID | None = None


class HRApprovalStepResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    step_level: int
    approver_user_id: UUID | None
    delegated_to_user_id: UUID | None
    status: str
    decision_notes: str | None
    decided_by: UUID | None
    decided_at: datetime | None


class HRApprovalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    request_type: str
    resource_type: str
    resource_id: UUID
    requester_user_id: UUID
    status: str
    current_level: int
    total_levels: int
    payload_summary: dict[str, Any]
    due_at: datetime | None
    created_at: datetime


class HRAnnouncementCreateRequest(BaseModel):
    company_id: UUID
    branch_id: UUID | None = None
    department_id: UUID | None = None
    title: str = Field(min_length=2, max_length=200)
    body: str = Field(min_length=2)
    expires_at: datetime | None = None


class HRAnnouncementResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    branch_id: UUID | None
    department_id: UUID | None
    title: str
    body: str
    is_published: bool
    published_at: datetime
    expires_at: datetime | None
