# Database Architecture

## 1. Engine & Extensions

- **Primary Database**: PostgreSQL 16+
- **Extensions**:
  - `pgcrypto` (UUID generation, cryptographic helpers)
  - `vector` (`pgvector` for high-dimensional embeddings and HNSW similarity search)
  - `citext` (case-insensitive emails, slugs, and domain names)

## 2. Logical Schema Organization

PostgreSQL schemas isolate tables by architectural plane and domain while retaining cross-table foreign keys and ACID transactions:

| Schema | Plane | Purpose |
| :--- | :--- | :--- |
| `core` | Shared Core | `tenants`, `tenant_domains`, `users`, `roles`, `permissions`, `role_permissions`, `user_roles`, `module_definitions`, `tenant_modules`, `audit_logs`, `outbox_events` |
| `erp` | Internal ERP | `companies`, `departments`, `employees`, `leads`, `clients`, `proposals`, `contracts`, `projects`, `milestones`, `tasks`, `services`, `invoices`, `payments`, `support_tickets` |
| `builder` | Solution Engine | `websites`, `pages`, `page_versions`, `cms_collections`, `cms_entries`, `custom_apps`, `app_forms`, `media_assets` |
| `commerce` | Client Runtime | `stores`, `products`, `product_variants`, `inventory_items`, `carts`, `orders`, `order_items`, `discounts` |
| `ai` | AI & Agents | `model_providers`, `bots`, `prompt_versions`, `knowledge_bases`, `documents`, `document_chunks` (`vector`), `conversations`, `messages`, `agents`, `agent_runs`, `ai_usage_ledger` |
| `automation` | Automation | `workflows`, `workflow_versions`, `workflow_runs`, `workflow_step_logs`, `integrations`, `webhooks`, `webhook_deliveries` |

## 3. Tenant Ownership Classification

Every table MUST be explicitly classified into one of three ownership categories. **Never blindly add `tenant_id` to global reference tables.**

1. **Global Reference / Control Tables (No `tenant_id`)**:
   - Examples: `core.permissions`, `core.module_definitions`, `core.tenants`, `erp.service_categories`.
   - Managed exclusively by platform super-admins or migrations.
2. **Internal ERP Tables (Platform-Internal, Optional `client_id`/`linked_tenant_id`)**:
   - Examples: `erp.employees`, `erp.leads`, `erp.projects`, `erp.invoices`.
   - Protected by `scope = 'internal'` RBAC and never accessible via client/public APIs.
3. **Tenant-Owned Tables (Mandatory `tenant_id UUID NOT NULL REFERENCES core.tenants(id)`)**:
   - Examples: `core.tenant_modules`, `builder.websites`, `commerce.orders`, `ai.bots`, `ai.document_chunks`, `automation.workflows`.
   - Protected by **PostgreSQL Row-Level Security (RLS)** in addition to application-layer scoping.

## 4. Row-Level Security (RLS) Strategy

Application-level `WHERE tenant_id = :id` filtering is necessary but **never sufficient** on its own.

- The application connects as a non-superuser PostgreSQL role (`app_user`) that does **not** have `BYPASSRLS`.
- Migrations run under a separate privileged role (`migration_user`).
- On every tenant-scoped request or background job, the session opens a transaction and executes:
  ```sql
  SELECT set_config('app.current_tenant_id', :tenant_id, true);
  SELECT set_config('app.current_scope', :scope, true);
  ```
  Because `is_local = true` (`SET LOCAL`), the setting automatically clears at transaction commit/rollback, preventing connection-pool tenant leakage.
- Every tenant-owned table enforces:
  ```sql
  ALTER TABLE <schema>.<table> ENABLE ROW LEVEL SECURITY;
  ALTER TABLE <schema>.<table> FORCE ROW LEVEL SECURITY;

  CREATE POLICY tenant_isolation_policy ON <schema>.<table>
      USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
      WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);
  ```
- If `app.current_tenant_id` is unset or empty, the policy evaluates to `NULL` (falsy) — **fail-closed by default**.

## 5. Conventions: Keys, Indexing, Audit, Soft Delete, Versioning

- **Primary Keys**: UUIDv7 (time-ordered UUIDs generated in application or PostgreSQL) to avoid B-tree index fragmentation while preventing enumerable integer IDs.
- **Foreign Keys**: Explicit `ON DELETE RESTRICT` by default; `CASCADE` only on owned child records (e.g., `document_chunks` -> `documents`).
- **Unique Constraints**: Tenant-scoped unique constraints always include `tenant_id` first, e.g. `UNIQUE (tenant_id, slug)`.
- **Indexing Strategy**:
  - Composite B-tree indexes lead with `tenant_id` (e.g., `(tenant_id, status, created_at DESC)`).
  - Partial indexes for soft-deleted tables: `WHERE deleted_at IS NULL`.
  - `pgvector` HNSW indexes on `ai.document_chunks(embedding vector_cosine_ops)` paired with tenant filtering (and partitioned by `tenant_id` or filtered iterative scans as volume grows).
- **Standard Audit Columns**: `created_at TIMESTAMPTZ NOT NULL DEFAULT now()`, `updated_at TIMESTAMPTZ NOT NULL DEFAULT now()`, `created_by UUID`, `updated_by UUID`.
- **Soft Deletion**: Applied to business entities (`tenants`, `users`, `clients`, `projects`, `websites`, `products`, `bots`) via `deleted_at TIMESTAMPTZ`. Immutable ledgers (`audit_logs`, `ai_usage_ledger`, `payments`) are append-only and never deleted.
- **Versioning**: Published artifacts (`page_versions`, `prompt_versions`, `workflow_versions`) use immutable version rows with `version_number INTEGER`, `is_published BOOLEAN`, and `published_at TIMESTAMPTZ` for atomic rollbacks.
- **Data Retention & Privacy**: Configurable retention windows per tenant (`core.tenants.settings`), scheduled archival/anonymization jobs, and cryptographic erasure for GDPR/right-to-be-forgotten requests.

## 6. Migration Strategy

- Managed via **Alembic** (`backend/migrations/`).
- Every migration must be reversible (`upgrade()` and `downgrade()`), idempotent where safe, and reviewed for lock impact (use `CREATE INDEX CONCURRENTLY` outside transactions for large production tables).
- CI validates migrations against a clean PostgreSQL + `pgvector` instance and verifies RLS policies via automated isolation tests.
