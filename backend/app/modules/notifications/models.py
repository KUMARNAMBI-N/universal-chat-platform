from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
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


class NotificationProvider(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Configurable email/SMS delivery provider (secrets AES-256-GCM encrypted at rest)."""

    __tablename__ = "notification_providers"
    __table_args__ = (
        UniqueConstraint("tenant_id", "channel", "code", name="uq_notif_provider_tenant_code"),
        Index(
            "uq_notif_provider_platform_code",
            "channel",
            "code",
            unique=True,
            postgresql_where=text("tenant_id IS NULL"),
        ),
        {"schema": "core"},
    )

    tenant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.tenants.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    channel: Mapped[str] = mapped_column(String(16), nullable=False, index=True)  # email | sms
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    provider_type: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # smtp | http_webhook | sms_webhook | sandbox
    config_public: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    config_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    health_status: Mapped[str] = mapped_column(String(24), nullable=False, default="unknown")
    last_health_check_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_health_error: Mapped[str | None] = mapped_column(String(500), nullable=True)


class DeliveryAttempt(UUIDPrimaryKeyMixin, Base):
    """Immutable per-attempt log for transactional email/SMS delivery (redacted metadata only)."""

    __tablename__ = "delivery_attempts"
    __table_args__ = {"schema": "core"}

    outbox_event_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.outbox_events.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    tenant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.tenants.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    channel: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    provider_type: Mapped[str] = mapped_column(String(32), nullable=False)
    recipient_masked: Mapped[str] = mapped_column(String(160), nullable=False)
    template_code: Mapped[str] = mapped_column(String(80), nullable=False)
    template_version: Mapped[str] = mapped_column(String(16), nullable=False, default="v1")
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, index=True
    )  # delivered | failed | rate_limited
    error_classification: Mapped[str | None] = mapped_column(String(40), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    provider_reference: Mapped[str | None] = mapped_column(String(160), nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )
