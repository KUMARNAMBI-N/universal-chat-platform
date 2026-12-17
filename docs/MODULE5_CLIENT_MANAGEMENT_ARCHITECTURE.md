# Module 5 — Client Management Architecture

## 1. Domain Boundary

Module 5 (`backend/app/modules/clients/`) implements **Internal ERP Client Management** in the `erp` schema under `/api/v1/internal/clients`.

- **Distinct from Module 4 CRM**: Internal CRM manages leads, prospects, and sales pipelines. A CRM `Prospect` and its `Contact`s become a `Client` and `ClientContact`s via explicit conversion (`POST /api/v1/internal/clients/convert-from-crm`) without duplicating contact identities.
- **Distinct from Module 6 Tenant Provisioning**: Module 5 coordinates business onboarding readiness, checklists, and approvals, then hands off approved clients to Module 6 via `TenantProvisioningPort` (`POST /onboarding/handoff-provisioning`).
- **Distinct from Modules 7, 8, 9, 10, 13, 24**: Service catalogue, contracts, projects, financial ledgers, support tickets, and surveys are referenced through `ports.py` without duplicating their tables or business logic.

## 2. Module Layout

| File | Responsibility |
| --- | --- |
| `models.py` | `Client`, `ClientIdentifier`, `ClientAddress`, `ClientStatusHistory`, `ClientOwnershipHistory`, `ClientAccountTeamMember`, `ClientContact`, `ClientContactRelationshipHistory`. |
| `models_operations.py` | `ClientOnboardingProfile`, `ClientOnboardingTask`, `ClientOnboardingHistory`, `ClientServiceRelationship`, `ClientServiceHistory`, `ClientCommunication`, `ClientDocument`, `ClientDocumentVersion`, `ClientNote`, `ClientActivity`. |
| `models_intelligence.py` | `ClientHealthRule`, `ClientHealthScore`, `ClientHealthHistory`, `ClientFeedback`, `ClientRenewal`, `ClientSegment`, `ClientSegmentMembership`, `ClientApprovalRecord`, `ClientImportExportJob`, `ClientSettings`. |
| `ports.py` | Boundary protocols & controlled adapters for Modules 6, 7, 8, 9, 10, 13, and 24. |
| `service.py` | `ClientMasterService`: CRUD, CRM conversion, lifecycle state machine, hierarchy cycle validation, contacts, teams, and merge. |
| `operations_service.py` | `ClientOperationsService`: onboarding & M6 handoff, services, outbox comms & consent, S3 presigned docs, private-gated notes, and activities. |
| `intelligence_service.py` | `ClientIntelligenceService`: configurable health rules/scoring, feedback, renewals, segmentation, SoD approvals, CSV import/export, boundary summaries, analytics, and settings. |
| `router.py`, `operations_router.py` | FastAPI endpoints under `/api/v1/internal/clients`. |
| `tasks.py` | Celery periodic tasks (`run_onboarding_and_renewal_reminders`, `run_dormancy_and_health_recalculation`, `run_document_expiry_alerts`). |
