from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.core.security import generate_opaque_token, hash_opaque_token, hash_password
from app.core.tenant_context import apply_tenant_rls_context
from app.modules.audit.service import record_audit_event
from app.modules.identity.models import Role, User, UserRole, UserSession
from app.modules.identity.seeder import seed_default_tenant_roles
from app.modules.module_registry.models import ModuleDefinition, TenantModule
from app.modules.tenants.models import (
    Tenant,
    TenantDomain,
    TenantInvitation,
    TenantMembership,
)
from app.modules.tenants.schemas import (
    TenantCreateRequest,
    TenantDomainCreateRequest,
    TenantInvitationCreateRequest,
    TenantMemberAddRequest,
    TenantMemberResponse,
    TenantModuleResponse,
    TenantModuleUpdateRequest,
    TenantUpdateRequest,
)

INVITATION_TTL_DAYS = 7


class TenantService:
    """Multi-tenant lifecycle, branding, domain, module, and membership orchestration."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_tenants(
        self,
        *,
        page: int = 1,
        page_size: int = 25,
        status_filter: str | None = None,
        q: str | None = None,
    ) -> tuple[list[Tenant], int]:
        base = select(Tenant).where(Tenant.deleted_at.is_(None))
        if status_filter:
            base = base.where(Tenant.status == status_filter)
        if q:
            pattern = f"%{q.strip()}%"
            base = base.where((Tenant.name.ilike(pattern)) | (Tenant.slug.ilike(pattern)))

        total = int(
            (
                await self.session.execute(select(func.count()).select_from(base.subquery()))
            ).scalar_one()
        )
        stmt = (
            base.order_by(Tenant.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        )
        items = list((await self.session.execute(stmt)).scalars().all())
        return items, total

    async def get_tenant(self, tenant_id: UUID) -> Tenant:
        tenant = (
            await self.session.execute(
                select(Tenant).where(Tenant.id == tenant_id, Tenant.deleted_at.is_(None))
            )
        ).scalar_one_or_none()
        if tenant is None:
            raise NotFoundError("Tenant not found.")
        return tenant

    async def create_tenant(self, data: TenantCreateRequest, *, actor_id: UUID) -> Tenant:
        slug = data.slug.strip().lower()
        existing = (
            await self.session.execute(select(Tenant).where(Tenant.slug == slug))
        ).scalar_one_or_none()
        if existing is not None:
            raise ConflictError(f"Tenant slug '{slug}' is already in use.")

        tenant = Tenant(
            slug=slug,
            name=data.name.strip(),
            status="active",
            plan_tier=data.plan_tier,
            branding=data.branding,
            settings=data.settings,
        )
        self.session.add(tenant)
        await self.session.flush()

        # Seed default tenant roles (tenant_admin, tenant_member)
        await seed_default_tenant_roles(self.session, tenant.id)

        # Enable any requested initial modules under transaction-local RLS context
        if data.initial_modules:
            await apply_tenant_rls_context(self.session, tenant_id=tenant.id, scope="tenant")
            defs = (
                (
                    await self.session.execute(
                        select(ModuleDefinition).where(
                            ModuleDefinition.code.in_(data.initial_modules)
                        )
                    )
                )
                .scalars()
                .all()
            )
            now = datetime.now(UTC)
            for mod in defs:
                self.session.add(
                    TenantModule(
                        tenant_id=tenant.id,
                        module_id=mod.id,
                        is_enabled=True,
                        config={},
                        enabled_at=now,
                    )
                )
            await self.session.flush()

        await record_audit_event(
            self.session,
            action="tenants.tenant.created",
            resource_type="tenant",
            resource_id=str(tenant.id),
            actor_id=actor_id,
            tenant_id=tenant.id,
            metadata={"slug": tenant.slug, "plan_tier": tenant.plan_tier},
        )
        return tenant

    async def update_tenant(
        self, tenant_id: UUID, data: TenantUpdateRequest, *, actor_id: UUID
    ) -> Tenant:
        tenant = await self.get_tenant(tenant_id)
        if data.name is not None:
            tenant.name = data.name.strip()
        if data.plan_tier is not None:
            tenant.plan_tier = data.plan_tier
        if data.branding is not None:
            tenant.branding = data.branding
        if data.settings is not None:
            tenant.settings = data.settings
        await self.session.flush()
        await self.session.refresh(tenant)

        await record_audit_event(
            self.session,
            action="tenants.tenant.updated",
            resource_type="tenant",
            resource_id=str(tenant.id),
            actor_id=actor_id,
            tenant_id=tenant.id,
        )
        return tenant

    async def set_tenant_status(
        self, tenant_id: UUID, *, status_value: str, actor_id: UUID
    ) -> Tenant:
        tenant = await self.get_tenant(tenant_id)
        tenant.status = status_value
        if status_value == "suspended":
            now = datetime.now(UTC)
            await self.session.execute(
                update(UserSession)
                .where(
                    UserSession.tenant_id == tenant_id,
                    UserSession.revoked_at.is_(None),
                )
                .values(revoked_at=now, revocation_reason="tenant_suspended")
            )
        await self.session.flush()
        await self.session.refresh(tenant)
        await record_audit_event(
            self.session,
            action=f"tenants.tenant.{status_value}",
            resource_type="tenant",
            resource_id=str(tenant.id),
            actor_id=actor_id,
            tenant_id=tenant.id,
        )
        return tenant

    async def deactivate_tenant(self, tenant_id: UUID, *, actor_id: UUID) -> None:
        tenant = await self.get_tenant(tenant_id)
        now = datetime.now(UTC)
        tenant.status = "deactivated"
        tenant.deleted_at = now
        await self.session.execute(
            update(UserSession)
            .where(
                UserSession.tenant_id == tenant_id,
                UserSession.revoked_at.is_(None),
            )
            .values(revoked_at=now, revocation_reason="tenant_deactivated")
        )
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="tenants.tenant.deactivated",
            resource_type="tenant",
            resource_id=str(tenant.id),
            actor_id=actor_id,
            tenant_id=tenant.id,
        )

    # --- Domains (RLS-protected) ---

    async def list_domains(self, tenant_id: UUID) -> list[TenantDomain]:
        await self.get_tenant(tenant_id)
        await apply_tenant_rls_context(self.session, tenant_id=tenant_id, scope="tenant")
        stmt = (
            select(TenantDomain)
            .where(TenantDomain.tenant_id == tenant_id)
            .order_by(TenantDomain.is_primary.desc(), TenantDomain.domain)
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def add_domain(
        self, tenant_id: UUID, data: TenantDomainCreateRequest, *, actor_id: UUID
    ) -> TenantDomain:
        await self.get_tenant(tenant_id)
        await apply_tenant_rls_context(self.session, tenant_id=tenant_id, scope="tenant")
        normalized = data.domain.strip().lower()

        if data.is_primary:
            await self.session.execute(
                update(TenantDomain)
                .where(TenantDomain.tenant_id == tenant_id, TenantDomain.is_primary.is_(True))
                .values(is_primary=False)
            )

        domain = TenantDomain(
            tenant_id=tenant_id,
            domain=normalized,
            is_primary=data.is_primary,
            is_verified=False,
            ssl_status="pending",
        )
        try:
            async with self.session.begin_nested():
                self.session.add(domain)
                await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError(f"Domain '{normalized}' is already registered.") from exc

        await record_audit_event(
            self.session,
            action="tenants.domain.added",
            resource_type="tenant_domain",
            resource_id=str(domain.id),
            actor_id=actor_id,
            tenant_id=tenant_id,
            metadata={"domain": normalized},
        )
        return domain

    async def delete_domain(self, tenant_id: UUID, domain_id: UUID, *, actor_id: UUID) -> None:
        await self.get_tenant(tenant_id)
        await apply_tenant_rls_context(self.session, tenant_id=tenant_id, scope="tenant")
        domain = (
            await self.session.execute(
                select(TenantDomain).where(
                    TenantDomain.id == domain_id, TenantDomain.tenant_id == tenant_id
                )
            )
        ).scalar_one_or_none()
        if domain is None:
            raise NotFoundError("Tenant domain not found.")
        await self.session.delete(domain)
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="tenants.domain.deleted",
            resource_type="tenant_domain",
            resource_id=str(domain_id),
            actor_id=actor_id,
            tenant_id=tenant_id,
        )

    # --- Tenant Modules (RLS-protected) ---

    async def list_tenant_modules(self, tenant_id: UUID) -> list[TenantModuleResponse]:
        await self.get_tenant(tenant_id)
        await apply_tenant_rls_context(self.session, tenant_id=tenant_id, scope="tenant")

        all_defs = list(
            (await self.session.execute(select(ModuleDefinition).order_by(ModuleDefinition.code)))
            .scalars()
            .all()
        )
        enabled_rows = {
            tm.module_id: tm
            for tm in (
                await self.session.execute(
                    select(TenantModule).where(TenantModule.tenant_id == tenant_id)
                )
            )
            .scalars()
            .all()
        }
        return [
            TenantModuleResponse(
                module_code=mod.code,
                module_name=mod.name,
                plane=mod.plane,
                is_enabled=enabled_rows[mod.id].is_enabled if mod.id in enabled_rows else False,
                config=enabled_rows[mod.id].config if mod.id in enabled_rows else {},
                enabled_at=enabled_rows[mod.id].enabled_at if mod.id in enabled_rows else None,
            )
            for mod in all_defs
        ]

    async def set_tenant_module(
        self,
        tenant_id: UUID,
        module_code: str,
        data: TenantModuleUpdateRequest,
        *,
        actor_id: UUID,
    ) -> TenantModuleResponse:
        await self.get_tenant(tenant_id)
        mod = (
            await self.session.execute(
                select(ModuleDefinition).where(ModuleDefinition.code == module_code)
            )
        ).scalar_one_or_none()
        if mod is None:
            raise NotFoundError(f"Module '{module_code}' not found.")

        await apply_tenant_rls_context(self.session, tenant_id=tenant_id, scope="tenant")
        row = (
            await self.session.execute(
                select(TenantModule).where(
                    TenantModule.tenant_id == tenant_id, TenantModule.module_id == mod.id
                )
            )
        ).scalar_one_or_none()
        now = datetime.now(UTC)
        if row is None:
            row = TenantModule(
                tenant_id=tenant_id,
                module_id=mod.id,
                is_enabled=data.is_enabled,
                config=data.config,
                enabled_at=now if data.is_enabled else None,
            )
            self.session.add(row)
        else:
            row.is_enabled = data.is_enabled
            row.config = data.config
            if data.is_enabled and row.enabled_at is None:
                row.enabled_at = now
        await self.session.flush()

        await record_audit_event(
            self.session,
            action="tenants.module.updated",
            resource_type="tenant_module",
            resource_id=str(row.id),
            actor_id=actor_id,
            tenant_id=tenant_id,
            metadata={"module_code": module_code, "is_enabled": data.is_enabled},
        )
        return TenantModuleResponse(
            module_code=mod.code,
            module_name=mod.name,
            plane=mod.plane,
            is_enabled=row.is_enabled,
            config=row.config,
            enabled_at=row.enabled_at,
        )

    # --- Tenant Memberships & Invitations (RLS-protected) ---

    async def list_members(self, tenant_id: UUID) -> list[TenantMemberResponse]:
        await self.get_tenant(tenant_id)
        await apply_tenant_rls_context(self.session, tenant_id=tenant_id, scope="tenant")
        stmt = (
            select(TenantMembership, User)
            .join(User, User.id == TenantMembership.user_id)
            .where(TenantMembership.tenant_id == tenant_id)
            .order_by(TenantMembership.joined_at.desc())
        )
        rows = (await self.session.execute(stmt)).all()
        results: list[TenantMemberResponse] = []
        for membership, user in rows:
            role_codes = list(
                (
                    await self.session.execute(
                        select(Role.code)
                        .join(UserRole, UserRole.role_id == Role.id)
                        .where(UserRole.user_id == user.id, UserRole.tenant_id == tenant_id)
                    )
                )
                .scalars()
                .all()
            )
            results.append(
                TenantMemberResponse(
                    membership_id=membership.id,
                    tenant_id=membership.tenant_id,
                    user_id=user.id,
                    email=user.email,
                    full_name=user.full_name,
                    status=membership.status,
                    roles=sorted(role_codes),
                    joined_at=membership.joined_at,
                )
            )
        return results

    async def add_member(
        self, tenant_id: UUID, data: TenantMemberAddRequest, *, actor_id: UUID
    ) -> TenantMemberResponse:
        await self.get_tenant(tenant_id)
        normalized_email = data.email.strip().lower()
        user = (
            await self.session.execute(select(User).where(User.email == normalized_email))
        ).scalar_one_or_none()
        if user is None:
            if not data.password or not data.full_name:
                raise AppError(
                    "USER_DETAILS_REQUIRED",
                    "full_name and password are required when creating a new tenant user.",
                )
            user = User(
                email=normalized_email,
                full_name=data.full_name.strip(),
                password_hash=hash_password(data.password),
                account_type="tenant",
                status="active",
                is_active=True,
                email_verified=True,
            )
            self.session.add(user)
            await self.session.flush()

        role = (
            await self.session.execute(
                select(Role).where(Role.tenant_id == tenant_id, Role.code == data.role_code)
            )
        ).scalar_one_or_none()
        if role is None:
            raise NotFoundError(f"Tenant role '{data.role_code}' not found.")

        await apply_tenant_rls_context(self.session, tenant_id=tenant_id, scope="tenant")
        membership = (
            await self.session.execute(
                select(TenantMembership).where(
                    TenantMembership.tenant_id == tenant_id,
                    TenantMembership.user_id == user.id,
                )
            )
        ).scalar_one_or_none()
        if membership is None:
            membership = TenantMembership(
                tenant_id=tenant_id,
                user_id=user.id,
                status="active",
                created_by=actor_id,
            )
            self.session.add(membership)
            await self.session.flush()
        else:
            membership.status = "active"

        existing_role = (
            await self.session.execute(
                select(UserRole).where(
                    UserRole.user_id == user.id,
                    UserRole.role_id == role.id,
                    UserRole.tenant_id == tenant_id,
                )
            )
        ).scalar_one_or_none()
        if existing_role is None:
            self.session.add(UserRole(user_id=user.id, role_id=role.id, tenant_id=tenant_id))
            await self.session.flush()

        await record_audit_event(
            self.session,
            action="tenants.member.added",
            resource_type="tenant_membership",
            resource_id=str(membership.id),
            actor_id=actor_id,
            tenant_id=tenant_id,
            metadata={"user_id": str(user.id), "role_code": role.code},
        )
        return TenantMemberResponse(
            membership_id=membership.id,
            tenant_id=tenant_id,
            user_id=user.id,
            email=user.email,
            full_name=user.full_name,
            status=membership.status,
            roles=[role.code],
            joined_at=membership.joined_at,
        )

    async def remove_member(self, tenant_id: UUID, user_id: UUID, *, actor_id: UUID) -> None:
        await self.get_tenant(tenant_id)
        await apply_tenant_rls_context(self.session, tenant_id=tenant_id, scope="tenant")
        membership = (
            await self.session.execute(
                select(TenantMembership).where(
                    TenantMembership.tenant_id == tenant_id,
                    TenantMembership.user_id == user_id,
                )
            )
        ).scalar_one_or_none()
        if membership is None:
            raise NotFoundError("Tenant membership not found.")
        await self.session.delete(membership)

        # Also clean up tenant-scoped role assignments
        roles = (
            (
                await self.session.execute(
                    select(UserRole).where(
                        UserRole.user_id == user_id, UserRole.tenant_id == tenant_id
                    )
                )
            )
            .scalars()
            .all()
        )
        for ur in roles:
            await self.session.delete(ur)
        await self.session.flush()

        await record_audit_event(
            self.session,
            action="tenants.member.removed",
            resource_type="tenant_membership",
            resource_id=str(user_id),
            actor_id=actor_id,
            tenant_id=tenant_id,
        )

    async def create_invitation(
        self, tenant_id: UUID, data: TenantInvitationCreateRequest, *, actor_id: UUID
    ) -> tuple[TenantInvitation, str]:
        await self.get_tenant(tenant_id)
        role = (
            await self.session.execute(
                select(Role).where(Role.tenant_id == tenant_id, Role.code == data.role_code)
            )
        ).scalar_one_or_none()
        if role is None:
            raise NotFoundError(f"Tenant role '{data.role_code}' not found.")

        await apply_tenant_rls_context(self.session, tenant_id=tenant_id, scope="tenant")
        raw_token = generate_opaque_token(32)
        invitation = TenantInvitation(
            tenant_id=tenant_id,
            email=data.email.strip().lower(),
            role_id=role.id,
            token_hash=hash_opaque_token(raw_token),
            status="pending",
            invited_by=actor_id,
            expires_at=datetime.now(UTC) + timedelta(days=INVITATION_TTL_DAYS),
        )
        self.session.add(invitation)
        await self.session.flush()

        await record_audit_event(
            self.session,
            action="tenants.invitation.created",
            resource_type="tenant_invitation",
            resource_id=str(invitation.id),
            actor_id=actor_id,
            tenant_id=tenant_id,
            metadata={"email": invitation.email, "role_code": role.code},
        )
        return invitation, raw_token

    async def list_invitations(self, tenant_id: UUID) -> list[TenantInvitation]:
        await self.get_tenant(tenant_id)
        await apply_tenant_rls_context(self.session, tenant_id=tenant_id, scope="tenant")
        stmt = (
            select(TenantInvitation)
            .where(TenantInvitation.tenant_id == tenant_id)
            .order_by(TenantInvitation.created_at.desc())
        )
        return list((await self.session.execute(stmt)).scalars().all())
