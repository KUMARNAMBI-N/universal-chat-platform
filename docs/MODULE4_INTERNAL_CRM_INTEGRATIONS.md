# Module 4 — Internal CRM Integrations & Boundary Ports

## 1. Internal Platform Integrations

- **Module 1 (Organization)**: Validates company existence (`erp.companies`), uses company reporting currency for FX-normalized summaries/forecasts, and optionally links `erp.crm_sales_teams` to `erp.teams`.
- **Module 2 (Identity & Notifications Outbox)**:
  - Outbound CRM emails (`POST /emails/send`) render company templates, check `erp.crm_suppression_list`, and atomically enqueue delivery jobs via `enqueue_notification_outbox(...)` into `core.outbox_events`.
  - Calendar OAuth credentials reuse `app.modules.identity.sso_crypto` (`encrypt_secret` / `decrypt_secret`).
- **Module 3 (HR & Employees)**:
  - Ownership across leads, opportunities, account teams, territories, sales teams, targets, and commissions validates active `erp.employees` in the same company.
  - Offboarding/termination workload reassignment is supported via `POST /api/v1/internal/crm/employees/reassign-workload`.

## 2. Provider Protocols & Controlled Test Adapters (`crm/ports.py`)

| Port / Protocol | Purpose | Default / Controlled Adapter |
| --- | --- | --- |
| `ExchangeRateProviderProtocol` | External FX rate retrieval for `POST /exchange-rates/fetch`. | `ControlledTestExchangeRateProvider` (deterministic ISO rates for local/CI verification; pluggable for live FX APIs). |
| `CalendarProviderProtocol` | External calendar event push & sync cursor updates. | `ControlledTestCalendarProvider` (deterministic external IDs & meeting links without external OAuth credentials). |
| `ServiceCataloguePort` | Read-only boundary to Module 7 Service Catalogue for opportunity line items. | Placeholder-free protocol boundary; line items store `external_item_id`, `item_code`, `item_name`. |
| `CommercialQuotesPort` | Read-only boundary to Module 8 Proposals/Quotes/Contracts. | `erp.crm_opportunity_commercial_links` stores external document references & approval status. |
| `FinanceCommissionPort` | Hand-off of finalized commission payouts to Module 10 Finance. | `DefaultFinanceCommissionAdapter` returns a structured payout hand-off reference without creating Module 10 tables. |
| `WorkflowIntegrationPort` | Boundary for future workflow-engine triggers. | Protocol interface in `ports.py`. |

## 3. Celery Background Tasks (`crm/tasks.py`)

Registered in `app.infrastructure.celery_app`:
- `crm.run_sequence_steps`: Executes due `crm_sequence_enrollments` steps (`task`, `email` via outbox, `call`, `wait`), skipping suppressed recipients.
- `crm.run_score_decay_and_stalled_alerts`: Applies lead score decay and flags stalled open opportunities.

