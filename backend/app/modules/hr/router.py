from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import AuthenticatedPrincipal, require_permissions
from app.infrastructure.database import get_db_session
from app.modules.hr.schemas import (
    EmergencyContactCreateRequest,
    EmergencyContactResponse,
    EmergencyContactUpdateRequest,
    EmployeeAssignmentCreateRequest,
    EmployeeAssignmentResponse,
    EmployeeCreateRequest,
    EmployeeDocumentCreateRequest,
    EmployeeDocumentResponse,
    EmployeeHistoryResponse,
    EmployeeLifecycleRequest,
    EmployeeReportingSummaryResponse,
    EmployeeResponse,
    EmployeeTerminateRequest,
    EmployeeUpdateRequest,
    ReportingUpdateRequest,
)
from app.modules.hr.service import HRService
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
