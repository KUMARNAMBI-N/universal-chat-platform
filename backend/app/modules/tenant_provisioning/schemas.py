"""Module 6 Client Onboarding & Tenant Provisioning Pydantic v2 Schemas."""

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

ProvisioningStatus = Literal[
    "requested",
    "pending_approval",
    "approved",
    "provisioning",
    "provisioned",
    "active",
    "failed",
    "rolled_back",
]


class ProvisioningRequestCreate(BaseModel):
    company_id: UUID
    erp_client_id: UUID
    idempotency_key: str = Field(min_length=4, max_length=120)
    requested_slug: str = Field(
        min_length=3, max_length=64, pattern=r"^[a-z0-9][a-z0-9-]*[a-z0-9]$"
    )
    tenant_name: str = Field(min_length=2, max_length=160)
    tenant_type: Literal["individual", "business", "enterprise"] = "business"
    package_code: Literal["starter", "growth", "enterprise"] = "starter"
    subscription_ref: str | None = Field(default=None, max_length=120)
    region: str = Field(default="us-east-1", max_length=64)
    timezone: str = Field(default="UTC", max_length=64)
    language: str = Field(default="en", max_length=16)
    base_currency: str = Field(default="USD", min_length=3, max_length=12)
    initial_admin_email: EmailStr | None = None
    allow_multiple_tenants: bool = False


class ProvisioningRequestResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    erp_client_id: UUID
    tenant_id: UUID | None
    request_number: str
    idempotency_key: str
    requested_slug: str
    tenant_name: str
    tenant_type: str
    package_code: str
    status: str
    retry_count: int
    failure_reason: str | None
    created_at: datetime
    completed_at: datetime | None


class ProvisioningStepResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    step_order: int
    step_code: str
    depends_on_step: str | None
    status: str
    attempt_count: int
    error_message: str | None


class TenantLifecycleTransitionRequest(BaseModel):
    target_status: Literal[
        "active", "suspended", "deactivation_pending", "deactivated", "deletion_pending"
    ]
    reason: str = Field(min_length=2, max_length=500)


class TenantDomainRegisterRequest(BaseModel):
    domain: str = Field(min_length=3, max_length=255)
    domain_type: Literal["subdomain", "custom", "alias"] = "custom"
    is_primary: bool = False
    verification_method: Literal["dns_txt", "cname"] = "dns_txt"


class TenantEntitlementUpdateRequest(BaseModel):
    package_code: Literal["starter", "growth", "enterprise"]
    subscription_ref: str | None = None
    entitled_modules_json: list[str] | None = None
    limits_json: dict[str, int] | None = None


class TenantQuotaUpdateRequest(BaseModel):
    storage_quota_mb: int = Field(ge=100)
    api_rate_limit_per_min: int = Field(ge=10)
    background_job_limit: int = Field(ge=1)
    max_users: int = Field(ge=1)


class TenantConfigurationUpsertRequest(BaseModel):
    general_settings: dict[str, Any] = Field(default_factory=dict)
    branding_json: dict[str, Any] = Field(default_factory=dict)
    regional_json: dict[str, Any] = Field(default_factory=dict)
    notification_prefs: dict[str, Any] = Field(default_factory=dict)
    retention_settings: dict[str, Any] = Field(default_factory=dict)
    feature_flags: dict[str, Any] = Field(default_factory=dict)


class TenantStorageUploadRequest(BaseModel):
    module_code: str = Field(min_length=2, max_length=48)
    file_name: str = Field(min_length=1, max_length=255)
    mime_type: str = Field(default="application/octet-stream", max_length=120)
    size_bytes: int = Field(ge=0)
    retention_until: date | None = None


class TenantDeletionCreateRequest(BaseModel):
    reason: str = Field(min_length=2, max_length=500)
    legal_hold: bool = False
    retention_days: int = Field(default=30, ge=1, le=3650)
    export_requested: bool = True


class TenantDeletionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    status: str
    legal_hold: bool
    retention_until: date
    scheduled_for: datetime | None
    export_requested: bool
    reason: str
    completed_at: datetime | None


class BillingSubscriptionWebhookRequest(BaseModel):
    event_id: str = Field(min_length=3, max_length=120)
    tenant_id: UUID
    event_type: Literal["activated", "upgraded", "downgraded", "suspended", "cancelled"]
    package_code: Literal["starter", "growth", "enterprise"] | None = None
    subscription_ref: str | None = None
    reason: str = Field(default="Billing webhook event", max_length=300)
