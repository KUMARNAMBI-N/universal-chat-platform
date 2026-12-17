from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import AuthenticatedPrincipal, require_permissions
from app.core.config import Settings, get_settings
from app.infrastructure.database import get_db_session
from app.infrastructure.storage import PresignedUpload
from app.modules.hr.schemas import (
    ContractVersionResponse,
    DocumentPresignedUrlResponse,
    EmergencyContactCreateRequest,
    EmergencyContactResponse,
    EmergencyContactUpdateRequest,
    EmployeeAssignmentCreateRequest,
    EmployeeAssignmentResponse,
    EmployeeCreateRequest,
    EmployeeDocumentCreateRequest,
    EmployeeDocumentResponse,
    EmployeeDocumentVerifyRequest,
    EmployeeHistoryResponse,
    EmployeeLifecycleRequest,
    EmployeeReportingSummaryResponse,
    EmployeeResponse,
    EmployeeSensitiveProfileResponse,
    EmployeeTerminateRequest,
    EmployeeTransferPromoteRequest,
    EmployeeUpdateRequest,
    EmploymentContractAmendRequest,
    EmploymentContractCreateRequest,
    EmploymentContractResponse,
    HRAnnouncementCreateRequest,
    HRAnnouncementResponse,
    HRApprovalCreateRequest,
    HRApprovalDecisionRequest,
    HRApprovalResponse,
    ReportingUpdateRequest,
)
from app.modules.hr.service import HRService
from app.modules.hr.talent_router import router as talent_router
from app.modules.hr.workforce_router import router as workforce_router
from app.shared.schemas import (
    APIResponse,
    PaginatedResponse,
    ResponseMeta,
    make_pagination_meta,
)

router = APIRouter(prefix="/hr", tags=["Internal ERP — HR & Employees"])


def _meta(request: Request) -> ResponseMeta:
    return ResponseMeta(request_id=getattr(request.state, "request_id", None))


# ------------------------------------------------------------------
# Employees & Lifecycle
# ------------------------------------------------------------------


@router.post(
    "/employees",
    response_model=APIResponse[EmployeeResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Create an employee profile",
)
async def create_employee(
    payload: EmployeeCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:employees:create"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[EmployeeResponse]:
    employee = await HRService(session).create_employee(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=EmployeeResponse.model_validate(employee), meta=_meta(request))


@router.get(
    "/employees",
    response_model=PaginatedResponse[EmployeeResponse],
    summary="List employees with pagination, filtering, and sorting",
)
async def list_employees(
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("hr:employees:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
    company_id: UUID | None = None,
    employment_status: str | None = None,
    employment_type: str | None = None,
    q: str | None = None,
    sort: str | None = None,
) -> PaginatedResponse[EmployeeResponse]:
    items, total = await HRService(session).list_employees(
        page=page,
        page_size=page_size,
        company_id=company_id,
        employment_status=employment_status,
        employment_type=employment_type,
        q=q,
        sort=sort,
    )
    return PaginatedResponse(
        data=[EmployeeResponse.model_validate(e) for e in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


@router.get(
    "/employees/{employee_id}",
    response_model=APIResponse[EmployeeResponse],
    summary="Get employee profile details",
)
async def get_employee(
    employee_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("hr:employees:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[EmployeeResponse]:
    employee = await HRService(session).get_employee(employee_id)
    return APIResponse(data=EmployeeResponse.model_validate(employee), meta=_meta(request))


@router.patch(
    "/employees/{employee_id}",
    response_model=APIResponse[EmployeeResponse],
    summary="Update employee profile details (supports expected_version optimistic locking)",
)
async def update_employee(
    employee_id: UUID,
    payload: EmployeeUpdateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:employees:update"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[EmployeeResponse]:
    employee = await HRService(session).update_employee(
        employee_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=EmployeeResponse.model_validate(employee), meta=_meta(request))


@router.post(
    "/employees/{employee_id}/activate",
    response_model=APIResponse[EmployeeResponse],
    summary="Activate an employee",
)
async def activate_employee(
    employee_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:employees:activate"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    payload: EmployeeLifecycleRequest | None = None,
) -> APIResponse[EmployeeResponse]:
    employee = await HRService(session).transition_status(
        employee_id,
        target_status="active",
        payload=payload or EmployeeLifecycleRequest(),
        actor_id=principal.user_id,
    )
    await session.commit()
    return APIResponse(data=EmployeeResponse.model_validate(employee), meta=_meta(request))


@router.post(
    "/employees/{employee_id}/suspend",
    response_model=APIResponse[EmployeeResponse],
    summary="Suspend an employee",
)
async def suspend_employee(
    employee_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:employees:suspend"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    payload: EmployeeLifecycleRequest | None = None,
) -> APIResponse[EmployeeResponse]:
    employee = await HRService(session).transition_status(
        employee_id,
        target_status="suspended",
        payload=payload or EmployeeLifecycleRequest(),
        actor_id=principal.user_id,
    )
    await session.commit()
    return APIResponse(data=EmployeeResponse.model_validate(employee), meta=_meta(request))


@router.post(
    "/employees/{employee_id}/terminate",
    response_model=APIResponse[EmployeeResponse],
    summary="Terminate an employee (preserves history; optional auditable user access revocation)",
)
async def terminate_employee(
    employee_id: UUID,
    payload: EmployeeTerminateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:employees:terminate"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[EmployeeResponse]:
    employee = await HRService(session).terminate_employee(
        employee_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=EmployeeResponse.model_validate(employee), meta=_meta(request))


# ------------------------------------------------------------------
# Assignments & History
# ------------------------------------------------------------------


@router.get(
    "/employees/{employee_id}/assignments",
    response_model=PaginatedResponse[EmployeeAssignmentResponse],
    summary="List effective-dated assignments for an employee",
)
async def list_assignments(
    employee_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("hr:assignments:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
) -> PaginatedResponse[EmployeeAssignmentResponse]:
    items, total = await HRService(session).list_assignments(
        employee_id, page=page, page_size=page_size
    )
    return PaginatedResponse(
        data=[EmployeeAssignmentResponse.model_validate(a) for a in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


@router.post(
    "/employees/{employee_id}/assignments",
    response_model=APIResponse[EmployeeAssignmentResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Create a current or future-dated employee assignment",
)
async def create_assignment(
    employee_id: UUID,
    payload: EmployeeAssignmentCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:assignments:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[EmployeeAssignmentResponse]:
    assignment = await HRService(session).create_assignment(
        employee_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(
        data=EmployeeAssignmentResponse.model_validate(assignment), meta=_meta(request)
    )


@router.get(
    "/employees/{employee_id}/history",
    response_model=PaginatedResponse[EmployeeHistoryResponse],
    summary="List immutable HR event history for an employee",
)
async def list_history(
    employee_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("hr:assignments:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
) -> PaginatedResponse[EmployeeHistoryResponse]:
    items, total = await HRService(session).list_history(
        employee_id, page=page, page_size=page_size
    )
    return PaginatedResponse(
        data=[EmployeeHistoryResponse.model_validate(h) for h in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


# ------------------------------------------------------------------
# Reporting Relationships
# ------------------------------------------------------------------


@router.get(
    "/employees/{employee_id}/reporting",
    response_model=APIResponse[EmployeeReportingSummaryResponse],
    summary="Get current reporting manager and historical reporting chain",
)
async def get_reporting(
    employee_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("hr:reporting:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[EmployeeReportingSummaryResponse]:
    summary = await HRService(session).get_reporting(employee_id)
    return APIResponse(data=summary, meta=_meta(request))


@router.put(
    "/employees/{employee_id}/reporting",
    response_model=APIResponse[EmployeeReportingSummaryResponse],
    summary="Change an employee's reporting manager (prevents self-reporting & cycles)",
)
async def update_reporting(
    employee_id: UUID,
    payload: ReportingUpdateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:reporting:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[EmployeeReportingSummaryResponse]:
    summary = await HRService(session).update_reporting(
        employee_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=summary, meta=_meta(request))


# ------------------------------------------------------------------
# Employee Documents
# ------------------------------------------------------------------


@router.post(
    "/employees/{employee_id}/documents",
    response_model=APIResponse[EmployeeDocumentResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Register employee document metadata with S3 storage key",
)
async def create_document(
    employee_id: UUID,
    payload: EmployeeDocumentCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:documents:upload"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[EmployeeDocumentResponse]:
    doc = await HRService(session).register_document(
        employee_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=EmployeeDocumentResponse.model_validate(doc), meta=_meta(request))


@router.get(
    "/employees/{employee_id}/documents",
    response_model=PaginatedResponse[EmployeeDocumentResponse],
    summary="List employee documents",
)
async def list_documents(
    employee_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("hr:documents:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
    document_type: str | None = None,
) -> PaginatedResponse[EmployeeDocumentResponse]:
    items, total = await HRService(session).list_documents(
        employee_id, page=page, page_size=page_size, document_type=document_type
    )
    return PaginatedResponse(
        data=[EmployeeDocumentResponse.model_validate(d) for d in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


@router.get(
    "/employees/{employee_id}/documents/{document_id}",
    response_model=APIResponse[EmployeeDocumentResponse],
    summary="Get employee document metadata",
)
async def get_document(
    employee_id: UUID,
    document_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("hr:documents:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[EmployeeDocumentResponse]:
    doc = await HRService(session).get_document(employee_id, document_id)
    return APIResponse(data=EmployeeDocumentResponse.model_validate(doc), meta=_meta(request))


@router.delete(
    "/employees/{employee_id}/documents/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Soft-delete an employee document",
)
async def delete_document(
    employee_id: UUID,
    document_id: UUID,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:documents:delete"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> None:
    await HRService(session).delete_document(employee_id, document_id, actor_id=principal.user_id)
    await session.commit()


# ------------------------------------------------------------------
# Emergency Contacts
# ------------------------------------------------------------------


@router.get(
    "/employees/{employee_id}/emergency-contacts",
    response_model=PaginatedResponse[EmergencyContactResponse],
    summary="List emergency contacts for an employee",
)
async def list_emergency_contacts(
    employee_id: UUID,
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:emergency_contacts:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
) -> PaginatedResponse[EmergencyContactResponse]:
    items, total = await HRService(session).list_emergency_contacts(
        employee_id, page=page, page_size=page_size
    )
    return PaginatedResponse(
        data=[EmergencyContactResponse.model_validate(c) for c in items],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


@router.post(
    "/employees/{employee_id}/emergency-contacts",
    response_model=APIResponse[EmergencyContactResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Add an emergency contact for an employee",
)
async def create_emergency_contact(
    employee_id: UUID,
    payload: EmergencyContactCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:emergency_contacts:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[EmergencyContactResponse]:
    contact = await HRService(session).create_emergency_contact(
        employee_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=EmergencyContactResponse.model_validate(contact), meta=_meta(request))


@router.patch(
    "/employees/{employee_id}/emergency-contacts/{contact_id}",
    response_model=APIResponse[EmergencyContactResponse],
    summary="Update an emergency contact",
)
async def update_emergency_contact(
    employee_id: UUID,
    contact_id: UUID,
    payload: EmergencyContactUpdateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:emergency_contacts:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[EmergencyContactResponse]:
    contact = await HRService(session).update_emergency_contact(
        employee_id, contact_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=EmergencyContactResponse.model_validate(contact), meta=_meta(request))


@router.delete(
    "/employees/{employee_id}/emergency-contacts/{contact_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an emergency contact",
)
async def delete_emergency_contact(
    employee_id: UUID,
    contact_id: UUID,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:emergency_contacts:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> None:
    await HRService(session).delete_emergency_contact(
        employee_id, contact_id, actor_id=principal.user_id
    )
    await session.commit()


# ------------------------------------------------------------------
# Extended Lifecycle, Sensitive PII, Contracts, Presigned S3, Approvals & Announcements
# ------------------------------------------------------------------


@router.get(
    "/employees/{employee_id}/sensitive",
    response_model=APIResponse[EmployeeSensitiveProfileResponse],
    summary="Retrieve sensitive employee PII profile (privileged HR access)",
)
async def get_employee_sensitive_profile(
    employee_id: UUID,
    request: Request,
    _principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:employees:sensitive_read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[EmployeeSensitiveProfileResponse]:
    emp = await HRService(session).get_employee(employee_id)
    return APIResponse(
        data=EmployeeSensitiveProfileResponse.model_validate(emp), meta=_meta(request)
    )


@router.post("/employees/{employee_id}/confirm", response_model=APIResponse[EmployeeResponse])
async def confirm_employee(
    employee_id: UUID,
    payload: EmployeeLifecycleRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:employees:activate"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[EmployeeResponse]:
    emp = await HRService(session).transition_status(
        employee_id, target_status="confirmed", payload=payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=EmployeeResponse.model_validate(emp), meta=_meta(request))


@router.post("/employees/{employee_id}/retire", response_model=APIResponse[EmployeeResponse])
async def retire_employee(
    employee_id: UUID,
    payload: EmployeeLifecycleRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:employees:terminate"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[EmployeeResponse]:
    emp = await HRService(session).transition_status(
        employee_id, target_status="retired", payload=payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=EmployeeResponse.model_validate(emp), meta=_meta(request))


@router.post("/employees/{employee_id}/archive", response_model=APIResponse[EmployeeResponse])
async def archive_employee(
    employee_id: UUID,
    payload: EmployeeLifecycleRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:employees:terminate"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[EmployeeResponse]:
    emp = await HRService(session).transition_status(
        employee_id, target_status="archived", payload=payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=EmployeeResponse.model_validate(emp), meta=_meta(request))


@router.post("/employees/{employee_id}/rehire", response_model=APIResponse[EmployeeResponse])
async def rehire_employee(
    employee_id: UUID,
    payload: EmployeeLifecycleRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:employees:activate"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[EmployeeResponse]:
    emp = await HRService(session).rehire_employee(employee_id, payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=EmployeeResponse.model_validate(emp), meta=_meta(request))


@router.post(
    "/employees/{employee_id}/transfer-or-promote",
    response_model=APIResponse[EmployeeAssignmentResponse],
)
async def transfer_or_promote_employee(
    employee_id: UUID,
    payload: EmployeeTransferPromoteRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:assignments:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[EmployeeAssignmentResponse]:
    asg = await HRService(session).transfer_or_promote(
        employee_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=EmployeeAssignmentResponse.model_validate(asg), meta=_meta(request))


@router.post(
    "/assignments/activate-due",
    response_model=APIResponse[dict[str, int]],
)
async def activate_due_assignments(
    request: Request,
    _principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:assignments:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[dict[str, int]]:
    count = await HRService(session).activate_due_future_assignments()
    await session.commit()
    return APIResponse(data={"activated_count": count}, meta=_meta(request))


@router.post(
    "/employees/{employee_id}/documents/{document_id}/verify",
    response_model=APIResponse[EmployeeDocumentResponse],
)
async def verify_employee_document(
    employee_id: UUID,
    document_id: UUID,
    payload: EmployeeDocumentVerifyRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:documents:verify"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[EmployeeDocumentResponse]:
    doc = await HRService(session).verify_document(
        employee_id, document_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=EmployeeDocumentResponse.model_validate(doc), meta=_meta(request))


@router.get(
    "/employees/{employee_id}/documents/{document_id}/presign",
    response_model=APIResponse[DocumentPresignedUrlResponse],
)
async def presign_employee_document(
    employee_id: UUID,
    document_id: UUID,
    request: Request,
    _principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:documents:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    mode: Annotated[str, Query(pattern="^(upload|download)$")] = "download",
) -> APIResponse[DocumentPresignedUrlResponse]:
    res = await HRService(session, settings).presign_document_url(
        employee_id, document_id, mode=mode, settings=settings
    )
    signed_url = res.upload_url if isinstance(res, PresignedUpload) else res.download_url
    return APIResponse(
        data=DocumentPresignedUrlResponse(
            object_key=res.object_key,
            url=signed_url,
            expires_in_seconds=res.expires_in_seconds,
            method="PUT" if mode == "upload" else "GET",
        ),
        meta=_meta(request),
    )


# --- Employment Contracts ---


@router.post(
    "/contracts",
    response_model=APIResponse[EmploymentContractResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_contract(
    payload: EmploymentContractCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:contracts:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[EmploymentContractResponse]:
    contract = await HRService(session).create_contract(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(
        data=EmploymentContractResponse.model_validate(contract), meta=_meta(request)
    )


@router.get("/contracts", response_model=APIResponse[list[EmploymentContractResponse]])
async def list_contracts(
    request: Request,
    _principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:contracts:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    company_id: Annotated[UUID | None, Query()] = None,
    employee_id: Annotated[UUID | None, Query()] = None,
) -> APIResponse[list[EmploymentContractResponse]]:
    rows = await HRService(session).list_contracts(company_id=company_id, employee_id=employee_id)
    return APIResponse(
        data=[EmploymentContractResponse.model_validate(c) for c in rows], meta=_meta(request)
    )


@router.post(
    "/contracts/{contract_id}/approve", response_model=APIResponse[EmploymentContractResponse]
)
async def approve_contract(
    contract_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:contracts:approve"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[EmploymentContractResponse]:
    contract = await HRService(session).approve_contract(contract_id, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(
        data=EmploymentContractResponse.model_validate(contract), meta=_meta(request)
    )


@router.post(
    "/contracts/{contract_id}/amend", response_model=APIResponse[EmploymentContractResponse]
)
async def amend_contract(
    contract_id: UUID,
    payload: EmploymentContractAmendRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:contracts:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    is_renewal: Annotated[bool, Query()] = False,
) -> APIResponse[EmploymentContractResponse]:
    contract = await HRService(session).amend_or_renew_contract(
        contract_id, payload, is_renewal=is_renewal, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(
        data=EmploymentContractResponse.model_validate(contract), meta=_meta(request)
    )


@router.get(
    "/contracts/{contract_id}/versions",
    response_model=APIResponse[list[ContractVersionResponse]],
)
async def list_contract_versions(
    contract_id: UUID,
    request: Request,
    _principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:contracts:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[list[ContractVersionResponse]]:
    rows = await HRService(session).list_contract_versions(contract_id)
    return APIResponse(
        data=[ContractVersionResponse.model_validate(v) for v in rows], meta=_meta(request)
    )


# --- Centralized Approvals & Announcements ---


@router.post(
    "/approvals",
    response_model=APIResponse[HRApprovalResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_hr_approval(
    payload: HRApprovalCreateRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("hr:approvals:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[HRApprovalResponse]:
    req = await HRService(session).create_approval_request(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=HRApprovalResponse.model_validate(req), meta=_meta(request))


@router.post("/approvals/{approval_id}/decide", response_model=APIResponse[HRApprovalResponse])
async def decide_hr_approval(
    approval_id: UUID,
    payload: HRApprovalDecisionRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:approvals:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[HRApprovalResponse]:
    req = await HRService(session).decide_approval_request(
        approval_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=HRApprovalResponse.model_validate(req), meta=_meta(request))


@router.post(
    "/announcements",
    response_model=APIResponse[HRAnnouncementResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_announcement(
    payload: HRAnnouncementCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:announcements:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[HRAnnouncementResponse]:
    ann = await HRService(session).create_announcement(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=HRAnnouncementResponse.model_validate(ann), meta=_meta(request))


@router.get("/announcements", response_model=APIResponse[list[HRAnnouncementResponse]])
async def list_announcements(
    request: Request,
    _principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:employees:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    company_id: Annotated[UUID, Query()],
) -> APIResponse[list[HRAnnouncementResponse]]:
    rows = await HRService(session).list_announcements(company_id=company_id)
    return APIResponse(
        data=[HRAnnouncementResponse.model_validate(a) for a in rows], meta=_meta(request)
    )


router.include_router(talent_router)
router.include_router(workforce_router)
