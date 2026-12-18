# Module 7 — Integrations & Future-Module Ports

## Existing Module Integrations (Modules 1–6)
- **Module 1 (Organization)**: `company_id`, `owner_department_id`, `responsible_department_id`, `responsible_team_id`.
- **Module 2 (Identity & RBAC)**: Granular permissions, Separation of Duties actor checks, `record_audit_event`.
- **Module 3 (HR)**: `owner_employee_id` on `erp.catalogue_services`.
- **Module 4 (CRM)**: Reuses `erp.crm_exchange_rates` and `CurrencyService` for strict FX conversion.
- **Module 5 (Clients)**: References `erp.clients.id` on `erp.client_catalogue_assignments` and `erp.client_commercial_overrides`.
- **Module 6 (Tenant Provisioning)**: `Module7TenantEntitlementAdapter` syncs published package features and module references into `core.tenant_entitlements` without duplicating the entitlement table.

## Future-Module Ports (`app/modules/catalogue/ports.py`)
- **Module 8 (Proposals, Quotations & Contracts)**: `CatalogueCommercialLookupPort` (`resolve_offering_quote`) returns versioned `OfferingQuoteResolution`.
- **Module 9 (Projects & Delivery)**: `ServiceDeliverySpecPort` (`get_service_delivery_spec`) via `Module7ServiceDeliveryAdapter` exposes deliverables, prerequisites, capabilities, and SLA ID.
- **Module 10 (Finance) & Module 11 (Procurement)**: `tax_classification_code`, `accounting_code`, `internal_cost_amount`, `supplier_ref` metadata fields on products and services.
