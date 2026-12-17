# Module 5 — Client Management API Reference

Base prefix: `/api/v1/internal/clients` (requires `scope="internal"` JWT and `clients:*` RBAC permissions).

## 1. Client Master, Conversion, Lifecycle, Hierarchy & Contacts

- `POST ""` (`clients:create`) — Create client profile with collision-safe client number.
- `POST /convert-from-crm` (`clients:create`) — Convert CRM prospect & contacts into a client.
- `POST /merge` (`clients:merge`) — Merge duplicate client records transactionally.
- `GET ""` (`clients:read`) — Paginated search/filter by `q`, `status`, `industry`, `country`, `owner_employee_id`, `service_item_code`.
- `GET /{client_id}` (`clients:read`) — Get client details.
- `PATCH /{client_id}` (`clients:update`) — Optimistic-concurrency update (blocked for archived/closed clients).
- `POST /{client_id}/lifecycle` (`clients:activate`) — Validated lifecycle state transition.
- `POST /{client_id}/ownership` (`clients:assign`) — Transfer ownership to active HR employee.
- `POST /{client_id}/identifiers` (`clients:update`) — Add unique company-scoped identifier.
- `POST /{client_id}/addresses` (`clients:update`) — Add registered/billing/shipping/branch address.
- `POST /{client_id}/team` (`clients:assign`) — Add active employee to client account team.
- `GET /{client_id}/hierarchy` (`clients:read`) — Retrieve client parent/children hierarchy tree.
- `POST /{client_id}/contacts` (`clients:contacts:write`) — Add client contact (optionally linked to CRM contact).
- `PATCH /{client_id}/contacts/{contact_id}` (`clients:contacts:write`) — Update contact & log history.

## 2. Onboarding, Services, Comms, Documents, Notes & Activities

- `POST /{client_id}/onboarding` (`clients:update`) — Initialize onboarding profile & tasks.
- `POST /{client_id}/onboarding/tasks/{task_id}/verify` (`clients:update`) — Verify checklist task & recompute progress.
- `POST /{client_id}/onboarding/handoff-provisioning` (`clients:activate`) — Hand off approved client to Module 6.
- `POST /{client_id}/services` (`clients:update`) — Link Module 7 service/product/package & Module 8 contract.
- `POST /{client_id}/services/{service_id}/transition` (`clients:update`) — Activate, suspend, upgrade, downgrade, or cancel service.
- `POST /{client_id}/communications` (`clients:communications:write`) — Log or dispatch email via transactional outbox (enforces contact opt-out).
- `POST /{client_id}/documents` (`clients:documents:write`) — Create document metadata & SigV4 presigned upload URL.
- `GET /{client_id}/documents/{document_id}/download` (`clients:documents:read`; restricted docs require `clients:documents:verify`) — Get SigV4 presigned download URL.
- `POST /{client_id}/documents/{document_id}/verify` (`clients:documents:verify`) — Verify compliance/identity document.
- `POST /{client_id}/notes` (`clients:update`), `GET /{client_id}/notes` (`clients:notes:read`; private notes gated by `clients:notes:private_read`), `PATCH /{client_id}/notes/{note_id}` (`clients:update`).
- `POST /{client_id}/activities` (`clients:update`), `POST /{client_id}/activities/{activity_id}/complete` (`clients:update`).

## 3. Health, Feedback, Renewals, Segments, Approvals, Data & Reports

- `POST /health/rules` (`clients:settings:manage`) — Create configurable health rule.
- `POST /{client_id}/health/calculate` (`clients:health:read`) — Compute health score & source attribution.
- `POST /{client_id}/feedback` (`clients:update`) — Record NPS/CSAT feedback.
- `POST /{client_id}/renewals` (`clients:update`) — Track renewal & churn risk.
- `POST /segments` (`clients:settings:manage`) — Create & evaluate manual/rule-based segment.
- `POST /{client_id}/approvals` (`clients:update`), `POST /{client_id}/approvals/{approval_id}/decide` (`clients:approvals:manage` with SoD).
- `GET /{client_id}/summaries` (`clients:read`; `include_financial=true` requires `clients:financial_summary:read`) — Module 9/10/13 boundary summaries.
- `POST /data/import-csv` (`clients:import`), `GET /data/export-csv` (`clients:export`; unredacted PII requires `clients:contacts:read` + `clients:financial_summary:read`).
- `GET /reports/analytics` (`clients:reports:read`) — Client counts, lifecycle, industry, at-risk, onboarding & renewal metrics.
- `PUT /settings/{company_id}` (`clients:settings:manage`) — Configure numbering, dormancy, classifications & custom fields.
