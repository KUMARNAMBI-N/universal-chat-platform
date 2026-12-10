# Architecture Decision Records (ADRs)

## ADR-001: Modular Monolith Before Microservices
- **Status**: Accepted
- **Context**: The platform spans 20 functional domains across Internal ERP, Solution Engine, and Client Runtime.
- **Decision**: Implement a single FastAPI modular monolith with strict package boundaries, explicit service facades, PostgreSQL schemas per domain, and Celery background workers.
- **Consequences**: Strong ACID transactions across onboarding/billing/provisioning and simple local/CI operations. Teams must enforce module boundaries via code review and lint rules so AI/Workflow/Edge modules can be extracted later if needed.

## ADR-002: Pooled PostgreSQL with Mandatory Row-Level Security (RLS)
- **Status**: Accepted
- **Context**: Multi-tenant SaaS platforms frequently suffer catastrophic data leaks when tenant filtering relies solely on developer discipline in ORM queries.
- **Decision**: Use PostgreSQL 16 with `FORCE ROW LEVEL SECURITY` on every tenant-owned table, enforced via a non-superuser `app_user` role and transaction-local `set_config('app.current_tenant_id', ..., true)`.
- **Consequences**: Fail-closed tenant isolation at the database engine layer. Requires separate DB roles for migrations vs runtime and disciplined transaction-scoped context binding in both HTTP requests and Celery tasks.

## ADR-003: Strict Separation of Internal ERP, Solution Engine, and Client Runtime
- **Status**: Accepted
- **Context**: Combining internal company operations (HR, invoices, margins, leads) with public client solutions in a shared API surface creates severe privilege-escalation risks.
- **Decision**: Partition database schemas (`erp` vs `builder`/`commerce`/`ai`/`automation`), API prefixes (`/api/v1/internal/*`, `/api/v1/tenant/*`, `/api/v1/public/*`), and RBAC scopes (`internal` vs `tenant`).
- **Consequences**: Slightly more boilerplate for explicit bridging (e.g., `erp.clients.tenant_id`), but eliminates accidental exposure of internal ERP data to client portals or public websites.

## ADR-004: pgvector in PostgreSQL for RAG Embeddings (Initial Phase)
- **Status**: Accepted
- **Context**: Knowledge bases require semantic vector search alongside tenant-isolated relational metadata and full-text search.
- **Decision**: Use `pgvector` inside PostgreSQL rather than introducing a separate vector database (Pinecone/Qdrant/Weaviate) in Phase 0–3.
- **Consequences**: Embeddings inherit PostgreSQL ACID transactions, backups, and RLS tenant isolation automatically. If vector volume exceeds tens of millions of chunks, the `VectorStore` repository abstraction allows migrating to a dedicated vector store later.

## ADR-005: OpenAI-Compatible & OpenRouter Provider Abstraction + LangGraph
- **Status**: Accepted
- **Context**: Rapidly evolving LLM models and pricing require switching providers per tenant/bot without code changes.
- **Decision**: Standardize LLM calls behind an internal `LLMProvider` / `EmbeddingProvider` interface supporting OpenAI-compatible and OpenRouter endpoints, and use LangGraph with PostgreSQL checkpointing for stateful multi-step agents and human-in-the-loop approvals.
- **Consequences**: Avoids vendor lock-in and enables per-tenant model routing, fallback chains, and centralized token/cost accounting.

## ADR-006: Schema-Driven Static/Snapshot Publishing for Website Builder
- **Status**: Accepted
- **Context**: Executing user-authored HTML/JS or template code on the backend risks RCE and XSS on the admin domain.
- **Decision**: Store websites as validated JSON component trees; compile immutable versioned snapshots to S3/CDN served exclusively on isolated client domains.
- **Consequences**: High performance, zero server-side template injection risk, and instant atomic rollbacks.

## ADR-007: Frontend Monorepo with npm Workspaces
- **Status**: Accepted
- **Context**: The platform will eventually host multiple React apps (Internal ERP/Admin Portal, Client Portal, Embeddable Chat Widget, Website Renderer) sharing UI primitives, auth, API client, and form-builder code.
- **Decision**: Use npm workspaces (`frontend/apps/*` and `frontend/packages/*`) with Vite, TypeScript strict mode, Tailwind CSS, TanStack Query, Zustand, React Hook Form, Zod, and TanStack Table.
- **Consequences**: Zero extra package-manager installation needed (ships with Node 20), clean internal package boundaries, and shared type safety across apps.
