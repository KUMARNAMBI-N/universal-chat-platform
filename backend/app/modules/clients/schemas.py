"""Module 5 Client Management Core Schemas: Clients, Lifecycle, Hierarchy, Contacts & Teams."""

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

ClientType = Literal["individual", "business", "corporate", "government", "institutional"]
GeographicScope = Literal["domestic", "international"]
ClientStatus = Literal[
    "prospect_linked",
    "onboarding",
    "active",
    "inactive",
    "suspended",
    "dormant",
    "at_risk",
    "closed",
    "archived",
]
ContactRole = Literal[
    "primary",
    "secondary",
    "finance",
    "technical",
    "procurement",
    "decision_maker",
    "authorized_rep",
    "billing",
    "emergency",
    "custom",
]


class ClientCreateRequest(BaseModel):
    company_id: UUID
    client_number: str | None = Field(default=None, min_length=2, max_length=64)
    client_type: ClientType = "business"
    geographic_scope: GeographicScope = "domestic"
    name: str = Field(min_length=2, max_length=200)
    legal_name: str | None = Field(default=None, max_length=240)
    display_name: str | None = Field(default=None, max_length=200)
    client_group: str | None = Field(default=None, max_length=120)
    classification: str = Field(default="standard", max_length=48)
    category: str | None = Field(default=None, max_length=80)
    industry: str | None = Field(default=None, max_length=120)
    company_size: str | None = Field(default=None, max_length=64)
    registration_number: str | None = Field(default=None, max_length=80)
    tax_id: str | None = Field(default=None, max_length=80)
    website: str | None = Field(default=None, max_length=255)
    primary_email: EmailStr | None = None
    primary_phone: str | None = Field(default=None, max_length=40)
    country: str | None = Field(default=None, max_length=80)
    timezone: str = Field(default="UTC", max_length=64)
    preferred_currency: str = Field(default="USD", min_length=3, max_length=12)
    parent_client_id: UUID | None = None
    hierarchy_type: str | None = Field(default=None, max_length=48)
    owner_employee_id: UUID | None = None
    secondary_owner_employee_id: UUID | None = None
    source: str = Field(default="direct", max_length=64)
    tags: list[str] = Field(default_factory=list)
    custom_fields: dict[str, Any] = Field(default_factory=dict)
    notes_summary: str | None = None
    visibility_scope: Literal["company", "team", "owner"] = "company"


class ClientConvertFromCRMRequest(BaseModel):
    company_id: UUID
    crm_prospect_id: UUID
    crm_opportunity_id: UUID | None = None
    owner_employee_id: UUID | None = None
    client_type: ClientType = "business"
    classification: str = Field(default="standard", max_length=48)
    copy_crm_contacts: bool = True


class ClientUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    legal_name: str | None = Field(default=None, max_length=240)
    display_name: str | None = Field(default=None, max_length=200)
    client_group: str | None = Field(default=None, max_length=120)
    classification: str | None = Field(default=None, max_length=48)
    category: str | None = Field(default=None, max_length=80)
    industry: str | None = Field(default=None, max_length=120)
    company_size: str | None = Field(default=None, max_length=64)
    registration_number: str | None = Field(default=None, max_length=80)
    tax_id: str | None = Field(default=None, max_length=80)
    website: str | None = Field(default=None, max_length=255)
    primary_email: EmailStr | None = None
    primary_phone: str | None = Field(default=None, max_length=40)
    country: str | None = Field(default=None, max_length=80)
    timezone: str | None = Field(default=None, max_length=64)
    preferred_currency: str | None = Field(default=None, min_length=3, max_length=12)
    parent_client_id: UUID | None = None
    hierarchy_type: str | None = Field(default=None, max_length=48)
    tags: list[str] | None = None
    custom_fields: dict[str, Any] | None = None
    notes_summary: str | None = None
    visibility_scope: Literal["company", "team", "owner"] | None = None
    expected_version: int = Field(ge=1)


class ClientLifecycleTransitionRequest(BaseModel):
    target_status: ClientStatus
    reason: str = Field(min_length=2, max_length=500)
    effective_date: date | None = None
    expected_version: int | None = Field(default=None, ge=1)


class ClientOwnershipTransferRequest(BaseModel):
    new_owner_employee_id: UUID
    secondary_owner_employee_id: UUID | None = None
    reason: str = Field(min_length=2, max_length=500)


class ClientMergeRequest(BaseModel):
    source_client_id: UUID
    target_client_id: UUID
    reason: str = Field(min_length=2, max_length=500)


class ClientResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    client_number: str
    client_type: str
    geographic_scope: str
    name: str
    legal_name: str | None
    display_name: str | None
    client_group: str | None
    classification: str
    category: str | None
    industry: str | None
    company_size: str | None
    registration_number: str | None
    tax_id: str | None
    website: str | None
    primary_email: str | None
    primary_phone: str | None
    country: str | None
    timezone: str
    preferred_currency: str
    parent_client_id: UUID | None
    hierarchy_type: str | None
    crm_prospect_id: UUID | None
    crm_opportunity_id: UUID | None
    owner_employee_id: UUID | None
    secondary_owner_employee_id: UUID | None
    status: str
    source: str
    tags: list[str]
    custom_fields: dict[str, Any]
    visibility_scope: str
    merged_into_client_id: UUID | None
    version: int
    created_at: datetime
    updated_at: datetime


class ClientIdentifierCreateRequest(BaseModel):
    identifier_type: str = Field(min_length=2, max_length=48)
    identifier_value: str = Field(min_length=2, max_length=160)
    issuing_country: str | None = Field(default=None, max_length=80)
    is_primary: bool = False


class ClientIdentifierResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    client_id: UUID
    identifier_type: str
    identifier_value: str
    issuing_country: str | None
    is_primary: bool
    verified: bool


class ClientAddressCreateRequest(BaseModel):
    address_type: Literal["registered", "billing", "shipping", "branch", "location"] = "registered"
    label: str | None = Field(default=None, max_length=120)
    line1: str = Field(min_length=2, max_length=255)
    line2: str | None = Field(default=None, max_length=255)
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    postal_code: str | None = Field(default=None, max_length=32)
    country: str = Field(min_length=2, max_length=80)
    is_primary: bool = False


class ClientAddressResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    client_id: UUID
    address_type: str
    label: str | None
    line1: str
    city: str | None
    country: str
    is_primary: bool


class ClientAccountTeamAddRequest(BaseModel):
    employee_id: UUID
    role_label: str = Field(default="account_manager", max_length=64)
    access_level: Literal["read", "read_write", "owner"] = "read_write"


class ClientAccountTeamResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    client_id: UUID
    employee_id: UUID
    role_label: str
    access_level: str
    is_active: bool


class ClientContactCreateRequest(BaseModel):
    crm_contact_id: UUID | None = None
    first_name: str = Field(min_length=1, max_length=80)
    last_name: str = Field(min_length=1, max_length=80)
    job_title: str | None = Field(default=None, max_length=120)
    department: str | None = Field(default=None, max_length=120)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=40)
    alt_phone: str | None = Field(default=None, max_length=40)
    address: str | None = Field(default=None, max_length=255)
    contact_role: ContactRole = "primary"
    custom_role_label: str | None = Field(default=None, max_length=80)
    preferred_channel: Literal["email", "phone", "sms", "whatsapp", "portal"] = "email"
    consent_preferences: dict[str, Any] = Field(default_factory=dict)
    owner_employee_id: UUID | None = None
    is_primary: bool = False
    notes: str | None = None


class ClientContactUpdateRequest(BaseModel):
    job_title: str | None = Field(default=None, max_length=120)
    department: str | None = Field(default=None, max_length=120)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=40)
    contact_role: ContactRole | None = None
    custom_role_label: str | None = Field(default=None, max_length=80)
    preferred_channel: Literal["email", "phone", "sms", "whatsapp", "portal"] | None = None
    consent_preferences: dict[str, Any] | None = None
    status: Literal["active", "inactive"] | None = None
    is_primary: bool | None = None
    notes: str | None = None
    expected_version: int = Field(ge=1)


class ClientContactResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    client_id: UUID
    crm_contact_id: UUID | None
    first_name: str
    last_name: str
    full_name: str
    job_title: str | None
    department: str | None
    email: str | None
    phone: str | None
    contact_role: str
    custom_role_label: str | None
    preferred_channel: str
    consent_preferences: dict[str, Any]
    status: str
    is_primary: bool
    version: int
