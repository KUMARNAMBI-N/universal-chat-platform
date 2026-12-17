from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

OrgStatus = Literal["active", "inactive", "suspended", "deactivated", "archived"]
OrgWritableStatus = Literal["active", "inactive"]
BranchType = Literal["headquarters", "regional", "satellite", "warehouse", "remote"]
TeamMemberRole = Literal["lead", "member", "advisor"]
SettingsScopeType = Literal["company", "branch", "department"]
SettingsSourceType = Literal["default", "company", "branch", "department"]
Weekday = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


# ------------------------------------------------------------------
# Structured, Strictly Validated Configuration & Metadata Models
# ------------------------------------------------------------------


class BillingAddressSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line1: str | None = Field(default=None, max_length=255)
    line2: str | None = Field(default=None, max_length=255)
    city: str | None = Field(default=None, max_length=80)
    state: str | None = Field(default=None, max_length=80)
    postal_code: str | None = Field(default=None, max_length=32)
    country: str | None = Field(default=None, max_length=80)


class BusinessInfoSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    industry: str | None = Field(default=None, max_length=120)
    business_type: str | None = Field(default=None, max_length=80)
    founded_year: int | None = Field(default=None, ge=1800, le=2100)
    employee_band: str | None = Field(default=None, max_length=64)


class FiscalYearConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_month: int = Field(default=1, ge=1, le=12)
    start_day: int = Field(default=1, ge=1, le=31)
    label_format: str = Field(default="FY{year}", max_length=32)


class BusinessHoursConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_time: str = Field(default="09:00", pattern=r"^\d{2}:\d{2}$")
    end_time: str = Field(default="18:00", pattern=r"^\d{2}:\d{2}$")
    break_minutes: int = Field(default=60, ge=0, le=240)


def _default_working_days() -> list[Weekday]:
    return ["mon", "tue", "wed", "thu", "fri"]


class BusinessCalendarConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    working_days: list[Weekday] = Field(default_factory=_default_working_days)
    business_hours: BusinessHoursConfig = Field(default_factory=BusinessHoursConfig)
    holiday_calendar_ref: str | None = Field(default=None, max_length=120)


class RegionalSettingsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    locale: str = Field(default="en-US", max_length=24)
    date_format: str = Field(default="YYYY-MM-DD", max_length=32)
    time_format: Literal["12h", "24h"] = "24h"
    week_start_day: Weekday = "mon"


class NumberingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    employee_prefix: str = Field(default="EMP-", max_length=16)
    branch_prefix: str = Field(default="BR-", max_length=16)
    department_prefix: str = Field(default="DEPT-", max_length=16)
    team_prefix: str = Field(default="TEAM-", max_length=16)
    padding: int = Field(default=4, ge=2, le=10)


class OperationalPreferencesConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allow_multi_team_membership: bool = True
    require_department_for_team: bool = False
    auto_approve_branch_transfers: bool = False


class OrganizationSettingsPayload(BaseModel):
    """Structured, validated configuration for company, branch, or department scope."""

    model_config = ConfigDict(extra="forbid")

    timezone: str = Field(default="UTC", min_length=2, max_length=64)
    currency: str = Field(default="USD", min_length=3, max_length=12)
    fiscal_year: FiscalYearConfig = Field(default_factory=FiscalYearConfig)
    calendar: BusinessCalendarConfig = Field(default_factory=BusinessCalendarConfig)
    regional: RegionalSettingsConfig = Field(default_factory=RegionalSettingsConfig)
    numbering: NumberingConfig = Field(default_factory=NumberingConfig)
    operational_preferences: OperationalPreferencesConfig = Field(
        default_factory=OperationalPreferencesConfig
    )


def _reject_explicit_nulls(
    model: BaseModel, *, nullable_fields: frozenset[str] = frozenset()
) -> None:
    for field_name in model.model_fields_set:
        if field_name in nullable_fields:
            continue
        if getattr(model, field_name) is None:
            raise ValueError(
                f"Field '{field_name}' cannot be null; omit it to inherit or use 'reset_fields'."
            )


class FiscalYearOverride(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_month: int | None = Field(default=None, ge=1, le=12)
    start_day: int | None = Field(default=None, ge=1, le=31)
    label_format: str | None = Field(default=None, max_length=32)

    @model_validator(mode="after")
    def _validate_non_null(self) -> "FiscalYearOverride":
        _reject_explicit_nulls(self)
        return self


class BusinessHoursOverride(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    end_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    break_minutes: int | None = Field(default=None, ge=0, le=240)

    @model_validator(mode="after")
    def _validate_non_null(self) -> "BusinessHoursOverride":
        _reject_explicit_nulls(self)
        return self


class BusinessCalendarOverride(BaseModel):
    model_config = ConfigDict(extra="forbid")

    working_days: list[Weekday] | None = None
    business_hours: BusinessHoursOverride | None = None
    holiday_calendar_ref: str | None = Field(default=None, max_length=120)

    @model_validator(mode="after")
    def _validate_non_null(self) -> "BusinessCalendarOverride":
        _reject_explicit_nulls(self, nullable_fields=frozenset({"holiday_calendar_ref"}))
        return self


class RegionalSettingsOverride(BaseModel):
    model_config = ConfigDict(extra="forbid")

    locale: str | None = Field(default=None, max_length=24)
    date_format: str | None = Field(default=None, max_length=32)
    time_format: Literal["12h", "24h"] | None = None
    week_start_day: Weekday | None = None

    @model_validator(mode="after")
    def _validate_non_null(self) -> "RegionalSettingsOverride":
        _reject_explicit_nulls(self)
        return self


class NumberingOverride(BaseModel):
    model_config = ConfigDict(extra="forbid")

    employee_prefix: str | None = Field(default=None, max_length=16)
    branch_prefix: str | None = Field(default=None, max_length=16)
    department_prefix: str | None = Field(default=None, max_length=16)
    team_prefix: str | None = Field(default=None, max_length=16)
    padding: int | None = Field(default=None, ge=2, le=10)

    @model_validator(mode="after")
    def _validate_non_null(self) -> "NumberingOverride":
        _reject_explicit_nulls(self)
        return self


class OperationalPreferencesOverride(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allow_multi_team_membership: bool | None = None
    require_department_for_team: bool | None = None
    auto_approve_branch_transfers: bool | None = None

    @model_validator(mode="after")
    def _validate_non_null(self) -> "OperationalPreferencesOverride":
        _reject_explicit_nulls(self)
        return self


class OrganizationSettingsOverridePayload(BaseModel):
    """Partial override payload for company, branch, or department settings.

    Omitted fields inherit from parent scope (or platform defaults for company).
    Non-nullable fields reject explicit null; use `reset_fields` to clear an override.
    Nullable fields (e.g. `calendar.holiday_calendar_ref`) accept explicit null to override parent.
    """

    model_config = ConfigDict(extra="forbid")

    timezone: str | None = Field(default=None, min_length=2, max_length=64)
    currency: str | None = Field(default=None, min_length=3, max_length=12)
    fiscal_year: FiscalYearOverride | None = None
    calendar: BusinessCalendarOverride | None = None
    regional: RegionalSettingsOverride | None = None
    numbering: NumberingOverride | None = None
    operational_preferences: OperationalPreferencesOverride | None = None

    @model_validator(mode="after")
    def _validate_non_null(self) -> "OrganizationSettingsOverridePayload":
        _reject_explicit_nulls(self)
        return self


class DepartmentBudgetMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    annual_budget: Decimal | None = Field(default=None, ge=0)
    currency: str = Field(default="USD", min_length=3, max_length=12)
    cost_center: str | None = Field(default=None, max_length=64)
    fiscal_year: str | None = Field(default=None, max_length=32)


class LifecycleReasonRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


# ------------------------------------------------------------------
# Companies
# ------------------------------------------------------------------


class CompanyCreateRequest(BaseModel):
    code: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
    name: str = Field(min_length=2, max_length=160)
    display_name: str | None = Field(default=None, max_length=160)
    legal_name: str = Field(min_length=2, max_length=200)
    parent_company_id: UUID | None = None
    registration_number: str | None = Field(default=None, max_length=100)
    tax_metadata: dict[str, Any] = Field(default_factory=dict)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=40)
    website: str | None = Field(default=None, max_length=255)
    logo_metadata: dict[str, Any] = Field(default_factory=dict)
    address: str | None = Field(default=None, max_length=255)
    billing_address: BillingAddressSchema | None = None
    business_info: BusinessInfoSchema | None = None
    fiscal_year_config: FiscalYearConfig | None = None
    business_calendar_config: BusinessCalendarConfig | None = None
    country: str | None = Field(default=None, max_length=80)
    state: str | None = Field(default=None, max_length=80)
    city: str | None = Field(default=None, max_length=80)
    postal_code: str | None = Field(default=None, max_length=32)
    timezone: str = Field(default="UTC", min_length=2, max_length=64)
    currency: str = Field(default="USD", min_length=3, max_length=12)


class CompanyUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    display_name: str | None = Field(default=None, max_length=160)
    legal_name: str | None = Field(default=None, min_length=2, max_length=200)
    parent_company_id: UUID | None = None
    clear_parent_company: bool = False
    registration_number: str | None = Field(default=None, max_length=100)
    tax_metadata: dict[str, Any] | None = None
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=40)
    website: str | None = Field(default=None, max_length=255)
    logo_metadata: dict[str, Any] | None = None
    address: str | None = Field(default=None, max_length=255)
    billing_address: BillingAddressSchema | None = None
    business_info: BusinessInfoSchema | None = None
    fiscal_year_config: FiscalYearConfig | None = None
    business_calendar_config: BusinessCalendarConfig | None = None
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
    display_name: str | None
    legal_name: str
    parent_company_id: UUID | None
    registration_number: str | None
    tax_metadata: dict[str, Any]
    email: str | None
    phone: str | None
    website: str | None
    logo_metadata: dict[str, Any]
    address: str | None
    billing_address: dict[str, Any]
    business_info: dict[str, Any]
    fiscal_year_config: dict[str, Any]
    business_calendar_config: dict[str, Any]
    country: str | None
    state: str | None
    city: str | None
    postal_code: str | None
    timezone: str
    currency: str
    status: str
    version: int
    created_by: UUID | None
    suspended_at: datetime | None
    deactivated_at: datetime | None
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime


# ------------------------------------------------------------------
# Branches
# ------------------------------------------------------------------


class BranchCreateRequest(BaseModel):
    code: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
    name: str = Field(min_length=2, max_length=160)
    branch_type: BranchType = "regional"
    parent_branch_id: UUID | None = None
    address: str | None = Field(default=None, max_length=255)
    country: str | None = Field(default=None, max_length=80)
    state: str | None = Field(default=None, max_length=80)
    city: str | None = Field(default=None, max_length=80)
    postal_code: str | None = Field(default=None, max_length=32)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=40)
    manager_user_id: UUID | None = None
    is_headquarters: bool = False


class BranchUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    branch_type: BranchType | None = None
    parent_branch_id: UUID | None = None
    clear_parent_branch: bool = False
    address: str | None = Field(default=None, max_length=255)
    country: str | None = Field(default=None, max_length=80)
    state: str | None = Field(default=None, max_length=80)
    city: str | None = Field(default=None, max_length=80)
    postal_code: str | None = Field(default=None, max_length=32)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=40)
    manager_user_id: UUID | None = None
    clear_manager_user: bool = False
    is_headquarters: bool | None = None
    expected_version: int | None = Field(default=None, ge=1)


class BranchResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    parent_branch_id: UUID | None
    code: str
    name: str
    branch_type: str
    address: str | None
    country: str | None
    state: str | None
    city: str | None
    postal_code: str | None
    email: str | None
    phone: str | None
    manager_user_id: UUID | None
    is_headquarters: bool
    status: str
    version: int
    created_by: UUID | None
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime


# ------------------------------------------------------------------
# Departments
# ------------------------------------------------------------------


class DepartmentCreateRequest(BaseModel):
    code: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
    name: str = Field(min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=500)
    branch_id: UUID | None = None
    location: str | None = Field(default=None, max_length=200)
    budget_metadata: DepartmentBudgetMetadata | None = None
    parent_department_id: UUID | None = None
    head_user_id: UUID | None = None


class DepartmentUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=500)
    branch_id: UUID | None = None
    clear_branch: bool = False
    location: str | None = Field(default=None, max_length=200)
    budget_metadata: DepartmentBudgetMetadata | None = None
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
    branch_id: UUID | None
    code: str
    name: str
    description: str | None
    location: str | None
    budget_metadata: dict[str, Any]
    parent_department_id: UUID | None
    head_user_id: UUID | None
    status: str
    version: int
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime


# ------------------------------------------------------------------
# Teams & Team Memberships
# ------------------------------------------------------------------


class TeamCreateRequest(BaseModel):
    code: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
    name: str = Field(min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=500)
    branch_id: UUID | None = None
    department_id: UUID | None = None
    parent_team_id: UUID | None = None
    manager_user_id: UUID | None = None


class TeamUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=500)
    branch_id: UUID | None = None
    clear_branch: bool = False
    department_id: UUID | None = None
    clear_department: bool = False
    parent_team_id: UUID | None = None
    clear_parent_team: bool = False
    manager_user_id: UUID | None = None
    clear_manager_user: bool = False
    status: OrgWritableStatus | None = None
    expected_version: int | None = Field(default=None, ge=1)


class TeamResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    branch_id: UUID | None
    department_id: UUID | None
    parent_team_id: UUID | None
    code: str
    name: str
    description: str | None
    manager_user_id: UUID | None
    status: str
    version: int
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime


class TeamMemberAddRequest(BaseModel):
    employee_id: UUID
    member_role: TeamMemberRole = "member"
    effective_start_date: date | None = None


class TeamMemberRemoveRequest(BaseModel):
    effective_end_date: date | None = None
    reason: str | None = Field(default=None, max_length=500)


class TeamMembershipResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    team_id: UUID
    employee_id: UUID
    member_role: str
    effective_start_date: date
    effective_end_date: date | None
    is_active: bool
    added_by: UUID | None
    removed_by: UUID | None
    removal_reason: str | None
    created_at: datetime
    updated_at: datetime


# ------------------------------------------------------------------
# Designations
# ------------------------------------------------------------------


class DesignationCreateRequest(BaseModel):
    code: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
    name: str = Field(min_length=2, max_length=160)
    job_title: str | None = Field(default=None, max_length=160)
    description: str | None = Field(default=None, max_length=500)
    level: int | None = Field(default=None, ge=0, le=100)
    job_grade: str | None = Field(default=None, max_length=40)
    parent_designation_id: UUID | None = None
    rank_metadata: dict[str, Any] = Field(default_factory=dict)


class DesignationUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    job_title: str | None = Field(default=None, max_length=160)
    description: str | None = Field(default=None, max_length=500)
    level: int | None = Field(default=None, ge=0, le=100)
    job_grade: str | None = Field(default=None, max_length=40)
    parent_designation_id: UUID | None = None
    clear_parent_designation: bool = False
    rank_metadata: dict[str, Any] | None = None
    status: OrgWritableStatus | None = None
    expected_version: int | None = Field(default=None, ge=1)


class DesignationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    parent_designation_id: UUID | None
    code: str
    name: str
    job_title: str | None
    description: str | None
    level: int | None
    job_grade: str | None
    rank_metadata: dict[str, Any]
    status: str
    version: int
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime


# ------------------------------------------------------------------
# Settings & History
# ------------------------------------------------------------------


class OrganizationSettingsUpdateRequest(BaseModel):
    settings: OrganizationSettingsOverridePayload = Field(
        default_factory=OrganizationSettingsOverridePayload
    )
    reset_fields: list[str] = Field(default_factory=list)
    change_reason: str = Field(min_length=2, max_length=500)
    expected_config_version: int | None = Field(default=None, ge=1)


class SettingsScopeRef(BaseModel):
    scope_type: SettingsScopeType
    scope_id: UUID
    config_version: int


class EffectiveOrganizationSettingsResponse(BaseModel):
    company_id: UUID
    scope_type: SettingsScopeType
    scope_id: UUID
    inheritance_chain: list[SettingsScopeRef]
    effective_settings: OrganizationSettingsPayload
    sources: dict[str, SettingsSourceType]


class OrganizationSettingsResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    scope_type: str
    scope_id: UUID
    config_version: int
    settings_data: dict[str, Any]
    updated_by: UUID | None
    created_at: datetime
    updated_at: datetime


class OrganizationSettingsHistoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    settings_id: UUID
    scope_type: str
    scope_id: UUID
    config_version: int
    previous_settings: dict[str, Any]
    new_settings: dict[str, Any]
    change_reason: str | None
    changed_by: UUID | None
    changed_at: datetime


class OrganizationHistoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    entity_type: str
    entity_id: UUID
    event_type: str
    previous_values: dict[str, Any]
    new_values: dict[str, Any]
    reason: str | None
    changed_by: UUID | None
    created_at: datetime


# ------------------------------------------------------------------
# Organization Structure & Hierarchy Engine
# ------------------------------------------------------------------


class ManagerSummary(BaseModel):
    user_id: UUID
    email: str
    full_name: str


class EmployeePlacementSummary(BaseModel):
    employee_id: UUID
    employee_number: str
    display_name: str
    job_title: str | None = None
    member_role: str | None = None


class CompanyHierarchyNode(BaseModel):
    id: UUID
    code: str
    name: str
    status: str
    parent_company_id: UUID | None
    subsidiaries: list["CompanyHierarchyNode"] = Field(default_factory=list)


class BranchTreeNode(BaseModel):
    id: UUID
    code: str
    name: str
    branch_type: str
    is_headquarters: bool
    status: str
    parent_branch_id: UUID | None
    manager: ManagerSummary | None = None
    children: list["BranchTreeNode"] = Field(default_factory=list)


class TeamNodeResponse(BaseModel):
    id: UUID
    code: str
    name: str
    status: str
    parent_team_id: UUID | None = None
    branch_id: UUID | None = None
    manager: ManagerSummary | None = None
    members: list[EmployeePlacementSummary] = Field(default_factory=list)
    sub_teams: list["TeamNodeResponse"] = Field(default_factory=list)


class DepartmentTreeNode(BaseModel):
    id: UUID
    code: str
    name: str
    description: str | None
    location: str | None = None
    branch_id: UUID | None = None
    status: str
    parent_department_id: UUID | None
    head: ManagerSummary | None = None
    employees: list[EmployeePlacementSummary] = Field(default_factory=list)
    teams: list[TeamNodeResponse] = Field(default_factory=list)
    children: list["DepartmentTreeNode"] = Field(default_factory=list)


class DesignationTreeNode(BaseModel):
    id: UUID
    code: str
    name: str
    job_title: str | None
    level: int | None
    job_grade: str | None
    status: str
    parent_designation_id: UUID | None
    children: list["DesignationTreeNode"] = Field(default_factory=list)


class CompanyStructureResponse(BaseModel):
    company: CompanyResponse
    subsidiaries: list[CompanyHierarchyNode] = Field(default_factory=list)
    branches: list[BranchTreeNode] = Field(default_factory=list)
    departments: list[DepartmentTreeNode]
    unassigned_teams: list[TeamNodeResponse]
    designations_count: int


class BranchStructureResponse(BaseModel):
    branch: BranchResponse
    child_branches: list[BranchTreeNode]
    departments: list[DepartmentTreeNode]
    teams: list[TeamNodeResponse]


class OrgStructureSearchItem(BaseModel):
    entity_type: Literal["branch", "department", "team", "designation", "employee"]
    entity_id: UUID
    code: str
    name: str
    status: str
    branch_id: UUID | None = None
    department_id: UUID | None = None
