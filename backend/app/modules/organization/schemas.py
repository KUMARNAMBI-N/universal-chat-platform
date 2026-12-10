from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

OrgStatus = Literal["active", "inactive", "archived"]
OrgWritableStatus = Literal["active", "inactive"]


# --- Companies ---


class CompanyCreateRequest(BaseModel):
    code: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
    name: str = Field(min_length=2, max_length=160)
    legal_name: str = Field(min_length=2, max_length=200)
    registration_number: str | None = Field(default=None, max_length=100)
    tax_metadata: dict[str, Any] = Field(default_factory=dict)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=40)
    website: str | None = Field(default=None, max_length=255)
    logo_metadata: dict[str, Any] = Field(default_factory=dict)
    address: str | None = Field(default=None, max_length=255)
    country: str | None = Field(default=None, max_length=80)
    state: str | None = Field(default=None, max_length=80)
    city: str | None = Field(default=None, max_length=80)
    postal_code: str | None = Field(default=None, max_length=32)
    timezone: str = Field(default="UTC", min_length=2, max_length=64)
    currency: str = Field(default="USD", min_length=3, max_length=12)


class CompanyUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    legal_name: str | None = Field(default=None, min_length=2, max_length=200)
    registration_number: str | None = Field(default=None, max_length=100)
    tax_metadata: dict[str, Any] | None = None
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=40)
    website: str | None = Field(default=None, max_length=255)
    logo_metadata: dict[str, Any] | None = None
    address: str | None = Field(default=None, max_length=255)
    country: str | None = Field(default=None, max_length=80)
    state: str | None = Field(default=None, max_length=80)
    city: str | None = Field(default=None, max_length=80)
    postal_code: str | None = Field(default=None, max_length=32)
    timezone: str | None = Field(default=None, min_length=2, max_length=64)
    currency: str | None = Field(default=None, min_length=3, max_length=12)
    status: OrgWritableStatus | None = None
    expected_version: int | None = Field(default=None, ge=1)


class CompanyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    name: str
    legal_name: str
    registration_number: str | None
    tax_metadata: dict[str, Any]
    email: str | None
    phone: str | None
    website: str | None
    logo_metadata: dict[str, Any]
    address: str | None
    country: str | None
    state: str | None
    city: str | None
    postal_code: str | None
    timezone: str
    currency: str
    status: str
    version: int
    created_by: UUID | None
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime


# --- Departments ---


class DepartmentCreateRequest(BaseModel):
    code: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
    name: str = Field(min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=500)
    parent_department_id: UUID | None = None
    head_user_id: UUID | None = None


class DepartmentUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=500)
    parent_department_id: UUID | None = None
    clear_parent_department: bool = False
    head_user_id: UUID | None = None
    clear_head_user: bool = False
    status: OrgWritableStatus | None = None
    expected_version: int | None = Field(default=None, ge=1)


class DepartmentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    code: str
    name: str
    description: str | None
    parent_department_id: UUID | None
    head_user_id: UUID | None
    status: str
    version: int
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime


# --- Teams ---


class TeamCreateRequest(BaseModel):
    code: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
    name: str = Field(min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=500)
    department_id: UUID | None = None
    manager_user_id: UUID | None = None


class TeamUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=500)
    department_id: UUID | None = None
    clear_department: bool = False
    manager_user_id: UUID | None = None
    clear_manager_user: bool = False
    status: OrgWritableStatus | None = None
    expected_version: int | None = Field(default=None, ge=1)


class TeamResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    department_id: UUID | None
    code: str
    name: str
    description: str | None
    manager_user_id: UUID | None
    status: str
    version: int
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime


# --- Designations ---


class DesignationCreateRequest(BaseModel):
    code: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
    name: str = Field(min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=500)
    level: int | None = Field(default=None, ge=0, le=100)
    rank_metadata: dict[str, Any] = Field(default_factory=dict)


class DesignationUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=500)
    level: int | None = Field(default=None, ge=0, le=100)
    rank_metadata: dict[str, Any] | None = None
    status: OrgWritableStatus | None = None
    expected_version: int | None = Field(default=None, ge=1)


class DesignationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    code: str
    name: str
    description: str | None
    level: int | None
    rank_metadata: dict[str, Any]
    status: str
    version: int
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime


# --- Organization Structure Hierarchy ---


class ManagerSummary(BaseModel):
    user_id: UUID
    email: str
    full_name: str


class TeamNodeResponse(BaseModel):
    id: UUID
    code: str
    name: str
    status: str
    manager: ManagerSummary | None = None


class DepartmentTreeNode(BaseModel):
    id: UUID
    code: str
    name: str
    description: str | None
    status: str
    parent_department_id: UUID | None
    head: ManagerSummary | None = None
    teams: list[TeamNodeResponse] = Field(default_factory=list)
    children: list["DepartmentTreeNode"] = Field(default_factory=list)


class CompanyStructureResponse(BaseModel):
    company: CompanyResponse
    departments: list[DepartmentTreeNode]
    unassigned_teams: list[TeamNodeResponse]
    designations_count: int
