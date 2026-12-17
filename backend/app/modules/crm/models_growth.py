"""Module 4 CRM Growth ORM models: Accounts, Contacts, Scoring, Campaigns, Territories & Teams."""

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


class AccountTeamMember(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Account-level sales team collaborators and coverage roles."""

    __tablename__ = "crm_account_team_members"
    __table_args__ = (
        UniqueConstraint("prospect_id", "employee_id", name="uq_crm_acct_team_emp"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    prospect_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.prospects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    employee_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.employees.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    team_role: Mapped[str] = mapped_column(String(48), nullable=False, default="account_executive")
    access_level: Mapped[str] = mapped_column(String(24), nullable=False, default="read_write")


class AccountNote(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Structured notes attached to a CRM account or contact."""

    __tablename__ = "crm_account_notes"
    __table_args__ = {"schema": "erp"}

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    prospect_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.prospects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    contact_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("erp.contacts.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    is_pinned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )


class ContactRelationship(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Relationships and org influence links between CRM contacts."""

    __tablename__ = "crm_contact_relationships"
    __table_args__ = (
        CheckConstraint("contact_id <> related_contact_id", name="no_self_contact_rel"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    contact_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.contacts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    related_contact_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("erp.contacts.id", ondelete="CASCADE"), nullable=False
    )
    relationship_type: Mapped[str] = mapped_column(String(64), nullable=False)
    notes: Mapped[str | None] = mapped_column(String(300), nullable=True)


class CRMExchangeRate(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Effective-dated FX rates for reproducible multi-currency CRM normalization."""

    __tablename__ = "crm_exchange_rates"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "from_currency", "to_currency", "rate_date", name="uq_crm_fx_pair_date"
        ),
        CheckConstraint("rate > 0", name="positive_fx_rate"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    from_currency: Mapped[str] = mapped_column(String(12), nullable=False, index=True)
    to_currency: Mapped[str] = mapped_column(String(12), nullable=False, index=True)
    rate: Mapped[Decimal] = mapped_column(Numeric(16, 6), nullable=False)
    rate_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    source: Mapped[str] = mapped_column(String(48), nullable=False, default="manual")
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )


# --- Campaigns & Multi-Touch Attribution ---


class Campaign(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Internal sales & marketing campaign with budget, actual cost & ROI metrics."""

    __tablename__ = "crm_campaigns"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_crm_campaigns_company_code"),
        CheckConstraint(
            "end_date IS NULL OR start_date IS NULL OR end_date >= start_date",
            name="valid_campaign_dates",
        ),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    campaign_type: Mapped[str] = mapped_column(String(48), nullable=False, default="email")
    objective: Mapped[str | None] = mapped_column(String(300), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="planned", index=True)
    budget_amount: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    actual_cost: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    currency: Mapped[str] = mapped_column(String(12), nullable=False, default="USD")
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    owner_employee_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("erp.employees.id", ondelete="SET NULL"), nullable=True
    )
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )


class CampaignMember(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Leads or contacts participating in a CRM campaign with response status."""

    __tablename__ = "crm_campaign_members"
    __table_args__ = {"schema": "erp"}

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    campaign_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.crm_campaigns.id", ondelete="CASCADE"),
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
    response_status: Mapped[str] = mapped_column(String(32), nullable=False, default="sent")
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CampaignAttribution(UUIDPrimaryKeyMixin, Base):
    """Append-only multi-model attribution ledger supporting first/last/multi-touch."""

    __tablename__ = "crm_campaign_attributions"
    __table_args__ = {"schema": "erp"}

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    campaign_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.crm_campaigns.id", ondelete="CASCADE"),
        nullable=False,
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
        ForeignKey("erp.opportunities.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    attribution_model: Mapped[str] = mapped_column(
        String(24), nullable=False, default="multi_touch"
    )
    touch_weight: Mapped[Decimal] = mapped_column(
        Numeric(5, 4), nullable=False, default=Decimal("1.0000")
    )
    touchpoint_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


# --- Lead Scoring & Rule-Based Assignment ---


class ScoringRule(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Configurable demographic, fit, engagement, source, or negative scoring rules."""

    __tablename__ = "crm_scoring_rules"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_crm_scoring_rule_code"),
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
    category: Mapped[str] = mapped_column(String(32), nullable=False, default="demographic")
    field_name: Mapped[str] = mapped_column(String(80), nullable=False)
    operator: Mapped[str] = mapped_column(String(24), nullable=False, default="equals")
    expected_value: Mapped[str] = mapped_column(String(200), nullable=False)
    points_delta: Mapped[int] = mapped_column(Integer, nullable=False)
    qualification_threshold: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class LeadScoreHistory(UUIDPrimaryKeyMixin, Base):
    """Immutable audit trail of rule evaluations, manual adjustments, and score decay."""

    __tablename__ = "crm_lead_score_history"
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
    previous_score: Mapped[int] = mapped_column(Integer, nullable=False)
    new_score: Mapped[int] = mapped_column(Integer, nullable=False)
    delta: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(String(300), nullable=False)
    rule_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.crm_scoring_rules.id", ondelete="SET NULL"),
        nullable=True,
    )
    changed_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )


class LeadAssignmentRule(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Round-robin, geographic/territory, or attribute-matching assignment rules."""

    __tablename__ = "crm_lead_assignment_rules"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_crm_assign_rule_code"),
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
    assignment_mode: Mapped[str] = mapped_column(String(24), nullable=False, default="round_robin")
    criteria_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    candidate_employee_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    territory_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    round_robin_cursor: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    priority_order: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


# --- Sales Territories & Teams ---


class SalesTerritory(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Hierarchical geographic or account-based sales territory."""

    __tablename__ = "crm_sales_territories"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_crm_territory_code"),
        CheckConstraint(
            "parent_territory_id IS NULL OR parent_territory_id <> id", name="no_self_territory"
        ),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    parent_territory_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.crm_sales_territories.id", ondelete="RESTRICT"),
        nullable=True,
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    territory_type: Mapped[str] = mapped_column(String(32), nullable=False, default="geographic")
    region_rules: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    owner_employee_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("erp.employees.id", ondelete="SET NULL"), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class TerritoryAssignment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """History & active assignments of employees to sales territories."""

    __tablename__ = "crm_territory_assignments"
    __table_args__ = {"schema": "erp"}

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    territory_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.crm_sales_territories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    employee_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.employees.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role_label: Mapped[str] = mapped_column(String(48), nullable=False, default="rep")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    assigned_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )


class SalesTeam(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """CRM sales team integrating with Module 1 organization teams & HR managers."""

    __tablename__ = "crm_sales_teams"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_crm_sales_team_code"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    org_team_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("erp.teams.id", ondelete="SET NULL"), nullable=True
    )
    territory_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.crm_sales_territories.id", ondelete="SET NULL"),
        nullable=True,
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    leader_employee_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("erp.employees.id", ondelete="SET NULL"), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class SalesTeamMember(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Active sales team membership with quota weight and workload cap."""

    __tablename__ = "crm_sales_team_members"
    __table_args__ = (
        UniqueConstraint("sales_team_id", "employee_id", name="uq_crm_sales_team_emp"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    sales_team_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.crm_sales_teams.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    employee_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.employees.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    member_role: Mapped[str] = mapped_column(String(48), nullable=False, default="rep")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
