# Project Structure

## 1. Root Repository Layout

```text
.
├── .github/
│   └── workflows/
│       └── ci.yml                 # Automated lint, typecheck, and test pipeline
├── backend/                       # FastAPI modular monolith + Celery workers
│   ├── app/
│   │   ├── core/                  # Config, logging, security, exceptions, tenant context, events
│   │   ├── api/                   # FastAPI router assembly, API v1 routes, middleware, dependencies
│   │   ├── infrastructure/        # DB engine/session, Redis client, S3 storage, Celery app, LLM gateways
│   │   ├── shared/                # Base ORM models, pagination, common Pydantic schemas, repository base
│   │   └── modules/               # 25 bounded business domains (internal ERP, engine, client runtime)
│   ├── migrations/                # Alembic migration environment & versioned SQL/Python scripts
│   ├── tests/                     # Pytest unit, integration, and RLS isolation test suites
│   ├── alembic.ini                # Alembic configuration
│   └── pyproject.toml             # Dependencies, Ruff, Mypy, Pytest configuration
├── frontend/                      # npm workspaces monorepo (React + TypeScript + Vite)
│   ├── apps/
│   │   └── admin-portal/          # Internal ERP & Solution Building Studio web application
│   ├── packages/
│   │   ├── ui/                    # Shared design system primitives (Button, Card, Badge, Table, Modal)
│   │   ├── api-client/            # Typed HTTP client, interceptors, error normalization, query helpers
│   │   ├── auth/                  # Auth store, token lifecycle, RBAC guards, tenant-aware routing
│   │   ├── shared/                # Domain types, formatting utilities, validation helpers
│   │   └── form-builder/          # Reusable React Hook Form + Zod schema-driven form engine
│   └── package.json               # Root workspace scripts and shared dev tooling
├── infrastructure/
│   ├── docker/                    # Production-ready Dockerfiles for backend, worker, and frontend
│   ├── nginx/                     # Reverse proxy config (API routing, SPA fallback, security headers)
│   ├── postgres/                  # Init scripts (pgvector extension, app role, RLS helpers)
│   ├── redis/                     # Redis configuration
│   ├── monitoring/                # Prometheus / health observability configs
│   └── scripts/                   # Developer & ops helper scripts
├── docs/                          # 16 core engineering & architecture documents
├── docker-compose.yml             # Local full-stack orchestration (Postgres, Redis, MinIO, API, Worker, Web, Nginx)
├── .env.example                   # Documented environment variable template (no real secrets)
├── .gitignore                     # Git ignore rules
└── README.md                      # Quickstart and platform overview
```

## 2. Backend Module Standard Layout

Every domain module inside `backend/app/modules/<module_name>/` follows a consistent internal structure when implemented:

```text
backend/app/modules/<module_name>/
├── __init__.py       # Public exports and module manifest metadata
├── router.py         # FastAPI endpoints (HTTP layer only; no business logic)
├── schemas.py        # Pydantic v2 request/response DTOs
├── service.py        # Business logic and transaction orchestration
├── repository.py     # SQLAlchemy 2.x data access queries
├── models.py         # SQLAlchemy ORM models (explicit schema & tenant ownership)
└── events.py         # Domain events emitted/consumed by this module
```

To avoid empty file bloat during foundation setup, only foundational modules (`identity`, `tenants`, `module_registry`, `audit`) have active implementations in Phase 0, while the remaining planned domain packages expose a lightweight `manifest.py` / `__init__.py` declaring their plane, dependencies, and status for the Module Registry.

## 3. Frontend Workspace Standard Layout

- `frontend/packages/*`: Pure, reusable libraries with explicit TypeScript exports and zero dependency on `apps/admin-portal`.
- `frontend/apps/admin-portal/src/`:
  - `app/`: Providers (QueryClient, Theme, ErrorBoundary, Toast), Router, AppShell.
  - `features/`: Feature slices (`dashboard`, `tenants`, `auth`, `modules`, `settings`), keeping UI components thin and delegating state/data fetching to hooks and `api-client`.
  - `layouts/`: Authenticated ERP shell (sidebar, topbar, tenant switcher, breadcrumbs) and Auth layout.
  - `test/`: Vitest + React Testing Library setup and specs.
