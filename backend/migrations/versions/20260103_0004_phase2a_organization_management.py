"""Phase 2A: Internal ERP organization management tables (companies, departments, teams, designations).

Revision ID: 20260103_0004
Revises: 20260102_0003
Create Date: 2026-01-03 00:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260103_0004"
down_revision: str | None = "20260102_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA IF NOT EXISTS erp")

    # 1. erp.companies (Internal ERP — NOT client tenant-scoped)
    op.create_table(
        "companies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("code", sa.String(64), nullable=False, unique=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("legal_name", sa.String(200), nullable=False),
        sa.Column("registration_number", sa.String(100), nullable=True),
        sa.Column("tax_metadata", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("email", sa.String(255), nullable=True),
        sa.Column("phone", sa.String(40), nullable=True),
        sa.Column("website", sa.String(255), nullable=True),
        sa.Column("logo_metadata", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("address", sa.String(255), nullable=True),
        sa.Column("country", sa.String(80), nullable=True),
        sa.Column("state", sa.String(80), nullable=True),
        sa.Column("city", sa.String(80), nullable=True),
        sa.Column("postal_code", sa.String(32), nullable=True),
        sa.Column("timezone", sa.String(64), nullable=False, server_default="UTC"),
        sa.Column("currency", sa.String(12), nullable=False, server_default="USD"),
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
        schema="erp",
    )
    op.create_index("ix_erp_companies_status", "companies", ["status"], schema="erp")
    op.create_index(
        "uq_companies_registration_number",
        "companies",
        ["registration_number"],
        unique=True,
        schema="erp",
        postgresql_where=sa.text("registration_number IS NOT NULL"),
    )

    # 2. erp.departments
    op.create_table(
        "departments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("description", sa.String(500), nullable=True),
        sa.Column(
            "parent_department_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.departments.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "head_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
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
        sa.UniqueConstraint("company_id", "code", name="uq_departments_company_code"),
        sa.CheckConstraint(
            "parent_department_id IS NULL OR parent_department_id <> id",
            name="ck_departments_no_self_parent",
        ),
        schema="erp",
    )
    op.create_index("ix_erp_departments_company_id", "departments", ["company_id"], schema="erp")
    op.create_index(
        "ix_erp_departments_parent_department_id",
        "departments",
        ["parent_department_id"],
        schema="erp",
    )
    op.create_index(
        "ix_erp_departments_head_user_id", "departments", ["head_user_id"], schema="erp"
    )
    op.create_index("ix_erp_departments_status", "departments", ["status"], schema="erp")

    # 3. erp.teams
    op.create_table(
        "teams",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "department_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.departments.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("description", sa.String(500), nullable=True),
        sa.Column(
            "manager_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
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
        sa.UniqueConstraint("company_id", "code", name="uq_teams_company_code"),
        schema="erp",
    )
    op.create_index("ix_erp_teams_company_id", "teams", ["company_id"], schema="erp")
    op.create_index("ix_erp_teams_department_id", "teams", ["department_id"], schema="erp")
    op.create_index("ix_erp_teams_manager_user_id", "teams", ["manager_user_id"], schema="erp")
    op.create_index("ix_erp_teams_status", "teams", ["status"], schema="erp")

    # 4. erp.designations
    op.create_table(
        "designations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("description", sa.String(500), nullable=True),
        sa.Column("level", sa.Integer(), nullable=True),
        sa.Column("rank_metadata", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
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
        sa.UniqueConstraint("company_id", "code", name="uq_designations_company_code"),
        schema="erp",
    )
    op.create_index("ix_erp_designations_company_id", "designations", ["company_id"], schema="erp")
    op.create_index("ix_erp_designations_status", "designations", ["status"], schema="erp")


def downgrade() -> None:
    op.drop_table("designations", schema="erp")
    op.drop_table("teams", schema="erp")
    op.drop_table("departments", schema="erp")
    op.drop_table("companies", schema="erp")
