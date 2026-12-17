"""CRM external provider protocols and inter-module integration boundaries (Modules 7/8/10/22)."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Protocol
from uuid import UUID, uuid4

# ==============================================================================
# External Infrastructure Provider Interfaces (Exchange Rates, Calendar Sync)
# ==============================================================================


@dataclass(frozen=True)
class ExchangeRateQuote:
    from_currency: str
    to_currency: str
    rate: Decimal
    rate_date: date
    source: str


class ExchangeRateProviderProtocol(Protocol):
    """Port for retrieving FX conversion rates from an external FX provider."""

    async def fetch_rate(
        self, *, from_currency: str, to_currency: str, as_of: date
    ) -> ExchangeRateQuote: ...


class ControlledTestExchangeRateProvider:
    """Deterministic in-process FX test provider for verifiable offline/CI FX testing."""

    _STATIC_USD_PER_UNIT: dict[str, Decimal] = {
        "USD": Decimal("1.000000"),
        "EUR": Decimal("1.100000"),
        "GBP": Decimal("1.250000"),
        "INR": Decimal("0.012000"),
        "JPY": Decimal("0.006700"),
        "CAD": Decimal("0.740000"),
    }

    async def fetch_rate(
        self, *, from_currency: str, to_currency: str, as_of: date
    ) -> ExchangeRateQuote:
        fc = from_currency.strip().upper()
        tc = to_currency.strip().upper()
        if fc == tc:
            return ExchangeRateQuote(fc, tc, Decimal("1.000000"), as_of, "identity")
        if fc not in self._STATIC_USD_PER_UNIT or tc not in self._STATIC_USD_PER_UNIT:
            raise LookupError(f"Unsupported currency pair {fc}/{tc} in test FX provider.")
        rate = (self._STATIC_USD_PER_UNIT[fc] / self._STATIC_USD_PER_UNIT[tc]).quantize(
            Decimal("0.000001")
        )
        return ExchangeRateQuote(fc, tc, rate, as_of, "controlled_test_fx")


@dataclass(frozen=True)
class ExternalCalendarEventPayload:
    title: str
    start_time: datetime
    end_time: datetime
    attendees: tuple[str, ...]
    meeting_link: str | None = None
    description: str | None = None


@dataclass(frozen=True)
class ExternalCalendarEventResult:
    external_event_id: str
    meeting_link: str | None
    sync_cursor: str


class CalendarProviderProtocol(Protocol):
    """Port for bi-directional calendar synchronization (Google / M365 / Controlled Test)."""

    async def upsert_event(
        self,
        *,
        access_token: str,
        external_event_id: str | None,
        payload: ExternalCalendarEventPayload,
    ) -> ExternalCalendarEventResult: ...

    async def cancel_event(self, *, access_token: str, external_event_id: str) -> None: ...


class ControlledTestCalendarProvider:
    """Controlled test calendar adapter recording deterministic external IDs & sync cursors."""

    def __init__(self) -> None:
        self.events: dict[str, ExternalCalendarEventPayload] = {}
        self.cancelled: set[str] = set()

    async def upsert_event(
        self,
        *,
        access_token: str,
        external_event_id: str | None,
        payload: ExternalCalendarEventPayload,
    ) -> ExternalCalendarEventResult:
        if not access_token:
            raise PermissionError("Calendar OAuth access token missing.")
        eid = external_event_id or f"cal-evt-{uuid4().hex[:12]}"
        self.events[eid] = payload
        link = payload.meeting_link or f"https://meet.test.ubp.local/{eid}"
        cursor = f"cursor-{len(self.events)}-{int(payload.start_time.timestamp())}"
        return ExternalCalendarEventResult(
            external_event_id=eid, meeting_link=link, sync_cursor=cursor
        )

    async def cancel_event(self, *, access_token: str, external_event_id: str) -> None:
        if not access_token:
            raise PermissionError("Calendar OAuth access token missing.")
        self.cancelled.add(external_event_id)
        self.events.pop(external_event_id, None)


# ==============================================================================
# Versioned Integration Boundaries for Deferred Platform Modules (7, 8, 10, 22)
# ==============================================================================


class ServiceCataloguePort(Protocol):
    """Module 7 boundary: validate product/service references without duplicating catalogue."""

    async def get_catalogue_item(
        self, *, item_type: str, item_id: UUID
    ) -> dict[str, Any] | None: ...


class CommercialQuotesPort(Protocol):
    """Module 8 boundary: inspect linked quote/proposal/contract status cleanly."""

    async def fetch_document_status(
        self, *, doc_type: str, doc_id: UUID
    ) -> dict[str, Any] | None: ...


class FinanceCommissionPort(Protocol):
    """Module 10 boundary: hand off approved CRM commission payouts to Finance AP/GL."""

    async def build_commission_payout_batch(
        self,
        *,
        company_id: UUID,
        period_id: UUID,
        lines: list[dict[str, Any]],
    ) -> dict[str, Any]: ...


class WorkflowIntegrationPort(Protocol):
    """Module 22 boundary: emit CRM domain events to external Workflow Automation engine."""

    async def dispatch_crm_trigger(
        self, *, event_name: str, company_id: UUID, payload: dict[str, Any]
    ) -> str | None: ...


class DefaultFinanceCommissionAdapter:
    """Generates standardized Module 10 Finance payout batch payloads when finalized."""

    async def build_commission_payout_batch(
        self,
        *,
        company_id: UUID,
        period_id: UUID,
        lines: list[dict[str, Any]],
    ) -> dict[str, Any]:
        return {
            "interface_version": "finance.commission_payout.v1",
            "company_id": str(company_id),
            "commission_period_id": str(period_id),
            "line_count": len(lines),
            "lines": lines,
            "status": "ready_for_finance_posting",
        }
