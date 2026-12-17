"""Module 5 Client Management boundary ports for future Modules 6, 7, 8, 9, 10, 13 & 24."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Protocol
from uuid import UUID, uuid4


@dataclass(frozen=True)
class ProvisioningHandoffResult:
    handoff_reference: str
    tenant_id: UUID | None
    status: str


@dataclass(frozen=True)
class ClientProjectSummaryDTO:
    client_id: UUID
    active_projects: int
    completed_projects: int
    delayed_projects: int
    milestones_total: int
    milestones_completed: int
    source_available: bool = False
    projects: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True)
class ClientSupportSummaryDTO:
    client_id: UUID
    open_tickets: int
    resolved_tickets: int
    escalated_tickets: int
    sla_breached_count: int
    csat_average: Decimal | None
    source_available: bool = False


@dataclass(frozen=True)
class ClientFinancialSummaryDTO:
    client_id: UUID
    currency: str
    total_invoiced: Decimal
    paid_amount: Decimal
    outstanding_balance: Decimal
    overdue_amount: Decimal
    credit_status: str
    verified_by_finance: bool = False
    period_start: date | None = None
    period_end: date | None = None


class TenantProvisioningPort(Protocol):
    """Module 6 handoff boundary: hands off approved client onboarding to tenant provisioning."""

    async def handoff_client_onboarding(
        self,
        *,
        company_id: UUID,
        client_id: UUID,
        client_number: str,
        client_name: str,
        requested_by: UUID,
    ) -> ProvisioningHandoffResult: ...


class ServiceCataloguePort(Protocol):
    """Module 7 boundary: validates service/product/package references."""

    async def validate_catalogue_item(
        self, *, company_id: UUID, item_id: UUID, item_type: str
    ) -> bool: ...


class CommercialContractsPort(Protocol):
    """Module 8 boundary: links quotes, proposals, and contracts."""

    async def get_contract_status(self, *, contract_id: UUID) -> dict[str, Any] | None: ...


class ProjectDeliveryPort(Protocol):
    """Module 9 boundary: retrieves client project delivery summaries."""

    async def get_client_project_summary(self, *, client_id: UUID) -> ClientProjectSummaryDTO: ...


class FinanceLedgerPort(Protocol):
    """Module 10 boundary: retrieves verified financial summary for a client."""

    async def get_client_financial_summary(
        self,
        *,
        client_id: UUID,
        currency: str,
        period_start: date | None = None,
        period_end: date | None = None,
    ) -> ClientFinancialSummaryDTO: ...


class SupportTicketsPort(Protocol):
    """Module 13 boundary: retrieves client support ticket and SLA summaries."""

    async def get_client_support_summary(self, *, client_id: UUID) -> ClientSupportSummaryDTO: ...


class SurveyEnginePort(Protocol):
    """Module 24 boundary: references external survey definitions/responses."""

    async def register_feedback_reference(
        self, *, client_id: UUID, survey_id: UUID, response_id: UUID | None
    ) -> str: ...


class DefaultTenantProvisioningAdapter:
    """Controlled adapter recording Module 6 handoff readiness until Module 6 is active."""

    async def handoff_client_onboarding(
        self,
        *,
        company_id: UUID,
        client_id: UUID,
        client_number: str,
        client_name: str,
        requested_by: UUID,
    ) -> ProvisioningHandoffResult:
        _ = (company_id, client_name, requested_by)
        return ProvisioningHandoffResult(
            handoff_reference=f"M6-HANDOFF-{client_number}-{uuid4().hex[:6].upper()}",
            tenant_id=None,
            status="handed_off_pending_m6",
        )


class DefaultProjectDeliveryAdapter:
    """Controlled read adapter returning unpopulated boundary DTO until Module 9 is active."""

    async def get_client_project_summary(self, *, client_id: UUID) -> ClientProjectSummaryDTO:
        return ClientProjectSummaryDTO(
            client_id=client_id,
            active_projects=0,
            completed_projects=0,
            delayed_projects=0,
            milestones_total=0,
            milestones_completed=0,
            source_available=False,
            projects=(),
        )


class DefaultSupportTicketsAdapter:
    """Controlled read adapter returning unpopulated boundary DTO until Module 13 is active."""

    async def get_client_support_summary(self, *, client_id: UUID) -> ClientSupportSummaryDTO:
        return ClientSupportSummaryDTO(
            client_id=client_id,
            open_tickets=0,
            resolved_tickets=0,
            escalated_tickets=0,
            sla_breached_count=0,
            csat_average=None,
            source_available=False,
        )


class DefaultFinanceLedgerAdapter:
    """Controlled read adapter marking financial balances unverified until Module 10 is active."""

    async def get_client_financial_summary(
        self,
        *,
        client_id: UUID,
        currency: str,
        period_start: date | None = None,
        period_end: date | None = None,
    ) -> ClientFinancialSummaryDTO:
        return ClientFinancialSummaryDTO(
            client_id=client_id,
            currency=currency,
            total_invoiced=Decimal("0.00"),
            paid_amount=Decimal("0.00"),
            outstanding_balance=Decimal("0.00"),
            overdue_amount=Decimal("0.00"),
            credit_status="unverified_m10_pending",
            verified_by_finance=False,
            period_start=period_start,
            period_end=period_end,
        )
