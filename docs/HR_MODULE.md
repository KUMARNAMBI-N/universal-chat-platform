# Module 3 — Employee & HR Management Architecture & API Guide

**Scope:** Backend Only (`backend/app/modules/hr/`)  
**Migration:** `20260107_0011_module3_complete_hr.py` (`erp` schema + PostgreSQL triggers + `FORCE ROW LEVEL SECURITY`)

---

## 1. Domain Capabilities Implemented

1. **Employee Master & Extended Lifecycle (`hr/service.py`)**
   - Collision-safe auto employee number (`EMP-{YEAR}-{SEQ}-{4HEX}`) and optional explicit numbering.
   - Branch validation, preferred name, work location, employee category, address/ID/personal metadata separated behind dedicated `hr:employees:sensitive_read` permission (`GET /employees/{id}/sensitive`).
   - 12-state lifecycle state machine (`draft`, `pending_onboarding`, `probation`, `confirmed`, `active`, `on_leave`, `suspended`, `notice_period`, `terminated`, `retired`, `contract_expired`, `archived`), rehire workflow (`/rehire`), and atomic transfer/promotion/demotion (`/transfer-or-promote`).
2. **Employment Contracts & Immutable Versioning (`hr/models.py`, `hr/service.py`)**
   - Supports permanent, fixed-term, temporary, probationary, internship, consultant, and contractor agreements (`erp.employment_contracts`).
   - Approval, amendment, and renewal snapshots stored in append-only `erp.employment_contract_versions`.
3. **Organization Integration & Hierarchy Cycle Prevention**
   - Primary (`uq_employee_assignments_current` partial unique index: `is_current IS TRUE AND assignment_type = 'primary'`) and secondary effective-dated assignments integrated with Module 1 companies, branches, departments, teams (`TeamMembership` synchronization), and designations.
   - Future-dated assignments activated automatically via `activate_due_future_assignments`.
   - Service-level `WITH FOR UPDATE` cycle check + PostgreSQL trigger `erp.prevent_reporting_hierarchy_cycle()` with `pg_advisory_xact_lock` on `erp.employee_reporting_relationships`.
4. **Recruitment / ATS (`hr/talent_service.py`, `hr/talent_router.py`)**
   - Job requisitions (`approve` / `publish`), configurable `RecruitmentStage`s, candidate duplicate & consent enforcement, applications w/ `stage_history`, interview scheduling w/ panel validation, interview scorecards, and offers.
   - Accepted offers atomically lock requisition rows (`WITH FOR UPDATE`), increment `headcount_filled`, and optionally convert candidates to `pending_onboarding` employees.
5. **Onboarding & Offboarding (`hr/talent_service.py`)**
   - Templates & dependency-ordered `OnboardingTask` DAGs (`depends_on_task_id` prerequisite enforcement).
   - Safe Module 2 `core.users` login provisioning during onboarding (strictly enforces internal scope and blocks `platform_super_admin` escalation) + outbox notifications.
   - Offboarding clearances (`department`, `manager`, `payroll`, `hr`) required prior to finalization: revokes active `UserSession`s, suspends `User` login, closes assignments/reporting/`TeamMembership`, transitions employee to `archived`, and retains contracts/payroll/financial/legal records.
6. **Attendance, Timesheets & Biometric Adapter (`hr/workforce_service.py`, `hr/workforce_router.py`)**
   - `BiometricAdapterProtocol` + `StandardBiometricAdapter`, configurable `AttendancePolicy`, duplicate check-in/out guards, timezone-aware (`ZoneInfo`) & cross-midnight check-out pairing, missing punch detection, attendance corrections, and daily/weekly timesheets w/ billable hours & resubmission.
7. **Leave, Holidays & Shifts (`hr/workforce_service.py`)**
   - Holiday calendars (`HolidayCalendar`, `Holiday`), `LeaveType`, `LeavePolicy`, transactional `WITH FOR UPDATE` `LeaveBalance` ledgers + append-only `LeaveTransaction`s, weekend/holiday-aware working-day calculation, partial-day (`first_half`/`second_half`) support, overlap rejection, and manager/HR separation-of-duties approval.
   - Cross-midnight/timezone `ShiftDefinition`s, `ShiftAssignment` conflict checks, and `ShiftSwap`s.
8. **Payroll, Benefits, Expenses & Pluggable Tax Strategy (`hr/payroll_service.py`)**
   - Pluggable `TaxStrategyProtocol` & `JurisdictionTaxRegistry` resolving `(country_code, region_code, tax_year)` (US-FED, US-CA, GB-PAYE, IN-NEW, and generic progressive fallback).
   - `SalaryStructure` + `SalaryComponent`s, effective-dated `EmployeeCompensation`, `PayrollPeriod`, `preview` -> `approve` -> `finalize` (generating versioned `Payslip`s, `PayrollPayment`s, & outbox notifications), and immutable `reverse` adjustment runs.
   - Benefit plan eligibility rules & expense claims w/ receipt keys & reimbursement.
9. **Performance, Learning, S3 Presigned Documents & Centralized Approvals**
   - Performance cycles, KRAs/goals, self/manager/peer reviews & PIPs.
   - Training catalog, enrollments (auto-upserting `EmployeeSkill`), certifications w/ expiry scans, and skill-gap analysis.
   - AWS SigV4 presigned PUT/GET URLs via `S3PresignedStorageClient` (`app/infrastructure/storage.py`), verification workflow, and retention metadata.
   - Multi-level `HRApprovalRequest` / `HRApprovalStep` engine enforcing separation of duties (no self-approval) and delegation.
10. **Employee Self-Service (`/api/v1/employee/*`) & Tenant HR RLS (`/api/v1/tenant/hr/*`)**
    - ESS strictly bound to `employee.user_id == principal.user_id`; `/employee/manager/team/*` strictly enforces `direct_reports`.
    - Tenant HR endpoints use `get_tenant_scoped_session` with PostgreSQL `FORCE ROW LEVEL SECURITY` (`dual_plane_tenant_isolation`) across `erp.employees`, `erp.hr_approval_requests`, `erp.hr_attendance_records`, `erp.hr_leave_types`, and `erp.hr_leave_requests`.

---

## 2. Celery Background Jobs (`hr/tasks.py`, `"hr"` queue)

| Task Name | Purpose |
|---|---|
| `app.modules.hr.tasks.activate_due_future_assignments` | Activates scheduled future assignments whose `effective_start_date <= as_of_date` |
| `app.modules.hr.tasks.run_daily_hr_reminders` | Queues transactional outbox reminders for expiring contracts & certifications and tracks overdue onboarding tasks |
| `app.modules.hr.tasks.accrue_monthly_leave_balances` | Runs transactional monthly leave balance accruals per active company |
