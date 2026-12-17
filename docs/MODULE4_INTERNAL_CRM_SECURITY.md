# Module 4 — Internal CRM Security & Access Control

## 1. Dual-Plane Isolation & PostgreSQL FORCE RLS

- Internal CRM tables live in the `erp` schema and carry `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY` with policy `internal_crm_plane_isolation` requiring `current_setting('app.scope', true) = 'internal'`.
- Tenant-plane connections (`scope = 'tenant'`) running under the non-superuser `ubp_app` (`NOBYPASSRLS`) role see **zero rows** and cannot read or mutate internal CRM records.

## 2. Granular RBAC Permissions

In addition to Phase 2C permissions (`crm:leads:*`, `crm:prospects:*`, `crm:contacts:*`, `crm:pipelines:*`, `crm:opportunities:*`, `crm:activities:*`, `crm:reports:read`), Module 4 seeds 34 granular permissions in `app.modules.identity.seeder.PERMISSION_CATALOG`:

- Sensitive PII gating: `crm:contacts:sensitive_read` gates `GET /contacts/{contact_id}/sensitive` and unredacted CSV PII export (`GET /data/export-leads?include_sensitive=true`). Without this permission, CSV exports redact email and phone values to `[REDACTED]`.
- Financial gating: `crm:reports:financial_read` gates `GET /reports/financial`.
- Merge & scoring gating: `crm:prospects:merge`, `crm:contacts:merge`, `crm:leads:merge`, `crm:leads:scoring_manage`.
- Domain management: `crm:campaigns:*`, `crm:emails:*`, `crm:calendar:*`, `crm:territories:*`, `crm:teams:*`, `crm:targets:*`, `crm:forecasts:*`, `crm:commissions:*` (including separate `crm:commissions:approve` for period finalization), `crm:sequences:*`, `crm:currencies:*`, `crm:automation:*`, `crm:data:{import,export}`, `crm:audit:read`.

## 3. Secret Protection & Public Endpoint Hardening

- **OAuth Token Encryption**: `erp.crm_calendar_connections` stores `access_token_encrypted` and `refresh_token_encrypted` encrypted at rest with `encrypt_secret(..., settings)` (`sso_crypto`); tokens are never returned in API responses.
- **Public Lead Capture**: `POST /api/v1/public/crm/leads/capture` enforces Redis-backed rate limiting (`429` + `Retry-After`) per client IP and `company_code`, and returns only `{lead_number, captured: true}` to prevent internal ID or PII leakage.
- **Suppression Enforcement**: `erp.crm_suppression_list` blocks outbound CRM emails and sequence enrollments for opted-out, unsubscribed, hard-bounced, or spam-complained addresses.
- **Audit Trail**: Merges, scoring adjustments, stage transitions, close-date changes, commission finalizations, and CSV imports/exports emit structured audit events to `core.audit_logs`.

