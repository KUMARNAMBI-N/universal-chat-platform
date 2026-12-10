from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

EmploymentStatus = Literal[
    "draft", "active", "on_leave", "suspended", "notice_period", "terminated"
]
EmploymentType = Literal["full_time", "part_time", "contract", "intern", "consultant"]
VerificationStatus = Literal["pending", "verified", "rejected"]


# --- Employees ---


class EmployeeCreateRequest(BaseModel):
    company_id: UUID
    employee_number: str = Field(
        min_length=2, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$"
    )
    user_id: UUID | None = None
    first_name: str = Field(min_length=1, max_length=100)
    middle_name: str | None = Field(default=None, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    display_name: str | None = Field(default=None, max_length=200)
    work_email: EmailStr | None = None
    work_phone: str | None = Field(default=None, max_length=40)
    personal_contact_metadata: dict[str, Any] = Field(default_factory=dict)
    date_of_birth: date | None = None
    gender: str | None = Field(default=None, max_length=32)
    employment_status: Literal["draft", "active"] = "draft"
    employment_type: EmploymentType = "full_time"
    joining_date: date | None = None
    probation_end_date: date | None = None
    confirmation_date: date | None = None
    notice_period_days: int | None = Field(default=None, ge=0, le=365)


class EmployeeUpdateRequest(BaseModel):
    user_id: UUID | None = None
    clear_user_id: bool = False
    first_name: str | None = Field(default=None, min_length=1, max_length=100)
    middle_name: str | None = Field(default=None, max_length=100)
    last_name: str | None = Field(default=None, min_length=1, max_length=100)
    display_name: str | None = Field(default=None, max_length=200)
    work_email: EmailStr | None = None
    work_phone: str | None = Field(default=None, max_length=40)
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


class EmployeeTerminateRequest(BaseModel):
    termination_date: date | None = None
    last_working_date: date | None = None
    reason: str = Field(min_length=2, max_length=500)
    revoke_user_access: bool = True


class EmployeeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    employee_number: str
    user_id: UUID | None
    first_name: str
    middle_name: str | None
    last_name: str
    display_name: str
    work_email: str | None
    work_phone: str | None
    employment_status: str
    employment_type: str
    joining_date: date | None
    probation_end_date: date | None
    confirmation_date: date | None
    notice_period_days: int | None
    last_working_date: date | None
    termination_date: date | None
    version: int
    created_by: UUID | None
    created_at: datetime
    updated_at: datetime


# --- Assignments & History ---


class EmployeeAssignmentCreateRequest(BaseModel):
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
    document_name: str = Field(min_length=2, max_length=255)
    filename: str = Field(min_length=1, max_length=200)
    mime_type: str = Field(min_length=3, max_length=120)
    file_size_bytes: int = Field(ge=1, le=104_857_600)
    expires_at: date | None = None


class EmployeeDocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    employee_id: UUID
    document_type: str
    document_name: str
    storage_key: str
    mime_type: str
    file_size_bytes: int
    uploaded_at: datetime
    expires_at: date | None
    verification_status: str
    verified_by: UUID | None
    verified_at: datetime | None
    uploaded_by: UUID | None
    created_at: datetime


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
