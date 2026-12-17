# Module 6 — Client Onboarding & Tenant Provisioning Integrations

- **Module 5 (Client Management)**: `Module6TenantProvisioningAdapter` implements `TenantProvisioningPort` (`clients/ports.py`), creating real `core.tenant_provisioning_requests` on onboarding handoff.
- **Module 2 (Identity & RBAC)**: `init_roles` step calls `seed_default_tenant_roles(session, tenant_id)`; `init_security_policy` creates tenant `core.security_policies`; suspension revokes `core.user_sessions`.
- **Module Registry & Entitlements**: `init_modules` activates `core.tenant_modules` strictly from verified `BillingEntitlementDTO` entitlements.
- **DNS, SSL & Billing Ports (`tenant_provisioning/ports.py`)**: `ControlledTestDNSProvider`, `ControlledTestSSLProvider`, and `DefaultBillingEntitlementAdapter` provide deterministic behavior until live DNS/ACME/Billing providers are configured.
