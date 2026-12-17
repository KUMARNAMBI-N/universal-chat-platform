"""Workforce & Payroll Router: Attendance, Timesheets, Leave, Shifts, Payroll & Analytics."""

from datetime import date
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import AuthenticatedPrincipal, require_permissions
from app.core.config import Settings, get_settings
from app.infrastructure.database import get_db_session
from app.modules.hr.models_workforce import Payslip
from app.modules.hr.payroll_service import (
    BenefitExpenseService,
    HRAnalyticsService,
    PayrollService,
)
from app.modules.hr.schemas_workforce import (
    AttendanceCorrectionCreateRequest,
    AttendanceCorrectionDecisionRequest,
    AttendanceCorrectionResponse,
    AttendancePolicyCreateRequest,
    AttendancePolicyResponse,
    AttendancePunchRequest,
    AttendanceRecordResponse,
    BenefitEnrollRequest,
    BenefitPlanCreateRequest,
    BenefitPlanResponse,
    EmployeeBenefitResponse,
    EmployeeCompensationCreateRequest,
    EmployeeCompensationResponse,
    ExpenseClaimCreateRequest,
    ExpenseClaimDecisionRequest,
    ExpenseClaimResponse,
    HolidayCalendarCreateRequest,
    HolidayCreateRequest,
    HolidayResponse,
    LeaveBalanceAccrueRequest,
    LeaveBalanceResponse,
    LeavePolicyCreateRequest,
    LeaveRequestCreateRequest,
    LeaveRequestDecisionRequest,
    LeaveRequestResponse,
    LeaveTypeCreateRequest,
    LeaveTypeResponse,
    PayrollPeriodCreateRequest,
    PayrollPeriodResponse,
    PayrollRunResponse,
    PayslipResponse,
    SalaryStructureCreateRequest,
    SalaryStructureResponse,
    ShiftAssignmentCreateRequest,
    ShiftAssignmentResponse,
    ShiftDefinitionCreateRequest,
    ShiftDefinitionResponse,
    ShiftSwapCreateRequest,
    ShiftSwapResponse,
    TimesheetCreateRequest,
    TimesheetDecisionRequest,
    TimesheetResponse,
)
from app.modules.hr.workforce_service import (
    AttendanceService,
    LeaveService,
    ShiftService,
    TimesheetService,
)
from app.shared.schemas import APIResponse, ResponseMeta

router = APIRouter()


def _meta(request: Request) -> ResponseMeta:
    return ResponseMeta(request_id=getattr(request.state, "request_id", None))


# --- Attendance & Timesheets ---


@router.post(
    "/attendance/policies",
    response_model=APIResponse[AttendancePolicyResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_attendance_policy(
    payload: AttendancePolicyCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:attendance:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[AttendancePolicyResponse]:
    pol = await AttendanceService(session).create_policy(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=AttendancePolicyResponse.model_validate(pol), meta=_meta(request))


@router.post(
    "/attendance/punch",
    response_model=APIResponse[AttendanceRecordResponse],
)
async def punch_attendance(
    payload: AttendancePunchRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:attendance:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[AttendanceRecordResponse]:
    rec = await AttendanceService(session).punch(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=AttendanceRecordResponse.model_validate(rec), meta=_meta(request))


@router.post(
    "/attendance/corrections",
    response_model=APIResponse[AttendanceCorrectionResponse],
    status_code=status.HTTP_201_CREATED,
)
async def submit_attendance_correction(
    payload: AttendanceCorrectionCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:attendance:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[AttendanceCorrectionResponse]:
    corr = await AttendanceService(session).submit_correction(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=AttendanceCorrectionResponse.model_validate(corr), meta=_meta(request))


@router.post(
    "/attendance/corrections/{correction_id}/review",
    response_model=APIResponse[AttendanceCorrectionResponse],
)
async def review_attendance_correction(
    correction_id: UUID,
    payload: AttendanceCorrectionDecisionRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:attendance:approve"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[AttendanceCorrectionResponse]:
    corr = await AttendanceService(session).review_correction(
        correction_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=AttendanceCorrectionResponse.model_validate(corr), meta=_meta(request))


@router.get(
    "/attendance/missing-punches",
    response_model=APIResponse[list[AttendanceRecordResponse]],
)
async def list_missing_punches(
    request: Request,
    _principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:attendance:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    company_id: Annotated[UUID, Query()],
) -> APIResponse[list[AttendanceRecordResponse]]:
    rows = await AttendanceService(session).list_missing_punches(company_id)
    return APIResponse(
        data=[AttendanceRecordResponse.model_validate(r) for r in rows], meta=_meta(request)
    )


@router.post(
    "/timesheets",
    response_model=APIResponse[TimesheetResponse],
    status_code=status.HTTP_201_CREATED,
)
async def upsert_timesheet(
    payload: TimesheetCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:timesheets:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[TimesheetResponse]:
    ts = await TimesheetService(session).create_or_resubmit_timesheet(
        payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=TimesheetResponse.model_validate(ts), meta=_meta(request))


@router.post(
    "/timesheets/{timesheet_id}/decide",
    response_model=APIResponse[TimesheetResponse],
)
async def decide_timesheet(
    timesheet_id: UUID,
    payload: TimesheetDecisionRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:timesheets:approve"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[TimesheetResponse]:
    ts = await TimesheetService(session).decide_timesheet(
        timesheet_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=TimesheetResponse.model_validate(ts), meta=_meta(request))


# --- Leave & Holidays ---


@router.post(
    "/leave/holiday-calendars",
    response_model=APIResponse[dict[str, Any]],
    status_code=status.HTTP_201_CREATED,
)
async def create_holiday_calendar(
    payload: HolidayCalendarCreateRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("hr:leave:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[dict[str, Any]]:
    cal = await LeaveService(session).create_holiday_calendar(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(
        data={
            "id": str(cal.id),
            "code": cal.code,
            "name": cal.name,
            "country_code": cal.country_code,
        },
        meta=_meta(request),
    )


@router.post(
    "/leave/holiday-calendars/{calendar_id}/holidays",
    response_model=APIResponse[HolidayResponse],
    status_code=status.HTTP_201_CREATED,
)
async def add_holiday(
    calendar_id: UUID,
    payload: HolidayCreateRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("hr:leave:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[HolidayResponse]:
    hol = await LeaveService(session).add_holiday(calendar_id, payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=HolidayResponse.model_validate(hol), meta=_meta(request))


@router.post(
    "/leave/types",
    response_model=APIResponse[LeaveTypeResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_leave_type(
    payload: LeaveTypeCreateRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("hr:leave:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[LeaveTypeResponse]:
    lt = await LeaveService(session).create_leave_type(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=LeaveTypeResponse.model_validate(lt), meta=_meta(request))


@router.post(
    "/leave/policies",
    response_model=APIResponse[dict[str, Any]],
    status_code=status.HTTP_201_CREATED,
)
async def create_leave_policy(
    payload: LeavePolicyCreateRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("hr:leave:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[dict[str, Any]]:
    pol = await LeaveService(session).create_leave_policy(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(
        data={"id": str(pol.id), "leave_type_id": str(pol.leave_type_id)}, meta=_meta(request)
    )


@router.post(
    "/leave/balances/accrue",
    response_model=APIResponse[list[LeaveBalanceResponse]],
)
async def accrue_leave_balances(
    payload: LeaveBalanceAccrueRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("hr:leave:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[list[LeaveBalanceResponse]]:
    bals = await LeaveService(session).accrue_balances(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(
        data=[LeaveBalanceResponse.model_validate(b) for b in bals], meta=_meta(request)
    )


@router.post(
    "/leave/requests",
    response_model=APIResponse[LeaveRequestResponse],
    status_code=status.HTTP_201_CREATED,
)
async def request_leave(
    payload: LeaveRequestCreateRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("hr:leave:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[LeaveRequestResponse]:
    req = await LeaveService(session).request_leave(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=LeaveRequestResponse.model_validate(req), meta=_meta(request))


@router.post(
    "/leave/requests/{request_id}/decide",
    response_model=APIResponse[LeaveRequestResponse],
)
async def decide_leave_request(
    request_id: UUID,
    payload: LeaveRequestDecisionRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("hr:leave:approve"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[LeaveRequestResponse]:
    req = await LeaveService(session).decide_leave(request_id, payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=LeaveRequestResponse.model_validate(req), meta=_meta(request))


@router.get(
    "/leave/calendar",
    response_model=APIResponse[list[LeaveRequestResponse]],
)
async def get_leave_calendar(
    request: Request,
    _principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("hr:leave:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    company_id: Annotated[UUID, Query()],
    start_date: Annotated[date, Query()],
    end_date: Annotated[date, Query()],
) -> APIResponse[list[LeaveRequestResponse]]:
    rows = await LeaveService(session).get_leave_calendar(
        company_id, start_date=start_date, end_date=end_date
    )
    return APIResponse(
        data=[LeaveRequestResponse.model_validate(r) for r in rows], meta=_meta(request)
    )


# --- Shifts ---


@router.post(
    "/shifts/definitions",
    response_model=APIResponse[ShiftDefinitionResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_shift_definition(
    payload: ShiftDefinitionCreateRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("hr:shifts:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ShiftDefinitionResponse]:
    sh = await ShiftService(session).create_shift(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=ShiftDefinitionResponse.model_validate(sh), meta=_meta(request))


@router.post(
    "/shifts/assignments",
    response_model=APIResponse[ShiftAssignmentResponse],
    status_code=status.HTTP_201_CREATED,
)
async def assign_shift(
    payload: ShiftAssignmentCreateRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("hr:shifts:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ShiftAssignmentResponse]:
    asg = await ShiftService(session).assign_shift(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=ShiftAssignmentResponse.model_validate(asg), meta=_meta(request))


@router.post(
    "/shifts/swaps",
    response_model=APIResponse[ShiftSwapResponse],
    status_code=status.HTTP_201_CREATED,
)
async def request_shift_swap(
    payload: ShiftSwapCreateRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("hr:shifts:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ShiftSwapResponse]:
    sw = await ShiftService(session).request_swap(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=ShiftSwapResponse.model_validate(sw), meta=_meta(request))


@router.post(
    "/shifts/swaps/{swap_id}/approve",
    response_model=APIResponse[ShiftSwapResponse],
)
async def approve_shift_swap(
    swap_id: UUID,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("hr:shifts:approve"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ShiftSwapResponse]:
    sw = await ShiftService(session).approve_swap(swap_id, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=ShiftSwapResponse.model_validate(sw), meta=_meta(request))


# --- Payroll, Benefits & Expenses ---


@router.post(
    "/payroll/structures",
    response_model=APIResponse[SalaryStructureResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_salary_structure(
    payload: SalaryStructureCreateRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("hr:payroll:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[SalaryStructureResponse]:
    st = await PayrollService(session).create_salary_structure(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=SalaryStructureResponse.model_validate(st), meta=_meta(request))


@router.post(
    "/payroll/compensations",
    response_model=APIResponse[EmployeeCompensationResponse],
    status_code=status.HTTP_201_CREATED,
)
async def assign_compensation(
    payload: EmployeeCompensationCreateRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("hr:payroll:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[EmployeeCompensationResponse]:
    comp = await PayrollService(session).assign_compensation(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=EmployeeCompensationResponse.model_validate(comp), meta=_meta(request))


@router.post(
    "/payroll/periods",
    response_model=APIResponse[PayrollPeriodResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_payroll_period(
    payload: PayrollPeriodCreateRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("hr:payroll:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[PayrollPeriodResponse]:
    period = await PayrollService(session).create_period(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=PayrollPeriodResponse.model_validate(period), meta=_meta(request))


@router.post(
    "/payroll/periods/{period_id}/preview-run",
    response_model=APIResponse[PayrollRunResponse],
    status_code=status.HTTP_201_CREATED,
)
async def preview_payroll_run(
    period_id: UUID,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("hr:payroll:manage"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[PayrollRunResponse]:
    run = await PayrollService(session).preview_run(period_id, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=PayrollRunResponse.model_validate(run), meta=_meta(request))


@router.post(
    "/payroll/runs/{run_id}/approve",
    response_model=APIResponse[PayrollRunResponse],
)
async def approve_payroll_run(
    run_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:payroll:approve"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[PayrollRunResponse]:
    run = await PayrollService(session).approve_run(run_id, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=PayrollRunResponse.model_validate(run), meta=_meta(request))


@router.post(
    "/payroll/runs/{run_id}/finalize",
    response_model=APIResponse[PayrollRunResponse],
)
async def finalize_payroll_run(
    run_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:payroll:finalize"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[PayrollRunResponse]:
    run = await PayrollService(session, settings).finalize_run(run_id, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=PayrollRunResponse.model_validate(run), meta=_meta(request))


@router.post(
    "/payroll/runs/{run_id}/reverse",
    response_model=APIResponse[PayrollRunResponse],
)
async def reverse_payroll_run(
    run_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:payroll:finalize"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[PayrollRunResponse]:
    rev = await PayrollService(session).reverse_run(run_id, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=PayrollRunResponse.model_validate(rev), meta=_meta(request))


@router.get(
    "/payroll/employees/{employee_id}/payslips",
    response_model=APIResponse[list[PayslipResponse]],
)
async def list_employee_payslips(
    employee_id: UUID,
    request: Request,
    _principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("hr:payroll:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[list[PayslipResponse]]:
    rows = (
        (
            await session.execute(
                select(Payslip)
                .where(Payslip.employee_id == employee_id)
                .order_by(Payslip.generated_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return APIResponse(data=[PayslipResponse.model_validate(r) for r in rows], meta=_meta(request))


@router.post(
    "/benefits/plans",
    response_model=APIResponse[BenefitPlanResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_benefit_plan(
    payload: BenefitPlanCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:benefits:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[BenefitPlanResponse]:
    plan = await BenefitExpenseService(session).create_benefit_plan(
        payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=BenefitPlanResponse.model_validate(plan), meta=_meta(request))


@router.post(
    "/benefits/enrollments",
    response_model=APIResponse[EmployeeBenefitResponse],
    status_code=status.HTTP_201_CREATED,
)
async def enroll_benefit(
    payload: BenefitEnrollRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:benefits:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[EmployeeBenefitResponse]:
    enr = await BenefitExpenseService(session).enroll_benefit(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=EmployeeBenefitResponse.model_validate(enr), meta=_meta(request))


@router.post(
    "/expenses/claims",
    response_model=APIResponse[ExpenseClaimResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_expense_claim(
    payload: ExpenseClaimCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:expenses:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ExpenseClaimResponse]:
    claim = await BenefitExpenseService(session).create_expense_claim(
        payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ExpenseClaimResponse.model_validate(claim), meta=_meta(request))


@router.post(
    "/expenses/claims/{claim_id}/decide",
    response_model=APIResponse[ExpenseClaimResponse],
)
async def decide_expense_claim(
    claim_id: UUID,
    payload: ExpenseClaimDecisionRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:expenses:approve"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ExpenseClaimResponse]:
    claim = await BenefitExpenseService(session).decide_expense_claim(
        claim_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ExpenseClaimResponse.model_validate(claim), meta=_meta(request))


# --- HR Analytics & Reports ---


@router.get(
    "/reports/overview",
    response_model=APIResponse[dict[str, Any]],
)
async def get_hr_analytics_overview(
    request: Request,
    _principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("hr:reports:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    company_id: Annotated[UUID | None, Query()] = None,
) -> APIResponse[dict[str, Any]]:
    data = await HRAnalyticsService(session).get_overview(company_id=company_id)
    return APIResponse(data=data, meta=_meta(request))


@router.get(
    "/reports/payroll-summary",
    response_model=APIResponse[dict[str, Any]],
)
async def get_hr_payroll_analytics(
    request: Request,
    _principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:reports:payroll_read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    company_id: Annotated[UUID | None, Query()] = None,
) -> APIResponse[dict[str, Any]]:
    data = await HRAnalyticsService(session).get_payroll_summary(company_id=company_id)
    return APIResponse(data=data, meta=_meta(request))
