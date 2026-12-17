# Module 5 — Client Management Integrations & Boundary Ports

## 1. Completed Internal Modules

- **Module 1 (Organization)**: Validates `erp.companies` and links `erp.teams` on service delivery relationships.
- **Module 2 (Identity, RBAC & Outbox)**: Enforces 26 `clients:*` permissions, records audit events in `core.audit_logs`, and dispatches outbound client emails asynchronously via `enqueue_notification_outbox` (`core.outbox_events`).
- **Module 3 (HR)**: Validates active `erp.employees` for primary/secondary client owners, account teams, onboarding managers, service owners, and renewal owners.
- **Module 4 (Internal CRM)**: Converts CRM `Prospect` + `Contact` records (`POST /convert-from-crm`) into `Client` + `ClientContact` records via explicit FK references (`crm_prospect_id`, `crm_contact_id`, `crm_opportunity_id`).

## 2. Future Module Boundary Ports (`clients/ports.py`)

| Port | Target Module | Default / Controlled Adapter |
| --- | --- | --- |
| `TenantProvisioningPort` | Module 6 — Tenant Provisioning | `DefaultTenantProvisioningAdapter` returns structured `M6-HANDOFF-*` reference until Module 6 is implemented. |
| `ServiceCataloguePort` | Module 7 — Service Catalogue | Protocol boundary; `ClientServiceRelationship` stores `external_catalogue_item_id`, `item_code`, `item_name`. |
| `CommercialContractsPort` | Module 8 — Proposals & Contracts | Protocol boundary; `external_contract_id` references contracts on services/renewals. |
| `ProjectDeliveryPort` | Module 9 — Project Management | `DefaultProjectDeliveryAdapter` returns `source_available=False` summary DTO. |
| `FinanceLedgerPort` | Module 10 — Finance & Accounting | `DefaultFinanceLedgerAdapter` returns `verified_by_finance=False` (`unverified_m10_pending`) so Module 5 never fabricates balances. |
| `SupportTicketsPort` | Module 13 — Support | `DefaultSupportTicketsAdapter` returns `source_available=False` summary DTO. |
| `SurveyEnginePort` | Module 24 — Form & Survey Engine | Protocol boundary; `ClientFeedback.external_survey_id`. |
