"""Module 6 Tenant Runtime Service: Versioned Config, Storage Isolation & Billing Webhooks."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from app.core.tenant_context import apply_tenant_rls_context
from app.infrastructure.storage import S3PresignedStorageClient, build_tenant_storage_key
from app.modules.audit.service import record_audit_event
from app.modules.tenant_provisioning.models import (
    TenantConfigurationVersion,
    TenantEntitlement,
    TenantLifecycleHistory,
    TenantResourceAllocation,
    TenantStorageObject,
)
from app.modules.tenant_provisioning.ports import DefaultBillingEntitlementAdapter
from app.modules.tenant_provisioning.schemas import (
    BillingSubscriptionWebhookRequest,
    TenantConfigurationUpsertRequest,
    TenantStorageUploadRequest,
)
from app.modules.tenants.models import Tenant


class TenantRuntimeService:
    """Tenant-scoped config versioning, isolated S3 storage & billing webhook handling."""

    def __init__(self, session: AsyncSession, settings: Settings | None = None) -> None:
        self.session = session
        self.settings = settings

    async def get_latest_configuration(self, tenant_id: UUID) -> TenantConfigurationVersion:
        cfg = (
            (
                await self.session.execute(
                    select(TenantConfigurationVersion)
                    .where(TenantConfigurationVersion.tenant_id == tenant_id)
                    .order_by(TenantConfigurationVersion.version_number.desc())
                    .limit(1)
                )
            )
            .scalars()
            .first()
        )
        if cfg is None:
            raise NotFoundError("Tenant configuration not initialized.")
        return cfg

    async def create_configuration_version(
        self,
        tenant_id: UUID,
        data: TenantConfigurationUpsertRequest,
        *,
        actor_id: UUID,
    ) -> TenantConfigurationVersion:
        max_ver = int(
            (
                await self.session.execute(
                    select(
                        func.coalesce(func.max(TenantConfigurationVersion.version_number), 0)
                    ).where(TenantConfigurationVersion.tenant_id == tenant_id)
                )
            ).scalar_one()
        )
        cfg = TenantConfigurationVersion(
            tenant_id=tenant_id,
            version_number=max_ver + 1,
            general_settings=dict(data.general_settings),
            branding_json=dict(data.branding_json),
            regional_json=dict(data.regional_json),
            notification_prefs=dict(data.notification_prefs),
            retention_settings=dict(data.retention_settings),
            feature_flags=dict(data.feature_flags),
            created_by=actor_id,
        )
        self.session.add(cfg)
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="tenant.config.version_created",
            resource_type="tenant_configuration",
            resource_id=str(cfg.id),
            actor_id=actor_id,
            tenant_id=tenant_id,
            metadata={"version_number": cfg.version_number},
        )
        return cfg

    async def create_storage_upload(
        self,
        tenant_id: UUID,
        data: TenantStorageUploadRequest,
        *,
        actor_id: UUID,
    ) -> dict[str, Any]:
        alloc = (
            await self.session.execute(
                select(TenantResourceAllocation).where(
                    TenantResourceAllocation.tenant_id == tenant_id
                )
            )
        ).scalar_one_or_none()
        add_mb = max(1, data.size_bytes // (1024 * 1024)) if data.size_bytes > 0 else 0
        if alloc is not None and (alloc.storage_used_mb + add_mb) > alloc.storage_quota_mb:
            raise ConflictError("Tenant storage quota exceeded.")

        object_key = build_tenant_storage_key(tenant_id, data.module_code, data.file_name)
        obj = TenantStorageObject(
            tenant_id=tenant_id,
            module_code=data.module_code,
            file_name=data.file_name,
            object_key=object_key,
            mime_type=data.mime_type,
            size_bytes=data.size_bytes,
            retention_until=data.retention_until,
            uploaded_by=actor_id,
        )
        self.session.add(obj)
        if alloc is not None:
            alloc.storage_used_mb += add_mb
        await self.session.flush()

        upload_url = ""
        if self.settings is not None:
            presigned = await S3PresignedStorageClient(
                self.settings
            ).create_presigned_upload_for_key(object_key=object_key)
            upload_url = presigned.upload_url
        return {"object": obj, "upload_url": upload_url}

    async def get_storage_download(self, tenant_id: UUID, object_id: UUID) -> dict[str, Any]:
        obj = (
            await self.session.execute(
                select(TenantStorageObject).where(
                    TenantStorageObject.id == object_id,
                    TenantStorageObject.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if obj is None:
            raise NotFoundError("Storage object not found.")
        if obj.tenant_id != tenant_id or not obj.object_key.startswith(f"tenants/{tenant_id}/"):
            raise ForbiddenError("Cross-tenant storage access denied.")
        download_url = ""
        if self.settings is not None:
            presigned = await S3PresignedStorageClient(
                self.settings
            ).create_presigned_download_for_key(object_key=obj.object_key)
            download_url = presigned.download_url
        return {"object": obj, "download_url": download_url}

    async def handle_billing_webhook(
        self, data: BillingSubscriptionWebhookRequest
    ) -> dict[str, Any]:
        tenant = await self.session.get(Tenant, data.tenant_id)
        if tenant is None or tenant.deleted_at is not None:
            raise NotFoundError("Tenant not found.")
        await apply_tenant_rls_context(self.session, tenant_id=tenant.id, scope="tenant")
        ent = (
            await self.session.execute(
                select(TenantEntitlement).where(TenantEntitlement.tenant_id == tenant.id)
            )
        ).scalar_one_or_none()
        if ent is None:
            ent = TenantEntitlement(tenant_id=tenant.id)
            self.session.add(ent)

        if data.event_type in ("activated", "upgraded", "downgraded") and data.package_code:
            dto = await DefaultBillingEntitlementAdapter().verify_package_entitlements(
                package_code=data.package_code, subscription_ref=data.subscription_ref
            )
            ent.package_code = dto.package_code
            ent.subscription_ref = dto.subscription_ref
            ent.subscription_status = "verified"
            ent.verified_by_billing = dto.verified
            ent.entitled_modules_json = list(dto.entitled_modules)
            ent.limits_json = dict(dto.limits)
            tenant.plan_tier = dto.package_code
        elif data.event_type in ("suspended", "cancelled"):
            ent.subscription_status = data.event_type
            prev = tenant.status
            tenant.status = "suspended"
            tenant.suspended_at = datetime.now(UTC)
            self.session.add(
                TenantLifecycleHistory(
                    tenant_id=tenant.id,
                    from_state=prev,
                    to_state="suspended",
                    reason=data.reason,
                )
            )
        await self.session.flush()
        return {"tenant_id": str(tenant.id), "status": tenant.status, "event_id": data.event_id}
