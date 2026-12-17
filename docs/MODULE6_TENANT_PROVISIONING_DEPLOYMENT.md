# Module 6 — Client Onboarding & Tenant Provisioning Deployment

1. Apply migration `20260110_0014`: `alembic upgrade head` + `alembic check`.
2. Start Celery worker & Beat for queue `provisioning` (`app.modules.tenant_provisioning.tasks`).
3. Configure live DNS/ACME SSL providers and S3 object storage credentials (`S3_*`) in production `.env`.
