# Module 4 — Internal CRM Deployment & Operations

## 1. Database Migration

Apply the Module 4 schema migration (`20260108_0012_module4_complete_internal_crm`) using the `ubp_admin` migration role:

```powershell
cd backend
$env:DATABASE_MIGRATION_URL = "postgresql+asyncpg://ubp_admin:<password>@<host>:5432/ubp_platform"
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\alembic.exe check
```

Verify that `ubp_app` remains a non-superuser role with `NOBYPASSRLS` so `FORCE ROW LEVEL SECURITY` on `erp.crm_*` tables is enforced.

## 2. Background Workers (Celery)

Module 4 registers `app.modules.crm.tasks` in `app.infrastructure.celery_app`. Start the worker and Beat scheduler alongside the existing notification queue:

```powershell
cd backend
.\.venv\Scripts\celery.exe -A app.infrastructure.celery_app worker --loglevel=info
.\.venv\Scripts\celery.exe -A app.infrastructure.celery_app beat --loglevel=info
```

## 3. External Provider Configuration

- **Email Delivery**: CRM outbound emails enqueue to `core.outbox_events` and use the Module 2 SMTP/HTTP notification worker configuration.
- **FX & Calendar Providers**: `ControlledTestExchangeRateProvider` and `ControlledTestCalendarProvider` operate deterministically out-of-the-box for staging/testing. Replace or inject live Google/Microsoft OAuth and FX adapters via `crm/ports.py` when production provider credentials are provisioned.
- **Public Lead Capture Rate Limiting**: Requires Redis (`REDIS_URL`) to enforce burst limits on `POST /api/v1/public/crm/leads/capture`.

