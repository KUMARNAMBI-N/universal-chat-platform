"""Recruitment/ATS, Onboarding, Offboarding, Performance & Learning ORM models."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.base_model import Base, TimestampMixin, UUIDPrimaryKeyMixin

# ==================================================================
# Recruitment & Applicant Tracking (ATS)
# ==================================================================


class JobRequisition(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "hr_job_requisitions"
    __table_args__ = (
        UniqueConstraint("company_id", "requisition_code", name="uq_hr_req_company_code"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    branch_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("erp.branches.id", ondelete="RESTRICT"), nullable=True
    )
    department_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("erp.departments.id", ondelete="RESTRICT"), nullable=True
    )
    designation_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("erp.designations.id", ondelete="RESTRICT"), nullable=True
    )
    hiring_manager_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("erp.employees.id", ondelete="SET NULL"), nullable=True
    )
    requisition_code: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    employment_type: Mapped[str] = mapped_column(String(32), nullable=False, default="full_time")
    headcount_requested: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    headcount_filled: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    required_skills: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    min_experience_years: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    salary_min: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    salary_max: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(12), nullable=False, default="USD")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft", index=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )


class RecruitmentStage(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "hr_recruitment_stages"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_hr_rec_stage_company_code"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    code: Mapped[str] = mapped_column(String(48), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    stage_order: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    stage_category: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Candidate(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "hr_candidates"
    __table_args__ = (
        UniqueConstraint("company_id", "email", name="uq_hr_candidate_company_email"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    first_name: Mapped[str] = mapped_column(String(100), nullable=False)
    last_name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False, default="direct")
    resume_storage_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    skills: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    experience_years: Mapped[Decimal] = mapped_column(
        Numeric(4, 1), nullable=False, default=Decimal("0.0")
    )
    education_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    consent_given: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    consent_recorded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    retention_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class CandidateApplication(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "hr_candidate_applications"
    __table_args__ = (
        UniqueConstraint("requisition_id", "candidate_id", name="uq_hr_app_req_cand"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    requisition_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.hr_job_requisitions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    candidate_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.hr_candidates.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    current_stage_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.hr_recruitment_stages.id", ondelete="RESTRICT"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active", index=True)
    applied_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    hired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    stage_history: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)


class Interview(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "hr_interviews"
    __table_args__ = {"schema": "erp"}

    application_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.hr_candidate_applications.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    scheduled_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    scheduled_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    interview_type: Mapped[str] = mapped_column(String(48), nullable=False, default="technical")
    panel_employee_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="scheduled")
    feedback_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    assessment_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    recommendation: Mapped[str | None] = mapped_column(String(32), nullable=True)


class JobOffer(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "hr_job_offers"
    __table_args__ = {"schema": "erp"}

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    application_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.hr_candidate_applications.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    offered_salary: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(12), nullable=False, default="USD")
    employment_type: Mapped[str] = mapped_column(String(32), nullable=False, default="full_time")
    proposed_start_date: Mapped[date] = mapped_column(Date, nullable=False)
    expires_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft", index=True)
    terms_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    approved_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    converted_employee_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("erp.employees.id", ondelete="SET NULL"), nullable=True
    )


# ==================================================================
# Onboarding & Offboarding
# ==================================================================


class OnboardingTemplate(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "hr_onboarding_templates"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_hr_onboard_tpl_company_code"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    department_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("erp.departments.id", ondelete="SET NULL"), nullable=True
    )
    designation_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("erp.designations.id", ondelete="SET NULL"), nullable=True
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    task_definitions: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class OnboardingInstance(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "hr_onboarding_instances"
    __table_args__ = {"schema": "erp"}

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    employee_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.employees.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    template_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.hr_onboarding_templates.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="in_progress", index=True
    )
    target_completion_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    manager_approved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    hr_approved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class OnboardingTask(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "hr_onboarding_tasks"
    __table_args__ = {"schema": "erp"}

    instance_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.hr_onboarding_instances.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    employee_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.employees.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(48), nullable=False, default="general")
    depends_on_task_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.hr_onboarding_tasks.id", ondelete="SET NULL"),
        nullable=True,
    )
    assigned_role_label: Mapped[str] = mapped_column(String(64), nullable=False, default="hr")
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending", index=True)
    completed_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)


class OffboardingInstance(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "hr_offboarding_instances"
    __table_args__ = {"schema": "erp"}

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    employee_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.employees.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    separation_type: Mapped[str] = mapped_column(String(32), nullable=False, default="resignation")
    resignation_submitted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    notice_period_days: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    last_working_day: Mapped[date] = mapped_column(Date, nullable=False)
    exit_interview_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="initiated", index=True)
    department_cleared: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    manager_cleared: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    payroll_cleared: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    hr_cleared: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    access_revoked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class OffboardingTask(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "hr_offboarding_tasks"
    __table_args__ = {"schema": "erp"}

    instance_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.hr_offboarding_instances.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(48), nullable=False, default="handover")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    cleared_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
    cleared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)


# ==================================================================
# Performance & Learning Development
# ==================================================================


class PerformanceCycle(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "hr_performance_cycles"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_hr_perf_cycle_code"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    rating_scale: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=lambda: {"min": 1, "max": 5}
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active", index=True)


class PerformanceGoal(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "hr_performance_goals"
    __table_args__ = {"schema": "erp"}

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    cycle_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.hr_performance_cycles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    employee_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.employees.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    kra_category: Mapped[str | None] = mapped_column(String(100), nullable=True)
    weightage_percent: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("25.00")
    )
    self_rating: Mapped[Decimal | None] = mapped_column(Numeric(4, 2), nullable=True)
    manager_rating: Mapped[Decimal | None] = mapped_column(Numeric(4, 2), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")


class PerformanceReview(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "hr_performance_reviews"
    __table_args__ = (
        UniqueConstraint("cycle_id", "employee_id", name="uq_hr_perf_review_cycle_emp"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    cycle_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.hr_performance_cycles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    employee_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.employees.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    reviewer_employee_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("erp.employees.id", ondelete="SET NULL"), nullable=True
    )
    self_assessment: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    manager_assessment: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    peer_feedback: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    final_rating: Mapped[Decimal | None] = mapped_column(Numeric(4, 2), nullable=True)
    is_pip: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    development_plan: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft", index=True)
    approved_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TrainingCourse(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "hr_training_courses"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_hr_course_company_code"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    provider_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    duration_hours: Mapped[Decimal] = mapped_column(
        Numeric(6, 2), nullable=False, default=Decimal("4.00")
    )
    skills_covered: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    is_mandatory: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class TrainingEnrollment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "hr_training_enrollments"
    __table_args__ = (
        UniqueConstraint("course_id", "employee_id", name="uq_hr_enrollment_course_emp"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    course_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.hr_training_courses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    employee_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.employees.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="enrolled", index=True)
    assessment_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EmployeeCertification(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "hr_employee_certifications"
    __table_args__ = {"schema": "erp"}

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    employee_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.employees.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    certification_name: Mapped[str] = mapped_column(String(200), nullable=False)
    issuing_authority: Mapped[str | None] = mapped_column(String(160), nullable=True)
    credential_number: Mapped[str | None] = mapped_column(String(120), nullable=True)
    issued_date: Mapped[date] = mapped_column(Date, nullable=False)
    expiry_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")


class EmployeeSkill(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "hr_employee_skills"
    __table_args__ = (
        UniqueConstraint("employee_id", "skill_name", name="uq_hr_emp_skill_name"),
        CheckConstraint("proficiency_level BETWEEN 1 AND 5", name="valid_proficiency_level"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    employee_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.employees.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    skill_name: Mapped[str] = mapped_column(String(120), nullable=False)
    proficiency_level: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    target_level: Mapped[int] = mapped_column(Integer, nullable=False, default=4)
