"""Module 7 ORM Models: Pricing, Price Books, Discounts, Add-ons, Rules, Overrides & Governance."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.base_model import Base, TimestampMixin, UUIDPrimaryKeyMixin


class PricingModel(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Decimal-precision pricing model supporting fixed, recurring, tiered, volume & usage-based."""

    __tablename__ = "pricing_models"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_pricing_models_company_code"),
        CheckConstraint(
            "pricing_type IN ('fixed','one_time','recurring','subscription','per_user',"
            "'per_seat','per_unit','tiered','volume','usage_based','package','custom','negotiated')",
            name="ck_pricing_models_valid_type",
        ),
        CheckConstraint(
            "billing_interval IN ('one_time','daily','weekly','monthly',"
            "'quarterly','half_yearly','yearly','custom')",
            name="ck_pricing_models_valid_interval",
        ),
        CheckConstraint(
            "status IN ('draft','in_review','approved','published','archived')",
            name="ck_pricing_models_valid_status",
        ),
        CheckConstraint(
            "effective_to IS NULL OR effective_from IS NULL OR effective_to >= effective_from",
            name="ck_pricing_models_valid_dates",
        ),
        CheckConstraint("min_quantity >= 1", name="ck_pricing_models_min_qty"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    code: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    pricing_type: Mapped[str] = mapped_column(String(32), nullable=False, default="fixed")
    billing_interval: Mapped[str] = mapped_column(String(24), nullable=False, default="monthly")
    custom_interval_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    currency: Mapped[str] = mapped_column(String(12), nullable=False, default="USD")
    base_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False, default=Decimal("0.0000")
    )
    setup_fee_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False, default=Decimal("0.0000")
    )
    implementation_fee_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False, default=Decimal("0.0000")
    )
    recurring_maintenance_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False, default=Decimal("0.0000")
    )
    tiers_json: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    min_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    max_quantity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="draft", index=True)
    effective_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
    approved_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PriceBook(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Currency- and segment-specific price book with immutable published versions."""

    __tablename__ = "price_books"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_price_books_company_code"),
        CheckConstraint(
            "price_book_type IN ("
            "'default','regional','segment','enterprise','partner','contract_ref')",
            name="ck_price_books_valid_type",
        ),
        CheckConstraint(
            "status IN ('draft','in_review','approved','published','archived')",
            name="ck_price_books_valid_status",
        ),
        CheckConstraint(
            "effective_to IS NULL OR effective_from IS NULL OR effective_to >= effective_from",
            name="ck_price_books_valid_dates",
        ),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    code: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    price_book_type: Mapped[str] = mapped_column(String(32), nullable=False, default="default")
    region: Mapped[str | None] = mapped_column(String(64), nullable=True)
    customer_segment: Mapped[str | None] = mapped_column(String(64), nullable=True)
    currency: Mapped[str] = mapped_column(String(12), nullable=False, default="USD")
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="draft", index=True)
    current_version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    effective_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    approved_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )


class PriceBookVersion(UUIDPrimaryKeyMixin, Base):
    """Immutable snapshot of a published PriceBook and its items."""

    __tablename__ = "price_book_versions"
    __table_args__ = (
        UniqueConstraint("price_book_id", "version_number", name="uq_pb_versions_num"),
        {"schema": "erp"},
    )

    price_book_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.price_books.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="published")
    snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class PriceBookItem(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Offering-specific price entry inside a PriceBook."""

    __tablename__ = "price_book_items"
    __table_args__ = (
        CheckConstraint(
            "offering_type IN ('product','service','package','addon')",
            name="ck_pbi_valid_offering_type",
        ),
        CheckConstraint(
            "status IN ('draft','in_review','approved','published','archived')",
            name="ck_pbi_valid_status",
        ),
        CheckConstraint(
            "effective_to IS NULL OR effective_from IS NULL OR effective_to >= effective_from",
            name="ck_pbi_valid_dates",
        ),
        Index("ix_pbi_book_offering", "price_book_id", "offering_type", "offering_id"),
        {"schema": "erp"},
    )

    price_book_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.price_books.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    offering_type: Mapped[str] = mapped_column(String(24), nullable=False)
    offering_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False, index=True)
    pricing_model_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.pricing_models.id", ondelete="SET NULL"),
        nullable=True,
    )
    currency: Mapped[str] = mapped_column(String(12), nullable=False, default="USD")
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    setup_fee: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False, default=Decimal("0.0000")
    )
    min_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    max_quantity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    effective_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="draft")
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
    approved_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )


class CatalogueDiscount(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Promotional or volume discount definitions."""

    __tablename__ = "catalogue_discounts"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_cat_discounts_company_code"),
        CheckConstraint(
            "discount_type IN ('percentage','fixed_amount','promotional')",
            name="ck_cat_discounts_valid_type",
        ),
        CheckConstraint(
            "status IN ('draft','approved','active','expired','archived')",
            name="ck_cat_discounts_valid_status",
        ),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    code: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    discount_type: Mapped[str] = mapped_column(String(24), nullable=False, default="percentage")
    value: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    currency: Mapped[str | None] = mapped_column(String(12), nullable=True)
    min_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    effective_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_promotional: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    requires_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="draft")
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
    approved_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )


class CatalogueAddon(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Optional add-on upgrades (storage, seats, AI usage, integrations, support)."""

    __tablename__ = "catalogue_addons"
    __table_args__ = (
        UniqueConstraint("company_id", "addon_code", name="uq_cat_addons_company_code"),
        CheckConstraint(
            "addon_type IN ('service_component','product_extension','feature_upgrade',"
            "'support_upgrade','storage','users_seats','ai_usage','integration')",
            name="ck_cat_addons_valid_type",
        ),
        CheckConstraint(
            "status IN ('draft','active','deprecated','archived')",
            name="ck_cat_addons_valid_status",
        ),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    addon_code: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    addon_type: Mapped[str] = mapped_column(String(32), nullable=False, default="feature_upgrade")
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    currency: Mapped[str] = mapped_column(String(12), nullable=False, default="USD")
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    billing_interval: Mapped[str] = mapped_column(String(24), nullable=False, default="monthly")
    compatible_offering_types_json: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    excluded_addon_ids_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    required_addon_ids_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="active")


class CatalogueRule(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Declarative eligibility & compatibility rule (no arbitrary Python/SQL execution)."""

    __tablename__ = "catalogue_rules"
    __table_args__ = (
        UniqueConstraint("company_id", "rule_code", name="uq_cat_rules_company_code"),
        CheckConstraint("rule_kind IN ('eligibility','compatibility')", name="ck_cat_rules_kind"),
        CheckConstraint(
            "target_type IN ('catalogue','product','service','package','addon')",
            name="ck_cat_rules_target_type",
        ),
        CheckConstraint("effect IN ('allow','require','exclude')", name="ck_cat_rules_effect"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    rule_code: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    rule_kind: Mapped[str] = mapped_column(String(24), nullable=False, default="eligibility")
    target_type: Mapped[str] = mapped_column(String(24), nullable=False)
    target_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False, index=True)
    conditions_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    effect: Mapped[str] = mapped_column(String(24), nullable=False, default="allow")
    effective_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class ClientCatalogueAssignment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Client-specific catalogue & price-book assignment (RLS-protected when tenant_id is set)."""

    __tablename__ = "client_catalogue_assignments"
    __table_args__ = (
        UniqueConstraint("client_id", "catalogue_id", name="uq_client_cat_assign"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    client_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.clients.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    tenant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.tenants.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    catalogue_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.catalogues.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    price_book_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.price_books.id", ondelete="SET NULL"),
        nullable=True,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    effective_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    assigned_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )


class ClientCommercialOverride(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Client-specific negotiated pricing, availability & package overrides (RLS-protected)."""

    __tablename__ = "client_commercial_overrides"
    __table_args__ = (
        CheckConstraint(
            "offering_type IN ('product','service','package','addon')",
            name="ck_cco_valid_offering_type",
        ),
        CheckConstraint(
            "status IN ('draft','approved','active','expired')",
            name="ck_cco_valid_status",
        ),
        Index("ix_cco_client_offering", "client_id", "offering_type", "offering_id"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    client_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.clients.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    tenant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.tenants.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    offering_type: Mapped[str] = mapped_column(String(24), nullable=False)
    offering_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    is_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    negotiated_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    currency: Mapped[str] = mapped_column(String(12), nullable=False, default="USD")
    discount_percent: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    package_config_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    restrictions_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    effective_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="draft")
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
    approved_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )


class CatalogueApprovalRecord(UUIDPrimaryKeyMixin, Base):
    """Governance approval record with Separation of Duties (decided_by != requested_by)."""

    __tablename__ = "catalogue_approval_records"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','approved','rejected')",
            name="ck_cat_approval_valid_status",
        ),
        Index("ix_cat_approval_entity", "entity_type", "entity_id"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    action_requested: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    requested_by: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="RESTRICT"), nullable=False
    )
    decided_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
    decision_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CatalogueChangeHistory(UUIDPrimaryKeyMixin, Base):
    """Immutable change history for catalogues, products, services, packages & pricing."""

    __tablename__ = "catalogue_change_history"
    __table_args__ = (
        Index("ix_cat_history_entity", "entity_type", "entity_id"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    change_type: Mapped[str] = mapped_column(String(40), nullable=False)
    diff_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    actor_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CatalogueDocument(UUIDPrimaryKeyMixin, Base):
    """Versioned S3 document/asset metadata for products, services & catalogues."""

    __tablename__ = "catalogue_documents"
    __table_args__ = (
        CheckConstraint(
            "document_type IN ("
            "'specification','technical_guide','brochure','terms','asset','other')",
            name="ck_cat_docs_valid_type",
        ),
        CheckConstraint(
            "status IN ('draft','published','archived')",
            name="ck_cat_docs_valid_status",
        ),
        Index("ix_cat_docs_entity", "entity_type", "entity_id"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    document_type: Mapped[str] = mapped_column(String(32), nullable=False, default="specification")
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(120), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="published")
    uploaded_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CatalogueImportJob(UUIDPrimaryKeyMixin, Base):
    """Audit and execution record for CSV catalogue import/export jobs."""

    __tablename__ = "catalogue_import_jobs"
    __table_args__ = (
        CheckConstraint("job_type IN ('import','export')", name="ck_cat_jobs_valid_type"),
        CheckConstraint(
            "status IN ('pending','completed','failed')",
            name="ck_cat_jobs_valid_status",
        ),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    job_type: Mapped[str] = mapped_column(String(16), nullable=False, default="import")
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    dry_run: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    total_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    valid_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    errors_json: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    storage_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
