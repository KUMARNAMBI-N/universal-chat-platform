# Organization Management API (Module 1 — Internal ERP)

Base path: `/api/v1/internal/organization`

All endpoints require an authenticated **Internal ERP** principal (`scope = internal`) with persistent PostgreSQL RBAC permissions. Tenant-only users always receive `403 Forbidden`. All `erp.*` organization tables are Plane 1 Internal ERP data protected by internal RBAC and strict company-boundary validation (never client-tenant RLS).

## Database Tables (`erp` schema)

- `erp.companies` — Legal entities, parent/subsidiary hierarchy (`parent_company_id`), billing address, business info, fiscal year & calendar config, full lifecycle (`active`, `inactive`, `suspended`, `deactivated`, `archived`).
- `erp.branches` — Physical/operational branches per company with `parent_branch_id` hierarchy, headquarters uniqueness, manager (`core.users` + active `erp.employees` in same company), lifecycle.
- `erp.departments` — Hierarchical departments with optional `branch_id`, `location`, structured `budget_metadata`, `head_user_id`, lifecycle.
- `erp.teams` — Operational teams with optional `branch_id`, `department_id`, `parent_team_id` hierarchy, `manager_user_id`, lifecycle.
- `erp.team_memberships` — HR-validated active and historical team memberships (`erp.employees`), supporting multi-team membership governed by company operational preferences (`allow_multi_team_membership`).
- `erp.designations` — Hierarchical designations with `job_title`, `level`, `job_grade`, `parent_designation_id`, `rank_metadata`, lifecycle.
- `erp.organization_settings` & `erp.organization_settings_history` — Versioned, Pydantic-validated (`extra="forbid"`) configuration scoped to `company`, `branch`, or `department` with immutable change history.
- `erp.organization_history` — Immutable lifecycle and mutation ledger for companies, branches, departments, teams, and designations (paired with `core.audit_logs`).

## Endpoints & Required Permissions

### Companies
| Method | Endpoint | Required Permission(s) | Description |
| :--- | :--- | :--- | :--- |
| `POST` | `/companies` | `organization:companies:create` | Create company or subsidiary (`parent_company_id`) |
| `GET` | `/companies` | `organization:companies:read` | Paginated list (`status`, `parent_company_id`, `country`, `q`, `sort`) |
| `GET` | `/companies/hierarchy` | `organization:companies:read`, `organization:structure:read` | Full company & subsidiary hierarchy forest |
| `GET` | `/companies/{company_id}` | `organization:companies:read` | Fetch single company |
| `PATCH` | `/companies/{company_id}` | `organization:companies:update` | Partial update with `expected_version` optimistic locking |
| `POST` | `/companies/{company_id}/activate` | `organization:companies:activate` | Activate suspended/inactive/deactivated company |
| `POST` | `/companies/{company_id}/suspend` | `organization:companies:suspend` | Suspend company |
| `POST` | `/companies/{company_id}/deactivate` | `organization:companies:deactivate` | Deactivate company |
| `POST` | `/companies/{company_id}/archive` | `organization:companies:archive` | Archive company (blocked if active subsidiaries, branches, depts, teams, designations, or employees exist) |
| `POST` | `/companies/{company_id}/restore` | `organization:companies:restore` | Restore archived company to active status |
| `GET` | `/companies/{company_id}/history` | `organization:companies:read` | Paginated lifecycle & change history |
| `GET` | `/companies/{company_id}/settings` | `organization:settings:read` | Fetch stored company settings overrides |
| `PUT` | `/companies/{company_id}/settings` | `organization:settings:manage` | Replace versioned company settings (`expected_config_version`, `reset_fields`) |
| `PATCH` | `/companies/{company_id}/settings` | `organization:settings:manage` | Incrementally patch or reset specific company settings fields |
| `GET` | `/companies/{company_id}/settings/effective` | `organization:settings:read` | Resolve effective company settings with per-field source provenance |
| `GET` | `/companies/{company_id}/settings/history` | `organization:settings:read` | Paginated configuration version history |

### Branches
| Method | Endpoint | Required Permission(s) | Description |
| :--- | :--- | :--- | :--- |
| `POST` | `/companies/{company_id}/branches` | `organization:branches:create` | Create branch (enforces single active headquarters per company) |
| `GET` | `/companies/{company_id}/branches` | `organization:branches:read` | Paginated list (`status`, `branch_type`, `parent_branch_id`, `q`, `sort`) |
| `GET` | `/companies/{company_id}/branches/hierarchy` | `organization:branches:read`, `organization:structure:read` | Hierarchical branch tree |
| `GET` | `/branches/{branch_id}` | `organization:branches:read` | Fetch single branch |
| `PATCH` | `/branches/{branch_id}` | `organization:branches:update` | Update branch (prevents parent cycles & cross-company links) |
| `POST` | `/branches/{branch_id}/activate` | `organization:branches:activate` | Activate branch |
| `POST` | `/branches/{branch_id}/suspend` | `organization:branches:suspend` | Suspend branch |
| `POST` | `/branches/{branch_id}/archive` | `organization:branches:archive` | Archive branch (blocked if active child branches/depts/teams exist) |
| `GET` | `/branches/{branch_id}/structure` | `organization:branches:read`, `organization:structure:read` | Branch-specific structure (child branches, departments, teams) |
| `GET` | `/branches/{branch_id}/history` | `organization:branches:read` | Paginated branch lifecycle history |
| `GET` | `/branches/{branch_id}/settings` | `organization:settings:read` | Fetch stored branch settings overrides |
| `PUT` | `/branches/{branch_id}/settings` | `organization:settings:manage` | Replace versioned branch settings overrides |
| `PATCH` | `/branches/{branch_id}/settings` | `organization:settings:manage` | Incrementally patch or reset specific branch settings fields |
| `GET` | `/branches/{branch_id}/settings/effective` | `organization:settings:read` | Resolve effective settings (`Company -> Branch`) with provenance |
| `GET` | `/branches/{branch_id}/settings/history` | `organization:settings:read` | Paginated branch settings history |

### Departments
| Method | Endpoint | Required Permission(s) | Description |
| :--- | :--- | :--- | :--- |
| `POST` | `/companies/{company_id}/departments` | `organization:departments:create` | Create department (validates company, branch, parent hierarchy, head) |
| `GET` | `/companies/{company_id}/departments` | `organization:departments:read` | Paginated list (`status`, `branch_id`, `parent_department_id`, `q`, `sort`) |
| `GET` | `/departments/{department_id}` | `organization:departments:read` | Fetch single department |
| `PATCH` | `/departments/{department_id}` | `organization:departments:update` | Update department, location, budget metadata, branch, or parent |
| `POST` | `/departments/{department_id}/activate` | `organization:departments:activate` | Activate department |
| `POST` | `/departments/{department_id}/suspend` | `organization:departments:suspend` | Suspend department |
| `POST` | `/departments/{department_id}/archive` | `organization:departments:archive` | Archive department (blocked if active child depts, teams, or assignments exist) |
| `GET` | `/departments/{department_id}/hierarchy` | `organization:departments:read`, `organization:structure:read` | Department subtree with child depts, teams, and placed HR employees |
| `GET` | `/departments/{department_id}/history` | `organization:departments:read` | Paginated department lifecycle history |
| `GET` | `/departments/{department_id}/settings` | `organization:settings:read` | Fetch stored department settings overrides |
| `PUT` | `/departments/{department_id}/settings` | `organization:settings:manage` | Replace versioned department settings overrides |
| `PATCH` | `/departments/{department_id}/settings` | `organization:settings:manage` | Incrementally patch or reset specific department settings fields |
| `GET` | `/departments/{department_id}/settings/effective` | `organization:settings:read` | Resolve effective settings (`Company -> Branch -> Department`) with provenance |
| `GET` | `/departments/{department_id}/settings/history` | `organization:settings:read` | Paginated department settings history |

### Teams & Team Memberships
| Method | Endpoint | Required Permission(s) | Description |
| :--- | :--- | :--- | :--- |
| `POST` | `/companies/{company_id}/teams` | `organization:teams:create` | Create team (validates company, branch, department, parent team, manager) |
| `GET` | `/companies/{company_id}/teams` | `organization:teams:read` | Paginated list (`status`, `branch_id`, `department_id`, `parent_team_id`, `q`, `sort`) |
| `GET` | `/teams/{team_id}` | `organization:teams:read` | Fetch single team |
| `PATCH` | `/teams/{team_id}` | `organization:teams:update` | Update team or hierarchy (prevents cycles) |
| `POST` | `/teams/{team_id}/activate` | `organization:teams:activate` | Activate team |
| `POST` | `/teams/{team_id}/suspend` | `organization:teams:suspend` | Suspend team |
| `POST` | `/teams/{team_id}/archive` | `organization:teams:archive` | Archive team (blocked if active sub-teams, members, or assignments exist) |
| `GET` | `/teams/{team_id}/history` | `organization:teams:read` | Paginated team lifecycle & membership history |
| `GET` | `/teams/{team_id}/members` | `organization:teams:members_read` | Paginated active or historical team members (`active_only=true|false`) |
| `POST` | `/teams/{team_id}/members` | `organization:teams:members_manage` | Add active HR employee to team (respects `allow_multi_team_membership`) |
| `DELETE` | `/teams/{team_id}/members/{employee_id}` | `organization:teams:members_manage` | Remove member while preserving historical record (`effective_end_date`, `reason`) |

### Designations
| Method | Endpoint | Required Permission(s) | Description |
| :--- | :--- | :--- | :--- |
| `POST` | `/companies/{company_id}/designations` | `organization:designations:create` | Create designation (`job_title`, `level`, `job_grade`, `parent_designation_id`) |
| `GET` | `/companies/{company_id}/designations` | `organization:designations:read` | Paginated list (`status`, `level`, `job_grade`, `parent_designation_id`, `q`, `sort`) |
| `GET` | `/companies/{company_id}/designations/hierarchy` | `organization:designations:read`, `organization:structure:read` | Hierarchical designation tree |
| `GET` | `/designations/{designation_id}` | `organization:designations:read` | Fetch single designation |
| `PATCH` | `/designations/{designation_id}` | `organization:designations:update` | Update designation or parent hierarchy (prevents cycles) |
| `POST` | `/designations/{designation_id}/activate` | `organization:designations:activate` | Activate designation |
| `POST` | `/designations/{designation_id}/suspend` | `organization:designations:suspend` | Suspend designation |
| `POST` | `/designations/{designation_id}/archive` | `organization:designations:archive` | Archive designation (blocked if active child designations or assignments exist) |
| `GET` | `/designations/{designation_id}/history` | `organization:designations:read` | Paginated designation lifecycle history |

### Organization Structure & Search Engine
| Method | Endpoint | Required Permission(s) | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/companies/{company_id}/structure` | `organization:companies:read`, `organization:departments:read`, `organization:teams:read` | Full company structure: subsidiaries, branch tree, department tree with HR employee placements, nested teams with active members, unassigned teams, designation count |
| `GET` | `/companies/{company_id}/structure/search` | `organization:companies:read`, `organization:structure:read` | Search & filter across branches, departments, teams, designations, and employees (`q`, `entity_type`, `branch_id`, `status`, `limit`) |

## Hierarchical Settings Inheritance & Precedence

- Effective resolution order: **Platform Defaults → Company → Branch → Department**.
- **Omitted fields** in a child scope are not stored in `settings_data` and automatically inherit from the parent scope without mutating parent records.
- **Explicit `null`**: Rejected (`422`) for non-nullable fields; accepted for nullable fields (e.g., `calendar.holiday_calendar_ref`) to explicitly override a parent's non-null value.
- **Resetting overrides**: Pass dot-path keys in `reset_fields` (e.g., `["timezone", "calendar.business_hours.start_time"]`) on `PUT` or `PATCH` to delete child overrides and restore inheritance from parent.
- `GET .../{id}/settings/effective` returns `inheritance_chain`, strictly validated `effective_settings`, and per-field `sources` provenance (`"default" | "company" | "branch" | "department"`).

## Concurrent Hierarchy Cycle Safety

- All five hierarchies (`erp.companies`, `erp.branches`, `erp.departments`, `erp.teams`, `erp.designations`) are protected at **two layers**:
  1. Application transaction-scoped PostgreSQL advisory locks (`pg_advisory_xact_lock`) + fresh committed ancestor reads (`populate_existing=True`).
  2. Database-enforced PostgreSQL `BEFORE INSERT OR UPDATE` triggers (`erp.prevent_hierarchy_cycle()`, migration `20260105_0008`) that serialize concurrent edge updates and reject any self or multi-hop cycle with `ERRCODE = '23514'` even for direct SQL bypassing the application layer.

## HR Integration

- Manager/head fields (`erp.branches.manager_user_id`, `erp.departments.head_user_id`, `erp.teams.manager_user_id`) require an active internal `core.users` record holding an active `erp.employees` record in the same company.
- `erp.team_memberships` references `erp.employees` directly and prevents cross-company or inactive employee additions.
- `GET /companies/{company_id}/structure` and `GET /departments/{department_id}/hierarchy` surface live HR employee placements from `erp.employee_assignments` (`is_current = TRUE`) and team memberships from `erp.team_memberships` (`is_active = TRUE`).
