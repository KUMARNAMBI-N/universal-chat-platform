# Module 6 — Client Onboarding & Tenant Provisioning Database Schema

## 1. Migration

- Revision: `20260110_0014` (`20260110_0014_module_6_client_onboarding_and_tenant_.py`, revises `20260109_0013`).

## 2. Extended Tables (`core` schema)

- `core.tenants`: `tenant_number`, `display_name`, `tenant_type`, `provisioning_state`, `erp_client_id` (FK `erp.clients.id`), `parent_tenant_id` (self-FK + `trg_prevent_tenant_hierarchy_cycle` trigger), `region`, `timezone`, `language`, `base_currency`, `owner_user_id`, `created_by`, `suspended_at`, `deactivated_at`, `metadata_json`.
- `core.tenant_domains`: `domain_type`, `verification_token`, `verification_method`, `verified_at`, `ssl_provider`, `ssl_expires_at`.

## 3. New Tables (`core` schema)

- `core.tenant_provisioning_requests`, `core.tenant_provisioning_steps`, `core.tenant_lifecycle_history`, `core.tenant_deletion_requests`.
- RLS-Protected (`TenantOwnedMixin` + `FORCE ROW LEVEL SECURITY`): `core.tenant_configuration_versions`, `core.tenant_entitlements`, `core.tenant_resource_allocations`, `core.tenant_storage_objects`, `core.tenant_membership_history`.
