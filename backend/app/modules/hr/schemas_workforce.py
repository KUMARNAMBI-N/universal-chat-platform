"""Attendance, Timesheets, Leave, Shifts, Payroll, Benefits, Expenses & Analytics schemas."""

from datetime import date, datetime, time
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

# --- Attendance & Timesheets ---


class AttendancePolicyCreateRequest(BaseModel):
    company_id: UUID
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=160)
    working_days: list[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4])
    standard_work_minutes: int = Field(default=480, ge=60, le=960)
    grace_minutes: int = Field(default=15, ge=0, le=120)
    break_minutes: int = Field(default=60, ge=0, le=240)
    overtime_threshold_minutes: int = Field(default=480, ge=60, le=960)
    is_default: bool = True


class AttendancePolicyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    code: str
    name: str
    standard_work_minutes: int
    grace_minutes: int
    overtime_threshold_minutes: int
    is_default: bool


class AttendancePunchRequest(BaseModel):
    employee_id: UUID
    punch_type: Literal["check_in", "check_out"]
    punch_time: datetime | None = None
    timezone: str = Field(default="UTC", max_length=64)
    source_method: Literal["manual", "self_service", "admin", "external", "biometric"] = (
        "self_service"
    )


class AttendanceRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    employee_id: UUID
    attendance_date: date
    check_in_at: datetime | None
    check_out_at: datetime | None
    timezone: str
    source_method: str
    work_minutes: int
    break_minutes: int
    overtime_minutes: int
    is_late: bool
    is_early_departure: bool
    is_missing_punch: bool
    status: str


class AttendanceCorrectionCreateRequest(BaseModel):
    attendance_record_id: UUID
    requested_check_in: datetime | None = None
    requested_check_out: datetime | None = None
    reason: str = Field(min_length=2, max_length=500)


class AttendanceCorrectionDecisionRequest(BaseModel):
    decision: Literal["approved", "rejected"]


class AttendanceCorrectionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    attendance_record_id: UUID
    employee_id: UUID
    requested_check_in: datetime | None
    requested_check_out: datetime | None
    reason: str
    status: str
    reviewed_by: UUID | None
    reviewed_at: datetime | None


class TimesheetEntryInput(BaseModel):
    work_date: date
    project_ref: str | None = Field(default=None, max_length=120)
    task_ref: str | None = Field(default=None, max_length=120)
    hours: Decimal = Field(gt=0, le=24)
    is_billable: bool = True
    notes: str | None = Field(default=None, max_length=500)


class TimesheetCreateRequest(BaseModel):
    employee_id: UUID
    period_start: date
    period_end: date
    entries: list[TimesheetEntryInput] = Field(min_length=1)
    submit_immediately: bool = False


class TimesheetDecisionRequest(BaseModel):
    decision: Literal["approved", "rejected"]
    rejection_reason: str | None = Field(default=None, max_length=500)


class TimesheetResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    employee_id: UUID
    period_start: date
    period_end: date
    total_hours: Decimal
    billable_hours: Decimal
    status: str
    submitted_at: datetime | None
    approved_by: UUID | None
    rejection_reason: str | None


# --- Leave & Holidays ---


class HolidayCalendarCreateRequest(BaseModel):
    company_id: UUID
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=160)
    country_code: str = Field(default="US", max_length=12)
    region_code: str | None = Field(default=None, max_length=64)
    is_default: bool = True


class HolidayCreateRequest(BaseModel):
    holiday_date: date
    name: str = Field(min_length=2, max_length=160)
    is_optional: bool = False


class HolidayResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    calendar_id: UUID
    holiday_date: date
    name: str
    is_optional: bool


class LeaveTypeCreateRequest(BaseModel):
    company_id: UUID
    code: str = Field(min_length=2, max_length=48)
    name: str = Field(min_length=2, max_length=120)
    is_paid: bool = True
    allows_half_day: bool = True


class LeaveTypeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    code: str
    name: str
    is_paid: bool
    allows_half_day: bool
    is_active: bool


class LeavePolicyCreateRequest(BaseModel):
    company_id: UUID
    leave_type_id: UUID
    employee_category: str = "all"
    work_location: str | None = None
    annual_entitlement_days: Decimal = Field(default=Decimal("15.00"), ge=0, le=365)
    accrual_frequency: Literal["monthly", "annual"] = "monthly"
    max_carry_forward_days: Decimal = Field(default=Decimal("5.00"), ge=0, le=365)
    carry_forward_expiry_days: int | None = Field(default=90, ge=1, le=365)
    is_encashable: bool = False


class LeaveBalanceAccrueRequest(BaseModel):
    company_id: UUID
    balance_year: int = Field(ge=2020, le=2100)
    employee_id: UUID | None = None
    leave_type_id: UUID | None = None
    days_override: Decimal | None = Field(default=None, ge=0, le=365)


class LeaveBalanceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    employee_id: UUID
    leave_type_id: UUID
    balance_year: int
    opening_days: Decimal
    accrued_days: Decimal
    carry_forward_days: Decimal
    used_days: Decimal
    pending_days: Decimal
    encashed_days: Decimal
    available_days: Decimal


class LeaveRequestCreateRequest(BaseModel):
    employee_id: UUID
    leave_type_id: UUID
    start_date: date
    end_date: date
    partial_day: Literal["first_half", "second_half"] | None = None
    reason: str | None = Field(default=None, max_length=500)


class LeaveRequestDecisionRequest(BaseModel):
    decision: Literal["approve_manager", "approve_hr", "reject", "cancel"]
    rejection_reason: str | None = Field(default=None, max_length=500)
    delegated_approver_id: UUID | None = None


class LeaveRequestResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    employee_id: UUID
    leave_type_id: UUID
    start_date: date
    end_date: date
    partial_day: str | None
    days_requested: Decimal
    status: str
    manager_approved_by: UUID | None
    hr_approved_by: UUID | None
    rejection_reason: str | None
    created_at: datetime


# --- Shifts ---


class ShiftDefinitionCreateRequest(BaseModel):
    company_id: UUID
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=120)
    start_time: time
    end_time: time
    crosses_midnight: bool = False
    timezone: str = Field(default="UTC", max_length=64)
    break_minutes: int = Field(default=30, ge=0, le=240)
    is_flexible: bool = False
    is_rotating: bool = False


class ShiftDefinitionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    code: str
    name: str
    start_time: time
    end_time: time
    crosses_midnight: bool
    timezone: str


class ShiftAssignmentCreateRequest(BaseModel):
    employee_id: UUID
    shift_id: UUID
    effective_start_date: date
    effective_end_date: date | None = None


class ShiftAssignmentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    employee_id: UUID
    shift_id: UUID
    effective_start_date: date
    effective_end_date: date | None


class ShiftSwapCreateRequest(BaseModel):
    requester_employee_id: UUID
    target_employee_id: UUID
    swap_date: date
    reason: str | None = Field(default=None, max_length=400)


class ShiftSwapResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    requester_employee_id: UUID
    target_employee_id: UUID
    swap_date: date
    status: str
    approved_by: UUID | None


# --- Payroll, Benefits & Expenses ---


class SalaryComponentInput(BaseModel):
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=120)
    component_type: Literal["earning", "deduction", "employer_contribution"]
    calculation_mode: Literal["fixed", "percent_of_basic"] = "fixed"
    amount_or_percent: Decimal = Field(ge=0)
    is_taxable: bool = True


class SalaryStructureCreateRequest(BaseModel):
    company_id: UUID
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=160)
    country_code: str = Field(default="US", max_length=12)
    region_code: str | None = None
    currency: str = Field(default="USD", max_length=12)
    components: list[SalaryComponentInput] = Field(default_factory=list)


class SalaryStructureResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    code: str
    name: str
    country_code: str
    region_code: str | None
    currency: str
    is_active: bool


class EmployeeCompensationCreateRequest(BaseModel):
    employee_id: UUID
    structure_id: UUID | None = None
    base_salary: Decimal = Field(gt=0)
    currency: str = Field(default="USD", max_length=12)
    country_code: str = Field(default="US", max_length=12)
    region_code: str | None = None
    effective_from: date


class EmployeeCompensationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    employee_id: UUID
    structure_id: UUID | None
    base_salary: Decimal
    currency: str
    country_code: str
    region_code: str | None
    effective_from: date
    effective_to: date | None
    status: str


class PayrollPeriodCreateRequest(BaseModel):
    company_id: UUID
    period_code: str = Field(min_length=3, max_length=48)
    country_code: str = Field(default="US", max_length=12)
    region_code: str | None = None
    tax_year: int = Field(ge=2020, le=2100)
    start_date: date
    end_date: date
    pay_date: date


class PayrollPeriodResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    period_code: str
    country_code: str
    region_code: str | None
    tax_year: int
    start_date: date
    end_date: date
    pay_date: date
    status: str


class PayrollRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    period_id: UUID
    run_number: int
    strategy_version: str
    status: str
    reversal_of_run_id: UUID | None
    total_gross: Decimal
    total_deductions: Decimal
    total_net: Decimal
    approved_by: UUID | None
    finalized_at: datetime | None


class PayslipResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    payroll_run_item_id: UUID
    employee_id: UUID
    version_number: int
    storage_key: str
    summary_json: dict[str, Any]
    generated_at: datetime


class BenefitPlanCreateRequest(BaseModel):
    company_id: UUID
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=160)
    category: str = Field(min_length=2, max_length=64)
    employer_contribution: Decimal = Field(default=Decimal("0.00"), ge=0)
    employee_contribution: Decimal = Field(default=Decimal("0.00"), ge=0)
    eligibility_rules: dict[str, Any] = Field(default_factory=dict)


class BenefitEnrollRequest(BaseModel):
    employee_id: UUID
    plan_id: UUID
    enrolled_at: date


class BenefitPlanResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    code: str
    name: str
    category: str
    employer_contribution: Decimal
    employee_contribution: Decimal
    is_active: bool


class EmployeeBenefitResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    employee_id: UUID
    plan_id: UUID
    enrolled_at: date
    status: str


class ExpenseItemInput(BaseModel):
    category: str = Field(min_length=2, max_length=64)
    expense_date: date
    amount: Decimal = Field(gt=0)
    description: str = Field(min_length=2, max_length=300)
    receipt_storage_key: str | None = Field(default=None, max_length=512)


class ExpenseClaimCreateRequest(BaseModel):
    employee_id: UUID
    currency: str = Field(default="USD", max_length=12)
    items: list[ExpenseItemInput] = Field(min_length=1)


class ExpenseClaimDecisionRequest(BaseModel):
    decision: Literal["approved", "rejected", "reimbursed"]
    rejection_reason: str | None = Field(default=None, max_length=500)
    payment_reference: str | None = Field(default=None, max_length=120)


class ExpenseClaimResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    employee_id: UUID
    claim_number: str
    total_amount: Decimal
    currency: str
    status: str
    rejection_reason: str | None
    payment_reference: str | None
    reimbursed_at: datetime | None
