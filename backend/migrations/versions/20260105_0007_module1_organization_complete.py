"""Module 1: Complete Organization Management (branches, hierarchies, team memberships, versioned settings, history).

Revision ID: 20260105_0007
Revises: 20260104_0006
Create Date: 2026-01-05 00:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260105_0007"
down_revision: str | None = "20260104_0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Extend erp.companies (parent/subsidiary hierarchy, billing/calendar/fiscal, lifecycle timestamps)
    op.add_column(
        "companies", sa.Column("display_name", sa.String(160), nullable=True), schema="erp"
    )
    op.add_column(
        "companies",
        sa.Column(
            "parent_company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        schema="erp",
    )
    op.add_column(
        "companies",
        sa.Column("billing_address", postgresql.JSONB(), nullable=False, server_default="{}"),
        schema="erp",
    )
    op.add_column(
        "companies",
        sa.Column("business_info", postgresql.JSONB(), nullable=False, server_default="{}"),
        schema="erp",
    )
    op.add_column(
        "companies",
        sa.Column("fiscal_year_config", postgresql.JSONB(), nullable=False, server_default="{}"),
        schema="erp",
    )
    op.add_column(
        "companies",
        sa.Column(
            "business_calendar_config", postgresql.JSONB(), nullable=False, server_default="{}"
        ),
        schema="erp",
    )
    op.add_column(
        "companies",
        sa.Column("suspended_at", sa.DateTime(timezone=True), nullable=True),
        schema="erp",
    )
    op.add_column(
        "companies",
        sa.Column("deactivated_at", sa.DateTime(timezone=True), nullable=True),
        schema="erp",
    )
    op.create_index(
        "ix_erp_companies_parent_company_id", "companies", ["parent_company_id"], schema="erp"
    )
    op.execute(
        "ALTER TABLE erp.companies ADD CONSTRAINT ck_companies_no_self_parent "
        "CHECK (parent_company_id IS NULL OR parent_company_id <> id)"
    )

    # 2. New erp.branches
    op.create_table(
        "branches",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "parent_branch_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.branches.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("branch_type", sa.String(32), nullable=False, server_default="regional"),
        sa.Column("address", sa.String(255), nullable=True),
        sa.Column("country", sa.String(80), nullable=True),
        sa.Column("state", sa.String(80), nullable=True),
        sa.Column("city", sa.String(80), nullable=True),
        sa.Column("postal_code", sa.String(32), nullable=True),
        sa.Column("email", sa.String(255), nullable=True),
        sa.Column("phone", sa.String(40), nullable=True),
        sa.Column(
            "manager_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("is_headquarters", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "created_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.UniqueConstraint("company_id", "code", name="uq_branches_company_code"),
        sa.CheckConstraint(
            "parent_branch_id IS NULL OR parent_branch_id <> id",
            name="ck_branches_no_self_parent",
        ),
        schema="erp",
    )
    op.create_index("ix_erp_branches_company_id", "branches", ["company_id"], schema="erp")
    op.create_index(
        "ix_erp_branches_parent_branch_id", "branches", ["parent_branch_id"], schema="erp"
    )
    op.create_index(
        "ix_erp_branches_manager_user_id", "branches", ["manager_user_id"], schema="erp"
    )
    op.create_index("ix_erp_branches_status", "branches", ["status"], schema="erp")

    # 3. Extend erp.departments (branch_id, location, budget_metadata)
    op.add_column(
        "departments",
        sa.Column(
            "branch_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.branches.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        schema="erp",
    )
    op.add_column("departments", sa.Column("location", sa.String(200), nullable=True), schema="erp")
    op.add_column(
        "departments",
        sa.Column("budget_metadata", postgresql.JSONB(), nullable=False, server_default="{}"),
        schema="erp",
    )
    op.create_index("ix_erp_departments_branch_id", "departments", ["branch_id"], schema="erp")

    # 4. Extend erp.teams (branch_id, parent_team_id)
    op.add_column(
        "teams",
        sa.Column(
            "branch_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.branches.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        schema="erp",
    )
    op.add_column(
        "teams",
        sa.Column(
            "parent_team_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.teams.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        schema="erp",
    )
    op.create_index("ix_erp_teams_branch_id", "teams", ["branch_id"], schema="erp")
    op.create_index("ix_erp_teams_parent_team_id", "teams", ["parent_team_id"], schema="erp")
    op.execute(
        "ALTER TABLE erp.teams ADD CONSTRAINT ck_teams_no_self_parent "
        "CHECK (parent_team_id IS NULL OR parent_team_id <> id)"
    )

    # 5. New erp.team_memberships
    op.create_table(
        "team_memberships",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "team_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.teams.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "employee_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.employees.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("member_role", sa.String(40), nullable=False, server_default="member"),
        sa.Column("effective_start_date", sa.Date(), nullable=False),
        sa.Column("effective_end_date", sa.Date(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "added_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "removed_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("removal_reason", sa.String(500), nullable=True),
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
            name="ck_team_memberships_valid_membership_dates",
        ),
        schema="erp",
    )
    op.create_index(
        "ix_erp_team_memberships_company_id", "team_memberships", ["company_id"], schema="erp"
    )
    op.create_index(
        "ix_erp_team_memberships_team_id", "team_memberships", ["team_id"], schema="erp"
    )
    op.create_index(
        "ix_erp_team_memberships_employee_id", "team_memberships", ["employee_id"], schema="erp"
    )
    op.create_index(
        "ix_erp_team_memberships_is_active", "team_memberships", ["is_active"], schema="erp"
    )
    op.create_index(
        "uq_team_memberships_active",
        "team_memberships",
        ["team_id", "employee_id"],
        unique=True,
        schema="erp",
        postgresql_where=sa.text("is_active IS TRUE"),
    )

    # 6. Extend erp.designations (job_title, job_grade, parent_designation_id)
    op.add_column(
        "designations",
        sa.Column(
            "parent_designation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.designations.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        schema="erp",
    )
    op.add_column(
        "designations", sa.Column("job_title", sa.String(160), nullable=True), schema="erp"
    )
    op.add_column(
        "designations", sa.Column("job_grade", sa.String(40), nullable=True), schema="erp"
    )
    op.create_index(
        "ix_erp_designations_parent_designation_id",
        "designations",
        ["parent_designation_id"],
        schema="erp",
    )
    op.execute(
        "ALTER TABLE erp.designations ADD CONSTRAINT ck_designations_no_self_parent "
        "CHECK (parent_designation_id IS NULL OR parent_designation_id <> id)"
    )

    # 7. New erp.organization_settings & erp.organization_settings_history
    op.create_table(
        "organization_settings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.companies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("scope_type", sa.String(24), nullable=False),
        sa.Column("scope_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("config_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("settings_data", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column(
            "updated_by",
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
        sa.UniqueConstraint("scope_type", "scope_id", name="uq_org_settings_scope"),
        schema="erp",
    )
    op.create_index(
        "ix_erp_organization_settings_company_id",
        "organization_settings",
        ["company_id"],
        schema="erp",
    )
    op.create_index(
        "ix_erp_organization_settings_scope_type",
        "organization_settings",
        ["scope_type"],
        schema="erp",
    )
    op.create_index(
        "ix_erp_organization_settings_scope_id",
        "organization_settings",
        ["scope_id"],
        schema="erp",
    )

    op.create_table(
        "organization_settings_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.companies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "settings_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.organization_settings.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("scope_type", sa.String(24), nullable=False),
        sa.Column("scope_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("config_version", sa.Integer(), nullable=False),
        sa.Column("previous_settings", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("new_settings", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("change_reason", sa.String(500), nullable=True),
        sa.Column(
            "changed_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "changed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        schema="erp",
    )
    op.create_index(
        "ix_erp_organization_settings_history_company_id",
        "organization_settings_history",
        ["company_id"],
        schema="erp",
    )
    op.create_index(
        "ix_erp_organization_settings_history_settings_id",
        "organization_settings_history",
        ["settings_id"],
        schema="erp",
    )
    op.create_index(
        "ix_erp_organization_settings_history_scope_id",
        "organization_settings_history",
        ["scope_id"],
        schema="erp",
    )
    op.create_index(
        "ix_erp_organization_settings_history_changed_at",
        "organization_settings_history",
        ["changed_at"],
        schema="erp",
    )

    # 8. New erp.organization_history
    op.create_table(
        "organization_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.companies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("entity_type", sa.String(32), nullable=False),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(64), nullable=False),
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
        "ix_erp_organization_history_company_id",
        "organization_history",
        ["company_id"],
        schema="erp",
    )
    op.create_index(
        "ix_erp_organization_history_entity_type",
        "organization_history",
        ["entity_type"],
        schema="erp",
    )
    op.create_index(
        "ix_erp_organization_history_entity_id",
        "organization_history",
        ["entity_id"],
        schema="erp",
    )
    op.create_index(
        "ix_erp_organization_history_event_type",
        "organization_history",
        ["event_type"],
        schema="erp",
    )
    op.create_index(
        "ix_erp_organization_history_created_at",
        "organization_history",
        ["created_at"],
        schema="erp",
    )


def downgrade() -> None:
    op.drop_table("organization_history", schema="erp")
    op.drop_table("organization_settings_history", schema="erp")
    op.drop_table("organization_settings", schema="erp")

    op.execute("ALTER TABLE erp.designations DROP CONSTRAINT ck_designations_no_self_parent")
    op.drop_index(
        "ix_erp_designations_parent_designation_id", table_name="designations", schema="erp"
    )
    op.drop_column("designations", "job_grade", schema="erp")
    op.drop_column("designations", "job_title", schema="erp")
    op.drop_column("designations", "parent_designation_id", schema="erp")

    op.drop_table("team_memberships", schema="erp")

    op.execute("ALTER TABLE erp.teams DROP CONSTRAINT ck_teams_no_self_parent")
    op.drop_index("ix_erp_teams_parent_team_id", table_name="teams", schema="erp")
    op.drop_index("ix_erp_teams_branch_id", table_name="teams", schema="erp")
    op.drop_column("teams", "parent_team_id", schema="erp")
    op.drop_column("teams", "branch_id", schema="erp")

    op.drop_index("ix_erp_departments_branch_id", table_name="departments", schema="erp")
    op.drop_column("departments", "budget_metadata", schema="erp")
    op.drop_column("departments", "location", schema="erp")
    op.drop_column("departments", "branch_id", schema="erp")

    op.drop_table("branches", schema="erp")

    op.execute("ALTER TABLE erp.companies DROP CONSTRAINT ck_companies_no_self_parent")
    op.drop_index("ix_erp_companies_parent_company_id", table_name="companies", schema="erp")
    op.drop_column("companies", "deactivated_at", schema="erp")
    op.drop_column("companies", "suspended_at", schema="erp")
    op.drop_column("companies", "business_calendar_config", schema="erp")
    op.drop_column("companies", "fiscal_year_config", schema="erp")
    op.drop_column("companies", "business_info", schema="erp")
    op.drop_column("companies", "billing_address", schema="erp")
    op.drop_column("companies", "parent_company_id", schema="erp")
    op.drop_column("companies", "display_name", schema="erp")
