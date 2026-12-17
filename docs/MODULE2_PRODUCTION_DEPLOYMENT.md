# Module 2 Production Deployment & Operations Guide
## Identity, Authentication, Delivery Engine, OIDC & SAML 2.0 SSO

**Repository Root:** `d:\MY COMPANY\chats application`  
**Backend Working Directory:** `backend/`  
**Migration Head Revision:** `20260106_0010`

---

## 1. Required Infrastructure

| Component | Minimum Production Spec | Purpose |
|---|---|---|
| **Python Runtime** | Python 3.12+ | FastAPI backend API & Celery workers |
| **PostgreSQL + pgvector** | PostgreSQL 16+ (`pgcrypto`, `citext`, `vector`) | Persistent storage + `FORCE ROW LEVEL SECURITY` via non-superuser `ubp_app` |
| **Redis** | Redis 7.4+ (AOF persistence recommended) | Sliding-window rate limiting, JWKS cache, Celery broker/backend & worker heartbeat |
| **TLS Reverse Proxy / Ingress** | Nginx / Cloud ALB | Terminates HTTPS for API, OIDC redirects, SAML ACS/SLO callbacks |
| **Email Relay / HTTP API** | Authenticated TLS/STARTTLS SMTP or HTTPS Webhook | Verification, password reset, MFA, security & suspension notifications |
| **SMS Gateway (Optional/OTP)** | HTTPS SMS API Gateway | Phone OTP & critical security SMS alerts (`sandbox` disallowed in prod) |

---

## 2. Production Environment Variables Template

Copy [.env.example](file:///d:/MY%20COMPANY/chats%20application/.env.example) and supply real production secrets via your secrets manager (never commit `.env` or plaintext secrets to Git).

```ini
# --- Core Application ---
APP_NAME="Universal Business Solutions Platform"
APP_ENV=production
APP_DEBUG=false
APP_VERSION=0.1.0
API_V1_PREFIX=/api/v1
LOG_LEVEL=INFO
LOG_FORMAT=json

# --- Cryptographic Keys (MANDATORY >= 32 chars, non-default) ---
JWT_SECRET_KEY=<REPLACE_WITH_64_BYTE_RANDOM_HEX_OR_BASE64>
JWT_PREVIOUS_SECRET_KEYS=<OPTIONAL_COMMA_SEPARATED_PREVIOUS_KEYS_FOR_ROTATION>
JWT_KEY_ID=v1
JWT_ISSUER=ubp-platform
JWT_AUDIENCE=ubp-api
JWT_ALGORITHM=HS256
JWT_ACCESS_TOKEN_EXPIRE_MINUTES=15
JWT_REFRESH_TOKEN_EXPIRE_DAYS=14
ENCRYPTION_MASTER_KEY=<REPLACE_WITH_32+_BYTE_HIGH_ENTROPY_SECRET>
CORS_ALLOWED_ORIGINS=https://app.example.com,https://admin.example.com

# --- PostgreSQL (Dual-Role: ubp_app runtime vs ubp_admin migrations) ---
DATABASE_URL=postgresql+asyncpg://ubp_app:<REPLACE_APP_DB_PASSWORD>@<PG_HOST>:5432/ubp_platform
DATABASE_MIGRATION_URL=postgresql+asyncpg://ubp_admin:<REPLACE_ADMIN_DB_PASSWORD>@<PG_HOST>:5432/ubp_platform
DATABASE_POOL_SIZE=20
DATABASE_MAX_OVERFLOW=20

# --- Redis & Celery ---
REDIS_URL=redis://<REDIS_HOST>:6379/0
CELERY_BROKER_URL=redis://<REDIS_HOST>:6379/1
CELERY_RESULT_BACKEND=redis://<REDIS_HOST>:6379/2

# --- Auth Rate Limiting & Proxy Trust ---
AUTH_RATE_LIMIT_ENABLED=true
AUTH_RATE_LIMIT_FAIL_MODE=fail_closed
TRUSTED_PROXY_CIDRS=<CIDR_OF_LOAD_BALANCER_OR_NGINX>

# --- Email Delivery (SMTP TLS/STARTTLS OR HTTPS Webhook) ---
EMAIL_PROVIDER_MODE=smtp
SMTP_HOST=<SMTP_RELAY_HOST>
SMTP_PORT=587
SMTP_USERNAME=<SMTP_USERNAME>
SMTP_PASSWORD=<SMTP_PASSWORD>
SMTP_USE_TLS=false
SMTP_STARTTLS=true
SMTP_TIMEOUT_SECONDS=10.0
SMTP_FROM_EMAIL=no-reply@example.com
SMTP_FROM_NAME="Universal Business Platform"
# Or for EMAIL_PROVIDER_MODE=http:
# EMAIL_HTTP_ENDPOINT=https://api.email-provider.example.com/v1/send
# EMAIL_HTTP_API_KEY=<EMAIL_API_KEY>

# --- SMS Delivery (HTTPS Webhook or disabled) ---
SMS_PROVIDER_MODE=disabled
SMS_HTTP_ENDPOINT=https://api.sms-provider.example.com/v1/messages
SMS_HTTP_API_KEY=<SMS_API_KEY>
SMS_SENDER_ID=UBP-AUTH
SMS_TIMEOUT_SECONDS=10.0

# --- Outbox & Retries ---
OUTBOX_MAX_RETRIES=5
OUTBOX_BASE_BACKOFF_SECONDS=30
OUTBOX_CLAIM_TTL_SECONDS=300
OUTBOX_BATCH_SIZE=25
DELIVERY_RATE_LIMIT_PER_MINUTE=60

# --- Enterprise SSO (OIDC & SAML 2.0) ---
SSO_PUBLIC_BASE_URL=https://api.example.com/api/v1
SSO_ALLOW_INSECURE_TEST_URLS=false
SSO_CLOCK_SKEW_SECONDS=120
OIDC_HTTP_TIMEOUT_SECONDS=10.0
JWKS_CACHE_TTL_SECONDS=3600

# --- Object Storage ---
S3_ENDPOINT_URL=https://<S3_ENDPOINT>
S3_ACCESS_KEY_ID=<S3_ACCESS_KEY>
S3_SECRET_ACCESS_KEY=<S3_SECRET_KEY>
S3_BUCKET_NAME=ubp-assets
S3_REGION=us-east-1
```

---

## 3. PostgreSQL Setup & Migrations

1. Bootstrap extensions, schemas, `ubp_app` (`NOSUPERUSER NOBYPASSRLS`), and default privileges using [init.sql](file:///d:/MY%20COMPANY/chats%20application/infrastructure/postgres/init.sql).
2. In staging/production, immediately replace the initial `ubp_app` password:
   ```sql
   ALTER ROLE ubp_app WITH PASSWORD '<STRONG_APP_ROLE_PASSWORD>';
   ```
3. Run Alembic migrations using the privileged migration URL (`DATABASE_MIGRATION_URL`):
   ```powershell
   cd backend
   alembic upgrade head
   alembic check
   ```
   Expected result: `20260106_0010 (head)` and `No new upgrade operations detected.`

---

## 4. Redis Setup

Redis hosts three logical databases (`0`: rate limits / JWKS cache / Celery heartbeat; `1`: Celery broker; `2`: Celery result backend). Configure Redis via [redis.conf](file:///d:/MY%20COMPANY/chats%20application/infrastructure/redis/redis.conf) with TLS/ACL password protection (`requirepass` / TLS) in multi-host production networks.

For Docker Compose local/staging bring-up:
```powershell
docker compose up -d postgres redis
```

---

## 5. Backend API Startup

From `backend/`:

```powershell
# Linux/macOS/Docker production (multiple workers behind TLS reverse proxy):
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 4 --proxy-headers

# Windows single/development server:
.\.venv\Scripts\uvicorn.exe app.main:app --host 0.0.0.0 --port 8000
```

Startup enforces `Settings.validate_production_security()` automatically and refuses to boot in `staging` or `production` if development defaults, missing TLS/HTTPS flags, or insecure SSO/SMS test toggles are active.

---

## 6. Celery Worker Startup (Notifications & Outbox)

Celery configuration in [celery_app.py](file:///d:/MY%20COMPANY/chats%20application/backend/app/infrastructure/celery_app.py) includes `app.modules.notifications.tasks`, enables `task_acks_late=True`, `task_reject_on_worker_lost=True`, `worker_prefetch_multiplier=1`, and soft/hard limits (`120s` / `180s`). Each task disposes loop-bound DB/Redis connections cleanly before task loop teardown and emits a 120s Redis worker heartbeat.

From `backend/`:

```powershell
# Linux/Docker worker (listen on notifications + platform queues):
celery -A app.infrastructure.celery_app:celery_app worker -Q notifications,default --concurrency=4 --loglevel=info

# Windows development/verification worker:
.\.venv\Scripts\celery.exe -A app.infrastructure.celery_app:celery_app worker -Q notifications,default --pool=solo --loglevel=info
```

---

## 7. Celery Beat Startup (Periodic Outbox Sweep, Retries & Stale-Claim Recovery)

Celery Beat triggers `app.modules.notifications.tasks.process_outbox_batch` every `15.0` seconds on queue `notifications` to drain `retry_scheduled` events after exponential backoff and reclaim crashed worker rows where `claimed_at < now - OUTBOX_CLAIM_TTL_SECONDS`. Run **exactly one** Beat scheduler instance:

```powershell
cd backend
celery -A app.infrastructure.celery_app:celery_app beat --loglevel=info
```

---

## 8. SMTP & HTTP Email Configuration

- **SMTP (`EMAIL_PROVIDER_MODE=smtp`)**: Production/staging enforces `SMTP_USE_TLS=true` (implicit TLS, typically port `465`) **or** `SMTP_STARTTLS=true` (explicit TLS, typically port `587`). Configure `SMTP_USERNAME`, `SMTP_PASSWORD`, and verified sender domain (`SMTP_FROM_EMAIL`).
- **HTTP Webhook (`EMAIL_PROVIDER_MODE=http`)**: Production/staging enforces `https://` for `EMAIL_HTTP_ENDPOINT` and `Authorization: Bearer <EMAIL_HTTP_API_KEY>`.
- **Per-Tenant / Runtime Providers**: Configured via `POST /api/v1/{internal,tenant}/security/deliveries/providers`; secrets (`secrets` JSON) are encrypted at rest using AES-256-GCM and redacted from all responses/logs.

---

## 9. SMS Configuration

- Set `SMS_PROVIDER_MODE=http` and configure HTTPS `SMS_HTTP_ENDPOINT`, `SMS_HTTP_API_KEY`, and registered `SMS_SENDER_ID`.
- `SMS_PROVIDER_MODE=sandbox` is strictly rejected in `staging`/`production`.
- Raw phone numbers and OTP values are encrypted in `payload.encrypted_context`, masked (`***4567`) in `core.delivery_attempts`, and purged from the outbox row immediately upon delivery.

---

## 10. OIDC Single Sign-On Configuration

1. Register an OAuth 2.0 / OIDC Confidential Client in your external IdP (Okta, Microsoft Entra ID, Google Workspace, Auth0).
2. Configure callback Redirect URI on the IdP:  
   `https://<FRONTEND_OR_CALLBACK_ORIGIN>/sso/callback` (matching `redirect_uri` passed to `GET /api/v1/auth/sso/oidc/{provider_id}/authorize`).
3. Create the provider via `POST /api/v1/internal/identity/providers` (internal) or `POST /api/v1/tenant/identity/providers` (tenant):
   - `protocol: "oidc"`
   - `issuer_url`: Exact HTTPS issuer matching `{issuer}/.well-known/openid-configuration` `issuer` field.
   - `client_id` & `client_secret`: Confidential client credentials (`client_secret` encrypted at rest with AES-256-GCM).
   - `provisioning_mode`: `"existing_only"` or `"jit_create"`.
   - `allowed_domains`, `default_role_id`, `attribute_mapping`.
4. Add verified domain routing (`POST .../providers/{id}/domains`) and explicit group-to-role mappings (`POST .../providers/{id}/role-mappings`).
5. **Security guarantees**: PKCE `S256`, CSRF `state`, `nonce` replay prevention, `RS*/ES*` signature allowlist, JWKS Redis caching with automatic rotation refresh on unknown `kid`, SSRF URL validation, and `platform_super_admin` escalation blocking.
6. **Secret rotation**: Call `PATCH .../providers/{id}` with the new `client_secret` during IdP overlap window.

---

## 11. SAML 2.0 Service Provider Configuration

1. Create the SAML provider via `POST /api/v1/{internal,tenant}/identity/providers` (`protocol: "saml"`):
   - Platform auto-generates an RSA-2048 X.509 SP signing keypair (`sp_private_key_encrypted` + `sp_certificate_pem`).
   - `sp_entity_id` defaults to `{SSO_PUBLIC_BASE_URL}/auth/sso/saml/{provider_id}/metadata` (override if required).
   - **ACS URL (HTTP-POST)**: `{SSO_PUBLIC_BASE_URL}/auth/sso/saml/acs/{provider_id}`.
   - **SLO URL (HTTP-POST)**: `{SSO_PUBLIC_BASE_URL}/auth/sso/saml/{provider_id}/slo`.
2. Download SP Metadata XML from `GET /api/v1/auth/sso/saml/{provider_id}/metadata` and upload to the corporate IdP.
3. Import IdP Metadata XML/URL (`POST .../providers/{id}/saml/import-metadata`) — protects against XXE/DTD injection and SSRF.
4. Configure attribute mapping (`email`, `full_name`) and domain/role mappings. Keep `allow_idp_initiated=false` unless required.
5. **Certificate rollover**:
   - **IdP cert rotation**: Upload the upcoming IdP X.509 cert via `POST .../providers/{id}/saml/certificates` (`is_primary=false`) alongside the current cert; ACS accepts both during cutover.
   - **SP keypair rotation**: Call `POST .../providers/{id}/saml/rotate-sp-keypair` and refresh SP metadata at the IdP.

---

## 12. Health Checks

| Endpoint | Auth | Checks | HTTP Codes |
|---|---|---|---|
| `GET /api/v1/health` | Public | API process liveness, version, environment | `200` |
| `GET /api/v1/health/ready` | Public | Live PostgreSQL (`SELECT 1`) + Redis (`PING`) | `200` ready / `503` degraded |
| `POST /api/v1/{internal,tenant}/identity/providers/{id}/health-check` | RBAC (`identity:idp:read` / `tenant:security:read`) | Probes OIDC discovery+JWKS or SAML X.509 cert expiry | `200` |
| `GET /api/v1/{internal,tenant}/security/deliveries/providers/health` | RBAC (`security:deliveries:read` / `tenant:deliveries:read`) | Tests SMTP/HTTP/SMS provider connectivity | `200` |

---

## 13. Operational Monitoring Metrics

`GET /api/v1/internal/security/monitoring/overview` (requires `security:events:read` and `security:deliveries:read`) returns aggregated, zero-secret/zero-PII operational telemetry:
- `database_status` & `redis_status`
- `celery_worker`: `status` (`healthy` / `offline` / `unknown` from Redis `ubp:sys:celery_heartbeat:notifications`), `worker_id`, `last_heartbeat_at`
- `outbox`: `pending`, `claimed`, `stale_claimed`, `retry_scheduled`, `delivered`, `dead_letter`, `failed_email_24h`, `failed_sms_24h`
- `sso_providers`: OIDC & SAML `total`, `healthy`, `unhealthy`
- `security_last_24h`: `total_events_24h`, `auth_failures_24h`, `lockouts_24h`, `critical_events_24h`

Alert recommendations:
- Trigger warning alert if `outbox.stale_claimed > 0`, `outbox.dead_letter > 0`, `sso_providers.*_unhealthy > 0`, or `celery_worker.status != "healthy"`.
- Trigger critical alert on `database_status != "ok"`, `redis_status != "ok"`, or spikes in `security_last_24h.critical_events_24h` / `lockouts_24h`.

---

## 14. Backup & Recovery Considerations

- **PostgreSQL**: Daily logical/PITR backups covering `core.*` (users, roles, sessions, IdP configs, outbox, delivery attempts, security events) with encrypted backup storage (`ENCRYPTION_MASTER_KEY` and `JWT_SECRET_KEY` must be backed up independently in KMS/Vault — rotating `ENCRYPTION_MASTER_KEY` without re-encrypting stored TOTP/IdP/outbox secrets invalidates encrypted columns).
- **Outbox Recovery**: Pending and retryable outbox records live durably in PostgreSQL `core.outbox_events`. If workers restart mid-flight, Beat sweeps and reclaims stale rows after `OUTBOX_CLAIM_TTL_SECONDS`. Dead-lettered rows (`dead_letter`) can be inspected and re-queued via `POST /api/v1/{internal,tenant}/security/deliveries/{outbox_event_id}/retry`.

---

## 15. Troubleshooting

| Symptom | Likely Cause | Resolution |
|---|---|---|
| Startup fails with `ValueError` | Insecure default secrets or missing TLS/HTTPS in staging/prod | Check `JWT_SECRET_KEY`, `ENCRYPTION_MASTER_KEY`, DB/S3 passwords, `SMTP_USE_TLS`/`SMTP_STARTTLS`, `SMS_HTTP_ENDPOINT`, `SSO_PUBLIC_BASE_URL` |
| Emails stay `pending` | Celery worker/Beat not running on `-Q notifications` | Start Celery worker & Beat with `-Q notifications`; inspect `GET /internal/security/monitoring/overview` |
| Deliveries immediately enter `dead_letter` | `auth_error` (bad SMTP/API creds) or `permanent` (refused recipient / missing URL) | Check `GET /deliveries/{id}/attempts` `error_classification`; fix credentials and POST `/{id}/retry` |
| OIDC callback returns `502` | External IdP discovery/JWKS/token endpoint unreachable or TLS failure | Check IdP connectivity, `issuer_url`, firewall egress, and `POST .../health-check` |
| SAML ACS returns `401`/`403` | Clock skew, expired/untrusted cert, `allow_idp_initiated=false`, or assertion replay | Check clock sync (`SSO_CLOCK_SKEW_SECONDS`), upload current IdP cert, verify Audience/Destination |

---

## 16. Production Security Checklist

- [ ] `APP_ENV=production`, `APP_DEBUG=false`, `LOG_FORMAT=json`
- [ ] `JWT_SECRET_KEY` and `ENCRYPTION_MASTER_KEY` generated cleanly (>= 32 high-entropy chars) in KMS/Vault
- [ ] Runtime DB connects as `ubp_app` (`NOSUPERUSER NOBYPASSRLS`); `ubp_admin` used strictly for Alembic migrations
- [ ] `AUTH_RATE_LIMIT_ENABLED=true` with explicit `TRUSTED_PROXY_CIDRS` matching edge proxy IPs
- [ ] `SMTP_USE_TLS=true` or `SMTP_STARTTLS=true` (or `https://` for HTTP email/SMS adapters); `SMS_PROVIDER_MODE != sandbox`
- [ ] `SSO_ALLOW_INSECURE_TEST_URLS=false` and `SSO_PUBLIC_BASE_URL=https://...`
- [ ] Celery worker + single Celery Beat running with `-Q notifications`
- [ ] `.env` files, keys, and certs excluded from Git (only `.env.example` committed)
