"""Module 7 Pydantic v2 Schemas: Catalogues, Categories, Products, Services, Packages & SLAs."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

CatalogueType = Literal["standard", "enterprise", "regional", "partner", "custom"]
CatalogueVisibility = Literal["internal", "client", "public_published"]
LifecycleStatus = Literal[
    "draft", "in_review", "approved", "published", "suspended", "deprecated", "archived"
]
CategoryDomain = Literal["product", "service"]
ProductType = Literal[
    "physical",
    "digital",
    "saas",
    "software_license",
    "platform_access",
    "subscription",
    "custom_development",
    "service_backed",
    "hybrid",
]
ServiceType = Literal[
    "development",
    "consulting",
    "implementation",
    "managed_service",
    "support",
    "maintenance",
    "subscription",
    "training",
    "ai_automation",
    "integration",
    "custom",
]
DeliveryModel = Literal["remote", "onsite", "hybrid", "managed", "self_service"]
ComplexityLevel = Literal["low", "medium", "high", "enterprise"]
FeatureValueType = Literal["boolean", "numeric", "text", "enum"]
SupportTier = Literal["standard", "business", "enterprise", "mission_critical"]


class CatalogueCreateRequest(BaseModel):
    company_id: UUID
    owner_department_id: UUID | None = None
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=200)
    description: str | None = None
    catalogue_type: CatalogueType = "standard"
    visibility: CatalogueVisibility = "internal"
    is_default: bool = False
    effective_from: date | None = None
    effective_to: date | None = None
    config_json: dict[str, Any] = Field(default_factory=dict)


class CatalogueUpdateRequest(BaseModel):
    version: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = None
    visibility: CatalogueVisibility | None = None
    is_default: bool | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    config_json: dict[str, Any] | None = None


class CatalogueOut(BaseModel):
    id: UUID
    company_id: UUID
    owner_department_id: UUID | None
    code: str
    name: str
    description: str | None
    catalogue_type: str
    visibility: str
    is_default: bool
    status: str
    current_version_number: int
    effective_from: date | None
    effective_to: date | None
    config_json: dict[str, Any]
    version: int
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class LifecycleActionRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=500)
    change_summary: str | None = Field(default=None, max_length=1000)
    deprecation_notice: str | None = Field(default=None, max_length=1000)
    replacement_id: UUID | None = None


class CategoryCreateRequest(BaseModel):
    company_id: UUID
    domain_type: CategoryDomain
    parent_id: UUID | None = None
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=160)
    description: str | None = None
    sort_order: int = 0
    attributes_schema_json: dict[str, Any] = Field(default_factory=dict)
    metadata_json: dict[str, Any] = Field(default_factory=dict)


class CategoryUpdateRequest(BaseModel):
    parent_id: UUID | None = None
    name: str | None = Field(default=None, min_length=2, max_length=160)
    description: str | None = None
    sort_order: int | None = None
    status: Literal["active", "inactive", "archived"] | None = None
    attributes_schema_json: dict[str, Any] | None = None
    metadata_json: dict[str, Any] | None = None


class CategoryOut(BaseModel):
    id: UUID
    company_id: UUID
    domain_type: str
    parent_id: UUID | None
    code: str
    name: str
    description: str | None
    sort_order: int
    status: str
    attributes_schema_json: dict[str, Any]
    metadata_json: dict[str, Any]

    model_config = {"from_attributes": True}


class SLACreateRequest(BaseModel):
    company_id: UUID
    sla_code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=160)
    support_tier: SupportTier = "standard"
    availability_target_percent: Decimal = Field(default=Decimal("99.900"), ge=0, le=100)
    response_time_minutes: int = Field(default=240, ge=1)
    resolution_time_minutes: int = Field(default=1440, ge=1)
    support_hours: str = Field(default="business_hours", max_length=48)
    coverage_regions_json: list[str] = Field(default_factory=list)
    priority_matrix_json: dict[str, Any] = Field(default_factory=dict)
    escalation_policy_ref: str | None = None
    exclusions_json: list[str] = Field(default_factory=list)


class SLAOut(BaseModel):
    id: UUID
    company_id: UUID
    sla_code: str
    name: str
    support_tier: str
    availability_target_percent: Decimal
    response_time_minutes: int
    resolution_time_minutes: int
    support_hours: str
    coverage_regions_json: list[str]
    priority_matrix_json: dict[str, Any]
    escalation_policy_ref: str | None
    exclusions_json: list[str]
    version_number: int
    status: str

    model_config = {"from_attributes": True}


class ProductCreateRequest(BaseModel):
    company_id: UUID
    catalogue_id: UUID
    category_id: UUID | None = None
    sku: str = Field(min_length=2, max_length=80)
    name: str = Field(min_length=2, max_length=200)
    short_description: str | None = Field(default=None, max_length=500)
    detailed_description: str | None = None
    product_type: ProductType = "saas"
    brand_owner: str | None = None
    tags_json: list[str] = Field(default_factory=list)
    attributes_json: dict[str, Any] = Field(default_factory=dict)
    supported_regions_json: list[str] = Field(default_factory=list)
    supported_currencies_json: list[str] = Field(default_factory=lambda: ["USD"])
    available_from: date | None = None
    available_to: date | None = None
    tax_classification_code: str | None = None
    accounting_code: str | None = None
    internal_cost_amount: Decimal | None = Field(default=None, ge=0)
    internal_cost_currency: str | None = Field(default=None, max_length=12)
    supplier_ref: str | None = None


class ProductUpdateRequest(BaseModel):
    version: int = Field(ge=1)
    category_id: UUID | None = None
    name: str | None = Field(default=None, min_length=2, max_length=200)
    short_description: str | None = Field(default=None, max_length=500)
    detailed_description: str | None = None
    tags_json: list[str] | None = None
    attributes_json: dict[str, Any] | None = None
    supported_regions_json: list[str] | None = None
    supported_currencies_json: list[str] | None = None
    available_from: date | None = None
    available_to: date | None = None
    tax_classification_code: str | None = None
    accounting_code: str | None = None
    internal_cost_amount: Decimal | None = Field(default=None, ge=0)
    internal_cost_currency: str | None = Field(default=None, max_length=12)


class ProductOut(BaseModel):
    id: UUID
    company_id: UUID
    catalogue_id: UUID
    category_id: UUID | None
    sku: str
    name: str
    short_description: str | None
    detailed_description: str | None
    product_type: str
    brand_owner: str | None
    status: str
    tags_json: list[str]
    attributes_json: dict[str, Any]
    supported_regions_json: list[str]
    supported_currencies_json: list[str]
    available_from: date | None
    available_to: date | None
    current_version_number: int
    tax_classification_code: str | None
    accounting_code: str | None
    internal_cost_amount: Decimal | None = None
    internal_cost_currency: str | None = None
    supplier_ref: str | None = None
    replacement_product_id: UUID | None
    version: int
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class ServiceCreateRequest(BaseModel):
    company_id: UUID
    catalogue_id: UUID
    category_id: UUID | None = None
    service_code: str = Field(min_length=2, max_length=80)
    name: str = Field(min_length=2, max_length=200)
    short_description: str | None = Field(default=None, max_length=500)
    detailed_description: str | None = None
    service_type: ServiceType = "implementation"
    delivery_model: DeliveryModel = "remote"
    owner_employee_id: UUID | None = None
    responsible_department_id: UUID | None = None
    responsible_team_id: UUID | None = None
    estimated_duration_days: int | None = Field(default=None, ge=1)
    complexity_level: ComplexityLevel = "medium"
    supported_regions_json: list[str] = Field(default_factory=list)
    prerequisites_json: list[str] = Field(default_factory=list)
    required_capabilities_json: list[str] = Field(default_factory=list)
    deliverables_json: list[dict[str, Any]] = Field(default_factory=list)
    acceptance_criteria_json: list[str] = Field(default_factory=list)
    exclusions_json: list[str] = Field(default_factory=list)
    sla_definition_id: UUID | None = None
    tags_json: list[str] = Field(default_factory=list)
    attributes_json: dict[str, Any] = Field(default_factory=dict)
    tax_classification_code: str | None = None
    accounting_code: str | None = None
    internal_cost_amount: Decimal | None = Field(default=None, ge=0)
    internal_cost_currency: str | None = Field(default=None, max_length=12)


class ServiceUpdateRequest(BaseModel):
    version: int = Field(ge=1)
    category_id: UUID | None = None
    name: str | None = Field(default=None, min_length=2, max_length=200)
    short_description: str | None = Field(default=None, max_length=500)
    detailed_description: str | None = None
    delivery_model: DeliveryModel | None = None
    estimated_duration_days: int | None = Field(default=None, ge=1)
    complexity_level: ComplexityLevel | None = None
    deliverables_json: list[dict[str, Any]] | None = None
    acceptance_criteria_json: list[str] | None = None
    sla_definition_id: UUID | None = None
    tags_json: list[str] | None = None
    attributes_json: dict[str, Any] | None = None
    internal_cost_amount: Decimal | None = Field(default=None, ge=0)
    internal_cost_currency: str | None = Field(default=None, max_length=12)


class ServiceOut(BaseModel):
    id: UUID
    company_id: UUID
    catalogue_id: UUID
    category_id: UUID | None
    service_code: str
    name: str
    short_description: str | None
    detailed_description: str | None
    service_type: str
    delivery_model: str
    owner_employee_id: UUID | None
    responsible_department_id: UUID | None
    responsible_team_id: UUID | None
    estimated_duration_days: int | None
    complexity_level: str
    supported_regions_json: list[str]
    prerequisites_json: list[str]
    required_capabilities_json: list[str]
    deliverables_json: list[dict[str, Any]]
    acceptance_criteria_json: list[str]
    exclusions_json: list[str]
    sla_definition_id: UUID | None
    status: str
    tags_json: list[str]
    attributes_json: dict[str, Any]
    current_version_number: int
    tax_classification_code: str | None
    accounting_code: str | None
    internal_cost_amount: Decimal | None = None
    internal_cost_currency: str | None = None
    replacement_service_id: UUID | None
    version: int
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class OfferingRelationshipCreateRequest(BaseModel):
    company_id: UUID
    source_type: Literal["product", "service", "package"]
    source_id: UUID
    target_type: Literal["product", "service", "package"]
    target_id: UUID
    relationship_type: Literal["requires", "excludes", "replaces", "related_to"]
    notes: str | None = None


class PackageCreateRequest(BaseModel):
    company_id: UUID
    catalogue_id: UUID
    package_code: str = Field(min_length=2, max_length=80)
    name: str = Field(min_length=2, max_length=200)
    description: str | None = None
    is_customizable: bool = False
    bundle_discount_percent: Decimal = Field(default=Decimal("0.00"), ge=0, le=100)
    effective_from: date | None = None
    effective_to: date | None = None
    eligibility_metadata_json: dict[str, Any] = Field(default_factory=dict)


class PackageComponentAddRequest(BaseModel):
    component_type: Literal["product", "service", "package"]
    component_id: UUID
    is_required: bool = True
    default_quantity: int = Field(default=1, ge=1)
    min_quantity: int = Field(default=1, ge=1)
    max_quantity: int | None = Field(default=None, ge=1)
    price_override_amount: Decimal | None = Field(default=None, ge=0)
    price_override_currency: str | None = Field(default=None, max_length=12)
    discount_percent: Decimal = Field(default=Decimal("0.00"), ge=0, le=100)
    sort_order: int = 0


class PackageOut(BaseModel):
    id: UUID
    company_id: UUID
    catalogue_id: UUID
    package_code: str
    name: str
    description: str | None
    is_customizable: bool
    status: str
    bundle_discount_percent: Decimal
    current_version_number: int
    effective_from: date | None
    effective_to: date | None
    eligibility_metadata_json: dict[str, Any]
    version: int
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class FeatureCreateRequest(BaseModel):
    company_id: UUID
    feature_code: str = Field(min_length=2, max_length=80)
    name: str = Field(min_length=2, max_length=160)
    category: str = Field(default="general", max_length=80)
    description: str | None = None
    value_type: FeatureValueType = "boolean"
    default_value_json: dict[str, Any] = Field(default_factory=dict)
    allowed_values_json: list[Any] = Field(default_factory=list)
    unit_label: str | None = Field(default=None, max_length=40)
    is_configurable: bool = True
    module_code_ref: str | None = Field(default=None, max_length=64)


class OfferingFeatureAssignRequest(BaseModel):
    feature_id: UUID
    value_json: dict[str, Any] = Field(default_factory=dict)
    is_included: bool = True


class FeatureOut(BaseModel):
    id: UUID
    company_id: UUID
    feature_code: str
    name: str
    category: str
    description: str | None
    value_type: str
    default_value_json: dict[str, Any]
    allowed_values_json: list[Any]
    unit_label: str | None
    is_configurable: bool
    status: str
    version_number: int
    module_code_ref: str | None

    model_config = {"from_attributes": True}
