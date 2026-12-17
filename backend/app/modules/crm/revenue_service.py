"""Module 4 CRM Revenue Services: FX, Deal Ops, Email/Calendar, Targets, Forecasts, Commissions."""

import csv
import io
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import and_, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.core.security import decrypt_secret, encrypt_secret
from app.infrastructure.storage import build_erp_storage_key
from app.modules.audit.service import record_audit_event
from app.modules.crm.models import (
    Activity,
    Contact,
    Lead,
    Opportunity,
    OpportunityStageHistory,
)
from app.modules.crm.models_growth import (
    CRMExchangeRate,
)
from app.modules.crm.models_revenue import (
    CalendarConnection,
    CalendarEventSync,
    CommissionCalculation,
    CommissionPeriod,
    CommissionPlan,
    CRMAutomationExecution,
    CRMAutomationRule,
    CRMEmailMessage,
    CRMEmailTemplate,
    CRMImportExportJob,
    CRMSuppressionEntry,
    ForecastSnapshot,
    OpportunityCommercialLink,
    OpportunityLineItem,
    OpportunitySplit,
    SalesSequence,
    SalesTarget,
    SequenceEnrollment,
    SequenceExecutionLog,
    SequenceStep,
)
from app.modules.crm.ports import (
    CalendarProviderProtocol,
    ControlledTestCalendarProvider,
    DefaultFinanceCommissionAdapter,
    ExchangeRateProviderProtocol,
    ExternalCalendarEventPayload,
)
from app.modules.crm.schemas_revenue import (
    AutomationRuleCreateRequest,
    BulkCSVImportRequest,
    CalendarConnectRequest,
    CalendarEventUpsertRequest,
    CommissionCalculateRequest,
    CommissionPeriodCreateRequest,
    CommissionPlanCreateRequest,
    CRMEmailTemplateCreateRequest,
    CRMSendEmailRequest,
    CRMSuppressionRequest,
    ExchangeRateCreateRequest,
    ForecastGenerateRequest,
    OpportunityCommercialLinkRequest,
    OpportunityLineItemCreateRequest,
    OpportunityMergeRequest,
    OpportunitySplitCreateRequest,
    SalesSequenceCreateRequest,
    SalesTargetCreateRequest,
    SequenceEnrollRequest,
)
from app.modules.hr.models import Employee
from app.modules.notifications.outbox_service import enqueue_notification_outbox

_CURRENCY_PRECISION: dict[str, str] = {
    "JPY": "1",
    "KRW": "1",
    "BHD": "0.001",
    "KWD": "0.001",
    "OMR": "0.001",
}


class CurrencyService:
    """Multi-currency FX management, ISO rounding & reproducible conversion."""

    def __init__(
        self,
        session: AsyncSession,
        fx_provider: ExchangeRateProviderProtocol | None = None,
    ) -> None:
        self.session = session
        self.fx_provider = fx_provider

    def round_currency(self, amount: Decimal, currency: str) -> Decimal:
        quant = Decimal(_CURRENCY_PRECISION.get(currency.strip().upper(), "0.01"))
        return amount.quantize(quant, rounding=ROUND_HALF_UP)

    async def set_rate(self, data: ExchangeRateCreateRequest, *, actor_id: UUID) -> CRMExchangeRate:
        fc = data.from_currency.strip().upper()
        tc = data.to_currency.strip().upper()
        if fc == tc:
            raise AppError("INVALID_CURRENCY_PAIR", "Source and target currency must differ.")
        if data.effective_to and data.effective_to < data.effective_from:
            raise AppError("INVALID_DATE_RANGE", "effective_to must be >= effective_from.")

        row = CRMExchangeRate(
            company_id=data.company_id,
            from_currency=fc,
            to_currency=tc,
            rate=data.rate,
            rate_date=data.rate_date,
            effective_from=data.effective_from,
            effective_to=data.effective_to,
            source=data.source.strip(),
            created_by=actor_id,
        )
        self.session.add(row)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("FX rate already exists for this currency pair and date.") from exc
        await record_audit_event(
            self.session,
            action="crm.fx.rate_created",
            resource_type="crm_exchange_rate",
            resource_id=str(row.id),
            actor_id=actor_id,
            metadata={"pair": f"{fc}/{tc}", "rate": str(row.rate)},
        )
        return row

    async def fetch_from_provider(
        self, company_id: UUID, *, from_currency: str, to_currency: str, as_of: date, actor_id: UUID
    ) -> CRMExchangeRate:
        if self.fx_provider is None:
            raise AppError("FX_PROVIDER_NOT_CONFIGURED", "No FX rate provider configured.")
        quote = await self.fx_provider.fetch_rate(
            from_currency=from_currency, to_currency=to_currency, as_of=as_of
        )
        return await self.set_rate(
            ExchangeRateCreateRequest(
                company_id=company_id,
                from_currency=quote.from_currency,
                to_currency=quote.to_currency,
                rate=quote.rate,
                rate_date=quote.rate_date,
                effective_from=quote.rate_date,
                source=quote.source,
            ),
            actor_id=actor_id,
        )

    async def convert_amount(
        self,
        *,
        company_id: UUID,
        amount: Decimal,
        from_currency: str,
        to_currency: str,
        as_of: date | None = None,
    ) -> tuple[Decimal, Decimal]:
        fc = from_currency.strip().upper()
        tc = to_currency.strip().upper()
        if fc == tc:
            return self.round_currency(amount, tc), Decimal("1.000000")

        ref_date = as_of or date.today()
        direct = (
            await self.session.execute(
                select(CRMExchangeRate)
                .where(
                    CRMExchangeRate.company_id == company_id,
                    CRMExchangeRate.from_currency == fc,
                    CRMExchangeRate.to_currency == tc,
                    CRMExchangeRate.effective_from <= ref_date,
                    (
                        CRMExchangeRate.effective_to.is_(None)
                        | (CRMExchangeRate.effective_to >= ref_date)
                    ),
                )
                .order_by(CRMExchangeRate.rate_date.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if direct is not None:
            return self.round_currency(amount * direct.rate, tc), direct.rate

        inverse = (
            await self.session.execute(
                select(CRMExchangeRate)
                .where(
                    CRMExchangeRate.company_id == company_id,
                    CRMExchangeRate.from_currency == tc,
                    CRMExchangeRate.to_currency == fc,
                    CRMExchangeRate.effective_from <= ref_date,
                    (
                        CRMExchangeRate.effective_to.is_(None)
                        | (CRMExchangeRate.effective_to >= ref_date)
                    ),
                )
                .order_by(CRMExchangeRate.rate_date.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if inverse is not None:
            inv_rate = (Decimal("1") / inverse.rate).quantize(
                Decimal("0.000001"), rounding=ROUND_HALF_UP
            )
            return self.round_currency(amount * inv_rate, tc), inv_rate

        raise AppError(
            "MISSING_EXCHANGE_RATE",
            f"No FX rate configured for {fc}->{tc} on {ref_date.isoformat()}.",
        )


class OpportunityDealService:
    """Line items (M7), Commercial links (M8), Splits, Cloning & Auditable Merge."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add_line_item(
        self, opportunity_id: UUID, data: OpportunityLineItemCreateRequest, *, actor_id: UUID
    ) -> OpportunityLineItem:
        opp = await self.session.get(Opportunity, opportunity_id)
        if opp is None:
            raise NotFoundError("Opportunity not found.")
        if opp.status in ("won", "lost"):
            raise ConflictError("Cannot modify line items on a closed opportunity.")

        subtotal = data.quantity * data.unit_price
        after_disc = subtotal * (Decimal("1") - data.discount_percent / Decimal("100"))
        line_total = (
            after_disc * (Decimal("1") + data.tax_rate_percent / Decimal("100"))
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        item = OpportunityLineItem(
            company_id=opp.company_id,
            opportunity_id=opp.id,
            item_type=data.item_type,
            external_item_id=data.external_item_id,
            item_code=data.item_code.strip().upper(),
            item_name=data.item_name.strip(),
            quantity=data.quantity,
            unit_price=data.unit_price,
            discount_percent=data.discount_percent,
            tax_rate_percent=data.tax_rate_percent,
            line_total=line_total,
            currency=data.currency.strip().upper(),
        )
        self.session.add(item)
        await self.session.flush()

        if data.sync_opportunity_amount:
            all_lines = (
                (
                    await self.session.execute(
                        select(OpportunityLineItem).where(
                            OpportunityLineItem.opportunity_id == opp.id
                        )
                    )
                )
                .scalars()
                .all()
            )
            fx = CurrencyService(self.session)
            total_in_opp = Decimal("0.00")
            for ln in all_lines:
                conv, _ = await fx.convert_amount(
                    company_id=opp.company_id,
                    amount=ln.line_total,
                    from_currency=ln.currency,
                    to_currency=opp.currency,
                )
                total_in_opp += conv
            opp.estimated_value = total_in_opp
            opp.version += 1
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="crm.opportunity.line_item_added",
            resource_type="crm_opportunity_line_item",
            resource_id=str(item.id),
            actor_id=actor_id,
            metadata={"opportunity_id": str(opp.id), "line_total": str(line_total)},
        )
        return item

    async def link_commercial_document(
        self, opportunity_id: UUID, data: OpportunityCommercialLinkRequest, *, actor_id: UUID
    ) -> OpportunityCommercialLink:
        opp = await self.session.get(Opportunity, opportunity_id)
        if opp is None:
            raise NotFoundError("Opportunity not found.")
        link = OpportunityCommercialLink(
            company_id=opp.company_id,
            opportunity_id=opp.id,
            doc_type=data.doc_type,
            external_doc_id=data.external_doc_id,
            doc_reference=data.doc_reference.strip(),
            version_number=data.version_number,
            commercial_status=data.commercial_status,
            approval_status=data.approval_status,
            commercial_value=data.commercial_value,
            currency=data.currency.strip().upper(),
        )
        self.session.add(link)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Commercial document already linked to this opportunity.") from exc
        await record_audit_event(
            self.session,
            action="crm.opportunity.commercial_linked",
            resource_type="crm_opportunity_commercial_link",
            resource_id=str(link.id),
            actor_id=actor_id,
            metadata={"doc_type": link.doc_type, "doc_ref": link.doc_reference},
        )
        return link

    async def add_split(
        self, opportunity_id: UUID, data: OpportunitySplitCreateRequest, *, actor_id: UUID
    ) -> OpportunitySplit:
        opp = (
            await self.session.execute(
                select(Opportunity).where(Opportunity.id == opportunity_id).with_for_update()
            )
        ).scalar_one_or_none()
        if opp is None:
            raise NotFoundError("Opportunity not found.")
        emp = await self.session.get(Employee, data.employee_id)
        if (
            emp is None
            or emp.company_id != opp.company_id
            or emp.employment_status
            in (
                "suspended",
                "terminated",
                "archived",
            )
        ):
            raise ConflictError("Split employee must be active in the opportunity company.")

        existing = (
            await self.session.execute(
                select(func.coalesce(func.sum(OpportunitySplit.split_percent), 0)).where(
                    OpportunitySplit.opportunity_id == opp.id,
                    OpportunitySplit.split_type == data.split_type,
                )
            )
        ).scalar_one()
        if Decimal(str(existing)) + data.split_percent > Decimal("100.00"):
            raise ConflictError(f"Total {data.split_type} splits cannot exceed 100%.")

        split = OpportunitySplit(
            company_id=opp.company_id,
            opportunity_id=opp.id,
            employee_id=emp.id,
            split_percent=data.split_percent,
            split_type=data.split_type,
        )
        self.session.add(split)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Split already exists for this employee on opportunity.") from exc
        await record_audit_event(
            self.session,
            action="crm.opportunity.split_added",
            resource_type="crm_opportunity_split",
            resource_id=str(split.id),
            actor_id=actor_id,
            metadata={"percent": str(data.split_percent)},
        )
        return split

    async def clone_opportunity(
        self, opportunity_id: UUID, *, new_number: str, actor_id: UUID
    ) -> Opportunity:
        src = await self.session.get(Opportunity, opportunity_id)
        if src is None:
            raise NotFoundError("Opportunity not found.")
        clone = Opportunity(
            company_id=src.company_id,
            opportunity_number=new_number.strip().upper(),
            title=f"{src.title} (Copy)",
            prospect_id=src.prospect_id,
            primary_contact_id=src.primary_contact_id,
            pipeline_id=src.pipeline_id,
            stage_id=src.stage_id,
            owner_employee_id=src.owner_employee_id,
            estimated_value=src.estimated_value,
            currency=src.currency,
            base_currency=src.base_currency,
            normalized_value=src.normalized_value,
            exchange_rate_used=src.exchange_rate_used,
            expected_close_date=src.expected_close_date,
            probability_percent=src.probability_percent,
            status="open",
            description=src.description,
            created_by=actor_id,
        )
        self.session.add(clone)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Opportunity number already exists for this company.") from exc
        self.session.add(
            OpportunityStageHistory(
                company_id=clone.company_id,
                opportunity_id=clone.id,
                to_pipeline_id=clone.pipeline_id,
                to_stage_id=clone.stage_id,
                to_probability=clone.probability_percent,
                reason=f"Cloned from {src.opportunity_number}",
                changed_by=actor_id,
            )
        )
        await self.session.flush()
        return clone

    async def merge_opportunities(
        self, data: OpportunityMergeRequest, *, actor_id: UUID
    ) -> Opportunity:
        if data.source_opportunity_id == data.target_opportunity_id:
            raise AppError("INVALID_MERGE", "Cannot merge an opportunity into itself.")
        src = await self.session.get(Opportunity, data.source_opportunity_id)
        tgt = await self.session.get(Opportunity, data.target_opportunity_id)
        if src is None or tgt is None or src.company_id != tgt.company_id:
            raise ConflictError("Both opportunities must belong to the same company.")
        if src.merged_into_opportunity_id is not None:
            raise ConflictError("Source opportunity has already been merged.")

        acts = (
            (await self.session.execute(select(Activity).where(Activity.opportunity_id == src.id)))
            .scalars()
            .all()
        )
        for act in acts:
            act.opportunity_id = tgt.id
        src.status = "lost"
        src.merged_into_opportunity_id = tgt.id
        src.win_loss_reason = f"Merged into {tgt.opportunity_number}: {data.reason}"
        src.closed_at = datetime.now(UTC)
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="crm.opportunity.merged",
            resource_type="opportunity",
            resource_id=str(tgt.id),
            actor_id=actor_id,
            metadata={"source_id": str(src.id), "reason": data.reason},
        )
        return tgt


class CRMCommunicationsService:
    """Outbound/inbound email via outbox + suppression & OAuth encrypted calendar sync."""

    def __init__(
        self,
        session: AsyncSession,
        settings: Settings | None = None,
        calendar_provider: CalendarProviderProtocol | None = None,
    ) -> None:
        self.session = session
        self.settings = settings
        self.calendar_provider = calendar_provider or ControlledTestCalendarProvider()

    async def create_email_template(
        self, data: CRMEmailTemplateCreateRequest, *, actor_id: UUID
    ) -> CRMEmailTemplate:
        tpl = CRMEmailTemplate(
            company_id=data.company_id,
            code=data.code.strip().lower(),
            name=data.name.strip(),
            subject_template=data.subject_template.strip(),
            body_html=data.body_html,
            body_text=data.body_text,
            is_active=True,
        )
        self.session.add(tpl)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Email template code already exists for this company.") from exc
        await record_audit_event(
            self.session,
            action="crm.email.template_created",
            resource_type="crm_email_template",
            resource_id=str(tpl.id),
            actor_id=actor_id,
            metadata={"code": tpl.code},
        )
        return tpl

    async def suppress_email(
        self, data: CRMSuppressionRequest, *, actor_id: UUID
    ) -> CRMSuppressionEntry:
        email_norm = str(data.email).strip().lower()
        existing = (
            await self.session.execute(
                select(CRMSuppressionEntry).where(
                    CRMSuppressionEntry.company_id == data.company_id,
                    CRMSuppressionEntry.email == email_norm,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            return existing
        entry = CRMSuppressionEntry(
            company_id=data.company_id,
            email=email_norm,
            reason=data.reason,
        )
        self.session.add(entry)
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="crm.email.suppressed",
            resource_type="crm_suppression_entry",
            resource_id=str(entry.id),
            actor_id=actor_id,
            metadata={"reason": data.reason},
        )
        return entry

    async def send_email(self, data: CRMSendEmailRequest, *, actor_id: UUID) -> CRMEmailMessage:
        to_norm = str(data.to_email).strip().lower()
        suppressed = (
            await self.session.execute(
                select(CRMSuppressionEntry).where(
                    CRMSuppressionEntry.company_id == data.company_id,
                    CRMSuppressionEntry.email == to_norm,
                )
            )
        ).scalar_one_or_none()
        if suppressed is not None:
            raise ConflictError(
                f"Recipient '{to_norm}' is suppressed ({suppressed.reason}) and cannot be emailed."
            )

        subject = data.subject or "Sales Follow-up"
        body_text = data.body_text or ""
        if data.template_code:
            tpl = (
                await self.session.execute(
                    select(CRMEmailTemplate).where(
                        CRMEmailTemplate.company_id == data.company_id,
                        CRMEmailTemplate.code == data.template_code.strip().lower(),
                        CRMEmailTemplate.is_active.is_(True),
                    )
                )
            ).scalar_one_or_none()
            if tpl is None:
                raise NotFoundError("Active CRM email template not found.")
            subject = tpl.subject_template.format(**data.variables)
            body_text = tpl.body_text.format(**data.variables)

        outbox_id: UUID | None = None
        if self.settings is not None:
            outbox = await enqueue_notification_outbox(
                self.session,
                settings=self.settings,
                channel="email",
                event_name="crm.email.outbound",
                template_code="email_verification",
                recipient=to_norm,
                variables={"full_name": to_norm, "action": subject},
                idempotency_key=f"crm-email-{uuid4().hex}",
            )
            outbox_id = outbox.id

        msg = CRMEmailMessage(
            company_id=data.company_id,
            direction="outbound",
            thread_id=data.thread_id or f"thr-{uuid4().hex[:12]}",
            message_id=f"<{uuid4().hex}@crm.ubp.local>",
            to_email=to_norm,
            from_email=str(data.from_email or "sales@ubp.local").strip().lower(),
            subject=subject[:300],
            body_preview=body_text[:450] if body_text else None,
            delivery_status="queued",
            outbox_event_id=outbox_id,
            prospect_id=data.prospect_id,
            contact_id=data.contact_id,
            lead_id=data.lead_id,
            opportunity_id=data.opportunity_id,
            sent_by=actor_id,
        )
        self.session.add(msg)
        await self.session.flush()
        return msg

    async def record_bounce(
        self, message_id: UUID, *, reason: str, actor_id: UUID
    ) -> CRMEmailMessage:
        msg = await self.session.get(CRMEmailMessage, message_id)
        if msg is None:
            raise NotFoundError("CRM email message not found.")
        msg.delivery_status = "bounced"
        msg.bounce_reason = reason[:300]
        await self.suppress_email(
            CRMSuppressionRequest(
                company_id=msg.company_id, email=msg.to_email, reason="hard_bounce"
            ),
            actor_id=actor_id,
        )
        await self.session.flush()
        return msg

    async def connect_calendar(
        self, data: CalendarConnectRequest, *, actor_id: UUID
    ) -> CalendarConnection:
        if self.settings is None:
            raise AppError("SETTINGS_REQUIRED", "Settings required for OAuth encryption.")
        emp = await self.session.get(Employee, data.employee_id)
        if emp is None or emp.company_id != data.company_id:
            raise NotFoundError("Employee not found in company.")

        enc_access = encrypt_secret(data.access_token, self.settings)
        enc_refresh = (
            encrypt_secret(data.refresh_token, self.settings) if data.refresh_token else None
        )
        conn = (
            await self.session.execute(
                select(CalendarConnection).where(
                    CalendarConnection.employee_id == emp.id,
                    CalendarConnection.provider == data.provider,
                )
            )
        ).scalar_one_or_none()
        if conn is not None:
            conn.encrypted_access_token = enc_access
            conn.encrypted_refresh_token = enc_refresh
            conn.status = "connected"
        else:
            conn = CalendarConnection(
                company_id=data.company_id,
                employee_id=emp.id,
                provider=data.provider,
                account_email=str(data.account_email).strip().lower(),
                encrypted_access_token=enc_access,
                encrypted_refresh_token=enc_refresh,
                status="connected",
            )
            self.session.add(conn)
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="crm.calendar.connected",
            resource_type="crm_calendar_connection",
            resource_id=str(conn.id),
            actor_id=actor_id,
            metadata={"provider": conn.provider},
        )
        return conn

    async def disconnect_calendar(
        self, connection_id: UUID, *, actor_id: UUID
    ) -> CalendarConnection:
        conn = await self.session.get(CalendarConnection, connection_id)
        if conn is None:
            raise NotFoundError("Calendar connection not found.")
        conn.encrypted_access_token = None
        conn.encrypted_refresh_token = None
        conn.status = "disconnected"
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="crm.calendar.disconnected",
            resource_type="crm_calendar_connection",
            resource_id=str(conn.id),
            actor_id=actor_id,
            metadata={"provider": conn.provider},
        )
        return conn

    async def sync_calendar_event(
        self, data: CalendarEventUpsertRequest, *, actor_id: UUID
    ) -> CalendarEventSync:
        if self.settings is None:
            raise AppError("SETTINGS_REQUIRED", "Settings required for OAuth decryption.")
        conn = await self.session.get(CalendarConnection, data.connection_id)
        if conn is None or conn.status != "connected" or not conn.encrypted_access_token:
            raise ConflictError("Calendar connection is disconnected.")
        if data.end_time <= data.start_time:
            raise AppError("INVALID_TIME_RANGE", "end_time must be after start_time.")

        # Detect overlapping calendar events on same connection
        conflict = (
            await self.session.execute(
                select(CalendarEventSync).where(
                    CalendarEventSync.connection_id == conn.id,
                    CalendarEventSync.sync_status == "synced",
                    and_(
                        CalendarEventSync.start_time < data.end_time,
                        CalendarEventSync.end_time > data.start_time,
                    ),
                )
            )
        ).scalar_one_or_none()
        if conflict is not None:
            raise ConflictError("Calendar slot conflicts with an existing synced event.")

        token = decrypt_secret(conn.encrypted_access_token, self.settings)
        ext = await self.calendar_provider.upsert_event(
            access_token=token,
            external_event_id=None,
            payload=ExternalCalendarEventPayload(
                title=data.title,
                start_time=data.start_time,
                end_time=data.end_time,
                attendees=tuple(str(a) for a in data.attendees),
                description=data.description,
            ),
        )
        evt = CalendarEventSync(
            company_id=conn.company_id,
            connection_id=conn.id,
            activity_id=data.activity_id,
            external_event_id=ext.external_event_id,
            title=data.title.strip(),
            start_time=data.start_time,
            end_time=data.end_time,
            meeting_link=ext.meeting_link,
            attendees=[str(a) for a in data.attendees],
            sync_status="synced",
        )
        conn.sync_cursor = ext.sync_cursor
        conn.last_synced_at = datetime.now(UTC)
        self.session.add(evt)
        await self.session.flush()
        return evt


class TargetForecastCommissionService:
    """Sales Quotas, Immutable Forecast Snapshots & Tiered Commission Calculations."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_target(self, data: SalesTargetCreateRequest, *, actor_id: UUID) -> SalesTarget:
        if data.period_end < data.period_start:
            raise AppError("INVALID_PERIOD", "period_end must be >= period_start.")
        tgt = SalesTarget(
            company_id=data.company_id,
            target_scope=data.target_scope,
            employee_id=data.employee_id,
            sales_team_id=data.sales_team_id,
            territory_id=data.territory_id,
            period_type=data.period_type,
            period_start=data.period_start,
            period_end=data.period_end,
            target_amount=data.target_amount,
            currency=data.currency.strip().upper(),
        )
        self.session.add(tgt)
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="crm.targets.created",
            resource_type="crm_sales_target",
            resource_id=str(tgt.id),
            actor_id=actor_id,
            metadata={"scope": tgt.target_scope, "amount": str(tgt.target_amount)},
        )
        return tgt

    async def generate_forecast_snapshot(
        self, data: ForecastGenerateRequest, *, actor_id: UUID
    ) -> ForecastSnapshot:
        fx = CurrencyService(self.session)
        rep_ccy = data.reporting_currency.strip().upper()
        opps = (
            (
                await self.session.execute(
                    select(Opportunity).where(Opportunity.company_id == data.company_id)
                )
            )
            .scalars()
            .all()
        )

        pipeline_amt = Decimal("0.00")
        best_case_amt = Decimal("0.00")
        commit_amt = Decimal("0.00")
        weighted_amt = Decimal("0.00")
        won_amt = Decimal("0.00")

        for opp in opps:
            in_window = opp.expected_close_date is None or (
                data.period_start <= opp.expected_close_date <= data.period_end
            )
            if not in_window:
                continue
            conv, _ = await fx.convert_amount(
                company_id=data.company_id,
                amount=Decimal(opp.estimated_value),
                from_currency=opp.currency,
                to_currency=rep_ccy,
                as_of=data.period_end,
            )
            if opp.status == "won":
                won_amt += conv
            elif opp.status == "open":
                pipeline_amt += conv
                weighted_amt += (conv * Decimal(opp.probability_percent) / Decimal(100)).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                if opp.forecast_category == "commit" or opp.probability_percent >= 70:
                    commit_amt += conv
                if (
                    opp.forecast_category in ("best_case", "commit")
                    or opp.probability_percent >= 50
                ):
                    best_case_amt += conv

        targets = (
            (
                await self.session.execute(
                    select(SalesTarget).where(
                        SalesTarget.company_id == data.company_id,
                        SalesTarget.period_start <= data.period_end,
                        SalesTarget.period_end >= data.period_start,
                    )
                )
            )
            .scalars()
            .all()
        )
        target_amt = Decimal("0.00")
        for t in targets:
            t_conv, _ = await fx.convert_amount(
                company_id=data.company_id,
                amount=Decimal(t.target_amount),
                from_currency=t.currency,
                to_currency=rep_ccy,
                as_of=data.period_end,
            )
            target_amt += t_conv

        snap = ForecastSnapshot(
            company_id=data.company_id,
            period_start=data.period_start,
            period_end=data.period_end,
            reporting_currency=rep_ccy,
            pipeline_amount=pipeline_amt,
            best_case_amount=best_case_amt,
            commit_amount=commit_amt,
            weighted_amount=weighted_amt,
            won_amount=won_amt,
            target_amount=target_amt,
            adjusted_commit_amount=data.adjusted_commit_amount,
            adjustment_reason=data.adjustment_reason,
            created_by=actor_id,
        )
        self.session.add(snap)
        await self.session.flush()
        return snap

    async def create_commission_plan(
        self, data: CommissionPlanCreateRequest, *, actor_id: UUID
    ) -> CommissionPlan:
        plan = CommissionPlan(
            company_id=data.company_id,
            code=data.code.strip().lower(),
            name=data.name.strip(),
            basis=data.basis,
            tiers_json=list(data.tiers_json),
            default_rate_percent=data.default_rate_percent,
            currency=data.currency.strip().upper(),
            is_active=True,
        )
        self.session.add(plan)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Commission plan code already exists for company.") from exc
        await record_audit_event(
            self.session,
            action="crm.commissions.plan_created",
            resource_type="crm_commission_plan",
            resource_id=str(plan.id),
            actor_id=actor_id,
            metadata={"code": plan.code},
        )
        return plan

    async def create_commission_period(
        self, data: CommissionPeriodCreateRequest, *, actor_id: UUID
    ) -> CommissionPeriod:
        period = CommissionPeriod(
            company_id=data.company_id,
            period_code=data.period_code.strip().upper(),
            start_date=data.start_date,
            end_date=data.end_date,
            reporting_currency=data.reporting_currency.strip().upper(),
            status="open",
        )
        self.session.add(period)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Commission period already exists for company.") from exc
        return period

    async def calculate_commissions(
        self, period_id: UUID, data: CommissionCalculateRequest, *, actor_id: UUID
    ) -> list[CommissionCalculation]:
        period = await self.session.get(CommissionPeriod, period_id)
        if period is None:
            raise NotFoundError("Commission period not found.")
        plan = await self.session.get(CommissionPlan, data.plan_id)
        if plan is None or plan.company_id != period.company_id:
            raise NotFoundError("Commission plan not found in company.")

        fx = CurrencyService(self.session)
        won_opps = (
            (
                await self.session.execute(
                    select(Opportunity).where(
                        Opportunity.company_id == period.company_id,
                        Opportunity.status == "won",
                        Opportunity.owner_employee_id.is_not(None),
                    )
                )
            )
            .scalars()
            .all()
        )

        results: list[CommissionCalculation] = []
        for opp in won_opps:
            if opp.closed_at:
                cd = opp.closed_at.date()
                if cd < period.start_date or cd > period.end_date:
                    continue
            conv, _ = await fx.convert_amount(
                company_id=period.company_id,
                amount=Decimal(opp.estimated_value),
                from_currency=opp.currency,
                to_currency=period.reporting_currency,
                as_of=period.end_date,
            )
            splits = (
                (
                    await self.session.execute(
                        select(OpportunitySplit).where(
                            OpportunitySplit.opportunity_id == opp.id,
                            OpportunitySplit.split_type == "revenue",
                        )
                    )
                )
                .scalars()
                .all()
            )
            allocations: list[tuple[UUID, Decimal]] = (
                [(s.employee_id, s.split_percent / Decimal("100")) for s in splits]
                if splits
                else [
                    (opp.owner_employee_id, Decimal("1.00")) for _ in [1] if opp.owner_employee_id
                ]
            )
            for emp_id, share in allocations:
                eligible = (conv * share).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                rate = plan.default_rate_percent
                for tier in sorted(plan.tiers_json, key=lambda t: float(t.get("min_amount", 0))):
                    if eligible >= Decimal(str(tier.get("min_amount", 0))):
                        rate = Decimal(str(tier.get("rate_percent", rate)))
                comm_amt = (eligible * rate / Decimal("100")).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                net_amt = comm_amt - data.clawback_amount
                calc = CommissionCalculation(
                    company_id=period.company_id,
                    period_id=period.id,
                    plan_id=plan.id,
                    employee_id=emp_id,
                    opportunity_id=opp.id,
                    eligible_revenue=eligible,
                    commission_rate_percent=rate,
                    commission_amount=comm_amt,
                    clawback_amount=data.clawback_amount,
                    net_commission=net_amt,
                    currency=period.reporting_currency,
                    status="preview",
                    payout_status="pending",
                )
                self.session.add(calc)
                results.append(calc)
        await self.session.flush()
        return results

    async def finalize_commission_period(
        self, period_id: UUID, *, actor_id: UUID
    ) -> dict[str, Any]:
        period = await self.session.get(CommissionPeriod, period_id)
        if period is None:
            raise NotFoundError("Commission period not found.")
        calcs = (
            (
                await self.session.execute(
                    select(CommissionCalculation).where(
                        CommissionCalculation.period_id == period.id
                    )
                )
            )
            .scalars()
            .all()
        )
        lines: list[dict[str, Any]] = []
        for c in calcs:
            c.status = "approved"
            c.payout_status = "ready_for_finance"
            c.approved_by = actor_id
            lines.append(
                {
                    "calculation_id": str(c.id),
                    "employee_id": str(c.employee_id),
                    "net_commission": str(c.net_commission),
                    "currency": c.currency,
                }
            )
        period.status = "finalized"
        await self.session.flush()
        return await DefaultFinanceCommissionAdapter().build_commission_payout_batch(
            company_id=period.company_id, period_id=period.id, lines=lines
        )


class SequenceAutomationDataService:
    """Sales Sequences, CRM Automation Rules, Bulk CSV Import/Export & Reporting."""

    def __init__(self, session: AsyncSession, settings: Settings | None = None) -> None:
        self.session = session
        self.settings = settings

    async def create_sequence(
        self, data: SalesSequenceCreateRequest, *, actor_id: UUID
    ) -> SalesSequence:
        seq = SalesSequence(
            company_id=data.company_id,
            code=data.code.strip().lower(),
            name=data.name.strip(),
            business_days_only=data.business_days_only,
            is_active=True,
        )
        self.session.add(seq)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Sequence code already exists for company.") from exc
        for st in data.steps:
            self.session.add(
                SequenceStep(
                    sequence_id=seq.id,
                    step_order=st.step_order,
                    step_type=st.step_type,
                    wait_days=st.wait_days,
                    template_id=st.template_id,
                    subject_or_title=st.subject_or_title,
                )
            )
        await self.session.flush()
        return seq

    async def enroll_in_sequence(
        self, sequence_id: UUID, data: SequenceEnrollRequest, *, actor_id: UUID
    ) -> SequenceEnrollment:
        seq = await self.session.get(SalesSequence, sequence_id)
        if seq is None or not seq.is_active:
            raise NotFoundError("Active sales sequence not found.")
        target_email: str | None = None
        if data.contact_id is not None:
            contact = await self.session.get(Contact, data.contact_id)
            if contact is None or contact.company_id != seq.company_id:
                raise NotFoundError("Contact not found in sequence company.")
            target_email = contact.email
        elif data.lead_id is not None:
            lead = await self.session.get(Lead, data.lead_id)
            if lead is None or lead.company_id != seq.company_id:
                raise NotFoundError("Lead not found in sequence company.")
            target_email = lead.contact_email
        else:
            raise AppError("TARGET_REQUIRED", "Either lead_id or contact_id is required.")

        if target_email:
            suppressed = (
                await self.session.execute(
                    select(CRMSuppressionEntry).where(
                        CRMSuppressionEntry.company_id == seq.company_id,
                        CRMSuppressionEntry.email == target_email.strip().lower(),
                    )
                )
            ).scalar_one_or_none()
            if suppressed is not None:
                raise ConflictError(
                    "Suppressed or opted-out contact/lead cannot enroll in sequences."
                )

        enr = SequenceEnrollment(
            company_id=seq.company_id,
            sequence_id=seq.id,
            lead_id=data.lead_id,
            contact_id=data.contact_id,
            current_step_order=1,
            status="active",
            next_run_at=datetime.now(UTC),
            enrolled_by=actor_id,
        )
        self.session.add(enr)
        await self.session.flush()
        return enr

    async def execute_due_sequence_steps(self) -> int:
        now = datetime.now(UTC)
        due = (
            (
                await self.session.execute(
                    select(SequenceEnrollment).where(
                        SequenceEnrollment.status == "active",
                        SequenceEnrollment.next_run_at.is_not(None),
                        SequenceEnrollment.next_run_at <= now,
                    )
                )
            )
            .scalars()
            .all()
        )
        executed = 0
        for enr in due:
            step = (
                await self.session.execute(
                    select(SequenceStep).where(
                        SequenceStep.sequence_id == enr.sequence_id,
                        SequenceStep.step_order == enr.current_step_order,
                    )
                )
            ).scalar_one_or_none()
            if step is None:
                enr.status = "completed"
                enr.next_run_at = None
                continue
            target_email: str | None = None
            if enr.contact_id:
                c = await self.session.get(Contact, enr.contact_id)
                target_email = c.email if c else None
            elif enr.lead_id:
                l_row = await self.session.get(Lead, enr.lead_id)
                target_email = l_row.contact_email if l_row else None

            if target_email:
                sup = (
                    await self.session.execute(
                        select(CRMSuppressionEntry).where(
                            CRMSuppressionEntry.company_id == enr.company_id,
                            CRMSuppressionEntry.email == target_email.lower(),
                        )
                    )
                ).scalar_one_or_none()
                if sup is not None:
                    enr.status = "unenrolled_suppressed"
                    enr.next_run_at = None
                    self.session.add(
                        SequenceExecutionLog(
                            enrollment_id=enr.id,
                            step_order=step.step_order,
                            step_type=step.step_type,
                            status="skipped_suppressed",
                            detail=f"Suppressed ({sup.reason})",
                        )
                    )
                    continue

            self.session.add(
                SequenceExecutionLog(
                    enrollment_id=enr.id,
                    step_order=step.step_order,
                    step_type=step.step_type,
                    status="executed",
                    detail=step.subject_or_title or step.step_type,
                )
            )
            nxt = (
                await self.session.execute(
                    select(SequenceStep)
                    .where(
                        SequenceStep.sequence_id == enr.sequence_id,
                        SequenceStep.step_order > step.step_order,
                    )
                    .order_by(SequenceStep.step_order.asc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if nxt is None:
                enr.status = "completed"
                enr.next_run_at = None
            else:
                enr.current_step_order = nxt.step_order
                enr.next_run_at = now + timedelta(days=max(0, nxt.wait_days))
            executed += 1
        await self.session.flush()
        return executed

    async def create_automation_rule(
        self, data: AutomationRuleCreateRequest, *, actor_id: UUID
    ) -> CRMAutomationRule:
        rule = CRMAutomationRule(
            company_id=data.company_id,
            code=data.code.strip().lower(),
            name=data.name.strip(),
            trigger_event=data.trigger_event.strip(),
            conditions_json=dict(data.conditions_json),
            action_type=data.action_type,
            action_config=dict(data.action_config),
            is_active=True,
        )
        self.session.add(rule)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Automation rule code already exists.") from exc
        return rule

    async def dispatch_automation_trigger(
        self,
        *,
        company_id: UUID,
        trigger_event: str,
        entity_id: UUID,
        idempotency_key: str,
    ) -> int:
        rules = (
            (
                await self.session.execute(
                    select(CRMAutomationRule).where(
                        CRMAutomationRule.company_id == company_id,
                        CRMAutomationRule.trigger_event == trigger_event,
                        CRMAutomationRule.is_active.is_(True),
                    )
                )
            )
            .scalars()
            .all()
        )
        ran = 0
        for r in rules:
            dup = (
                await self.session.execute(
                    select(CRMAutomationExecution).where(
                        CRMAutomationExecution.rule_id == r.id,
                        CRMAutomationExecution.idempotency_key == idempotency_key,
                    )
                )
            ).scalar_one_or_none()
            if dup is not None:
                continue
            self.session.add(
                CRMAutomationExecution(
                    company_id=company_id,
                    rule_id=r.id,
                    idempotency_key=idempotency_key,
                    status="executed",
                )
            )
            if r.action_type == "create_task":
                self.session.add(
                    Activity(
                        company_id=company_id,
                        activity_type="task",
                        subject=str(
                            r.action_config.get("subject", f"Automated follow-up ({r.code})")
                        ),
                        due_date=date.today()
                        + timedelta(days=int(r.action_config.get("due_days", 2))),
                        lead_id=entity_id if trigger_event.startswith("lead.") else None,
                        opportunity_id=entity_id
                        if trigger_event.startswith("opportunity.")
                        else None,
                        status="open",
                    )
                )
            ran += 1
        await self.session.flush()
        return ran

    async def run_bulk_csv_import(
        self, data: BulkCSVImportRequest, *, actor_id: UUID
    ) -> CRMImportExportJob:
        reader = csv.DictReader(io.StringIO(data.csv_content.strip()))
        rows = list(reader)
        errors: list[dict[str, Any]] = []
        processed = 0

        job = CRMImportExportJob(
            company_id=data.company_id,
            job_type="import",
            entity_type=data.entity_type,
            status="previewed" if data.preview_only else "completed",
            total_rows=len(rows),
            processed_rows=0,
            error_rows=0,
            created_by=actor_id,
        )
        self.session.add(job)
        await self.session.flush()

        for idx, raw in enumerate(rows, start=1):
            title = (raw.get("title") or "").strip()
            email = (raw.get("email") or "").strip().lower() or None
            if not title and data.entity_type == "leads":
                errors.append({"row": idx, "error": "Missing lead title"})
                continue
            if email and data.skip_duplicates:
                dup = (
                    await self.session.execute(
                        select(Lead).where(
                            Lead.company_id == data.company_id, Lead.contact_email == email
                        )
                    )
                ).scalar_one_or_none()
                if dup is not None:
                    errors.append({"row": idx, "error": f"Duplicate email '{email}' skipped"})
                    continue
            if not data.preview_only and data.entity_type == "leads":
                self.session.add(
                    Lead(
                        company_id=data.company_id,
                        lead_number=f"IMP-{uuid4().hex[:8].upper()}",
                        title=title,
                        contact_name=(raw.get("name") or "").strip() or None,
                        contact_email=email,
                        capture_channel="import",
                        created_by=actor_id,
                    )
                )
            processed += 1

        job.processed_rows = processed
        job.error_rows = len(errors)
        job.errors_json = errors
        await self.session.flush()
        return job

    async def export_leads_csv(
        self, *, company_id: UUID, include_sensitive: bool, actor_id: UUID
    ) -> dict[str, Any]:
        leads = (
            (
                await self.session.execute(
                    select(Lead)
                    .where(Lead.company_id == company_id)
                    .order_by(Lead.created_at.desc())
                )
            )
            .scalars()
            .all()
        )
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["lead_number", "title", "status", "email", "phone", "lead_score"])
        for ld in leads:
            writer.writerow(
                [
                    ld.lead_number,
                    ld.title,
                    ld.status,
                    ld.contact_email if include_sensitive else "[REDACTED]",
                    ld.contact_phone if include_sensitive else "[REDACTED]",
                    ld.lead_score,
                ]
            )
        job = CRMImportExportJob(
            company_id=company_id,
            job_type="export",
            entity_type="leads",
            status="completed",
            total_rows=len(leads),
            processed_rows=len(leads),
            error_rows=0,
            storage_key=build_erp_storage_key(company_id, "crm-exports", uuid4(), "leads.csv"),
            created_by=actor_id,
        )
        self.session.add(job)
        await self.session.flush()
        return {"job_id": str(job.id), "row_count": len(leads), "csv": buf.getvalue()}


class CRMReportingService:
    """Comprehensive CRM operational & permission-gated financial/revenue analytics."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_operational_analytics(self, company_id: UUID) -> dict[str, Any]:
        leads = (
            (await self.session.execute(select(Lead).where(Lead.company_id == company_id)))
            .scalars()
            .all()
        )
        total_leads = len(leads)
        converted = sum(1 for l_row in leads if l_row.status == "converted")
        conv_rate = round((converted / total_leads) * 100.0, 2) if total_leads else 0.0
        response_times = [
            (l_row.first_responded_at - l_row.created_at).total_seconds() / 3600.0
            for l_row in leads
            if l_row.first_responded_at is not None
        ]
        avg_response_hrs = (
            round(sum(response_times) / len(response_times), 2) if response_times else 0.0
        )

        opps = (
            (
                await self.session.execute(
                    select(Opportunity).where(Opportunity.company_id == company_id)
                )
            )
            .scalars()
            .all()
        )
        won = [o for o in opps if o.status == "won"]
        lost = [o for o in opps if o.status == "lost"]
        closed_total = len(won) + len(lost)
        win_rate = round((len(won) / closed_total) * 100.0, 2) if closed_total else 0.0
        loss_rate = round((len(lost) / closed_total) * 100.0, 2) if closed_total else 0.0

        cycle_days = [
            (o.closed_at - o.created_at).total_seconds() / 86400.0
            for o in won
            if o.closed_at is not None
        ]
        avg_cycle_days = round(sum(cycle_days) / len(cycle_days), 2) if cycle_days else 0.0

        stalled_cutoff = datetime.now(UTC) - timedelta(days=14)
        stalled_opps = sum(1 for o in opps if o.status == "open" and o.updated_at < stalled_cutoff)
        overdue_acts = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(Activity)
                    .where(
                        Activity.company_id == company_id,
                        Activity.status == "open",
                        Activity.due_date < date.today(),
                    )
                )
            ).scalar_one()
        )
        return {
            "total_leads": total_leads,
            "converted_leads": converted,
            "lead_conversion_rate_percent": conv_rate,
            "average_lead_response_hours": avg_response_hrs,
            "win_rate_percent": win_rate,
            "loss_rate_percent": loss_rate,
            "average_sales_cycle_days": avg_cycle_days,
            "stalled_opportunities": stalled_opps,
            "overdue_activities": overdue_acts,
        }

    async def get_financial_revenue_analytics(
        self, company_id: UUID, *, base_currency: str = "USD"
    ) -> dict[str, Any]:
        fx = CurrencyService(self.session)
        opps = (
            (
                await self.session.execute(
                    select(Opportunity).where(
                        Opportunity.company_id == company_id, Opportunity.status == "won"
                    )
                )
            )
            .scalars()
            .all()
        )

        by_emp: dict[str, Decimal] = {}
        total_won = Decimal("0.00")
        for o in opps:
            conv, _ = await fx.convert_amount(
                company_id=company_id,
                amount=Decimal(o.estimated_value),
                from_currency=o.currency,
                to_currency=base_currency,
                as_of=o.actual_close_date or date.today(),
            )
            total_won += conv
            key = str(o.owner_employee_id) if o.owner_employee_id else "unassigned"
            by_emp[key] = by_emp.get(key, Decimal("0.00")) + conv

        avg_deal = (
            (total_won / Decimal(len(opps))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if opps
            else Decimal("0.00")
        )
        comm_total = (
            await self.session.execute(
                select(func.coalesce(func.sum(CommissionCalculation.net_commission), 0)).where(
                    CommissionCalculation.company_id == company_id
                )
            )
        ).scalar_one()
        return {
            "base_currency": base_currency,
            "won_deals_count": len(opps),
            "total_won_revenue": str(total_won),
            "average_deal_size": str(avg_deal),
            "revenue_by_employee": {k: str(v) for k, v in by_emp.items()},
            "total_net_commissions": str(Decimal(str(comm_total)).quantize(Decimal("0.01"))),
        }
