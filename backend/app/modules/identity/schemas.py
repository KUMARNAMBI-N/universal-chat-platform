from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    tenant_id: UUID | None = None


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


class VerifyEmailRequest(BaseModel):
    token: str = Field(min_length=16)


class UserProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    full_name: str
    account_type: str
    status: str
    is_active: bool
    email_verified: bool
    mfa_enabled: bool
    last_login_at: datetime | None = None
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
    access_token: str
    refresh_token: str
    token_type: str = "bearer"  # noqa: S105
    expires_in: int
    user: AuthUserSummary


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
    user_agent: str | None
    ip_address: str | None
    expires_at: datetime
    created_at: datetime
    is_current: bool = False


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
    full_name: str = Field(min_length=2, max_length=160)
    password: str = Field(min_length=8, max_length=128)
    account_type: Literal["internal", "tenant"] = "internal"
    role_ids: list[UUID] = Field(default_factory=list)


class AssignRoleRequest(BaseModel):
    role_id: UUID
    tenant_id: UUID | None = None
