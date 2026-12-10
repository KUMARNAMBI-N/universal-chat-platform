from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class TenantCreateRequest(BaseModel):
    slug: str = Field(min_length=2, max_length=80, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    name: str = Field(min_length=2, max_length=160)
    plan_tier: str = Field(default="starter", min_length=2, max_length=32)
    branding: dict[str, Any] = Field(default_factory=dict)
    settings: dict[str, Any] = Field(default_factory=dict)
    initial_modules: list[str] = Field(default_factory=list)


class TenantUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    plan_tier: str | None = Field(default=None, min_length=2, max_length=32)
    branding: dict[str, Any] | None = None
    settings: dict[str, Any] | None = None


class TenantResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    slug: str
    name: str
    status: str
    plan_tier: str
    branding: dict[str, Any]
    settings: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class TenantDomainCreateRequest(BaseModel):
    domain: str = Field(min_length=3, max_length=255)
    is_primary: bool = False


class TenantDomainResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    domain: str
    is_primary: bool
    is_verified: bool
    ssl_status: str
    created_at: datetime


class TenantModuleUpdateRequest(BaseModel):
    is_enabled: bool = True
    config: dict[str, Any] = Field(default_factory=dict)


class TenantModuleResponse(BaseModel):
    module_code: str
    module_name: str
    plane: str
    is_enabled: bool
    config: dict[str, Any]
    enabled_at: datetime | None = None


class TenantMemberAddRequest(BaseModel):
    email: EmailStr
    full_name: str | None = Field(default=None, min_length=2, max_length=160)
    password: str | None = Field(default=None, min_length=8, max_length=128)
    role_code: str = Field(default="tenant_member", min_length=2, max_length=64)


class TenantMemberResponse(BaseModel):
    membership_id: UUID
    tenant_id: UUID
    user_id: UUID
    email: str
    full_name: str
    status: str
    roles: list[str]
    joined_at: datetime


class TenantInvitationCreateRequest(BaseModel):
    email: EmailStr
    role_code: str = Field(default="tenant_member", min_length=2, max_length=64)


class TenantInvitationResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    email: str
    role_id: UUID
    status: str
    expires_at: datetime
    created_at: datetime
    debug_invite_token: str | None = None
