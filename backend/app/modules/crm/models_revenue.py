"""Module 4 CRM Revenue ORM models: Deals, Comms, Targets, Forecasts, Commissions & Sequences."""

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

# --- Opportunity Teams, Splits, Line Items, Commercial Links & History ---


class OpportunityTeamMember(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "crm_opportunity_team_members"
    __table_args__ = (
        UniqueConstraint("opportunity_id", "employee_id", name="uq_crm_opp_team_emp"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    opportunity_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.opportunities.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    employee_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("erp.employees.id", ondelete="CASCADE"), nullable=False
    )
    role_name: Mapped[str] = mapped_column(String(48), nullable=False, default="solution_architect")


class OpportunityContactRole(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "crm_opportunity_contacts"
    __table_args__ = (
        UniqueConstraint("opportunity_id", "contact_id", name="uq_crm_opp_contact"),
        {"schema": "erp"},
    )

    opportunity_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.opportunities.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    contact_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("erp.contacts.id", ondelete="CASCADE"), nullable=False
    )
    role_name: Mapped[str] = mapped_column(String(48), nullable=False, default="champion")
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class OpportunitySplit(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "crm_opportunity_splits"
    __table_args__ = (
        UniqueConstraint("opportunity_id", "employee_id", name="uq_crm_opp_split_emp"),
        CheckConstraint("split_percent > 0 AND split_percent <= 100", name="valid_split_percent"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    opportunity_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.opportunities.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    employee_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("erp.employees.id", ondelete="CASCADE"), nullable=False
    )
    split_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    split_type: Mapped[str] = mapped_column(String(32), nullable=False, default="revenue")


class OpportunityLineItem(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Products/services line items referencing Module 7 catalogue IDs."""

    __tablename__ = "crm_opportunity_line_items"
    __table_args__ = {"schema": "erp"}

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    opportunity_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.opportunities.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    item_type: Mapped[str] = mapped_column(String(24), nullable=False, default="service")
    external_item_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    item_code: Mapped[str] = mapped_column(String(64), nullable=False)
    item_name: Mapped[str] = mapped_column(String(200), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("1.00")
    )
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    discount_percent: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("0.00")
    )
    tax_rate_percent: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("0.00")
    )
    line_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(12), nullable=False, default="USD")


class OpportunityCommercialLink(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Module 8 Proposals, Quotations & Contracts visibility reference."""

    __tablename__ = "crm_opportunity_commercial_links"
    __table_args__ = (
        UniqueConstraint(
            "opportunity_id", "doc_type", "external_doc_id", name="uq_crm_opp_comm_doc"
        ),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    opportunity_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.opportunities.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    doc_type: Mapped[str] = mapped_column(String(32), nullable=False)  # quote | proposal | contract
    external_doc_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    doc_reference: Mapped[str] = mapped_column(String(80), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    commercial_status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    approval_status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    commercial_value: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    currency: Mapped[str] = mapped_column(String(12), nullable=False, default="USD")


class OpportunityCloseDateHistory(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "crm_opportunity_close_date_history"
    __table_args__ = {"schema": "erp"}

    opportunity_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.opportunities.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    previous_close_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    new_close_date: Mapped[date] = mapped_column(Date, nullable=False)
    reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    changed_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class OpportunityNote(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "crm_opportunity_notes"
    __table_args__ = {"schema": "erp"}

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    opportunity_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.opportunities.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )


class OpportunityDocument(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "crm_opportunity_documents"
    __table_args__ = {"schema": "erp"}

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    opportunity_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.opportunities.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    document_name: Mapped[str] = mapped_column(String(200), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(512), unique=True, nullable=False)
    mime_type: Mapped[str] = mapped_column(String(120), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    uploaded_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )


# --- Email Integration & Suppression + Calendar Integration ---


class CRMEmailTemplate(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "crm_email_templates"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_crm_email_tpl_code"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    subject_template: Mapped[str] = mapped_column(String(300), nullable=False)
    body_html: Mapped[str] = mapped_column(Text, nullable=False)
    body_text: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class CRMSuppressionEntry(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Unsubscribe, opt-out & hard-bounce suppression list preventing unwanted outreach."""

    __tablename__ = "crm_suppression_list"
    __table_args__ = (
        UniqueConstraint("company_id", "email", name="uq_crm_suppress_company_email"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    reason: Mapped[str] = mapped_column(String(48), nullable=False, default="unsubscribed")
    suppressed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CRMEmailMessage(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """CRM email thread & delivery log queued asynchronously via transactional outbox."""

    __tablename__ = "crm_email_messages"
    __table_args__ = {"schema": "erp"}

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    direction: Mapped[str] = mapped_column(String(16), nullable=False, default="outbound")
    thread_id: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    message_id: Mapped[str] = mapped_column(String(160), unique=True, nullable=False)
    to_email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    from_email: Mapped[str] = mapped_column(String(255), nullable=False)
    subject: Mapped[str] = mapped_column(String(300), nullable=False)
    body_preview: Mapped[str | None] = mapped_column(String(500), nullable=True)
    delivery_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="queued", index=True
    )
    outbox_event_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    prospect_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.prospects.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    contact_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.contacts.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    lead_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.leads.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    opportunity_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.opportunities.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    bounce_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    sent_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )


class CalendarConnection(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Encrypted OAuth connection for external sales calendar synchronization."""

    __tablename__ = "crm_calendar_connections"
    __table_args__ = (
        UniqueConstraint("employee_id", "provider", name="uq_crm_cal_emp_provider"),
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
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    account_email: Mapped[str] = mapped_column(String(255), nullable=False)
    encrypted_access_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    encrypted_refresh_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    sync_cursor: Mapped[str | None] = mapped_column(String(200), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="connected", index=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CalendarEventSync(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "crm_calendar_events"
    __table_args__ = (
        UniqueConstraint("connection_id", "external_event_id", name="uq_crm_cal_ext_evt"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    connection_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.crm_calendar_connections.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    activity_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("erp.activities.id", ondelete="SET NULL"), nullable=True
    )
    external_event_id: Mapped[str] = mapped_column(String(160), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    start_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    end_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    meeting_link: Mapped[str | None] = mapped_column(String(500), nullable=True)
    attendees: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    sync_status: Mapped[str] = mapped_column(String(24), nullable=False, default="synced")


# --- Targets, Forecasts & Commissions ---


class SalesTarget(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "crm_sales_targets"
    __table_args__ = {"schema": "erp"}

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    target_scope: Mapped[str] = mapped_column(
        String(24), nullable=False
    )  # employee | team | territory
    employee_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.employees.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    sales_team_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.crm_sales_teams.id", ondelete="SET NULL"),
        nullable=True,
    )
    territory_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.crm_sales_territories.id", ondelete="SET NULL"),
        nullable=True,
    )
    period_type: Mapped[str] = mapped_column(String(24), nullable=False, default="quarterly")
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    period_end: Mapped[date] = mapped_column(Date, nullable=False)
    target_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(12), nullable=False, default="USD")


class ForecastSnapshot(UUIDPrimaryKeyMixin, Base):
    """Immutable historical sales forecast snapshot preserving period-over-period comparisons."""

    __tablename__ = "crm_forecast_snapshots"
    __table_args__ = {"schema": "erp"}

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    period_end: Mapped[date] = mapped_column(Date, nullable=False)
    reporting_currency: Mapped[str] = mapped_column(String(12), nullable=False, default="USD")
    pipeline_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    best_case_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    commit_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    weighted_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    won_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    target_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    adjusted_commit_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    adjustment_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    snapshot_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )


class CommissionPlan(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "crm_commission_plans"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_crm_comm_plan_code"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    basis: Mapped[str] = mapped_column(String(24), nullable=False, default="revenue")
    tiers_json: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    default_rate_percent: Mapped[Decimal] = mapped_column(
        Numeric(6, 3), nullable=False, default=Decimal("5.000")
    )
    currency: Mapped[str] = mapped_column(String(12), nullable=False, default="USD")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class CommissionPeriod(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "crm_commission_periods"
    __table_args__ = (
        UniqueConstraint("company_id", "period_code", name="uq_crm_comm_period_code"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    period_code: Mapped[str] = mapped_column(String(48), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    reporting_currency: Mapped[str] = mapped_column(String(12), nullable=False, default="USD")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="open", index=True)


class CommissionCalculation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "crm_commission_calculations"
    __table_args__ = {"schema": "erp"}

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    period_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.crm_commission_periods.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    plan_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.crm_commission_plans.id", ondelete="RESTRICT"),
        nullable=False,
    )
    employee_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.employees.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    opportunity_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.opportunities.id", ondelete="SET NULL"),
        nullable=True,
    )
    eligible_revenue: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    commission_rate_percent: Mapped[Decimal] = mapped_column(Numeric(6, 3), nullable=False)
    commission_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    clawback_amount: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    net_commission: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(12), nullable=False, default="USD")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="preview", index=True)
    payout_status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    approved_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
    adjustment_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)


# --- Sequences, Automation & Import/Export ---


class SalesSequence(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "crm_sales_sequences"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_crm_seq_company_code"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    business_days_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class SequenceStep(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "crm_sequence_steps"
    __table_args__ = (
        UniqueConstraint("sequence_id", "step_order", name="uq_crm_seq_step_order"),
        {"schema": "erp"},
    )

    sequence_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.crm_sales_sequences.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    step_order: Mapped[int] = mapped_column(Integer, nullable=False)
    step_type: Mapped[str] = mapped_column(String(24), nullable=False)  # email | task | call | wait
    wait_days: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    template_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.crm_email_templates.id", ondelete="SET NULL"),
        nullable=True,
    )
    subject_or_title: Mapped[str | None] = mapped_column(String(200), nullable=True)


class SequenceEnrollment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "crm_sequence_enrollments"
    __table_args__ = {"schema": "erp"}

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    sequence_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.crm_sales_sequences.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    lead_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.leads.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    contact_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.contacts.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    current_step_order: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="active", index=True)
    next_run_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    enrolled_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )


class SequenceExecutionLog(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "crm_sequence_execution_logs"
    __table_args__ = {"schema": "erp"}

    enrollment_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.crm_sequence_enrollments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    step_order: Mapped[int] = mapped_column(Integer, nullable=False)
    step_type: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    detail: Mapped[str | None] = mapped_column(String(300), nullable=True)
    executed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CRMAutomationRule(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "crm_automation_rules"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_crm_auto_rule_code"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    trigger_event: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    conditions_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    action_type: Mapped[str] = mapped_column(String(48), nullable=False)
    action_config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class CRMAutomationExecution(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "crm_automation_executions"
    __table_args__ = (
        UniqueConstraint("rule_id", "idempotency_key", name="uq_crm_auto_exec_idem"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    rule_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.crm_automation_rules.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="executed")
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    executed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CRMImportExportJob(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "crm_import_export_jobs"
    __table_args__ = {"schema": "erp"}

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    job_type: Mapped[str] = mapped_column(
        String(24), nullable=False
    )  # import | export | bulk_update
    entity_type: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # leads | contacts | prospects
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending", index=True)
    total_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    processed_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    errors_json: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    storage_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
