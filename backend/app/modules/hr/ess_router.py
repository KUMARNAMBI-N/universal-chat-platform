"""Employee Self-Service (/api/v1/employee/*) & Manager Direct-Report (/employee/manager/*) API."""

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import AuthenticatedPrincipal, require_internal_principal
from app.core.config import Settings, get_settings
from app.core.exceptions import ForbiddenError, NotFoundError
from app.infrastructure.database import get_db_session
from app.infrastructure.storage import PresignedUpload, S3PresignedStorageClient
from app.modules.hr.models import Employee, EmployeeDocument, EmployeeHistory
from app.modules.hr.models_talent import OnboardingTask
from app.modules.hr.models_workforce import (
    AttendanceRecord,
    LeaveBalance,
    LeaveRequest,
    Payslip,
    ShiftAssignment,
)
from app.modules.hr.payroll_service import BenefitExpenseService
from app.modules.hr.schemas import (
    DocumentPresignedUrlResponse,
    EmployeeAssignmentResponse,
    EmployeeDocumentResponse,
    EmployeeHistoryResponse,
    EmployeeReportingSummaryResponse,
    EmployeeResponse,
    EmployeeSensitiveProfileResponse,
    EmployeeUpdateRequest,
    HRAnnouncementResponse,
)
from app.modules.hr.schemas_talent import OnboardingTaskResponse
from app.modules.hr.schemas_workforce import (
    AttendanceCorrectionCreateRequest,
    AttendanceCorrectionResponse,
    AttendancePunchRequest,
    AttendanceRecordResponse,
    ExpenseClaimCreateRequest,
    ExpenseClaimResponse,
    LeaveBalanceResponse,
    LeaveRequestCreateRequest,
    LeaveRequestDecisionRequest,
    LeaveRequestResponse,
    PayslipResponse,
    ShiftAssignmentResponse,
    TimesheetCreateRequest,
    TimesheetResponse,
)
from app.modules.hr.service import HRService
from app.modules.hr.talent_service import OnboardingService
from app.modules.hr.workforce_service import (
    AttendanceService,
    LeaveService,
    TimesheetService,
)
from app.shared.schemas import APIResponse, ResponseMeta

router = APIRouter(prefix="/employee", tags=["Employee Self-Service (ESS)"])


def _meta(request: Request) -> ResponseMeta:
    return ResponseMeta(request_id=getattr(request.state, "request_id", None))


class ESSProfileUpdateRequest(BaseModel):
    preferred_name: str | None = Field(default=None, max_length=120)
    work_phone: str | None = Field(default=None, max_length=40)
    personal_contact_metadata: dict[str, Any] | None = None
    address_metadata: dict[str, Any] | None = None


class ESSPunchInput(BaseModel):
    punch_type: str = Field(..., pattern="^(check_in|check_out)$")
    punch_time: datetime | None = None
    timezone: str = Field(default="UTC", max_length=64)


class ESSLeaveInput(BaseModel):
    leave_type_id: UUID
    start_date: Any
    end_date: Any
    partial_day: str | None = None
    reason: str | None = Field(default=None, max_length=500)


class ESSExpenseInput(BaseModel):
    currency: str = Field(default="USD", max_length=12)
    items: list[dict[str, Any]] = Field(min_length=1)


# --- Self Profile & Employment Info ---


@router.get("/profile", response_model=APIResponse[EmployeeSensitiveProfileResponse])
async def ess_get_own_profile(
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_internal_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[EmployeeSensitiveProfileResponse]:
    emp = await HRService(session).get_employee_by_user(principal.user_id)
    return APIResponse(
        data=EmployeeSensitiveProfileResponse.model_validate(emp), meta=_meta(request)
    )


@router.patch("/profile", response_model=APIResponse[EmployeeSensitiveProfileResponse])
async def ess_update_own_profile(
    payload: ESSProfileUpdateRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_internal_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[EmployeeSensitiveProfileResponse]:
    hr = HRService(session)
    emp = await hr.get_employee_by_user(principal.user_id)
    updated = await hr.update_employee(
        emp.id,
        EmployeeUpdateRequest(
            preferred_name=payload.preferred_name,
            work_phone=payload.work_phone,
            personal_contact_metadata=payload.personal_contact_metadata,
            address_metadata=payload.address_metadata,
        ),
        actor_id=principal.user_id,
    )
    await session.commit()
    return APIResponse(
        data=EmployeeSensitiveProfileResponse.model_validate(updated), meta=_meta(request)
    )


@router.get("/assignments", response_model=APIResponse[list[EmployeeAssignmentResponse]])
async def ess_list_own_assignments(
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_internal_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[list[EmployeeAssignmentResponse]]:
    hr = HRService(session)
    emp = await hr.get_employee_by_user(principal.user_id)
    items, _ = await hr.list_assignments(emp.id, page=1, page_size=50)
    return APIResponse(
        data=[EmployeeAssignmentResponse.model_validate(i) for i in items], meta=_meta(request)
    )


@router.get("/reporting", response_model=APIResponse[EmployeeReportingSummaryResponse])
async def ess_get_own_reporting(
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_internal_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[EmployeeReportingSummaryResponse]:
    hr = HRService(session)
    emp = await hr.get_employee_by_user(principal.user_id)
    summary = await hr.get_reporting(emp.id)
    return APIResponse(data=summary, meta=_meta(request))


@router.get("/history", response_model=APIResponse[list[EmployeeHistoryResponse]])
async def ess_get_own_history(
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_internal_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[list[EmployeeHistoryResponse]]:
    hr = HRService(session)
    emp = await hr.get_employee_by_user(principal.user_id)
    rows = (
        (
            await session.execute(
                select(EmployeeHistory)
                .where(EmployeeHistory.employee_id == emp.id)
                .order_by(EmployeeHistory.created_at.desc())
                .limit(50)
            )
        )
        .scalars()
        .all()
    )
    return APIResponse(
        data=[EmployeeHistoryResponse.model_validate(r) for r in rows], meta=_meta(request)
    )


# --- Self Leave, Attendance, Timesheets, Shifts ---


@router.get("/leave/balances", response_model=APIResponse[list[LeaveBalanceResponse]])
async def ess_get_leave_balances(
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_internal_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[list[LeaveBalanceResponse]]:
    emp = await HRService(session).get_employee_by_user(principal.user_id)
    rows = (
        (
            await session.execute(
                select(LeaveBalance)
                .where(LeaveBalance.employee_id == emp.id)
                .order_by(LeaveBalance.balance_year.desc())
            )
        )
        .scalars()
        .all()
    )
    return APIResponse(
        data=[LeaveBalanceResponse.model_validate(b) for b in rows], meta=_meta(request)
    )


@router.post(
    "/leave/requests",
    response_model=APIResponse[LeaveRequestResponse],
    status_code=status.HTTP_201_CREATED,
)
async def ess_request_leave(
    payload: ESSLeaveInput,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_internal_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[LeaveRequestResponse]:
    emp = await HRService(session).get_employee_by_user(principal.user_id)
    req = await LeaveService(session).request_leave(
        LeaveRequestCreateRequest(
            employee_id=emp.id,
            leave_type_id=payload.leave_type_id,
            start_date=payload.start_date,
            end_date=payload.end_date,
            partial_day=payload.partial_day,
            reason=payload.reason,
        ),
        actor_id=principal.user_id,
    )
    await session.commit()
    return APIResponse(data=LeaveRequestResponse.model_validate(req), meta=_meta(request))


@router.get("/leave/requests", response_model=APIResponse[list[LeaveRequestResponse]])
async def ess_list_leave_requests(
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_internal_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[list[LeaveRequestResponse]]:
    emp = await HRService(session).get_employee_by_user(principal.user_id)
    rows = (
        (
            await session.execute(
                select(LeaveRequest)
                .where(LeaveRequest.employee_id == emp.id)
                .order_by(LeaveRequest.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return APIResponse(
        data=[LeaveRequestResponse.model_validate(r) for r in rows], meta=_meta(request)
    )


@router.post("/attendance/punch", response_model=APIResponse[AttendanceRecordResponse])
async def ess_attendance_punch(
    payload: ESSPunchInput,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_internal_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[AttendanceRecordResponse]:
    emp = await HRService(session).get_employee_by_user(principal.user_id)
    rec = await AttendanceService(session).punch(
        AttendancePunchRequest(
            employee_id=emp.id,
            punch_type=payload.punch_type,
            punch_time=payload.punch_time,
            timezone=payload.timezone,
            source_method="self_service",
        ),
        actor_id=principal.user_id,
    )
    await session.commit()
    return APIResponse(data=AttendanceRecordResponse.model_validate(rec), meta=_meta(request))


@router.get("/attendance", response_model=APIResponse[list[AttendanceRecordResponse]])
async def ess_list_attendance(
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_internal_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[list[AttendanceRecordResponse]]:
    emp = await HRService(session).get_employee_by_user(principal.user_id)
    rows = (
        (
            await session.execute(
                select(AttendanceRecord)
                .where(AttendanceRecord.employee_id == emp.id)
                .order_by(AttendanceRecord.attendance_date.desc())
                .limit(60)
            )
        )
        .scalars()
        .all()
    )
    return APIResponse(
        data=[AttendanceRecordResponse.model_validate(r) for r in rows], meta=_meta(request)
    )


@router.post(
    "/attendance/corrections",
    response_model=APIResponse[AttendanceCorrectionResponse],
    status_code=status.HTTP_201_CREATED,
)
async def ess_submit_attendance_correction(
    payload: AttendanceCorrectionCreateRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_internal_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[AttendanceCorrectionResponse]:
    emp = await HRService(session).get_employee_by_user(principal.user_id)
    rec = await session.get(AttendanceRecord, payload.attendance_record_id)
    if rec is None or rec.employee_id != emp.id:
        raise ForbiddenError("You can only submit corrections for your own attendance records.")
    corr = await AttendanceService(session).submit_correction(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=AttendanceCorrectionResponse.model_validate(corr), meta=_meta(request))


@router.post(
    "/timesheets",
    response_model=APIResponse[TimesheetResponse],
    status_code=status.HTTP_201_CREATED,
)
async def ess_upsert_timesheet(
    payload: TimesheetCreateRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_internal_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[TimesheetResponse]:
    emp = await HRService(session).get_employee_by_user(principal.user_id)
    if payload.employee_id != emp.id:
        raise ForbiddenError("You can only submit timesheets for your own employee record.")
    ts = await TimesheetService(session).create_or_resubmit_timesheet(
        payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=TimesheetResponse.model_validate(ts), meta=_meta(request))


@router.get("/shifts", response_model=APIResponse[list[ShiftAssignmentResponse]])
async def ess_list_shifts(
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_internal_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[list[ShiftAssignmentResponse]]:
    emp = await HRService(session).get_employee_by_user(principal.user_id)
    rows = (
        (
            await session.execute(
                select(ShiftAssignment)
                .where(ShiftAssignment.employee_id == emp.id)
                .order_by(ShiftAssignment.effective_start_date.desc())
            )
        )
        .scalars()
        .all()
    )
    return APIResponse(
        data=[ShiftAssignmentResponse.model_validate(r) for r in rows], meta=_meta(request)
    )


# --- Self Payslips, Expenses, Onboarding, Documents & Announcements ---


@router.get("/payslips", response_model=APIResponse[list[PayslipResponse]])
async def ess_list_payslips(
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_internal_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[list[PayslipResponse]]:
    emp = await HRService(session).get_employee_by_user(principal.user_id)
    rows = (
        (
            await session.execute(
                select(Payslip)
                .where(Payslip.employee_id == emp.id)
                .order_by(Payslip.generated_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return APIResponse(data=[PayslipResponse.model_validate(r) for r in rows], meta=_meta(request))


@router.get(
    "/payslips/{payslip_id}/presign", response_model=APIResponse[DocumentPresignedUrlResponse]
)
async def ess_presign_own_payslip(
    payslip_id: UUID,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_internal_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[DocumentPresignedUrlResponse]:
    emp = await HRService(session).get_employee_by_user(principal.user_id)
    payslip = await session.get(Payslip, payslip_id)
    if payslip is None or payslip.employee_id != emp.id:
        raise ForbiddenError("You can only download your own payslips.")
    dl = await S3PresignedStorageClient(settings).create_presigned_download_for_key(
        object_key=payslip.storage_key, expires_in_seconds=300
    )
    return APIResponse(
        data=DocumentPresignedUrlResponse(
            object_key=dl.object_key,
            url=dl.download_url,
            expires_in_seconds=dl.expires_in_seconds,
            method="GET",
        ),
        meta=_meta(request),
    )


@router.post(
    "/expenses/claims",
    response_model=APIResponse[ExpenseClaimResponse],
    status_code=status.HTTP_201_CREATED,
)
async def ess_create_expense_claim(
    payload: ExpenseClaimCreateRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_internal_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ExpenseClaimResponse]:
    emp = await HRService(session).get_employee_by_user(principal.user_id)
    if payload.employee_id != emp.id:
        raise ForbiddenError("You can only submit expense claims for yourself.")
    claim = await BenefitExpenseService(session).create_expense_claim(
        payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ExpenseClaimResponse.model_validate(claim), meta=_meta(request))


@router.get("/onboarding/tasks", response_model=APIResponse[list[OnboardingTaskResponse]])
async def ess_list_onboarding_tasks(
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_internal_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[list[OnboardingTaskResponse]]:
    emp = await HRService(session).get_employee_by_user(principal.user_id)
    rows = (
        (
            await session.execute(
                select(OnboardingTask)
                .where(OnboardingTask.employee_id == emp.id)
                .order_by(OnboardingTask.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    return APIResponse(
        data=[OnboardingTaskResponse.model_validate(t) for t in rows], meta=_meta(request)
    )


@router.post(
    "/onboarding/tasks/{task_id}/complete", response_model=APIResponse[OnboardingTaskResponse]
)
async def ess_complete_own_onboarding_task(
    task_id: UUID,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_internal_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[OnboardingTaskResponse]:
    emp = await HRService(session).get_employee_by_user(principal.user_id)
    task = await session.get(OnboardingTask, task_id)
    if task is None or task.employee_id != emp.id:
        raise ForbiddenError("You can only complete your own onboarding tasks.")
    completed = await OnboardingService(session).complete_task(task_id, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=OnboardingTaskResponse.model_validate(completed), meta=_meta(request))


@router.get("/documents", response_model=APIResponse[list[EmployeeDocumentResponse]])
async def ess_list_own_documents(
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_internal_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[list[EmployeeDocumentResponse]]:
    hr = HRService(session)
    emp = await hr.get_employee_by_user(principal.user_id)
    docs, _ = await hr.list_documents(emp.id, page=1, page_size=50)
    return APIResponse(
        data=[EmployeeDocumentResponse.model_validate(d) for d in docs], meta=_meta(request)
    )


@router.get(
    "/documents/{document_id}/presign", response_model=APIResponse[DocumentPresignedUrlResponse]
)
async def ess_presign_own_document(
    document_id: UUID,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_internal_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[DocumentPresignedUrlResponse]:
    hr = HRService(session, settings)
    emp = await hr.get_employee_by_user(principal.user_id)
    doc = await session.get(EmployeeDocument, document_id)
    if doc is None or doc.employee_id != emp.id or doc.deleted_at is not None:
        raise ForbiddenError("You can only access your own employee documents.")
    res = await hr.presign_document_url(emp.id, doc.id, mode="download", settings=settings)
    signed_url = res.upload_url if isinstance(res, PresignedUpload) else res.download_url
    return APIResponse(
        data=DocumentPresignedUrlResponse(
            object_key=res.object_key,
            url=signed_url,
            expires_in_seconds=res.expires_in_seconds,
            method="GET",
        ),
        meta=_meta(request),
    )


@router.get("/announcements", response_model=APIResponse[list[HRAnnouncementResponse]])
async def ess_list_announcements(
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_internal_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[list[HRAnnouncementResponse]]:
    hr = HRService(session)
    emp = await hr.get_employee_by_user(principal.user_id)
    rows = await hr.list_announcements(company_id=emp.company_id)
    return APIResponse(
        data=[HRAnnouncementResponse.model_validate(a) for a in rows], meta=_meta(request)
    )


# --- Manager Direct-Report Self-Service Scope ---


@router.get("/manager/team", response_model=APIResponse[list[EmployeeResponse]])
async def manager_list_direct_reports(
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_internal_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[list[EmployeeResponse]]:
    hr = HRService(session)
    manager = await hr.get_employee_by_user(principal.user_id)
    report_ids = await hr.get_direct_reports_ids(manager.id)
    if not report_ids:
        return APIResponse(data=[], meta=_meta(request))
    rows = (
        (await session.execute(select(Employee).where(Employee.id.in_(report_ids)))).scalars().all()
    )
    return APIResponse(data=[EmployeeResponse.model_validate(e) for e in rows], meta=_meta(request))


@router.post(
    "/manager/team/leave-requests/{request_id}/decide",
    response_model=APIResponse[LeaveRequestResponse],
)
async def manager_decide_direct_report_leave(
    request_id: UUID,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_internal_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    decision: Annotated[str, Query(pattern="^(approve_manager|reject)$")],
    rejection_reason: Annotated[str | None, Query()] = None,
) -> APIResponse[LeaveRequestResponse]:
    hr = HRService(session)
    manager = await hr.get_employee_by_user(principal.user_id)
    report_ids = set(await hr.get_direct_reports_ids(manager.id))
    leave_req = await session.get(LeaveRequest, request_id)
    if leave_req is None:
        raise NotFoundError("Leave request not found.")
    if leave_req.employee_id not in report_ids:
        raise ForbiddenError("Manager can only approve or reject direct reports' leave requests.")
    updated = await LeaveService(session).decide_leave(
        request_id,
        LeaveRequestDecisionRequest(
            decision=decision,
            rejection_reason=rejection_reason,
        ),
        actor_id=principal.user_id,
    )
    await session.commit()
    return APIResponse(data=LeaveRequestResponse.model_validate(updated), meta=_meta(request))
