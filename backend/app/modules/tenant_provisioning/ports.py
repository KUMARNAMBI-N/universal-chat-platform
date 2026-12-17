"""Module 6 Tenant Provisioning ports: DNS, SSL, Billing Entitlements & Module 5 Handoff."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.clients.ports import ProvisioningHandoffResult


@dataclass(frozen=True)
class DNSVerificationResult:
    domain: str
    verified: bool
    record_type: str
    record_name: str
    observed_value: str | None


@dataclass(frozen=True)
class SSLProvisionResult:
    domain: str
    ssl_status: str
    provider: str
    expires_at: datetime | None


@dataclass(frozen=True)
class BillingEntitlementDTO:
    subscription_ref: str
    package_code: str
    status: str
    entitled_modules: tuple[str, ...]
    limits: dict[str, int]
    verified: bool


class DNSVerificationProviderProtocol(Protocol):
    async def verify_domain_ownership(
        self, *, domain: str, verification_token: str, method: str = "dns_txt"
    ) -> DNSVerificationResult: ...


class SSLCertificateProviderProtocol(Protocol):
    async def provision_certificate(self, *, domain: str) -> SSLProvisionResult: ...


class BillingEntitlementPort(Protocol):
    async def verify_package_entitlements(
        self, *, package_code: str, subscription_ref: str | None
    ) -> BillingEntitlementDTO: ...


class ControlledTestDNSProvider:
    """Deterministic DNS verification adapter for local/CI without live DNS provider creds."""

    async def verify_domain_ownership(
        self, *, domain: str, verification_token: str, method: str = "dns_txt"
    ) -> DNSVerificationResult:
        # Domains ending in '.invalid' or '.unverified' fail verification deterministically
        ok = not (domain.endswith(".invalid") or domain.endswith(".unverified"))
        return DNSVerificationResult(
            domain=domain,
            verified=ok,
            record_type="TXT" if method == "dns_txt" else "CNAME",
            record_name=f"_ubp-verify.{domain}",
            observed_value=verification_token if ok else None,
        )


class ControlledTestSSLProvider:
    """Deterministic SSL certificate provisioning adapter for local/CI."""

    async def provision_certificate(self, *, domain: str) -> SSLProvisionResult:
        if domain.endswith(".invalid") or domain.endswith(".unverified"):
            return SSLProvisionResult(
                domain=domain,
                ssl_status="failed",
                provider="controlled_test",
                expires_at=None,
            )
        return SSLProvisionResult(
            domain=domain,
            ssl_status="active",
            provider="controlled_test",
            expires_at=datetime.now(UTC) + timedelta(days=90),
        )


class DefaultBillingEntitlementAdapter:
    """Controlled package entitlement resolver until full Module 10/Billing is active."""

    _PACKAGE_CATALOG: dict[str, tuple[tuple[str, ...], dict[str, int]]] = {
        "starter": (
            ("websites", "cms", "forms"),
            {
                "max_storage_mb": 2048,
                "max_api_requests_per_min": 120,
                "max_background_jobs": 20,
                "max_users": 10,
            },
        ),
        "growth": (
            ("websites", "cms", "ecommerce", "chatbots", "forms", "booking"),
            {
                "max_storage_mb": 10240,
                "max_api_requests_per_min": 600,
                "max_background_jobs": 100,
                "max_users": 50,
            },
        ),
        "enterprise": (
            (
                "websites",
                "cms",
                "ecommerce",
                "applications",
                "ai",
                "knowledge",
                "chatbots",
                "agents",
                "workflows",
                "integrations",
                "forms",
                "booking",
            ),
            {
                "max_storage_mb": 102400,
                "max_api_requests_per_min": 3000,
                "max_background_jobs": 500,
                "max_users": 500,
            },
        ),
    }

    async def verify_package_entitlements(
        self, *, package_code: str, subscription_ref: str | None
    ) -> BillingEntitlementDTO:
        pkg = package_code.lower()
        if pkg not in self._PACKAGE_CATALOG:
            return BillingEntitlementDTO(
                subscription_ref=subscription_ref or f"SUB-{uuid4().hex[:8].upper()}",
                package_code=pkg,
                status="unverified",
                entitled_modules=(),
                limits={},
                verified=False,
            )
        modules, limits = self._PACKAGE_CATALOG[pkg]
        return BillingEntitlementDTO(
            subscription_ref=subscription_ref or f"SUB-{pkg.upper()}-{uuid4().hex[:6].upper()}",
            package_code=pkg,
            status="verified",
            entitled_modules=modules,
            limits=dict(limits),
            verified=True,
        )


class Module6TenantProvisioningAdapter:
    """Implements Module 5 TenantProvisioningPort by creating a real Module 6 request."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def handoff_client_onboarding(
        self,
        *,
        company_id: UUID,
        client_id: UUID,
        client_number: str,
        client_name: str,
        requested_by: UUID,
    ) -> ProvisioningHandoffResult:
        from app.modules.tenant_provisioning.models import TenantProvisioningRequest

        existing = (
            await self.session.execute(
                select(TenantProvisioningRequest).where(
                    TenantProvisioningRequest.erp_client_id == client_id,
                    TenantProvisioningRequest.status.notin_(("failed", "rolled_back")),
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            return ProvisioningHandoffResult(
                handoff_reference=existing.request_number,
                tenant_id=existing.tenant_id,
                status=existing.status,
            )

        slug_base = "".join(ch if ch.isalnum() else "-" for ch in client_number.lower()).strip("-")
        req = TenantProvisioningRequest(
            company_id=company_id,
            erp_client_id=client_id,
            request_number=f"M6-HANDOFF-{client_number}-{uuid4().hex[:6].upper()}",
            idempotency_key=f"m5-handoff-{client_id}",
            requested_slug=f"{slug_base}-{uuid4().hex[:4]}",
            tenant_name=client_name,
            tenant_type="business",
            package_code="starter",
            status="requested",
            provisioning_manager_id=requested_by,
            payload_json={"source": "module5_onboarding_handoff"},
        )
        self.session.add(req)
        await self.session.flush()
        return ProvisioningHandoffResult(
            handoff_reference=req.request_number,
            tenant_id=req.tenant_id,
            status=req.status,
        )


def ensure_unused_any(_: Any) -> None:
    _ = _
