"""Phase 2B: Internal ERP HR & Employee Management tables.

Revision ID: 20260103_0005
Revises: 20260103_0004
Create Date: 2026-01-03 12:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260103_0005"
down_revision: str | None = "20260103_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. erp.employees
    op.create_table(
        "employees",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("employee_number", sa.String(64), nullable=False),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("first_name", sa.String(100), nullable=False),
        sa.Column("middle_name", sa.String(100), nullable=True),
        sa.Column("last_name", sa.String(100), nullable=False),
        sa.Column("display_name", sa.String(200), nullable=False),
        sa.Column("work_email", sa.String(255), nullable=True),
        sa.Column("work_phone", sa.String(40), nullable=True),
        sa.Column(
            "personal_contact_metadata", postgresql.JSONB(), nullable=False, server_default="{}"
        ),
        sa.Column("date_of_birth", sa.Date(), nullable=True),
        sa.Column("gender", sa.String(32), nullable=True),
        sa.Column("employment_status", sa.String(32), nullable=False, server_default="draft"),
        sa.Column("employment_type", sa.String(32), nullable=False, server_default="full_time"),
        sa.Column("joining_date", sa.Date(), nullable=True),
        sa.Column("probation_end_date", sa.Date(), nullable=True),
        sa.Column("confirmation_date", sa.Date(), nullable=True),
        sa.Column("notice_period_days", sa.Integer(), nullable=True),
        sa.Column("last_working_date", sa.Date(), nullable=True),
        sa.Column("termination_date", sa.Date(), nullable=True),
        sa.Column("termination_reason", sa.String(500), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "created_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("company_id", "employee_number", name="uq_employees_company_number"),
        schema="erp",
    )
    op.create_index("ix_erp_employees_company_id", "employees", ["company_id"], schema="erp")
    op.create_index("ix_erp_employees_work_email", "employees", ["work_email"], schema="erp")
    op.create_index(
        "ix_erp_employees_employment_status", "employees", ["employment_status"], schema="erp"
    )
    op.create_index(
        "uq_employees_user_id",
        "employees",
        ["user_id"],
        unique=True,
        schema="erp",
        postgresql_where=sa.text("user_id IS NOT NULL"),
    )

    # 2. erp.employee_assignments
    op.create_table(
        "employee_assignments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "employee_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.employees.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("job_title", sa.String(160), nullable=False),
        sa.Column(
            "department_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.departments.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "team_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.teams.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "designation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.designations.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "reporting_manager_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.employees.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("employment_type", sa.String(32), nullable=False, server_default="full_time"),
        sa.Column("employment_status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("effective_start_date", sa.Date(), nullable=False),
        sa.Column("effective_end_date", sa.Date(), nullable=True),
        sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("change_reason", sa.String(500), nullable=True),
        sa.Column(
            "changed_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "effective_end_date IS NULL OR effective_end_date >= effective_start_date",
            name="ck_employee_assignments_valid_date_range",
        ),
        sa.CheckConstraint(
            "reporting_manager_id IS NULL OR reporting_manager_id <> employee_id",
            name="ck_employee_assignments_no_self_manager",
        ),
        schema="erp",
    )
    op.create_index(
        "ix_erp_employee_assignments_employee_id",
        "employee_assignments",
        ["employee_id"],
        schema="erp",
    )
    op.create_index(
        "ix_erp_employee_assignments_company_id",
        "employee_assignments",
        ["company_id"],
        schema="erp",
    )
    op.create_index(
        "ix_erp_employee_assignments_department_id",
        "employee_assignments",
        ["department_id"],
        schema="erp",
    )
    op.create_index(
        "ix_erp_employee_assignments_team_id",
        "employee_assignments",
        ["team_id"],
        schema="erp",
    )
    op.create_index(
        "ix_erp_employee_assignments_designation_id",
        "employee_assignments",
        ["designation_id"],
        schema="erp",
    )
    op.create_index(
        "ix_erp_employee_assignments_reporting_manager_id",
        "employee_assignments",
        ["reporting_manager_id"],
        schema="erp",
    )
    op.create_index(
        "ix_erp_employee_assignments_effective_start_date",
        "employee_assignments",
        ["effective_start_date"],
        schema="erp",
    )
    op.create_index(
        "uq_employee_assignments_current",
        "employee_assignments",
        ["employee_id"],
        unique=True,
        schema="erp",
        postgresql_where=sa.text("is_current IS TRUE"),
    )

    # 3. erp.employee_history
    op.create_table(
        "employee_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "employee_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.employees.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("effective_date", sa.Date(), nullable=False),
        sa.Column("previous_values", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("new_values", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column(
            "changed_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        schema="erp",
    )
    op.create_index(
        "ix_erp_employee_history_employee_id", "employee_history", ["employee_id"], schema="erp"
    )
    op.create_index(
        "ix_erp_employee_history_company_id", "employee_history", ["company_id"], schema="erp"
    )
    op.create_index(
        "ix_erp_employee_history_event_type", "employee_history", ["event_type"], schema="erp"
    )
    op.create_index(
        "ix_erp_employee_history_created_at", "employee_history", ["created_at"], schema="erp"
    )

    # 4. erp.employee_reporting_relationships
    op.create_table(
        "employee_reporting_relationships",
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
        sa.Column(
            "manager_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.employees.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("effective_start_date", sa.Date(), nullable=False),
        sa.Column("effective_end_date", sa.Date(), nullable=True),
        sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column(
            "changed_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "employee_id <> manager_id",
            name="ck_employee_reporting_relationships_no_self_reporting",
        ),
        sa.CheckConstraint(
            "effective_end_date IS NULL OR effective_end_date >= effective_start_date",
            name="ck_employee_reporting_relationships_valid_reporting_date_range",
        ),
        schema="erp",
    )
    op.create_index(
        "ix_erp_employee_reporting_relationships_company_id",
        "employee_reporting_relationships",
        ["company_id"],
        schema="erp",
    )
    op.create_index(
        "ix_erp_employee_reporting_relationships_employee_id",
        "employee_reporting_relationships",
        ["employee_id"],
        schema="erp",
    )
    op.create_index(
        "ix_erp_employee_reporting_relationships_manager_id",
        "employee_reporting_relationships",
        ["manager_id"],
        schema="erp",
    )
    op.create_index(
        "uq_employee_reporting_current",
        "employee_reporting_relationships",
        ["employee_id"],
        unique=True,
        schema="erp",
        postgresql_where=sa.text("is_current IS TRUE"),
    )

    # 5. erp.employee_documents
    op.create_table(
        "employee_documents",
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
        sa.Column("document_type", sa.String(64), nullable=False),
        sa.Column("document_name", sa.String(255), nullable=False),
        sa.Column("storage_key", sa.String(512), nullable=False, unique=True),
        sa.Column("mime_type", sa.String(120), nullable=False),
        sa.Column("file_size_bytes", sa.BigInteger(), nullable=False),
        sa.Column(
            "uploaded_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("expires_at", sa.Date(), nullable=True),
        sa.Column("verification_status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column(
            "verified_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "uploaded_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        schema="erp",
    )
    op.create_index(
        "ix_erp_employee_documents_company_id", "employee_documents", ["company_id"], schema="erp"
    )
    op.create_index(
        "ix_erp_employee_documents_employee_id", "employee_documents", ["employee_id"], schema="erp"
    )
    op.create_index(
        "ix_erp_employee_documents_document_type",
        "employee_documents",
        ["document_type"],
        schema="erp",
    )

    # 6. erp.employee_emergency_contacts
    op.create_table(
        "employee_emergency_contacts",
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
        sa.Column("contact_name", sa.String(160), nullable=False),
        sa.Column("relationship", sa.String(80), nullable=False),
        sa.Column("phone", sa.String(40), nullable=False),
        sa.Column("email", sa.String(255), nullable=True),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        schema="erp",
    )
    op.create_index(
        "ix_erp_employee_emergency_contacts_company_id",
        "employee_emergency_contacts",
        ["company_id"],
        schema="erp",
    )
    op.create_index(
        "ix_erp_employee_emergency_contacts_employee_id",
        "employee_emergency_contacts",
        ["employee_id"],
        schema="erp",
    )


def downgrade() -> None:
    op.drop_table("employee_emergency_contacts", schema="erp")
    op.drop_table("employee_documents", schema="erp")
    op.drop_table("employee_reporting_relationships", schema="erp")
    op.drop_table("employee_history", schema="erp")
    op.drop_table("employee_assignments", schema="erp")
    op.drop_table("employees", schema="erp")
