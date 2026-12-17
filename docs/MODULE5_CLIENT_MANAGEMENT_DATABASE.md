# Module 5 — Client Management Database Schema

## 1. Migration

- Revision: `20260109_0013` (`20260109_0013_module_5_client_management_complete_.py`, revises `20260108_0012`).
- Fully reversible `upgrade()` and `downgrade()` verified against PostgreSQL 17.7 with `alembic check` zero drift.

## 2. Tables Created (`erp` schema)

- **Core**: `erp.clients`, `erp.client_identifiers`, `erp.client_addresses`, `erp.client_status_history`, `erp.client_ownership_history`, `erp.client_account_teams`, `erp.client_contacts`, `erp.client_contact_history`.
- **Operations**: `erp.client_onboarding_profiles`, `erp.client_onboarding_tasks`, `erp.client_onboarding_history`, `erp.client_service_relationships`, `erp.client_service_history`, `erp.client_communications`, `erp.client_documents`, `erp.client_document_versions`, `erp.client_notes`, `erp.client_activities`.
- **Intelligence & Governance**: `erp.client_health_rules`, `erp.client_health_scores`, `erp.client_health_history`, `erp.client_feedback`, `erp.client_renewals`, `erp.client_segments`, `erp.client_segment_memberships`, `erp.client_approval_records`, `erp.client_import_export_jobs`, `erp.client_settings`.

## 3. Database-Enforced Integrity

- **Hierarchy Cycle Trigger**: `trg_prevent_client_hierarchy_cycle` on `erp.clients` (`BEFORE INSERT OR UPDATE OF parent_client_id`) invokes `erp.prevent_hierarchy_cycle('parent_client_id')` to block circular parent chains concurrently.
- **Check Constraints**: `ck_clients_no_self_parent`, `ck_clients_no_self_merge`, `ck_clients_valid_status`, `ck_client_services_valid_dates`, `ck_health_weight`, `ck_client_approval_sod` (`approver_user_id <> requested_by`).
- **Unique Constraints**: `(company_id, client_number)`, `(company_id, identifier_type, identifier_value)`, `(client_id, employee_id)` on account teams, `(document_id, version_number)`, `(segment_id, client_id)`.
- **FORCE ROW LEVEL SECURITY**: Enabled with `internal_client_plane_isolation` on `erp.clients`, `erp.client_identifiers`, `erp.client_contacts`, `erp.client_documents`, `erp.client_notes`, `erp.client_communications`, `erp.client_approval_records`, `erp.client_health_scores`, and `erp.client_import_export_jobs`.
