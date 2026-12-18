# Module 7 — Pricing, Versioning & FX Rules

## Decimal Arithmetic & Currency Safety
- All monetary columns use `NUMERIC(18, 4)` and Python `Decimal` (`ROUND_HALF_UP` ISO rounding). Floating-point arithmetic is never used.
- Supported pricing models: `fixed`, `one_time`, `recurring`, `subscription`, `per_user`, `per_seat`, `per_unit`, `tiered`, `volume`, `usage_based`, `package`, `custom`, `negotiated`.
- **Strict FX Policy**: Currencies are never silently converted. Cross-currency quote resolution queries `erp.crm_exchange_rates`; if no active rate exists for `(from_currency, to_currency, as_of)`, `FX_RATE_MISSING` (HTTP 422) is returned.

## Immutability & Versioning
- Published catalogues, products, services, packages, and price books are **immutable**.
- Updates to published entities require calling `/new-version` to branch a new draft version while preserving historical snapshots (`*_versions` tables).
- Price book items reject overlapping `effective_from` / `effective_to` date ranges for the same offering.
