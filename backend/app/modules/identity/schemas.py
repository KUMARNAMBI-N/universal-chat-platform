from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

# ------------------------------------------------------------------
# Authentication, Password, Verification & Passwordless
# ------------------------------------------------------------------


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    tenant_id: UUID | None = None
    device_name: str | None = Field(default=None, max_length=120)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=16)


class LogoutRequest(BaseModel):
    refresh_token: str | None = None
    revoke_all: bool = False


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ForgotPasswordResponse(BaseModel):
    message: str
    debug_reset_token: str | None = None


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=16)
    new_password: str = Field(min_length=8, max_length=128)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class VerifyEmailRequest(BaseModel):
    token: str = Field(min_length=16)


class ResendVerificationRequest(BaseModel):
    email: EmailStr


class ResendVerificationResponse(BaseModel):
    message: str
    debug_verification_token: str | None = None


class PasswordlessRequest(BaseModel):
    email: EmailStr
    tenant_id: UUID | None = None


class PasswordlessRequestResponse(BaseModel):
    message: str
    debug_login_token: str | None = None


class PasswordlessVerifyRequest(BaseModel):
    token: str = Field(min_length=16)
    device_name: str | None = Field(default=None, max_length=120)


# ------------------------------------------------------------------
# MFA (TOTP + Recovery Codes)
# ------------------------------------------------------------------


class MFAEnrollRequest(BaseModel):
    label: str = Field(default="Authenticator App", min_length=2, max_length=120)


class MFAEnrollResponse(BaseModel):
    method_id: UUID
    label: str
    secret: str
    provisioning_uri: str


class MFAVerifySetupRequest(BaseModel):
    method_id: UUID
    code: str = Field(min_length=6, max_length=10)


class MFAVerifySetupResponse(BaseModel):
    mfa_enabled: bool
    recovery_codes: list[str]


class MFAChallengeVerifyRequest(BaseModel):
    mfa_challenge_token: str = Field(min_length=16)
    code: str = Field(min_length=6, max_length=20)
    device_name: str | None = Field(default=None, max_length=120)


class MFADisableRequest(BaseModel):
    password: str = Field(min_length=1, max_length=128)
    code: str = Field(min_length=6, max_length=20)


class MFAMethodResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    method_type: str
    label: str
    is_verified: bool
    is_active: bool
    verified_at: datetime | None
    created_at: datetime


class MFARecoveryCodesResponse(BaseModel):
    recovery_codes: list[str]


# ------------------------------------------------------------------
# User Profiles, Auth Tokens & Sessions
# ------------------------------------------------------------------


class UserProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    username: str | None = None
    full_name: str
    phone: str | None = None
    avatar_url: str | None = None
    account_type: str
    status: str
    is_active: bool
    email_verified: bool
    mfa_enabled: bool
    last_login_at: datetime | None = None
    suspended_at: datetime | None = None
    deactivated_at: datetime | None = None
    created_at: datetime


class AuthUserSummary(BaseModel):
    id: UUID
    email: str
    full_name: str
    account_type: str
    scope: Literal["internal", "tenant"]
    tenant_id: UUID | None = None
    roles: list[str]
    permissions: list[str]


class AuthTokenResponse(BaseModel):
    access_token: str | None = None
    refresh_token: str | None = None
    token_type: str = "bearer"  # noqa: S105
    expires_in: int = 0
    user: AuthUserSummary | None = None
    mfa_required: bool = False
    mfa_challenge_token: str | None = None


class MeResponse(BaseModel):
    user: UserProfileResponse
    scope: Literal["internal", "tenant"]
    tenant_id: UUID | None = None
    roles: list[str]
    permissions: list[str]


class SessionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID | None
    device_name: str | None = None
    user_agent: str | None
    ip_address: str | None
    last_seen_at: datetime | None = None
    expires_at: datetime
    created_at: datetime
    is_current: bool = False


# ------------------------------------------------------------------
# RBAC, Permissions & Account Administration
# ------------------------------------------------------------------


class PermissionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    module_code: str
    description: str


class RoleResponse(BaseModel):
    id: UUID
    tenant_id: UUID | None
    code: str
    name: str
    description: str | None
    scope: str
    is_system: bool
    permissions: list[str]
    created_at: datetime


class CreateRoleRequest(BaseModel):
    code: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9_]+$")
    name: str = Field(min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=255)
    scope: Literal["internal", "tenant"] = "internal"
    tenant_id: UUID | None = None
    permission_codes: list[str] = Field(default_factory=list)


class UpdateRoleRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=255)
    permission_codes: list[str] | None = None


class CreateUserRequest(BaseModel):
    email: EmailStr
    username: str | None = Field(
        default=None, min_length=3, max_length=80, pattern=r"^[a-zA-Z0-9._-]+$"
    )
    full_name: str = Field(min_length=2, max_length=160)
    phone: str | None = Field(default=None, max_length=40)
    password: str = Field(min_length=8, max_length=128)
    account_type: Literal["internal", "tenant"] = "internal"
    role_ids: list[UUID] = Field(default_factory=list)


class UpdateUserRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: str | None = Field(default=None, min_length=2, max_length=160)
    username: str | None = Field(
        default=None, min_length=3, max_length=80, pattern=r"^[a-zA-Z0-9._-]+$"
    )
    phone: str | None = Field(default=None, max_length=40)
    avatar_url: str | None = Field(default=None, max_length=255)


class AssignRoleRequest(BaseModel):
    role_id: UUID
    tenant_id: UUID | None = None


class AccountActionReasonRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


# ------------------------------------------------------------------
# Service Accounts & API Keys
# ------------------------------------------------------------------


class ServiceAccountCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=255)
    permission_codes: list[str] = Field(default_factory=list)


class ServiceAccountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID | None
    scope: str
    name: str
    description: str | None
    permission_codes: list[str]
    status: str
    created_by: UUID | None
    revoked_at: datetime | None
    created_at: datetime
    updated_at: datetime


class APIKeyCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    permission_codes: list[str] = Field(default_factory=list)
    rate_limit_per_minute: int = Field(default=120, ge=1, le=10000)
    expires_in_days: int | None = Field(default=90, ge=1, le=730)


class APIKeyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    service_account_id: UUID
    tenant_id: UUID | None
    name: str
    key_prefix: str
    permission_codes: list[str]
    rate_limit_per_minute: int
    expires_at: datetime | None
    last_used_at: datetime | None
    revoked_at: datetime | None
    revocation_reason: str | None
    created_at: datetime


class APIKeyCreatedResponse(BaseModel):
    api_key: APIKeyResponse
    plaintext_key: str


class APIKeyWhoAmIResponse(BaseModel):
    service_account_id: UUID
    api_key_id: UUID
    scope: Literal["internal", "tenant"]
    tenant_id: UUID | None
    permissions: list[str]


# ------------------------------------------------------------------
# External Identity Providers (OIDC / SAML 2.0) & Linked Accounts
# ------------------------------------------------------------------


class ExternalIdPCreateRequest(BaseModel):
    code: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9_-]+$")
    name: str = Field(min_length=2, max_length=120)
    protocol: Literal["oidc", "saml"] = "oidc"
    issuer_url: str = Field(min_length=4, max_length=255)
    client_id: str | None = Field(default=None, min_length=2, max_length=255)
    client_secret: str | None = Field(default=None, min_length=8, max_length=512)
    scopes: list[str] = Field(default_factory=lambda: ["openid", "email", "profile"])
    auto_link_verified_email: bool = False
    provisioning_mode: Literal["existing_only", "jit_create"] = "existing_only"
    allowed_domains: list[str] = Field(default_factory=list)
    default_role_id: UUID | None = None
    sso_enforced: bool = False
    allow_idp_initiated: bool = False
    require_signed_assertions: bool = True
    sp_entity_id: str | None = Field(default=None, max_length=255)
    sso_url: str | None = Field(default=None, max_length=255)
    slo_url: str | None = Field(default=None, max_length=255)
    metadata_url: str | None = Field(default=None, max_length=255)
    idp_certificate_pem: str | None = None
    attribute_mapping: dict[str, str] = Field(default_factory=dict)


class ExternalIdPUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=120)
    issuer_url: str | None = Field(default=None, min_length=4, max_length=255)
    client_id: str | None = Field(default=None, min_length=2, max_length=255)
    client_secret: str | None = Field(default=None, min_length=8, max_length=512)
    scopes: list[str] | None = None
    auto_link_verified_email: bool | None = None
    provisioning_mode: Literal["existing_only", "jit_create"] | None = None
    allowed_domains: list[str] | None = None
    default_role_id: UUID | None = None
    sso_enforced: bool | None = None
    allow_idp_initiated: bool | None = None
    require_signed_assertions: bool | None = None
    sp_entity_id: str | None = Field(default=None, max_length=255)
    sso_url: str | None = Field(default=None, max_length=255)
    slo_url: str | None = Field(default=None, max_length=255)
    metadata_url: str | None = Field(default=None, max_length=255)
    attribute_mapping: dict[str, str] | None = None


class ExternalIdPResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID | None
    code: str
    name: str
    protocol: str
    issuer_url: str
    client_id: str
    scopes: list[str]
    is_active: bool
    auto_link_verified_email: bool
    provisioning_mode: str = "existing_only"
    allowed_domains: list[str] = Field(default_factory=list)
    default_role_id: UUID | None = None
    sso_enforced: bool = False
    allow_idp_initiated: bool = False
    require_signed_assertions: bool = True
    sp_entity_id: str | None = None
    sso_url: str | None = None
    slo_url: str | None = None
    metadata_url: str | None = None
    attribute_mapping: dict[str, str] = Field(default_factory=dict)
    health_status: str = "unknown"
    last_checked_at: datetime | None = None
    last_error: str | None = None
    created_at: datetime


class SSODiscoveryRequest(BaseModel):
    email: EmailStr


class SSODiscoveryResponse(BaseModel):
    sso_required: bool
    provider_id: UUID | None = None
    protocol: str | None = None
    provider_name: str | None = None
    sso_enforced: bool = False


class SSOAuthorizeResponse(BaseModel):
    provider_id: UUID
    protocol: str
    authorization_url: str
    state: str
    expires_at: datetime
    saml_request: str | None = None
    request_id: str | None = None


class OIDCCallbackRequest(BaseModel):
    state: str = Field(min_length=8, max_length=512)
    code: str = Field(min_length=4, max_length=2048)
    redirect_uri: str | None = Field(default=None, max_length=500)


class SAMLMetadataImportRequest(BaseModel):
    metadata_xml: str | None = None
    metadata_url: str | None = Field(default=None, max_length=255)


class SAMLCertificateCreateRequest(BaseModel):
    certificate_pem: str = Field(min_length=40)
    is_primary: bool = False


class SSODomainMappingCreateRequest(BaseModel):
    domain: str = Field(min_length=3, max_length=255)
    is_verified: bool = True


class SSODomainMappingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    provider_id: UUID
    tenant_id: UUID | None
    domain: str
    is_verified: bool
    is_active: bool
    created_at: datetime


class SSORoleMappingCreateRequest(BaseModel):
    external_attribute_name: str = Field(min_length=1, max_length=120)
    external_attribute_value: str = Field(min_length=1, max_length=255)
    role_id: UUID


class SSORoleMappingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    provider_id: UUID
    tenant_id: UUID | None
    external_attribute_name: str
    external_attribute_value: str
    role_id: UUID
    created_at: datetime


class SSOHealthResponse(BaseModel):
    provider_id: UUID
    protocol: str
    health_status: str
    last_error: str | None = None


class ExternalIdentityLinkRequest(BaseModel):
    provider_id: UUID
    external_subject: str = Field(min_length=2, max_length=255)
    external_email: EmailStr | None = None
    password: str = Field(min_length=1, max_length=128)


class ExternalIdentityResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    provider_id: UUID
    user_id: UUID
    tenant_id: UUID | None
    external_subject: str
    external_email: str | None
    linked_at: datetime
    unlinked_at: datetime | None


# ------------------------------------------------------------------
# Security Policies & Security Events
# ------------------------------------------------------------------


class SecurityPolicyUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min_password_length: int = Field(default=10, ge=8, le=128)
    require_uppercase: bool = True
    require_lowercase: bool = True
    require_digit: bool = True
    require_special: bool = False
    password_history_count: int = Field(default=5, ge=0, le=24)
    max_failed_login_attempts: int = Field(default=5, ge=3, le=20)
    lockout_duration_minutes: int = Field(default=15, ge=1, le=1440)
    mfa_required_for_privileged_roles: bool = False
    max_concurrent_sessions: int = Field(default=10, ge=1, le=100)


class SecurityPolicyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID | None = None
    scope_type: str
    tenant_id: UUID | None
    min_password_length: int
    require_uppercase: bool
    require_lowercase: bool
    require_digit: bool
    require_special: bool
    password_history_count: int
    max_failed_login_attempts: int
    lockout_duration_minutes: int
    mfa_required_for_privileged_roles: bool
    max_concurrent_sessions: int
    updated_at: datetime | None = None


class SecurityEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID | None
    actor_id: UUID | None
    target_user_id: UUID | None
    event_type: str
    severity: str
    result: str
    correlation_id: str | None
    ip_address: str | None
    user_agent: str | None
    details: dict[str, Any]
    created_at: datetime
