from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class OutboxDeliveryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID | None
    channel: str
    event_name: str
    status: str
    retry_count: int
    max_retries: int
    next_retry_at: datetime | None
    claimed_by: str | None
    last_error: str | None
    error_classification: str | None
    provider_reference: str | None
    dead_lettered_at: datetime | None
    created_at: datetime
    processed_at: datetime | None


class DeliveryAttemptResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    outbox_event_id: UUID
    tenant_id: UUID | None
    channel: str
    provider_type: str
    recipient_masked: str
    template_code: str
    template_version: str
    attempt_number: int
    status: str
    error_classification: str | None
    error_message: str | None
    provider_reference: str | None
    duration_ms: int
    created_at: datetime


class DeliveryStatsResponse(BaseModel):
    pending: int
    claimed: int
    retry_scheduled: int
    delivered: int
    dead_letter: int
    total_attempts: int
    failed_attempts: int


class NotificationProviderCreateRequest(BaseModel):
    channel: Literal["email", "sms"]
    code: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9_-]+$")
    name: str = Field(min_length=2, max_length=120)
    provider_type: Literal["smtp", "http_webhook", "sms_webhook", "sandbox"]
    config_public: dict[str, Any] = Field(default_factory=dict)
    secrets: dict[str, str] = Field(default_factory=dict)
    is_default: bool = True


class NotificationProviderResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID | None
    channel: str
    code: str
    name: str
    provider_type: str
    config_public: dict[str, Any]
    is_active: bool
    is_default: bool
    health_status: str
    last_health_check_at: datetime | None
    last_health_error: str | None
    created_at: datetime


class ProviderHealthCheckResponse(BaseModel):
    provider_type: str
    channel: str
    healthy: bool
    detail: str | None = None
    checked_at: datetime


class CeleryWorkerStatus(BaseModel):
    status: Literal["healthy", "offline", "unknown"]
    queue: str = "notifications"
    worker_id: str | None = None
    last_heartbeat_at: str | None = None


class OutboxMonitoringSummary(BaseModel):
    pending: int
    claimed: int
    stale_claimed: int
    retry_scheduled: int
    delivered: int
    dead_letter: int
    failed_email_24h: int
    failed_sms_24h: int


class SSOMonitoringSummary(BaseModel):
    oidc_total: int
    oidc_healthy: int
    oidc_unhealthy: int
    saml_total: int
    saml_healthy: int
    saml_unhealthy: int


class SecurityMonitoringSummary(BaseModel):
    total_events_24h: int
    auth_failures_24h: int
    lockouts_24h: int
    critical_events_24h: int


class OperationalMonitoringOverviewResponse(BaseModel):
    api_status: Literal["ok"] = "ok"
    environment: str
    version: str
    database_status: Literal["ok", "unavailable"]
    redis_status: Literal["ok", "unavailable"]
    celery_worker: CeleryWorkerStatus
    outbox: OutboxMonitoringSummary
    sso_providers: SSOMonitoringSummary
    security_last_24h: SecurityMonitoringSummary
    collected_at: datetime
