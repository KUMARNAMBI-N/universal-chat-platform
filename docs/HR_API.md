# HR & Employee Management API (Phase 2B — Internal ERP Baseline)

> **Module 3 Update:** For the complete Module 3 HR architecture, endpoints (`/api/v1/internal/hr/*`, `/api/v1/employee/*`, `/api/v1/tenant/hr/*`), permissions, PostgreSQL triggers, RLS policies, and Celery tasks, see [HR_MODULE.md](file:///d:/MY%20COMPANY/chats%20application/docs/HR_MODULE.md).

Base path: `/api/v1/internal/hr`

All endpoints require an authenticated **Internal ERP** principal (`scope = internal`) with persistent PostgreSQL RBAC permissions. Sensitive personal data (documents, emergency contacts) requires dedicated permissions separate from `hr:employees:read`.

## Endpoints & Required Permissions

| Method | Endpoint | Required Permission |
| :--- | :--- | :--- |
| `POST` | `/employees` | `hr:employees:create` |
| `GET` | `/employees` | `hr:employees:read` |
| `GET` | `/employees/{employee_id}` | `hr:employees:read` |
| `PATCH` | `/employees/{employee_id}` | `hr:employees:update` |
| `POST` | `/employees/{employee_id}/activate` | `hr:employees:activate` |
| `POST` | `/employees/{employee_id}/suspend` | `hr:employees:suspend` |
| `POST` | `/employees/{employee_id}/terminate` | `hr:employees:terminate` |
| `GET` | `/employees/{employee_id}/assignments` | `hr:assignments:read` |
| `POST` | `/employees/{employee_id}/assignments` | `hr:assignments:manage` |
| `GET` | `/employees/{employee_id}/history` | `hr:assignments:read` |
| `GET` | `/employees/{employee_id}/reporting` | `hr:reporting:read` |
| `PUT` | `/employees/{employee_id}/reporting` | `hr:reporting:manage` |
| `POST` | `/employees/{employee_id}/documents` | `hr:documents:upload` |
| `GET` | `/employees/{employee_id}/documents` | `hr:documents:read` |
| `GET` | `/employees/{employee_id}/documents/{document_id}` | `hr:documents:read` |
| `DELETE` | `/employees/{employee_id}/documents/{document_id}` | `hr:documents:delete` |
| `GET` | `/employees/{employee_id}/emergency-contacts` | `hr:emergency_contacts:read` |
| `POST` | `/employees/{employee_id}/emergency-contacts` | `hr:emergency_contacts:manage` |
| `PATCH` | `/employees/{employee_id}/emergency-contacts/{contact_id}` | `hr:emergency_contacts:manage` |
| `DELETE` | `/employees/{employee_id}/emergency-contacts/{contact_id}` | `hr:emergency_contacts:manage` |

## Employee Lifecycle State Machine

- `draft` -> `active`, `terminated`
- `active` -> `on_leave`, `suspended`, `notice_period`, `terminated`
- `on_leave` -> `active`, `suspended`, `notice_period`, `terminated`
- `suspended` -> `active`, `notice_period`, `terminated`
- `notice_period` -> `active`, `terminated`
- `terminated` -> *(terminal; history preserved; linked `core.users` account never deleted; optional `revoke_user_access=true` suspends user & revokes active sessions with audit event `hr.employee.user_access_revoked`)*

## Document Storage Note

`POST /employees/{employee_id}/documents` registers metadata and generates a traversal-safe S3 object key (`erp/{company_id}/hr_documents/{employee_id}/{doc_id}_{filename}`). Binary file upload via S3 presigned URLs requires live S3/MinIO object storage wiring (deferred until storage deployment).
