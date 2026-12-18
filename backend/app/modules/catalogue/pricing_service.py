"""Module 7 Pricing, Price Books, Rules, Client Overrides, Documents, Import/Export & Analytics."""

import csv
import io
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import AppError, ConflictError, ForbiddenError, NotFoundError
from app.infrastructure.storage import (
    PresignedDownload,
    PresignedUpload,
    S3PresignedStorageClient,
    build_erp_storage_key,
)
from app.modules.audit.service import record_audit_event
from app.modules.catalogue.models import (
    Catalogue,
    CataloguePackage,
    CatalogueProduct,
    CatalogueService,
)
from app.modules.catalogue.models_pricing import (
    CatalogueAddon,
    CatalogueApprovalRecord,
    CatalogueDiscount,
    CatalogueDocument,
    CatalogueImportJob,
    CatalogueRule,
    ClientCatalogueAssignment,
    ClientCommercialOverride,
    PriceBook,
    PriceBookItem,
    PriceBookVersion,
    PricingModel,
)
from app.modules.catalogue.ports import OfferingQuoteResolution, ensure_offering_exists
from app.modules.catalogue.schemas_pricing import (
    AddonCreateRequest,
    ClientCatalogueAssignRequest,
    ClientOverrideCreateRequest,
    CSVImportRequest,
    DiscountCreateRequest,
    DocumentCreateRequest,
    PriceBookCreateRequest,
    PriceBookItemCreateRequest,
    PricingModelCreateRequest,
    RuleCreateRequest,
    RuleEvaluateRequest,
)
from app.modules.clients.models import Client
from app.modules.crm.models_growth import CRMExchangeRate
from app.modules.crm.revenue_service import CurrencyService

_DECIMAL_ZERO = Decimal("0.0000")


def _quantize_money(amount: Decimal, currency: str) -> Decimal:
    places = "1" if currency.upper() in {"JPY", "KRW"} else "0.01"
    return amount.quantize(Decimal(places), rounding=ROUND_HALF_UP)


def _dates_overlap(
    start_a: date | None, end_a: date | None, start_b: date | None, end_b: date | None
) -> bool:
    s_a = start_a or date.min
    e_a = end_a or date.max
    s_b = start_b or date.min
    e_b = end_b or date.max
    return s_a <= e_b and s_b <= e_a


def _evaluate_declarative_conditions(conditions: dict[str, Any], context: dict[str, Any]) -> bool:
    """Safely evaluate declarative JSON rule conditions without executing code or SQL."""
    for key, spec in conditions.items():
        actual = context.get(key)
        if isinstance(spec, dict):
            if "eq" in spec and actual != spec["eq"]:
                return False
            if "neq" in spec and actual == spec["neq"]:
                return False
            if "in" in spec and actual not in spec["in"]:
                return False
            if "not_in" in spec and actual in spec["not_in"]:
                return False
            if "gte" in spec and (
                actual is None or Decimal(str(actual)) < Decimal(str(spec["gte"]))
            ):
                return False
            if "lte" in spec and (
                actual is None or Decimal(str(actual)) > Decimal(str(spec["lte"]))
            ):
                return False
            if "contains" in spec and (
                not isinstance(actual, list) or spec["contains"] not in actual
            ):
                return False
        else:
            if actual != spec:
                return False
    return True


class CataloguePricingService:
    """Pricing engine, price books, rules, client commercial overrides, docs & CSV jobs."""

    def __init__(self, session: AsyncSession, settings: Settings | None = None) -> None:
        self.session = session
        self.settings = settings
        self.currency_service = CurrencyService(session)

    # ------------------------------------------------------------------
    # Pricing Models & Decimal Calculation
    # ------------------------------------------------------------------
    async def create_pricing_model(
        self, data: PricingModelCreateRequest, *, actor_id: UUID
    ) -> PricingModel:
        if data.max_quantity is not None and data.max_quantity < data.min_quantity:
            raise AppError("INVALID_QUANTITY_RANGE", "max_quantity must be >= min_quantity.")
        if data.effective_to and data.effective_from and data.effective_to < data.effective_from:
            raise AppError("INVALID_DATE_RANGE", "effective_to must be >= effective_from.")

        pm = PricingModel(
            company_id=data.company_id,
            code=data.code.strip().upper(),
            name=data.name.strip(),
            pricing_type=data.pricing_type,
            billing_interval=data.billing_interval,
            custom_interval_days=data.custom_interval_days,
            currency=data.currency.strip().upper(),
            base_amount=data.base_amount,
            setup_fee_amount=data.setup_fee_amount,
            implementation_fee_amount=data.implementation_fee_amount,
            recurring_maintenance_amount=data.recurring_maintenance_amount,
            tiers_json=[t.model_dump(mode="json") for t in data.tiers_json],
            min_quantity=data.min_quantity,
            max_quantity=data.max_quantity,
            effective_from=data.effective_from,
            effective_to=data.effective_to,
            created_by=actor_id,
        )
        self.session.add(pm)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Pricing model code already exists for this company.") from exc
        return pm

    async def approve_pricing_model(
        self, pricing_model_id: UUID, *, actor_id: UUID
    ) -> PricingModel:
        pm = await self.session.get(PricingModel, pricing_model_id)
        if pm is None:
            raise NotFoundError("Pricing model not found.")
        if pm.created_by == actor_id:
            raise ForbiddenError(
                "Separation of duties violation: creator cannot approve own pricing model."
            )
        pm.status = "approved"
        pm.approved_by = actor_id
        pm.approved_at = datetime.now(UTC)
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="catalogue.pricing_model_approved",
            resource_type="pricing_model",
            resource_id=str(pm.id),
            actor_id=actor_id,
        )
        return pm

    def calculate_model_amount(self, pm: PricingModel, quantity: int) -> tuple[Decimal, Decimal]:
        """Compute (recurring/unit subtotal, one-time setup+impl fee) using Decimal only."""
        if quantity < pm.min_quantity or (
            pm.max_quantity is not None and quantity > pm.max_quantity
        ):
            raise AppError(
                "QUANTITY_OUT_OF_RANGE",
                f"Quantity {quantity} outside allowed range "
                f"[{pm.min_quantity}, {pm.max_quantity}].",
            )
        one_time = Decimal(pm.setup_fee_amount) + Decimal(pm.implementation_fee_amount)
        qty_dec = Decimal(quantity)

        if pm.pricing_type == "tiered" and pm.tiers_json:
            total = _DECIMAL_ZERO
            remaining = quantity
            for tier in sorted(pm.tiers_json, key=lambda t: int(t["min_qty"])):
                if remaining <= 0:
                    break
                t_min = int(tier["min_qty"])
                t_max = int(tier["max_qty"]) if tier.get("max_qty") is not None else None
                span = (t_max - t_min + 1) if t_max is not None else remaining
                used = min(remaining, span)
                total += Decimal(str(tier.get("flat_amount", "0"))) + (
                    Decimal(str(tier["unit_amount"])) * Decimal(used)
                )
                remaining -= used
            return total, one_time

        if pm.pricing_type == "volume" and pm.tiers_json:
            matched_unit = Decimal(pm.base_amount)
            matched_flat = _DECIMAL_ZERO
            for tier in sorted(pm.tiers_json, key=lambda t: int(t["min_qty"])):
                t_min = int(tier["min_qty"])
                t_max = int(tier["max_qty"]) if tier.get("max_qty") is not None else None
                if quantity >= t_min and (t_max is None or quantity <= t_max):
                    matched_unit = Decimal(str(tier["unit_amount"]))
                    matched_flat = Decimal(str(tier.get("flat_amount", "0")))
            return matched_flat + (matched_unit * qty_dec), one_time

        if pm.pricing_type in ("fixed", "one_time", "package"):
            return Decimal(pm.base_amount), one_time

        return Decimal(pm.base_amount) * qty_dec, one_time

    # ------------------------------------------------------------------
    # Price Books & Items (Immutability + Overlap Validation)
    # ------------------------------------------------------------------
    async def create_price_book(self, data: PriceBookCreateRequest, *, actor_id: UUID) -> PriceBook:
        pb = PriceBook(
            company_id=data.company_id,
            code=data.code.strip().upper(),
            name=data.name.strip(),
            price_book_type=data.price_book_type,
            region=data.region,
            customer_segment=data.customer_segment,
            currency=data.currency.strip().upper(),
            is_default=data.is_default,
            effective_from=data.effective_from,
            effective_to=data.effective_to,
            created_by=actor_id,
        )
        self.session.add(pb)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Price book code already exists for this company.") from exc
        return pb

    async def add_price_book_item(
        self, price_book_id: UUID, data: PriceBookItemCreateRequest, *, actor_id: UUID
    ) -> PriceBookItem:
        pb = await self.session.get(PriceBook, price_book_id)
        if pb is None:
            raise NotFoundError("Price book not found.")
        if pb.status == "published":
            raise ConflictError(
                "Published price book is immutable; create a new version before adding items."
            )
        if data.currency.strip().upper() != pb.currency:
            raise AppError(
                "CURRENCY_MISMATCH",
                f"Price book item currency must match price book currency '{pb.currency}'.",
            )
        await ensure_offering_exists(
            self.session,
            company_id=pb.company_id,
            offering_type=data.offering_type,
            offering_id=data.offering_id,
        )

        # Validate effective-date overlap for same offering & quantity window
        existing_items = (
            (
                await self.session.execute(
                    select(PriceBookItem).where(
                        PriceBookItem.price_book_id == pb.id,
                        PriceBookItem.offering_type == data.offering_type,
                        PriceBookItem.offering_id == data.offering_id,
                        PriceBookItem.status != "archived",
                    )
                )
            )
            .scalars()
            .all()
        )
        for existing in existing_items:
            if _dates_overlap(
                existing.effective_from,
                existing.effective_to,
                data.effective_from,
                data.effective_to,
            ):
                raise ConflictError("Overlapping effective-date price book item exists.")

        item = PriceBookItem(
            price_book_id=pb.id,
            offering_type=data.offering_type,
            offering_id=data.offering_id,
            pricing_model_id=data.pricing_model_id,
            currency=pb.currency,
            unit_price=data.unit_price,
            setup_fee=data.setup_fee,
            min_quantity=data.min_quantity,
            max_quantity=data.max_quantity,
            effective_from=data.effective_from,
            effective_to=data.effective_to,
            created_by=actor_id,
        )
        self.session.add(item)
        await self.session.flush()
        return item

    async def approve_price_book(self, price_book_id: UUID, *, actor_id: UUID) -> PriceBook:
        pb = await self.session.get(PriceBook, price_book_id)
        if pb is None:
            raise NotFoundError("Price book not found.")
        if pb.created_by == actor_id:
            raise ForbiddenError(
                "Separation of duties violation: creator cannot approve own price book."
            )
        pb.status = "approved"
        pb.approved_by = actor_id
        pb.approved_at = datetime.now(UTC)
        pb.version += 1
        await self.session.flush()
        return pb

    async def publish_price_book(self, price_book_id: UUID, *, actor_id: UUID) -> PriceBook:
        pb = await self.session.get(PriceBook, price_book_id)
        if pb is None:
            raise NotFoundError("Price book not found.")
        if pb.status != "approved":
            raise ConflictError("Price book must be approved before publishing.")

        items = (
            (
                await self.session.execute(
                    select(PriceBookItem).where(PriceBookItem.price_book_id == pb.id)
                )
            )
            .scalars()
            .all()
        )
        for it in items:
            it.status = "published"

        self.session.add(
            PriceBookVersion(
                price_book_id=pb.id,
                version_number=pb.current_version_number,
                status="published",
                snapshot_json={
                    "code": pb.code,
                    "currency": pb.currency,
                    "items": [
                        {
                            "offering_type": it.offering_type,
                            "offering_id": str(it.offering_id),
                            "unit_price": str(it.unit_price),
                            "setup_fee": str(it.setup_fee),
                            "min_quantity": it.min_quantity,
                            "max_quantity": it.max_quantity,
                        }
                        for it in items
                    ],
                },
                published_at=datetime.now(UTC),
                published_by=actor_id,
            )
        )
        pb.status = "published"
        pb.published_by = actor_id
        pb.published_at = datetime.now(UTC)
        pb.version += 1
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="catalogue.price_book_published",
            resource_type="price_book",
            resource_id=str(pb.id),
            actor_id=actor_id,
        )
        return pb

    async def create_new_price_book_version(
        self, price_book_id: UUID, *, actor_id: UUID
    ) -> PriceBook:
        pb = await self.session.get(PriceBook, price_book_id)
        if pb is None:
            raise NotFoundError("Price book not found.")
        if pb.status != "published":
            raise ConflictError("Only published price books can branch a new version.")
        pb.current_version_number += 1
        pb.status = "draft"
        pb.version += 1
        await self.session.flush()
        return pb

    # ------------------------------------------------------------------
    # Discounts, Add-ons & Declarative Rules
    # ------------------------------------------------------------------
    async def create_discount(
        self, data: DiscountCreateRequest, *, actor_id: UUID
    ) -> CatalogueDiscount:
        if data.discount_type == "percentage" and data.value > Decimal("100"):
            raise AppError("INVALID_DISCOUNT", "Percentage discount cannot exceed 100%.")
        disc = CatalogueDiscount(
            company_id=data.company_id,
            code=data.code.strip().upper(),
            name=data.name.strip(),
            discount_type=data.discount_type,
            value=data.value,
            currency=data.currency.upper() if data.currency else None,
            min_quantity=data.min_quantity,
            effective_from=data.effective_from,
            effective_to=data.effective_to,
            is_promotional=data.is_promotional,
            requires_approval=data.requires_approval,
            status="draft" if data.requires_approval else "active",
            created_by=actor_id,
        )
        self.session.add(disc)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Discount code already exists for this company.") from exc
        return disc

    async def approve_discount(self, discount_id: UUID, *, actor_id: UUID) -> CatalogueDiscount:
        disc = await self.session.get(CatalogueDiscount, discount_id)
        if disc is None:
            raise NotFoundError("Discount not found.")
        if disc.created_by == actor_id:
            raise ForbiddenError("Separation of duties violation: creator cannot approve discount.")
        disc.status = "active"
        disc.approved_by = actor_id
        await self.session.flush()
        return disc

    async def create_addon(self, data: AddonCreateRequest, *, actor_id: UUID) -> CatalogueAddon:
        addon = CatalogueAddon(
            company_id=data.company_id,
            addon_code=data.addon_code.strip().upper(),
            name=data.name.strip(),
            addon_type=data.addon_type,
            description=data.description,
            currency=data.currency.strip().upper(),
            unit_price=data.unit_price,
            billing_interval=data.billing_interval,
            compatible_offering_types_json=data.compatible_offering_types_json,
            excluded_addon_ids_json=data.excluded_addon_ids_json,
            required_addon_ids_json=data.required_addon_ids_json,
        )
        self.session.add(addon)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Add-on code already exists for this company.") from exc
        return addon

    async def create_rule(self, data: RuleCreateRequest, *, actor_id: UUID) -> CatalogueRule:
        rule = CatalogueRule(
            company_id=data.company_id,
            rule_code=data.rule_code.strip().upper(),
            name=data.name.strip(),
            rule_kind=data.rule_kind,
            target_type=data.target_type,
            target_id=data.target_id,
            conditions_json=data.conditions_json,
            effect=data.effect,
            effective_from=data.effective_from,
            effective_to=data.effective_to,
        )
        self.session.add(rule)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Rule code already exists for this company.") from exc
        return rule

    async def evaluate_rules(self, data: RuleEvaluateRequest) -> dict[str, Any]:
        today = date.today()
        rules = (
            (
                await self.session.execute(
                    select(CatalogueRule).where(
                        CatalogueRule.company_id == data.company_id,
                        CatalogueRule.target_type == data.target_type,
                        CatalogueRule.target_id == data.target_id,
                        CatalogueRule.is_active.is_(True),
                    )
                )
            )
            .scalars()
            .all()
        )

        reasons: list[str] = []
        eligible = True
        for rule in rules:
            if rule.effective_from and today < rule.effective_from:
                continue
            if rule.effective_to and today > rule.effective_to:
                continue
            matched = _evaluate_declarative_conditions(rule.conditions_json, data.context)
            if rule.effect == "exclude" and matched:
                eligible = False
                reasons.append(f"Excluded by rule {rule.rule_code}")
            elif rule.effect == "require" and not matched:
                eligible = False
                reasons.append(f"Requirement not met for rule {rule.rule_code}")

        # Validate add-on compatibility exclusions if selected_addon_ids provided
        if data.selected_addon_ids:
            addons = (
                (
                    await self.session.execute(
                        select(CatalogueAddon).where(CatalogueAddon.id.in_(data.selected_addon_ids))
                    )
                )
                .scalars()
                .all()
            )
            selected_set = {str(a.id) for a in addons}
            for addon in addons:
                if (
                    addon.compatible_offering_types_json
                    and data.target_type not in addon.compatible_offering_types_json
                ):
                    eligible = False
                    reasons.append(
                        f"Add-on {addon.addon_code} incompatible with {data.target_type}"
                    )
                if set(addon.excluded_addon_ids_json) & selected_set:
                    eligible = False
                    reasons.append(
                        f"Add-on {addon.addon_code} conflicts with another selected add-on"
                    )
                missing_req = set(addon.required_addon_ids_json) - selected_set
                if missing_req:
                    eligible = False
                    reasons.append(f"Add-on {addon.addon_code} missing required add-on(s)")

        return {"eligible": eligible, "reasons": reasons}

    # ------------------------------------------------------------------
    # Client Catalogue Assignments & Commercial Overrides (RLS-Protected)
    # ------------------------------------------------------------------
    async def assign_client_catalogue(
        self, data: ClientCatalogueAssignRequest, *, actor_id: UUID
    ) -> ClientCatalogueAssignment:
        client = await self.session.get(Client, data.client_id)
        if client is None or client.company_id != data.company_id:
            raise NotFoundError("Client not found in company.")
        cat = await self.session.get(Catalogue, data.catalogue_id)
        if cat is None or cat.company_id != data.company_id:
            raise NotFoundError("Catalogue not found in company.")

        row = ClientCatalogueAssignment(
            company_id=data.company_id,
            client_id=data.client_id,
            tenant_id=data.tenant_id,
            catalogue_id=data.catalogue_id,
            price_book_id=data.price_book_id,
            effective_from=data.effective_from,
            effective_to=data.effective_to,
            assigned_by=actor_id,
        )
        self.session.add(row)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Client already assigned to this catalogue.") from exc
        await record_audit_event(
            self.session,
            action="catalogue.client_assigned",
            resource_type="client_catalogue_assignment",
            resource_id=str(row.id),
            actor_id=actor_id,
            metadata={"client_id": str(data.client_id), "catalogue_id": str(data.catalogue_id)},
        )
        return row

    async def create_client_override(
        self, data: ClientOverrideCreateRequest, *, actor_id: UUID
    ) -> ClientCommercialOverride:
        client = await self.session.get(Client, data.client_id)
        if client is None or client.company_id != data.company_id:
            raise NotFoundError("Client not found in company.")
        await ensure_offering_exists(
            self.session,
            company_id=data.company_id,
            offering_type=data.offering_type,
            offering_id=data.offering_id,
        )
        override = ClientCommercialOverride(
            company_id=data.company_id,
            client_id=data.client_id,
            tenant_id=data.tenant_id,
            offering_type=data.offering_type,
            offering_id=data.offering_id,
            is_available=data.is_available,
            negotiated_price=data.negotiated_price,
            currency=data.currency.strip().upper(),
            discount_percent=data.discount_percent,
            package_config_json=data.package_config_json,
            restrictions_json=data.restrictions_json,
            effective_from=data.effective_from,
            effective_to=data.effective_to,
            status="draft",
            created_by=actor_id,
        )
        self.session.add(override)
        await self.session.flush()
        return override

    async def approve_client_override(
        self, override_id: UUID, *, actor_id: UUID
    ) -> ClientCommercialOverride:
        ov = await self.session.get(ClientCommercialOverride, override_id)
        if ov is None:
            raise NotFoundError("Client commercial override not found.")
        if ov.created_by == actor_id:
            raise ForbiddenError(
                "Separation of duties violation: creator cannot approve own override."
            )
        ov.status = "active"
        ov.approved_by = actor_id
        await self.session.flush()
        return ov

    # ------------------------------------------------------------------
    # Price & Quote Resolution (Decimal + Strict FX Check)
    # ------------------------------------------------------------------
    async def _convert_currency_strict(
        self,
        *,
        company_id: UUID,
        amount: Decimal,
        from_currency: str,
        to_currency: str,
        as_of: date,
    ) -> Decimal:
        fc = from_currency.strip().upper()
        tc = to_currency.strip().upper()
        if fc == tc:
            return _quantize_money(amount, tc)
        rate_row = (
            await self.session.execute(
                select(CRMExchangeRate)
                .where(
                    CRMExchangeRate.company_id == company_id,
                    CRMExchangeRate.from_currency == fc,
                    CRMExchangeRate.to_currency == tc,
                    CRMExchangeRate.effective_from <= as_of,
                    or_(
                        CRMExchangeRate.effective_to.is_(None),
                        CRMExchangeRate.effective_to >= as_of,
                    ),
                )
                .order_by(CRMExchangeRate.rate_date.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if rate_row is None:
            raise AppError(
                "FX_RATE_MISSING",
                f"No FX rate configured for {fc}/{tc} as of {as_of}; silent conversion forbidden.",
                status_code=422,
            )
        return _quantize_money(amount * Decimal(rate_row.rate), tc)

    async def resolve_offering_quote(
        self,
        *,
        company_id: UUID,
        offering_type: str,
        offering_id: UUID,
        quantity: int = 1,
        target_currency: str | None = None,
        client_id: UUID | None = None,
        price_book_id: UUID | None = None,
        discount_code: str | None = None,
        as_of: date | None = None,
    ) -> OfferingQuoteResolution:
        eff_date = as_of or date.today()
        code, name, ver, tax_code, acct_code = await ensure_offering_exists(
            self.session,
            company_id=company_id,
            offering_type=offering_type,
            offering_id=offering_id,
        )

        unit_price = _DECIMAL_ZERO
        setup_fee = _DECIMAL_ZERO
        source_currency = "USD"
        price_source = "price_book"

        # 1. Check active client override first
        override: ClientCommercialOverride | None = None
        if client_id is not None:
            override = (
                await self.session.execute(
                    select(ClientCommercialOverride).where(
                        ClientCommercialOverride.company_id == company_id,
                        ClientCommercialOverride.client_id == client_id,
                        ClientCommercialOverride.offering_type == offering_type,
                        ClientCommercialOverride.offering_id == offering_id,
                        ClientCommercialOverride.status == "active",
                        or_(
                            ClientCommercialOverride.effective_from.is_(None),
                            ClientCommercialOverride.effective_from <= eff_date,
                        ),
                        or_(
                            ClientCommercialOverride.effective_to.is_(None),
                            ClientCommercialOverride.effective_to >= eff_date,
                        ),
                    )
                )
            ).scalar_one_or_none()
            if override is not None:
                if not override.is_available:
                    raise ForbiddenError("Offering is restricted for this client.")
                if override.negotiated_price is not None:
                    unit_price = Decimal(override.negotiated_price)
                    source_currency = override.currency
                    price_source = "client_override"

        # 2. If no negotiated price override, resolve via PriceBook
        if price_source != "client_override":
            resolved_pb_id = price_book_id
            if resolved_pb_id is None and client_id is not None:
                assign = (
                    await self.session.execute(
                        select(ClientCatalogueAssignment).where(
                            ClientCatalogueAssignment.client_id == client_id,
                            ClientCatalogueAssignment.is_active.is_(True),
                            ClientCatalogueAssignment.price_book_id.is_not(None),
                        )
                    )
                ).scalar_one_or_none()
                if assign is not None:
                    resolved_pb_id = assign.price_book_id

            pb_query = select(PriceBook).where(
                PriceBook.company_id == company_id, PriceBook.status == "published"
            )
            if resolved_pb_id is not None:
                pb_query = pb_query.where(PriceBook.id == resolved_pb_id)
            else:
                pb_query = pb_query.where(PriceBook.is_default.is_(True))

            pb = (await self.session.execute(pb_query.limit(1))).scalar_one_or_none()
            if pb is None:
                raise NotFoundError("No published price book found for resolution.")

            item = (
                await self.session.execute(
                    select(PriceBookItem).where(
                        PriceBookItem.price_book_id == pb.id,
                        PriceBookItem.offering_type == offering_type,
                        PriceBookItem.offering_id == offering_id,
                        PriceBookItem.min_quantity <= quantity,
                        or_(
                            PriceBookItem.max_quantity.is_(None),
                            PriceBookItem.max_quantity >= quantity,
                        ),
                        or_(
                            PriceBookItem.effective_from.is_(None),
                            PriceBookItem.effective_from <= eff_date,
                        ),
                        or_(
                            PriceBookItem.effective_to.is_(None),
                            PriceBookItem.effective_to >= eff_date,
                        ),
                    )
                )
            ).scalar_one_or_none()
            if item is None:
                raise NotFoundError("Offering has no matching price in the selected price book.")

            source_currency = item.currency
            if item.pricing_model_id is not None:
                pm = await self.session.get(PricingModel, item.pricing_model_id)
                if pm is not None:
                    subtotal, setup_fee = self.calculate_model_amount(pm, quantity)
                    unit_price = subtotal / Decimal(quantity)
                else:
                    unit_price = Decimal(item.unit_price)
                    setup_fee = Decimal(item.setup_fee)
            else:
                unit_price = Decimal(item.unit_price)
                setup_fee = Decimal(item.setup_fee)

        gross_total = (unit_price * Decimal(quantity)) + setup_fee
        discount_amount = _DECIMAL_ZERO

        if override is not None and override.discount_percent:
            discount_amount += gross_total * Decimal(override.discount_percent) / Decimal("100")

        if discount_code:
            disc = (
                await self.session.execute(
                    select(CatalogueDiscount).where(
                        CatalogueDiscount.company_id == company_id,
                        CatalogueDiscount.code == discount_code.strip().upper(),
                        CatalogueDiscount.status == "active",
                        CatalogueDiscount.min_quantity <= quantity,
                    )
                )
            ).scalar_one_or_none()
            if disc is None:
                raise NotFoundError("Active discount code not found or minimum quantity not met.")
            if disc.discount_type == "percentage":
                discount_amount += gross_total * Decimal(disc.value) / Decimal("100")
            else:
                if disc.currency and disc.currency != source_currency:
                    raise AppError(
                        "DISCOUNT_CURRENCY_MISMATCH",
                        "Fixed discount currency does not match offering currency.",
                    )
                discount_amount += Decimal(disc.value)

        net_total = max(_DECIMAL_ZERO, gross_total - discount_amount)
        out_currency = target_currency.strip().upper() if target_currency else source_currency

        if out_currency != source_currency:
            unit_price = await self._convert_currency_strict(
                company_id=company_id,
                amount=unit_price,
                from_currency=source_currency,
                to_currency=out_currency,
                as_of=eff_date,
            )
            setup_fee = await self._convert_currency_strict(
                company_id=company_id,
                amount=setup_fee,
                from_currency=source_currency,
                to_currency=out_currency,
                as_of=eff_date,
            )
            discount_amount = await self._convert_currency_strict(
                company_id=company_id,
                amount=discount_amount,
                from_currency=source_currency,
                to_currency=out_currency,
                as_of=eff_date,
            )
            net_total = await self._convert_currency_strict(
                company_id=company_id,
                amount=net_total,
                from_currency=source_currency,
                to_currency=out_currency,
                as_of=eff_date,
            )
        else:
            unit_price = _quantize_money(unit_price, out_currency)
            setup_fee = _quantize_money(setup_fee, out_currency)
            discount_amount = _quantize_money(discount_amount, out_currency)
            net_total = _quantize_money(net_total, out_currency)

        return OfferingQuoteResolution(
            offering_type=offering_type,
            offering_id=offering_id,
            offering_code=code,
            offering_name=name,
            version_number=ver,
            currency=out_currency,
            unit_price=unit_price,
            setup_fee=setup_fee,
            quantity=quantity,
            discount_amount=discount_amount,
            net_total=net_total,
            tax_classification_code=tax_code,
            accounting_code=acct_code,
            price_source=price_source,
        )

    # ------------------------------------------------------------------
    # Documents & Presigned S3 URLs
    # ------------------------------------------------------------------
    async def register_document(
        self, data: DocumentCreateRequest, *, actor_id: UUID
    ) -> tuple[CatalogueDocument, PresignedUpload | None]:
        storage_key = build_erp_storage_key(
            data.company_id, f"catalogue_{data.entity_type}", data.entity_id, data.file_name
        )
        doc = CatalogueDocument(
            company_id=data.company_id,
            entity_type=data.entity_type,
            entity_id=data.entity_id,
            document_type=data.document_type,
            title=data.title.strip(),
            file_name=data.file_name.strip(),
            storage_key=storage_key,
            mime_type=data.mime_type,
            file_size=data.file_size,
            version_number=data.version_number,
            uploaded_by=actor_id,
        )
        self.session.add(doc)
        await self.session.flush()

        presigned: PresignedUpload | None = None
        if self.settings is not None:
            client = S3PresignedStorageClient(self.settings)
            presigned = PresignedUpload(
                object_key=storage_key,
                upload_url=client._presign(
                    method="PUT", object_key=storage_key, expires_in_seconds=900
                ),
                expires_in_seconds=900,
            )
        return doc, presigned

    async def get_document_download_url(
        self, document_id: UUID, *, company_id: UUID
    ) -> PresignedDownload:
        doc = await self.session.get(CatalogueDocument, document_id)
        if doc is None or doc.company_id != company_id:
            raise NotFoundError("Catalogue document not found.")
        if self.settings is None:
            raise AppError("STORAGE_NOT_CONFIGURED", "Object storage settings missing.")
        client = S3PresignedStorageClient(self.settings)
        return await client.create_presigned_download_for_key(object_key=doc.storage_key)

    # ------------------------------------------------------------------
    # CSV Import (Dry-Run + Duplicate Detection) & Export
    # ------------------------------------------------------------------
    async def import_csv(self, data: CSVImportRequest, *, actor_id: UUID) -> CatalogueImportJob:
        cat = await self.session.get(Catalogue, data.catalogue_id)
        if cat is None or cat.company_id != data.company_id:
            raise NotFoundError("Catalogue not found in company.")

        reader = csv.DictReader(io.StringIO(data.csv_content))
        rows = list(reader)
        errors: list[dict[str, Any]] = []
        valid_count = 0
        seen_codes: set[str] = set()

        for idx, row in enumerate(rows, start=1):
            code = (row.get("sku") or row.get("service_code") or "").strip().upper()
            name = (row.get("name") or "").strip()
            if not code or not name:
                errors.append({"row": idx, "error": "Missing required code or name"})
                continue
            if code in seen_codes:
                errors.append({"row": idx, "error": f"Duplicate code in CSV: {code}"})
                continue
            seen_codes.add(code)

            if data.entity_type == "products":
                dup = (
                    await self.session.execute(
                        select(CatalogueProduct.id).where(
                            CatalogueProduct.company_id == data.company_id,
                            CatalogueProduct.sku == code,
                        )
                    )
                ).scalar_one_or_none()
                if dup is not None:
                    errors.append({"row": idx, "error": f"SKU already exists: {code}"})
                    continue
                if not data.dry_run:
                    self.session.add(
                        CatalogueProduct(
                            company_id=data.company_id,
                            catalogue_id=data.catalogue_id,
                            sku=code,
                            name=name,
                            product_type=(row.get("product_type") or "saas").strip(),
                            short_description=row.get("short_description"),
                            status="draft",
                            created_by=actor_id,
                        )
                    )
            else:
                dup = (
                    await self.session.execute(
                        select(CatalogueService.id).where(
                            CatalogueService.company_id == data.company_id,
                            CatalogueService.service_code == code,
                        )
                    )
                ).scalar_one_or_none()
                if dup is not None:
                    errors.append({"row": idx, "error": f"Service code already exists: {code}"})
                    continue
                if not data.dry_run:
                    self.session.add(
                        CatalogueService(
                            company_id=data.company_id,
                            catalogue_id=data.catalogue_id,
                            service_code=code,
                            name=name,
                            service_type=(row.get("service_type") or "implementation").strip(),
                            status="draft",
                            created_by=actor_id,
                        )
                    )
            valid_count += 1

        job = CatalogueImportJob(
            company_id=data.company_id,
            job_type="import",
            entity_type=data.entity_type,
            dry_run=data.dry_run,
            status="completed" if not errors or data.dry_run else "completed",
            total_rows=len(rows),
            valid_rows=valid_count,
            error_rows=len(errors),
            errors_json=errors,
            created_by=actor_id,
        )
        self.session.add(job)
        await self.session.flush()
        return job

    async def export_products_csv(self, *, company_id: UUID, include_internal_cost: bool) -> str:
        prods = (
            (
                await self.session.execute(
                    select(CatalogueProduct).where(
                        CatalogueProduct.company_id == company_id,
                        CatalogueProduct.deleted_at.is_(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        buf = io.StringIO()
        headers = ["sku", "name", "product_type", "status", "tax_classification_code"]
        if include_internal_cost:
            headers.extend(["internal_cost_amount", "internal_cost_currency"])
        writer = csv.writer(buf)
        writer.writerow(headers)
        for p in prods:
            row = [p.sku, p.name, p.product_type, p.status, p.tax_classification_code or ""]
            if include_internal_cost:
                row.extend(
                    [
                        str(p.internal_cost_amount) if p.internal_cost_amount is not None else "",
                        p.internal_cost_currency or "",
                    ]
                )
            writer.writerow(row)
        return buf.getvalue()

    # ------------------------------------------------------------------
    # Analytics & Completeness Reporting (Zero Fabricated Sales Data)
    # ------------------------------------------------------------------
    async def get_analytics_summary(self, *, company_id: UUID) -> dict[str, Any]:
        prod_status_rows = (
            await self.session.execute(
                select(CatalogueProduct.status, func.count())
                .where(
                    CatalogueProduct.company_id == company_id,
                    CatalogueProduct.deleted_at.is_(None),
                )
                .group_by(CatalogueProduct.status)
            )
        ).all()
        serv_status_rows = (
            await self.session.execute(
                select(CatalogueService.status, func.count())
                .where(
                    CatalogueService.company_id == company_id,
                    CatalogueService.deleted_at.is_(None),
                )
                .group_by(CatalogueService.status)
            )
        ).all()
        pkg_count = (
            await self.session.execute(
                select(func.count())
                .select_from(CataloguePackage)
                .where(
                    CataloguePackage.company_id == company_id,
                    CataloguePackage.deleted_at.is_(None),
                )
            )
        ).scalar_one()
        pb_currency_rows = (
            await self.session.execute(
                select(PriceBook.currency, func.count())
                .where(PriceBook.company_id == company_id)
                .group_by(PriceBook.currency)
            )
        ).all()
        pending_approvals = (
            await self.session.execute(
                select(func.count())
                .select_from(CatalogueApprovalRecord)
                .where(
                    CatalogueApprovalRecord.company_id == company_id,
                    CatalogueApprovalRecord.status == "pending",
                )
            )
        ).scalar_one()

        return {
            "products_by_status": {k: int(v) for k, v in prod_status_rows},
            "services_by_status": {k: int(v) for k, v in serv_status_rows},
            "total_packages": int(pkg_count),
            "price_books_by_currency": {k: int(v) for k, v in pb_currency_rows},
            "pending_approvals_count": int(pending_approvals),
        }
