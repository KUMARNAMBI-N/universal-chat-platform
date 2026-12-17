# Module 5 — Client Management Security & Access Control

## 1. PostgreSQL FORCE ROW LEVEL SECURITY

- Internal client tables carry `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY` (`internal_client_plane_isolation`: `COALESCE(current_setting('app.current_scope', true), '') <> 'tenant'`).
- Tenant-plane connections (`scope='tenant'`) running under `ubp_app` (`NOBYPASSRLS`) see zero rows in `erp.clients` and sensitive child tables.

## 2. Granular RBAC Permissions (26 Permissions)

Seeded in `app.modules.identity.seeder.PERMISSION_CATALOG`:
`clients:read`, `clients:create`, `clients:update`, `clients:delete`, `clients:archive`, `clients:activate`, `clients:suspend`, `clients:close`, `clients:assign`, `clients:merge`, `clients:export`, `clients:import`, `clients:contacts:read`, `clients:contacts:write`, `clients:documents:read`, `clients:documents:write`, `clients:documents:verify`, `clients:communications:read`, `clients:communications:write`, `clients:notes:read`, `clients:notes:private_read`, `clients:health:read`, `clients:financial_summary:read`, `clients:reports:read`, `clients:settings:manage`, `clients:approvals:manage`.

## 3. Sensitive Controls

- **Private Notes**: `visibility='private_internal'` notes are filtered out unless the caller holds `clients:notes:private_read`.
- **Restricted Documents**: `access_level='restricted'` download URLs require `clients:documents:verify`; S3 keys use `build_erp_storage_key` and short-lived SigV4 presigned URLs.
- **Financial Summaries**: `GET /{client_id}/summaries?include_financial=true` requires `clients:financial_summary:read`.
- **CSV Export PII**: `GET /data/export-csv` redacts `primary_email` and `primary_phone` to `[REDACTED]` unless `include_pii=true` with `clients:contacts:read` + `clients:financial_summary:read`.
- **Separation of Duties**: Both service logic and `ck_client_approval_sod` prevent self-approval.
- **Active Employee Validation**: Terminated/inactive employees are rejected from client ownership and account team assignment.
