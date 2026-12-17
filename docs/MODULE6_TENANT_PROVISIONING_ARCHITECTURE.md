# Module 6 — Client Onboarding & Tenant Provisioning Architecture

## 1. Domain Boundary

Module 6 (`backend/app/modules/tenant_provisioning/`) extends `backend/app/modules/tenants/` and `backend/app/modules/module_registry/` rather than creating a second competing tenant registry.

- **Module 5 → Module 6 Handoff**: Module 5 (`erp.clients`) owns the authoritative business client record. `Module6TenantProvisioningAdapter` implements `TenantProvisioningPort` so completing Module 5 onboarding creates a real `core.tenant_provisioning_requests` record (`M6-HANDOFF-*`).
- **Control Plane vs. Tenant Plane**: Provisioning requests, step logs, lifecycle history, and deletion requests are managed by internal platform operators (`scope="internal"`). Tenant configuration versions, entitlements, resource allocations, storage objects, domains, and memberships are isolated per tenant via PostgreSQL `FORCE ROW LEVEL SECURITY`.

## 2. Provisioning State Machine & Orchestration

- **Request States**: `requested → approved → provisioning → active` (with `failed → rolled_back` or retry recovery).
- **8-Step Idempotent Plan**: `create_tenant → init_config → init_roles → init_modules → init_domain → init_storage → init_security_policy → complete_checks`.
- **Restartability**: Completed steps are skipped on retry (`idempotency_key` per request & step) without duplicating `core.tenants`, `core.roles`, or `core.tenant_modules`.
