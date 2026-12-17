"""Module 6 Client Onboarding & Tenant Provisioning ORM Models."""

from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.base_model import (
    Base,
    SoftDeleteMixin,
    TenantOwnedMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)


class TenantProvisioningRequest(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Orchestration request converting an approved Module 5 client into a live tenant."""

    __tablename__ = "tenant_provisioning_requests"
    __table_args__ = (
        CheckConstraint(
            "status IN ('requested','pending_approval','approved','provisioning',"
            "'provisioned','active','failed','rolled_back')",
            name="ck_tpr_valid_status",
        ),
        {"schema": "core"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    erp_client_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.clients.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    tenant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.tenants.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    request_number: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    requested_slug: Mapped[str] = mapped_column(String(80), nullable=False)
    tenant_name: Mapped[str] = mapped_column(String(160), nullable=False)
    tenant_type: Mapped[str] = mapped_column(String(32), nullable=False, default="business")
    package_code: Mapped[str] = mapped_column(String(48), nullable=False, default="starter")
    subscription_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    region: Mapped[str] = mapped_column(String(64), nullable=False, default="us-east-1")
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="UTC")
    language: Mapped[str] = mapped_column(String(16), nullable=False, default="en")
    base_currency: Mapped[str] = mapped_column(String(12), nullable=False, default="USD")
    initial_admin_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    allow_multiple_tenants: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="requested", index=True)
    provisioning_manager_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.users.id", ondelete="SET NULL"),
        nullable=True,
    )
    approved_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.users.id", ondelete="SET NULL"),
        nullable=True,
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TenantProvisioningStep(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Individual restartable provisioning step with dependency & compensation tracking."""

    __tablename__ = "tenant_provisioning_steps"
    __table_args__ = (
        UniqueConstraint("request_id", "step_code", name="uq_tps_request_step_code"),
        {"schema": "core"},
    )

    request_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.tenant_provisioning_requests.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    step_order: Mapped[int] = mapped_column(Integer, nullable=False)
    step_code: Mapped[str] = mapped_column(String(48), nullable=False)
    depends_on_step: Mapped[str | None] = mapped_column(String(48), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    idempotency_key: Mapped[str] = mapped_column(String(160), unique=True, nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    output_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TenantLifecycleHistory(UUIDPrimaryKeyMixin, Base):
    """Immutable audit log of tenant and provisioning lifecycle transitions."""

    __tablename__ = "tenant_lifecycle_history"
    __table_args__ = {"schema": "core"}

    tenant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.tenants.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    request_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.tenant_provisioning_requests.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    from_state: Mapped[str | None] = mapped_column(String(32), nullable=True)
    to_state: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    effective_date: Mapped[date] = mapped_column(
        Date, nullable=False, server_default=func.current_date()
    )
    actor_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.users.id", ondelete="SET NULL"),
        nullable=True,
    )
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class TenantConfigurationVersion(UUIDPrimaryKeyMixin, TimestampMixin, TenantOwnedMixin, Base):
    """Versioned tenant-specific settings, branding & regional config (RLS-protected)."""

    __tablename__ = "tenant_configuration_versions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "version_number", name="uq_tcv_tenant_version"),
        {"schema": "core"},
    )

    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    general_settings: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    branding_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    regional_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    notification_prefs: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    retention_settings: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    feature_flags: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.users.id", ondelete="SET NULL"),
        nullable=True,
    )


class TenantEntitlement(UUIDPrimaryKeyMixin, TimestampMixin, TenantOwnedMixin, Base):
    """Verified subscription package, module & feature entitlements per tenant (RLS-protected)."""

    __tablename__ = "tenant_entitlements"
    __table_args__ = (
        UniqueConstraint("tenant_id", name="uq_tenant_entitlements_tenant"),
        {"schema": "core"},
    )

    package_code: Mapped[str] = mapped_column(String(48), nullable=False, default="starter")
    subscription_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    subscription_status: Mapped[str] = mapped_column(String(32), nullable=False, default="verified")
    verified_by_billing: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    entitled_modules_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    feature_flags_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    limits_json: Mapped[dict[str, int]] = mapped_column(JSONB, nullable=False, default=dict)


class TenantResourceAllocation(UUIDPrimaryKeyMixin, TimestampMixin, TenantOwnedMixin, Base):
    """Tenant storage, API rate, background-job & user quotas + usage tracking (RLS-protected)."""

    __tablename__ = "tenant_resource_allocations"
    __table_args__ = (
        UniqueConstraint("tenant_id", name="uq_tenant_resource_alloc_tenant"),
        {"schema": "core"},
    )

    storage_quota_mb: Mapped[int] = mapped_column(Integer, nullable=False, default=2048)
    storage_used_mb: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    api_rate_limit_per_min: Mapped[int] = mapped_column(Integer, nullable=False, default=120)
    background_job_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=20)
    max_users: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    alert_threshold_percent: Mapped[int] = mapped_column(Integer, nullable=False, default=80)
    usage_metrics_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)


class TenantStorageObject(
    UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, TenantOwnedMixin, Base
):
    """Tenant-isolated S3 object metadata enforcing tenants/{tenant_id}/... prefixes (RLS)."""

    __tablename__ = "tenant_storage_objects"
    __table_args__ = (
        UniqueConstraint("tenant_id", "object_key", name="uq_tso_tenant_object_key"),
        {"schema": "core"},
    )

    module_code: Mapped[str] = mapped_column(String(48), nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    object_key: Mapped[str] = mapped_column(String(512), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(120), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    retention_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    uploaded_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.users.id", ondelete="SET NULL"),
        nullable=True,
    )


class TenantMembershipHistory(UUIDPrimaryKeyMixin, TenantOwnedMixin, Base):
    """Immutable audit log of tenant membership, role & revocation changes (RLS-protected)."""

    __tablename__ = "tenant_membership_history"
    __table_args__ = {"schema": "core"}

    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    details_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    actor_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.users.id", ondelete="SET NULL"),
        nullable=True,
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class TenantDeletionRequest(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Controlled multi-step tenant deletion & legal-hold governance workflow."""

    __tablename__ = "tenant_deletion_requests"
    __table_args__ = {"schema": "core"}

    tenant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.tenants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    requested_by: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    approved_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.users.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="requested", index=True)
    legal_hold: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    retention_until: Mapped[date] = mapped_column(Date, nullable=False)
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    export_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
