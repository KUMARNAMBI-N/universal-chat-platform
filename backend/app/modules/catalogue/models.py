"""Module 7 ORM Models: Catalogues, Categories, Products, Services, Packages, Features & SLAs."""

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

from app.shared.base_model import Base, SoftDeleteMixin, TimestampMixin, UUIDPrimaryKeyMixin


class Catalogue(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """Commercial catalogue grouping products, services, packages, and visibility."""

    __tablename__ = "catalogues"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_catalogues_company_code"),
        CheckConstraint(
            "catalogue_type IN ('standard','enterprise','regional','partner','custom')",
            name="ck_catalogues_valid_type",
        ),
        CheckConstraint(
            "visibility IN ('internal','client','public_published')",
            name="ck_catalogues_valid_visibility",
        ),
        CheckConstraint(
            "status IN ('draft','in_review','approved','published','suspended','archived')",
            name="ck_catalogues_valid_status",
        ),
        CheckConstraint(
            "effective_to IS NULL OR effective_from IS NULL OR effective_to >= effective_from",
            name="ck_catalogues_valid_dates",
        ),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    owner_department_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.departments.id", ondelete="SET NULL"),
        nullable=True,
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    catalogue_type: Mapped[str] = mapped_column(String(32), nullable=False, default="standard")
    visibility: Mapped[str] = mapped_column(String(32), nullable=False, default="internal")
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft", index=True)
    current_version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    effective_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
    updated_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class CatalogueVersion(UUIDPrimaryKeyMixin, Base):
    """Immutable published snapshot and version history for a Catalogue."""

    __tablename__ = "catalogue_versions"
    __table_args__ = (
        UniqueConstraint("catalogue_id", "version_number", name="uq_catalogue_versions_num"),
        {"schema": "erp"},
    )

    catalogue_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.catalogues.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="published")
    snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    change_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    effective_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CatalogueCategory(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Hierarchical taxonomy for products or services with DB-level cycle protection."""

    __tablename__ = "catalogue_categories"
    __table_args__ = (
        UniqueConstraint("company_id", "domain_type", "code", name="uq_cat_comp_domain_code"),
        CheckConstraint("domain_type IN ('product','service')", name="ck_cat_valid_domain"),
        CheckConstraint("status IN ('active','inactive','archived')", name="ck_cat_valid_status"),
        CheckConstraint("parent_id IS NULL OR parent_id <> id", name="ck_cat_no_self_parent"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    domain_type: Mapped[str] = mapped_column(String(24), nullable=False)
    parent_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.catalogue_categories.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="active")
    attributes_schema_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)


class ServiceLevelDefinition(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Reusable SLA definitions referenced by services and packages."""

    __tablename__ = "service_level_definitions"
    __table_args__ = (
        UniqueConstraint("company_id", "sla_code", name="uq_sla_company_code"),
        CheckConstraint(
            "support_tier IN ('standard','business','enterprise','mission_critical')",
            name="ck_sla_valid_tier",
        ),
        CheckConstraint(
            "status IN ('draft','active','deprecated','archived')",
            name="ck_sla_valid_status",
        ),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    sla_code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    support_tier: Mapped[str] = mapped_column(String(32), nullable=False, default="standard")
    availability_target_percent: Mapped[Decimal] = mapped_column(
        Numeric(6, 3), nullable=False, default=Decimal("99.900")
    )
    response_time_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=240)
    resolution_time_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=1440)
    support_hours: Mapped[str] = mapped_column(String(48), nullable=False, default="business_hours")
    coverage_regions_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    priority_matrix_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    escalation_policy_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    exclusions_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="active")


class CatalogueProduct(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """Commercial product definition (distinct from technical Module Registry)."""

    __tablename__ = "catalogue_products"
    __table_args__ = (
        UniqueConstraint("company_id", "sku", name="uq_cat_products_company_sku"),
        CheckConstraint(
            "product_type IN ('physical','digital','saas','software_license',"
            "'platform_access','subscription','custom_development','service_backed','hybrid')",
            name="ck_cat_products_valid_type",
        ),
        CheckConstraint(
            "status IN ('draft','in_review','approved','published',"
            "'suspended','deprecated','archived')",
            name="ck_cat_products_valid_status",
        ),
        CheckConstraint(
            "replacement_product_id IS NULL OR replacement_product_id <> id",
            name="ck_cat_products_no_self_replace",
        ),
        Index("ix_cat_products_comp_status_type", "company_id", "status", "product_type"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    catalogue_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.catalogues.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    category_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.catalogue_categories.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    sku: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    short_description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    detailed_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    product_type: Mapped[str] = mapped_column(String(32), nullable=False, default="saas")
    brand_owner: Mapped[str | None] = mapped_column(String(160), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft", index=True)
    tags_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    attributes_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    supported_regions_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    supported_currencies_json: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=lambda: ["USD"]
    )
    available_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    available_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    current_version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    tax_classification_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    accounting_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    internal_cost_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    internal_cost_currency: Mapped[str | None] = mapped_column(String(12), nullable=True)
    supplier_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    replacement_product_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.catalogue_products.id", ondelete="SET NULL"),
        nullable=True,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )


class CatalogueProductVersion(UUIDPrimaryKeyMixin, Base):
    """Immutable published product version snapshot."""

    __tablename__ = "catalogue_product_versions"
    __table_args__ = (
        UniqueConstraint("product_id", "version_number", name="uq_cat_prod_versions_num"),
        {"schema": "erp"},
    )

    product_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.catalogue_products.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="published")
    snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    backward_compatible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    change_impact_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    deprecation_notice: Mapped[str | None] = mapped_column(Text, nullable=True)
    effective_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CatalogueService(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """Commercial service definition with deliverables, prerequisites, and SLA reference."""

    __tablename__ = "catalogue_services"
    __table_args__ = (
        UniqueConstraint("company_id", "service_code", name="uq_cat_services_company_code"),
        CheckConstraint(
            "service_type IN ('development','consulting','implementation','managed_service',"
            "'support','maintenance','subscription','training','ai_automation',"
            "'integration','custom')",
            name="ck_cat_services_valid_type",
        ),
        CheckConstraint(
            "delivery_model IN ('remote','onsite','hybrid','managed','self_service')",
            name="ck_cat_services_valid_delivery",
        ),
        CheckConstraint(
            "complexity_level IN ('low','medium','high','enterprise')",
            name="ck_cat_services_valid_complexity",
        ),
        CheckConstraint(
            "status IN ('draft','in_review','approved','published',"
            "'suspended','deprecated','archived')",
            name="ck_cat_services_valid_status",
        ),
        Index("ix_cat_services_comp_status_type", "company_id", "status", "service_type"),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    catalogue_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.catalogues.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    category_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.catalogue_categories.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    service_code: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    short_description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    detailed_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    service_type: Mapped[str] = mapped_column(String(32), nullable=False, default="implementation")
    delivery_model: Mapped[str] = mapped_column(String(32), nullable=False, default="remote")
    owner_employee_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("erp.employees.id", ondelete="SET NULL"), nullable=True
    )
    responsible_department_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("erp.departments.id", ondelete="SET NULL"), nullable=True
    )
    responsible_team_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("erp.teams.id", ondelete="SET NULL"), nullable=True
    )
    estimated_duration_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    complexity_level: Mapped[str] = mapped_column(String(24), nullable=False, default="medium")
    supported_regions_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    prerequisites_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    required_capabilities_json: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    deliverables_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    acceptance_criteria_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    exclusions_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    sla_definition_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.service_level_definitions.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft", index=True)
    tags_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    attributes_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    available_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    available_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    current_version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    tax_classification_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    accounting_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    internal_cost_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    internal_cost_currency: Mapped[str | None] = mapped_column(String(12), nullable=True)
    replacement_service_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.catalogue_services.id", ondelete="SET NULL"),
        nullable=True,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )


class CatalogueServiceVersion(UUIDPrimaryKeyMixin, Base):
    """Immutable published service version snapshot."""

    __tablename__ = "catalogue_service_versions"
    __table_args__ = (
        UniqueConstraint("service_id", "version_number", name="uq_cat_serv_versions_num"),
        {"schema": "erp"},
    )

    service_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.catalogue_services.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="published")
    snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    backward_compatible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    change_impact_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    deprecation_notice: Mapped[str | None] = mapped_column(Text, nullable=True)
    effective_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CatalogueOfferingRelationship(UUIDPrimaryKeyMixin, Base):
    """Dependencies, exclusions, replacements, and relations between offerings."""

    __tablename__ = "catalogue_offering_relationships"
    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "source_type",
            "source_id",
            "target_type",
            "target_id",
            "relationship_type",
            name="uq_cat_offering_rel",
        ),
        CheckConstraint(
            "relationship_type IN ('requires','excludes','replaces','related_to')",
            name="ck_cat_offering_rel_type",
        ),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    source_type: Mapped[str] = mapped_column(String(24), nullable=False)
    source_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False, index=True)
    target_type: Mapped[str] = mapped_column(String(24), nullable=False)
    target_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False, index=True)
    relationship_type: Mapped[str] = mapped_column(String(24), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CataloguePackage(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """Reusable product & service bundle with immutable version snapshots."""

    __tablename__ = "catalogue_packages"
    __table_args__ = (
        UniqueConstraint("company_id", "package_code", name="uq_cat_packages_company_code"),
        CheckConstraint(
            "status IN ('draft','in_review','approved','published',"
            "'suspended','deprecated','archived')",
            name="ck_cat_packages_valid_status",
        ),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    catalogue_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.catalogues.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    package_code: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_customizable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft", index=True)
    bundle_discount_percent: Mapped[Decimal] = mapped_column(
        Numeric(6, 2), nullable=False, default=Decimal("0.00")
    )
    current_version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    effective_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    eligibility_metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )


class CataloguePackageVersion(UUIDPrimaryKeyMixin, Base):
    """Immutable published package version snapshot."""

    __tablename__ = "catalogue_package_versions"
    __table_args__ = (
        UniqueConstraint("package_id", "version_number", name="uq_cat_pkg_versions_num"),
        {"schema": "erp"},
    )

    package_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.catalogue_packages.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="published")
    snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CataloguePackageComponent(UUIDPrimaryKeyMixin, Base):
    """Component line inside a package (product, service, or nested package)."""

    __tablename__ = "catalogue_package_components"
    __table_args__ = (
        UniqueConstraint(
            "package_id",
            "component_type",
            "component_id",
            name="uq_cat_pkg_comp_item",
        ),
        CheckConstraint(
            "component_type IN ('product','service','package')",
            name="ck_cat_pkg_comp_valid_type",
        ),
        CheckConstraint("default_quantity >= 1", name="ck_cat_pkg_comp_qty"),
        {"schema": "erp"},
    )

    package_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.catalogue_packages.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    component_type: Mapped[str] = mapped_column(String(24), nullable=False)
    component_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    is_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    default_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    min_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    max_quantity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    price_override_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    price_override_currency: Mapped[str | None] = mapped_column(String(12), nullable=True)
    discount_percent: Mapped[Decimal] = mapped_column(
        Numeric(6, 2), nullable=False, default=Decimal("0.00")
    )
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CatalogueFeature(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Commercial feature & capability definition (distinct from Module Registry)."""

    __tablename__ = "catalogue_features"
    __table_args__ = (
        UniqueConstraint("company_id", "feature_code", name="uq_cat_features_company_code"),
        CheckConstraint(
            "value_type IN ('boolean','numeric','text','enum')",
            name="ck_cat_features_valid_type",
        ),
        CheckConstraint(
            "status IN ('draft','active','deprecated','archived')",
            name="ck_cat_features_valid_status",
        ),
        {"schema": "erp"},
    )

    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    feature_code: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    category: Mapped[str] = mapped_column(String(80), nullable=False, default="general")
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    value_type: Mapped[str] = mapped_column(String(24), nullable=False, default="boolean")
    default_value_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    allowed_values_json: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    unit_label: Mapped[str | None] = mapped_column(String(40), nullable=True)
    is_configurable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="active")
    version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    module_code_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)


class CatalogueOfferingFeature(UUIDPrimaryKeyMixin, Base):
    """Feature assignment to a product, service, or package."""

    __tablename__ = "catalogue_offering_features"
    __table_args__ = (
        UniqueConstraint(
            "offering_type", "offering_id", "feature_id", name="uq_cat_offering_feature"
        ),
        {"schema": "erp"},
    )

    offering_type: Mapped[str] = mapped_column(String(24), nullable=False)
    offering_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False, index=True)
    feature_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.catalogue_features.id", ondelete="CASCADE"),
        nullable=False,
    )
    value_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    is_included: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CatalogueFeatureRule(UUIDPrimaryKeyMixin, Base):
    """Compatibility, dependency, and exclusion rules between features."""

    __tablename__ = "catalogue_feature_rules"
    __table_args__ = (
        UniqueConstraint("feature_id", "target_feature_id", "rule_type", name="uq_cat_feat_rule"),
        CheckConstraint("feature_id <> target_feature_id", name="ck_cat_feat_rule_no_self"),
        CheckConstraint(
            "rule_type IN ('requires','excludes','compatible_with')",
            name="ck_cat_feat_rule_type",
        ),
        {"schema": "erp"},
    )

    feature_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.catalogue_features.id", ondelete="CASCADE"),
        nullable=False,
    )
    target_feature_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("erp.catalogue_features.id", ondelete="CASCADE"),
        nullable=False,
    )
    rule_type: Mapped[str] = mapped_column(String(24), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
