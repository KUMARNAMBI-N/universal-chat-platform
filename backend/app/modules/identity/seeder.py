"""Idempotent RBAC permission, system role, and module definition seeder."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.modules.crm.models import LeadSource
from app.modules.identity.models import Permission, Role, RolePermission, User, UserRole
from app.modules.module_registry.catalog import PLATFORM_MODULES
from app.modules.module_registry.models import ModuleDefinition

PERMISSION_CATALOG: tuple[tuple[str, str, str], ...] = (
    ("platform:dashboard:read", "platform", "View internal platform overview dashboard"),
    ("modules:registry:read", "module_registry", "View registered platform modules"),
    ("tenants:tenant:read", "tenants", "List and inspect client tenants"),
    ("tenants:tenant:create", "tenants", "Provision new client tenants"),
    ("tenants:tenant:update", "tenants", "Update tenant metadata, branding, and settings"),
    ("tenants:tenant:manage", "tenants", "Activate, suspend, or deactivate tenants"),
    ("tenants:domain:manage", "tenants", "Manage custom tenant domains"),
    ("tenants:module:manage", "tenants", "Enable or disable modules for a tenant"),
    ("tenants:member:read", "tenants", "View tenant members and invitations"),
    ("tenants:member:manage", "tenants", "Add, invite, or remove tenant members"),
    ("identity:user:read", "identity", "List and inspect platform users"),
    ("identity:user:manage", "identity", "Create, activate, or suspend users"),
    ("identity:role:read", "identity", "List roles and role permissions"),
    ("identity:role:manage", "identity", "Create, update, delete, and assign roles"),
    ("identity:permission:read", "identity", "View global permission catalog"),
    ("audit:log:read", "audit", "Inspect platform audit logs"),
    # Internal ERP — Organization Management
    ("organization:companies:read", "organization", "List and inspect internal companies"),
    ("organization:companies:create", "organization", "Create internal company records"),
    ("organization:companies:update", "organization", "Update internal company records"),
    ("organization:companies:archive", "organization", "Archive internal company records"),
    ("organization:departments:read", "organization", "List and inspect departments"),
    ("organization:departments:create", "organization", "Create departments within a company"),
    ("organization:departments:update", "organization", "Update departments and hierarchy"),
    ("organization:departments:archive", "organization", "Archive departments"),
    ("organization:teams:read", "organization", "List and inspect operational teams"),
    ("organization:teams:create", "organization", "Create operational teams"),
    ("organization:teams:update", "organization", "Update operational teams"),
    ("organization:teams:archive", "organization", "Archive operational teams"),
    ("organization:designations:read", "organization", "List and inspect designations"),
    ("organization:designations:create", "organization", "Create company designations"),
    ("organization:designations:update", "organization", "Update company designations"),
    ("organization:designations:archive", "organization", "Archive company designations"),
    # Internal ERP — HR & Employee Management
    ("hr:employees:read", "hr", "List and view employee profiles"),
    ("hr:employees:create", "hr", "Create employee records"),
    ("hr:employees:update", "hr", "Update employee profile details"),
    ("hr:employees:activate", "hr", "Activate employee lifecycle status"),
    ("hr:employees:suspend", "hr", "Suspend employee lifecycle status"),
    ("hr:employees:terminate", "hr", "Terminate employee and manage access revocation"),
    ("hr:assignments:read", "hr", "View employee assignments and HR history"),
    ("hr:assignments:manage", "hr", "Create effective-dated employee assignments"),
    ("hr:reporting:read", "hr", "View employee reporting manager hierarchy"),
    ("hr:reporting:manage", "hr", "Update employee reporting relationships"),
    ("hr:documents:read", "hr", "View sensitive employee document metadata"),
    ("hr:documents:upload", "hr", "Register/upload employee documents"),
    ("hr:documents:delete", "hr", "Soft-delete employee documents"),
    ("hr:emergency_contacts:read", "hr", "View personal employee emergency contacts"),
    ("hr:emergency_contacts:manage", "hr", "Create, update, and delete emergency contacts"),
    # Internal ERP — CRM & Sales Management
    ("crm:leads:read", "crm", "List and inspect sales leads and assignment history"),
    ("crm:leads:create", "crm", "Create sales leads and manage lead sources"),
    ("crm:leads:update", "crm", "Update lead details and qualification status"),
    ("crm:leads:assign", "crm", "Assign or reassign leads to active employees"),
    (
        "crm:leads:convert",
        "crm",
        "Convert qualified leads into prospects, contacts, and opportunities",
    ),
    ("crm:prospects:read", "crm", "List and inspect prospect organizations"),
    ("crm:prospects:create", "crm", "Create prospect organizations"),
    ("crm:prospects:update", "crm", "Update prospect organizations"),
    ("crm:contacts:read", "crm", "List and inspect CRM contacts"),
    ("crm:contacts:create", "crm", "Create CRM contacts"),
    ("crm:contacts:update", "crm", "Update CRM contacts"),
    ("crm:pipelines:read", "crm", "View sales pipelines and stages"),
    ("crm:pipelines:manage", "crm", "Create and configure sales pipelines and stages"),
    ("crm:opportunities:read", "crm", "List and inspect opportunities, history, and forecasts"),
    ("crm:opportunities:create", "crm", "Create sales opportunities"),
    ("crm:opportunities:update", "crm", "Update opportunities, owners, and stage transitions"),
    ("crm:opportunities:close", "crm", "Close opportunities as won or lost"),
    ("crm:activities:read", "crm", "List activities and overdue follow-ups"),
    ("crm:activities:create", "crm", "Log sales activities and schedule follow-ups"),
    ("crm:activities:update", "crm", "Update or complete sales activities"),
    # Tenant-plane permissions
    ("tenant:settings:read", "tenants", "View own tenant configuration"),
    ("tenant:settings:update", "tenants", "Update own tenant branding and settings"),
    ("tenant:users:read", "identity", "View users within own tenant"),
    ("tenant:users:manage", "identity", "Invite and manage users within own tenant"),
    ("tenant:roles:read", "identity", "View roles within own tenant"),
    ("tenant:roles:manage", "identity", "Manage custom roles within own tenant"),
)

INTERNAL_SYSTEM_ROLES: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "platform_super_admin": (
        "Platform Super Admin",
        "Full administrative control over internal ERP, RBAC, and tenant lifecycle.",
        tuple(code for code, _, _ in PERMISSION_CATALOG if not code.startswith("tenant:")),
    ),
    "platform_operator": (
        "Platform Operator",
        "Manages client tenants, domains, modules, and memberships.",
        (
            "platform:dashboard:read",
            "modules:registry:read",
            "tenants:tenant:read",
            "tenants:tenant:create",
            "tenants:tenant:update",
            "tenants:domain:manage",
            "tenants:module:manage",
            "tenants:member:read",
            "tenants:member:manage",
            "identity:user:read",
            "identity:role:read",
            "identity:permission:read",
            "organization:companies:read",
            "organization:departments:read",
            "organization:teams:read",
            "organization:designations:read",
        ),
    ),
    "platform_support": (
        "Platform Support",
        "Read-only visibility across tenants, modules, users, and audit logs.",
        (
            "platform:dashboard:read",
            "modules:registry:read",
            "tenants:tenant:read",
            "tenants:member:read",
            "identity:user:read",
            "identity:role:read",
            "identity:permission:read",
            "audit:log:read",
            "organization:companies:read",
            "organization:departments:read",
            "organization:teams:read",
            "organization:designations:read",
        ),
    ),
}

TENANT_DEFAULT_ROLES: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "tenant_admin": (
        "Tenant Administrator",
        "Full administrative access within a single client tenant.",
        (
            "tenant:settings:read",
            "tenant:settings:update",
            "tenant:users:read",
            "tenant:users:manage",
            "tenant:roles:read",
            "tenant:roles:manage",
        ),
    ),
    "tenant_member": (
        "Tenant Member",
        "Standard read access within a single client tenant.",
        (
            "tenant:settings:read",
            "tenant:users:read",
        ),
    ),
}


DEFAULT_LEAD_SOURCES: tuple[tuple[str, str], ...] = (
    ("website", "Website"),
    ("referral", "Referral"),
    ("social_media", "Social Media"),
    ("advertisement", "Advertisement"),
    ("email", "Email"),
    ("phone", "Phone"),
    ("campaign", "Campaign"),
    ("manual_entry", "Manual Entry"),
    ("other", "Other"),
)


async def seed_default_lead_sources(session: AsyncSession) -> None:
    """Idempotently seed global configurable CRM lead sources."""
    existing = {
        s.code
        for s in (await session.execute(select(LeadSource).where(LeadSource.company_id.is_(None))))
        .scalars()
        .all()
    }
    for code, name in DEFAULT_LEAD_SOURCES:
        if code not in existing:
            session.add(LeadSource(company_id=None, code=code, name=name, is_active=True))
    await session.flush()


async def seed_permissions_and_internal_roles(session: AsyncSession) -> dict[str, Role]:
    """Idempotently seed global permissions, module definitions, and internal system roles."""
    await seed_default_lead_sources(session)
    # 1. Permissions
    existing_perms = {
        p.code: p for p in (await session.execute(select(Permission))).scalars().all()
    }
    for code, module_code, description in PERMISSION_CATALOG:
        if code not in existing_perms:
            perm = Permission(code=code, module_code=module_code, description=description)
            session.add(perm)
            existing_perms[code] = perm
    await session.flush()

    # 2. Module Definitions
    existing_mods = {
        m.code: m for m in (await session.execute(select(ModuleDefinition))).scalars().all()
    }
    for descriptor in PLATFORM_MODULES:
        if descriptor.code not in existing_mods:
            session.add(
                ModuleDefinition(
                    code=descriptor.code,
                    name=descriptor.name,
                    plane=descriptor.plane,
                    version=descriptor.version,
                    dependencies=list(descriptor.dependencies),
                    is_active=True,
                )
            )
    await session.flush()

    # 3. Internal System Roles
    existing_roles = {
        r.code: r
        for r in (await session.execute(select(Role).where(Role.tenant_id.is_(None))))
        .scalars()
        .all()
    }
    for code, (name, description, perm_codes) in INTERNAL_SYSTEM_ROLES.items():
        role = existing_roles.get(code)
        if role is None:
            role = Role(
                tenant_id=None,
                code=code,
                name=name,
                description=description,
                scope="internal",
                is_system=True,
            )
            session.add(role)
            await session.flush()
            existing_roles[code] = role

        current_perm_ids = {
            rp.permission_id
            for rp in (
                await session.execute(
                    select(RolePermission).where(RolePermission.role_id == role.id)
                )
            )
            .scalars()
            .all()
        }
        for p_code in perm_codes:
            perm = existing_perms[p_code]
            if perm.id not in current_perm_ids:
                session.add(RolePermission(role_id=role.id, permission_id=perm.id))
    await session.flush()
    return existing_roles


async def seed_default_tenant_roles(session: AsyncSession, tenant_id: UUID) -> dict[str, Role]:
    """Create default system roles (tenant_admin, tenant_member) for a newly provisioned tenant."""
    perms_by_code = {p.code: p for p in (await session.execute(select(Permission))).scalars().all()}
    created: dict[str, Role] = {}
    for code, (name, description, perm_codes) in TENANT_DEFAULT_ROLES.items():
        existing = (
            await session.execute(
                select(Role).where(Role.tenant_id == tenant_id, Role.code == code)
            )
        ).scalar_one_or_none()
        if existing is None:
            role = Role(
                tenant_id=tenant_id,
                code=code,
                name=name,
                description=description,
                scope="tenant",
                is_system=True,
            )
            session.add(role)
            await session.flush()
            for p_code in perm_codes:
                if p_code in perms_by_code:
                    session.add(
                        RolePermission(role_id=role.id, permission_id=perms_by_code[p_code].id)
                    )
            created[code] = role
        else:
            created[code] = existing
    await session.flush()
    return created


async def ensure_bootstrap_super_admin(
    session: AsyncSession,
    *,
    email: str,
    password: str,
    full_name: str = "Platform Super Admin",
) -> User:
    """Idempotently create an internal super-admin user for initial bootstrap."""
    roles = await seed_permissions_and_internal_roles(session)
    normalized_email = email.strip().lower()
    user = (
        await session.execute(select(User).where(User.email == normalized_email))
    ).scalar_one_or_none()
    if user is None:
        user = User(
            email=normalized_email,
            full_name=full_name,
            password_hash=hash_password(password),
            account_type="internal",
            status="active",
            is_active=True,
            email_verified=True,
        )
        session.add(user)
        await session.flush()

    super_role = roles["platform_super_admin"]
    assignment = (
        await session.execute(
            select(UserRole).where(
                UserRole.user_id == user.id,
                UserRole.role_id == super_role.id,
                UserRole.tenant_id.is_(None),
            )
        )
    ).scalar_one_or_none()
    if assignment is None:
        session.add(UserRole(user_id=user.id, role_id=super_role.id, tenant_id=None))
        await session.flush()
    return user
