"""Tenant-scoped HR Endpoints (/api/v1/tenant/hr/*) protected by PostgreSQL FORCE RLS."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    AuthenticatedPrincipal,
    get_tenant_scoped_session,
    require_permissions,
)
from app.modules.hr.models import Employee
from app.modules.hr.models_workforce import AttendanceRecord, LeaveType
from app.modules.hr.schemas import EmployeeCreateRequest, EmployeeResponse
from app.modules.hr.schemas_workforce import (
    AttendancePunchRequest,
    AttendanceRecordResponse,
    LeaveRequestCreateRequest,
    LeaveRequestDecisionRequest,
    LeaveRequestResponse,
    LeaveTypeCreateRequest,
    LeaveTypeResponse,
)
from app.modules.hr.service import HRService
from app.modules.hr.workforce_service import AttendanceService, LeaveService
from app.shared.schemas import APIResponse, ResponseMeta

router = APIRouter(prefix="/hr", tags=["Tenant HR (RLS Isolated)"])

TenantSessionDep = Annotated[
    tuple[AsyncSession, AuthenticatedPrincipal, UUID],
    Depends(get_tenant_scoped_session),
]


def _meta(request: Request) -> ResponseMeta:
    return ResponseMeta(request_id=getattr(request.state, "request_id", None))


@router.post(
    "/employees",
    response_model=APIResponse[EmployeeResponse],
    status_code=status.HTTP_201_CREATED,
)
async def tenant_create_employee(
    payload: EmployeeCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("tenant:hr:manage", scope="tenant"))
    ],
    scoped: TenantSessionDep,
) -> APIResponse[EmployeeResponse]:
    session, _, tenant_id = scoped
    # Never trust client-supplied tenant_id; strictly bind to authenticated tenant principal
    bound = payload.model_copy(update={"tenant_id": tenant_id})
    emp = await HRService(session).create_employee(bound, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=EmployeeResponse.model_validate(emp), meta=_meta(request))


@router.get("/employees", response_model=APIResponse[list[EmployeeResponse]])
async def tenant_list_employees(
    request: Request,
    _principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("tenant:hr:read", scope="tenant"))
    ],
    scoped: TenantSessionDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> APIResponse[list[EmployeeResponse]]:
    session, _, _ = scoped
    rows = (
        (await session.execute(select(Employee).order_by(Employee.created_at.desc()).limit(limit)))
        .scalars()
        .all()
    )
    return APIResponse(data=[EmployeeResponse.model_validate(e) for e in rows], meta=_meta(request))


@router.post(
    "/leave/types",
    response_model=APIResponse[LeaveTypeResponse],
    status_code=status.HTTP_201_CREATED,
)
async def tenant_create_leave_type(
    payload: LeaveTypeCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("tenant:hr:manage", scope="tenant"))
    ],
    scoped: TenantSessionDep,
) -> APIResponse[LeaveTypeResponse]:
    session, _, tenant_id = scoped
    lt = await LeaveService(session).create_leave_type(
        payload, actor_id=principal.user_id, tenant_id=tenant_id
    )
    await session.commit()
    return APIResponse(data=LeaveTypeResponse.model_validate(lt), meta=_meta(request))


@router.get("/leave/types", response_model=APIResponse[list[LeaveTypeResponse]])
async def tenant_list_leave_types(
    request: Request,
    _principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("tenant:hr:read", scope="tenant"))
    ],
    scoped: TenantSessionDep,
) -> APIResponse[list[LeaveTypeResponse]]:
    session, _, _ = scoped
    rows = (await session.execute(select(LeaveType).order_by(LeaveType.code.asc()))).scalars().all()
    return APIResponse(
        data=[LeaveTypeResponse.model_validate(lt) for lt in rows], meta=_meta(request)
    )


@router.post(
    "/leave/requests",
    response_model=APIResponse[LeaveRequestResponse],
    status_code=status.HTTP_201_CREATED,
)
async def tenant_create_leave_request(
    payload: LeaveRequestCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("tenant:hr:manage", scope="tenant"))
    ],
    scoped: TenantSessionDep,
) -> APIResponse[LeaveRequestResponse]:
    session, _, _ = scoped
    req = await LeaveService(session).request_leave(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=LeaveRequestResponse.model_validate(req), meta=_meta(request))


@router.post(
    "/leave/requests/{request_id}/decide",
    response_model=APIResponse[LeaveRequestResponse],
)
async def tenant_decide_leave_request(
    request_id: UUID,
    payload: LeaveRequestDecisionRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("tenant:hr:approve", scope="tenant"))
    ],
    scoped: TenantSessionDep,
) -> APIResponse[LeaveRequestResponse]:
    session, _, _ = scoped
    req = await LeaveService(session).decide_leave(request_id, payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=LeaveRequestResponse.model_validate(req), meta=_meta(request))


@router.post("/attendance/punch", response_model=APIResponse[AttendanceRecordResponse])
async def tenant_attendance_punch(
    payload: AttendancePunchRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("tenant:hr:manage", scope="tenant"))
    ],
    scoped: TenantSessionDep,
) -> APIResponse[AttendanceRecordResponse]:
    session, _, _ = scoped
    rec = await AttendanceService(session).punch(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=AttendanceRecordResponse.model_validate(rec), meta=_meta(request))


@router.get("/attendance", response_model=APIResponse[list[AttendanceRecordResponse]])
async def tenant_list_attendance(
    request: Request,
    _principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("tenant:hr:read", scope="tenant"))
    ],
    scoped: TenantSessionDep,
) -> APIResponse[list[AttendanceRecordResponse]]:
    session, _, _ = scoped
    rows = (
        (
            await session.execute(
                select(AttendanceRecord)
                .order_by(AttendanceRecord.attendance_date.desc())
                .limit(100)
            )
        )
        .scalars()
        .all()
    )
    return APIResponse(
        data=[AttendanceRecordResponse.model_validate(r) for r in rows], meta=_meta(request)
    )
