# Testing Strategy

## 1. Testing Pyramid

| Layer | Tools | Scope | Target Execution |
| :--- | :--- | :--- | :--- |
| **Static Analysis** | Ruff, Mypy (strict), ESLint, TypeScript `tsc --noEmit` | Syntax, typing, formatting, security lint rules | Every commit & PR |
| **Backend Unit Tests** | Pytest | Pure business logic, schemas, security helpers, expression evaluators | Every commit (< 5s) |
| **Backend Integration & RLS Tests** | Pytest + httpx `AsyncClient` + PostgreSQL | API routes, Alembic migrations, **cross-tenant RLS isolation verification** | Every PR |
| **Frontend Component Tests** | Vitest + React Testing Library | UI primitives, forms (React Hook Form + Zod), auth guards, pages | Every commit & PR |
| **End-to-End (E2E) Tests** | Playwright | Critical user journeys (login, tenant provisioning, site publish, chatbot flow) | Pre-merge / Staging |

## 2. Mandatory Multi-Tenant Security Tests

Every tenant-scoped module MUST include automated tests verifying:
1. Authenticated user in Tenant A receives `403`/`404` when requesting Tenant B's resource ID.
2. Direct DB query under `app_user` with `app.current_tenant_id = Tenant A` returns zero rows from Tenant B.
3. Query with unset `app.current_tenant_id` fails closed (returns zero rows).
4. Public `/api/v1/public/*` endpoints can never access `/api/v1/internal/*` ERP tables or fields.

## 3. Honesty & Verification Standard

- Never mark tests as passing without executing them and inspecting real output.
- Mock external paid APIs (OpenAI, OpenRouter, Stripe, WhatsApp) in CI using deterministic fakes/HTTP mocks, while keeping contract tests against real provider schemas.
