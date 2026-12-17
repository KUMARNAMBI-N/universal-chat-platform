# Module 4 — Internal CRM & Sales Management API Reference

Base prefixes:
- Internal authenticated APIs: `/api/v1/internal/crm`
- Public lead-capture API: `/api/v1/public/crm`

All internal endpoints require a valid internal JWT (`scope="internal"`), active user session, and the corresponding `crm:*` permission. Standard responses use `APIResponse[T]` or `PaginatedResponse[T]`.

## 1. Public Endpoint

| Method | Path | Rate Limit | Description |
| --- | --- | --- | --- |
| `POST` | `/api/v1/public/crm/leads/capture` | Redis IP + company-code burst | Captures inbound web/form leads and returns only `{lead_number, captured: true}`. |

## 2. Accounts, Contacts & Leads (`/api/v1/internal/crm`)

- `POST /prospects/{prospect_id}/team` (`crm:prospects:update`) — Add account team member.
- `POST /prospects/{prospect_id}/notes` (`crm:prospects:update`) — Add pinned/standard account note.
- `POST /prospects/merge` (`crm:prospects:merge`) — Merge source account into target account.
- `GET /contacts/{contact_id}/sensitive` (`crm:contacts:sensitive_read`) — Retrieve sensitive contact PII.
- `POST /contacts/{contact_id}/relationships` (`crm:contacts:update`) — Link related contacts.
- `POST /contacts/merge` (`crm:contacts:merge`) — Merge duplicate contacts.
- `POST /leads/{lead_id}/disqualify` (`crm:leads:update`) — Mark lead unqualified or lost with reason.
- `POST /leads/{lead_id}/reengage` (`crm:leads:update`) — Re-open disqualified/lost lead.
- `POST /leads/merge` (`crm:leads:merge`) — Merge duplicate leads.
- `POST /scoring/rules` (`crm:leads:scoring_manage`) — Create configurable scoring rule.
- `POST /leads/{lead_id}/score/evaluate` (`crm:leads:update`) — Evaluate scoring rules & auto-qualify.
- `POST /leads/{lead_id}/score/adjust` (`crm:leads:scoring_manage`) — Manual score adjustment with audit history.
- `GET /leads/{lead_id}/score-history` (`crm:leads:read`) — List immutable score history.
- `POST /assignment-rules` (`crm:leads:assign`) — Create round-robin/rule/territory assignment rule.
- `POST /leads/{lead_id}/auto-assign` (`crm:leads:assign`) — Concurrency-safe auto-assignment.

## 3. Campaigns, Territories & Sales Teams

- `POST /campaigns` (`crm:campaigns:create`)
- `POST /campaigns/{campaign_id}/members` (`crm:campaigns:update`)
- `POST /campaigns/attributions` (`crm:campaigns:update`) — Record `first_touch`, `last_touch`, or `multi_touch` attribution.
- `GET /campaigns/{campaign_id}/roi` (`crm:campaigns:read`)
- `POST /territories` (`crm:territories:manage`)
- `POST /territories/{territory_id}/assign` (`crm:territories:manage`)
- `POST /sales-teams` (`crm:teams:manage`)
- `POST /sales-teams/{sales_team_id}/members` (`crm:teams:manage`)

## 4. Pipelines, Opportunities & Multi-Currency

- `POST /pipelines/{pipeline_id}/clone` (`crm:pipelines:manage`)
- `GET /opportunities/stalled` (`crm:opportunities:read`)
- `POST /opportunities/{opportunity_id}/line-items` (`crm:opportunities:update`)
- `POST /opportunities/{opportunity_id}/commercial-links` (`crm:opportunities:update`)
- `POST /opportunities/{opportunity_id}/splits` (`crm:opportunities:update`)
- `POST /opportunities/{opportunity_id}/clone` (`crm:opportunities:create`)
- `POST /opportunities/merge` (`crm:opportunities:update`)
- `POST /exchange-rates` (`crm:currencies:manage`)
- `POST /exchange-rates/fetch` (`crm:currencies:manage`)

## 5. Email, Calendar, Targets, Forecasts, Commissions, Sequences, Data & Reports

- `POST /emails/templates` (`crm:emails:manage`)
- `POST /emails/suppress` (`crm:emails:manage`)
- `POST /emails/send` (`crm:emails:send`)
- `POST /emails/messages/{message_id}/bounce` (`crm:emails:manage`)
- `POST /calendar/connections` (`crm:calendar:manage`)
- `POST /calendar/connections/{connection_id}/disconnect` (`crm:calendar:manage`)
- `POST /calendar/events` (`crm:calendar:manage`)
- `POST /targets` (`crm:targets:manage`)
- `POST /forecasts/snapshot` (`crm:forecasts:manage`)
- `POST /commissions/plans` (`crm:commissions:manage`)
- `POST /commissions/periods` (`crm:commissions:manage`)
- `POST /commissions/periods/{period_id}/calculate` (`crm:commissions:manage`)
- `POST /commissions/periods/{period_id}/finalize` (`crm:commissions:approve`)
- `POST /sequences` (`crm:sequences:manage`)
- `POST /sequences/{sequence_id}/enroll` (`crm:sequences:manage`)
- `POST /automation/rules` (`crm:automation:manage`)
- `POST /data/import-csv` (`crm:data:import`)
- `GET /data/export-leads` (`crm:data:export`; PII unredacted only with `crm:contacts:sensitive_read`)
- `GET /reports/operational` (`crm:reports:read`)
- `GET /reports/financial` (`crm:reports:financial_read`)

See [CRM_API.md](file:///d:/MY%20COMPANY/chats%20application/docs/CRM_API.md) for the base Phase 2C endpoints (`leads`, `prospects`, `contacts`, `pipelines`, `opportunities`, `activities`, `summary`).

