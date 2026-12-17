"""Module 5 Client Intelligence ORM Models: Health, Feedback, Renewals, Segments, Approvals."""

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


class ClientHealthRule(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Configurable weighted client health rule per company."""

    __tablename__ = "client_health_rules"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_client_health_rules_company_code"),
        CheckConstraint("weight_percent >= 0 AND weight_percent <= 100", name="ck_health_weight"),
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
    data_source: Mapped[str] = mapped_column(String(48), nullable=False)
    weight_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    criteria_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class ClientHealthScore(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Current computed client health score with explicit contributing data sources."""

    __tablename__ = "client_health_scores"
    __table_args__ = (
        UniqueConstraint("client_id", name="uq_client_health_scores_client"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    client_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.clients.id", ondelete="CASCADE"),
        nullable=False,
    )
    overall_score: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    engagement_score: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    service_score: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    support_score: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    renewal_risk_score: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    satisfaction_score: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    risk_classification: Mapped[str] = mapped_column(String(24), nullable=False, default="healthy")
    is_dormant: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    escalation_recommended: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    contributing_sources_json: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    explanation_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    calculated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ClientHealthHistory(UUIDPrimaryKeyMixin, Base):
    """Immutable snapshot log of client health score calculations."""

    __tablename__ = "client_health_history"
    __table_args__ = {"schema": "erp"}

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    client_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.clients.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    overall_score: Mapped[int] = mapped_column(Integer, nullable=False)
    risk_classification: Mapped[str] = mapped_column(String(24), nullable=False)
    explanation_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ClientFeedback(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """NPS/CSAT client feedback & resolution tracking (Module 24 survey ref)."""

    __tablename__ = "client_feedback"
    __table_args__ = {"schema": "erp"}

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    client_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.clients.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    contact_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.client_contacts.id", ondelete="SET NULL"),
        nullable=True,
    )
    feedback_type: Mapped[str] = mapped_column(String(24), nullable=False, default="csat")
    category: Mapped[str] = mapped_column(String(48), nullable=False, default="service")
    rating: Mapped[int] = mapped_column(Integer, nullable=False)
    comments: Mapped[str | None] = mapped_column(Text, nullable=True)
    response_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolution_status: Mapped[str] = mapped_column(String(24), nullable=False, default="open")
    owner_employee_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.employees.id", ondelete="SET NULL"),
        nullable=True,
    )
    external_survey_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    submitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ClientRenewal(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Client service/relationship renewal & churn-risk tracking (M4/M8 refs)."""

    __tablename__ = "client_renewals"
    __table_args__ = {"schema": "erp"}

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    client_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.clients.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    service_relationship_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.client_service_relationships.id", ondelete="SET NULL"),
        nullable=True,
    )
    renewal_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    renewal_owner_employee_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.employees.id", ondelete="SET NULL"),
        nullable=True,
    )
    crm_opportunity_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.opportunities.id", ondelete="SET NULL"),
        nullable=True,
    )
    external_contract_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="upcoming")
    churn_risk_level: Mapped[str] = mapped_column(String(24), nullable=False, default="low")
    churn_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    last_reminded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class ClientSegment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Manual or rule-based client segmentation group."""

    __tablename__ = "client_segments"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_client_segments_company_code"),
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
    segmentation_mode: Mapped[str] = mapped_column(String(24), nullable=False, default="rule_based")
    rules_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class ClientSegmentMembership(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Client membership in a segment."""

    __tablename__ = "client_segment_memberships"
    __table_args__ = (
        UniqueConstraint("segment_id", "client_id", name="uq_client_segment_member"),
        {"schema": "erp"},
    )

    segment_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.client_segments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    client_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.clients.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    assigned_by_rule: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class ClientApprovalRecord(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Governance approval workflow records with Separation of Duties."""

    __tablename__ = "client_approval_records"
    __table_args__ = (
        CheckConstraint(
            "approver_user_id IS NULL OR approver_user_id <> requested_by",
            name="ck_client_approval_sod",
        ),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    client_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.clients.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    approval_type: Mapped[str] = mapped_column(String(48), nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    requested_by: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    approver_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.users.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending", index=True)
    decision_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ClientImportExportJob(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Bulk CSV import/export job history for clients."""

    __tablename__ = "client_import_export_jobs"
    __table_args__ = {"schema": "erp"}

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    job_type: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    total_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    processed_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    errors_json: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    duplicate_suggestions_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.users.id", ondelete="SET NULL"),
        nullable=True,
    )


class ClientSettings(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Company-scoped client numbering, classification, lifecycle, and visibility settings."""

    __tablename__ = "client_settings"
    __table_args__ = (
        UniqueConstraint("company_id", name="uq_client_settings_company"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="CASCADE"),
        nullable=False,
    )
    number_prefix: Mapped[str] = mapped_column(String(24), nullable=False, default="CLI")
    dormant_after_days: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    default_visibility_scope: Mapped[str] = mapped_column(
        String(24), nullable=False, default="company"
    )
    classifications_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    contact_roles_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    document_categories_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    custom_fields_schema_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
