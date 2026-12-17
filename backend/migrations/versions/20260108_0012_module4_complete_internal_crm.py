"""Module 4 Internal CRM & Sales Management complete schema, cycle triggers & internal RLS.

Revision ID: 20260108_0012
Revises: 20260107_0011
Create Date: 2026-01-08 10:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260108_0012"
down_revision: str | None = "20260107_0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INTERNAL_ONLY_RLS_TABLES: tuple[str, ...] = (
    "erp.prospects",
    "erp.contacts",
    "erp.leads",
    "erp.opportunities",
    "erp.activities",
    "erp.crm_exchange_rates",
    "erp.crm_campaigns",
    "erp.crm_email_messages",
    "erp.crm_calendar_connections",
    "erp.crm_commission_calculations",
    "erp.crm_import_export_jobs",
)


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Extend existing Phase 2C CRM tables
    # ------------------------------------------------------------------
    op.add_column(
        "prospects",
        sa.Column(
            "parent_prospect_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.prospects.id", ondelete="SET NULL"),
            nullable=True,
        ),
        schema="erp",
    )
    op.add_column(
        "prospects",
        sa.Column("account_classification", sa.String(48), nullable=False, server_default="standard"),
        schema="erp",
    )
    op.add_column("prospects", sa.Column("registration_number", sa.String(80), nullable=True), schema="erp")
    op.add_column("prospects", sa.Column("tax_id", sa.String(80), nullable=True), schema="erp")
    op.add_column(
        "prospects",
        sa.Column("billing_address", postgresql.JSONB(), nullable=False, server_default="{}"),
        schema="erp",
    )
    op.add_column(
        "prospects",
        sa.Column("shipping_address", postgresql.JSONB(), nullable=False, server_default="{}"),
        schema="erp",
    )
    op.add_column(
        "prospects",
        sa.Column("additional_phones", postgresql.JSONB(), nullable=False, server_default="[]"),
        schema="erp",
    )
    op.add_column(
        "prospects",
        sa.Column("additional_emails", postgresql.JSONB(), nullable=False, server_default="[]"),
        schema="erp",
    )
    op.add_column(
        "prospects",
        sa.Column("social_profiles", postgresql.JSONB(), nullable=False, server_default="{}"),
        schema="erp",
    )
    op.add_column(
        "prospects",
        sa.Column("tags", postgresql.JSONB(), nullable=False, server_default="[]"),
        schema="erp",
    )
    op.add_column(
        "prospects",
        sa.Column("custom_fields", postgresql.JSONB(), nullable=False, server_default="{}"),
        schema="erp",
    )
    op.add_column(
        "prospects",
        sa.Column("visibility_scope", sa.String(24), nullable=False, server_default="company"),
        schema="erp",
    )
    op.add_column(
        "prospects",
        sa.Column(
            "merged_into_prospect_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.prospects.id", ondelete="SET NULL"),
            nullable=True,
        ),
        schema="erp",
    )
    op.create_index("ix_erp_prospects_parent_prospect_id", "prospects", ["parent_prospect_id"], schema="erp")

    op.add_column("contacts", sa.Column("decision_authority", sa.String(48), nullable=True), schema="erp")
    op.add_column(
        "contacts",
        sa.Column("additional_phones", postgresql.JSONB(), nullable=False, server_default="[]"),
        schema="erp",
    )
    op.add_column(
        "contacts",
        sa.Column("additional_emails", postgresql.JSONB(), nullable=False, server_default="[]"),
        schema="erp",
    )
    op.add_column(
        "contacts",
        sa.Column("social_profiles", postgresql.JSONB(), nullable=False, server_default="{}"),
        schema="erp",
    )
    op.add_column(
        "contacts",
        sa.Column("tags", postgresql.JSONB(), nullable=False, server_default="[]"),
        schema="erp",
    )
    op.add_column(
        "contacts",
        sa.Column("custom_fields", postgresql.JSONB(), nullable=False, server_default="{}"),
        schema="erp",
    )
    op.add_column(
        "contacts",
        sa.Column("sensitive_metadata", postgresql.JSONB(), nullable=False, server_default="{}"),
        schema="erp",
    )
    op.add_column(
        "contacts",
        sa.Column(
            "merged_into_contact_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.contacts.id", ondelete="SET NULL"),
            nullable=True,
        ),
        schema="erp",
    )

    op.add_column(
        "sales_pipelines",
        sa.Column(
            "owner_employee_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.employees.id", ondelete="SET NULL"),
            nullable=True,
        ),
        schema="erp",
    )
    op.add_column(
        "sales_pipelines",
        sa.Column("visibility_scope", sa.String(24), nullable=False, server_default="company"),
        schema="erp",
    )

    op.add_column(
        "sales_pipeline_stages",
        sa.Column("required_fields", postgresql.JSONB(), nullable=False, server_default="[]"),
        schema="erp",
    )
    op.add_column(
        "sales_pipeline_stages",
        sa.Column("entry_rules", postgresql.JSONB(), nullable=False, server_default="{}"),
        schema="erp",
    )
    op.add_column(
        "sales_pipeline_stages",
        sa.Column("exit_rules", postgresql.JSONB(), nullable=False, server_default="{}"),
        schema="erp",
    )
    op.add_column(
        "sales_pipeline_stages",
        sa.Column("stalled_after_days", sa.Integer(), nullable=False, server_default="14"),
        schema="erp",
    )

    op.add_column(
        "opportunities",
        sa.Column("base_currency", sa.String(12), nullable=False, server_default="USD"),
        schema="erp",
    )
    op.add_column("opportunities", sa.Column("normalized_value", sa.Numeric(14, 2), nullable=True), schema="erp")
    op.add_column(
        "opportunities",
        sa.Column("exchange_rate_used", sa.Numeric(16, 6), nullable=False, server_default="1.000000"),
        schema="erp",
    )
    op.add_column("opportunities", sa.Column("actual_close_date", sa.Date(), nullable=True), schema="erp")
    op.add_column(
        "opportunities",
        sa.Column("forecast_category", sa.String(32), nullable=False, server_default="pipeline"),
        schema="erp",
    )
    op.add_column(
        "opportunities",
        sa.Column(
            "lead_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.leads.id", ondelete="SET NULL"),
            nullable=True,
        ),
        schema="erp",
    )
    op.add_column("opportunities", sa.Column("campaign_id", postgresql.UUID(as_uuid=True), nullable=True), schema="erp")
    op.add_column("opportunities", sa.Column("territory_id", postgresql.UUID(as_uuid=True), nullable=True), schema="erp")
    op.add_column(
        "opportunities",
        sa.Column(
            "source_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.lead_sources.id", ondelete="SET NULL"),
            nullable=True,
        ),
        schema="erp",
    )
    op.add_column(
        "opportunities",
        sa.Column("competitors", postgresql.JSONB(), nullable=False, server_default="[]"),
        schema="erp",
    )
    op.add_column(
        "opportunities",
        sa.Column("risks", postgresql.JSONB(), nullable=False, server_default="[]"),
        schema="erp",
    )
    op.add_column("opportunities", sa.Column("requirements_summary", sa.Text(), nullable=True), schema="erp")
    op.add_column(
        "opportunities",
        sa.Column("decision_makers", postgresql.JSONB(), nullable=False, server_default="[]"),
        schema="erp",
    )
    op.add_column("opportunities", sa.Column("next_action", sa.String(300), nullable=True), schema="erp")
    op.add_column(
        "opportunities",
        sa.Column("visibility_scope", sa.String(24), nullable=False, server_default="company"),
        schema="erp",
    )
    op.add_column(
        "opportunities",
        sa.Column(
            "merged_into_opportunity_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.opportunities.id", ondelete="SET NULL"),
            nullable=True,
        ),
        schema="erp",
    )

    op.add_column(
        "opportunity_stage_history",
        sa.Column("duration_seconds", sa.Integer(), nullable=True),
        schema="erp",
    )

    op.add_column(
        "leads",
        sa.Column("capture_channel", sa.String(32), nullable=False, server_default="manual"),
        schema="erp",
    )
    op.add_column("leads", sa.Column("campaign_id", postgresql.UUID(as_uuid=True), nullable=True), schema="erp")
    op.add_column("leads", sa.Column("territory_id", postgresql.UUID(as_uuid=True), nullable=True), schema="erp")
    op.add_column("leads", sa.Column("lead_score", sa.Integer(), nullable=False, server_default="0"), schema="erp")
    op.add_column("leads", sa.Column("lead_grade", sa.String(8), nullable=True), schema="erp")
    op.add_column("leads", sa.Column("first_responded_at", sa.DateTime(timezone=True), nullable=True), schema="erp")
    op.add_column("leads", sa.Column("disqualification_reason", sa.String(300), nullable=True), schema="erp")
    op.add_column("leads", sa.Column("lost_reason", sa.String(300), nullable=True), schema="erp")
    op.add_column("leads", sa.Column("reengaged_at", sa.DateTime(timezone=True), nullable=True), schema="erp")
    op.add_column("leads", sa.Column("last_activity_at", sa.DateTime(timezone=True), nullable=True), schema="erp")
    op.add_column(
        "leads",
        sa.Column("tags", postgresql.JSONB(), nullable=False, server_default="[]"),
        schema="erp",
    )
    op.add_column(
        "leads",
        sa.Column("custom_fields", postgresql.JSONB(), nullable=False, server_default="{}"),
        schema="erp",
    )
    op.add_column(
        "leads",
        sa.Column(
            "merged_into_lead_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.leads.id", ondelete="SET NULL"),
            nullable=True,
        ),
        schema="erp",
    )
    op.create_index("ix_erp_leads_lead_score", "leads", ["lead_score"], schema="erp")

    op.add_column(
        "lead_assignment_history",
        sa.Column("assignment_method", sa.String(32), nullable=False, server_default="manual"),
        schema="erp",
    )
    op.add_column(
        "lead_assignment_history",
        sa.Column("assignment_rule_id", postgresql.UUID(as_uuid=True), nullable=True),
        schema="erp",
    )

    op.add_column("activities", sa.Column("duration_minutes", sa.Integer(), nullable=True), schema="erp")
    op.add_column(
        "activities",
        sa.Column("participants", postgresql.JSONB(), nullable=False, server_default="[]"),
        schema="erp",
    )
    op.add_column("activities", sa.Column("recurrence_rule", sa.String(120), nullable=True), schema="erp")
    op.add_column("activities", sa.Column("reminder_at", sa.DateTime(timezone=True), nullable=True), schema="erp")
    op.add_column(
        "activities",
        sa.Column(
            "delegated_from_employee_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("erp.employees.id", ondelete="SET NULL"),
            nullable=True,
        ),
        schema="erp",
    )
    op.add_column("activities", sa.Column("external_calendar_event_id", sa.String(160), nullable=True), schema="erp")
    op.add_column("activities", sa.Column("calendar_connection_id", postgresql.UUID(as_uuid=True), nullable=True), schema="erp")

    # ------------------------------------------------------------------
    # 2. CRM Growth Tables (Accounts, Contacts, FX, Campaigns, Scoring, Territories & Teams)
    # ------------------------------------------------------------------
    op.create_table(
        "crm_account_team_members",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("prospect_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.prospects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="CASCADE"), nullable=False),
        sa.Column("team_role", sa.String(48), nullable=False, server_default="account_executive"),
        sa.Column("access_level", sa.String(24), nullable=False, server_default="read_write"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("prospect_id", "employee_id", name="uq_crm_acct_team_emp"),
        schema="erp",
    )
    op.create_index("ix_erp_crm_account_team_members_company_id", "crm_account_team_members", ["company_id"], schema="erp")
    op.create_index("ix_erp_crm_account_team_members_prospect_id", "crm_account_team_members", ["prospect_id"], schema="erp")
    op.create_index("ix_erp_crm_account_team_members_employee_id", "crm_account_team_members", ["employee_id"], schema="erp")

    op.create_table(
        "crm_account_notes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("prospect_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.prospects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("contact_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.contacts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("title", sa.String(180), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("is_pinned", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_crm_account_notes_company_id", "crm_account_notes", ["company_id"], schema="erp")
    op.create_index("ix_erp_crm_account_notes_prospect_id", "crm_account_notes", ["prospect_id"], schema="erp")

    op.create_table(
        "crm_contact_relationships",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("contact_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.contacts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("related_contact_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.contacts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("relationship_type", sa.String(64), nullable=False),
        sa.Column("notes", sa.String(300), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("contact_id <> related_contact_id", name="ck_crm_contact_relationships_no_self_contact_rel"),
        schema="erp",
    )
    op.create_index("ix_erp_crm_contact_relationships_company_id", "crm_contact_relationships", ["company_id"], schema="erp")
    op.create_index("ix_erp_crm_contact_relationships_contact_id", "crm_contact_relationships", ["contact_id"], schema="erp")

    op.create_table(
        "crm_exchange_rates",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("from_currency", sa.String(12), nullable=False),
        sa.Column("to_currency", sa.String(12), nullable=False),
        sa.Column("rate", sa.Numeric(16, 6), nullable=False),
        sa.Column("rate_date", sa.Date(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("source", sa.String(48), nullable=False, server_default="manual"),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("company_id", "from_currency", "to_currency", "rate_date", name="uq_crm_fx_pair_date"),
        sa.CheckConstraint("rate > 0", name="ck_crm_exchange_rates_positive_fx_rate"),
        schema="erp",
    )
    op.create_index("ix_erp_crm_exchange_rates_company_id", "crm_exchange_rates", ["company_id"], schema="erp")
    op.create_index("ix_erp_crm_exchange_rates_from_currency", "crm_exchange_rates", ["from_currency"], schema="erp")
    op.create_index("ix_erp_crm_exchange_rates_to_currency", "crm_exchange_rates", ["to_currency"], schema="erp")
    op.create_index("ix_erp_crm_exchange_rates_rate_date", "crm_exchange_rates", ["rate_date"], schema="erp")

    op.create_table(
        "crm_campaigns",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("campaign_type", sa.String(48), nullable=False, server_default="email"),
        sa.Column("objective", sa.String(300), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="planned"),
        sa.Column("budget_amount", sa.Numeric(14, 2), nullable=False, server_default="0.00"),
        sa.Column("actual_cost", sa.Numeric(14, 2), nullable=False, server_default="0.00"),
        sa.Column("currency", sa.String(12), nullable=False, server_default="USD"),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("owner_employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("company_id", "code", name="uq_crm_campaigns_company_code"),
        sa.CheckConstraint("end_date IS NULL OR start_date IS NULL OR end_date >= start_date", name="ck_crm_campaigns_valid_campaign_dates"),
        schema="erp",
    )
    op.create_index("ix_erp_crm_campaigns_company_id", "crm_campaigns", ["company_id"], schema="erp")
    op.create_index("ix_erp_crm_campaigns_status", "crm_campaigns", ["status"], schema="erp")

    op.create_table(
        "crm_campaign_members",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("campaign_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.crm_campaigns.id", ondelete="CASCADE"), nullable=False),
        sa.Column("lead_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.leads.id", ondelete="CASCADE"), nullable=True),
        sa.Column("contact_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.contacts.id", ondelete="CASCADE"), nullable=True),
        sa.Column("response_status", sa.String(32), nullable=False, server_default="sent"),
        sa.Column("responded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_crm_campaign_members_company_id", "crm_campaign_members", ["company_id"], schema="erp")
    op.create_index("ix_erp_crm_campaign_members_campaign_id", "crm_campaign_members", ["campaign_id"], schema="erp")
    op.create_index("ix_erp_crm_campaign_members_lead_id", "crm_campaign_members", ["lead_id"], schema="erp")
    op.create_index("ix_erp_crm_campaign_members_contact_id", "crm_campaign_members", ["contact_id"], schema="erp")

    op.create_table(
        "crm_campaign_attributions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("campaign_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.crm_campaigns.id", ondelete="CASCADE"), nullable=False),
        sa.Column("lead_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.leads.id", ondelete="SET NULL"), nullable=True),
        sa.Column("opportunity_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.opportunities.id", ondelete="CASCADE"), nullable=True),
        sa.Column("attribution_model", sa.String(24), nullable=False, server_default="multi_touch"),
        sa.Column("touch_weight", sa.Numeric(5, 4), nullable=False, server_default="1.0000"),
        sa.Column("touchpoint_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_crm_campaign_attributions_company_id", "crm_campaign_attributions", ["company_id"], schema="erp")
    op.create_index("ix_erp_crm_campaign_attributions_campaign_id", "crm_campaign_attributions", ["campaign_id"], schema="erp")
    op.create_index("ix_erp_crm_campaign_attributions_lead_id", "crm_campaign_attributions", ["lead_id"], schema="erp")
    op.create_index("ix_erp_crm_campaign_attributions_opportunity_id", "crm_campaign_attributions", ["opportunity_id"], schema="erp")

    op.create_table(
        "crm_scoring_rules",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("category", sa.String(32), nullable=False, server_default="demographic"),
        sa.Column("field_name", sa.String(80), nullable=False),
        sa.Column("operator", sa.String(24), nullable=False, server_default="equals"),
        sa.Column("expected_value", sa.String(200), nullable=False),
        sa.Column("points_delta", sa.Integer(), nullable=False),
        sa.Column("qualification_threshold", sa.Integer(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("company_id", "code", name="uq_crm_scoring_rule_code"),
        schema="erp",
    )
    op.create_index("ix_erp_crm_scoring_rules_company_id", "crm_scoring_rules", ["company_id"], schema="erp")

    op.create_table(
        "crm_lead_score_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("lead_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.leads.id", ondelete="CASCADE"), nullable=False),
        sa.Column("previous_score", sa.Integer(), nullable=False),
        sa.Column("new_score", sa.Integer(), nullable=False),
        sa.Column("delta", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(300), nullable=False),
        sa.Column("rule_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.crm_scoring_rules.id", ondelete="SET NULL"), nullable=True),
        sa.Column("changed_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_crm_lead_score_history_company_id", "crm_lead_score_history", ["company_id"], schema="erp")
    op.create_index("ix_erp_crm_lead_score_history_lead_id", "crm_lead_score_history", ["lead_id"], schema="erp")
    op.create_index("ix_erp_crm_lead_score_history_changed_at", "crm_lead_score_history", ["changed_at"], schema="erp")

    op.create_table(
        "crm_lead_assignment_rules",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("assignment_mode", sa.String(24), nullable=False, server_default="round_robin"),
        sa.Column("criteria_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("candidate_employee_ids", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("territory_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("round_robin_cursor", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("priority_order", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("company_id", "code", name="uq_crm_assign_rule_code"),
        schema="erp",
    )
    op.create_index("ix_erp_crm_lead_assignment_rules_company_id", "crm_lead_assignment_rules", ["company_id"], schema="erp")

    op.create_table(
        "crm_sales_territories",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("parent_territory_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.crm_sales_territories.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("territory_type", sa.String(32), nullable=False, server_default="geographic"),
        sa.Column("region_rules", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("owner_employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="SET NULL"), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("company_id", "code", name="uq_crm_territory_code"),
        sa.CheckConstraint("parent_territory_id IS NULL OR parent_territory_id <> id", name="ck_crm_sales_territories_no_self_territory"),
        schema="erp",
    )
    op.create_index("ix_erp_crm_sales_territories_company_id", "crm_sales_territories", ["company_id"], schema="erp")

    op.create_table(
        "crm_territory_assignments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("territory_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.crm_sales_territories.id", ondelete="CASCADE"), nullable=False),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role_label", sa.String(48), nullable=False, server_default="rep"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("assigned_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_crm_territory_assignments_company_id", "crm_territory_assignments", ["company_id"], schema="erp")
    op.create_index("ix_erp_crm_territory_assignments_territory_id", "crm_territory_assignments", ["territory_id"], schema="erp")
    op.create_index("ix_erp_crm_territory_assignments_employee_id", "crm_territory_assignments", ["employee_id"], schema="erp")

    op.create_table(
        "crm_sales_teams",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("org_team_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.teams.id", ondelete="SET NULL"), nullable=True),
        sa.Column("territory_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.crm_sales_territories.id", ondelete="SET NULL"), nullable=True),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("leader_employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="SET NULL"), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("company_id", "code", name="uq_crm_sales_team_code"),
        schema="erp",
    )
    op.create_index("ix_erp_crm_sales_teams_company_id", "crm_sales_teams", ["company_id"], schema="erp")

    op.create_table(
        "crm_sales_team_members",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("sales_team_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.crm_sales_teams.id", ondelete="CASCADE"), nullable=False),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="CASCADE"), nullable=False),
        sa.Column("member_role", sa.String(48), nullable=False, server_default="rep"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("sales_team_id", "employee_id", name="uq_crm_sales_team_emp"),
        schema="erp",
    )
    op.create_index("ix_erp_crm_sales_team_members_company_id", "crm_sales_team_members", ["company_id"], schema="erp")
    op.create_index("ix_erp_crm_sales_team_members_sales_team_id", "crm_sales_team_members", ["sales_team_id"], schema="erp")
    op.create_index("ix_erp_crm_sales_team_members_employee_id", "crm_sales_team_members", ["employee_id"], schema="erp")

    # ------------------------------------------------------------------
    # 3. CRM Revenue Tables (Deal Ops, Comms, Targets, Forecasts, Commissions, Sequences, Auto, Import)
    # ------------------------------------------------------------------
    op.create_table(
        "crm_opportunity_team_members",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("opportunity_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.opportunities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role_name", sa.String(48), nullable=False, server_default="solution_architect"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("opportunity_id", "employee_id", name="uq_crm_opp_team_emp"),
        schema="erp",
    )
    op.create_index("ix_erp_crm_opportunity_team_members_company_id", "crm_opportunity_team_members", ["company_id"], schema="erp")
    op.create_index("ix_erp_crm_opportunity_team_members_opportunity_id", "crm_opportunity_team_members", ["opportunity_id"], schema="erp")

    op.create_table(
        "crm_opportunity_contacts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("opportunity_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.opportunities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("contact_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.contacts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role_name", sa.String(48), nullable=False, server_default="champion"),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("opportunity_id", "contact_id", name="uq_crm_opp_contact"),
        schema="erp",
    )
    op.create_index("ix_erp_crm_opportunity_contacts_opportunity_id", "crm_opportunity_contacts", ["opportunity_id"], schema="erp")

    op.create_table(
        "crm_opportunity_splits",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("opportunity_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.opportunities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="CASCADE"), nullable=False),
        sa.Column("split_percent", sa.Numeric(5, 2), nullable=False),
        sa.Column("split_type", sa.String(32), nullable=False, server_default="revenue"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("opportunity_id", "employee_id", name="uq_crm_opp_split_emp"),
        sa.CheckConstraint("split_percent > 0 AND split_percent <= 100", name="ck_crm_opportunity_splits_valid_split_percent"),
        schema="erp",
    )
    op.create_index("ix_erp_crm_opportunity_splits_company_id", "crm_opportunity_splits", ["company_id"], schema="erp")
    op.create_index("ix_erp_crm_opportunity_splits_opportunity_id", "crm_opportunity_splits", ["opportunity_id"], schema="erp")

    op.create_table(
        "crm_opportunity_line_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("opportunity_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.opportunities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("item_type", sa.String(24), nullable=False, server_default="service"),
        sa.Column("external_item_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("item_code", sa.String(64), nullable=False),
        sa.Column("item_name", sa.String(200), nullable=False),
        sa.Column("quantity", sa.Numeric(12, 2), nullable=False, server_default="1.00"),
        sa.Column("unit_price", sa.Numeric(14, 2), nullable=False),
        sa.Column("discount_percent", sa.Numeric(5, 2), nullable=False, server_default="0.00"),
        sa.Column("tax_rate_percent", sa.Numeric(5, 2), nullable=False, server_default="0.00"),
        sa.Column("line_total", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(12), nullable=False, server_default="USD"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_crm_opportunity_line_items_company_id", "crm_opportunity_line_items", ["company_id"], schema="erp")
    op.create_index("ix_erp_crm_opportunity_line_items_opportunity_id", "crm_opportunity_line_items", ["opportunity_id"], schema="erp")

    op.create_table(
        "crm_opportunity_commercial_links",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("opportunity_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.opportunities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("doc_type", sa.String(32), nullable=False),
        sa.Column("external_doc_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("doc_reference", sa.String(80), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("commercial_status", sa.String(32), nullable=False, server_default="draft"),
        sa.Column("approval_status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("commercial_value", sa.Numeric(14, 2), nullable=False, server_default="0.00"),
        sa.Column("currency", sa.String(12), nullable=False, server_default="USD"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("opportunity_id", "doc_type", "external_doc_id", name="uq_crm_opp_comm_doc"),
        schema="erp",
    )
    op.create_index("ix_erp_crm_opportunity_commercial_links_company_id", "crm_opportunity_commercial_links", ["company_id"], schema="erp")
    op.create_index("ix_erp_crm_opportunity_commercial_links_opportunity_id", "crm_opportunity_commercial_links", ["opportunity_id"], schema="erp")

    op.create_table(
        "crm_opportunity_close_date_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("opportunity_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.opportunities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("previous_close_date", sa.Date(), nullable=True),
        sa.Column("new_close_date", sa.Date(), nullable=False),
        sa.Column("reason", sa.String(300), nullable=True),
        sa.Column("changed_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_crm_opportunity_close_date_history_opportunity_id", "crm_opportunity_close_date_history", ["opportunity_id"], schema="erp")

    op.create_table(
        "crm_opportunity_notes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("opportunity_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.opportunities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(180), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_crm_opportunity_notes_company_id", "crm_opportunity_notes", ["company_id"], schema="erp")
    op.create_index("ix_erp_crm_opportunity_notes_opportunity_id", "crm_opportunity_notes", ["opportunity_id"], schema="erp")

    op.create_table(
        "crm_opportunity_documents",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("opportunity_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.opportunities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("document_name", sa.String(200), nullable=False),
        sa.Column("storage_key", sa.String(512), unique=True, nullable=False),
        sa.Column("mime_type", sa.String(120), nullable=False),
        sa.Column("file_size_bytes", sa.Integer(), nullable=False),
        sa.Column("uploaded_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_crm_opportunity_documents_company_id", "crm_opportunity_documents", ["company_id"], schema="erp")
    op.create_index("ix_erp_crm_opportunity_documents_opportunity_id", "crm_opportunity_documents", ["opportunity_id"], schema="erp")

    op.create_table(
        "crm_email_templates",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("subject_template", sa.String(300), nullable=False),
        sa.Column("body_html", sa.Text(), nullable=False),
        sa.Column("body_text", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("company_id", "code", name="uq_crm_email_tpl_code"),
        schema="erp",
    )
    op.create_index("ix_erp_crm_email_templates_company_id", "crm_email_templates", ["company_id"], schema="erp")

    op.create_table(
        "crm_suppression_list",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("reason", sa.String(48), nullable=False, server_default="unsubscribed"),
        sa.Column("suppressed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("company_id", "email", name="uq_crm_suppress_company_email"),
        schema="erp",
    )
    op.create_index("ix_erp_crm_suppression_list_company_id", "crm_suppression_list", ["company_id"], schema="erp")
    op.create_index("ix_erp_crm_suppression_list_email", "crm_suppression_list", ["email"], schema="erp")

    op.create_table(
        "crm_email_messages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("direction", sa.String(16), nullable=False, server_default="outbound"),
        sa.Column("thread_id", sa.String(120), nullable=False),
        sa.Column("message_id", sa.String(160), unique=True, nullable=False),
        sa.Column("to_email", sa.String(255), nullable=False),
        sa.Column("from_email", sa.String(255), nullable=False),
        sa.Column("subject", sa.String(300), nullable=False),
        sa.Column("body_preview", sa.String(500), nullable=True),
        sa.Column("delivery_status", sa.String(32), nullable=False, server_default="queued"),
        sa.Column("outbox_event_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("prospect_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.prospects.id", ondelete="SET NULL"), nullable=True),
        sa.Column("contact_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.contacts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("lead_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.leads.id", ondelete="SET NULL"), nullable=True),
        sa.Column("opportunity_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.opportunities.id", ondelete="SET NULL"), nullable=True),
        sa.Column("bounce_reason", sa.String(300), nullable=True),
        sa.Column("sent_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_crm_email_messages_company_id", "crm_email_messages", ["company_id"], schema="erp")
    op.create_index("ix_erp_crm_email_messages_thread_id", "crm_email_messages", ["thread_id"], schema="erp")
    op.create_index("ix_erp_crm_email_messages_to_email", "crm_email_messages", ["to_email"], schema="erp")
    op.create_index("ix_erp_crm_email_messages_delivery_status", "crm_email_messages", ["delivery_status"], schema="erp")
    op.create_index("ix_erp_crm_email_messages_prospect_id", "crm_email_messages", ["prospect_id"], schema="erp")
    op.create_index("ix_erp_crm_email_messages_contact_id", "crm_email_messages", ["contact_id"], schema="erp")
    op.create_index("ix_erp_crm_email_messages_lead_id", "crm_email_messages", ["lead_id"], schema="erp")
    op.create_index("ix_erp_crm_email_messages_opportunity_id", "crm_email_messages", ["opportunity_id"], schema="erp")

    op.create_table(
        "crm_calendar_connections",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("account_email", sa.String(255), nullable=False),
        sa.Column("encrypted_access_token", sa.Text(), nullable=True),
        sa.Column("encrypted_refresh_token", sa.Text(), nullable=True),
        sa.Column("sync_cursor", sa.String(200), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="connected"),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("employee_id", "provider", name="uq_crm_cal_emp_provider"),
        schema="erp",
    )
    op.create_index("ix_erp_crm_calendar_connections_company_id", "crm_calendar_connections", ["company_id"], schema="erp")
    op.create_index("ix_erp_crm_calendar_connections_employee_id", "crm_calendar_connections", ["employee_id"], schema="erp")
    op.create_index("ix_erp_crm_calendar_connections_status", "crm_calendar_connections", ["status"], schema="erp")

    op.create_table(
        "crm_calendar_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("connection_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.crm_calendar_connections.id", ondelete="CASCADE"), nullable=False),
        sa.Column("activity_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.activities.id", ondelete="SET NULL"), nullable=True),
        sa.Column("external_event_id", sa.String(160), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("start_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("meeting_link", sa.String(500), nullable=True),
        sa.Column("attendees", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("sync_status", sa.String(24), nullable=False, server_default="synced"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("connection_id", "external_event_id", name="uq_crm_cal_ext_evt"),
        schema="erp",
    )
    op.create_index("ix_erp_crm_calendar_events_company_id", "crm_calendar_events", ["company_id"], schema="erp")
    op.create_index("ix_erp_crm_calendar_events_connection_id", "crm_calendar_events", ["connection_id"], schema="erp")
    op.create_index("ix_erp_crm_calendar_events_start_time", "crm_calendar_events", ["start_time"], schema="erp")

    op.create_table(
        "crm_sales_targets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("target_scope", sa.String(24), nullable=False),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="SET NULL"), nullable=True),
        sa.Column("sales_team_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.crm_sales_teams.id", ondelete="SET NULL"), nullable=True),
        sa.Column("territory_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.crm_sales_territories.id", ondelete="SET NULL"), nullable=True),
        sa.Column("period_type", sa.String(24), nullable=False, server_default="quarterly"),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("target_amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(12), nullable=False, server_default="USD"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_crm_sales_targets_company_id", "crm_sales_targets", ["company_id"], schema="erp")
    op.create_index("ix_erp_crm_sales_targets_employee_id", "crm_sales_targets", ["employee_id"], schema="erp")

    op.create_table(
        "crm_forecast_snapshots",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("reporting_currency", sa.String(12), nullable=False, server_default="USD"),
        sa.Column("pipeline_amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("best_case_amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("commit_amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("weighted_amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("won_amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("target_amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("adjusted_commit_amount", sa.Numeric(14, 2), nullable=True),
        sa.Column("adjustment_reason", sa.String(300), nullable=True),
        sa.Column("snapshot_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True),
        schema="erp",
    )
    op.create_index("ix_erp_crm_forecast_snapshots_company_id", "crm_forecast_snapshots", ["company_id"], schema="erp")
    op.create_index("ix_erp_crm_forecast_snapshots_snapshot_at", "crm_forecast_snapshots", ["snapshot_at"], schema="erp")

    op.create_table(
        "crm_commission_plans",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("basis", sa.String(24), nullable=False, server_default="revenue"),
        sa.Column("tiers_json", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("default_rate_percent", sa.Numeric(6, 3), nullable=False, server_default="5.000"),
        sa.Column("currency", sa.String(12), nullable=False, server_default="USD"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("company_id", "code", name="uq_crm_comm_plan_code"),
        schema="erp",
    )
    op.create_index("ix_erp_crm_commission_plans_company_id", "crm_commission_plans", ["company_id"], schema="erp")

    op.create_table(
        "crm_commission_periods",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("period_code", sa.String(48), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("reporting_currency", sa.String(12), nullable=False, server_default="USD"),
        sa.Column("status", sa.String(24), nullable=False, server_default="open"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("company_id", "period_code", name="uq_crm_comm_period_code"),
        schema="erp",
    )
    op.create_index("ix_erp_crm_commission_periods_company_id", "crm_commission_periods", ["company_id"], schema="erp")
    op.create_index("ix_erp_crm_commission_periods_status", "crm_commission_periods", ["status"], schema="erp")

    op.create_table(
        "crm_commission_calculations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("period_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.crm_commission_periods.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("plan_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.crm_commission_plans.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.employees.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("opportunity_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.opportunities.id", ondelete="SET NULL"), nullable=True),
        sa.Column("eligible_revenue", sa.Numeric(14, 2), nullable=False),
        sa.Column("commission_rate_percent", sa.Numeric(6, 3), nullable=False),
        sa.Column("commission_amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("clawback_amount", sa.Numeric(14, 2), nullable=False, server_default="0.00"),
        sa.Column("net_commission", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(12), nullable=False, server_default="USD"),
        sa.Column("status", sa.String(24), nullable=False, server_default="preview"),
        sa.Column("payout_status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("approved_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("adjustment_reason", sa.String(300), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_crm_commission_calculations_company_id", "crm_commission_calculations", ["company_id"], schema="erp")
    op.create_index("ix_erp_crm_commission_calculations_period_id", "crm_commission_calculations", ["period_id"], schema="erp")
    op.create_index("ix_erp_crm_commission_calculations_employee_id", "crm_commission_calculations", ["employee_id"], schema="erp")
    op.create_index("ix_erp_crm_commission_calculations_status", "crm_commission_calculations", ["status"], schema="erp")

    op.create_table(
        "crm_sales_sequences",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("business_days_only", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("company_id", "code", name="uq_crm_seq_company_code"),
        schema="erp",
    )
    op.create_index("ix_erp_crm_sales_sequences_company_id", "crm_sales_sequences", ["company_id"], schema="erp")

    op.create_table(
        "crm_sequence_steps",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("sequence_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.crm_sales_sequences.id", ondelete="CASCADE"), nullable=False),
        sa.Column("step_order", sa.Integer(), nullable=False),
        sa.Column("step_type", sa.String(24), nullable=False),
        sa.Column("wait_days", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("template_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.crm_email_templates.id", ondelete="SET NULL"), nullable=True),
        sa.Column("subject_or_title", sa.String(200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("sequence_id", "step_order", name="uq_crm_seq_step_order"),
        schema="erp",
    )
    op.create_index("ix_erp_crm_sequence_steps_sequence_id", "crm_sequence_steps", ["sequence_id"], schema="erp")

    op.create_table(
        "crm_sequence_enrollments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("sequence_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.crm_sales_sequences.id", ondelete="CASCADE"), nullable=False),
        sa.Column("lead_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.leads.id", ondelete="CASCADE"), nullable=True),
        sa.Column("contact_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.contacts.id", ondelete="CASCADE"), nullable=True),
        sa.Column("current_step_order", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(24), nullable=False, server_default="active"),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("enrolled_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_crm_sequence_enrollments_company_id", "crm_sequence_enrollments", ["company_id"], schema="erp")
    op.create_index("ix_erp_crm_sequence_enrollments_sequence_id", "crm_sequence_enrollments", ["sequence_id"], schema="erp")
    op.create_index("ix_erp_crm_sequence_enrollments_lead_id", "crm_sequence_enrollments", ["lead_id"], schema="erp")
    op.create_index("ix_erp_crm_sequence_enrollments_contact_id", "crm_sequence_enrollments", ["contact_id"], schema="erp")
    op.create_index("ix_erp_crm_sequence_enrollments_status", "crm_sequence_enrollments", ["status"], schema="erp")
    op.create_index("ix_erp_crm_sequence_enrollments_next_run_at", "crm_sequence_enrollments", ["next_run_at"], schema="erp")

    op.create_table(
        "crm_sequence_execution_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("enrollment_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.crm_sequence_enrollments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("step_order", sa.Integer(), nullable=False),
        sa.Column("step_type", sa.String(24), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("detail", sa.String(300), nullable=True),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_crm_sequence_execution_logs_enrollment_id", "crm_sequence_execution_logs", ["enrollment_id"], schema="erp")

    op.create_table(
        "crm_automation_rules",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("trigger_event", sa.String(64), nullable=False),
        sa.Column("conditions_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("action_type", sa.String(48), nullable=False),
        sa.Column("action_config", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("company_id", "code", name="uq_crm_auto_rule_code"),
        schema="erp",
    )
    op.create_index("ix_erp_crm_automation_rules_company_id", "crm_automation_rules", ["company_id"], schema="erp")
    op.create_index("ix_erp_crm_automation_rules_trigger_event", "crm_automation_rules", ["trigger_event"], schema="erp")

    op.create_table(
        "crm_automation_executions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("rule_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.crm_automation_rules.id", ondelete="CASCADE"), nullable=False),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="executed"),
        sa.Column("error_message", sa.String(500), nullable=True),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("rule_id", "idempotency_key", name="uq_crm_auto_exec_idem"),
        schema="erp",
    )
    op.create_index("ix_erp_crm_automation_executions_company_id", "crm_automation_executions", ["company_id"], schema="erp")
    op.create_index("ix_erp_crm_automation_executions_rule_id", "crm_automation_executions", ["rule_id"], schema="erp")

    op.create_table(
        "crm_import_export_jobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("erp.companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("job_type", sa.String(24), nullable=False),
        sa.Column("entity_type", sa.String(32), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("total_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("processed_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("errors_json", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("storage_key", sa.String(512), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema="erp",
    )
    op.create_index("ix_erp_crm_import_export_jobs_company_id", "crm_import_export_jobs", ["company_id"], schema="erp")
    op.create_index("ix_erp_crm_import_export_jobs_status", "crm_import_export_jobs", ["status"], schema="erp")

    # ------------------------------------------------------------------
    # 4. PostgreSQL Hierarchy Cycle Prevention Triggers (Prospects & Territories)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TRIGGER trg_prevent_prospect_hierarchy_cycle
        BEFORE INSERT OR UPDATE OF parent_prospect_id
        ON erp.prospects
        FOR EACH ROW
        EXECUTE FUNCTION erp.prevent_hierarchy_cycle('parent_prospect_id');
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_prevent_territory_hierarchy_cycle
        BEFORE INSERT OR UPDATE OF parent_territory_id
        ON erp.crm_sales_territories
        FOR EACH ROW
        EXECUTE FUNCTION erp.prevent_hierarchy_cycle('parent_territory_id');
        """
    )

    # ------------------------------------------------------------------
    # 5. PostgreSQL FORCE ROW LEVEL SECURITY (Internal Plane Isolation)
    # ------------------------------------------------------------------
    for table in _INTERNAL_ONLY_RLS_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE POLICY internal_crm_plane_isolation ON {table}
            USING (COALESCE(current_setting('app.current_scope', true), '') <> 'tenant')
            WITH CHECK (COALESCE(current_setting('app.current_scope', true), '') <> 'tenant')
            """
        )


def downgrade() -> None:
    for table in reversed(_INTERNAL_ONLY_RLS_TABLES):
        op.execute(f"DROP POLICY IF EXISTS internal_crm_plane_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")

    op.execute("DROP TRIGGER IF EXISTS trg_prevent_territory_hierarchy_cycle ON erp.crm_sales_territories")
    op.execute("DROP TRIGGER IF EXISTS trg_prevent_prospect_hierarchy_cycle ON erp.prospects")

    for tbl in (
        "crm_import_export_jobs",
        "crm_automation_executions",
        "crm_automation_rules",
        "crm_sequence_execution_logs",
        "crm_sequence_enrollments",
        "crm_sequence_steps",
        "crm_sales_sequences",
        "crm_commission_calculations",
        "crm_commission_periods",
        "crm_commission_plans",
        "crm_forecast_snapshots",
        "crm_sales_targets",
        "crm_calendar_events",
        "crm_calendar_connections",
        "crm_email_messages",
        "crm_suppression_list",
        "crm_email_templates",
        "crm_opportunity_documents",
        "crm_opportunity_notes",
        "crm_opportunity_close_date_history",
        "crm_opportunity_commercial_links",
        "crm_opportunity_line_items",
        "crm_opportunity_splits",
        "crm_opportunity_contacts",
        "crm_opportunity_team_members",
        "crm_sales_team_members",
        "crm_sales_teams",
        "crm_territory_assignments",
        "crm_sales_territories",
        "crm_lead_assignment_rules",
        "crm_lead_score_history",
        "crm_scoring_rules",
        "crm_campaign_attributions",
        "crm_campaign_members",
        "crm_campaigns",
        "crm_exchange_rates",
        "crm_contact_relationships",
        "crm_account_notes",
        "crm_account_team_members",
    ):
        op.drop_table(tbl, schema="erp")

    for col in (
        "calendar_connection_id",
        "external_calendar_event_id",
        "delegated_from_employee_id",
        "reminder_at",
        "recurrence_rule",
        "participants",
        "duration_minutes",
    ):
        op.drop_column("activities", col, schema="erp")

    op.drop_column("lead_assignment_history", "assignment_rule_id", schema="erp")
    op.drop_column("lead_assignment_history", "assignment_method", schema="erp")

    op.drop_index("ix_erp_leads_lead_score", table_name="leads", schema="erp")
    for col in (
        "merged_into_lead_id",
        "custom_fields",
        "tags",
        "last_activity_at",
        "reengaged_at",
        "lost_reason",
        "disqualification_reason",
        "first_responded_at",
        "lead_grade",
        "lead_score",
        "territory_id",
        "campaign_id",
        "capture_channel",
    ):
        op.drop_column("leads", col, schema="erp")

    op.drop_column("opportunity_stage_history", "duration_seconds", schema="erp")

    for col in (
        "merged_into_opportunity_id",
        "visibility_scope",
        "next_action",
        "decision_makers",
        "requirements_summary",
        "risks",
        "competitors",
        "source_id",
        "territory_id",
        "campaign_id",
        "lead_id",
        "forecast_category",
        "actual_close_date",
        "exchange_rate_used",
        "normalized_value",
        "base_currency",
    ):
        op.drop_column("opportunities", col, schema="erp")

    for col in ("stalled_after_days", "exit_rules", "entry_rules", "required_fields"):
        op.drop_column("sales_pipeline_stages", col, schema="erp")

    op.drop_column("sales_pipelines", "visibility_scope", schema="erp")
    op.drop_column("sales_pipelines", "owner_employee_id", schema="erp")

    for col in (
        "merged_into_contact_id",
        "sensitive_metadata",
        "custom_fields",
        "tags",
        "social_profiles",
        "additional_emails",
        "additional_phones",
        "decision_authority",
    ):
        op.drop_column("contacts", col, schema="erp")

    op.drop_index("ix_erp_prospects_parent_prospect_id", table_name="prospects", schema="erp")
    for col in (
        "merged_into_prospect_id",
        "visibility_scope",
        "custom_fields",
        "tags",
        "social_profiles",
        "additional_emails",
        "additional_phones",
        "shipping_address",
        "billing_address",
        "tax_id",
        "registration_number",
        "account_classification",
        "parent_prospect_id",
    ):
        op.drop_column("prospects", col, schema="erp")

