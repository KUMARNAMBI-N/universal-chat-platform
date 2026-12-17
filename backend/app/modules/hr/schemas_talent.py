"""Recruitment, Onboarding, Offboarding, Performance & Learning Pydantic v2 schemas."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

# --- Recruitment / ATS ---


class RequisitionCreateRequest(BaseModel):
    company_id: UUID
    branch_id: UUID | None = None
    department_id: UUID | None = None
    designation_id: UUID | None = None
    hiring_manager_id: UUID | None = None
    requisition_code: str = Field(min_length=2, max_length=64)
    title: str = Field(min_length=2, max_length=200)
    employment_type: Literal["full_time", "part_time", "contract", "intern", "consultant"] = (
        "full_time"
    )
    headcount_requested: int = Field(default=1, ge=1, le=500)
    description: str | None = None
    required_skills: list[str] = Field(default_factory=list)
    min_experience_years: int = Field(default=0, ge=0, le=50)
    salary_min: Decimal | None = Field(default=None, ge=0)
    salary_max: Decimal | None = Field(default=None, ge=0)
    currency: str = Field(default="USD", max_length=12)


class RequisitionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    requisition_code: str
    title: str
    employment_type: str
    headcount_requested: int
    headcount_filled: int
    status: str
    published_at: datetime | None
    approved_by: UUID | None
    created_at: datetime


class RecruitmentStageCreateRequest(BaseModel):
    company_id: UUID
    code: str = Field(min_length=2, max_length=48)
    name: str = Field(min_length=2, max_length=120)
    stage_order: int = Field(ge=1, le=100)
    stage_category: Literal["active", "hired", "rejected", "withdrawn"] = "active"


class RecruitmentStageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    code: str
    name: str
    stage_order: int
    stage_category: str
    is_active: bool


class CandidateCreateRequest(BaseModel):
    company_id: UUID
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    email: EmailStr
    phone: str | None = Field(default=None, max_length=40)
    source: str = Field(default="direct", max_length=64)
    skills: list[str] = Field(default_factory=list)
    experience_years: Decimal = Field(default=Decimal("0.0"), ge=0, le=60)
    consent_given: bool = True
    retention_until: date | None = None


class CandidateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    first_name: str
    last_name: str
    email: str
    phone: str | None
    source: str
    skills: list[str]
    experience_years: Decimal
    consent_given: bool
    created_at: datetime


class ApplicationCreateRequest(BaseModel):
    company_id: UUID
    requisition_id: UUID
    candidate_id: UUID
    initial_stage_id: UUID | None = None


class ApplicationMoveStageRequest(BaseModel):
    stage_id: UUID
    notes: str | None = Field(default=None, max_length=500)


class ApplicationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    requisition_id: UUID
    candidate_id: UUID
    current_stage_id: UUID
    status: str
    applied_at: datetime
    hired_at: datetime | None
    stage_history: list[dict[str, Any]]


class InterviewScheduleRequest(BaseModel):
    scheduled_start: datetime
    scheduled_end: datetime
    interview_type: str = Field(default="technical", max_length=48)
    panel_employee_ids: list[UUID] = Field(default_factory=list)


class InterviewFeedbackRequest(BaseModel):
    feedback_summary: str = Field(min_length=2)
    assessment_score: Decimal = Field(ge=0, le=100)
    recommendation: Literal["strong_hire", "hire", "hold", "no_hire"]


class InterviewResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    application_id: UUID
    scheduled_start: datetime
    scheduled_end: datetime
    interview_type: str
    panel_employee_ids: list[str]
    status: str
    assessment_score: Decimal | None
    recommendation: str | None


class JobOfferCreateRequest(BaseModel):
    application_id: UUID
    offered_salary: Decimal = Field(gt=0)
    currency: str = Field(default="USD", max_length=12)
    employment_type: Literal["full_time", "part_time", "contract", "intern", "consultant"] = (
        "full_time"
    )
    proposed_start_date: date
    expires_at: date | None = None
    terms_json: dict[str, Any] = Field(default_factory=dict)


class JobOfferRespondRequest(BaseModel):
    decision: Literal["accepted", "rejected", "withdrawn"]
    create_employee: bool = True
    create_user_account: bool = False
    user_role_id: UUID | None = None


class JobOfferResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    application_id: UUID
    offered_salary: Decimal
    currency: str
    employment_type: str
    proposed_start_date: date
    status: str
    approved_by: UUID | None
    converted_employee_id: UUID | None
    created_at: datetime


# --- Onboarding & Offboarding ---


class OnboardingTaskDef(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    category: Literal[
        "document", "identity", "access", "equipment", "training", "policy", "general"
    ] = "general"
    assigned_role_label: str = "hr"
    due_in_days: int = Field(default=7, ge=1, le=90)
    depends_on_index: int | None = None


class OnboardingTemplateCreateRequest(BaseModel):
    company_id: UUID
    department_id: UUID | None = None
    designation_id: UUID | None = None
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=160)
    tasks: list[OnboardingTaskDef] = Field(min_length=1)


class OnboardingTemplateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    code: str
    name: str
    task_definitions: list[dict[str, Any]]
    is_active: bool


class OnboardingStartRequest(BaseModel):
    employee_id: UUID
    template_id: UUID | None = None
    target_completion_date: date | None = None
    provision_user_account: bool = False
    user_password: str | None = Field(default=None, min_length=10, max_length=128)
    assign_role_id: UUID | None = None


class OnboardingInstanceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    employee_id: UUID
    template_id: UUID | None
    status: str
    target_completion_date: date | None
    manager_approved: bool
    hr_approved: bool
    completed_at: datetime | None


class OnboardingTaskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    instance_id: UUID
    employee_id: UUID
    title: str
    category: str
    depends_on_task_id: UUID | None
    due_date: date | None
    status: str
    completed_at: datetime | None


class OffboardingStartRequest(BaseModel):
    employee_id: UUID
    separation_type: Literal["resignation", "termination", "retirement", "contract_expiry"] = (
        "resignation"
    )
    notice_period_days: int = Field(default=30, ge=0, le=365)
    last_working_day: date
    exit_interview_notes: str | None = None
    extra_tasks: list[str] = Field(default_factory=list)


class OffboardingClearanceRequest(BaseModel):
    clearance_scope: Literal["department", "manager", "payroll", "hr"]
    exit_interview_notes: str | None = None
    revoke_access_and_archive: bool = False


class OffboardingInstanceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    employee_id: UUID
    separation_type: str
    last_working_day: date
    status: str
    department_cleared: bool
    manager_cleared: bool
    payroll_cleared: bool
    hr_cleared: bool
    access_revoked: bool
    completed_at: datetime | None


class OffboardingTaskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    instance_id: UUID
    title: str
    category: str
    status: str
    cleared_at: datetime | None


# --- Performance & Learning ---


class PerformanceCycleCreateRequest(BaseModel):
    company_id: UUID
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=160)
    start_date: date
    end_date: date
    rating_scale: dict[str, Any] = Field(default_factory=lambda: {"min": 1, "max": 5})


class PerformanceCycleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    code: str
    name: str
    start_date: date
    end_date: date
    rating_scale: dict[str, Any]
    status: str


class PerformanceGoalCreateRequest(BaseModel):
    cycle_id: UUID
    employee_id: UUID
    title: str = Field(min_length=2, max_length=200)
    kra_category: str | None = Field(default=None, max_length=100)
    weightage_percent: Decimal = Field(default=Decimal("25.00"), gt=0, le=100)


class PerformanceGoalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    cycle_id: UUID
    employee_id: UUID
    title: str
    kra_category: str | None
    weightage_percent: Decimal
    self_rating: Decimal | None
    manager_rating: Decimal | None
    status: str


class PerformanceReviewSubmitRequest(BaseModel):
    cycle_id: UUID
    employee_id: UUID
    assessment_type: Literal["self", "manager", "peer"]
    assessment_data: dict[str, Any] = Field(default_factory=dict)
    final_rating: Decimal | None = Field(default=None, ge=0, le=10)
    is_pip: bool = False
    development_plan: str | None = None


class PerformanceReviewResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    cycle_id: UUID
    employee_id: UUID
    reviewer_employee_id: UUID | None
    self_assessment: dict[str, Any]
    manager_assessment: dict[str, Any]
    peer_feedback: list[dict[str, Any]]
    final_rating: Decimal | None
    is_pip: bool
    status: str
    approved_at: datetime | None


class TrainingCourseCreateRequest(BaseModel):
    company_id: UUID
    code: str = Field(min_length=2, max_length=64)
    title: str = Field(min_length=2, max_length=200)
    provider_name: str | None = Field(default=None, max_length=160)
    duration_hours: Decimal = Field(default=Decimal("4.00"), gt=0)
    skills_covered: list[str] = Field(default_factory=list)
    is_mandatory: bool = False


class TrainingCourseResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    code: str
    title: str
    duration_hours: Decimal
    skills_covered: list[str]
    is_mandatory: bool


class TrainingEnrollmentCreateRequest(BaseModel):
    course_id: UUID
    employee_id: UUID
    due_date: date | None = None


class TrainingCompleteRequest(BaseModel):
    assessment_score: Decimal = Field(ge=0, le=100)
    passed: bool = True


class TrainingEnrollmentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    course_id: UUID
    employee_id: UUID
    due_date: date | None
    status: str
    assessment_score: Decimal | None
    completed_at: datetime | None


class CertificationCreateRequest(BaseModel):
    employee_id: UUID
    certification_name: str = Field(min_length=2, max_length=200)
    issuing_authority: str | None = Field(default=None, max_length=160)
    credential_number: str | None = Field(default=None, max_length=120)
    issued_date: date
    expiry_date: date | None = None


class CertificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    employee_id: UUID
    certification_name: str
    issuing_authority: str | None
    issued_date: date
    expiry_date: date | None
    status: str


class SkillUpsertRequest(BaseModel):
    employee_id: UUID
    skill_name: str = Field(min_length=1, max_length=120)
    proficiency_level: int = Field(ge=1, le=5)
    target_level: int = Field(default=4, ge=1, le=5)


class SkillResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    employee_id: UUID
    skill_name: str
    proficiency_level: int
    target_level: int
