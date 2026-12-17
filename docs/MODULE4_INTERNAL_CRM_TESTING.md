# Module 4 — Internal CRM Testing & Verification

## 1. Test Suites

- `backend/tests/test_phase2c_crm.py` — Phase 2C regression suite (lead sources, leads, prospects, contacts, pipelines, opportunities, stage transitions, activities, workload reassignment, company summary).
- `backend/tests/test_module4_crm_accounts_leads_campaigns.py` — Live PostgreSQL + Redis tests for account hierarchy/cycles/teams/notes/merges, contact PII gating/relationships/merges, rate-limited public lead capture (429 + `Retry-After`), scoring rules & history, round-robin auto-assignment, lead disqualify/reengage/merge, campaigns/attribution/ROI, territories (cycle prevention), and sales teams.
- `backend/tests/test_module4_crm_pipeline_revenue_integrations_security.py` — Live PostgreSQL + Redis tests for pipeline cloning, stage `required_fields` validation, opportunity line items (M7 boundary), commercial links (M8 boundary), revenue splits (`<=100%`), opportunity clone/merge, FX rate fetching & `MISSING_EXCHANGE_RATE` enforcement, FX-normalized company summary, outbox email send + suppression blocking, encrypted OAuth calendar connect/sync/overlap conflict/disconnect, targets/forecasts/commissions finalization, sequences, automation rules, CSV import/redacted export, permission-gated financial reports, Celery task helpers, and PostgreSQL `FORCE ROW LEVEL SECURITY` under `ubp_app` (`NOBYPASSRLS`).

## 2. Running Verification Commands

```powershell
cd backend
.\.venv\Scripts\ruff.exe check app tests migrations/versions/20260108_0012_module4_complete_internal_crm.py
.\.venv\Scripts\mypy.exe app
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\alembic.exe check
.\.venv\Scripts\pytest.exe tests -v -W error::RuntimeWarning
```

All live integration tests require `TEST_DATABASE_URL` (using `ubp_app`), `TEST_ADMIN_DATABASE_URL` (using `ubp_admin`), and `TEST_REDIS_URL` pointing to real PostgreSQL 17 and Redis instances.
