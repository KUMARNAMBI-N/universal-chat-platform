"""Phase 2C: Internal ERP CRM and Sales Management tables.

Revision ID: 20260104_0006
Revises: 20260103_0005
Create Date: 2026-01-04 00:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260104_0006"
down_revision: str | None = "20260103_0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. erp.lead_sources
    op.create_table(
        "lead_sources",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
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
        sa.UniqueConstraint("company_id", "code", name="uq_lead_sources_company_code"),
        schema="erp",
    )
    op.create_index("ix_erp_lead_sources_company_id", "lead_sources", ["company_id"], schema="erp")
    op.create_index(
        "uq_lead_sources_global_code",
        "lead_sources",
        ["code"],
        unique=True,
        schema="erp",
        postgresql_where=sa.text("company_id IS NULL"),
    )

    # 2. erp.prospects
    op.create_table(
        "prospects",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("website", sa.String(255), nullable=True),
        sa.Column("industry", sa.String(120), nullable=True),
        sa.Column("company_size", sa.String(64), nullable=True),
        sa.Column("address", sa.String(255), nullable=True),
        sa.Column("country", sa.String(80), nullable=True),
        sa.Column("phone", sa.String(40), nullable=True),
        sa.Column("email", sa.String(255), nullable=True),
        sa.Column(
            "source_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.lead_sources.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "owner_employee_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.employees.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("notes", sa.Text(), nullable=True),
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
        schema="erp",
    )
    op.create_index("ix_erp_prospects_company_id", "prospects", ["company_id"], schema="erp")
    op.create_index("ix_erp_prospects_name", "prospects", ["name"], schema="erp")
    op.create_index(
        "ix_erp_prospects_owner_employee_id", "prospects", ["owner_employee_id"], schema="erp"
    )
    op.create_index("ix_erp_prospects_status", "prospects", ["status"], schema="erp")

    # 3. erp.contacts
    op.create_table(
        "contacts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "prospect_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.prospects.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("first_name", sa.String(100), nullable=False),
        sa.Column("last_name", sa.String(100), nullable=False),
        sa.Column("display_name", sa.String(200), nullable=False),
        sa.Column("email", sa.String(255), nullable=True),
        sa.Column("phone", sa.String(40), nullable=True),
        sa.Column("job_title", sa.String(160), nullable=True),
        sa.Column("contact_type", sa.String(32), nullable=False, server_default="general"),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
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
        schema="erp",
    )
    op.create_index("ix_erp_contacts_company_id", "contacts", ["company_id"], schema="erp")
    op.create_index("ix_erp_contacts_prospect_id", "contacts", ["prospect_id"], schema="erp")
    op.create_index("ix_erp_contacts_email", "contacts", ["email"], schema="erp")
    op.create_index("ix_erp_contacts_status", "contacts", ["status"], schema="erp")

    # 4. erp.sales_pipelines
    op.create_table(
        "sales_pipelines",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("description", sa.String(500), nullable=True),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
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
        sa.UniqueConstraint("company_id", "name", name="uq_sales_pipelines_company_name"),
        schema="erp",
    )
    op.create_index(
        "ix_erp_sales_pipelines_company_id", "sales_pipelines", ["company_id"], schema="erp"
    )
    op.create_index(
        "uq_sales_pipelines_company_default",
        "sales_pipelines",
        ["company_id"],
        unique=True,
        schema="erp",
        postgresql_where=sa.text("is_default IS TRUE"),
    )

    # 5. erp.sales_pipeline_stages
    op.create_table(
        "sales_pipeline_stages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "pipeline_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.sales_pipelines.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("stage_order", sa.Integer(), nullable=False),
        sa.Column("probability_percent", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("category", sa.String(24), nullable=False, server_default="open"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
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
        sa.UniqueConstraint("pipeline_id", "name", name="uq_pipeline_stages_pipeline_name"),
        sa.UniqueConstraint("pipeline_id", "stage_order", name="uq_pipeline_stages_pipeline_order"),
        sa.CheckConstraint(
            "probability_percent >= 0 AND probability_percent <= 100",
            name="ck_sales_pipeline_stages_valid_stage_probability",
        ),
        schema="erp",
    )
    op.create_index(
        "ix_erp_sales_pipeline_stages_company_id",
        "sales_pipeline_stages",
        ["company_id"],
        schema="erp",
    )
    op.create_index(
        "ix_erp_sales_pipeline_stages_pipeline_id",
        "sales_pipeline_stages",
        ["pipeline_id"],
        schema="erp",
    )

    # 6. erp.opportunities
    op.create_table(
        "opportunities",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("opportunity_number", sa.String(64), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column(
            "prospect_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.prospects.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "primary_contact_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.contacts.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "pipeline_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.sales_pipelines.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "stage_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.sales_pipeline_stages.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "owner_employee_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.employees.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("estimated_value", sa.Numeric(14, 2), nullable=False, server_default="0.00"),
        sa.Column("currency", sa.String(12), nullable=False, server_default="USD"),
        sa.Column("expected_close_date", sa.Date(), nullable=True),
        sa.Column("probability_percent", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(24), nullable=False, server_default="open"),
        sa.Column("win_loss_reason", sa.String(500), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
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
        sa.UniqueConstraint(
            "company_id", "opportunity_number", name="uq_opportunities_company_num"
        ),
        sa.CheckConstraint(
            "probability_percent >= 0 AND probability_percent <= 100",
            name="ck_opportunities_valid_opportunity_probability",
        ),
        schema="erp",
    )
    op.create_index(
        "ix_erp_opportunities_company_id", "opportunities", ["company_id"], schema="erp"
    )
    op.create_index(
        "ix_erp_opportunities_prospect_id", "opportunities", ["prospect_id"], schema="erp"
    )
    op.create_index(
        "ix_erp_opportunities_primary_contact_id",
        "opportunities",
        ["primary_contact_id"],
        schema="erp",
    )
    op.create_index(
        "ix_erp_opportunities_pipeline_id", "opportunities", ["pipeline_id"], schema="erp"
    )
    op.create_index("ix_erp_opportunities_stage_id", "opportunities", ["stage_id"], schema="erp")
    op.create_index(
        "ix_erp_opportunities_owner_employee_id",
        "opportunities",
        ["owner_employee_id"],
        schema="erp",
    )
    op.create_index(
        "ix_erp_opportunities_expected_close_date",
        "opportunities",
        ["expected_close_date"],
        schema="erp",
    )
    op.create_index("ix_erp_opportunities_status", "opportunities", ["status"], schema="erp")

    # 7. erp.opportunity_stage_history
    op.create_table(
        "opportunity_stage_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "opportunity_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.opportunities.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "from_pipeline_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.sales_pipelines.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "to_pipeline_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.sales_pipelines.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "from_stage_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.sales_pipeline_stages.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "to_stage_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.sales_pipeline_stages.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("from_probability", sa.Integer(), nullable=True),
        sa.Column("to_probability", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(500), nullable=True),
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
        "ix_erp_opportunity_stage_history_company_id",
        "opportunity_stage_history",
        ["company_id"],
        schema="erp",
    )
    op.create_index(
        "ix_erp_opportunity_stage_history_opportunity_id",
        "opportunity_stage_history",
        ["opportunity_id"],
        schema="erp",
    )
    op.create_index(
        "ix_erp_opportunity_stage_history_changed_at",
        "opportunity_stage_history",
        ["changed_at"],
        schema="erp",
    )

    # 8. erp.leads
    op.create_table(
        "leads",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("lead_number", sa.String(64), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("lead_type", sa.String(24), nullable=False, server_default="company"),
        sa.Column("contact_name", sa.String(160), nullable=True),
        sa.Column("contact_email", sa.String(255), nullable=True),
        sa.Column("contact_phone", sa.String(40), nullable=True),
        sa.Column("prospect_name", sa.String(200), nullable=True),
        sa.Column(
            "source_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.lead_sources.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", sa.String(32), nullable=False, server_default="new"),
        sa.Column("rating", sa.String(24), nullable=True),
        sa.Column("priority", sa.String(24), nullable=False, server_default="medium"),
        sa.Column("industry", sa.String(120), nullable=True),
        sa.Column("estimated_value", sa.Numeric(14, 2), nullable=True),
        sa.Column("currency", sa.String(12), nullable=False, server_default="USD"),
        sa.Column(
            "assigned_employee_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.employees.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "qualification_status", sa.String(32), nullable=False, server_default="unqualified"
        ),
        sa.Column("next_follow_up_date", sa.Date(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("converted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "converted_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "converted_prospect_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.prospects.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "converted_contact_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.contacts.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "converted_opportunity_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.opportunities.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("conversion_idempotency_key", sa.String(120), nullable=True),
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
        sa.UniqueConstraint("company_id", "lead_number", name="uq_leads_company_number"),
        schema="erp",
    )
    op.create_index("ix_erp_leads_company_id", "leads", ["company_id"], schema="erp")
    op.create_index("ix_erp_leads_source_id", "leads", ["source_id"], schema="erp")
    op.create_index("ix_erp_leads_status", "leads", ["status"], schema="erp")
    op.create_index(
        "ix_erp_leads_assigned_employee_id", "leads", ["assigned_employee_id"], schema="erp"
    )
    op.create_index(
        "ix_erp_leads_next_follow_up_date", "leads", ["next_follow_up_date"], schema="erp"
    )
    op.create_index(
        "uq_leads_company_conversion_key",
        "leads",
        ["company_id", "conversion_idempotency_key"],
        unique=True,
        schema="erp",
        postgresql_where=sa.text("conversion_idempotency_key IS NOT NULL"),
    )

    # 9. erp.lead_assignment_history
    op.create_table(
        "lead_assignment_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "lead_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.leads.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "previous_employee_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.employees.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "assigned_employee_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.employees.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column(
            "assigned_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "assigned_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        schema="erp",
    )
    op.create_index(
        "ix_erp_lead_assignment_history_company_id",
        "lead_assignment_history",
        ["company_id"],
        schema="erp",
    )
    op.create_index(
        "ix_erp_lead_assignment_history_lead_id",
        "lead_assignment_history",
        ["lead_id"],
        schema="erp",
    )
    op.create_index(
        "ix_erp_lead_assignment_history_assigned_employee_id",
        "lead_assignment_history",
        ["assigned_employee_id"],
        schema="erp",
    )
    op.create_index(
        "ix_erp_lead_assignment_history_assigned_at",
        "lead_assignment_history",
        ["assigned_at"],
        schema="erp",
    )

    # 10. erp.activities
    op.create_table(
        "activities",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("activity_type", sa.String(32), nullable=False),
        sa.Column("subject", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("start_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("end_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "assigned_employee_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.employees.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "lead_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.leads.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "contact_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.contacts.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "prospect_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.prospects.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "opportunity_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.opportunities.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", sa.String(24), nullable=False, server_default="open"),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("outcome", sa.String(500), nullable=True),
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
        sa.CheckConstraint(
            "end_time IS NULL OR start_time IS NULL OR end_time >= start_time",
            name="ck_activities_valid_activity_time_range",
        ),
        schema="erp",
    )
    op.create_index("ix_erp_activities_company_id", "activities", ["company_id"], schema="erp")
    op.create_index(
        "ix_erp_activities_activity_type", "activities", ["activity_type"], schema="erp"
    )
    op.create_index("ix_erp_activities_due_date", "activities", ["due_date"], schema="erp")
    op.create_index(
        "ix_erp_activities_assigned_employee_id",
        "activities",
        ["assigned_employee_id"],
        schema="erp",
    )
    op.create_index("ix_erp_activities_lead_id", "activities", ["lead_id"], schema="erp")
    op.create_index("ix_erp_activities_contact_id", "activities", ["contact_id"], schema="erp")
    op.create_index("ix_erp_activities_prospect_id", "activities", ["prospect_id"], schema="erp")
    op.create_index(
        "ix_erp_activities_opportunity_id", "activities", ["opportunity_id"], schema="erp"
    )
    op.create_index("ix_erp_activities_status", "activities", ["status"], schema="erp")


def downgrade() -> None:
    op.drop_table("activities", schema="erp")
    op.drop_table("lead_assignment_history", schema="erp")
    op.drop_table("leads", schema="erp")
    op.drop_table("opportunity_stage_history", schema="erp")
    op.drop_table("opportunities", schema="erp")
    op.drop_table("sales_pipeline_stages", schema="erp")
    op.drop_table("sales_pipelines", schema="erp")
    op.drop_table("contacts", schema="erp")
    op.drop_table("prospects", schema="erp")
    op.drop_table("lead_sources", schema="erp")
