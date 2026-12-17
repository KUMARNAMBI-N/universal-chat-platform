# Module 6 — Client Onboarding & Tenant Provisioning Security

## 1. PostgreSQL FORCE ROW LEVEL SECURITY

- Runtime connections use `ubp_app` (`NOBYPASSRLS`) with transaction-local `apply_tenant_rls_context` (`app.current_scope` + `app.current_tenant_id`).
- `core.tenant_configuration_versions`, `core.tenant_entitlements`, `core.tenant_resource_allocations`, `core.tenant_storage_objects`, and `core.tenant_membership_history` enforce `FORCE ROW LEVEL SECURITY` (`tenant_isolation_policy`).
- Tenant B cannot query or download Tenant A's records or S3 objects (`tenants/{tenant_id}/...`).

## 2. Operator & Lifecycle Separation

- Internal platform operators never automatically receive `tenant_admin` memberships.
- Suspending or deactivating a tenant immediately revokes active `core.user_sessions` for that tenant.
- Tenant deletion enforces legal-hold checks (`409` if `legal_hold=true`) and configurable retention windows.
