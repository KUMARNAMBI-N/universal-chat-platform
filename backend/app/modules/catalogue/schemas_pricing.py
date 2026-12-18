"""Module 7 Pydantic v2 Schemas: Pricing, Price Books, Discounts, Rules, Overrides & Imports."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

PricingType = Literal[
    "fixed",
    "one_time",
    "recurring",
    "subscription",
    "per_user",
    "per_seat",
    "per_unit",
    "tiered",
    "volume",
    "usage_based",
    "package",
    "custom",
    "negotiated",
]
BillingInterval = Literal[
    "one_time", "daily", "weekly", "monthly", "quarterly", "half_yearly", "yearly", "custom"
]
PriceBookType = Literal["default", "regional", "segment", "enterprise", "partner", "contract_ref"]
AddonType = Literal[
    "service_component",
    "product_extension",
    "feature_upgrade",
    "support_upgrade",
    "storage",
    "users_seats",
    "ai_usage",
    "integration",
]


class PricingTierIn(BaseModel):
    min_qty: int = Field(ge=1)
    max_qty: int | None = Field(default=None, ge=1)
    unit_amount: Decimal = Field(ge=0)
    flat_amount: Decimal = Field(default=Decimal("0.0000"), ge=0)


class PricingModelCreateRequest(BaseModel):
    company_id: UUID
    code: str = Field(min_length=2, max_length=80)
    name: str = Field(min_length=2, max_length=180)
    pricing_type: PricingType = "fixed"
    billing_interval: BillingInterval = "monthly"
    custom_interval_days: int | None = Field(default=None, ge=1)
    currency: str = Field(default="USD", min_length=3, max_length=12)
    base_amount: Decimal = Field(default=Decimal("0.0000"), ge=0)
    setup_fee_amount: Decimal = Field(default=Decimal("0.0000"), ge=0)
    implementation_fee_amount: Decimal = Field(default=Decimal("0.0000"), ge=0)
    recurring_maintenance_amount: Decimal = Field(default=Decimal("0.0000"), ge=0)
    tiers_json: list[PricingTierIn] = Field(default_factory=list)
    min_quantity: int = Field(default=1, ge=1)
    max_quantity: int | None = Field(default=None, ge=1)
    effective_from: date | None = None
    effective_to: date | None = None


class PricingModelOut(BaseModel):
    id: UUID
    company_id: UUID
    code: str
    name: str
    pricing_type: str
    billing_interval: str
    custom_interval_days: int | None
    currency: str
    base_amount: Decimal
    setup_fee_amount: Decimal
    implementation_fee_amount: Decimal
    recurring_maintenance_amount: Decimal
    tiers_json: list[dict[str, Any]]
    min_quantity: int
    max_quantity: int | None
    status: str
    effective_from: date | None
    effective_to: date | None
    version_number: int
    approved_by: UUID | None
    approved_at: datetime | None

    model_config = {"from_attributes": True}


class PriceBookCreateRequest(BaseModel):
    company_id: UUID
    code: str = Field(min_length=2, max_length=80)
    name: str = Field(min_length=2, max_length=180)
    price_book_type: PriceBookType = "default"
    region: str | None = None
    customer_segment: str | None = None
    currency: str = Field(default="USD", min_length=3, max_length=12)
    is_default: bool = False
    effective_from: date | None = None
    effective_to: date | None = None


class PriceBookOut(BaseModel):
    id: UUID
    company_id: UUID
    code: str
    name: str
    price_book_type: str
    region: str | None
    customer_segment: str | None
    currency: str
    is_default: bool
    status: str
    current_version_number: int
    effective_from: date | None
    effective_to: date | None
    version: int

    model_config = {"from_attributes": True}


class PriceBookItemCreateRequest(BaseModel):
    offering_type: Literal["product", "service", "package", "addon"]
    offering_id: UUID
    pricing_model_id: UUID | None = None
    currency: str = Field(default="USD", min_length=3, max_length=12)
    unit_price: Decimal = Field(ge=0)
    setup_fee: Decimal = Field(default=Decimal("0.0000"), ge=0)
    min_quantity: int = Field(default=1, ge=1)
    max_quantity: int | None = Field(default=None, ge=1)
    effective_from: date | None = None
    effective_to: date | None = None


class PriceBookItemOut(BaseModel):
    id: UUID
    price_book_id: UUID
    offering_type: str
    offering_id: UUID
    pricing_model_id: UUID | None
    currency: str
    unit_price: Decimal
    setup_fee: Decimal
    min_quantity: int
    max_quantity: int | None
    effective_from: date | None
    effective_to: date | None
    status: str

    model_config = {"from_attributes": True}


class DiscountCreateRequest(BaseModel):
    company_id: UUID
    code: str = Field(min_length=2, max_length=80)
    name: str = Field(min_length=2, max_length=160)
    discount_type: Literal["percentage", "fixed_amount", "promotional"] = "percentage"
    value: Decimal = Field(ge=0)
    currency: str | None = Field(default=None, min_length=3, max_length=12)
    min_quantity: int = Field(default=1, ge=1)
    effective_from: date | None = None
    effective_to: date | None = None
    is_promotional: bool = False
    requires_approval: bool = True


class AddonCreateRequest(BaseModel):
    company_id: UUID
    addon_code: str = Field(min_length=2, max_length=80)
    name: str = Field(min_length=2, max_length=180)
    addon_type: AddonType = "feature_upgrade"
    description: str | None = None
    currency: str = Field(default="USD", min_length=3, max_length=12)
    unit_price: Decimal = Field(ge=0)
    billing_interval: BillingInterval = "monthly"
    compatible_offering_types_json: list[str] = Field(
        default_factory=lambda: ["product", "package"]
    )
    excluded_addon_ids_json: list[str] = Field(default_factory=list)
    required_addon_ids_json: list[str] = Field(default_factory=list)


class RuleCreateRequest(BaseModel):
    company_id: UUID
    rule_code: str = Field(min_length=2, max_length=80)
    name: str = Field(min_length=2, max_length=180)
    rule_kind: Literal["eligibility", "compatibility"] = "eligibility"
    target_type: Literal["catalogue", "product", "service", "package", "addon"]
    target_id: UUID
    conditions_json: dict[str, Any]
    effect: Literal["allow", "require", "exclude"] = "allow"
    effective_from: date | None = None
    effective_to: date | None = None


class RuleEvaluateRequest(BaseModel):
    company_id: UUID
    target_type: Literal["catalogue", "product", "service", "package", "addon"]
    target_id: UUID
    context: dict[str, Any] = Field(default_factory=dict)
    selected_addon_ids: list[UUID] = Field(default_factory=list)


class ClientCatalogueAssignRequest(BaseModel):
    company_id: UUID
    client_id: UUID
    tenant_id: UUID | None = None
    catalogue_id: UUID
    price_book_id: UUID | None = None
    effective_from: date | None = None
    effective_to: date | None = None


class ClientOverrideCreateRequest(BaseModel):
    company_id: UUID
    client_id: UUID
    tenant_id: UUID | None = None
    offering_type: Literal["product", "service", "package", "addon"]
    offering_id: UUID
    is_available: bool = True
    negotiated_price: Decimal | None = Field(default=None, ge=0)
    currency: str = Field(default="USD", min_length=3, max_length=12)
    discount_percent: Decimal | None = Field(default=None, ge=0, le=100)
    package_config_json: dict[str, Any] = Field(default_factory=dict)
    restrictions_json: dict[str, Any] = Field(default_factory=dict)
    effective_from: date | None = None
    effective_to: date | None = None


class QuoteResolveRequest(BaseModel):
    company_id: UUID
    offering_type: Literal["product", "service", "package"]
    offering_id: UUID
    quantity: int = Field(default=1, ge=1)
    target_currency: str | None = Field(default=None, min_length=3, max_length=12)
    client_id: UUID | None = None
    price_book_id: UUID | None = None
    discount_code: str | None = None
    as_of: date | None = None


class ApprovalDecisionRequest(BaseModel):
    decision: Literal["approved", "rejected"]
    decision_notes: str | None = Field(default=None, max_length=500)


class DocumentCreateRequest(BaseModel):
    company_id: UUID
    entity_type: Literal["catalogue", "product", "service", "package"]
    entity_id: UUID
    document_type: Literal[
        "specification", "technical_guide", "brochure", "terms", "asset", "other"
    ] = "specification"
    title: str = Field(min_length=2, max_length=200)
    file_name: str = Field(min_length=1, max_length=255)
    mime_type: str = Field(default="application/pdf", max_length=120)
    file_size: int = Field(default=0, ge=0)
    version_number: int = Field(default=1, ge=1)


class CSVImportRequest(BaseModel):
    company_id: UUID
    catalogue_id: UUID
    entity_type: Literal["products", "services"] = "products"
    csv_content: str = Field(min_length=1)
    dry_run: bool = True
