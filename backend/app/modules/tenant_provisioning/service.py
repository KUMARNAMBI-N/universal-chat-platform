"""Module 6 Client Onboarding & Tenant Provisioning Orchestration Service."""

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError
from app.core.tenant_context import apply_tenant_rls_context
from app.modules.audit.service import record_audit_event
from app.modules.clients.models import Client
from app.modules.identity.models import SecurityPolicy, UserSession
from app.modules.identity.seeder import seed_default_tenant_roles
from app.modules.module_registry.models import ModuleDefinition, TenantModule
from app.modules.tenant_provisioning.models import (
    TenantConfigurationVersion,
    TenantDeletionRequest,
    TenantEntitlement,
    TenantLifecycleHistory,
    TenantProvisioningRequest,
    TenantProvisioningStep,
    TenantResourceAllocation,
)
from app.modules.tenant_provisioning.ports import (
    BillingEntitlementPort,
    ControlledTestDNSProvider,
    ControlledTestSSLProvider,
    DefaultBillingEntitlementAdapter,
    DNSVerificationProviderProtocol,
    SSLCertificateProviderProtocol,
)
from app.modules.tenant_provisioning.schemas import (
    ProvisioningRequestCreate,
    TenantDeletionCreateRequest,
    TenantDomainRegisterRequest,
    TenantEntitlementUpdateRequest,
    TenantLifecycleTransitionRequest,
    TenantQuotaUpdateRequest,
)
from app.modules.tenants.models import Tenant, TenantDomain

_STEP_PLAN: tuple[tuple[int, str, str | None], ...] = (
    (1, "create_tenant", None),
    (2, "init_config", "create_tenant"),
    (3, "init_roles", "create_tenant"),
    (4, "init_modules", "init_roles"),
    (5, "init_domain", "create_tenant"),
    (6, "init_storage", "init_config"),
    (7, "init_security_policy", "init_roles"),
    (8, "complete_checks", "init_security_policy"),
)

_ALLOWED_TENANT_TRANSITIONS: dict[str, set[str]] = {
    "provisioning": {"active", "suspended", "deactivated"},
    "provisioned": {"active", "suspended", "deactivated"},
    "active": {"suspended", "deactivation_pending", "deletion_pending"},
    "suspended": {"active", "deactivation_pending", "deletion_pending"},
    "deactivation_pending": {"deactivated", "active"},
    "deactivated": {"active", "deletion_pending"},
    "deletion_pending": {"deleted", "active"},
    "deleted": set(),
}


class TenantProvisioningService:
    """Orchestrates Module 5 -> Module 6 tenant provisioning, lifecycle, domains & deletion."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_provisioning_request(
        self, data: ProvisioningRequestCreate, *, actor_id: UUID
    ) -> TenantProvisioningRequest:
        existing_idem = (
            await self.session.execute(
                select(TenantProvisioningRequest).where(
                    TenantProvisioningRequest.idempotency_key == data.idempotency_key
                )
            )
        ).scalar_one_or_none()
        if existing_idem is not None:
            return existing_idem

        client = (
            await self.session.execute(
                select(Client).where(
                    Client.id == data.erp_client_id,
                    Client.company_id == data.company_id,
                    Client.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if client is None:
            raise NotFoundError("Approved Module 5 client not found in company.")
        if client.status in ("suspended", "closed", "archived"):
            raise ConflictError("Closed, suspended, or archived clients cannot be provisioned.")

        if not data.allow_multiple_tenants:
            existing_tenant = (
                await self.session.execute(
                    select(Tenant).where(
                        Tenant.erp_client_id == client.id,
                        Tenant.deleted_at.is_(None),
                    )
                )
            ).scalar_one_or_none()
            if existing_tenant is not None:
                raise ConflictError(
                    "Client already has a provisioned tenant and multi-tenant is disabled."
                )

        req = TenantProvisioningRequest(
            company_id=data.company_id,
            erp_client_id=client.id,
            request_number=f"PRV-{uuid4().hex[:8].upper()}",
            idempotency_key=data.idempotency_key,
            requested_slug=data.requested_slug,
            tenant_name=data.tenant_name,
            tenant_type=data.tenant_type,
            package_code=data.package_code,
            subscription_ref=data.subscription_ref,
            region=data.region,
            timezone=data.timezone,
            language=data.language,
            base_currency=data.base_currency.upper(),
            initial_admin_email=str(data.initial_admin_email) if data.initial_admin_email else None,
            allow_multiple_tenants=data.allow_multiple_tenants,
            status="requested",
            provisioning_manager_id=actor_id,
        )
        self.session.add(req)
        await self.session.flush()

        for order, code, dep in _STEP_PLAN:
            self.session.add(
                TenantProvisioningStep(
                    request_id=req.id,
                    step_order=order,
                    step_code=code,
                    depends_on_step=dep,
                    status="pending",
                    idempotency_key=f"{req.id}:{code}",
                )
            )
        self.session.add(
            TenantLifecycleHistory(
                request_id=req.id,
                from_state=None,
                to_state="requested",
                reason="Provisioning request created",
                actor_id=actor_id,
            )
        )
        await record_audit_event(
            self.session,
            action="provisioning.request.created",
            resource_type="tenant_provisioning_request",
            resource_id=str(req.id),
            actor_id=actor_id,
        )
        return req

    async def approve_request(
        self, request_id: UUID, *, actor_id: UUID
    ) -> TenantProvisioningRequest:
        req = await self.session.get(TenantProvisioningRequest, request_id)
        if req is None:
            raise NotFoundError("Provisioning request not found.")
        if req.status not in ("requested", "pending_approval"):
            raise ConflictError(f"Cannot approve request in status '{req.status}'.")
        prev = req.status
        req.status = "approved"
        req.approved_by = actor_id
        req.approved_at = datetime.now(UTC)
        self.session.add(
            TenantLifecycleHistory(
                request_id=req.id,
                from_state=prev,
                to_state="approved",
                reason="Provisioning approved",
                actor_id=actor_id,
            )
        )
        return req

    async def execute_provisioning(
        self,
        request_id: UUID,
        *,
        actor_id: UUID,
        simulate_fail_step: str | None = None,
        billing_port: BillingEntitlementPort | None = None,
    ) -> TenantProvisioningRequest:
        req = (
            await self.session.execute(
                select(TenantProvisioningRequest)
                .where(TenantProvisioningRequest.id == request_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if req is None:
            raise NotFoundError("Provisioning request not found.")
        if req.status in ("provisioned", "active"):
            return req
        if req.status not in ("approved", "failed", "provisioning"):
            raise ConflictError(
                f"Provisioning request must be approved or failed to execute (got '{req.status}')."
            )

        entitlement_dto = await (
            billing_port or DefaultBillingEntitlementAdapter()
        ).verify_package_entitlements(
            package_code=req.package_code, subscription_ref=req.subscription_ref
        )
        if not entitlement_dto.verified:
            req.status = "failed"
            req.failure_reason = f"Unverified package entitlement '{req.package_code}'."
            return req

        req.status = "provisioning"
        if req.started_at is None:
            req.started_at = datetime.now(UTC)

        steps = list(
            (
                await self.session.execute(
                    select(TenantProvisioningStep)
                    .where(TenantProvisioningStep.request_id == req.id)
                    .order_by(TenantProvisioningStep.step_order.asc())
                )
            )
            .scalars()
            .all()
        )
        if not steps:
            for order, code, dep in _STEP_PLAN:
                st = TenantProvisioningStep(
                    request_id=req.id,
                    step_order=order,
                    step_code=code,
                    depends_on_step=dep,
                    status="pending",
                    idempotency_key=f"{req.id}:{code}",
                )
                self.session.add(st)
                steps.append(st)
            await self.session.flush()

        for step in steps:
            if step.status == "completed":
                continue
            step.attempt_count += 1
            step.started_at = datetime.now(UTC)
            if simulate_fail_step and step.step_code == simulate_fail_step:
                step.status = "failed"
                step.error_message = f"Simulated failure at step '{step.step_code}'."
                req.status = "failed"
                req.retry_count += 1
                req.failure_reason = step.error_message
                self.session.add(
                    TenantLifecycleHistory(
                        tenant_id=req.tenant_id,
                        request_id=req.id,
                        from_state="provisioning",
                        to_state="failed",
                        reason=step.error_message,
                        actor_id=actor_id,
                    )
                )
                return req

            if step.step_code == "create_tenant":
                tenant = await self._step_create_tenant(req, actor_id=actor_id)
                req.tenant_id = tenant.id
                await apply_tenant_rls_context(self.session, tenant_id=tenant.id, scope="tenant")
                step.output_json = {"tenant_id": str(tenant.id), "slug": tenant.slug}
            elif step.step_code == "init_config":
                assert req.tenant_id is not None
                await apply_tenant_rls_context(
                    self.session, tenant_id=req.tenant_id, scope="tenant"
                )
                await self._step_init_config(req, entitlement_dto, actor_id=actor_id)
            elif step.step_code == "init_roles":
                assert req.tenant_id is not None
                await apply_tenant_rls_context(
                    self.session, tenant_id=req.tenant_id, scope="tenant"
                )
                await seed_default_tenant_roles(self.session, req.tenant_id)
            elif step.step_code == "init_modules":
                assert req.tenant_id is not None
                await apply_tenant_rls_context(
                    self.session, tenant_id=req.tenant_id, scope="tenant"
                )
                await self._step_init_modules(req.tenant_id, entitlement_dto.entitled_modules)
            elif step.step_code == "init_domain":
                assert req.tenant_id is not None
                await apply_tenant_rls_context(
                    self.session, tenant_id=req.tenant_id, scope="tenant"
                )
                await self._step_init_domain(req.tenant_id, req.requested_slug)
            elif step.step_code == "init_storage":
                assert req.tenant_id is not None
                step.output_json = {"prefix": f"tenants/{req.tenant_id}/"}
            elif step.step_code == "init_security_policy":
                assert req.tenant_id is not None
                await apply_tenant_rls_context(
                    self.session, tenant_id=req.tenant_id, scope="tenant"
                )
                await self._step_init_security_policy(req.tenant_id)
            elif step.step_code == "complete_checks":
                assert req.tenant_id is not None
                await apply_tenant_rls_context(self.session, tenant_id=None, scope="internal")
                t = await self.session.get(Tenant, req.tenant_id)
                if t is not None:
                    t.status = "active"
                    t.provisioning_state = "active"

            await self.session.flush()
            step.status = "completed"
            step.error_message = None
            step.completed_at = datetime.now(UTC)

        req.status = "active"
        req.failure_reason = None
        req.completed_at = datetime.now(UTC)
        self.session.add(
            TenantLifecycleHistory(
                tenant_id=req.tenant_id,
                request_id=req.id,
                from_state="provisioning",
                to_state="active",
                reason="Tenant provisioning completed",
                actor_id=actor_id,
            )
        )
        await record_audit_event(
            self.session,
            action="provisioning.request.completed",
            resource_type="tenant",
            resource_id=str(req.tenant_id),
            actor_id=actor_id,
            metadata={"request_number": req.request_number},
        )
        return req

    async def _step_create_tenant(
        self, req: TenantProvisioningRequest, *, actor_id: UUID
    ) -> Tenant:
        if req.tenant_id is not None:
            existing = await self.session.get(Tenant, req.tenant_id)
            if existing is not None:
                return existing
        by_slug = (
            await self.session.execute(select(Tenant).where(Tenant.slug == req.requested_slug))
        ).scalar_one_or_none()
        if by_slug is not None:
            return by_slug
        tenant = Tenant(
            slug=req.requested_slug,
            tenant_number=f"TNT-{uuid4().hex[:8].upper()}",
            name=req.tenant_name,
            display_name=req.tenant_name,
            tenant_type=req.tenant_type,
            status="provisioning",
            provisioning_state="provisioning",
            plan_tier=req.package_code,
            erp_client_id=req.erp_client_id,
            region=req.region,
            timezone=req.timezone,
            language=req.language,
            base_currency=req.base_currency,
            created_by=actor_id,
        )
        self.session.add(tenant)
        await self.session.flush()
        return tenant

    async def _step_init_config(
        self, req: TenantProvisioningRequest, ent: Any, *, actor_id: UUID
    ) -> None:
        assert req.tenant_id is not None
        existing_cfg = (
            await self.session.execute(
                select(TenantConfigurationVersion).where(
                    TenantConfigurationVersion.tenant_id == req.tenant_id,
                    TenantConfigurationVersion.version_number == 1,
                )
            )
        ).scalar_one_or_none()
        if existing_cfg is None:
            self.session.add(
                TenantConfigurationVersion(
                    tenant_id=req.tenant_id,
                    version_number=1,
                    general_settings={"display_name": req.tenant_name},
                    regional_json={
                        "timezone": req.timezone,
                        "language": req.language,
                        "currency": req.base_currency,
                    },
                    created_by=actor_id,
                )
            )
        existing_ent = (
            await self.session.execute(
                select(TenantEntitlement).where(TenantEntitlement.tenant_id == req.tenant_id)
            )
        ).scalar_one_or_none()
        if existing_ent is None:
            self.session.add(
                TenantEntitlement(
                    tenant_id=req.tenant_id,
                    package_code=ent.package_code,
                    subscription_ref=ent.subscription_ref,
                    subscription_status=ent.status,
                    verified_by_billing=ent.verified,
                    entitled_modules_json=list(ent.entitled_modules),
                    limits_json=dict(ent.limits),
                )
            )
        existing_res = (
            await self.session.execute(
                select(TenantResourceAllocation).where(
                    TenantResourceAllocation.tenant_id == req.tenant_id
                )
            )
        ).scalar_one_or_none()
        if existing_res is None:
            self.session.add(
                TenantResourceAllocation(
                    tenant_id=req.tenant_id,
                    storage_quota_mb=ent.limits.get("max_storage_mb", 2048),
                    api_rate_limit_per_min=ent.limits.get("max_api_requests_per_min", 120),
                    background_job_limit=ent.limits.get("max_background_jobs", 20),
                    max_users=ent.limits.get("max_users", 10),
                )
            )

    async def _step_init_modules(self, tenant_id: UUID, entitled_codes: tuple[str, ...]) -> None:
        if not entitled_codes:
            return
        mods = (
            (
                await self.session.execute(
                    select(ModuleDefinition).where(ModuleDefinition.code.in_(entitled_codes))
                )
            )
            .scalars()
            .all()
        )
        for mod in mods:
            exists = (
                await self.session.execute(
                    select(TenantModule).where(
                        TenantModule.tenant_id == tenant_id,
                        TenantModule.module_id == mod.id,
                    )
                )
            ).scalar_one_or_none()
            if exists is None:
                self.session.add(
                    TenantModule(
                        tenant_id=tenant_id,
                        module_id=mod.id,
                        is_enabled=True,
                        enabled_at=datetime.now(UTC),
                    )
                )

    async def _step_init_domain(self, tenant_id: UUID, slug: str) -> None:
        sub = f"{slug}.ubp.local"
        exists = (
            await self.session.execute(select(TenantDomain).where(TenantDomain.domain == sub))
        ).scalar_one_or_none()
        if exists is None:
            self.session.add(
                TenantDomain(
                    tenant_id=tenant_id,
                    domain=sub,
                    domain_type="subdomain",
                    is_primary=True,
                    is_verified=True,
                    verified_at=datetime.now(UTC),
                    ssl_status="active",
                    ssl_provider="platform_wildcard",
                )
            )

    async def _step_init_security_policy(self, tenant_id: UUID) -> None:
        exists = (
            await self.session.execute(
                select(SecurityPolicy).where(SecurityPolicy.tenant_id == tenant_id)
            )
        ).scalar_one_or_none()
        if exists is None:
            self.session.add(
                SecurityPolicy(
                    tenant_id=tenant_id,
                    scope_type="tenant",
                    min_password_length=12,
                    require_uppercase=True,
                    require_lowercase=True,
                    require_digit=True,
                    require_special=True,
                )
            )

    async def rollback_failed_provisioning(
        self, request_id: UUID, *, reason: str, actor_id: UUID
    ) -> TenantProvisioningRequest:
        req = await self.session.get(TenantProvisioningRequest, request_id)
        if req is None:
            raise NotFoundError("Provisioning request not found.")
        if req.status not in ("failed", "provisioning"):
            raise ConflictError("Only failed or in-progress provisioning can be rolled back.")
        steps = (
            (
                await self.session.execute(
                    select(TenantProvisioningStep).where(
                        TenantProvisioningStep.request_id == req.id
                    )
                )
            )
            .scalars()
            .all()
        )
        for st in steps:
            if st.status in ("completed", "failed"):
                st.status = "compensated"
        if req.tenant_id is not None:
            t = await self.session.get(Tenant, req.tenant_id)
            if t is not None:
                t.status = "deactivated"
                t.provisioning_state = "rolled_back"
                t.deactivated_at = datetime.now(UTC)
        req.status = "rolled_back"
        req.failure_reason = reason
        self.session.add(
            TenantLifecycleHistory(
                tenant_id=req.tenant_id,
                request_id=req.id,
                from_state="failed",
                to_state="rolled_back",
                reason=reason,
                actor_id=actor_id,
            )
        )
        return req

    # --- Tenant Lifecycle, Suspension & Deletion ---

    async def transition_tenant_lifecycle(
        self, tenant_id: UUID, data: TenantLifecycleTransitionRequest, *, actor_id: UUID
    ) -> Tenant:
        tenant = await self.session.get(Tenant, tenant_id)
        if tenant is None or tenant.deleted_at is not None:
            raise NotFoundError("Tenant not found.")
        await apply_tenant_rls_context(self.session, tenant_id=tenant.id, scope="tenant")
        allowed = _ALLOWED_TENANT_TRANSITIONS.get(tenant.status, set())
        if data.target_status not in allowed:
            raise ConflictError(
                f"Invalid tenant transition from '{tenant.status}' to '{data.target_status}'."
            )
        prev = tenant.status
        tenant.status = data.target_status
        tenant.provisioning_state = data.target_status
        now = datetime.now(UTC)
        if data.target_status == "suspended":
            tenant.suspended_at = now
            await self._revoke_tenant_sessions(tenant.id, reason=data.reason)
        elif data.target_status == "deactivated":
            tenant.deactivated_at = now
            await self._revoke_tenant_sessions(tenant.id, reason=data.reason)
        self.session.add(
            TenantLifecycleHistory(
                tenant_id=tenant.id,
                from_state=prev,
                to_state=data.target_status,
                reason=data.reason,
                actor_id=actor_id,
            )
        )
        await record_audit_event(
            self.session,
            action="tenants.lifecycle.changed",
            resource_type="tenant",
            resource_id=str(tenant.id),
            actor_id=actor_id,
            metadata={"from": prev, "to": data.target_status},
        )
        return tenant

    async def _revoke_tenant_sessions(self, tenant_id: UUID, *, reason: str) -> None:
        sessions = (
            (
                await self.session.execute(
                    select(UserSession).where(
                        UserSession.tenant_id == tenant_id,
                        UserSession.revoked_at.is_(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        now = datetime.now(UTC)
        for sess in sessions:
            sess.revoked_at = now
            sess.revocation_reason = reason

    async def request_deletion(
        self, tenant_id: UUID, data: TenantDeletionCreateRequest, *, actor_id: UUID
    ) -> TenantDeletionRequest:
        tenant = await self.session.get(Tenant, tenant_id)
        if tenant is None or tenant.deleted_at is not None:
            raise NotFoundError("Tenant not found.")
        await apply_tenant_rls_context(self.session, tenant_id=tenant.id, scope="tenant")
        ret_date = date.today() + timedelta(days=data.retention_days)
        req = TenantDeletionRequest(
            tenant_id=tenant.id,
            requested_by=actor_id,
            status="legal_hold_blocked" if data.legal_hold else "requested",
            legal_hold=data.legal_hold,
            retention_until=ret_date,
            export_requested=data.export_requested,
            reason=data.reason,
        )
        self.session.add(req)
        await self.session.flush()
        return req

    async def approve_and_execute_deletion(
        self, deletion_id: UUID, *, actor_id: UUID, force_immediate: bool = False
    ) -> TenantDeletionRequest:
        req = await self.session.get(TenantDeletionRequest, deletion_id)
        if req is None:
            raise NotFoundError("Deletion request not found.")
        if req.legal_hold:
            raise ConflictError("Tenant deletion is blocked by active legal hold.")
        if req.retention_until > date.today() and not force_immediate:
            req.status = "scheduled"
            req.approved_by = actor_id
            req.scheduled_for = datetime.combine(req.retention_until, datetime.min.time(), UTC)
            return req

        tenant = await self.session.get(Tenant, req.tenant_id)
        if tenant is not None:
            tenant.status = "deleted"
            tenant.provisioning_state = "deleted"
            tenant.deleted_at = datetime.now(UTC)
            await self._revoke_tenant_sessions(tenant.id, reason="Tenant deleted")
        req.approved_by = actor_id
        req.status = "completed"
        req.completed_at = datetime.now(UTC)
        self.session.add(
            TenantLifecycleHistory(
                tenant_id=req.tenant_id,
                from_state="deletion_pending",
                to_state="deleted",
                reason=req.reason,
                actor_id=actor_id,
            )
        )
        return req

    # --- Domains (DNS + SSL), Entitlements & Quotas ---

    async def register_and_verify_domain(
        self,
        tenant_id: UUID,
        data: TenantDomainRegisterRequest,
        *,
        dns_provider: DNSVerificationProviderProtocol | None = None,
        ssl_provider: SSLCertificateProviderProtocol | None = None,
    ) -> TenantDomain:
        tenant = await self.session.get(Tenant, tenant_id)
        if tenant is None or tenant.deleted_at is not None:
            raise NotFoundError("Tenant not found.")
        await apply_tenant_rls_context(self.session, tenant_id=tenant.id, scope="tenant")
        token = f"ubp-verify-{uuid4().hex[:16]}"
        dom = TenantDomain(
            tenant_id=tenant.id,
            domain=data.domain.strip().lower(),
            domain_type=data.domain_type,
            is_primary=data.is_primary,
            is_verified=False,
            verification_token=token,
            verification_method=data.verification_method,
            ssl_status="pending",
        )
        self.session.add(dom)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Domain is already registered.") from exc

        dns_res = await (dns_provider or ControlledTestDNSProvider()).verify_domain_ownership(
            domain=dom.domain, verification_token=token, method=data.verification_method
        )
        if dns_res.verified:
            dom.is_verified = True
            dom.verified_at = datetime.now(UTC)
            ssl_res = await (ssl_provider or ControlledTestSSLProvider()).provision_certificate(
                domain=dom.domain
            )
            dom.ssl_status = ssl_res.ssl_status
            dom.ssl_provider = ssl_res.provider
            dom.ssl_expires_at = ssl_res.expires_at
        return dom

    async def update_entitlements(
        self, tenant_id: UUID, data: TenantEntitlementUpdateRequest, *, actor_id: UUID
    ) -> TenantEntitlement:
        ent_dto = await DefaultBillingEntitlementAdapter().verify_package_entitlements(
            package_code=data.package_code, subscription_ref=data.subscription_ref
        )
        if not ent_dto.verified:
            raise ConflictError("Cannot activate unverified package entitlement.")
        ent = (
            await self.session.execute(
                select(TenantEntitlement).where(TenantEntitlement.tenant_id == tenant_id)
            )
        ).scalar_one_or_none()
        if ent is None:
            ent = TenantEntitlement(tenant_id=tenant_id)
            self.session.add(ent)
        ent.package_code = ent_dto.package_code
        ent.subscription_ref = ent_dto.subscription_ref
        ent.subscription_status = "verified"
        ent.verified_by_billing = True
        ent.entitled_modules_json = (
            list(data.entitled_modules_json)
            if data.entitled_modules_json is not None
            else list(ent_dto.entitled_modules)
        )
        ent.limits_json = (
            dict(data.limits_json) if data.limits_json is not None else dict(ent_dto.limits)
        )
        await record_audit_event(
            self.session,
            action="tenants.entitlements.updated",
            resource_type="tenant",
            resource_id=str(tenant_id),
            actor_id=actor_id,
        )
        return ent

    async def update_quotas(
        self, tenant_id: UUID, data: TenantQuotaUpdateRequest
    ) -> TenantResourceAllocation:
        alloc = (
            await self.session.execute(
                select(TenantResourceAllocation).where(
                    TenantResourceAllocation.tenant_id == tenant_id
                )
            )
        ).scalar_one_or_none()
        if alloc is None:
            alloc = TenantResourceAllocation(tenant_id=tenant_id)
            self.session.add(alloc)
        alloc.storage_quota_mb = data.storage_quota_mb
        alloc.api_rate_limit_per_min = data.api_rate_limit_per_min
        alloc.background_job_limit = data.background_job_limit
        alloc.max_users = data.max_users
        await self.session.flush()
        return alloc

    async def get_monitoring_summary(self) -> dict[str, Any]:
        total_tenants = int(
            (await self.session.execute(select(func.count(Tenant.id)))).scalar_one()
        )
        active_tenants = int(
            (
                await self.session.execute(
                    select(func.count(Tenant.id)).where(Tenant.status == "active")
                )
            ).scalar_one()
        )
        failed_reqs = int(
            (
                await self.session.execute(
                    select(func.count(TenantProvisioningRequest.id)).where(
                        TenantProvisioningRequest.status == "failed"
                    )
                )
            ).scalar_one()
        )
        pending_reqs = int(
            (
                await self.session.execute(
                    select(func.count(TenantProvisioningRequest.id)).where(
                        TenantProvisioningRequest.status.in_(
                            ("requested", "approved", "provisioning")
                        )
                    )
                )
            ).scalar_one()
        )
        return {
            "total_tenants": total_tenants,
            "active_tenants": active_tenants,
            "failed_provisioning_requests": failed_reqs,
            "pending_provisioning_requests": pending_reqs,
        }
