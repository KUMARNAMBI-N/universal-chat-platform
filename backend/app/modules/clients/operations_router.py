"""Module 5 Client Operations & Intelligence Router."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import AuthenticatedPrincipal, require_permissions
from app.core.config import Settings, get_settings
from app.core.exceptions import ForbiddenError
from app.infrastructure.database import get_db_session
from app.modules.clients.intelligence_service import ClientIntelligenceService
from app.modules.clients.operations_service import ClientOperationsService
from app.modules.clients.schemas_operations import (
    ClientActivityCreateRequest,
    ClientActivityResponse,
    ClientApprovalCreateRequest,
    ClientApprovalDecisionRequest,
    ClientApprovalResponse,
    ClientBulkImportRequest,
    ClientCommunicationCreateRequest,
    ClientCommunicationResponse,
    ClientDocumentCreateRequest,
    ClientDocumentResponse,
    ClientFeedbackCreateRequest,
    ClientFeedbackResponse,
    ClientHealthRuleCreateRequest,
    ClientHealthScoreResponse,
    ClientImportExportJobResponse,
    ClientNoteCreateRequest,
    ClientNoteResponse,
    ClientNoteUpdateRequest,
    ClientOnboardingInitRequest,
    ClientOnboardingProfileResponse,
    ClientOnboardingTaskResponse,
    ClientOnboardingTaskVerifyRequest,
    ClientRenewalCreateRequest,
    ClientRenewalResponse,
    ClientSegmentCreateRequest,
    ClientServiceCreateRequest,
    ClientServiceResponse,
    ClientServiceTransitionRequest,
    ClientSettingsUpsertRequest,
)
from app.modules.identity.service import RBACService
from app.shared.schemas import APIResponse, ResponseMeta

router = APIRouter()


def _meta(request: Request) -> ResponseMeta:
    return ResponseMeta(request_id=getattr(request.state, "request_id", None))


# --- Segments, Health Rules, Bulk Import/Export, Reports & Settings (Static paths first) ---


@router.post("/segments", status_code=status.HTTP_201_CREATED)
async def create_client_segment(
    payload: ClientSegmentCreateRequest,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("clients:settings:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[dict[str, Any]]:
    res = await ClientIntelligenceService(session).create_and_evaluate_segment(payload)
    await session.commit()
    return APIResponse(data=res, meta=_meta(request))


@router.post("/health/rules", status_code=status.HTTP_201_CREATED)
async def create_health_rule(
    payload: ClientHealthRuleCreateRequest,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("clients:settings:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[dict[str, str]]:
    rule = await ClientIntelligenceService(session).create_health_rule(payload)
    await session.commit()
    return APIResponse(data={"rule_id": str(rule.id), "code": rule.code}, meta=_meta(request))


@router.post("/data/import-csv", response_model=APIResponse[ClientImportExportJobResponse])
async def import_clients_csv(
    payload: ClientBulkImportRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("clients:import"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ClientImportExportJobResponse]:
    job = await ClientIntelligenceService(session).import_clients_csv(
        payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ClientImportExportJobResponse.model_validate(job), meta=_meta(request))


@router.get("/data/export-csv", response_model=APIResponse[dict[str, Any]])
async def export_clients_csv(
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("clients:export"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    company_id: Annotated[UUID, Query()],
    include_pii: Annotated[bool, Query()] = False,
) -> APIResponse[dict[str, Any]]:
    if include_pii:
        _, perms = await RBACService(session).get_user_roles_and_permissions(
            user_id=principal.user_id, scope="internal", tenant_id=None
        )
        if "clients:contacts:read" not in perms or "clients:financial_summary:read" not in perms:
            raise ForbiddenError(
                "Permissions 'clients:contacts:read' and 'clients:financial_summary:read' "
                "required for unredacted PII export."
            )
    out = await ClientIntelligenceService(session).export_clients_csv(
        company_id=company_id, include_pii=include_pii, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=out, meta=_meta(request))


@router.get("/reports/analytics", response_model=APIResponse[dict[str, Any]])
async def get_client_analytics(
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("clients:reports:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    company_id: Annotated[UUID, Query()],
) -> APIResponse[dict[str, Any]]:
    data = await ClientIntelligenceService(session).get_analytics_report(company_id)
    return APIResponse(data=data, meta=_meta(request))


@router.put("/settings/{company_id}", response_model=APIResponse[dict[str, Any]])
async def upsert_client_settings(
    company_id: UUID,
    payload: ClientSettingsUpsertRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("clients:settings:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[dict[str, Any]]:
    row = await ClientIntelligenceService(session).upsert_settings(
        company_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(
        data={
            "company_id": str(row.company_id),
            "number_prefix": row.number_prefix,
            "dormant_after_days": row.dormant_after_days,
            "version": row.version,
        },
        meta=_meta(request),
    )


# --- Onboarding & Module 6 Handoff ---


@router.post(
    "/{client_id}/onboarding",
    response_model=APIResponse[ClientOnboardingProfileResponse],
    status_code=status.HTTP_201_CREATED,
)
async def init_client_onboarding(
    client_id: UUID,
    payload: ClientOnboardingInitRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("clients:update"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ClientOnboardingProfileResponse]:
    prof = await ClientOperationsService(session).init_onboarding(
        client_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(
        data=ClientOnboardingProfileResponse.model_validate(prof), meta=_meta(request)
    )


@router.post(
    "/{client_id}/onboarding/tasks/{task_id}/verify",
    response_model=APIResponse[ClientOnboardingTaskResponse],
)
async def verify_onboarding_task(
    client_id: UUID,
    task_id: UUID,
    payload: ClientOnboardingTaskVerifyRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("clients:update"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ClientOnboardingTaskResponse]:
    task = await ClientOperationsService(session).verify_onboarding_task(
        client_id, task_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ClientOnboardingTaskResponse.model_validate(task), meta=_meta(request))


@router.post(
    "/{client_id}/onboarding/handoff-provisioning",
    response_model=APIResponse[ClientOnboardingProfileResponse],
)
async def handoff_to_module6_provisioning(
    client_id: UUID,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("clients:activate"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ClientOnboardingProfileResponse]:
    from app.modules.tenant_provisioning.ports import Module6TenantProvisioningAdapter

    prof = await ClientOperationsService(session).handoff_onboarding_to_provisioning(
        client_id,
        actor_id=principal.user_id,
        provisioning_port=Module6TenantProvisioningAdapter(session),
    )
    await session.commit()
    return APIResponse(
        data=ClientOnboardingProfileResponse.model_validate(prof), meta=_meta(request)
    )


# --- Service Relationships ---


@router.post(
    "/{client_id}/services",
    response_model=APIResponse[ClientServiceResponse],
    status_code=status.HTTP_201_CREATED,
)
async def add_client_service(
    client_id: UUID,
    payload: ClientServiceCreateRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("clients:update"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ClientServiceResponse]:
    rel = await ClientOperationsService(session).add_service_relationship(
        client_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ClientServiceResponse.model_validate(rel), meta=_meta(request))


@router.post(
    "/{client_id}/services/{service_id}/transition",
    response_model=APIResponse[ClientServiceResponse],
)
async def transition_client_service(
    client_id: UUID,
    service_id: UUID,
    payload: ClientServiceTransitionRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("clients:update"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ClientServiceResponse]:
    rel = await ClientOperationsService(session).transition_service_relationship(
        client_id, service_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    await session.refresh(rel)
    return APIResponse(data=ClientServiceResponse.model_validate(rel), meta=_meta(request))


# --- Communications, Documents, Notes & Activities ---


@router.post(
    "/{client_id}/communications",
    response_model=APIResponse[ClientCommunicationResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_client_communication(
    client_id: UUID,
    payload: ClientCommunicationCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("clients:communications:write"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[ClientCommunicationResponse]:
    comm = await ClientOperationsService(session, settings=settings).log_or_send_communication(
        client_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ClientCommunicationResponse.model_validate(comm), meta=_meta(request))


@router.post(
    "/{client_id}/documents",
    response_model=APIResponse[dict[str, Any]],
    status_code=status.HTTP_201_CREATED,
)
async def upload_client_document(
    client_id: UUID,
    payload: ClientDocumentCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("clients:documents:write"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[dict[str, Any]]:
    res = await ClientOperationsService(session, settings=settings).create_document_upload(
        client_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(
        data={
            "document": ClientDocumentResponse.model_validate(res["document"]),
            "upload_url": res["upload_url"],
        },
        meta=_meta(request),
    )


@router.get(
    "/{client_id}/documents/{document_id}/download", response_model=APIResponse[dict[str, Any]]
)
async def download_client_document(
    client_id: UUID,
    document_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("clients:documents:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[dict[str, Any]]:
    _, perms = await RBACService(session).get_user_roles_and_permissions(
        user_id=principal.user_id, scope="internal", tenant_id=None
    )
    can_restricted = "clients:documents:verify" in perms
    res = await ClientOperationsService(session, settings=settings).get_document_download(
        client_id, document_id, can_verify_or_restricted=can_restricted
    )
    return APIResponse(
        data={
            "document": ClientDocumentResponse.model_validate(res["document"]),
            "download_url": res["download_url"],
        },
        meta=_meta(request),
    )


@router.post(
    "/{client_id}/documents/{document_id}/verify",
    response_model=APIResponse[ClientDocumentResponse],
)
async def verify_client_document(
    client_id: UUID,
    document_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("clients:documents:verify"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    verification_status: Annotated[str, Query()] = "verified",
) -> APIResponse[ClientDocumentResponse]:
    doc = await ClientOperationsService(session).verify_document(
        client_id, document_id, status=verification_status, actor_id=principal.user_id
    )
    await session.commit()
    await session.refresh(doc)
    return APIResponse(data=ClientDocumentResponse.model_validate(doc), meta=_meta(request))


@router.post(
    "/{client_id}/notes",
    response_model=APIResponse[ClientNoteResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_client_note(
    client_id: UUID,
    payload: ClientNoteCreateRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("clients:update"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ClientNoteResponse]:
    note = await ClientOperationsService(session).create_note(
        client_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ClientNoteResponse.model_validate(note), meta=_meta(request))


@router.get("/{client_id}/notes", response_model=APIResponse[list[ClientNoteResponse]])
async def list_client_notes(
    client_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("clients:notes:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[list[ClientNoteResponse]]:
    _, perms = await RBACService(session).get_user_roles_and_permissions(
        user_id=principal.user_id, scope="internal", tenant_id=None
    )
    notes = await ClientOperationsService(session).list_notes(
        client_id, include_private=("clients:notes:private_read" in perms)
    )
    return APIResponse(
        data=[ClientNoteResponse.model_validate(n) for n in notes], meta=_meta(request)
    )


@router.patch("/{client_id}/notes/{note_id}", response_model=APIResponse[ClientNoteResponse])
async def update_client_note(
    client_id: UUID,
    note_id: UUID,
    payload: ClientNoteUpdateRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("clients:update"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ClientNoteResponse]:
    _, perms = await RBACService(session).get_user_roles_and_permissions(
        user_id=principal.user_id, scope="internal", tenant_id=None
    )
    note = await ClientOperationsService(session).update_note(
        client_id,
        note_id,
        payload,
        actor_id=principal.user_id,
        include_private=("clients:notes:private_read" in perms),
    )
    await session.commit()
    await session.refresh(note)
    return APIResponse(data=ClientNoteResponse.model_validate(note), meta=_meta(request))


@router.post(
    "/{client_id}/activities",
    response_model=APIResponse[ClientActivityResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_client_activity(
    client_id: UUID,
    payload: ClientActivityCreateRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("clients:update"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ClientActivityResponse]:
    act = await ClientOperationsService(session).create_activity(
        client_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ClientActivityResponse.model_validate(act), meta=_meta(request))


@router.post(
    "/{client_id}/activities/{activity_id}/complete",
    response_model=APIResponse[ClientActivityResponse],
)
async def complete_client_activity(
    client_id: UUID,
    activity_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("clients:update"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    outcome: Annotated[str | None, Query()] = None,
) -> APIResponse[ClientActivityResponse]:
    act = await ClientOperationsService(session).complete_activity(
        client_id, activity_id, outcome=outcome
    )
    await session.commit()
    await session.refresh(act)
    return APIResponse(data=ClientActivityResponse.model_validate(act), meta=_meta(request))


# --- Health, Feedback, Renewals, Approvals & Cross-Module Boundary Summaries ---


@router.post("/{client_id}/health/calculate", response_model=APIResponse[ClientHealthScoreResponse])
async def calculate_client_health(
    client_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("clients:health:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ClientHealthScoreResponse]:
    hs = await ClientIntelligenceService(session).calculate_client_health(client_id)
    await session.commit()
    await session.refresh(hs)
    return APIResponse(data=ClientHealthScoreResponse.model_validate(hs), meta=_meta(request))


@router.post(
    "/{client_id}/feedback",
    response_model=APIResponse[ClientFeedbackResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_client_feedback(
    client_id: UUID,
    payload: ClientFeedbackCreateRequest,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("clients:update"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ClientFeedbackResponse]:
    fb = await ClientIntelligenceService(session).create_feedback(client_id, payload)
    await session.commit()
    return APIResponse(data=ClientFeedbackResponse.model_validate(fb), meta=_meta(request))


@router.post(
    "/{client_id}/renewals",
    response_model=APIResponse[ClientRenewalResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_client_renewal(
    client_id: UUID,
    payload: ClientRenewalCreateRequest,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("clients:update"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ClientRenewalResponse]:
    ren = await ClientIntelligenceService(session).create_renewal(client_id, payload)
    await session.commit()
    return APIResponse(data=ClientRenewalResponse.model_validate(ren), meta=_meta(request))


@router.post(
    "/{client_id}/approvals",
    response_model=APIResponse[ClientApprovalResponse],
    status_code=status.HTTP_201_CREATED,
)
async def request_client_approval(
    client_id: UUID,
    payload: ClientApprovalCreateRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("clients:update"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ClientApprovalResponse]:
    rec = await ClientIntelligenceService(session).request_approval(
        client_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ClientApprovalResponse.model_validate(rec), meta=_meta(request))


@router.post(
    "/{client_id}/approvals/{approval_id}/decide",
    response_model=APIResponse[ClientApprovalResponse],
)
async def decide_client_approval(
    client_id: UUID,
    approval_id: UUID,
    payload: ClientApprovalDecisionRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("clients:approvals:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ClientApprovalResponse]:
    rec = await ClientIntelligenceService(session).decide_approval(
        client_id, approval_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    await session.refresh(rec)
    return APIResponse(data=ClientApprovalResponse.model_validate(rec), meta=_meta(request))


@router.get("/{client_id}/summaries", response_model=APIResponse[dict[str, Any]])
async def get_client_boundary_summaries(
    client_id: UUID,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("clients:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    include_financial: Annotated[bool, Query()] = False,
) -> APIResponse[dict[str, Any]]:
    if include_financial:
        _, perms = await RBACService(session).get_user_roles_and_permissions(
            user_id=principal.user_id, scope="internal", tenant_id=None
        )
        if "clients:financial_summary:read" not in perms:
            raise ForbiddenError("Permission 'clients:financial_summary:read' required.")
    data = await ClientIntelligenceService(session).get_boundary_summaries(
        client_id, include_financial=include_financial
    )
    return APIResponse(data=data, meta=_meta(request))
