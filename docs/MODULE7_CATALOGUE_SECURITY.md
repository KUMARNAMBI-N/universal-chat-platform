# Module 7 — Security, RBAC & Tenant Isolation

## Permissions (`app/modules/identity/seeder.py`)
- Internal: `catalogue:read`, `catalogue:create`, `catalogue:update`, `catalogue:delete`, `catalogue:approve`, `catalogue:publish`, `catalogue:archive`, `products:read`, `products:create`, `products:update`, `products:approve`, `products:publish`, `services:read`, `services:create`, `services:update`, `services:approve`, `services:publish`, `packages:manage`, `features:manage`, `pricing:read`, `pricing:manage`, `pricing:approve`, `pricebooks:manage`, `discounts:manage`, `catalogue:import`, `catalogue:export`, `catalogue:analytics:read`, `catalogue:cost:read`, `client_catalogue:manage`
- Tenant: `tenant:catalogue:read`

## Security Controls
- **Internal Cost Redaction**: `internal_cost_amount`, `internal_cost_currency`, and `supplier_ref` are stripped from product/service responses and CSV exports unless the caller holds `catalogue:cost:read`.
- **Separation of Duties**: Catalogue review approvals, pricing model approvals, price book approvals, discount approvals, and client commercial override approvals reject `actor_id == creator/requester`.
- **PostgreSQL `FORCE ROW LEVEL SECURITY`**: Enabled on `erp.client_catalogue_assignments` and `erp.client_commercial_overrides`, enforced under the `ubp_app` `NOBYPASSRLS` role.
- **Safe Rule Evaluation**: Declarative JSON condition evaluation (`eq`, `neq`, `in`, `not_in`, `gte`, `lte`, `contains`) — no arbitrary Python or SQL execution.
- **Storage Isolation**: Documents store metadata in PostgreSQL and issue short-lived S3 presigned URLs via `S3PresignedStorageClient` with traversal-safe `build_erp_storage_key`.
