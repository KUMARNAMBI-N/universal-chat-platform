# Development Roadmap

## Phase 0 — Architecture & Engineering Foundation (Current)
- Complete 16-document architecture & ADR suite.
- Modular monolith backend scaffold (FastAPI, SQLAlchemy 2.x async, Alembic, Pydantic v2, structured logging, error handling, tenant context, RLS init SQL, health checks, module registry).
- Frontend npm-workspaces monorepo (`admin-portal` + `ui`, `api-client`, `auth`, `shared`, `form-builder`).
- Docker Compose local stack (PostgreSQL + pgvector, Redis, MinIO, Nginx, Backend, Worker, Frontend) and GitHub Actions CI.

## Phase 1 — Core Identity, Multi-Tenancy & Internal ERP Core
- Full Auth (Argon2id, JWT + rotating refresh tokens, RBAC, MFA).
- Tenant provisioning lifecycle, custom domain verification, module enablement per tenant.
- Internal ERP: Organization/HR, CRM (leads, pipeline, contacts), Client Management, Service Catalogue.

## Phase 2 — Delivery, Finance & Support ERP
- Sales & Project Management (proposals, contracts, projects, milestones, tasks, approvals).
- Finance & Billing (plans, subscriptions, invoices, payments, usage-based metering).
- Support & Maintenance (tickets, SLAs, incident tracking).

## Phase 3 — AI, Knowledge & Chatbot Platform
- Model provider management (OpenAI / OpenRouter) with encrypted secret vault & quota guard.
- Knowledge bases, S3 document ingestion, chunking, `pgvector` embeddings, hybrid RAG retrieval.
- Chatbot Studio, embeddable public widget, conversation history, human handover, AI cost analytics.

## Phase 4 — Website Builder, CMS & E-Commerce
- Drag-and-drop Page Builder with versioned component registry, CMS collections, Media Library, SEO.
- Atomic static/JSON snapshot publishing, custom domain routing, instant rollbacks.
- E-Commerce module (stores, products, variants, inventory, cart, checkout, payment adapters, orders).

## Phase 5 — AI Agents, Workflow Automation & Integrations
- LangGraph Agent Studio with typed tool registry and human-in-the-loop approval gates.
- Visual DAG Workflow Engine (triggers, conditions, retries, DLQ, execution history).
- OAuth2 Integration Hub (Email, WhatsApp, Google, Microsoft, external CRMs, signed webhooks).

## Phase 6 — Application Builder, Verticals & Enterprise Scale
- Schema-driven Application & Portal Builder (custom CRUD, dashboards, forms).
- Vertical business modules (Booking, Education/LMS, Inventory).
- Read replicas, siloed DB option for enterprise tenants, selective service extraction if metrics justify.
