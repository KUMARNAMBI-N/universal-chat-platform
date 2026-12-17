
"""Module 3 Employee & HR Management complete schema, reporting cycle trigger & dual-plane RLS.

Revision ID: 20260107_0011
Revises: 20260106_0010
Create Date: 2026-01-07 10:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260107_0011"
down_revision: str | None = "20260106_0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_HR_DUAL_PLANE_RLS_TABLES: tuple[str, ...] = (
    "erp.employees",
    "erp.hr_approval_requests",
    "erp.hr_attendance_records",
    "erp.hr_leave_types",
    "erp.hr_leave_requests",
)


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Extend existing HR core tables (employees, assignments, documents)
    # ------------------------------------------------------------------
    op.add_column(
        "employees",
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.tenants.id", ondelete="CASCADE"),
            nullable=True,
        ),
        schema="erp",
    )
    op.add_column(
        "employees",
        sa.Column(
            "branch_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.branches.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        schema="erp",
    )
    op.add_column("employees", sa.Column("preferred_name", sa.String(120), nullable=True), schema="erp")
    op.add_column("employees", sa.Column("work_location", sa.String(160), nullable=True), schema="erp")
    op.add_column(
        "employees",
        sa.Column("employee_category", sa.String(64), nullable=False, server_default="staff"),
        schema="erp",
    )
    op.add_column("employees", sa.Column("profile_photo_key", sa.String(512), nullable=True), schema="erp")
    op.add_column(
        "employees",
        sa.Column("address_metadata", postgresql.JSONB(), nullable=False, server_default="{}"),
        schema="erp",
    )
    op.add_column(
        "employees",
        sa.Column("identification_metadata", postgresql.JSONB(), nullable=False, server_default="{}"),
        schema="erp",
    )
    op.add_column("employees", sa.Column("employment_end_date", sa.Date(), nullable=True), schema="erp")
    op.add_column(
        "employees", sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True), schema="erp"
    )
    op.create_index("ix_erp_employees_tenant_id", "employees", ["tenant_id"], schema="erp")
    op.create_index("ix_erp_employees_branch_id", "employees", ["branch_id"], schema="erp")

    op.add_column(
        "employee_assignments",
        sa.Column(
            "branch_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.branches.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        schema="erp",
    )
    op.add_column(
        "employee_assignments",
        sa.Column("assignment_type", sa.String(24), nullable=False, server_default="primary"),
        schema="erp",
    )
    op.create_index("ix_erp_employee_assignments_branch_id", "employee_assignments", ["branch_id"], schema="erp")
    op.create_index(
        "ix_erp_employee_assignments_assignment_type", "employee_assignments", ["assignment_type"], schema="erp"
    )
    op.drop_index("uq_employee_assignments_current", table_name="employee_assignments", schema="erp")
    op.create_index(
        "uq_employee_assignments_current",
        "employee_assignments",
        ["employee_id"],
        unique=True,
        schema="erp",
        postgresql_where=sa.text("is_current IS TRUE AND assignment_type = 'primary'"),
    )

    op.add_column(
        "employee_documents",
        sa.Column("category", sa.String(64), nullable=False, server_default="general"),
        schema="erp",
    )
    op.add_column(
        "employee_documents",
        sa.Column("version_number", sa.Integer(), nullable=False, server_default="1"),
        schema="erp",
    )
    op.add_column(
        "employee_documents",
        sa.Column(
            "parent_document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.employee_documents.id", ondelete="SET NULL"),
            nullable=True,
        ),
        schema="erp",
    )
    op.add_column("employee_documents", sa.Column("retention_until", sa.Date(), nullable=True), schema="erp")
    op.add_column("employee_documents", sa.Column("rejection_reason", sa.String(500), nullable=True), schema="erp")
    op.create_index("ix_erp_employee_documents_category", "employee_documents", ["category"], schema="erp")

    # ------------------------------------------------------------------
    # 2. Employment Contracts, Versions, Centralized Approvals & Announcements
    # ------------------------------------------------------------------
    op.create_table(
        "employment_contracts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "employee_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.employees.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("contract_number", sa.String(64), nullable=False),
        sa.Column("contract_type", sa.String(32), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="draft"),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("probation_end_date", sa.Date(), nullable=True),
        sa.Column("notice_period_days", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("work_location", sa.String(160), nullable=True),
        sa.Column("base_salary", sa.Numeric(14, 2), nullable=False, server_default="0.00"),
        sa.Column("currency", sa.String(12), nullable=False, server_default="USD"),
        sa.Column("terms_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column(
            "document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.employee_documents.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "approved_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("company_id", "contract_number", name="uq_emp_contracts_company_number"),
        sa.CheckConstraint(
            "end_date IS NULL OR end_date >= start_date",
            name="ck_employment_contracts_valid_contract_dates",
        ),
        schema="erp",
    )
    op.create_index("ix_erp_employment_contracts_company_id", "employment_contracts", ["company_id"], schema="erp")
    op.create_index("ix_erp_employment_contracts_employee_id", "employment_contracts", ["employee_id"], schema="erp")
    op.create_index("ix_erp_employment_contracts_contract_type", "employment_contracts", ["contract_type"], schema="erp")
    op.create_index("ix_erp_employment_contracts_status", "employment_contracts", ["status"], schema="erp")
    op.create_index("ix_erp_employment_contracts_end_date", "employment_contracts", ["end_date"], schema="erp")

    op.create_table(
        "employment_contract_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "contract_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.employment_contracts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("change_type", sa.String(32), nullable=False),
        sa.Column("snapshot", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column(
            "changed_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("contract_id", "version_number", name="uq_contract_versions_num"),
        schema="erp",
    )
    op.create_index(
        "ix_erp_employment_contract_versions_contract_id", "employment_contract_versions", ["contract_id"], schema="erp"
    )

    op.create_table(
        "hr_approval_requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.tenants.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("request_type", sa.String(64), nullable=False),
        sa.Column("resource_type", sa.String(64), nullable=False),
        sa.Column("resource_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "requester_employee_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.employees.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "requester_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("current_level", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("total_levels", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("payload_summary", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_hr_approval_requests_tenant_id", "hr_approval_requests", ["tenant_id"], schema="erp")
    op.create_index("ix_erp_hr_approval_requests_company_id", "hr_approval_requests", ["company_id"], schema="erp")
    op.create_index("ix_erp_hr_approval_requests_request_type", "hr_approval_requests", ["request_type"], schema="erp")
    op.create_index("ix_erp_hr_approval_requests_resource_id", "hr_approval_requests", ["resource_id"], schema="erp")
    op.create_index("ix_erp_hr_approval_requests_status", "hr_approval_requests", ["status"], schema="erp")

    op.create_table(
        "hr_approval_steps",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "approval_request_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.hr_approval_requests.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("step_level", sa.Integer(), nullable=False),
        sa.Column(
            "approver_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "delegated_to_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("decision_notes", sa.String(500), nullable=True),
        sa.Column(
            "decided_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index(
        "ix_erp_hr_approval_steps_approval_request_id", "hr_approval_steps", ["approval_request_id"], schema="erp"
    )

    op.create_table(
        "hr_announcements",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.companies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "branch_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.branches.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "department_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.departments.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("is_published", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_hr_announcements_company_id", "hr_announcements", ["company_id"], schema="erp")

    # ------------------------------------------------------------------
    # 3. Recruitment/ATS, Onboarding, Offboarding, Performance & Learning
    # ------------------------------------------------------------------
    op.create_table(
        "hr_job_requisitions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("branch_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.branches.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("department_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.departments.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("designation_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.designations.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("hiring_manager_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="SET NULL"), nullable=True),
        sa.Column("requisition_code", sa.String(64), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("employment_type", sa.String(32), nullable=False, server_default="full_time"),
        sa.Column("headcount_requested", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("headcount_filled", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("required_skills", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("min_experience_years", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("salary_min", sa.Numeric(14, 2), nullable=True),
        sa.Column("salary_max", sa.Numeric(14, 2), nullable=True),
        sa.Column("currency", sa.String(12), nullable=False, server_default="USD"),
        sa.Column("status", sa.String(32), nullable=False, server_default="draft"),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("company_id", "requisition_code", name="uq_hr_req_company_code"),
        schema="erp",
    )
    op.create_index("ix_erp_hr_job_requisitions_company_id", "hr_job_requisitions", ["company_id"], schema="erp")
    op.create_index("ix_erp_hr_job_requisitions_status", "hr_job_requisitions", ["status"], schema="erp")

    op.create_table(
        "hr_recruitment_stages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code", sa.String(48), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("stage_order", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("stage_category", sa.String(32), nullable=False, server_default="active"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("company_id", "code", name="uq_hr_rec_stage_company_code"),
        schema="erp",
    )
    op.create_index("ix_erp_hr_recruitment_stages_company_id", "hr_recruitment_stages", ["company_id"], schema="erp")

    op.create_table(
        "hr_candidates",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("first_name", sa.String(100), nullable=False),
        sa.Column("last_name", sa.String(100), nullable=False),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("phone", sa.String(40), nullable=True),
        sa.Column("source", sa.String(64), nullable=False, server_default="direct"),
        sa.Column("resume_storage_key", sa.String(512), nullable=True),
        sa.Column("skills", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("experience_years", sa.Numeric(4, 1), nullable=False, server_default="0.0"),
        sa.Column("education_json", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("consent_given", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("consent_recorded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retention_until", sa.Date(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("company_id", "email", name="uq_hr_candidate_company_email"),
        schema="erp",
    )
    op.create_index("ix_erp_hr_candidates_company_id", "hr_candidates", ["company_id"], schema="erp")
    op.create_index("ix_erp_hr_candidates_email", "hr_candidates", ["email"], schema="erp")
    op.create_index("ix_erp_hr_candidates_phone", "hr_candidates", ["phone"], schema="erp")

    op.create_table(
        "hr_candidate_applications",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("requisition_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.hr_job_requisitions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("candidate_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.hr_candidates.id", ondelete="CASCADE"), nullable=False),
        sa.Column("current_stage_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.hr_recruitment_stages.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("hired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("stage_history", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("requisition_id", "candidate_id", name="uq_hr_app_req_cand"),
        schema="erp",
    )
    op.create_index("ix_erp_hr_candidate_applications_company_id", "hr_candidate_applications", ["company_id"], schema="erp")
    op.create_index("ix_erp_hr_candidate_applications_requisition_id", "hr_candidate_applications", ["requisition_id"], schema="erp")
    op.create_index("ix_erp_hr_candidate_applications_candidate_id", "hr_candidate_applications", ["candidate_id"], schema="erp")
    op.create_index("ix_erp_hr_candidate_applications_status", "hr_candidate_applications", ["status"], schema="erp")

    op.create_table(
        "hr_interviews",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("application_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.hr_candidate_applications.id", ondelete="CASCADE"), nullable=False),
        sa.Column("scheduled_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("scheduled_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("interview_type", sa.String(48), nullable=False, server_default="technical"),
        sa.Column("panel_employee_ids", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("status", sa.String(32), nullable=False, server_default="scheduled"),
        sa.Column("feedback_summary", sa.Text(), nullable=True),
        sa.Column("assessment_score", sa.Numeric(5, 2), nullable=True),
        sa.Column("recommendation", sa.String(32), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_hr_interviews_application_id", "hr_interviews", ["application_id"], schema="erp")

    op.create_table(
        "hr_job_offers",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("application_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.hr_candidate_applications.id", ondelete="CASCADE"), nullable=False),
        sa.Column("offered_salary", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(12), nullable=False, server_default="USD"),
        sa.Column("employment_type", sa.String(32), nullable=False, server_default="full_time"),
        sa.Column("proposed_start_date", sa.Date(), nullable=False),
        sa.Column("expires_at", sa.Date(), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="draft"),
        sa.Column("terms_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("approved_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("responded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("converted_employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_hr_job_offers_company_id", "hr_job_offers", ["company_id"], schema="erp")
    op.create_index("ix_erp_hr_job_offers_application_id", "hr_job_offers", ["application_id"], schema="erp")
    op.create_index("ix_erp_hr_job_offers_status", "hr_job_offers", ["status"], schema="erp")

    op.create_table(
        "hr_onboarding_templates",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("department_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.departments.id", ondelete="SET NULL"), nullable=True),
        sa.Column("designation_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.designations.id", ondelete="SET NULL"), nullable=True),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("task_definitions", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("company_id", "code", name="uq_hr_onboard_tpl_company_code"),
        schema="erp",
    )
    op.create_index("ix_erp_hr_onboarding_templates_company_id", "hr_onboarding_templates", ["company_id"], schema="erp")

    op.create_table(
        "hr_onboarding_instances",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="CASCADE"), nullable=False),
        sa.Column("template_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.hr_onboarding_templates.id", ondelete="SET NULL"), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="in_progress"),
        sa.Column("target_completion_date", sa.Date(), nullable=True),
        sa.Column("manager_approved", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("hr_approved", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_hr_onboarding_instances_company_id", "hr_onboarding_instances", ["company_id"], schema="erp")
    op.create_index("ix_erp_hr_onboarding_instances_employee_id", "hr_onboarding_instances", ["employee_id"], schema="erp")
    op.create_index("ix_erp_hr_onboarding_instances_status", "hr_onboarding_instances", ["status"], schema="erp")

    op.create_table(
        "hr_onboarding_tasks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("instance_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.hr_onboarding_instances.id", ondelete="CASCADE"), nullable=False),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("category", sa.String(48), nullable=False, server_default="general"),
        sa.Column("depends_on_task_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.hr_onboarding_tasks.id", ondelete="SET NULL"), nullable=True),
        sa.Column("assigned_role_label", sa.String(64), nullable=False, server_default="hr"),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("completed_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_hr_onboarding_tasks_instance_id", "hr_onboarding_tasks", ["instance_id"], schema="erp")
    op.create_index("ix_erp_hr_onboarding_tasks_employee_id", "hr_onboarding_tasks", ["employee_id"], schema="erp")
    op.create_index("ix_erp_hr_onboarding_tasks_due_date", "hr_onboarding_tasks", ["due_date"], schema="erp")
    op.create_index("ix_erp_hr_onboarding_tasks_status", "hr_onboarding_tasks", ["status"], schema="erp")

    op.create_table(
        "hr_offboarding_instances",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="CASCADE"), nullable=False),
        sa.Column("separation_type", sa.String(32), nullable=False, server_default="resignation"),
        sa.Column("resignation_submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notice_period_days", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("last_working_day", sa.Date(), nullable=False),
        sa.Column("exit_interview_notes", sa.Text(), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="initiated"),
        sa.Column("department_cleared", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("manager_cleared", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("payroll_cleared", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("hr_cleared", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("access_revoked", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_hr_offboarding_instances_company_id", "hr_offboarding_instances", ["company_id"], schema="erp")
    op.create_index("ix_erp_hr_offboarding_instances_employee_id", "hr_offboarding_instances", ["employee_id"], schema="erp")
    op.create_index("ix_erp_hr_offboarding_instances_status", "hr_offboarding_instances", ["status"], schema="erp")

    op.create_table(
        "hr_offboarding_tasks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("instance_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.hr_offboarding_instances.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("category", sa.String(48), nullable=False, server_default="handover"),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("cleared_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("cleared_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_hr_offboarding_tasks_instance_id", "hr_offboarding_tasks", ["instance_id"], schema="erp")

    op.create_table(
        "hr_performance_cycles",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("rating_scale", postgresql.JSONB(), nullable=False, server_default='{"min": 1, "max": 5}'),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("company_id", "code", name="uq_hr_perf_cycle_code"),
        schema="erp",
    )
    op.create_index("ix_erp_hr_performance_cycles_company_id", "hr_performance_cycles", ["company_id"], schema="erp")
    op.create_index("ix_erp_hr_performance_cycles_status", "hr_performance_cycles", ["status"], schema="erp")

    op.create_table(
        "hr_performance_goals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("cycle_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.hr_performance_cycles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("kra_category", sa.String(100), nullable=True),
        sa.Column("weightage_percent", sa.Numeric(5, 2), nullable=False, server_default="25.00"),
        sa.Column("self_rating", sa.Numeric(4, 2), nullable=True),
        sa.Column("manager_rating", sa.Numeric(4, 2), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_hr_performance_goals_company_id", "hr_performance_goals", ["company_id"], schema="erp")
    op.create_index("ix_erp_hr_performance_goals_cycle_id", "hr_performance_goals", ["cycle_id"], schema="erp")
    op.create_index("ix_erp_hr_performance_goals_employee_id", "hr_performance_goals", ["employee_id"], schema="erp")

    op.create_table(
        "hr_performance_reviews",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("cycle_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.hr_performance_cycles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="CASCADE"), nullable=False),
        sa.Column("reviewer_employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="SET NULL"), nullable=True),
        sa.Column("self_assessment", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("manager_assessment", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("peer_feedback", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("final_rating", sa.Numeric(4, 2), nullable=True),
        sa.Column("is_pip", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("development_plan", sa.Text(), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="draft"),
        sa.Column("approved_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("cycle_id", "employee_id", name="uq_hr_perf_review_cycle_emp"),
        schema="erp",
    )
    op.create_index("ix_erp_hr_performance_reviews_company_id", "hr_performance_reviews", ["company_id"], schema="erp")
    op.create_index("ix_erp_hr_performance_reviews_cycle_id", "hr_performance_reviews", ["cycle_id"], schema="erp")
    op.create_index("ix_erp_hr_performance_reviews_employee_id", "hr_performance_reviews", ["employee_id"], schema="erp")
    op.create_index("ix_erp_hr_performance_reviews_status", "hr_performance_reviews", ["status"], schema="erp")

    op.create_table(
        "hr_training_courses",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("provider_name", sa.String(160), nullable=True),
        sa.Column("duration_hours", sa.Numeric(6, 2), nullable=False, server_default="4.00"),
        sa.Column("skills_covered", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("is_mandatory", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("company_id", "code", name="uq_hr_course_company_code"),
        schema="erp",
    )
    op.create_index("ix_erp_hr_training_courses_company_id", "hr_training_courses", ["company_id"], schema="erp")

    op.create_table(
        "hr_training_enrollments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("course_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.hr_training_courses.id", ondelete="CASCADE"), nullable=False),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="CASCADE"), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="enrolled"),
        sa.Column("assessment_score", sa.Numeric(5, 2), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("course_id", "employee_id", name="uq_hr_enrollment_course_emp"),
        schema="erp",
    )
    op.create_index("ix_erp_hr_training_enrollments_company_id", "hr_training_enrollments", ["company_id"], schema="erp")
    op.create_index("ix_erp_hr_training_enrollments_course_id", "hr_training_enrollments", ["course_id"], schema="erp")
    op.create_index("ix_erp_hr_training_enrollments_employee_id", "hr_training_enrollments", ["employee_id"], schema="erp")
    op.create_index("ix_erp_hr_training_enrollments_status", "hr_training_enrollments", ["status"], schema="erp")

    op.create_table(
        "hr_employee_certifications",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="CASCADE"), nullable=False),
        sa.Column("certification_name", sa.String(200), nullable=False),
        sa.Column("issuing_authority", sa.String(160), nullable=True),
        sa.Column("credential_number", sa.String(120), nullable=True),
        sa.Column("issued_date", sa.Date(), nullable=False),
        sa.Column("expiry_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_hr_employee_certifications_company_id", "hr_employee_certifications", ["company_id"], schema="erp")
    op.create_index("ix_erp_hr_employee_certifications_employee_id", "hr_employee_certifications", ["employee_id"], schema="erp")
    op.create_index("ix_erp_hr_employee_certifications_expiry_date", "hr_employee_certifications", ["expiry_date"], schema="erp")

    op.create_table(
        "hr_employee_skills",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="CASCADE"), nullable=False),
        sa.Column("skill_name", sa.String(120), nullable=False),
        sa.Column("proficiency_level", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("target_level", sa.Integer(), nullable=False, server_default="4"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("employee_id", "skill_name", name="uq_hr_emp_skill_name"),
        sa.CheckConstraint(
            "proficiency_level BETWEEN 1 AND 5",
            name="ck_hr_employee_skills_valid_proficiency_level",
        ),
        schema="erp",
    )
    op.create_index("ix_erp_hr_employee_skills_company_id", "hr_employee_skills", ["company_id"], schema="erp")
    op.create_index("ix_erp_hr_employee_skills_employee_id", "hr_employee_skills", ["employee_id"], schema="erp")

    # ------------------------------------------------------------------
    # 4. Attendance, Timesheets, Leave, Holidays, Shifts, Payroll, Benefits & Expenses
    # ------------------------------------------------------------------
    op.create_table(
        "hr_attendance_policies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("working_days", postgresql.JSONB(), nullable=False, server_default="[0, 1, 2, 3, 4]"),
        sa.Column("standard_work_minutes", sa.Integer(), nullable=False, server_default="480"),
        sa.Column("grace_minutes", sa.Integer(), nullable=False, server_default="15"),
        sa.Column("break_minutes", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("overtime_threshold_minutes", sa.Integer(), nullable=False, server_default="480"),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("company_id", "code", name="uq_hr_att_policy_code"),
        schema="erp",
    )
    op.create_index("ix_erp_hr_attendance_policies_company_id", "hr_attendance_policies", ["company_id"], schema="erp")

    op.create_table(
        "hr_attendance_records",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.tenants.id", ondelete="CASCADE"), nullable=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="CASCADE"), nullable=False),
        sa.Column("attendance_date", sa.Date(), nullable=False),
        sa.Column("check_in_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("check_out_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("timezone", sa.String(64), nullable=False, server_default="UTC"),
        sa.Column("source_method", sa.String(32), nullable=False, server_default="self_service"),
        sa.Column("work_minutes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("break_minutes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("overtime_minutes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_late", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("is_early_departure", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("is_missing_punch", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("status", sa.String(32), nullable=False, server_default="present"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("employee_id", "attendance_date", name="uq_hr_att_emp_date"),
        schema="erp",
    )
    op.create_index("ix_erp_hr_attendance_records_tenant_id", "hr_attendance_records", ["tenant_id"], schema="erp")
    op.create_index("ix_erp_hr_attendance_records_company_id", "hr_attendance_records", ["company_id"], schema="erp")
    op.create_index("ix_erp_hr_attendance_records_employee_id", "hr_attendance_records", ["employee_id"], schema="erp")
    op.create_index("ix_erp_hr_attendance_records_attendance_date", "hr_attendance_records", ["attendance_date"], schema="erp")
    op.create_index("ix_erp_hr_attendance_records_status", "hr_attendance_records", ["status"], schema="erp")

    op.create_table(
        "hr_attendance_corrections",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("attendance_record_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.hr_attendance_records.id", ondelete="CASCADE"), nullable=False),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="CASCADE"), nullable=False),
        sa.Column("requested_check_in", sa.DateTime(timezone=True), nullable=True),
        sa.Column("requested_check_out", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("reviewed_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_hr_attendance_corrections_company_id", "hr_attendance_corrections", ["company_id"], schema="erp")
    op.create_index("ix_erp_hr_attendance_corrections_attendance_record_id", "hr_attendance_corrections", ["attendance_record_id"], schema="erp")
    op.create_index("ix_erp_hr_attendance_corrections_status", "hr_attendance_corrections", ["status"], schema="erp")

    op.create_table(
        "hr_timesheets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="CASCADE"), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("total_hours", sa.Numeric(7, 2), nullable=False, server_default="0.00"),
        sa.Column("billable_hours", sa.Numeric(7, 2), nullable=False, server_default="0.00"),
        sa.Column("status", sa.String(32), nullable=False, server_default="draft"),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("rejection_reason", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("employee_id", "period_start", "period_end", name="uq_hr_ts_emp_period"),
        schema="erp",
    )
    op.create_index("ix_erp_hr_timesheets_company_id", "hr_timesheets", ["company_id"], schema="erp")
    op.create_index("ix_erp_hr_timesheets_employee_id", "hr_timesheets", ["employee_id"], schema="erp")
    op.create_index("ix_erp_hr_timesheets_status", "hr_timesheets", ["status"], schema="erp")

    op.create_table(
        "hr_timesheet_entries",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("timesheet_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.hr_timesheets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("work_date", sa.Date(), nullable=False),
        sa.Column("project_ref", sa.String(120), nullable=True),
        sa.Column("task_ref", sa.String(120), nullable=True),
        sa.Column("hours", sa.Numeric(5, 2), nullable=False),
        sa.Column("is_billable", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("notes", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_hr_timesheet_entries_timesheet_id", "hr_timesheet_entries", ["timesheet_id"], schema="erp")

    op.create_table(
        "hr_holiday_calendars",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("country_code", sa.String(12), nullable=False, server_default="US"),
        sa.Column("region_code", sa.String(64), nullable=True),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("company_id", "code", name="uq_hr_hol_cal_code"),
        schema="erp",
    )
    op.create_index("ix_erp_hr_holiday_calendars_company_id", "hr_holiday_calendars", ["company_id"], schema="erp")

    op.create_table(
        "hr_holidays",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("calendar_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.hr_holiday_calendars.id", ondelete="CASCADE"), nullable=False),
        sa.Column("holiday_date", sa.Date(), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("is_optional", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("calendar_id", "holiday_date", name="uq_hr_holiday_cal_date"),
        schema="erp",
    )
    op.create_index("ix_erp_hr_holidays_calendar_id", "hr_holidays", ["calendar_id"], schema="erp")
    op.create_index("ix_erp_hr_holidays_holiday_date", "hr_holidays", ["holiday_date"], schema="erp")

    op.create_table(
        "hr_leave_types",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.tenants.id", ondelete="CASCADE"), nullable=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code", sa.String(48), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("is_paid", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("allows_half_day", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("company_id", "code", name="uq_hr_leave_type_code"),
        schema="erp",
    )
    op.create_index("ix_erp_hr_leave_types_tenant_id", "hr_leave_types", ["tenant_id"], schema="erp")
    op.create_index("ix_erp_hr_leave_types_company_id", "hr_leave_types", ["company_id"], schema="erp")

    op.create_table(
        "hr_leave_policies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("leave_type_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.hr_leave_types.id", ondelete="CASCADE"), nullable=False),
        sa.Column("employee_category", sa.String(64), nullable=False, server_default="all"),
        sa.Column("work_location", sa.String(160), nullable=True),
        sa.Column("annual_entitlement_days", sa.Numeric(6, 2), nullable=False, server_default="15.00"),
        sa.Column("accrual_frequency", sa.String(24), nullable=False, server_default="monthly"),
        sa.Column("max_carry_forward_days", sa.Numeric(6, 2), nullable=False, server_default="5.00"),
        sa.Column("carry_forward_expiry_days", sa.Integer(), nullable=True),
        sa.Column("is_encashable", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_hr_leave_policies_company_id", "hr_leave_policies", ["company_id"], schema="erp")
    op.create_index("ix_erp_hr_leave_policies_leave_type_id", "hr_leave_policies", ["leave_type_id"], schema="erp")

    op.create_table(
        "hr_leave_balances",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="CASCADE"), nullable=False),
        sa.Column("leave_type_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.hr_leave_types.id", ondelete="CASCADE"), nullable=False),
        sa.Column("balance_year", sa.Integer(), nullable=False),
        sa.Column("opening_days", sa.Numeric(6, 2), nullable=False, server_default="0.00"),
        sa.Column("accrued_days", sa.Numeric(6, 2), nullable=False, server_default="0.00"),
        sa.Column("carry_forward_days", sa.Numeric(6, 2), nullable=False, server_default="0.00"),
        sa.Column("used_days", sa.Numeric(6, 2), nullable=False, server_default="0.00"),
        sa.Column("pending_days", sa.Numeric(6, 2), nullable=False, server_default="0.00"),
        sa.Column("encashed_days", sa.Numeric(6, 2), nullable=False, server_default="0.00"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("employee_id", "leave_type_id", "balance_year", name="uq_hr_lb_emp_type_yr"),
        schema="erp",
    )
    op.create_index("ix_erp_hr_leave_balances_company_id", "hr_leave_balances", ["company_id"], schema="erp")
    op.create_index("ix_erp_hr_leave_balances_employee_id", "hr_leave_balances", ["employee_id"], schema="erp")

    op.create_table(
        "hr_leave_transactions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("leave_balance_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.hr_leave_balances.id", ondelete="CASCADE"), nullable=False),
        sa.Column("transaction_type", sa.String(32), nullable=False),
        sa.Column("days_delta", sa.Numeric(6, 2), nullable=False),
        sa.Column("reference_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("notes", sa.String(300), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_hr_leave_transactions_leave_balance_id", "hr_leave_transactions", ["leave_balance_id"], schema="erp")

    op.create_table(
        "hr_leave_requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.tenants.id", ondelete="CASCADE"), nullable=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="CASCADE"), nullable=False),
        sa.Column("leave_type_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.hr_leave_types.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("partial_day", sa.String(24), nullable=True),
        sa.Column("days_requested", sa.Numeric(6, 2), nullable=False),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("manager_approved_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("hr_approved_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("delegated_approver_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("rejection_reason", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("end_date >= start_date", name="ck_hr_leave_requests_valid_leave_dates"),
        schema="erp",
    )
    op.create_index("ix_erp_hr_leave_requests_tenant_id", "hr_leave_requests", ["tenant_id"], schema="erp")
    op.create_index("ix_erp_hr_leave_requests_company_id", "hr_leave_requests", ["company_id"], schema="erp")
    op.create_index("ix_erp_hr_leave_requests_employee_id", "hr_leave_requests", ["employee_id"], schema="erp")
    op.create_index("ix_erp_hr_leave_requests_start_date", "hr_leave_requests", ["start_date"], schema="erp")
    op.create_index("ix_erp_hr_leave_requests_end_date", "hr_leave_requests", ["end_date"], schema="erp")
    op.create_index("ix_erp_hr_leave_requests_status", "hr_leave_requests", ["status"], schema="erp")

    op.create_table(
        "hr_shift_definitions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("start_time", sa.Time(), nullable=False),
        sa.Column("end_time", sa.Time(), nullable=False),
        sa.Column("crosses_midnight", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("timezone", sa.String(64), nullable=False, server_default="UTC"),
        sa.Column("break_minutes", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("is_flexible", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("is_rotating", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("company_id", "code", name="uq_hr_shift_company_code"),
        schema="erp",
    )
    op.create_index("ix_erp_hr_shift_definitions_company_id", "hr_shift_definitions", ["company_id"], schema="erp")

    op.create_table(
        "hr_shift_assignments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="CASCADE"), nullable=False),
        sa.Column("shift_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.hr_shift_definitions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("effective_start_date", sa.Date(), nullable=False),
        sa.Column("effective_end_date", sa.Date(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint(
            "effective_end_date IS NULL OR effective_end_date >= effective_start_date",
            name="ck_hr_shift_assignments_valid_shift_dates",
        ),
        schema="erp",
    )
    op.create_index("ix_erp_hr_shift_assignments_company_id", "hr_shift_assignments", ["company_id"], schema="erp")
    op.create_index("ix_erp_hr_shift_assignments_employee_id", "hr_shift_assignments", ["employee_id"], schema="erp")
    op.create_index("ix_erp_hr_shift_assignments_effective_start_date", "hr_shift_assignments", ["effective_start_date"], schema="erp")

    op.create_table(
        "hr_shift_swaps",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("requester_employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="CASCADE"), nullable=False),
        sa.Column("target_employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="CASCADE"), nullable=False),
        sa.Column("swap_date", sa.Date(), nullable=False),
        sa.Column("reason", sa.String(400), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("approved_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_hr_shift_swaps_company_id", "hr_shift_swaps", ["company_id"], schema="erp")

    op.create_table(
        "hr_salary_structures",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("country_code", sa.String(12), nullable=False, server_default="US"),
        sa.Column("region_code", sa.String(64), nullable=True),
        sa.Column("currency", sa.String(12), nullable=False, server_default="USD"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("company_id", "code", name="uq_hr_sal_struct_code"),
        schema="erp",
    )
    op.create_index("ix_erp_hr_salary_structures_company_id", "hr_salary_structures", ["company_id"], schema="erp")

    op.create_table(
        "hr_salary_components",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("structure_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.hr_salary_structures.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("component_type", sa.String(32), nullable=False),
        sa.Column("calculation_mode", sa.String(24), nullable=False, server_default="fixed"),
        sa.Column("amount_or_percent", sa.Numeric(14, 4), nullable=False),
        sa.Column("is_taxable", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_hr_salary_components_structure_id", "hr_salary_components", ["structure_id"], schema="erp")

    op.create_table(
        "hr_employee_compensations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="CASCADE"), nullable=False),
        sa.Column("structure_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.hr_salary_structures.id", ondelete="SET NULL"), nullable=True),
        sa.Column("base_salary", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(12), nullable=False, server_default="USD"),
        sa.Column("country_code", sa.String(12), nullable=False, server_default="US"),
        sa.Column("region_code", sa.String(64), nullable=True),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("approved_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_hr_employee_compensations_company_id", "hr_employee_compensations", ["company_id"], schema="erp")
    op.create_index("ix_erp_hr_employee_compensations_employee_id", "hr_employee_compensations", ["employee_id"], schema="erp")
    op.create_index("ix_erp_hr_employee_compensations_effective_from", "hr_employee_compensations", ["effective_from"], schema="erp")

    op.create_table(
        "hr_payroll_periods",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("period_code", sa.String(48), nullable=False),
        sa.Column("country_code", sa.String(12), nullable=False, server_default="US"),
        sa.Column("region_code", sa.String(64), nullable=True),
        sa.Column("tax_year", sa.Integer(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("pay_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="open"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("company_id", "period_code", name="uq_hr_pay_period_code"),
        schema="erp",
    )
    op.create_index("ix_erp_hr_payroll_periods_company_id", "hr_payroll_periods", ["company_id"], schema="erp")

    op.create_table(
        "hr_payroll_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("period_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.hr_payroll_periods.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("run_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("strategy_version", sa.String(48), nullable=False, server_default="v1"),
        sa.Column("status", sa.String(32), nullable=False, server_default="preview"),
        sa.Column("reversal_of_run_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.hr_payroll_runs.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("total_gross", sa.Numeric(16, 2), nullable=False, server_default="0.00"),
        sa.Column("total_deductions", sa.Numeric(16, 2), nullable=False, server_default="0.00"),
        sa.Column("total_net", sa.Numeric(16, 2), nullable=False, server_default="0.00"),
        sa.Column("approved_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("finalized_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("finalized_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_hr_payroll_runs_company_id", "hr_payroll_runs", ["company_id"], schema="erp")
    op.create_index("ix_erp_hr_payroll_runs_period_id", "hr_payroll_runs", ["period_id"], schema="erp")
    op.create_index("ix_erp_hr_payroll_runs_status", "hr_payroll_runs", ["status"], schema="erp")

    op.create_table(
        "hr_payroll_run_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("payroll_run_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.hr_payroll_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("worked_days", sa.Numeric(6, 2), nullable=False, server_default="0.00"),
        sa.Column("unpaid_leave_days", sa.Numeric(6, 2), nullable=False, server_default="0.00"),
        sa.Column("overtime_hours", sa.Numeric(6, 2), nullable=False, server_default="0.00"),
        sa.Column("gross_pay", sa.Numeric(14, 2), nullable=False),
        sa.Column("taxable_income", sa.Numeric(14, 2), nullable=False),
        sa.Column("employee_tax", sa.Numeric(14, 2), nullable=False),
        sa.Column("other_deductions", sa.Numeric(14, 2), nullable=False),
        sa.Column("employer_contributions", sa.Numeric(14, 2), nullable=False),
        sa.Column("net_pay", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(12), nullable=False, server_default="USD"),
        sa.Column("breakdown_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("payroll_run_id", "employee_id", name="uq_hr_pay_item_run_emp"),
        schema="erp",
    )
    op.create_index("ix_erp_hr_payroll_run_items_payroll_run_id", "hr_payroll_run_items", ["payroll_run_id"], schema="erp")
    op.create_index("ix_erp_hr_payroll_run_items_employee_id", "hr_payroll_run_items", ["employee_id"], schema="erp")

    op.create_table(
        "hr_payslips",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("payroll_run_item_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.hr_payroll_run_items.id", ondelete="CASCADE"), nullable=False),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("storage_key", sa.String(512), unique=True, nullable=False),
        sa.Column("summary_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_hr_payslips_company_id", "hr_payslips", ["company_id"], schema="erp")
    op.create_index("ix_erp_hr_payslips_payroll_run_item_id", "hr_payslips", ["payroll_run_item_id"], schema="erp")
    op.create_index("ix_erp_hr_payslips_employee_id", "hr_payslips", ["employee_id"], schema="erp")

    op.create_table(
        "hr_payroll_payments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("payroll_run_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.hr_payroll_runs.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("payment_reference", sa.String(120), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(12), nullable=False, server_default="USD"),
        sa.Column("status", sa.String(32), nullable=False, server_default="paid"),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_hr_payroll_payments_payroll_run_id", "hr_payroll_payments", ["payroll_run_id"], schema="erp")

    op.create_table(
        "hr_benefit_plans",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("category", sa.String(64), nullable=False),
        sa.Column("employer_contribution", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("employee_contribution", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("eligibility_rules", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("company_id", "code", name="uq_hr_benefit_plan_code"),
        schema="erp",
    )
    op.create_index("ix_erp_hr_benefit_plans_company_id", "hr_benefit_plans", ["company_id"], schema="erp")

    op.create_table(
        "hr_employee_benefits",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plan_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.hr_benefit_plans.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("enrolled_at", sa.Date(), nullable=False),
        sa.Column("ended_at", sa.Date(), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_hr_employee_benefits_company_id", "hr_employee_benefits", ["company_id"], schema="erp")
    op.create_index("ix_erp_hr_employee_benefits_employee_id", "hr_employee_benefits", ["employee_id"], schema="erp")

    op.create_table(
        "hr_expense_claims",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="CASCADE"), nullable=False),
        sa.Column("claim_number", sa.String(64), nullable=False),
        sa.Column("total_amount", sa.Numeric(14, 2), nullable=False, server_default="0.00"),
        sa.Column("currency", sa.String(12), nullable=False, server_default="USD"),
        sa.Column("status", sa.String(32), nullable=False, server_default="submitted"),
        sa.Column("approved_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("rejection_reason", sa.String(500), nullable=True),
        sa.Column("payment_reference", sa.String(120), nullable=True),
        sa.Column("reimbursed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("company_id", "claim_number", name="uq_hr_exp_claim_num"),
        schema="erp",
    )
    op.create_index("ix_erp_hr_expense_claims_company_id", "hr_expense_claims", ["company_id"], schema="erp")
    op.create_index("ix_erp_hr_expense_claims_employee_id", "hr_expense_claims", ["employee_id"], schema="erp")
    op.create_index("ix_erp_hr_expense_claims_status", "hr_expense_claims", ["status"], schema="erp")

    op.create_table(
        "hr_expense_claim_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("claim_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.hr_expense_claims.id", ondelete="CASCADE"), nullable=False),
        sa.Column("category", sa.String(64), nullable=False),
        sa.Column("expense_date", sa.Date(), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("description", sa.String(300), nullable=False),
        sa.Column("receipt_storage_key", sa.String(512), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_hr_expense_claim_items_claim_id", "hr_expense_claim_items", ["claim_id"], schema="erp")

    # ------------------------------------------------------------------
    # 5. PostgreSQL Reporting Hierarchy Cycle Prevention Trigger
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE OR REPLACE FUNCTION erp.prevent_reporting_hierarchy_cycle()
        RETURNS TRIGGER
        LANGUAGE plpgsql
        AS $$
        DECLARE
            has_cycle BOOLEAN := FALSE;
        BEGIN
            IF NEW.is_current IS NOT TRUE OR NEW.manager_id IS NULL THEN
                RETURN NEW;
            END IF;

            IF NEW.manager_id = NEW.employee_id THEN
                RAISE EXCEPTION 'Employee % cannot report to self', NEW.employee_id
                    USING ERRCODE = '23514';
            END IF;

            PERFORM pg_advisory_xact_lock(hashtext('erp_reporting_hierarchy_trigger'));

            WITH RECURSIVE chain(manager_id, depth) AS (
                SELECT r.manager_id, 1
                FROM erp.employee_reporting_relationships r
                WHERE r.employee_id = NEW.manager_id AND r.is_current IS TRUE
                UNION ALL
                SELECT r.manager_id, c.depth + 1
                FROM erp.employee_reporting_relationships r
                INNER JOIN chain c ON r.employee_id = c.manager_id
                WHERE r.is_current IS TRUE AND c.depth < 128
            )
            SELECT EXISTS(SELECT 1 FROM chain WHERE manager_id = NEW.employee_id)
            INTO has_cycle;

            IF has_cycle THEN
                RAISE EXCEPTION 'Circular employee reporting hierarchy detected for employee %',
                    NEW.employee_id
                    USING ERRCODE = '23514';
            END IF;

            RETURN NEW;
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_prevent_reporting_cycle
        BEFORE INSERT OR UPDATE OF manager_id, is_current
        ON erp.employee_reporting_relationships
        FOR EACH ROW
        EXECUTE FUNCTION erp.prevent_reporting_hierarchy_cycle();
        """
    )

    # ------------------------------------------------------------------
    # 6. Dual-Plane FORCE ROW LEVEL SECURITY for Tenant-Capable HR Tables
    # ------------------------------------------------------------------
    for table in _HR_DUAL_PLANE_RLS_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE POLICY dual_plane_tenant_isolation ON {table}
            USING (
                (tenant_id IS NULL AND COALESCE(current_setting('app.current_scope', true), '') <> 'tenant')
                OR (
                    tenant_id IS NOT NULL
                    AND (
                        current_setting('app.current_scope', true) = 'internal'
                        OR tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
                    )
                )
            )
            WITH CHECK (
                (tenant_id IS NULL AND COALESCE(current_setting('app.current_scope', true), '') <> 'tenant')
                OR (
                    tenant_id IS NOT NULL
                    AND (
                        current_setting('app.current_scope', true) = 'internal'
                        OR tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
                    )
                )
            )
            """
        )


def downgrade() -> None:
    for table in reversed(_HR_DUAL_PLANE_RLS_TABLES):
        op.execute(f"DROP POLICY IF EXISTS dual_plane_tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")

    op.execute(
        "DROP TRIGGER IF EXISTS trg_prevent_reporting_cycle ON erp.employee_reporting_relationships"
    )
    op.execute("DROP FUNCTION IF EXISTS erp.prevent_reporting_hierarchy_cycle()")

    for tbl in (
        "hr_expense_claim_items",
        "hr_expense_claims",
        "hr_employee_benefits",
        "hr_benefit_plans",
        "hr_payroll_payments",
        "hr_payslips",
        "hr_payroll_run_items",
        "hr_payroll_runs",
        "hr_payroll_periods",
        "hr_employee_compensations",
        "hr_salary_components",
        "hr_salary_structures",
        "hr_shift_swaps",
        "hr_shift_assignments",
        "hr_shift_definitions",
        "hr_leave_requests",
        "hr_leave_transactions",
        "hr_leave_balances",
        "hr_leave_policies",
        "hr_leave_types",
        "hr_holidays",
        "hr_holiday_calendars",
        "hr_timesheet_entries",
        "hr_timesheets",
        "hr_attendance_corrections",
        "hr_attendance_records",
        "hr_attendance_policies",
        "hr_employee_skills",
        "hr_employee_certifications",
        "hr_training_enrollments",
        "hr_training_courses",
        "hr_performance_reviews",
        "hr_performance_goals",
        "hr_performance_cycles",
        "hr_offboarding_tasks",
        "hr_offboarding_instances",
        "hr_onboarding_tasks",
        "hr_onboarding_instances",
        "hr_onboarding_templates",
        "hr_job_offers",
        "hr_interviews",
        "hr_candidate_applications",
        "hr_candidates",
        "hr_recruitment_stages",
        "hr_job_requisitions",
        "hr_announcements",
        "hr_approval_steps",
        "hr_approval_requests",
        "employment_contract_versions",
        "employment_contracts",
    ):
        op.drop_table(tbl, schema="erp")

    op.drop_index("ix_erp_employee_documents_category", table_name="employee_documents", schema="erp")
    for col in (
        "rejection_reason",
        "retention_until",
        "parent_document_id",
        "version_number",
        "category",
    ):
        op.drop_column("employee_documents", col, schema="erp")

    op.drop_index("uq_employee_assignments_current", table_name="employee_assignments", schema="erp")
    op.create_index(
        "uq_employee_assignments_current",
        "employee_assignments",
        ["employee_id"],
        unique=True,
        schema="erp",
        postgresql_where=sa.text("is_current IS TRUE"),
    )
    op.drop_index("ix_erp_employee_assignments_assignment_type", table_name="employee_assignments", schema="erp")
    op.drop_index("ix_erp_employee_assignments_branch_id", table_name="employee_assignments", schema="erp")
    op.drop_column("employee_assignments", "assignment_type", schema="erp")
    op.drop_column("employee_assignments", "branch_id", schema="erp")

    op.drop_index("ix_erp_employees_branch_id", table_name="employees", schema="erp")
    op.drop_index("ix_erp_employees_tenant_id", table_name="employees", schema="erp")
    for col in (
        "archived_at",
        "employment_end_date",
        "identification_metadata",
        "address_metadata",
        "profile_photo_key",
        "employee_category",
        "work_location",
        "preferred_name",
        "branch_id",
        "tenant_id",
    ):
        op.drop_column("employees", col, schema="erp")
