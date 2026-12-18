# Module 7 — Service Catalogue & Product Management: Architecture

## 1. Overview & Boundaries
Module 7 (`backend/app/modules/catalogue/`) is the **commercial source of truth** for everything the Universal Business Platform can sell, license, configure, or deliver:
- **Commercial vs Technical Separation**: `erp.catalogues`, `erp.catalogue_products`, `erp.catalogue_services`, `erp.catalogue_packages`, and `erp.catalogue_features` define commercial offerings. Technical platform modules remain in `core.module_definitions` (`app.modules.module_registry`) and tenant entitlements remain in `core.tenant_entitlements` (`app.modules.tenant_provisioning`).
- **No Duplicate Billing/CRM/Client Engines**: Client records remain in Module 5 (`erp.clients`), FX rates reuse Module 4 (`erp.crm_exchange_rates`), and future Modules 8–11 integrate via typed ports in `app/modules/catalogue/ports.py`.

## 2. Module Layout
- `models.py`: Catalogues, versions, hierarchical categories, SLAs, products, services, offering relationships, packages, components, features, and feature rules.
- `models_pricing.py`: Pricing models, price books, items, discounts, add-ons, declarative rules, client assignments, commercial overrides, approvals, change history, documents, and import jobs.
- `service.py`: `CatalogueCoreService` (lifecycle state machine, optimistic concurrency, cycle prevention, Separation of Duties).
- `pricing_service.py`: `CataloguePricingService` (Decimal arithmetic, strict FX checks, declarative rule evaluation, quote resolution, S3 presigned URLs, CSV import/export, analytics).
- `ports.py`: `CatalogueCommercialLookupPort`, `ServiceDeliverySpecPort`, `CatalogueEntitlementPort`.
- `tasks.py`: Celery maintenance & completeness tasks (`catalogue` queue).
- `router.py`: `internal_catalogue_router` (`/api/v1/internal/catalogues`) and `tenant_catalogue_router` (`/api/v1/tenant/catalogue`).
