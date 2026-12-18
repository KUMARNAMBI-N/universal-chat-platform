# Module 7 — API Reference

## Internal Endpoints (`/api/v1/internal/catalogues`)
- **Catalogues**: `POST ""`, `GET ""`, `GET /{catalogue_id}`, `PATCH /{catalogue_id}`, `POST /{catalogue_id}/submit-review`, `POST /{catalogue_id}/approve`, `POST /{catalogue_id}/publish`, `POST /{catalogue_id}/archive`, `POST /{catalogue_id}/new-version`
- **Categories & SLAs**: `POST /categories`, `PATCH /categories/{category_id}`, `GET /categories`, `POST /slas`, `GET /slas`
- **Products**: `POST /products`, `GET /products`, `GET /products/{product_id}`, `PATCH /products/{product_id}`, `POST /products/{product_id}/transition`, `POST /products/{product_id}/new-version`, `DELETE /products/{product_id}`
- **Services**: `POST /services`, `GET /services`, `PATCH /services/{service_id}`, `POST /services/{service_id}/transition`, `POST /services/{service_id}/new-version`
- **Relationships, Packages & Features**: `POST /relationships`, `POST /packages`, `POST /packages/{package_id}/components`, `POST /packages/{package_id}/transition`, `POST /packages/{package_id}/new-version`, `POST /packages/{package_id}/sync-entitlements/{tenant_id}`, `POST /features`, `POST /offerings/{offering_type}/{offering_id}/features`
- **Pricing, Price Books & Rules**: `POST /pricing-models`, `POST /pricing-models/{pricing_model_id}/approve`, `POST /price-books`, `POST /price-books/{price_book_id}/items`, `POST /price-books/{price_book_id}/approve`, `POST /price-books/{price_book_id}/publish`, `POST /price-books/{price_book_id}/new-version`, `POST /discounts`, `POST /discounts/{discount_id}/approve`, `POST /addons`, `POST /rules`, `POST /rules/evaluate`, `POST /quote-resolve`
- **Client Overrides, Approvals, Docs, Import/Export & Analytics**: `POST /client-assignments`, `POST /client-overrides`, `POST /client-overrides/{override_id}/approve`, `POST /approvals/{approval_id}/decide`, `POST /documents`, `GET /documents/{document_id}/download-url`, `POST /import/csv`, `GET /export/products.csv`, `GET /analytics/summary`

## Tenant Endpoints (`/api/v1/tenant/catalogue`)
- `GET /published`: Returns published catalogues with `public_published` visibility or active assignment to the caller's tenant.
- `GET /overrides`: Returns RLS-isolated `erp.client_commercial_overrides` for the caller's tenant only.
