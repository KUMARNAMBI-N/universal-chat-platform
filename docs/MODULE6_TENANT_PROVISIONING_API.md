# Module 6 — Client Onboarding & Tenant Provisioning API Reference

## 1. Internal Provisioning & Lifecycle (`/api/v1/internal/provisioning`)

- `POST /requests` (`provisioning:create`) — Create idempotent provisioning request for an approved Module 5 client.
- `GET /requests/{request_id}` (`provisioning:read`) — Retrieve request status and step execution details.
- `POST /requests/{request_id}/approve` (`provisioning:approve`) — Approve provisioning request.
- `POST /requests/{request_id}/execute` (`provisioning:execute`) — Execute or retry provisioning steps.
- `POST /requests/{request_id}/rollback` (`provisioning:recover`) — Compensate and roll back failed provisioning.
- `POST /tenants/{tenant_id}/lifecycle` (`tenants:lifecycle:manage`) — Transition tenant (`active`, `suspended`, `deactivation_pending`, `deactivated`, `deletion_pending`), revoking sessions on suspension/deactivation.
- `POST /tenants/{tenant_id}/domains/verify` (`tenants:domain:manage`) — Register custom/subdomain and run DNS + SSL verification.
- `PUT /tenants/{tenant_id}/entitlements` (`tenants:entitlements:manage`) — Update verified package entitlements.
- `PUT /tenants/{tenant_id}/quotas` (`tenants:resources:manage`) — Configure storage, API rate, job & user quotas.
- `POST /tenants/{tenant_id}/deletion-requests` (`tenants:deletion:request`) — Request controlled deletion with legal-hold & retention checks.
- `POST /deletion-requests/{deletion_id}/approve-execute` (`tenants:deletion:approve`) — Schedule or execute deletion after retention/legal-hold verification.
- `GET /monitoring` (`provisioning:read`) — Internal operational monitoring counts.

## 2. Tenant Runtime (`/api/v1/tenant/provisioning`)

All endpoints use `get_tenant_scoped_session` (`scope="tenant"` + `FORCE ROW LEVEL SECURITY`):
- `GET /config` (`tenant:config:read`), `POST /config` (`tenant:config:update`) — Versioned tenant configuration.
- `POST /storage/upload` (`tenant:storage:write`), `GET /storage/{object_id}/download` (`tenant:storage:read`) — Tenant-isolated S3 SigV4 presigned URLs (`tenants/{tenant_id}/...`) with quota enforcement.

## 3. Billing Webhook (`/api/v1/webhooks/billing`)

- `POST /subscription-events` — Processes `activated`, `upgraded`, `downgraded`, `suspended`, and `cancelled` subscription events.
