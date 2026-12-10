# Requirements Analysis & Risk Assessment

## 1. Functional Domains (20 Domains)

### Plane 1 — Internal ERP
1. **Platform Administration**: Global dashboard, system settings, tenant provisioning, global user/role management, feature flags, module registry, monitoring.
2. **Organization & HR**: Companies/branches, departments, designations, employees, teams, project assignments, attendance integration, leave management.
3. **CRM**: Leads, lead sources, contacts, accounts, sales pipelines, follow-ups, activities, customer interaction history.
4. **Client Management**: Onboarding workflows, client profiles, client-admin provisioning, tenant configuration, branding, custom domains, agreements, document vault.
5. **Sales & Project Management**: Proposals, quotations, contracts, requirements, projects, milestones, tasks/subtasks, approvals, change requests, delivery tracking.
6. **Service Catalogue**: Service categories, services, packages, pricing models, add-ons, configuration schemas, service dependencies.
7. **Finance**: Invoices, payments, subscriptions, plans, usage-based metering (AI tokens, storage, bandwidth), expenses, refunds, financial reporting.
8. **Support & Maintenance**: Tickets, bug tracking, SLA policies and breach alerts, maintenance schedules, client feedback, incident management.

### Plane 2 — Solution Building Engine
9. **Reusable Module Engine**: Module registry, semantic versioning, dependency graphs, templates, component library, configuration schemas, lifecycle hooks.
10. **Website Builder**: Multi-site management, drag-and-drop page builder, sections/blocks, reusable components, CMS collections, blog, media library, forms, SEO metadata, responsive preview, immutable snapshots/versioning, publishing, custom domains.
11. **Application Builder**: Custom app definitions, admin dashboards, customer/employee portals, form builder, schema-driven CRUD builder, dashboard widgets, app-level RBAC, publishing.
12. **AI & Chatbot Platform**: Bot studio, prompt templates & versioning, multi-provider LLM routing (OpenAI-compatible / OpenRouter), knowledge bases, document ingestion, chunking & embeddings (`pgvector`), RAG pipelines, conversations, human handover, evaluations, token/cost tracking.
13. **AI Agents**: LangGraph-based agent builder, tool registry with granular permissions, agent instructions, multi-step workflows, human-in-the-loop approval gates, execution traces, monitoring.
14. **Workflow Automation**: Visual DAG workflow builder, triggers (webhook, schedule, domain event, manual), conditions, actions, retries with exponential backoff, dead-letter queue, execution history.
15. **Integrations**: API key management, inbound/outbound webhooks with HMAC signing, OAuth2 token vault (encrypted), connectors (Email/SMTP, WhatsApp, Stripe/Razorpay, Google Workspace, Microsoft 365, external CRMs).

### Plane 3 — Client Solutions & Cross-Cutting
16. **E-Commerce**: Stores, products, categories, variants, inventory tracking, cart, checkout, payment gateway adapters, orders, shipping, discounts/coupons, customers, refunds.
17. **Business Applications**: Installable vertical modules (booking, education/LMS, HR, customer support, inventory, custom client modules).
18. **Deployment & Infrastructure**: Environment management (dev/staging/prod), custom domain verification, DNS/SSL automation, atomic website/app/bot publishing, backups, rollbacks, health monitoring.
19. **Analytics**: Internal business analytics, client usage analytics, website traffic, chatbot resolution/CSAT, AI token/cost attribution, project velocity, workflow metrics, custom reports.
20. **Security & Governance**: Tenant isolation (PostgreSQL RLS), RBAC + ABAC, immutable audit logs, envelope encryption for secrets, data retention policies, GDPR/privacy export & erasure, security alerts.

## 2. Core Platform Capabilities & Shared Infrastructure

- **Identity & Access Management (IAM)**: JWT access tokens + rotating refresh tokens, MFA readiness, API keys for machine-to-machine access, dual-plane role scoping (Platform/Internal vs Tenant/Client).
- **Tenant Context Propagation**: Request-scoped tenant resolution bound to PostgreSQL transaction via `SET LOCAL app.current_tenant_id` for Row-Level Security (RLS).
- **Event Bus**: In-process domain events with a transactional outbox pattern backed by PostgreSQL + Celery/Redis for reliable async processing.
- **Object Storage**: S3-compatible storage (MinIO locally, AWS S3 / Cloudflare R2 in production) with tenant-prefixed paths and presigned URLs.
- **Background Workers**: Celery + Redis for document ingestion, embedding generation, workflow execution, email/webhook delivery, billing aggregation, and site publishing.
- **Observability**: Structured JSON logging (correlation/request ID, tenant ID, actor ID), Prometheus metrics, OpenTelemetry-ready tracing hooks.

## 3. Domain & Module Boundaries

- **Internal ERP** modules (`organization`, `crm`, `projects`, `services`, `finance`, `support`) operate under the `internal` plane and reference `tenants` only via foreign keys (`tenant_id` on `clients` linking an ERP client account to a provisioned runtime tenant).
- **Client Solutions** (`websites`, `cms`, `ecommerce`, `applications`, `chatbots`, `knowledge`, `agents`, `workflows`) are strictly tenant-scoped and never query internal ERP tables.
- **Shared Core** (`identity`, `tenants`, `module_registry`, `audit`, `notifications`, `billing`, `integrations`) exposes explicit service interfaces consumed by both planes.

## 4. Non-Functional Requirements

| Category | Requirement |
| :--- | :--- |
| **Security** | Zero cross-tenant data leakage (enforced by PostgreSQL RLS + integration tests); secrets encrypted at rest (AES-256-GCM / KMS); strict CSP/XSS sanitization for published websites; no untrusted code execution in backend. |
| **Scalability** | Horizontal scaling of stateless FastAPI and Celery workers; read replicas for analytics; CDN edge caching for published client websites; `pgvector` HNSW indexes partitioned/filtered by `tenant_id`. |
| **Reliability** | Idempotent payment/webhook/workflow endpoints; transactional outbox for events; atomic versioned publishing with instant rollback for websites and bots. |
| **Maintainability** | Strict typing (mypy + TypeScript strict mode), automated linting (Ruff, ESLint), OpenAPI contract generation, ADRs for major decisions. |

## 5. Missing Requirements & Architectural Risks Identified

> [!WARNING]
> The following gaps and risks must be explicitly decided with stakeholders before implementing the respective domain modules. Do not silently assume defaults.

1. **Public Website Rendering Model**: Should published client websites be served as pre-rendered static HTML/JSON bundles on a CDN (fastest, safest) or SSR via a dedicated edge/Node renderer? *Current recommendation*: Publish immutable JSON + static/edge-cached HTML snapshots; see ADR-006.
2. **Custom Domain & Automated SSL**: Automated TLS certificate issuance (Let's Encrypt / Caddy / Cloudflare for SaaS) requires DNS ownership verification and wildcard/SNI ingress strategy.
3. **E-Commerce Tax, Currency & Compliance**: Multi-currency, GST/VAT calculation, and PCI-DSS scope (must use hosted payment fields like Stripe Elements / Razorpay Checkout so raw card data never touches our servers).
4. **AI Cost Governance & Quotas**: Hard per-tenant token/spend caps and rate limits are mandatory to prevent runaway LLM bills from public chatbots or looping agents.
5. **Agent Tool Execution Sandboxing**: AI agents calling external APIs or internal tools need explicit allowlists, parameter validation, timeout caps, and human-approval checkpoints for destructive actions.
6. **Data Residency & Compliance**: Whether specific clients require regional database shards (EU/India/US) or dedicated single-tenant DB instances (silo mode) alongside the default pooled RLS model.
7. **Untrusted Custom Code in Website/App Builder**: Client-authored HTML/JS/CSS must never execute on the platform admin domain; published sites must run on isolated client domains/subdomains with strict CSP and sanitized templates.
8. **Attendance & External HR Hardware**: Specific biometric/attendance provider APIs are not yet defined; design an adapter interface in `organization`.
