# Security Architecture

## 1. Security-by-Design Principles

1. **Zero Trust Between Planes**: Internal ERP endpoints (`/api/v1/internal/*`) and Client Runtime endpoints (`/api/v1/public/*`, `/api/v1/tenant/*`) enforce separate authentication dependencies and RBAC checks.
2. **Defense-in-Depth Tenant Isolation**: Application authorization + PostgreSQL Row-Level Security (`FORCE ROW LEVEL SECURITY`) + S3 tenant key prefixes + Redis key namespacing.
3. **Fail Closed**: Missing tenant context, expired tokens, unverified signatures, or unknown permissions always deny access.
4. **No Hardcoded Secrets**: All keys, DB passwords, JWT secrets, and third-party API credentials are injected via environment variables / secret managers (AWS Secrets Manager / Vault in production).

## 2. Authentication Architecture

- **Password Hashing**: Argon2id (via `argon2-cffi` / `pwdlib`), never MD5/SHA/plain bcrypt without proper cost.
- **Session Tokens**:
  - Short-lived JWT Access Token (15 minutes), signed with HS256 (dev) or RS256/EdDSA (production) containing `sub` (user ID), `scope` (`internal` | `tenant`), `tid` (optional active tenant ID), `jti`, `iat`, `exp`.
  - Rotating Refresh Token (7-30 days), stored hashed in PostgreSQL/Redis with family revocation on reuse detection.
- **MFA**: TOTP (RFC 6238) readiness for internal staff and tenant administrators.
- **API Keys**: Scoped, prefixed keys (`ubp_live_...`), stored as SHA-256 hashes, never displayed again after creation.

## 3. Authorization (RBAC + Scope)

- Permissions follow `<module>:<resource>:<action>` (e.g., `tenants:tenant:create`, `websites:page:publish`, `ai:bot:configure`).
- Roles are scoped to either `internal` (company staff) or `tenant` (client users).
- Platform Super-Admin impersonation of a tenant admin (for support) MUST be explicit, time-limited, and recorded in `core.audit_logs` with both `actor_id` and `impersonated_tenant_id`.

## 4. Encryption & Secrets Management

- **In Transit**: TLS 1.3 enforced at Nginx/CDN edge; HSTS enabled in production.
- **At Rest**: PostgreSQL volume encryption + S3 server-side encryption (SSE-S3 / SSE-KMS).
- **Application-Level Envelope Encryption**: Third-party OAuth tokens, LLM provider API keys, and webhook signing secrets are encrypted using AES-256-GCM before storage in PostgreSQL, with key rotation support via `key_version`.

## 5. AI & Website Builder Specific Security Controls

- **No Arbitrary AI-Generated SQL**: AI agents and chatbots never receive direct SQL execution privileges. All database access by AI tools goes through strictly typed, parameterized, tenant-scoped service methods with RBAC checks.
- **Prompt Injection Defense**: Separate system instructions from untrusted user/document context; enforce output schema validation; require explicit human-in-the-loop approval before any state-mutating or external-spending agent tool executes.
- **Untrusted Website/App Code Isolation**:
  - Website Builder stores structured component JSON trees, never executable Python/backend templates.
  - Any custom HTML/CSS/JS embeds authored for a client site are rendered strictly on the client's isolated domain (never on the internal admin domain) with strict Content-Security-Policy (CSP) and DOMPurify sanitization.

## 6. Audit Logging, Privacy & Governance

- **Immutable Audit Trail**: `core.audit_logs` records authentication events, role changes, tenant lifecycle events, secret rotations, and high-impact mutations with `actor_id`, `tenant_id`, `ip_address`, `request_id`, and structured diff metadata.
- **Privacy & Compliance**: Tenant data export (JSON/CSV bundle to presigned S3 archive) and right-to-erasure workflows (soft-delete + PII scrubbing + vector chunk deletion).
- **HTTP Security Headers**: Configured in Nginx and FastAPI middleware (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, strict CORS allowlist).
