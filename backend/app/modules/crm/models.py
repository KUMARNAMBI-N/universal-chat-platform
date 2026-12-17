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
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.base_model import Base, TimestampMixin, UUIDPrimaryKeyMixin


class LeadSource(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Configurable lead sources (global defaults have company_id=NULL)."""

    __tablename__ = "lead_sources"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_lead_sources_company_code"),
        Index(
            "uq_lead_sources_global_code",
            "code",
            unique=True,
            postgresql_where=text("company_id IS NULL"),
        ),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Prospect(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Prospect organization (distinct from internal companies, clients, and tenants)."""

    __tablename__ = "prospects"
    __table_args__ = {"schema": "erp"}

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    website: Mapped[str | None] = mapped_column(String(255), nullable=True)
    industry: Mapped[str | None] = mapped_column(String(120), nullable=True)
    company_size: Mapped[str | None] = mapped_column(String(64), nullable=True)
    address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    country: Mapped[str | None] = mapped_column(String(80), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.lead_sources.id", ondelete="SET NULL"),
        nullable=True,
    )
    owner_employee_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.employees.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    parent_prospect_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.prospects.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    account_classification: Mapped[str] = mapped_column(
        String(48), nullable=False, default="standard"
    )
    registration_number: Mapped[str | None] = mapped_column(String(80), nullable=True)
    tax_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    billing_address: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    shipping_address: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    additional_phones: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    additional_emails: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    social_profiles: Mapped[dict[str, str]] = mapped_column(JSONB, nullable=False, default=dict)
    tags: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    custom_fields: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    visibility_scope: Mapped[str] = mapped_column(String(24), nullable=False, default="company")
    merged_into_prospect_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.prospects.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active", index=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.users.id", ondelete="SET NULL"),
        nullable=True,
    )


class Contact(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """External CRM contact associated with a prospect (never duplicates HR employees)."""

    __tablename__ = "contacts"
    __table_args__ = {"schema": "erp"}

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    prospect_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.prospects.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    first_name: Mapped[str] = mapped_column(String(100), nullable=False)
    last_name: Mapped[str] = mapped_column(String(100), nullable=False)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    job_title: Mapped[str | None] = mapped_column(String(160), nullable=True)
    contact_type: Mapped[str] = mapped_column(String(32), nullable=False, default="general")
    decision_authority: Mapped[str | None] = mapped_column(String(48), nullable=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    additional_phones: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    additional_emails: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    social_profiles: Mapped[dict[str, str]] = mapped_column(JSONB, nullable=False, default=dict)
    tags: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    custom_fields: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    sensitive_metadata: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    merged_into_contact_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.contacts.id", ondelete="SET NULL"),
        nullable=True,
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active", index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.users.id", ondelete="SET NULL"),
        nullable=True,
    )


class SalesPipeline(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Configurable sales pipeline scoped to an internal company."""

    __tablename__ = "sales_pipelines"
    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_sales_pipelines_company_name"),
        Index(
            "uq_sales_pipelines_company_default",
            "company_id",
            unique=True,
            postgresql_where=text("is_default IS TRUE"),
        ),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    owner_employee_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("erp.employees.id", ondelete="SET NULL"), nullable=True
    )
    visibility_scope: Mapped[str] = mapped_column(String(24), nullable=False, default="company")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.users.id", ondelete="SET NULL"),
        nullable=True,
    )


class SalesPipelineStage(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Configurable stage within a sales pipeline (not hardcoded into application logic)."""

    __tablename__ = "sales_pipeline_stages"
    __table_args__ = (
        UniqueConstraint("pipeline_id", "name", name="uq_pipeline_stages_pipeline_name"),
        UniqueConstraint("pipeline_id", "stage_order", name="uq_pipeline_stages_pipeline_order"),
        CheckConstraint(
            "probability_percent >= 0 AND probability_percent <= 100",
            name="valid_stage_probability",
        ),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    pipeline_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.sales_pipelines.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    stage_order: Mapped[int] = mapped_column(Integer, nullable=False)
    probability_percent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    category: Mapped[str] = mapped_column(String(24), nullable=False, default="open")
    required_fields: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    entry_rules: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    exit_rules: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    stalled_after_days: Mapped[int] = mapped_column(Integer, nullable=False, default=14)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Opportunity(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Sales opportunity tracked across configurable pipeline stages (weighted_value derived)."""

    __tablename__ = "opportunities"
    __table_args__ = (
        UniqueConstraint("company_id", "opportunity_number", name="uq_opportunities_company_num"),
        CheckConstraint(
            "probability_percent >= 0 AND probability_percent <= 100",
            name="valid_opportunity_probability",
        ),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    opportunity_number: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    prospect_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.prospects.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    primary_contact_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.contacts.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    pipeline_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.sales_pipelines.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    stage_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.sales_pipeline_stages.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    owner_employee_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.employees.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    estimated_value: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    currency: Mapped[str] = mapped_column(String(12), nullable=False, default="USD")
    base_currency: Mapped[str] = mapped_column(String(12), nullable=False, default="USD")
    normalized_value: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    exchange_rate_used: Mapped[Decimal] = mapped_column(
        Numeric(16, 6), nullable=False, default=Decimal("1.000000")
    )
    expected_close_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    actual_close_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    probability_percent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    forecast_category: Mapped[str] = mapped_column(String(32), nullable=False, default="pipeline")
    lead_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("erp.leads.id", ondelete="SET NULL"), nullable=True
    )
    campaign_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    territory_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    source_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.lead_sources.id", ondelete="SET NULL"),
        nullable=True,
    )
    competitors: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    risks: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    requirements_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    decision_makers: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    next_action: Mapped[str | None] = mapped_column(String(300), nullable=True)
    visibility_scope: Mapped[str] = mapped_column(String(24), nullable=False, default="company")
    merged_into_opportunity_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.opportunities.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="open", index=True)
    win_loss_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.users.id", ondelete="SET NULL"),
        nullable=True,
    )

    @property
    def weighted_value(self) -> Decimal:
        return (
            Decimal(self.estimated_value) * Decimal(self.probability_percent) / Decimal(100)
        ).quantize(Decimal("0.01"))


class OpportunityStageHistory(UUIDPrimaryKeyMixin, Base):
    """Immutable audit history of opportunity stage and pipeline transitions."""

    __tablename__ = "opportunity_stage_history"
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
    from_pipeline_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.sales_pipelines.id", ondelete="SET NULL"),
        nullable=True,
    )
    to_pipeline_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.sales_pipelines.id", ondelete="RESTRICT"),
        nullable=False,
    )
    from_stage_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.sales_pipeline_stages.id", ondelete="SET NULL"),
        nullable=True,
    )
    to_stage_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.sales_pipeline_stages.id", ondelete="RESTRICT"),
        nullable=False,
    )
    from_probability: Mapped[int | None] = mapped_column(Integer, nullable=True)
    to_probability: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    changed_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.users.id", ondelete="SET NULL"),
        nullable=True,
    )
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )


class Lead(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Inbound/outbound sales lead with controlled, idempotent conversion workflow."""

    __tablename__ = "leads"
    __table_args__ = (
        UniqueConstraint("company_id", "lead_number", name="uq_leads_company_number"),
        Index(
            "uq_leads_company_conversion_key",
            "company_id",
            "conversion_idempotency_key",
            unique=True,
            postgresql_where=text("conversion_idempotency_key IS NOT NULL"),
        ),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    lead_number: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    lead_type: Mapped[str] = mapped_column(String(24), nullable=False, default="company")
    contact_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    contact_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    contact_phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    prospect_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    source_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.lead_sources.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="new", index=True)
    rating: Mapped[str | None] = mapped_column(String(24), nullable=True)
    priority: Mapped[str] = mapped_column(String(24), nullable=False, default="medium")
    industry: Mapped[str | None] = mapped_column(String(120), nullable=True)
    estimated_value: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(12), nullable=False, default="USD")
    assigned_employee_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.employees.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    qualification_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="unqualified"
    )
    next_follow_up_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    capture_channel: Mapped[str] = mapped_column(String(32), nullable=False, default="manual")
    campaign_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    territory_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    lead_score: Mapped[int] = mapped_column(Integer, nullable=False, default=0, index=True)
    lead_grade: Mapped[str | None] = mapped_column(String(8), nullable=True)
    first_responded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    disqualification_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    lost_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    reengaged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_activity_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    tags: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    custom_fields: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    merged_into_lead_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("erp.leads.id", ondelete="SET NULL"), nullable=True
    )
    converted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    converted_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.users.id", ondelete="SET NULL"),
        nullable=True,
    )
    converted_prospect_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.prospects.id", ondelete="SET NULL"),
        nullable=True,
    )
    converted_contact_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.contacts.id", ondelete="SET NULL"),
        nullable=True,
    )
    converted_opportunity_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.opportunities.id", ondelete="SET NULL"),
        nullable=True,
    )
    conversion_idempotency_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.users.id", ondelete="SET NULL"),
        nullable=True,
    )


class LeadAssignmentHistory(UUIDPrimaryKeyMixin, Base):
    """Immutable audit history of lead ownership assignments and reassignments."""

    __tablename__ = "lead_assignment_history"
    __table_args__ = {"schema": "erp"}

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    lead_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.leads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    previous_employee_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.employees.id", ondelete="SET NULL"),
        nullable=True,
    )
    assigned_employee_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.employees.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    assignment_method: Mapped[str] = mapped_column(String(32), nullable=False, default="manual")
    assignment_rule_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    assigned_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.users.id", ondelete="SET NULL"),
        nullable=True,
    )
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )


class Activity(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Sales activities & follow-ups (calls, meetings, emails, notes, tasks, follow-ups)."""

    __tablename__ = "activities"
    __table_args__ = (
        CheckConstraint(
            "end_time IS NULL OR start_time IS NULL OR end_time >= start_time",
            name="valid_activity_time_range",
        ),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    activity_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    subject: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    start_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    end_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    assigned_employee_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.employees.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    lead_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.leads.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    contact_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.contacts.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    prospect_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.prospects.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    opportunity_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.opportunities.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="open", index=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    outcome: Mapped[str | None] = mapped_column(String(500), nullable=True)
    duration_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    participants: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    recurrence_rule: Mapped[str | None] = mapped_column(String(120), nullable=True)
    reminder_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    delegated_from_employee_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("erp.employees.id", ondelete="SET NULL"), nullable=True
    )
    external_calendar_event_id: Mapped[str | None] = mapped_column(String(160), nullable=True)
    calendar_connection_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), nullable=True
    )
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.users.id", ondelete="SET NULL"),
        nullable=True,
    )
