# Internal CRM & Sales Management API (Phase 2C — Internal ERP)

> **Module 4 Update:** See [MODULE4_INTERNAL_CRM_API.md](file:///d:/MY%20COMPANY/chats%20application/docs/MODULE4_INTERNAL_CRM_API.md), [MODULE4_INTERNAL_CRM_ARCHITECTURE.md](file:///d:/MY%20COMPANY/chats%20application/docs/MODULE4_INTERNAL_CRM_ARCHITECTURE.md), [MODULE4_INTERNAL_CRM_DATABASE.md](file:///d:/MY%20COMPANY/chats%20application/docs/MODULE4_INTERNAL_CRM_DATABASE.md), and [MODULE4_INTERNAL_CRM_SECURITY.md](file:///d:/MY%20COMPANY/chats%20application/docs/MODULE4_INTERNAL_CRM_SECURITY.md) for the complete Module 4 endpoints and architecture.

Base path: `/api/v1/internal/crm`

All endpoints require an authenticated **Internal ERP** principal (`scope = internal`) with persistent PostgreSQL RBAC permissions.

## Endpoints & Required Permissions

- **Lead Sources**: `GET /lead-sources` (`crm:leads:read`), `POST /lead-sources` (`crm:leads:create`)
- **Leads**: `POST /leads` (`crm:leads:create`), `GET /leads` (`crm:leads:read`), `GET /leads/{id}` (`crm:leads:read`), `PATCH /leads/{id}` (`crm:leads:update`), `POST /leads/{id}/assign` (`crm:leads:assign`), `GET /leads/{id}/assignments` (`crm:leads:read`), `POST /leads/{id}/convert` (`crm:leads:convert`)
- **Prospects**: `POST /prospects` (`crm:prospects:create`), `GET /prospects` (`crm:prospects:read`), `GET /prospects/{id}` (`crm:prospects:read`), `PATCH /prospects/{id}` (`crm:prospects:update`)
- **Contacts**: `POST /contacts` (`crm:contacts:create`), `GET /contacts` (`crm:contacts:read`), `GET /contacts/{id}` (`crm:contacts:read`), `PATCH /contacts/{id}` (`crm:contacts:update`)
- **Pipelines & Stages**: `POST /pipelines` (`crm:pipelines:manage`), `GET /pipelines` (`crm:pipelines:read`), `PATCH /pipelines/{id}` (`crm:pipelines:manage`), `POST /pipelines/{id}/stages` (`crm:pipelines:manage`), `GET /pipelines/{id}/stages` (`crm:pipelines:read`), `PATCH /pipeline-stages/{stage_id}` (`crm:pipelines:manage`)
- **Opportunities**: `POST /opportunities` (`crm:opportunities:create`), `GET /opportunities` (`crm:opportunities:read`), `GET /opportunities/{id}` (`crm:opportunities:read`), `PATCH /opportunities/{id}` (`crm:opportunities:update`), `POST /opportunities/{id}/stage` (`crm:opportunities:update`, plus `crm:opportunities:close` for won/lost stages), `GET /opportunities/{id}/history` (`crm:opportunities:read`)
- **Activities & Follow-ups**: `POST /activities` (`crm:activities:create`), `GET /activities` (`crm:activities:read`, supports `overdue_only=true`), `PATCH /activities/{id}` (`crm:activities:update`)
- **HR Integration & Summary**: `POST /employees/reassign-workload` (`crm:leads:assign`, `crm:opportunities:update`), `GET /companies/{company_id}/summary` (`crm:leads:read`, `crm:opportunities:read`)

## Phase 2D Client Management Integration Boundary

- Converting a lead creates `erp.prospects`, optional `erp.contacts`, and optional `erp.opportunities` — it **never** automatically creates an ERP client or provisions a `core.tenants` record.
- In Phase 2D, won opportunities (`status = 'won'`) and verified prospects will feed an explicit Client Onboarding workflow linking `erp.clients` -> `core.tenants`.
