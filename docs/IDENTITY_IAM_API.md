# Identity, Authentication & Access Management (Module 2 — Backend)

## 1. Architecture & Dual-Plane Boundaries

Module 2 governs identity, authentication, session management, MFA, RBAC, machine-to-machine API keys, security policies, and structured security event logging across two strictly separated planes:
- **Plane 1 — Internal ERP (`/api/v1/internal/identity/*`, `/api/v1/internal/security/*`, `/api/v1/internal/{users,roles,permissions}`)**: Managed by internal platform accounts (`account_type = 'internal'`). Never accessible to tenant-scoped JWTs or tenant API keys.
- **Plane 2 — Client Tenant Runtime (`/api/v1/tenant/identity/*`, `/api/v1/tenant/security/*`)**: Strictly bound to the server-verified `tenant_id` in the JWT/API key and enforced at the database layer via PostgreSQL `FORCE ROW LEVEL SECURITY` under the non-superuser `ubp_app` (`NOBYPASSRLS`) role.
- **Tenant users and tenant roles can never receive internal platform permissions** (`create_role`, `update_role`, `assign_role`, and `ServiceAccountService` reject any non-`tenant:` permission on tenant-scoped entities).

## 2. Authentication, Token & Session Lifecycle

- **Password Hashing & Policy**: Argon2id hashing (`argon2-cffi`). Configurable `core.security_policies` enforces minimum length, character classes, password history (`core.password_history`), failed-login lockout thresholds, and lockout duration.
- **JWT Access Tokens**: Short-lived signed tokens carrying `sub`, `scope`, `tid` (for tenant), `sid` (session ID), `roles`, `jti`, `iss`, `aud`, `iat`, `exp`, and header `kid`. Supports zero-downtime key rotation via `JWT_PREVIOUS_SECRET_KEYS`.
- **Session-Bound Validation**: Every authenticated request validates `sid` against `core.user_sessions` (`revoked_at IS NULL`, `rotated_at IS NULL`, `expires_at > now()`) and verifies the user account is active.
- **Refresh Token Rotation & Reuse Detection**: Opaque tokens stored as SHA-256 hashes in `core.user_sessions`. Rotating a refresh token invalidates the parent session; replaying a rotated/revoked token revokes the entire `token_family_id` and logs a `critical` security event.
- **Concurrent Session Cap**: Enforces `max_concurrent_sessions` from `core.security_policies` by revoking the oldest excess session on new logins.
- **Credential & Lifecycle Revocation**: `change-password` revokes all *other* sessions; `reset-password`, `suspend`, `deactivate`, `archive`, and admin MFA reset revoke *all* active sessions immediately.

## 3. Multi-Factor Authentication (TOTP & Recovery Codes)

- **RFC 6238 TOTP**: 160-bit Base32 secret encrypted at rest with **AES-256-GCM** (`v1:` prefix, random 96-bit nonce) derived from `ENCRYPTION_MASTER_KEY`.
- **Replay Prevention**: `core.user_mfa_methods.last_used_step` prevents reusing a TOTP code within the same 30-second window.
- **Recovery Codes**: 10 single-use codes (`XXXX-XXXX`) generated on activation/regeneration and stored exclusively as SHA-256 hashes in `core.user_mfa_recovery_codes`.
- **Login Challenge Flow**: When `user.mfa_enabled = True`, `POST /api/v1/auth/login` returns `{ "mfa_required": true, "mfa_challenge_token": "..." }` (5-minute signed token, no session issued) until `POST /api/v1/auth/mfa/challenge` succeeds.
- **Rate Limiting**: MFA setup verification and login challenges are rate-limited via Redis sliding-window Lua buckets (`auth_mfa_ip_limit`, `auth_mfa_user_limit`).

## 4. Transactional Outbox, Email & SMS Delivery Engine

- **Transactional Outbox (`core.outbox_events` & `core.delivery_attempts`)**: Business actions (verification, password reset, passwordless login, suspension, password changes, MFA state changes) enqueue notifications inside the same database transaction with an encrypted `payload.encrypted_context` (AES-256-GCM) and sanitized `payload.safe_metadata`. Upon successful delivery, `encrypted_context` is immediately purged.
- **Worker Processing & Resilience (`app.modules.notifications.tasks`)**: Celery tasks (`process_outbox_batch`, `deliver_outbox_event`, `worker_health_ping` passing only event IDs) and `OutboxDeliveryService` perform `FOR UPDATE SKIP LOCKED` claiming, crash stale-claim recovery (`claimed_at < now - OUTBOX_CLAIM_TTL_SECONDS`), exponential backoff retries (`retry_scheduled`), classification-aware permanent/auth dead-lettering (`dead_letter`), idempotency key deduplication (`uq_outbox_events_idempotency_key`), and Redis delivery rate limiting.
- **Provider Abstractions**:
  - **Email (`EmailProvider`)**: `SMTPEmailProvider` (`aiosmtplib`), `HTTPEmailProvider` (webhook API adapter), and `DisabledEmailProvider`.
  - **SMS (`SMSProvider`)**: `HTTPSMSProvider`, `SandboxSMSProvider` (blocked in `staging`/`production`), and `DisabledSMSProvider`.
- **Templates (`app.modules.notifications.templates`)**: HTML-escaped and plain-text templates (`v1`, `en`, branding) covering `email_verification`, `password_reset`, `passwordless_login`, `mfa_challenge`, `new_login`, `suspicious_login`, `account_suspended`, `account_recovery`, and `security_change`, plus `sms_otp` and `sms_security_alert`.

## 4B. Enterprise SSO (OIDC & SAML 2.0)

- **OIDC Relying Party (`app.modules.identity.sso_oidc`)**: Full discovery (`.well-known/openid-configuration`), Redis-backed JWKS caching with automatic key rotation refresh, single-use `SSOAuthTransaction` (`state`, `nonce`, AES-256-GCM encrypted PKCE `S256` verifier), and strict `PyJWT` verification (`RS*/ES*`, `iss`, `aud`, `azp`, `exp`, `iat`, `nbf`, `sub`, `nonce`).
- **SAML 2.0 Service Provider (`app.modules.identity.sso_saml`)**:
  - SP & IdP XML metadata generation and SSRF-safe import (`validate_external_url`).
  - Zero-downtime X.509 certificate rollover (`idp_certificates` + `rotate-sp-keypair`).
  - XXE-safe XML parsing (`defusedxml` + hardened `lxml.etree.XMLParser` blocking DTD/ENTITY declarations) and XSW-safe XML signature verification (`signxml` verifying strictly against trusted certificates and reading claims only from verified `signed_xml` with unique XML `ID` checks).
  - SP-initiated (`AuthnRequest`) and gated IdP-initiated flows, strict `Issuer`/`Destination`/`AudienceRestriction`/`Recipient`/`Conditions` checks, assertion replay prevention (`core.sso_replay_cache`), and Single Logout (`SLO`).
- **Unified SSO & Privilege Protection (`app.modules.identity.sso_unified`)**: Domain discovery (`SSODomainMapping`), `existing_only` vs `jit_create` provisioning, domain allowlists, default roles, explicit `SSORoleMapping` rules (blocking `platform_super_admin` and cross-scope elevation), and lockout-safe external identity unlinking (`has_usable_password` check).

## 5. Service Accounts & API Keys

- **Machine-to-Machine Identity**: `core.service_accounts` and `core.api_keys` (both protected by `FORCE ROW LEVEL SECURITY` for tenant scope).
- **Hash-Only Storage**: API keys (`ubp_int_<hex>.<secret>` or `ubp_tnt_<hex>.<secret>`) are displayed once at creation/rotation and stored exclusively as SHA-256 hashes (`key_hash`) with `key_prefix`.
- **Authentication & Isolation**: `X-API-Key` header is validated via `authenticate_api_key` (checks revocation, expiration, active service account, active tenant, `X-Tenant-ID` match, Redis per-key rate limit, and updates `last_used_at`).

## 6. API Inventory

### Public & Authenticated Auth (`/api/v1/auth`)
- `POST /login`, `POST /refresh`, `POST /logout`, `GET /me`
- `POST /change-password`, `POST /forgot-password`, `POST /reset-password`
- `POST /verify-email`, `POST /resend-verification`
- `POST /passwordless/request`, `POST /passwordless/verify`
- `POST /mfa/enroll`, `POST /mfa/verify-setup`, `POST /mfa/challenge`, `GET /mfa/methods`, `POST /mfa/disable`, `POST /mfa/recovery-codes/regenerate`
- `GET /sessions`, `DELETE /sessions/{session_id}`
- `GET /external-identities`, `POST /external-identities/link`, `DELETE /external-identities/{link_id}`
- `POST /sso/discover`, `GET /sso/oidc/{provider_id}/authorize`, `POST /sso/oidc/callback`, `GET /sso/saml/{provider_id}/metadata`, `GET /sso/saml/{provider_id}/authorize`, `POST /sso/saml/acs/{provider_id}`, `POST /sso/saml/{provider_id}/slo`
- `GET /api-key/whoami`

### Internal Identity & Security (`/api/v1/internal`)
- Legacy/Phase 1 preserved: `GET /permissions`, `GET|POST /roles`, `PATCH|DELETE /roles/{id}`, `GET|POST /users`, `POST /users/{id}/{activate,suspend}`, `POST /users/{id}/roles`, `DELETE /users/{id}/roles/{role_id}`
- `/identity`: `GET /users` (paginated/searchable), `GET|PATCH /users/{id}`, `POST /users/{id}/{deactivate,reactivate,archive}`, `GET /users/{id}/sessions`, `DELETE /users/{id}/sessions/{session_id}`, `POST /users/{id}/mfa/reset`, `GET|POST /providers`, `PATCH /providers/{id}`, `POST /providers/{id}/{disable,enable,health-check}`, `POST /providers/{id}/saml/{import-metadata,certificates,rotate-sp-keypair}`, `GET|POST /providers/{id}/{domains,role-mappings}`
- `/security`: `GET|POST /service-accounts`, `POST /service-accounts/{id}/revoke`, `GET|POST /service-accounts/{id}/api-keys`, `POST /api-keys/{id}/{rotate,revoke}`, `GET|PUT /policies`, `GET /events`, `GET /monitoring/overview`
- `/security/deliveries`: `GET ""`, `GET /stats`, `GET|POST /providers`, `GET /providers/health`, `POST /process`, `GET /{outbox_event_id}/attempts`, `POST /{outbox_event_id}/retry`

### Tenant Identity & Security (`/api/v1/tenant` — RLS-Isolated)
- `/identity`: `GET|POST /roles`, `PATCH /roles/{id}`, `POST /users/{id}/roles`, `GET|POST /providers`, `PATCH /providers/{id}`, `POST /providers/{id}/{disable,enable,health-check}`, `POST /providers/{id}/saml/{import-metadata,certificates,rotate-sp-keypair}`, `GET|POST /providers/{id}/{domains,role-mappings}`
- `/security`: `GET|POST /service-accounts`, `POST /service-accounts/{id}/api-keys`, `POST /api-keys/{id}/{rotate,revoke}`, `GET|PUT /policies`, `GET /events`
- `/security/deliveries`: `GET ""`, `GET /stats`, `POST /providers`, `POST /{outbox_event_id}/retry`

## 7. Security Events & Secret Redaction

`core.security_events` records authentication, lockout, password, MFA, session, RBAC, IdP, SSO, policy, and API key events. Every payload passes through `redact_sensitive_dict`, replacing any key containing `password`, `secret`, `token`, `otp`, `totp`, `recovery_code`, `api_key`, `authorization`, or `private_key` with `[REDACTED]`.

## 8. Configuration & Environment Variables

- `JWT_SECRET_KEY`, `JWT_PREVIOUS_SECRET_KEYS`, `JWT_KEY_ID`, `JWT_ISSUER`, `JWT_AUDIENCE`, `JWT_ALGORITHM`
- `ENCRYPTION_MASTER_KEY` (required non-default >= 32 chars in `staging`/`production`)
- `EMAIL_PROVIDER_MODE`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_USE_TLS`, `SMTP_STARTTLS`, `SMTP_TIMEOUT_SECONDS`, `SMTP_FROM_EMAIL`, `SMTP_FROM_NAME`, `EMAIL_HTTP_ENDPOINT`, `EMAIL_HTTP_API_KEY`
- `SMS_PROVIDER_MODE`, `SMS_HTTP_ENDPOINT`, `SMS_HTTP_API_KEY`, `SMS_SENDER_ID`, `SMS_TIMEOUT_SECONDS`
- `OUTBOX_MAX_RETRIES`, `OUTBOX_BASE_BACKOFF_SECONDS`, `OUTBOX_CLAIM_TTL_SECONDS`, `OUTBOX_BATCH_SIZE`, `DELIVERY_RATE_LIMIT_PER_MINUTE`
- `SSO_PUBLIC_BASE_URL`, `SSO_ALLOW_INSECURE_TEST_URLS`, `OIDC_HTTP_TIMEOUT_SECONDS`, `SSO_CLOCK_SKEW_SECONDS`
- `AUTH_MFA_IP_LIMIT`, `AUTH_MFA_USER_LIMIT`, `AUTH_MFA_WINDOW_SECONDS`
- `AUTH_VERIFY_RESEND_IP_LIMIT`, `AUTH_VERIFY_RESEND_EMAIL_LIMIT`, `AUTH_VERIFY_RESEND_WINDOW_SECONDS`

## 9. Deployment Dependencies & Runbook

- See [MODULE2_PRODUCTION_DEPLOYMENT.md](file:///d:/MY%20COMPANY/chats%20application/docs/MODULE2_PRODUCTION_DEPLOYMENT.md) for infrastructure setup, worker/Beat startup, SMTP/SMS/OIDC/SAML configuration, health checks, monitoring, backup/recovery, and production checklists.
- Live production email/SMS delivery requires configuring an external SMTP relay or HTTP email/SMS gateway credentials and running the Celery notifications worker and Beat scheduler against the `notifications` queue.
- Live third-party OIDC/SAML enterprise IdP logins require network connectivity and tenant/internal IdP metadata configuration in the target environment (`SSO_ALLOW_INSECURE_TEST_URLS=false` is enforced in `staging`/`production`).
