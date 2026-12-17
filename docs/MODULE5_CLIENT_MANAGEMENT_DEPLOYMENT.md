# Module 5 — Client Management Deployment & Operations

## 1. Database Migration

Apply migration `20260109_0013` using the `ubp_admin` role:

```powershell
cd backend
$env:DATABASE_MIGRATION_URL = "postgresql+asyncpg://ubp_admin:<password>@<host>:5432/ubp_platform"
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\alembic.exe check
```

## 2. Background Workers (Celery)

Module 5 registers `app.modules.clients.tasks` on queue `clients` in `app.infrastructure.celery_app`:
- `app.modules.clients.tasks.run_onboarding_and_renewal_reminders` (hourly)
- `app.modules.clients.tasks.run_dormancy_and_health_recalculation` (daily)
- `app.modules.clients.tasks.run_document_expiry_alerts`

Start worker & Beat:

```powershell
cd backend
.\.venv\Scripts\celery.exe -A app.infrastructure.celery_app worker --loglevel=info
.\.venv\Scripts\celery.exe -A app.infrastructure.celery_app beat --loglevel=info
```

## 3. Object Storage & External Boundaries

- Client documents require S3-compatible object storage (`S3_ENDPOINT_URL`, `S3_BUCKET_NAME`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`).
- Future Module 6, 7, 8, 9, 10, 13, and 24 integrations use controlled adapters in `clients/ports.py` until those modules are implemented.
