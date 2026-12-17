# Module 4 — Internal CRM & Sales Management Architecture

## 1. Domain Boundary

Module 4 (`backend/app/modules/crm/`) implements the **Internal Sales CRM** under the `erp` PostgreSQL schema and `/api/v1/internal/crm` + `/api/v1/public/crm` namespaces.

- **Not a tenant-facing product**: This is the company's internal sales operations system, strictly separated from client-facing CRM solutions built later via the Solution Building Engine.
- **Not Client Management (Module 5)**: CRM `Prospect` accounts, `Contact`s, `Lead`s, and `Opportunity` deals remain internal sales records. Lead conversion produces internal prospects/contacts/opportunities and never auto-creates platform tenants or client onboarding records.

## 2. Modular-Monolith Structure

| File | Responsibility |
| --- | --- |
| `models.py` | Core CRM entities (`LeadSource`, `Prospect`, `Contact`, `SalesPipeline`, `SalesPipelineStage`, `Opportunity`, `OpportunityStageHistory`, `Lead`, `LeadAssignmentHistory`, `Activity`) extended with Module 4 attributes. |
| `models_growth.py` | Account teams/notes, contact relationships, scoring rules/history, assignment rules, campaigns/members/attribution, territories, sales teams. |
| `models_revenue.py` | Opportunity line items, commercial links, deal splits, close-date history, FX rates, email templates/messages/suppression, calendar connections/events, targets, forecast snapshots, commission plans/periods/calculations, sequences/enrollments, automation rules, import/export jobs. |
| `ports.py` | Clean provider protocols & module boundary ports (`ExchangeRateProviderProtocol`, `CalendarProviderProtocol`, `ServiceCataloguePort`, `CommercialQuotesPort`, `FinanceCommissionPort`, `WorkflowIntegrationPort`) and deterministic `ControlledTest*` / `Default*` adapters. |
| `service.py` | Core lead/prospect/contact/pipeline/opportunity/activity workflows with `WITH FOR UPDATE` concurrency locking, FX-normalized `get_company_summary`, and HR offboarding workload reassignment. |
| `growth_service.py` | Account/contact merges, hierarchy cycle validation, public lead capture, scoring engine, round-robin/rule/territory assignment, campaign attribution & ROI, territories & sales teams. |
| `revenue_service.py` | Opportunity line items/splits/cloning/merge, FX rate management & ISO rounding, outbox email delivery & suppression, encrypted OAuth calendar sync & conflict detection, targets/forecasts/commissions, sequences, automation, CSV import/export, and operational/financial reports. |
| `router.py`, `growth_router.py`, `revenue_router.py` | Authenticated internal endpoints mounted at `/api/v1/internal/crm`. |
| `public_router.py` | Rate-limited public lead-capture endpoint mounted at `/api/v1/public/crm/leads/capture`. |
| `tasks.py` | Celery periodic tasks (`crm.run_sequence_steps`, `crm.run_score_decay_and_stalled_alerts`) registered in `app.infrastructure.celery_app`. |

## 3. Cross-Module Integration

- **Module 1 (Organization)**: Validates `erp.companies.id` ownership, reporting currency, and links `erp.crm_sales_teams.org_team_id` to `erp.teams`.
- **Module 2 (Identity, RBAC & Outbox)**: Enforces granular `crm:*` permissions via `require_permissions(...)`, encrypts calendar OAuth tokens via `app.modules.identity.sso_crypto`, and enqueues outbound CRM emails atomically via `enqueue_notification_outbox` (`core.outbox_events`).
- **Module 3 (HR)**: Validates active `erp.employees` for lead/opportunity/account/territory/team ownership and supports HR offboarding workload reassignment (`POST /employees/reassign-workload`).
- **Future Modules (M7/M8/M10)**: Isolated behind `ports.py` protocols without duplicating catalog, quote/contract, or finance ledger tables.
