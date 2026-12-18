# Module 7 — Database Schema & Migration

## Migration
- Revision: `20260111_0015` (revises `20260110_0014`)
- File: `backend/migrations/versions/20260111_0015_module7_service_catalogue_and_product.py`

## Tables Created (`erp` schema)
- `catalogues`, `catalogue_versions`
- `catalogue_categories` (protected by `trg_prevent_catalogue_category_cycle` calling `erp.prevent_hierarchy_cycle('parent_id')`)
- `service_level_definitions`
- `catalogue_products`, `catalogue_product_versions`
- `catalogue_services`, `catalogue_service_versions`
- `catalogue_offering_relationships`
- `catalogue_packages`, `catalogue_package_versions`, `catalogue_package_components`
- `catalogue_features`, `catalogue_offering_features`, `catalogue_feature_rules`
- `pricing_models`, `price_books`, `price_book_versions`, `price_book_items`, `catalogue_discounts`
- `catalogue_addons`, `catalogue_rules`
- `client_catalogue_assignments`, `client_commercial_overrides` (**PostgreSQL `FORCE ROW LEVEL SECURITY` enabled via `tenant_isolation_policy`**)
- `catalogue_approval_records`, `catalogue_change_history`, `catalogue_documents`, `catalogue_import_jobs`
