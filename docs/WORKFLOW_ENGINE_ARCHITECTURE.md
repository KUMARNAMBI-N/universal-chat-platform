# Workflow Engine Architecture

## 1. Purpose

The Workflow Automation Engine enables internal teams and clients to compose event-driven, scheduled, and webhook-triggered business automations as Directed Acyclic Graphs (DAGs).

## 2. Core Concepts

- **Workflow Definition**: Versioned DAG of nodes and edges stored in `automation.workflow_versions` (JSON schema validated before activation).
- **Triggers**:
  - **Domain Event**: Subscribes to platform events (e.g., `crm.lead.created`, `commerce.order.paid`, `website.form.submitted`).
  - **Webhook**: Unique tenant-scoped inbound URL with secret verification.
  - **Schedule**: Cron expression evaluated by Celery Beat.
  - **Manual / API**: Triggered from UI, AI Agent tool, or external API.
- **Node Types**:
  - `condition` (safe expression evaluator — never Python `eval()`!)
  - `transform` (JSONPath / template mapping)
  - `http_request` (SSRF-protected outbound HTTP call with timeout & retry)
  - `integration_action` (Email, WhatsApp, Slack, Google, Stripe, CRM)
  - `ai_step` (LLM classification, summarization, or agent invocation)
  - `delay` (durable timer scheduled via Celery ETA/countdown)
  - `human_approval` (pauses run until approved/rejected in portal)

## 3. Execution & Reliability Model

```mermaid
flowchart TD
    Trigger["Trigger (Event / Cron / Webhook)"] --> Enqueue["Create workflow_run (pending)\nEnqueue Celery Task"]
    Enqueue --> Worker["Workflow Worker\n(Bind Tenant RLS Context)"]
    Worker --> Step["Execute Node"]
    Step -->|Success| Next{"More Nodes?"}
    Next -->|Yes| Step
    Next -->|No| Complete["Mark workflow_run = succeeded"]
    Step -->|Transient Failure| Retry{"Retries Left?"}
    Retry -->|Yes| Backoff["Exponential Backoff Re-enqueue"]
    Retry -->|No| DLQ["Mark failed + Dead-Letter Alert"]
```

## 4. Safety & Guardrails

1. **No Arbitrary Code Execution**: Conditions and expressions use a restricted AST/sandboxed expression parser (e.g., CEL-like or safe operator tree)—never `eval()` or `exec()`.
2. **SSRF Protection**: `http_request` nodes resolve DNS and block private/loopback/link-local IP ranges (`127.0.0.0/8`, `10.0.0.0/8`, `169.254.169.254`, `::1`).
3. **Execution Limits**: Per-run max step count (prevents infinite loops), per-step timeout (default 30s), and per-tenant concurrency caps.
4. **Idempotency & Observability**: Every node execution writes an immutable `workflow_step_logs` entry with inputs, redacted outputs, duration, and error details.
