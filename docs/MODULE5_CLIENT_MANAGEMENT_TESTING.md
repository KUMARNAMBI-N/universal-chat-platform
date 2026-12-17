# Module 5 — Client Management Testing & Verification

## 1. Test Suites

- `backend/tests/test_module5_clients_master_lifecycle_crm.py` — Live PostgreSQL + Redis tests for client creation, collision-safe numbering, unique identifier rejection (`409`), optimistic concurrency (`409`), inactive employee rejection (`409`), CRM prospect/contact conversion, lifecycle transitions, archived client update protection, PostgreSQL hierarchy cycle trigger, client merge, and paginated search.
- `backend/tests/test_module5_clients_operations_intelligence_security.py` — Live PostgreSQL + Redis tests for onboarding checklist + Module 6 provisioning handoff, service relationship transitions, contact opt-out consent enforcement + outbox email dispatch, S3 SigV4 presigned upload/download + restricted document gating, private note visibility gating, configurable health rules & scoring, feedback, renewals, rule-based segmentation, Separation of Duties approvals, CSV import/redacted export, financial summary permission gating, analytics report, Celery task helpers, and PostgreSQL `FORCE ROW LEVEL SECURITY` under `ubp_app` (`NOBYPASSRLS`).

## 2. Verification Commands

```powershell
cd backend
.\.venv\Scripts\ruff.exe check app tests migrations/versions/20260109_0013_module_5_client_management_complete_.py
.\.venv\Scripts\mypy.exe app
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\alembic.exe check
.\.venv\Scripts\pytest.exe tests -v -W error::RuntimeWarning
```
