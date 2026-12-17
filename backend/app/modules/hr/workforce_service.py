"""Module 3 HR Workforce Services: Attendance, Biometric Adapter, Timesheets, Leave & Shifts."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Protocol
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import and_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, ConflictError, ForbiddenError, NotFoundError
from app.modules.audit.service import record_audit_event
from app.modules.hr.models import Employee
from app.modules.hr.models_workforce import (
    AttendanceCorrection,
    AttendancePolicy,
    AttendanceRecord,
    Holiday,
    HolidayCalendar,
    LeaveBalance,
    LeavePolicy,
    LeaveRequest,
    LeaveTransaction,
    LeaveType,
    ShiftAssignment,
    ShiftDefinition,
    ShiftSwap,
    Timesheet,
    TimesheetEntry,
)
from app.modules.hr.schemas_workforce import (
    AttendanceCorrectionCreateRequest,
    AttendanceCorrectionDecisionRequest,
    AttendancePolicyCreateRequest,
    AttendancePunchRequest,
    HolidayCalendarCreateRequest,
    HolidayCreateRequest,
    LeaveBalanceAccrueRequest,
    LeavePolicyCreateRequest,
    LeaveRequestCreateRequest,
    LeaveRequestDecisionRequest,
    LeaveTypeCreateRequest,
    ShiftAssignmentCreateRequest,
    ShiftDefinitionCreateRequest,
    ShiftSwapCreateRequest,
    TimesheetCreateRequest,
    TimesheetDecisionRequest,
)


class BiometricAdapterProtocol(Protocol):
    """Protocol for external biometric / hardware clock payload normalization."""

    def normalize_punch(self, raw_payload: dict[str, Any]) -> AttendancePunchRequest: ...


class StandardBiometricAdapter:
    """Default adapter converting normalized biometric device JSON to an attendance punch."""

    def normalize_punch(self, raw_payload: dict[str, Any]) -> AttendancePunchRequest:
        return AttendancePunchRequest(
            employee_id=UUID(str(raw_payload["employee_id"])),
            punch_type=raw_payload["punch_type"],
            punch_time=datetime.fromisoformat(str(raw_payload["punch_time"])),
            timezone=str(raw_payload.get("timezone", "UTC")),
            source_method="biometric",
        )


class AttendanceService:
    """Attendance policies, punch tracking (timezone + cross-midnight), corrections & scans."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_policy(
        self, data: AttendancePolicyCreateRequest, *, actor_id: UUID
    ) -> AttendancePolicy:
        policy = AttendancePolicy(
            company_id=data.company_id,
            code=data.code.strip().lower(),
            name=data.name.strip(),
            working_days=list(data.working_days),
            standard_work_minutes=data.standard_work_minutes,
            grace_minutes=data.grace_minutes,
            break_minutes=data.break_minutes,
            overtime_threshold_minutes=data.overtime_threshold_minutes,
            is_default=data.is_default,
        )
        self.session.add(policy)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Attendance policy code already exists for this company.") from exc
        await record_audit_event(
            self.session,
            action="hr.attendance.policy_created",
            resource_type="hr_attendance_policy",
            resource_id=str(policy.id),
            actor_id=actor_id,
            metadata={"code": policy.code},
        )
        return policy

    async def _get_effective_policy(self, company_id: UUID) -> AttendancePolicy | None:
        return (
            await self.session.execute(
                select(AttendancePolicy)
                .where(AttendancePolicy.company_id == company_id)
                .order_by(AttendancePolicy.is_default.desc(), AttendancePolicy.created_at.asc())
                .limit(1)
            )
        ).scalar_one_or_none()

    async def punch(self, data: AttendancePunchRequest, *, actor_id: UUID) -> AttendanceRecord:
        try:
            tz = ZoneInfo(data.timezone)
        except ZoneInfoNotFoundError as exc:
            raise AppError("INVALID_TIMEZONE", f"Unknown timezone '{data.timezone}'.") from exc

        emp = await self.session.get(Employee, data.employee_id)
        if emp is None:
            raise NotFoundError("Employee not found.")
        if emp.employment_status in ("terminated", "retired", "contract_expired", "archived"):
            raise ConflictError("Inactive employee cannot record attendance punches.")

        punch_dt = data.punch_time or datetime.now(UTC)
        if punch_dt.tzinfo is None:
            punch_dt = punch_dt.replace(tzinfo=tz)
        punch_utc = punch_dt.astimezone(UTC)
        local_date = punch_utc.astimezone(tz).date()

        policy = await self._get_effective_policy(emp.company_id)
        std_mins = policy.standard_work_minutes if policy else 480
        break_mins = policy.break_minutes if policy else 60
        grace_mins = policy.grace_minutes if policy else 15
        ot_threshold = policy.overtime_threshold_minutes if policy else 480

        if data.punch_type == "check_in":
            existing = (
                await self.session.execute(
                    select(AttendanceRecord).where(
                        AttendanceRecord.employee_id == emp.id,
                        AttendanceRecord.attendance_date == local_date,
                    )
                )
            ).scalar_one_or_none()
            if existing is not None and existing.check_in_at is not None:
                raise ConflictError("Duplicate check-in detected for this attendance date.")

            local_dt = punch_utc.astimezone(tz)
            scheduled_start = datetime.combine(
                local_date, datetime.min.time().replace(hour=9, minute=0), tzinfo=tz
            )
            shift_assignment = (
                await self.session.execute(
                    select(ShiftAssignment)
                    .where(
                        ShiftAssignment.employee_id == emp.id,
                        ShiftAssignment.effective_start_date <= local_date,
                        (
                            ShiftAssignment.effective_end_date.is_(None)
                            | (ShiftAssignment.effective_end_date >= local_date)
                        ),
                    )
                    .order_by(ShiftAssignment.effective_start_date.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if shift_assignment is not None:
                shift = await self.session.get(ShiftDefinition, shift_assignment.shift_id)
                if shift is not None:
                    scheduled_start = datetime.combine(local_date, shift.start_time, tzinfo=tz)

            is_late = local_dt > (scheduled_start + timedelta(minutes=grace_mins))
            rec = AttendanceRecord(
                tenant_id=emp.tenant_id,
                company_id=emp.company_id,
                employee_id=emp.id,
                attendance_date=local_date,
                check_in_at=punch_utc,
                timezone=data.timezone,
                source_method=data.source_method,
                is_late=is_late,
                is_missing_punch=True,
                status="present",
            )
            self.session.add(rec)
            await self.session.flush()
            await record_audit_event(
                self.session,
                action="hr.attendance.check_in",
                resource_type="hr_attendance_record",
                resource_id=str(rec.id),
                actor_id=actor_id,
                metadata={"employee_id": str(emp.id), "date": local_date.isoformat()},
            )
            return rec

        # check_out: support same-day OR open prior-day cross-midnight check-in
        open_rec: AttendanceRecord | None = (
            await self.session.execute(
                select(AttendanceRecord).where(
                    AttendanceRecord.employee_id == emp.id,
                    AttendanceRecord.attendance_date == local_date,
                )
            )
        ).scalar_one_or_none()
        if open_rec is None:
            open_rec = (
                await self.session.execute(
                    select(AttendanceRecord).where(
                        AttendanceRecord.employee_id == emp.id,
                        AttendanceRecord.attendance_date == (local_date - timedelta(days=1)),
                        AttendanceRecord.check_in_at.is_not(None),
                        AttendanceRecord.check_out_at.is_(None),
                    )
                )
            ).scalar_one_or_none()

        if open_rec is None or open_rec.check_in_at is None:
            raise ConflictError("No open check-in found to pair with check-out.")
        if open_rec.check_out_at is not None:
            raise ConflictError("Duplicate check-out detected for this attendance record.")
        if punch_utc <= open_rec.check_in_at:
            raise AppError("INVALID_PUNCH_ORDER", "Check-out timestamp must be after check-in.")

        open_rec.check_out_at = punch_utc
        open_rec.is_missing_punch = False
        gross_mins = int((open_rec.check_out_at - open_rec.check_in_at).total_seconds() // 60)
        applied_break = break_mins if gross_mins > (break_mins * 2) else 0
        net_mins = max(0, gross_mins - applied_break)
        open_rec.break_minutes = applied_break
        open_rec.work_minutes = net_mins
        open_rec.overtime_minutes = max(0, net_mins - ot_threshold)
        open_rec.is_early_departure = net_mins < std_mins
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.attendance.check_out",
            resource_type="hr_attendance_record",
            resource_id=str(open_rec.id),
            actor_id=actor_id,
            metadata={"work_minutes": net_mins, "overtime_minutes": open_rec.overtime_minutes},
        )
        return open_rec

    async def submit_correction(
        self, data: AttendanceCorrectionCreateRequest, *, actor_id: UUID
    ) -> AttendanceCorrection:
        rec = await self.session.get(AttendanceRecord, data.attendance_record_id)
        if rec is None:
            raise NotFoundError("Attendance record not found.")
        corr = AttendanceCorrection(
            company_id=rec.company_id,
            attendance_record_id=rec.id,
            employee_id=rec.employee_id,
            requested_check_in=data.requested_check_in,
            requested_check_out=data.requested_check_out,
            reason=data.reason.strip(),
            status="pending",
        )
        self.session.add(corr)
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.attendance.correction_submitted",
            resource_type="hr_attendance_correction",
            resource_id=str(corr.id),
            actor_id=actor_id,
            metadata={"record_id": str(rec.id)},
        )
        return corr

    async def review_correction(
        self, correction_id: UUID, data: AttendanceCorrectionDecisionRequest, *, actor_id: UUID
    ) -> AttendanceCorrection:
        corr = await self.session.get(AttendanceCorrection, correction_id)
        if corr is None:
            raise NotFoundError("Attendance correction not found.")
        if corr.status != "pending":
            raise ConflictError("Attendance correction has already been reviewed.")
        emp = await self.session.get(Employee, corr.employee_id)
        if emp is not None and emp.user_id == actor_id:
            raise ForbiddenError("Employees cannot approve their own attendance correction.")

        now = datetime.now(UTC)
        corr.status = data.decision
        corr.reviewed_by = actor_id
        corr.reviewed_at = now

        if data.decision == "approved":
            rec = await self.session.get(AttendanceRecord, corr.attendance_record_id)
            if rec is not None:
                if corr.requested_check_in is not None:
                    rec.check_in_at = corr.requested_check_in
                if corr.requested_check_out is not None:
                    rec.check_out_at = corr.requested_check_out
                if rec.check_in_at is not None and rec.check_out_at is not None:
                    if rec.check_out_at <= rec.check_in_at:
                        raise AppError("INVALID_PUNCH_ORDER", "Check-out must be after check-in.")
                    policy = await self._get_effective_policy(rec.company_id)
                    break_mins = policy.break_minutes if policy else 60
                    ot_thresh = policy.overtime_threshold_minutes if policy else 480
                    gross_mins = int((rec.check_out_at - rec.check_in_at).total_seconds() // 60)
                    applied_break = break_mins if gross_mins > (break_mins * 2) else 0
                    net_mins = max(0, gross_mins - applied_break)
                    rec.break_minutes = applied_break
                    rec.work_minutes = net_mins
                    rec.overtime_minutes = max(0, net_mins - ot_thresh)
                    rec.is_missing_punch = False
        await self.session.flush()
        return corr

    async def list_missing_punches(self, company_id: UUID) -> list[AttendanceRecord]:
        return list(
            (
                await self.session.execute(
                    select(AttendanceRecord)
                    .where(
                        AttendanceRecord.company_id == company_id,
                        AttendanceRecord.is_missing_punch.is_(True),
                    )
                    .order_by(AttendanceRecord.attendance_date.desc())
                )
            )
            .scalars()
            .all()
        )


class TimesheetService:
    """Weekly/daily timesheets with billable hours, rejection & resubmission."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_or_resubmit_timesheet(
        self, data: TimesheetCreateRequest, *, actor_id: UUID
    ) -> Timesheet:
        if data.period_end < data.period_start:
            raise AppError("INVALID_PERIOD", "Timesheet period_end must be >= period_start.")
        emp = await self.session.get(Employee, data.employee_id)
        if emp is None:
            raise NotFoundError("Employee not found.")

        total_hrs = Decimal("0.00")
        billable_hrs = Decimal("0.00")
        for entry in data.entries:
            if entry.work_date < data.period_start or entry.work_date > data.period_end:
                raise AppError("INVALID_ENTRY_DATE", "Entry work_date is outside timesheet period.")
            total_hrs += entry.hours
            if entry.is_billable:
                billable_hrs += entry.hours

        existing = (
            await self.session.execute(
                select(Timesheet).where(
                    Timesheet.employee_id == emp.id,
                    Timesheet.period_start == data.period_start,
                    Timesheet.period_end == data.period_end,
                )
            )
        ).scalar_one_or_none()

        now = datetime.now(UTC)
        if existing is not None:
            if existing.status not in ("draft", "rejected"):
                raise ConflictError(f"Timesheet in status '{existing.status}' cannot be replaced.")
            old_entries = (
                (
                    await self.session.execute(
                        select(TimesheetEntry).where(TimesheetEntry.timesheet_id == existing.id)
                    )
                )
                .scalars()
                .all()
            )
            for old in old_entries:
                await self.session.delete(old)
            ts = existing
            ts.total_hours = total_hrs
            ts.billable_hours = billable_hrs
            ts.rejection_reason = None
            ts.status = "submitted" if data.submit_immediately else "draft"
            ts.submitted_at = now if data.submit_immediately else None
        else:
            ts = Timesheet(
                company_id=emp.company_id,
                employee_id=emp.id,
                period_start=data.period_start,
                period_end=data.period_end,
                total_hours=total_hrs,
                billable_hours=billable_hrs,
                status="submitted" if data.submit_immediately else "draft",
                submitted_at=now if data.submit_immediately else None,
            )
            self.session.add(ts)
            await self.session.flush()

        for entry in data.entries:
            self.session.add(
                TimesheetEntry(
                    timesheet_id=ts.id,
                    work_date=entry.work_date,
                    project_ref=entry.project_ref,
                    task_ref=entry.task_ref,
                    hours=entry.hours,
                    is_billable=entry.is_billable,
                    notes=entry.notes,
                )
            )
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.timesheets.upserted",
            resource_type="hr_timesheet",
            resource_id=str(ts.id),
            actor_id=actor_id,
            metadata={"status": ts.status, "total_hours": str(ts.total_hours)},
        )
        return ts

    async def decide_timesheet(
        self, timesheet_id: UUID, data: TimesheetDecisionRequest, *, actor_id: UUID
    ) -> Timesheet:
        ts = await self.session.get(Timesheet, timesheet_id)
        if ts is None:
            raise NotFoundError("Timesheet not found.")
        if ts.status != "submitted":
            raise ConflictError("Only submitted timesheets can be approved or rejected.")
        emp = await self.session.get(Employee, ts.employee_id)
        if emp is not None and emp.user_id == actor_id:
            raise ForbiddenError("Employees cannot approve their own timesheet.")

        ts.status = data.decision
        if data.decision == "approved":
            ts.approved_by = actor_id
        else:
            ts.rejection_reason = data.rejection_reason or "Rejected by reviewer"
        await self.session.flush()
        return ts


class LeaveService:
    """Holiday calendars, policies, FOR UPDATE balance ledgers, accrual, overlap & approvals."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_holiday_calendar(
        self, data: HolidayCalendarCreateRequest, *, actor_id: UUID
    ) -> HolidayCalendar:
        cal = HolidayCalendar(
            company_id=data.company_id,
            code=data.code.strip().lower(),
            name=data.name.strip(),
            country_code=data.country_code.strip().upper(),
            region_code=data.region_code,
            is_default=data.is_default,
        )
        self.session.add(cal)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Holiday calendar code already exists for this company.") from exc
        await record_audit_event(
            self.session,
            action="hr.leave.calendar_created",
            resource_type="hr_holiday_calendar",
            resource_id=str(cal.id),
            actor_id=actor_id,
            metadata={"code": cal.code},
        )
        return cal

    async def add_holiday(
        self, calendar_id: UUID, data: HolidayCreateRequest, *, actor_id: UUID
    ) -> Holiday:
        cal = await self.session.get(HolidayCalendar, calendar_id)
        if cal is None:
            raise NotFoundError("Holiday calendar not found.")
        hol = Holiday(
            calendar_id=cal.id,
            holiday_date=data.holiday_date,
            name=data.name.strip(),
            is_optional=data.is_optional,
        )
        self.session.add(hol)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("A holiday is already registered on this date.") from exc
        await record_audit_event(
            self.session,
            action="hr.leave.holiday_added",
            resource_type="hr_holiday",
            resource_id=str(hol.id),
            actor_id=actor_id,
            metadata={"date": hol.holiday_date.isoformat()},
        )
        return hol

    async def create_leave_type(
        self, data: LeaveTypeCreateRequest, *, actor_id: UUID, tenant_id: UUID | None = None
    ) -> LeaveType:
        lt = LeaveType(
            tenant_id=tenant_id,
            company_id=data.company_id,
            code=data.code.strip().upper(),
            name=data.name.strip(),
            is_paid=data.is_paid,
            allows_half_day=data.allows_half_day,
            is_active=True,
        )
        self.session.add(lt)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Leave type code already exists for this company.") from exc
        await record_audit_event(
            self.session,
            action="hr.leave.type_created",
            resource_type="hr_leave_type",
            resource_id=str(lt.id),
            actor_id=actor_id,
            metadata={"code": lt.code},
        )
        return lt

    async def create_leave_policy(
        self, data: LeavePolicyCreateRequest, *, actor_id: UUID
    ) -> LeavePolicy:
        lt = await self.session.get(LeaveType, data.leave_type_id)
        if lt is None or lt.company_id != data.company_id:
            raise NotFoundError("Leave type not found in specified company.")
        policy = LeavePolicy(
            company_id=data.company_id,
            leave_type_id=lt.id,
            employee_category=data.employee_category.strip(),
            work_location=data.work_location,
            annual_entitlement_days=data.annual_entitlement_days,
            accrual_frequency=data.accrual_frequency,
            max_carry_forward_days=data.max_carry_forward_days,
            carry_forward_expiry_days=data.carry_forward_expiry_days,
            is_encashable=data.is_encashable,
        )
        self.session.add(policy)
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.leave.policy_created",
            resource_type="hr_leave_policy",
            resource_id=str(policy.id),
            actor_id=actor_id,
            metadata={"leave_type": lt.code},
        )
        return policy

    async def accrue_balances(
        self, data: LeaveBalanceAccrueRequest, *, actor_id: UUID
    ) -> list[LeaveBalance]:
        policies_stmt = select(LeavePolicy).where(LeavePolicy.company_id == data.company_id)
        if data.leave_type_id is not None:
            policies_stmt = policies_stmt.where(LeavePolicy.leave_type_id == data.leave_type_id)
        policies = list((await self.session.execute(policies_stmt)).scalars().all())
        if not policies:
            raise NotFoundError("No leave policies configured for company.")

        emp_stmt = select(Employee).where(
            Employee.company_id == data.company_id,
            Employee.employment_status.in_(("active", "confirmed", "probation")),
        )
        if data.employee_id is not None:
            emp_stmt = emp_stmt.where(Employee.id == data.employee_id)
        employees = list((await self.session.execute(emp_stmt)).scalars().all())

        updated: list[LeaveBalance] = []
        for emp in employees:
            for pol in policies:
                if pol.employee_category not in ("all", emp.employee_category):
                    continue
                if pol.work_location and emp.work_location != pol.work_location:
                    continue

                bal = (
                    await self.session.execute(
                        select(LeaveBalance)
                        .where(
                            LeaveBalance.employee_id == emp.id,
                            LeaveBalance.leave_type_id == pol.leave_type_id,
                            LeaveBalance.balance_year == data.balance_year,
                        )
                        .with_for_update()
                    )
                ).scalar_one_or_none()
                if bal is None:
                    bal = LeaveBalance(
                        company_id=data.company_id,
                        employee_id=emp.id,
                        leave_type_id=pol.leave_type_id,
                        balance_year=data.balance_year,
                    )
                    self.session.add(bal)
                    await self.session.flush()

                increment = (
                    data.days_override
                    if data.days_override is not None
                    else (
                        (pol.annual_entitlement_days / Decimal("12")).quantize(Decimal("0.01"))
                        if pol.accrual_frequency == "monthly"
                        else pol.annual_entitlement_days
                    )
                )
                bal.accrued_days += increment
                self.session.add(
                    LeaveTransaction(
                        leave_balance_id=bal.id,
                        transaction_type="accrual",
                        days_delta=increment,
                        notes=f"Year {data.balance_year} {pol.accrual_frequency} accrual",
                        created_by=actor_id,
                    )
                )
                updated.append(bal)

        await self.session.flush()
        return updated

    async def _company_holiday_dates(self, company_id: UUID) -> set[date]:
        cal = (
            await self.session.execute(
                select(HolidayCalendar)
                .where(HolidayCalendar.company_id == company_id)
                .order_by(HolidayCalendar.is_default.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if cal is None:
            return set()
        rows = (
            (
                await self.session.execute(
                    select(Holiday.holiday_date).where(
                        Holiday.calendar_id == cal.id,
                        Holiday.is_optional.is_(False),
                    )
                )
            )
            .scalars()
            .all()
        )
        return set(rows)

    async def request_leave(
        self, data: LeaveRequestCreateRequest, *, actor_id: UUID
    ) -> LeaveRequest:
        if data.end_date < data.start_date:
            raise AppError("INVALID_DATE_RANGE", "Leave end_date must be >= start_date.")
        emp = await self.session.get(Employee, data.employee_id)
        if emp is None:
            raise NotFoundError("Employee not found.")
        lt = await self.session.get(LeaveType, data.leave_type_id)
        if lt is None or lt.company_id != emp.company_id or not lt.is_active:
            raise NotFoundError("Active leave type not found for employee company.")

        if data.partial_day is not None:
            if not lt.allows_half_day:
                raise ConflictError("Half-day leave is not allowed for this leave type.")
            if data.start_date != data.end_date:
                raise AppError(
                    "INVALID_PARTIAL_DAY", "Half-day requests must span a single calendar date."
                )

        # Overlap check against active pending/approved leave requests
        overlap = (
            await self.session.execute(
                select(LeaveRequest).where(
                    LeaveRequest.employee_id == emp.id,
                    LeaveRequest.status.in_(("pending", "manager_approved", "approved")),
                    and_(
                        LeaveRequest.start_date <= data.end_date,
                        LeaveRequest.end_date >= data.start_date,
                    ),
                )
            )
        ).scalar_one_or_none()
        if overlap is not None:
            raise ConflictError("Overlapping leave request already exists for these dates.")

        holidays = await self._company_holiday_dates(emp.company_id)
        if data.partial_day is not None:
            if data.start_date.weekday() in (5, 6) or data.start_date in holidays:
                raise AppError("NON_WORKING_DAY", "Requested partial day is a weekend or holiday.")
            days_requested = Decimal("0.50")
        else:
            count = 0
            cur = data.start_date
            while cur <= data.end_date:
                if cur.weekday() not in (5, 6) and cur not in holidays:
                    count += 1
                cur += timedelta(days=1)
            if count == 0:
                raise AppError("NO_WORKING_DAYS", "Selected dates contain only weekends/holidays.")
            days_requested = Decimal(str(count)).quantize(Decimal("0.00"))

        bal = (
            await self.session.execute(
                select(LeaveBalance)
                .where(
                    LeaveBalance.employee_id == emp.id,
                    LeaveBalance.leave_type_id == lt.id,
                    LeaveBalance.balance_year == data.start_date.year,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()

        if lt.is_paid:
            if bal is None or bal.available_days < days_requested:
                raise ConflictError("Insufficient leave balance for this request.")
            bal.pending_days += days_requested

        req = LeaveRequest(
            tenant_id=emp.tenant_id,
            company_id=emp.company_id,
            employee_id=emp.id,
            leave_type_id=lt.id,
            start_date=data.start_date,
            end_date=data.end_date,
            partial_day=data.partial_day,
            days_requested=days_requested,
            reason=data.reason,
            status="pending",
        )
        self.session.add(req)
        await self.session.flush()
        if bal is not None and lt.is_paid:
            self.session.add(
                LeaveTransaction(
                    leave_balance_id=bal.id,
                    transaction_type="hold",
                    days_delta=-days_requested,
                    reference_id=req.id,
                    notes="Leave request pending hold",
                    created_by=actor_id,
                )
            )
            await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.leave.requested",
            resource_type="hr_leave_request",
            resource_id=str(req.id),
            actor_id=actor_id,
            metadata={"days": str(days_requested), "leave_type": lt.code},
        )
        return req

    async def decide_leave(
        self, request_id: UUID, data: LeaveRequestDecisionRequest, *, actor_id: UUID
    ) -> LeaveRequest:
        req = await self.session.get(LeaveRequest, request_id)
        if req is None:
            raise NotFoundError("Leave request not found.")
        emp = await self.session.get(Employee, req.employee_id)
        lt = await self.session.get(LeaveType, req.leave_type_id)

        if data.decision != "cancel" and emp is not None and emp.user_id == actor_id:
            raise ForbiddenError("Employees cannot approve or reject their own leave request.")

        if req.status in ("rejected", "cancelled"):
            raise ConflictError(f"Leave request is already '{req.status}'.")

        bal = (
            await self.session.execute(
                select(LeaveBalance)
                .where(
                    LeaveBalance.employee_id == req.employee_id,
                    LeaveBalance.leave_type_id == req.leave_type_id,
                    LeaveBalance.balance_year == req.start_date.year,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()

        if data.decision == "approve_manager":
            if req.status != "pending":
                raise ConflictError("Manager approval applies only to pending leave requests.")
            req.manager_approved_by = actor_id
            req.delegated_approver_id = data.delegated_approver_id
            req.status = "manager_approved"
        elif data.decision == "approve_hr":
            if req.status not in ("pending", "manager_approved"):
                raise ConflictError("Leave request cannot be HR-approved from its current state.")
            req.hr_approved_by = actor_id
            req.status = "approved"
            if bal is not None and lt is not None and lt.is_paid:
                bal.pending_days = max(Decimal("0.00"), bal.pending_days - req.days_requested)
                bal.used_days += req.days_requested
                self.session.add(
                    LeaveTransaction(
                        leave_balance_id=bal.id,
                        transaction_type="deduct",
                        days_delta=-req.days_requested,
                        reference_id=req.id,
                        notes="Leave approved & deducted",
                        created_by=actor_id,
                    )
                )
        else:
            # reject or cancel: release held pending days if not yet finalized
            was_approved = req.status == "approved"
            req.status = "rejected" if data.decision == "reject" else "cancelled"
            req.rejection_reason = data.rejection_reason
            if bal is not None and lt is not None and lt.is_paid:
                if was_approved:
                    bal.used_days = max(Decimal("0.00"), bal.used_days - req.days_requested)
                else:
                    bal.pending_days = max(Decimal("0.00"), bal.pending_days - req.days_requested)
                self.session.add(
                    LeaveTransaction(
                        leave_balance_id=bal.id,
                        transaction_type="release",
                        days_delta=req.days_requested,
                        reference_id=req.id,
                        notes=f"Leave {req.status} balance release",
                        created_by=actor_id,
                    )
                )
        await self.session.flush()
        return req

    async def get_leave_calendar(
        self, company_id: UUID, *, start_date: date, end_date: date
    ) -> list[LeaveRequest]:
        return list(
            (
                await self.session.execute(
                    select(LeaveRequest)
                    .where(
                        LeaveRequest.company_id == company_id,
                        LeaveRequest.status.in_(("approved", "manager_approved")),
                        and_(
                            LeaveRequest.start_date <= end_date,
                            LeaveRequest.end_date >= start_date,
                        ),
                    )
                    .order_by(LeaveRequest.start_date.asc())
                )
            )
            .scalars()
            .all()
        )


class ShiftService:
    """Shift definitions, date-overlap conflict detection, swaps & coverage."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_shift(
        self, data: ShiftDefinitionCreateRequest, *, actor_id: UUID
    ) -> ShiftDefinition:
        try:
            ZoneInfo(data.timezone)
        except ZoneInfoNotFoundError as exc:
            raise AppError("INVALID_TIMEZONE", f"Unknown timezone '{data.timezone}'.") from exc
        shift = ShiftDefinition(
            company_id=data.company_id,
            code=data.code.strip().lower(),
            name=data.name.strip(),
            start_time=data.start_time,
            end_time=data.end_time,
            crosses_midnight=data.crosses_midnight,
            timezone=data.timezone,
            break_minutes=data.break_minutes,
            is_flexible=data.is_flexible,
            is_rotating=data.is_rotating,
        )
        self.session.add(shift)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Shift code already exists for this company.") from exc
        await record_audit_event(
            self.session,
            action="hr.shifts.created",
            resource_type="hr_shift_definition",
            resource_id=str(shift.id),
            actor_id=actor_id,
            metadata={"code": shift.code},
        )
        return shift

    async def assign_shift(
        self, data: ShiftAssignmentCreateRequest, *, actor_id: UUID
    ) -> ShiftAssignment:
        emp = await self.session.get(Employee, data.employee_id)
        if emp is None:
            raise NotFoundError("Employee not found.")
        shift = await self.session.get(ShiftDefinition, data.shift_id)
        if shift is None or shift.company_id != emp.company_id:
            raise NotFoundError("Shift definition not found in employee company.")
        if data.effective_end_date and data.effective_end_date < data.effective_start_date:
            raise AppError("INVALID_DATE_RANGE", "effective_end_date must be >= start date.")

        existing = list(
            (
                await self.session.execute(
                    select(ShiftAssignment).where(ShiftAssignment.employee_id == emp.id)
                )
            )
            .scalars()
            .all()
        )
        new_end = data.effective_end_date or date.max
        for row in existing:
            row_end = row.effective_end_date or date.max
            if row.effective_start_date <= new_end and row_end >= data.effective_start_date:
                raise ConflictError("Shift assignment conflicts with an existing schedule window.")

        assignment = ShiftAssignment(
            company_id=emp.company_id,
            employee_id=emp.id,
            shift_id=shift.id,
            effective_start_date=data.effective_start_date,
            effective_end_date=data.effective_end_date,
        )
        self.session.add(assignment)
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.shifts.assigned",
            resource_type="hr_shift_assignment",
            resource_id=str(assignment.id),
            actor_id=actor_id,
            metadata={"employee_id": str(emp.id), "shift_code": shift.code},
        )
        return assignment

    async def request_swap(self, data: ShiftSwapCreateRequest, *, actor_id: UUID) -> ShiftSwap:
        if data.requester_employee_id == data.target_employee_id:
            raise AppError("INVALID_SWAP", "Cannot swap a shift with yourself.")
        req_emp = await self.session.get(Employee, data.requester_employee_id)
        tgt_emp = await self.session.get(Employee, data.target_employee_id)
        if req_emp is None or tgt_emp is None or req_emp.company_id != tgt_emp.company_id:
            raise ConflictError("Shift swap employees must belong to the same company.")
        swap = ShiftSwap(
            company_id=req_emp.company_id,
            requester_employee_id=req_emp.id,
            target_employee_id=tgt_emp.id,
            swap_date=data.swap_date,
            reason=data.reason,
            status="pending",
        )
        self.session.add(swap)
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.shifts.swap_requested",
            resource_type="hr_shift_swap",
            resource_id=str(swap.id),
            actor_id=actor_id,
            metadata={"swap_date": data.swap_date.isoformat()},
        )
        return swap

    async def approve_swap(self, swap_id: UUID, *, actor_id: UUID) -> ShiftSwap:
        swap = await self.session.get(ShiftSwap, swap_id)
        if swap is None:
            raise NotFoundError("Shift swap request not found.")
        if swap.status != "pending":
            raise ConflictError("Shift swap has already been processed.")
        swap.status = "approved"
        swap.approved_by = actor_id
        await self.session.flush()
        return swap
