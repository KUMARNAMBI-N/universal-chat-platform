# API Standards & Architecture

## 1. Versioning & URL Namespaces

All APIs are versioned via URL path prefix (`/api/v1`) and strictly partitioned by access plane:

| Prefix | Plane | Audience | Auth Mechanism |
| :--- | :--- | :--- | :--- |
| `/api/v1/health` | Infrastructure | Load balancers, k8s/Docker probes | None (read-only liveness/readiness) |
| `/api/v1/auth/*` | Shared Core | All authenticated users | Credentials / Refresh Token |
| `/api/v1/internal/*` | Plane 1 (Internal ERP) | Internal company employees only | JWT (`scope=internal`) + Internal RBAC |
| `/api/v1/tenant/*` | Plane 2 & 3 (Tenant Admin/Engine) | Authorized internal engineers & tenant admins | JWT + Verified Tenant Membership + Tenant RBAC |
| `/api/v1/public/*` | Plane 3 (Client Public Runtime) | End-users, websites, chat widgets | Domain/Publishable Key + Rate Limit (never exposes ERP data) |
| `/api/v1/webhooks/*` | Integrations | External providers (Stripe, WhatsApp, etc.) | HMAC Signature Verification + Idempotency |

## 2. REST Conventions

- **Resources**: Plural lowercase kebab-case nouns (`/api/v1/internal/tenants`, `/api/v1/tenant/knowledge-bases`).
- **HTTP Methods**:
  - `GET`: Safe, idempotent reads.
  - `POST`: Resource creation or non-idempotent actions (e.g., `/publish`).
  - `PATCH`: Partial updates (preferred over `PUT`).
  - `DELETE`: Soft delete by default; returns `204 No Content`.
- **Content Type**: `application/json; charset=utf-8` (except file uploads using `multipart/form-data` or S3 presigned URLs).

## 3. Standard Response Envelope

### Success (Single Resource)
```json
{
  "data": {
    "id": "019412a8-7c1b-7d1e-8a3f-1b2c3d4e5f6a",
    "slug": "acme-corp",
    "name": "Acme Corporation"
  },
  "meta": {
    "request_id": "req_019412a8..."
  }
}
```

### Success (Paginated Collection)
Supports cursor pagination (default for large/mutable streams) and page/page_size pagination (for ERP data tables):
```json
{
  "data": [ ... ],
  "pagination": {
    "page": 1,
    "page_size": 25,
    "total_items": 142,
    "total_pages": 6
  },
  "meta": {
    "request_id": "req_019412a8..."
  }
}
```

### Error Format (RFC 7807 Inspired)
```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Request validation failed.",
    "details": [
      { "field": "slug", "message": "Must contain only lowercase alphanumeric characters and hyphens." }
    ],
    "request_id": "req_019412a8..."
  }
}
```

## 4. Filtering, Sorting & Search

- **Filtering**: Explicit whitelisted query params per endpoint (`?status=active&plan_tier=enterprise`). Never pass raw user query strings to ORM expressions.
- **Sorting**: `?sort=-created_at,name` validated against an explicit allowlist of sortable columns per endpoint.
- **Search**: `?q=acme` using parameterized `ILIKE` or PostgreSQL `tsvector` full-text search.

## 5. Tenant Resolution Rule

> [!CAUTION]
> **Never trust a tenant identifier supplied by the frontend blindly.**

- For authenticated requests, the active tenant is resolved from the cryptographically signed JWT claim (or verified against the user's `user_roles` membership table when switching tenants via `X-Tenant-ID` header — the server rejects any `X-Tenant-ID` the authenticated principal is not authorized to access).
- For public client endpoints, tenant context is resolved from the verified `Host` header (mapped in `core.tenant_domains`) or a scoped publishable key bound to a single `tenant_id`.

## 6. Rate Limiting, Idempotency & Webhooks

- **Rate Limiting**: Redis-backed sliding window limiter keyed by `(ip, route)` for public endpoints and `(tenant_id, actor_id, route)` for authenticated endpoints. Returns `429 Too Many Requests` with `Retry-After`.
- **Idempotency**: Mutating endpoints with financial or provisioning side effects accept `Idempotency-Key: <uuid>`. Responses are cached in Redis/PostgreSQL for 24 hours keyed by `(tenant_id, endpoint, idempotency_key)`.
- **Webhooks**:
  - Inbound: Verify HMAC-SHA256 signature and timestamp skew (`<= 5 minutes`) before enqueueing to Celery.
  - Outbound: Signed with per-endpoint secret (`X-Platform-Signature`, `X-Platform-Timestamp`), retried with exponential backoff up to 7 attempts, with delivery logs stored for debugging.
