# Multi-Tenancy Architecture

## 1. Tenancy Model

The platform uses a **Pooled Database with PostgreSQL Row-Level Security (RLS)** as its default tenancy model, with clean abstractions to support **Siloed Databases** for regulated enterprise clients in the future.

| Layer | Isolation Mechanism |
| :--- | :--- |
| **PostgreSQL** | Mandatory `tenant_id` column + `FORCE ROW LEVEL SECURITY` + transaction-scoped `SET LOCAL app.current_tenant_id` |
| **Redis** | Mandatory key prefix `ubp:t:{tenant_id}:*` (internal keys use `ubp:sys:*`) |
| **S3 Object Storage** | Mandatory object prefix `tenants/{tenant_id}/{module}/{asset_id}` + short-lived presigned URLs |
| **Celery Workers** | Every tenant-scoped task accepts explicit `tenant_id` argument and binds RLS context before touching DB |
| **Vector Search (`pgvector`)** | Every `document_chunks` row carries `tenant_id` protected by RLS and explicit `WHERE tenant_id = :tid` filter |
| **Domains & Web** | Custom domains mapped in `core.tenant_domains`; cookies/storage isolated per origin |

## 2. Request Lifecycle & Tenant Context Resolution

```mermaid
sequenceDiagram
    participant Client
    participant FastAPI as FastAPI Middleware / Deps
    participant Auth as Auth & Membership Service
    participant DB as PostgreSQL (RLS)

    Client->>FastAPI: HTTP Request (JWT + optional X-Tenant-ID or Host)
    FastAPI->>Auth: Verify JWT signature & claims
    Auth->>Auth: Validate user membership in requested tenant
    alt Unauthorized Tenant
        Auth-->>Client: 403 Forbidden
    else Authorized
        FastAPI->>DB: BEGIN TRANSACTION
        FastAPI->>DB: SET LOCAL app.current_tenant_id = '<uuid>'
        FastAPI->>DB: Execute domain queries (RLS enforced)
        DB-->>FastAPI: Scoped rows only
        FastAPI->>DB: COMMIT (app.current_tenant_id auto-cleared)
        FastAPI-->>Client: 200 OK
    end
```

## 3. Guardrails Against Tenant Leakage

1. **Non-Bypassable DB Role**: Runtime app user (`ubp_app`) has `NOBYPASSRLS`. Even a developer bug omitting `.where(Model.tenant_id == tid)` cannot return another tenant's rows.
2. **No Frontend Trust**: `X-Tenant-ID` is treated solely as a *selector hint* for users belonging to multiple tenants (or internal engineers switching client workspaces); authorization against `core.user_roles` is always verified server-side.
3. **Zero Cross-Tenant Caching**: Cache decorators always include `tenant_id` in the cache key.
4. **Automated Isolation Tests**: Every tenant-owned table must have a Pytest integration test verifying Tenant A cannot read, update, or delete Tenant B's records.

## 4. Tenant Lifecycle

`provisioning` -> `active` -> `suspended` (blocks public & tenant logins, preserves data) -> `offboarding` (export window) -> `archived` / `purged`.
