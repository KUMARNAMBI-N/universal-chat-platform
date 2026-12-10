# AI, RAG & Agent Architecture

## 1. Core Design Goals

- **Provider Agnostic**: Support OpenAI, OpenRouter, Azure OpenAI, Anthropic (via OpenAI-compatible gateway/adapter), and self-hosted vLLM/Ollama without coupling domain modules to a single SDK.
- **Tenant-Isolated Knowledge**: Strict `tenant_id` isolation across document storage, chunks, embeddings, prompts, and conversation memory.
- **Cost & Abuse Governance**: Every LLM and embedding call is metered in `ai.ai_usage_ledger` and checked against tenant quotas before execution.
- **Safe Tool Execution**: Agents run inside LangGraph state machines with typed tool schemas, RBAC permission checks, and human-in-the-loop approval gates.

## 2. Architectural Components

```mermaid
flowchart LR
    User["User / Widget / Workflow"] --> Gateway["AI Runtime API"]
    Gateway --> Quota["Quota & Rate Guard (Redis)"]
    Gateway --> Router["Model Router\n(OpenAI / OpenRouter / Fallback)"]
    Gateway --> RAG["RAG Retrieval Pipeline\n(Hybrid BM25 + pgvector)"]
    Gateway --> Graph["LangGraph Agent Runtime"]

    Graph --> Tools["Typed Tool Registry\n(Tenant-Scoped, RBAC Checked)"]
    Graph --> HITL["Human Approval Gate\n(Interrupt & Resume)"]
    Router --> Ledger["AI Usage & Cost Ledger"]
```

## 3. Model Provider & Routing Abstraction

Located in `backend/app/infrastructure/ai/`:
- `LLMProvider` protocol (`complete()`, `stream()`, `count_tokens()`).
- `EmbeddingProvider` protocol (`embed_texts()`, `embed_query()`).
- `OpenAICompatibleProvider` handles OpenAI, OpenRouter (with `base_url` and custom headers), and local compatible servers.
- **Routing Policy**: Tenants or bots configure primary model + fallback model + max tokens + temperature + monthly USD budget cap.

## 4. Document Ingestion & RAG Pipeline

1. **Upload**: Document uploaded to S3 (`tenants/{tenant_id}/knowledge/{kb_id}/{doc_id}`).
2. **Async Ingestion (Celery)**:
   - Parse PDF/DOCX/Markdown/HTML/CSV into clean text with page/section metadata.
   - Semantic/recursive chunking (configurable chunk size & overlap).
   - Generate embeddings via configured `EmbeddingProvider`.
   - Persist chunks + `vector(1536)` (or model-matched dimensions) into `ai.document_chunks` with `tenant_id` and `knowledge_base_id`.
3. **Retrieval**:
   - Hybrid search combining `pgvector` cosine similarity + PostgreSQL full-text search (`ts_rank`), strictly filtered by `tenant_id` and `knowledge_base_id` (enforced by RLS).
   - Optional reranking step and citation mapping back to source document/page.

## 5. LangGraph Agent Orchestration & Safety

- Agents are compiled **LangGraph** state graphs with PostgreSQL-backed checkpointing (`langgraph-checkpoint-postgres`) so long-running or approval-paused executions survive restarts.
- **Tool Permissions**: Each agent binds an explicit allowlist of tools. Tools execute with the invoking tenant's context and never accept raw SQL or arbitrary shell commands.
- **Human-in-the-Loop (HITL)**: Destructive or financial tools (e.g., issuing a refund, sending bulk emails, modifying an order) trigger a LangGraph `interrupt`, creating an approval task in the portal; execution resumes only after an authorized human approves.
- **Evaluation & Observability**: Every run records latency, token counts, prompt version, retrieved chunk IDs, tool calls, and optional human feedback/CSAT.
