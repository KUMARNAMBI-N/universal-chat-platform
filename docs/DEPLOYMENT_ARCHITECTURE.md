# Deployment & Infrastructure Architecture

## 1. Environments

| Environment | Purpose | Infrastructure |
| :--- | :--- | :--- |
| **Local Development** | Engineer workstations | Docker Compose (`postgres`+`pgvector`, `redis`, `minio`, `backend`, `worker`, `frontend`, `nginx`) |
| **Staging** | Pre-release QA, migration dry-runs, E2E Playwright runs | Managed PostgreSQL, Managed Redis, S3 bucket, Containerized API/Workers, CDN |
| **Production** | Live internal ERP + Client Solutions | Multi-AZ PostgreSQL (with automated PITR backups & read replica), Redis Cluster, S3 + CloudFront/Cloudflare CDN, Auto-scaling API & Worker pools |

## 2. Container Topology

- **Nginx (`infrastructure/nginx/`)**: Terminates TLS (in prod or behind cloud LB), applies security headers, proxies `/api/*` to FastAPI (`backend:8000`), serves SPA assets for `admin-portal`, and routes custom client domains to published site buckets/runtime.
- **FastAPI API (`backend`)**: Stateless Uvicorn/Gunicorn workers; scales horizontally behind Nginx/ALB.
- **Celery Worker (`worker`) & Beat (`beat`)**: Dedicated queues (`default`, `ai_ingestion`, `workflows`, `publishing`, `notifications`) so heavy RAG ingestion never starves interactive notifications or webhooks.
- **PostgreSQL 16 + pgvector (`postgres`)**: Persistent volume, WAL archiving, daily logical + continuous PITR backups.
- **Redis 7 (`redis`)**: Celery broker, rate limiter, short-lived cache, distributed locks.
- **MinIO / S3 (`minio`)**: S3-compatible object storage for media assets, knowledge base documents, client exports, and published website bundles.

## 3. Custom Domains & SSL Strategy

1. Client configures a CNAME or A/ALIAS record pointing `www.clientdomain.com` to the platform ingress edge.
2. Platform verifies ownership via DNS TXT challenge stored in `core.tenant_domains`.
3. Automated TLS issuance via Cloudflare for SaaS (recommended in production) or ACME/Let's Encrypt via Caddy/Cert-Manager.
4. Rollbacks of both platform releases (blue/green or rolling container deploy) and client websites (atomic release pointer switch) complete in seconds.

## 4. CI/CD Pipeline

Defined in `.github/workflows/ci.yml`:
1. **Backend**: Ruff lint/format check -> Mypy typecheck -> Pytest unit & integration suite.
2. **Frontend**: ESLint -> TypeScript `tsc --noEmit` -> Vitest unit/component tests -> Vite production build.
3. **Security & Migrations** (CD stage): Container image scan -> Alembic migration dry-run -> Deploy to Staging -> Playwright smoke E2E -> Manual/automated promotion to Production.
