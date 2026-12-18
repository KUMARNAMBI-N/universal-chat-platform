# Module 7 — Deployment & Operations

## Migrations
Run from `backend/`:
```powershell
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\alembic.exe check
```
Target revision: `20260111_0015`.

## Celery Worker & Beat
Module 7 registers `app.modules.catalogue.tasks` on the `catalogue` queue:
- `app.modules.catalogue.tasks.run_scheduled_catalogue_maintenance` (hourly): publishes approved catalogues whose `effective_from <= today` and archives expired price books (`effective_to < today`).
- `app.modules.catalogue.tasks.run_catalogue_completeness_audit` (daily): audits active products missing category assignment.

Start worker (including `catalogue` queue):
```powershell
.\.venv\Scripts\celery.exe -A app.infrastructure.celery_app:celery_app worker -Q default,notifications,hr,crm,clients,provisioning,catalogue --loglevel=info --pool=solo
```

## External Services Not Yet Production-Connected
- **S3 Object Storage**: Uses `S3PresignedStorageClient` with configured endpoint/bucket credentials; presigned URL generation is implemented and tested, while live S3/MinIO bucket upload/download requires production S3 credentials.
- **External FX Feed**: Uses `erp.crm_exchange_rates`; live external FX provider sync requires configuring a Module 4 `ExchangeRateProviderProtocol` adapter.
