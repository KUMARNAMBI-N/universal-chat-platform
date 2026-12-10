# Organization Management API (Phase 2A — Internal ERP)

Base path: `/api/v1/internal/organization`

All endpoints require an authenticated **Internal ERP** principal (`scope = internal`) with persistent PostgreSQL RBAC permissions. Tenant-only users always receive `403 Forbidden`.

## Endpoints & Required Permissions

| Method | Endpoint | Required Permission(s) | Description |
| :--- | :--- | :--- | :--- |
| `POST` | `/companies` | `organization:companies:create` | Create internal operating company |
| `GET` | `/companies` | `organization:companies:read` | Paginated list (`page`, `page_size`, `status`, `q`, `sort`) |
| `GET` | `/companies/{company_id}` | `organization:companies:read` | Fetch single company |
| `PATCH` | `/companies/{company_id}` | `organization:companies:update` | Partial update (supports `expected_version` optimistic locking) |
| `POST` | `/companies/{company_id}/archive` | `organization:companies:archive` | Archive company (blocked if active departments/teams/designations exist) |
| `POST` | `/companies/{company_id}/departments` | `organization:departments:create` | Create department (validates company & parent hierarchy) |
| `GET` | `/companies/{company_id}/departments` | `organization:departments:read` | Paginated list (`status`, `parent_department_id`, `q`, `sort`) |
| `GET` | `/departments/{department_id}` | `organization:departments:read` | Fetch single department |
| `PATCH` | `/departments/{department_id}` | `organization:departments:update` | Update department (prevents self & multi-hop cycles) |
| `POST` | `/departments/{department_id}/archive` | `organization:departments:archive` | Archive department (blocked if active child departments/teams exist) |
| `POST` | `/companies/{company_id}/teams` | `organization:teams:create` | Create team (validates same-company department) |
| `GET` | `/companies/{company_id}/teams` | `organization:teams:read` | Paginated list (`status`, `department_id`, `q`, `sort`) |
| `GET` | `/teams/{team_id}` | `organization:teams:read` | Fetch single team |
| `PATCH` | `/teams/{team_id}` | `organization:teams:update` | Update team or reassign department |
| `POST` | `/teams/{team_id}/archive` | `organization:teams:archive` | Archive team |
| `POST` | `/companies/{company_id}/designations` | `organization:designations:create` | Create company designation |
| `GET` | `/companies/{company_id}/designations` | `organization:designations:read` | Paginated list (`status`, `level`, `q`, `sort`) |
| `GET` | `/designations/{designation_id}` | `organization:designations:read` | Fetch single designation |
| `PATCH` | `/designations/{designation_id}` | `organization:designations:update` | Update designation |
| `POST` | `/designations/{designation_id}/archive` | `organization:designations:archive` | Archive designation |
| `GET` | `/companies/{company_id}/structure` | `organization:companies:read`, `organization:departments:read`, `organization:teams:read` | Nested department tree, teams, heads, managers, designation count |

## Phase 2B HR Integration Points

- `erp.departments.head_user_id` and `erp.teams.manager_user_id` currently reference active internal `core.users.id` records.
- In Phase 2B (HR), `erp.employees` will link `user_id`, `company_id`, `department_id`, `team_id`, and `designation_id`, and manager validation will additionally enforce that the assigned manager holds an active employee record in the same `company_id`.
- `GET /companies/{company_id}/structure` will be extended to include department/team member counts or employee summaries from `erp.employees`.
