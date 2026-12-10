# System Architecture

## 1. Architectural Style: Modular Monolith First

The platform is built as a **Modular Monolith** with strict internal domain boundaries, explicit service contracts, and database-enforced tenant isolation.

### Why Modular Monolith First?
- **Transactional Integrity**: Cross-module operations (e.g., onboarding a client -> provisioning a tenant -> enabling default modules -> creating initial invoice) execute atomically in PostgreSQL.
- **Operational Simplicity**: Single backend deployment unit (+ Celery worker pool) avoids distributed tracing, service mesh, and schema-sync overhead during foundational phases.
- **Extraction Readiness**: Modules communicate through defined Python service interfaces, domain events, or background jobs—never by importing another module's private SQLAlchemy models directly.

## 2. High-Level Architecture Diagram

```mermaid
flowchart TB
    subgraph Clients["Client & User Interfaces"]
        AdminUI["Internal ERP & Studio Portal\n(React + Vite + TS)"]
        ClientPortal["Client Admin & Solution Portals\n(Tenant-Branded React Apps)"]
        PublicWeb["Published Client Websites & Chat Widgets\n(CDN / Reverse Proxy)"]
    end

    subgraph Edge["Edge & Ingress"]
        Nginx["Nginx Reverse Proxy\n(TLS, Routing, Rate Limit, Domain Resolution)"]
    end

    subgraph Backend["Backend Modular Monolith (FastAPI)"]
        API["REST API Layer (/api/v1)\nAuth, Tenant Context, Validation"]
        ERP["Plane 1: Internal ERP\nCRM, HR, Projects, Finance, Support"]
        Engine["Plane 2: Solution Engine\nWebsites, CMS, Apps, AI/RAG, Agents, Workflows"]
        Runtime["Plane 3: Client Runtime\nE-Commerce, Public Chat, Verticals"]
        Core["Shared Core\nIdentity, Tenants, Module Registry, Audit, Billing"]
    end

    subgraph Async["Async & Background Processing"]
        Redis["Redis\n(Broker, Cache, Rate Limits, Locks)"]
        Celery["Celery Workers\n(RAG Ingestion, Workflows, Webhooks, Publishing)"]
    end

    subgraph Data["Data & External Services"]
        PG["PostgreSQL 16 + pgvector\n(RLS Enforced, Schemas per Domain)"]
        S3["S3-Compatible Object Storage\n(MinIO / S3 / R2)"]
        LLM["LLM & Embedding Providers\n(OpenAI / OpenRouter / Local)"]
    end

    AdminUI --> Nginx
    ClientPortal --> Nginx
    PublicWeb --> Nginx
    Nginx --> API

    API --> Core
    API --> ERP
    API --> Engine
    API --> Runtime

    Core --> PG
    ERP --> PG
    Engine --> PG
    Runtime --> PG

    Engine --> S3
    Runtime --> S3
    Engine --> LLM

    Backend --> Redis
    Redis --> Celery
    Celery --> PG
    Celery --> S3
    Celery --> LLM
```

## 3. Inter-Module Communication Rules

| Pattern | When to Use | Example |
| :--- | :--- | :--- |
| **In-Process Service Interface** | Synchronous reads or transactional writes within the same request | `clients` calls `tenants.TenantService.provision_tenant()` |
| **Domain Event + Outbox** | Decoupled side effects after commit | `ClientOnboarded` triggers welcome email (`notifications`) and audit entry (`audit`) |
| **Background Job (Celery)** | Long-running, retryable, or external-I/O workloads | Document chunking & embedding (`knowledge`), workflow DAG step execution (`workflows`), site publishing (`websites`) |
| **Public REST / Webhook API** | External systems, client storefronts, embedded chat widgets | Public chat widget posting to `/api/v1/public/chatbots/{bot_id}/messages` |

**Forbidden Pattern**: Module A directly querying Module B's internal database tables or importing Module B's ORM models without going through Module B's public contract/facade.

## 4. Future Service Extraction Candidates

When scale or security isolation justifies extraction, the following modules are designed to split cleanly into standalone services:
1. **AI & Agent Execution Engine** (`ai`, `knowledge`, `agents`) — GPU/network-bound, bursty LLM workloads.
2. **Workflow Execution Runner** (`workflows`) — High-throughput async DAG orchestration.
3. **Public Website & E-Commerce Edge Renderer** (`websites`, `cms`, `ecommerce` public read path) — Globally distributed CDN/edge traffic.

## 5. Module Dependency Map

```mermaid
flowchart LR
    Core["Core: identity, tenants, audit, module_registry"]
    ERP["Internal ERP: organization, crm, clients, projects, services, finance, support"]
    Builder["Builders: websites, cms, applications, ecommerce"]
    AI["AI Suite: ai, knowledge, chatbots, agents"]
    Auto["Automation: workflows, integrations, notifications"]
    Ops["Ops: billing, deployment, analytics"]

    ERP --> Core
    Builder --> Core
    AI --> Core
    Auto --> Core
    Ops --> Core

    ERP --> Ops
    Builder --> Ops
    AI --> Auto
    Builder --> Auto
    AI --> Ops
```

No circular dependencies are permitted. All modules depend downward on `core`/`shared`; cross-peer coordination uses domain events.
