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
    ("identity:user:manage", "identity", "Create, update, activate, suspend, or archive users"),
    ("identity:role:read", "identity", "List roles and role permissions"),
    ("identity:role:manage", "identity", "Create, update, delete, and assign roles"),
    ("identity:permission:read", "identity", "View global permission catalog"),
    ("identity:session:read", "identity", "View user session metadata administratively"),
    ("identity:session:revoke", "identity", "Revoke user sessions administratively"),
    ("identity:mfa:manage", "identity", "Reset or manage user MFA authenticators"),
    ("identity:idp:read", "identity", "View external identity provider configurations"),
    ("identity:idp:manage", "identity", "Configure external OIDC identity providers"),
    ("security:service_accounts:read", "security", "View service accounts and API key metadata"),
    (
        "security:service_accounts:manage",
        "security",
        "Create, rotate, and revoke service accounts and API keys",
    ),
    ("security:policies:read", "security", "View platform security policies"),
    ("security:policies:manage", "security", "Manage platform security policies"),
    ("security:events:read", "security", "Query structured security event logs"),
    (
        "security:deliveries:read",
        "notifications",
        "View email/SMS delivery status, statistics, and failed attempts",
    ),
    (
        "security:deliveries:manage",
        "notifications",
        "Retry dead-lettered deliveries and configure email/SMS providers",
    ),
    ("audit:log:read", "audit", "Inspect platform audit logs"),
    # Internal ERP — Organization Management
    ("organization:companies:read", "organization", "List and inspect internal companies"),
    ("organization:companies:create", "organization", "Create internal company records"),
    ("organization:companies:update", "organization", "Update internal company records"),
    ("organization:companies:activate", "organization", "Activate suspended or inactive companies"),
    ("organization:companies:suspend", "organization", "Suspend operating companies"),
    ("organization:companies:deactivate", "organization", "Deactivate operating companies"),
    ("organization:companies:archive", "organization", "Archive internal company records"),
    ("organization:companies:restore", "organization", "Restore archived company records"),
    ("organization:branches:read", "organization", "List and inspect company branches"),
    ("organization:branches:create", "organization", "Create branches under a company"),
    ("organization:branches:update", "organization", "Update branch details and hierarchy"),
    ("organization:branches:activate", "organization", "Activate suspended branches"),
    ("organization:branches:suspend", "organization", "Suspend operational branches"),
    ("organization:branches:archive", "organization", "Archive company branches"),
    ("organization:departments:read", "organization", "List and inspect departments"),
    ("organization:departments:create", "organization", "Create departments within a company"),
    ("organization:departments:update", "organization", "Update departments and hierarchy"),
    ("organization:departments:activate", "organization", "Activate suspended departments"),
    ("organization:departments:suspend", "organization", "Suspend operational departments"),
    ("organization:departments:archive", "organization", "Archive departments"),
    ("organization:teams:read", "organization", "List and inspect operational teams"),
    ("organization:teams:create", "organization", "Create operational teams"),
    ("organization:teams:update", "organization", "Update operational teams"),
    ("organization:teams:activate", "organization", "Activate suspended teams"),
    ("organization:teams:suspend", "organization", "Suspend operational teams"),
    ("organization:teams:archive", "organization", "Archive operational teams"),
    ("organization:teams:members_read", "organization", "View team memberships and history"),
    ("organization:teams:members_manage", "organization", "Add or remove team members"),
    ("organization:designations:read", "organization", "List and inspect designations"),
    ("organization:designations:create", "organization", "Create company designations"),
    ("organization:designations:update", "organization", "Update company designations"),
    ("organization:designations:activate", "organization", "Activate suspended designations"),
    ("organization:designations:suspend", "organization", "Suspend designations"),
    ("organization:designations:archive", "organization", "Archive company designations"),
    ("organization:settings:read", "organization", "View organization settings and config history"),
    ("organization:settings:manage", "organization", "Update organization settings"),
    ("organization:structure:read", "organization", "Query and search organization structure"),
    # Internal ERP — HR & Employee Management
    ("hr:employees:read", "hr", "List and view employee profiles"),
    ("hr:employees:sensitive_read", "hr", "View protected PII employee fields"),
    ("hr:employees:create", "hr", "Create employee records"),
    ("hr:employees:update", "hr", "Update employee profile details"),
    ("hr:employees:activate", "hr", "Activate employee lifecycle status"),
    ("hr:employees:suspend", "hr", "Suspend employee lifecycle status"),
    ("hr:employees:terminate", "hr", "Terminate employee and manage access revocation"),
    ("hr:employees:archive", "hr", "Archive, transfer, promote, retire, or rehire employees"),
    ("hr:assignments:read", "hr", "View employee assignments and HR history"),
    ("hr:assignments:manage", "hr", "Create effective-dated employee assignments"),
    ("hr:reporting:read", "hr", "View employee reporting manager hierarchy"),
    ("hr:reporting:manage", "hr", "Update employee reporting relationships"),
    ("hr:documents:read", "hr", "View sensitive employee document metadata & downloads"),
    ("hr:documents:upload", "hr", "Register/upload employee documents"),
    ("hr:documents:verify", "hr", "Verify or reject employee documents"),
    ("hr:documents:delete", "hr", "Soft-delete employee documents"),
    ("hr:emergency_contacts:read", "hr", "View personal employee emergency contacts"),
    ("hr:emergency_contacts:manage", "hr", "Create, update, and delete emergency contacts"),
    ("hr:contracts:read", "hr", "View employment contracts and version history"),
    ("hr:contracts:manage", "hr", "Create, amend, and renew employment contracts"),
    ("hr:contracts:approve", "hr", "Approve employment contracts"),
    ("hr:recruitment:read", "hr", "View requisitions, candidates, interviews, and offers"),
    ("hr:recruitment:manage", "hr", "Manage requisitions, candidates, interviews, and offers"),
    ("hr:recruitment:approve", "hr", "Approve job requisitions and job offers"),
    ("hr:onboarding:read", "hr", "View onboarding templates and employee onboarding plans"),
    ("hr:onboarding:manage", "hr", "Manage onboarding templates and tasks"),
    ("hr:onboarding:approve", "hr", "Approve onboarding completion and provisioning"),
    ("hr:offboarding:read", "hr", "View offboarding workflows and clearances"),
    ("hr:offboarding:manage", "hr", "Manage offboarding tasks and clearances"),
    ("hr:offboarding:approve", "hr", "Approve final offboarding clearance and archival"),
    ("hr:attendance:read", "hr", "View attendance policies and attendance logs"),
    ("hr:attendance:manage", "hr", "Configure attendance policies and record punches"),
    ("hr:attendance:approve", "hr", "Approve or reject attendance corrections"),
    ("hr:timesheets:read", "hr", "View employee timesheets"),
    ("hr:timesheets:manage", "hr", "Create and manage timesheets"),
    ("hr:timesheets:approve", "hr", "Approve or reject employee timesheets"),
    ("hr:leave:read", "hr", "View leave types, policies, balances, requests & calendars"),
    ("hr:leave:manage", "hr", "Configure leave policies, holidays, and accrue balances"),
    ("hr:leave:approve", "hr", "Approve or reject employee leave requests"),
    ("hr:shifts:read", "hr", "View shift definitions, schedules, and coverage"),
    ("hr:shifts:manage", "hr", "Manage shift definitions and employee schedules"),
    ("hr:shifts:approve", "hr", "Approve shift swap requests"),
    ("hr:payroll:read", "hr", "View confidential compensation, payroll runs, and payslips"),
    ("hr:payroll:manage", "hr", "Manage salary structures, compensation, and payroll drafts"),
    ("hr:payroll:approve", "hr", "Approve payroll runs and salary revisions"),
    ("hr:payroll:finalize", "hr", "Finalize, pay, or reverse payroll runs"),
    ("hr:benefits:read", "hr", "View benefit plans and enrollments"),
    ("hr:benefits:manage", "hr", "Configure benefit plans and enroll employees"),
    ("hr:expenses:read", "hr", "View employee expense claims and reimbursements"),
    ("hr:expenses:manage", "hr", "Manage expense categories and claim submissions"),
    ("hr:expenses:approve", "hr", "Approve, reject, and reconcile expense reimbursements"),
    ("hr:performance:read", "hr", "View performance cycles, goals, and reviews"),
    ("hr:performance:manage", "hr", "Manage performance cycles, goals, and PIPs"),
    ("hr:performance:approve", "hr", "Approve performance reviews"),
    ("hr:learning:read", "hr", "View courses, enrollments, skills, and certifications"),
    ("hr:learning:manage", "hr", "Manage training courses, enrollments, and certifications"),
    ("hr:approvals:read", "hr", "View centralized HR approval workflows"),
    ("hr:approvals:manage", "hr", "Approve, reject, delegate, or escalate HR approvals"),
    ("hr:reports:read", "hr", "View non-financial HR analytics and headcount reports"),
    ("hr:reports:payroll_read", "hr", "View compensation & payroll distribution analytics"),
    ("hr:announcements:manage", "hr", "Publish internal company HR announcements"),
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
    ("crm:prospects:merge", "crm", "Merge duplicate CRM accounts and re-link relationships"),
    ("crm:contacts:read", "crm", "List and inspect CRM contacts"),
    ("crm:contacts:sensitive_read", "crm", "View sensitive CRM contact metadata"),
    ("crm:contacts:create", "crm", "Create CRM contacts"),
    ("crm:contacts:update", "crm", "Update CRM contacts"),
    ("crm:contacts:merge", "crm", "Merge duplicate CRM contacts"),
    ("crm:leads:merge", "crm", "Merge duplicate leads"),
    ("crm:leads:scoring_manage", "crm", "Configure scoring rules and adjust lead scores"),
    ("crm:pipelines:read", "crm", "View sales pipelines and stages"),
    ("crm:pipelines:manage", "crm", "Create and configure sales pipelines and stages"),
    ("crm:opportunities:read", "crm", "List and inspect opportunities, history, and forecasts"),
    ("crm:opportunities:create", "crm", "Create sales opportunities"),
    ("crm:opportunities:update", "crm", "Update opportunities, owners, and stage transitions"),
    ("crm:opportunities:close", "crm", "Close opportunities as won or lost"),
    ("crm:activities:read", "crm", "List activities and overdue follow-ups"),
    ("crm:activities:create", "crm", "Log sales activities and schedule follow-ups"),
    ("crm:activities:update", "crm", "Update or complete sales activities"),
    ("crm:campaigns:read", "crm", "View sales campaigns and attribution analytics"),
    ("crm:campaigns:manage", "crm", "Create and manage sales campaigns and members"),
    ("crm:emails:read", "crm", "View CRM email threads and delivery logs"),
    ("crm:emails:send", "crm", "Send CRM emails via transactional outbox"),
    ("crm:emails:manage", "crm", "Manage CRM email templates and suppression list"),
    ("crm:calendar:read", "crm", "View calendar connections and synced events"),
    ("crm:calendar:manage", "crm", "Connect and sync external sales calendars"),
    ("crm:territories:read", "crm", "View sales territories and assignments"),
    ("crm:territories:manage", "crm", "Manage sales territories and employee assignments"),
    ("crm:teams:read", "crm", "View CRM sales teams and members"),
    ("crm:teams:manage", "crm", "Manage CRM sales teams and workload allocation"),
    ("crm:targets:read", "crm", "View sales targets and quotas"),
    ("crm:targets:manage", "crm", "Configure employee, team, and territory quotas"),
    ("crm:forecasts:read", "crm", "View sales forecast snapshots"),
    ("crm:forecasts:manage", "crm", "Generate and adjust forecast snapshots"),
    ("crm:commissions:read", "crm", "View commission plans and calculations"),
    ("crm:commissions:manage", "crm", "Configure plans and preview commission runs"),
    ("crm:commissions:approve", "crm", "Approve, adjust, or finalize commission payouts"),
    ("crm:sequences:read", "crm", "View sales sequences and enrollments"),
    ("crm:sequences:manage", "crm", "Create sales sequences and enroll leads/contacts"),
    ("crm:currencies:read", "crm", "View exchange rates and normalized currency rules"),
    ("crm:currencies:manage", "crm", "Manage CRM exchange rates and FX providers"),
    ("crm:automation:read", "crm", "View CRM automation rules and execution history"),
    ("crm:automation:manage", "crm", "Create and toggle CRM business automation rules"),
    ("crm:data:import", "crm", "Import and bulk-update CRM records"),
    ("crm:data:export", "crm", "Export CRM datasets with sensitive-field controls"),
    ("crm:reports:read", "crm", "View operational CRM analytics and funnel reports"),
    (
        "crm:reports:financial_read",
        "crm",
        "View revenue, target achievement & commission analytics",
    ),
    ("crm:audit:read", "crm", "View CRM compliance audit & data quality reports"),
    # Module 5 — Client Management
    ("clients:read", "clients", "View internal client profiles, hierarchies & summaries"),
    ("clients:create", "clients", "Create client profiles and convert CRM accounts"),
    ("clients:update", "clients", "Update client profiles, identifiers & addresses"),
    ("clients:delete", "clients", "Soft-delete eligible client records"),
    ("clients:archive", "clients", "Archive and restore client records"),
    ("clients:activate", "clients", "Activate or reactivate client lifecycle"),
    ("clients:suspend", "clients", "Suspend or mark clients at-risk/dormant"),
    ("clients:close", "clients", "Close client relationships"),
    ("clients:assign", "clients", "Assign or transfer client relationship ownership"),
    ("clients:merge", "clients", "Merge duplicate client records"),
    ("clients:export", "clients", "Export client records with PII controls"),
    ("clients:import", "clients", "Import and bulk-update client records"),
    ("clients:contacts:read", "clients", "View client contacts & relationship history"),
    ("clients:contacts:write", "clients", "Create, update & link client contacts"),
    ("clients:documents:read", "clients", "View client documents & signed download URLs"),
    ("clients:documents:write", "clients", "Upload and manage client document versions"),
    ("clients:documents:verify", "clients", "Verify client compliance and identity documents"),
    ("clients:communications:read", "clients", "View client communication logs"),
    ("clients:communications:write", "clients", "Log and send client communications"),
    ("clients:notes:read", "clients", "View shared client notes"),
    ("clients:notes:private_read", "clients", "View private internal client notes"),
    ("clients:health:read", "clients", "View client health scores & risk alerts"),
    ("clients:financial_summary:read", "clients", "View client financial summaries"),
    ("clients:reports:read", "clients", "View client analytics, lifecycle & renewal reports"),
    ("clients:settings:manage", "clients", "Manage client classification & health settings"),
    ("clients:approvals:manage", "clients", "Approve or reject client governance requests"),
    # Module 6 — Client Onboarding & Tenant Provisioning
    ("provisioning:read", "tenant_provisioning", "View tenant provisioning requests & logs"),
    ("provisioning:create", "tenant_provisioning", "Create tenant provisioning requests"),
    ("provisioning:approve", "tenant_provisioning", "Approve tenant provisioning requests"),
    ("provisioning:execute", "tenant_provisioning", "Execute & retry tenant provisioning"),
    ("provisioning:recover", "tenant_provisioning", "Rollback & recover failed provisioning"),
    ("tenants:lifecycle:manage", "tenants", "Manage tenant lifecycle, suspension & recovery"),
    ("tenants:deletion:request", "tenants", "Request tenant deletion & retention checks"),
    ("tenants:deletion:approve", "tenants", "Approve & execute tenant deletion"),
    ("tenants:entitlements:manage", "tenants", "Manage tenant package & feature entitlements"),
    ("tenants:resources:manage", "tenants", "Manage tenant resource quotas & allocations"),
    # Tenant-plane permissions
    ("tenant:settings:read", "tenants", "View own tenant configuration"),
    ("tenant:settings:update", "tenants", "Update own tenant branding and settings"),
    ("tenant:users:read", "identity", "View users within own tenant"),
    ("tenant:users:manage", "identity", "Invite and manage users within own tenant"),
    ("tenant:roles:read", "identity", "View roles within own tenant"),
    ("tenant:roles:manage", "identity", "Manage custom roles within own tenant"),
    ("tenant:service_accounts:read", "security", "View tenant service accounts and API keys"),
    (
        "tenant:service_accounts:manage",
        "security",
        "Create, rotate, and revoke tenant service accounts and API keys",
    ),
    ("tenant:security:read", "security", "View tenant security policies and security events"),
    ("tenant:security:manage", "security", "Manage tenant security policies and external IdPs"),
    (
        "tenant:deliveries:read",
        "notifications",
        "View tenant email/SMS delivery status and failed attempts",
    ),
    (
        "tenant:deliveries:manage",
        "notifications",
        "Retry tenant deliveries and configure tenant notification providers",
    ),
    ("tenant:hr:read", "hr", "View tenant-scoped HR resources and directories"),
    ("tenant:hr:manage", "hr", "Manage tenant-scoped HR configurations and records"),
    ("tenant:hr:approve", "hr", "Approve tenant-scoped HR requests"),
    ("tenant:config:read", "tenants", "View tenant versioned configuration"),
    ("tenant:config:update", "tenants", "Update tenant versioned configuration"),
    ("tenant:storage:read", "tenants", "Read & download tenant-isolated storage objects"),
    ("tenant:storage:write", "tenants", "Upload & manage tenant-isolated storage objects"),
    ("tenant:domains:manage", "tenants", "Manage & verify tenant custom domains"),
    # Module 7 — Service Catalogue & Product Management
    ("catalogue:read", "catalogue", "View catalogues, categories, packages, features, and SLAs"),
    ("catalogue:create", "catalogue", "Create catalogues, categories, and SLAs"),
    ("catalogue:update", "catalogue", "Update draft catalogues, categories, and SLAs"),
    ("catalogue:delete", "catalogue", "Delete or archive unreferenced catalogue records"),
    ("catalogue:approve", "catalogue", "Approve catalogue submissions (separation of duties)"),
    ("catalogue:publish", "catalogue", "Publish approved catalogues and versions"),
    ("catalogue:archive", "catalogue", "Suspend, deprecate, and archive catalogues"),
    ("products:read", "catalogue", "View product definitions and versions"),
    ("products:create", "catalogue", "Create product definitions"),
    ("products:update", "catalogue", "Update draft product definitions and create versions"),
    ("products:approve", "catalogue", "Approve product definitions"),
    ("products:publish", "catalogue", "Publish approved product versions"),
    ("services:read", "catalogue", "View service definitions and versions"),
    ("services:create", "catalogue", "Create service definitions"),
    ("services:update", "catalogue", "Update draft service definitions and create versions"),
    ("services:approve", "catalogue", "Approve service definitions"),
    ("services:publish", "catalogue", "Publish approved service versions"),
    ("packages:manage", "catalogue", "Create, compose, version, and publish packages & bundles"),
    ("features:manage", "catalogue", "Manage reusable features, capabilities, and add-ons"),
    ("pricing:read", "catalogue", "View pricing models, price books, and discounts"),
    ("pricing:manage", "catalogue", "Create and update pricing models and rules"),
    ("pricing:approve", "catalogue", "Approve pricing models, price books, and overrides"),
    ("pricebooks:manage", "catalogue", "Create, version, and publish price books"),
    ("discounts:manage", "catalogue", "Create and manage catalogue discounts"),
    ("catalogue:import", "catalogue", "Validate and import catalogue CSV data"),
    ("catalogue:export", "catalogue", "Export catalogue data to CSV"),
    ("catalogue:analytics:read", "catalogue", "View catalogue analytics and completeness reports"),
    ("catalogue:cost:read", "catalogue", "View internal product/service cost and margin fields"),
    (
        "client_catalogue:manage",
        "catalogue",
        "Manage client catalogue assignments and commercial overrides",
    ),
    (
        "tenant:catalogue:read",
        "catalogue",
        "View published catalogue and own tenant commercial overrides",
    ),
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
            "organization:branches:read",
            "organization:departments:read",
            "organization:teams:read",
            "organization:teams:members_read",
            "organization:designations:read",
            "organization:settings:read",
            "organization:structure:read",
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
            "organization:branches:read",
            "organization:departments:read",
            "organization:teams:read",
            "organization:teams:members_read",
            "organization:designations:read",
            "organization:settings:read",
            "organization:structure:read",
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
            "tenant:service_accounts:read",
            "tenant:service_accounts:manage",
            "tenant:security:read",
            "tenant:security:manage",
            "tenant:deliveries:read",
            "tenant:deliveries:manage",
            "tenant:hr:read",
            "tenant:hr:manage",
            "tenant:hr:approve",
            "tenant:config:read",
            "tenant:config:update",
            "tenant:storage:read",
            "tenant:storage:write",
            "tenant:domains:manage",
            "tenant:catalogue:read",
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
