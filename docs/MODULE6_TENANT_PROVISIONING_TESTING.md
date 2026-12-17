# Module 6 — Client Onboarding & Tenant Provisioning Testing

- `backend/tests/test_module6_provisioning_orchestration_lifecycle.py`: Tests Module 5 → Module 6 handoff, provisioning state machine, simulated step failure & idempotent retry, rollback, duplicate prevention, DNS/SSL verification, suspension/reactivation, legal-hold deletion blocking, monitoring, and RBAC.
- `backend/tests/test_module6_tenant_isolation_rls_storage_celery.py`: Tests multi-tenant isolation, versioned config, S3 storage key prefixing & quota enforcement, cross-tenant download denial, PostgreSQL `FORCE ROW LEVEL SECURITY` under `ubp_app`, billing subscription webhooks, and Celery task helpers.
