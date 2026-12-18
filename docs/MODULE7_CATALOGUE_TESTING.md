# Module 7 — Testing & Verification

## Live PostgreSQL & Redis Integration Suites
1. `backend/tests/test_module7_catalogue_products_services_packages.py`
   - Catalogue lifecycle (`draft -> in_review -> approved -> published`), Separation of Duties, immutable published snapshots.
   - Hierarchical category cycle prevention (`trg_prevent_catalogue_category_cycle`).
   - Product/service CRUD, `catalogue:cost:read` redaction, published deletion protection.
   - Package composition, circular nesting prevention, feature assignment.
2. `backend/tests/test_module7_pricing_rules_overrides_rls_imports.py`
   - Tiered Decimal pricing, Separation of Duties on pricing models & price books, overlapping effective-date rejection.
   - Quote resolution (`resolve-quote`), strict `FX_RATE_MISSING` (422) vs valid `CRMExchangeRate` conversion.
   - Declarative rule evaluation, CSV dry-run import with duplicate detection, analytics summary, Celery task registration.
   - Tenant RLS isolation under `ubp_app` (`NOBYPASSRLS`) via `/api/v1/tenant/catalogue/overrides`.
