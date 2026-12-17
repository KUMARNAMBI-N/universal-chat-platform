"""Module 3 HR Payroll (Pluggable Jurisdiction Tax Strategy), Benefits, Expenses & Analytics."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import and_, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.infrastructure.storage import build_erp_storage_key
from app.modules.audit.service import record_audit_event
from app.modules.hr.models import Employee, EmploymentContract
from app.modules.hr.models_talent import (
    CandidateApplication,
    EmployeeCertification,
    OffboardingInstance,
    OnboardingInstance,
    PerformanceReview,
    TrainingEnrollment,
)
from app.modules.hr.models_workforce import (
    AttendanceRecord,
    BenefitPlan,
    EmployeeBenefit,
    EmployeeCompensation,
    ExpenseClaim,
    ExpenseClaimItem,
    LeaveRequest,
    LeaveType,
    PayrollPayment,
    PayrollPeriod,
    PayrollRun,
    PayrollRunItem,
    Payslip,
    SalaryComponent,
    SalaryStructure,
)
from app.modules.hr.schemas_workforce import (
    BenefitEnrollRequest,
    BenefitPlanCreateRequest,
    EmployeeCompensationCreateRequest,
    ExpenseClaimCreateRequest,
    ExpenseClaimDecisionRequest,
    PayrollPeriodCreateRequest,
    SalaryStructureCreateRequest,
)
from app.modules.notifications.outbox_service import enqueue_notification_outbox


@dataclass(frozen=True)
class TaxBracket:
    up_to_annual: Decimal | None  # None = top marginal bracket
    rate: Decimal


@dataclass(frozen=True)
class TaxCalculationResult:
    employee_tax: Decimal
    employer_contributions: Decimal
    strategy_version: str
    breakdown: dict[str, Any]


class TaxStrategyProtocol(Protocol):
    """Pluggable jurisdiction-specific payroll tax calculation strategy."""

    def calculate(
        self,
        *,
        period_taxable_income: Decimal,
        periods_per_year: int = 12,
    ) -> TaxCalculationResult: ...


class BracketTaxStrategy:
    """Progressive annualized tax bracket + employer statutory contribution strategy."""

    def __init__(
        self,
        *,
        version: str,
        brackets: tuple[TaxBracket, ...],
        employer_rate: Decimal,
    ) -> None:
        self.version = version
        self.brackets = brackets
        self.employer_rate = employer_rate

    def calculate(
        self,
        *,
        period_taxable_income: Decimal,
        periods_per_year: int = 12,
    ) -> TaxCalculationResult:
        if period_taxable_income <= Decimal("0.00"):
            return TaxCalculationResult(
                employee_tax=Decimal("0.00"),
                employer_contributions=Decimal("0.00"),
                strategy_version=self.version,
                breakdown={"annualized_taxable": "0.00", "method": "progressive_bracket"},
            )

        annual_income = period_taxable_income * Decimal(str(periods_per_year))
        annual_tax = Decimal("0.00")
        prev_cap = Decimal("0.00")
        for br in self.brackets:
            if br.up_to_annual is None:
                slice_amt = max(Decimal("0.00"), annual_income - prev_cap)
                annual_tax += slice_amt * br.rate
                break
            if annual_income <= prev_cap:
                break
            slice_amt = min(annual_income, br.up_to_annual) - prev_cap
            annual_tax += max(Decimal("0.00"), slice_amt) * br.rate
            prev_cap = br.up_to_annual

        period_tax = (annual_tax / Decimal(str(periods_per_year))).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        employer_contrib = (period_taxable_income * self.employer_rate).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        return TaxCalculationResult(
            employee_tax=period_tax,
            employer_contributions=employer_contrib,
            strategy_version=self.version,
            breakdown={
                "annualized_taxable": str(annual_income),
                "annualized_tax": str(annual_tax.quantize(Decimal("0.01"))),
                "employer_rate": str(self.employer_rate),
            },
        )


class JurisdictionTaxRegistry:
    """Registry resolving country/region/tax_year tax strategies cleanly."""

    def __init__(self) -> None:
        self._strategies: dict[tuple[str, str | None, int | None], TaxStrategyProtocol] = {
            ("US", None, 2026): BracketTaxStrategy(
                version="US-FED-2026-v1",
                brackets=(
                    TaxBracket(Decimal("11925"), Decimal("0.10")),
                    TaxBracket(Decimal("48475"), Decimal("0.12")),
                    TaxBracket(Decimal("103350"), Decimal("0.22")),
                    TaxBracket(None, Decimal("0.24")),
                ),
                employer_rate=Decimal("0.0765"),
            ),
            ("US", "CA", 2026): BracketTaxStrategy(
                version="US-CA-2026-v1",
                brackets=(
                    TaxBracket(Decimal("11925"), Decimal("0.11")),
                    TaxBracket(Decimal("48475"), Decimal("0.16")),
                    TaxBracket(Decimal("103350"), Decimal("0.28")),
                    TaxBracket(None, Decimal("0.32")),
                ),
                employer_rate=Decimal("0.0850"),
            ),
            ("GB", None, 2026): BracketTaxStrategy(
                version="GB-PAYE-2026-v1",
                brackets=(
                    TaxBracket(Decimal("12570"), Decimal("0.00")),
                    TaxBracket(Decimal("50270"), Decimal("0.20")),
                    TaxBracket(Decimal("125140"), Decimal("0.40")),
                    TaxBracket(None, Decimal("0.45")),
                ),
                employer_rate=Decimal("0.1380"),
            ),
            ("IN", None, 2026): BracketTaxStrategy(
                version="IN-NEW-2026-v1",
                brackets=(
                    TaxBracket(Decimal("400000"), Decimal("0.00")),
                    TaxBracket(Decimal("800000"), Decimal("0.05")),
                    TaxBracket(Decimal("1200000"), Decimal("0.10")),
                    TaxBracket(Decimal("1600000"), Decimal("0.15")),
                    TaxBracket(None, Decimal("0.20")),
                ),
                employer_rate=Decimal("0.1200"),
            ),
        }
        self._fallback = BracketTaxStrategy(
            version="GENERIC-DEFAULT-v1",
            brackets=(
                TaxBracket(Decimal("15000"), Decimal("0.10")),
                TaxBracket(Decimal("60000"), Decimal("0.20")),
                TaxBracket(None, Decimal("0.25")),
            ),
            employer_rate=Decimal("0.0800"),
        )

    def resolve(
        self, country_code: str, region_code: str | None, tax_year: int
    ) -> TaxStrategyProtocol:
        cc = country_code.strip().upper()
        rc = region_code.strip().upper() if region_code else None
        for key in (
            (cc, rc, tax_year),
            (cc, None, tax_year),
            (cc, rc, None),
            (cc, None, None),
        ):
            if key in self._strategies:
                return self._strategies[key]
        return self._fallback


TAX_REGISTRY = JurisdictionTaxRegistry()


class PayrollService:
    """Salary structures, compensation history, payroll runs, payslips & reversals."""

    def __init__(self, session: AsyncSession, settings: Settings | None = None) -> None:
        self.session = session
        self.settings = settings

    async def create_salary_structure(
        self, data: SalaryStructureCreateRequest, *, actor_id: UUID
    ) -> SalaryStructure:
        struct = SalaryStructure(
            company_id=data.company_id,
            code=data.code.strip().lower(),
            name=data.name.strip(),
            country_code=data.country_code.strip().upper(),
            region_code=data.region_code.strip().upper() if data.region_code else None,
            currency=data.currency.strip().upper(),
            is_active=True,
        )
        self.session.add(struct)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Salary structure code already exists for this company.") from exc

        for comp in data.components:
            self.session.add(
                SalaryComponent(
                    structure_id=struct.id,
                    code=comp.code.strip().upper(),
                    name=comp.name.strip(),
                    component_type=comp.component_type,
                    calculation_mode=comp.calculation_mode,
                    amount_or_percent=comp.amount_or_percent,
                    is_taxable=comp.is_taxable,
                )
            )
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.payroll.structure_created",
            resource_type="hr_salary_structure",
            resource_id=str(struct.id),
            actor_id=actor_id,
            metadata={"code": struct.code, "country": struct.country_code},
        )
        return struct

    async def assign_compensation(
        self, data: EmployeeCompensationCreateRequest, *, actor_id: UUID
    ) -> EmployeeCompensation:
        emp = await self.session.get(Employee, data.employee_id)
        if emp is None:
            raise NotFoundError("Employee not found.")
        if data.structure_id is not None:
            st = await self.session.get(SalaryStructure, data.structure_id)
            if st is None or st.company_id != emp.company_id:
                raise NotFoundError("Salary structure not found in employee company.")

        active = list(
            (
                await self.session.execute(
                    select(EmployeeCompensation).where(
                        EmployeeCompensation.employee_id == emp.id,
                        EmployeeCompensation.status == "active",
                    )
                )
            )
            .scalars()
            .all()
        )
        for prev in active:
            if data.effective_from <= prev.effective_from:
                raise ConflictError("New compensation effective_from must be after prior revision.")
            prev.effective_to = data.effective_from - timedelta(days=1)
            prev.status = "superseded"

        comp = EmployeeCompensation(
            company_id=emp.company_id,
            employee_id=emp.id,
            structure_id=data.structure_id,
            base_salary=data.base_salary,
            currency=data.currency.strip().upper(),
            country_code=data.country_code.strip().upper(),
            region_code=data.region_code.strip().upper() if data.region_code else None,
            effective_from=data.effective_from,
            status="active",
            approved_by=actor_id,
        )
        self.session.add(comp)
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.payroll.compensation_assigned",
            resource_type="hr_employee_compensation",
            resource_id=str(comp.id),
            actor_id=actor_id,
            metadata={
                "employee_id": str(emp.id),
                "effective_from": data.effective_from.isoformat(),
            },
        )
        return comp

    async def create_period(
        self, data: PayrollPeriodCreateRequest, *, actor_id: UUID
    ) -> PayrollPeriod:
        if data.end_date < data.start_date:
            raise AppError("INVALID_PERIOD", "Period end_date must be >= start_date.")
        period = PayrollPeriod(
            company_id=data.company_id,
            period_code=data.period_code.strip().upper(),
            country_code=data.country_code.strip().upper(),
            region_code=data.region_code.strip().upper() if data.region_code else None,
            tax_year=data.tax_year,
            start_date=data.start_date,
            end_date=data.end_date,
            pay_date=data.pay_date,
            status="open",
        )
        self.session.add(period)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Payroll period code already exists for this company.") from exc
        await record_audit_event(
            self.session,
            action="hr.payroll.period_created",
            resource_type="hr_payroll_period",
            resource_id=str(period.id),
            actor_id=actor_id,
            metadata={"period_code": period.period_code},
        )
        return period

    async def preview_run(self, period_id: UUID, *, actor_id: UUID) -> PayrollRun:
        period = await self.session.get(PayrollPeriod, period_id)
        if period is None:
            raise NotFoundError("Payroll period not found.")
        if period.status == "finalized":
            raise ConflictError("Payroll period has already been finalized.")

        existing_runs = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(PayrollRun)
                    .where(PayrollRun.period_id == period.id)
                )
            ).scalar_one()
        )
        strategy = TAX_REGISTRY.resolve(period.country_code, period.region_code, period.tax_year)

        run = PayrollRun(
            company_id=period.company_id,
            period_id=period.id,
            run_number=existing_runs + 1,
            strategy_version="pending",
            status="preview",
        )
        self.session.add(run)
        await self.session.flush()

        # Eligible employees with active compensation covering the period
        comps = list(
            (
                await self.session.execute(
                    select(EmployeeCompensation).where(
                        EmployeeCompensation.company_id == period.company_id,
                        EmployeeCompensation.effective_from <= period.end_date,
                        (
                            EmployeeCompensation.effective_to.is_(None)
                            | (EmployeeCompensation.effective_to >= period.start_date)
                        ),
                        EmployeeCompensation.status.in_(("active", "superseded")),
                    )
                )
            )
            .scalars()
            .all()
        )
        # Keep most recent effective compensation per employee
        latest_comp: dict[UUID, EmployeeCompensation] = {}
        for c in comps:
            prev = latest_comp.get(c.employee_id)
            if prev is None or c.effective_from > prev.effective_from:
                latest_comp[c.employee_id] = c

        period_days = Decimal(str(max(1, (period.end_date - period.start_date).days + 1)))
        total_gross = Decimal("0.00")
        total_ded = Decimal("0.00")
        total_net = Decimal("0.00")

        for emp_id, comp in latest_comp.items():
            emp = await self.session.get(Employee, emp_id)
            if emp is None or emp.employment_status in ("draft", "terminated", "archived"):
                continue

            # Attendance overtime in period
            ot_mins = int(
                (
                    await self.session.execute(
                        select(func.coalesce(func.sum(AttendanceRecord.overtime_minutes), 0)).where(
                            AttendanceRecord.employee_id == emp_id,
                            AttendanceRecord.attendance_date >= period.start_date,
                            AttendanceRecord.attendance_date <= period.end_date,
                        )
                    )
                ).scalar_one()
            )
            ot_hours = (Decimal(str(ot_mins)) / Decimal("60")).quantize(Decimal("0.01"))

            # Approved unpaid leave days
            unpaid_days = (
                await self.session.execute(
                    select(func.coalesce(func.sum(LeaveRequest.days_requested), 0))
                    .join(LeaveType, LeaveType.id == LeaveRequest.leave_type_id)
                    .where(
                        LeaveRequest.employee_id == emp_id,
                        LeaveRequest.status == "approved",
                        LeaveType.is_paid.is_(False),
                        and_(
                            LeaveRequest.start_date <= period.end_date,
                            LeaveRequest.end_date >= period.start_date,
                        ),
                    )
                )
            ).scalar_one()
            unpaid_days_dec = Decimal(str(unpaid_days)).quantize(Decimal("0.01"))

            base = comp.base_salary
            allowances = Decimal("0.00")
            other_deductions = Decimal("0.00")
            extra_employer = Decimal("0.00")
            taxable_allowances = Decimal("0.00")

            if comp.structure_id is not None:
                sc_list = list(
                    (
                        await self.session.execute(
                            select(SalaryComponent).where(
                                SalaryComponent.structure_id == comp.structure_id
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                for sc in sc_list:
                    val = (
                        (base * sc.amount_or_percent / Decimal("100")).quantize(Decimal("0.01"))
                        if sc.calculation_mode == "percent_of_basic"
                        else sc.amount_or_percent.quantize(Decimal("0.01"))
                    )
                    if sc.component_type == "earning":
                        allowances += val
                        if sc.is_taxable:
                            taxable_allowances += val
                    elif sc.component_type == "deduction":
                        other_deductions += val
                    else:
                        extra_employer += val

            daily_rate = (base / Decimal("30")).quantize(Decimal("0.01"))
            hourly_rate = (base / Decimal("160")).quantize(Decimal("0.01"))
            overtime_pay = (ot_hours * hourly_rate * Decimal("1.5")).quantize(Decimal("0.01"))
            unpaid_deduction = (unpaid_days_dec * daily_rate).quantize(Decimal("0.01"))

            gross_pay = max(Decimal("0.00"), base + allowances + overtime_pay - unpaid_deduction)
            taxable_income = max(
                Decimal("0.00"), base + taxable_allowances + overtime_pay - unpaid_deduction
            )

            emp_strategy = TAX_REGISTRY.resolve(
                comp.country_code, comp.region_code, period.tax_year
            )
            tax_res = emp_strategy.calculate(period_taxable_income=taxable_income)
            run.strategy_version = tax_res.strategy_version

            item_deductions = tax_res.employee_tax + other_deductions
            net_pay = max(Decimal("0.00"), gross_pay - item_deductions)

            item = PayrollRunItem(
                payroll_run_id=run.id,
                employee_id=emp_id,
                worked_days=max(Decimal("0.00"), period_days - unpaid_days_dec),
                unpaid_leave_days=unpaid_days_dec,
                overtime_hours=ot_hours,
                gross_pay=gross_pay,
                taxable_income=taxable_income,
                employee_tax=tax_res.employee_tax,
                other_deductions=other_deductions,
                employer_contributions=tax_res.employer_contributions + extra_employer,
                net_pay=net_pay,
                currency=comp.currency,
                breakdown_json={
                    "base_salary": str(base),
                    "allowances": str(allowances),
                    "overtime_pay": str(overtime_pay),
                    "unpaid_deduction": str(unpaid_deduction),
                    "tax_breakdown": tax_res.breakdown,
                },
            )
            self.session.add(item)
            total_gross += gross_pay
            total_ded += item_deductions
            total_net += net_pay

        if run.strategy_version == "pending":
            run.strategy_version = getattr(strategy, "version", "v1")
        run.total_gross = total_gross
        run.total_deductions = total_ded
        run.total_net = total_net
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.payroll.run_previewed",
            resource_type="hr_payroll_run",
            resource_id=str(run.id),
            actor_id=actor_id,
            metadata={"period_id": str(period.id), "total_net": str(total_net)},
        )
        return run

    async def approve_run(self, run_id: UUID, *, actor_id: UUID) -> PayrollRun:
        run = await self.session.get(PayrollRun, run_id)
        if run is None:
            raise NotFoundError("Payroll run not found.")
        if run.status != "preview":
            raise ConflictError("Only preview payroll runs can be approved.")
        run.status = "approved"
        run.approved_by = actor_id
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.payroll.run_approved",
            resource_type="hr_payroll_run",
            resource_id=str(run.id),
            actor_id=actor_id,
            metadata={"total_net": str(run.total_net)},
        )
        return run

    async def finalize_run(self, run_id: UUID, *, actor_id: UUID) -> PayrollRun:
        run = await self.session.get(PayrollRun, run_id)
        if run is None:
            raise NotFoundError("Payroll run not found.")
        if run.status != "approved":
            raise ConflictError("Only approved payroll runs can be finalized.")

        now = datetime.now(UTC)
        run.status = "finalized"
        run.finalized_by = actor_id
        run.finalized_at = now

        period = await self.session.get(PayrollPeriod, run.period_id)
        if period is not None:
            period.status = "finalized"

        items = list(
            (
                await self.session.execute(
                    select(PayrollRunItem).where(PayrollRunItem.payroll_run_id == run.id)
                )
            )
            .scalars()
            .all()
        )
        for item in items:
            storage_key = build_erp_storage_key(
                company_id=run.company_id,
                module="payslips",
                entity_id=item.id,
                filename=f"{run.id}_v1.pdf",
            )
            self.session.add(
                Payslip(
                    company_id=run.company_id,
                    payroll_run_item_id=item.id,
                    employee_id=item.employee_id,
                    version_number=1,
                    storage_key=storage_key,
                    summary_json={
                        "gross_pay": str(item.gross_pay),
                        "employee_tax": str(item.employee_tax),
                        "other_deductions": str(item.other_deductions),
                        "net_pay": str(item.net_pay),
                        "currency": item.currency,
                        "breakdown": item.breakdown_json,
                    },
                )
            )
            self.session.add(
                PayrollPayment(
                    payroll_run_id=run.id,
                    employee_id=item.employee_id,
                    payment_reference=f"PAY-{str(run.id)[:8].upper()}-{str(item.employee_id)[:6].upper()}",
                    amount=item.net_pay,
                    currency=item.currency,
                    status="paid",
                    paid_at=now,
                )
            )
            if self.settings is not None:
                emp = await self.session.get(Employee, item.employee_id)
                if emp is not None and emp.work_email:
                    await enqueue_notification_outbox(
                        self.session,
                        settings=self.settings,
                        channel="email",
                        event_name="hr.payroll.payslip_issued",
                        template_code="email_verification",
                        recipient=emp.work_email,
                        variables={
                            "full_name": emp.display_name,
                            "action": (
                                f"Payslip issued for {period.period_code if period else run.id}"
                            ),
                        },
                        idempotency_key=f"hr-payslip-{run.id}-{emp.id}",
                    )

        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.payroll.run_finalized",
            resource_type="hr_payroll_run",
            resource_id=str(run.id),
            actor_id=actor_id,
            metadata={"items_count": len(items), "total_net": str(run.total_net)},
        )
        return run

    async def reverse_run(self, run_id: UUID, *, actor_id: UUID) -> PayrollRun:
        """Create an immutable offsetting adjustment run rather than mutating finalized history."""
        orig = await self.session.get(PayrollRun, run_id)
        if orig is None:
            raise NotFoundError("Payroll run not found.")
        if orig.status != "finalized":
            raise ConflictError("Only finalized payroll runs can be reversed.")

        rev = PayrollRun(
            company_id=orig.company_id,
            period_id=orig.period_id,
            run_number=orig.run_number + 1,
            strategy_version=orig.strategy_version,
            status="reversed_adjustment",
            reversal_of_run_id=orig.id,
            total_gross=-orig.total_gross,
            total_deductions=-orig.total_deductions,
            total_net=-orig.total_net,
            approved_by=actor_id,
            finalized_by=actor_id,
            finalized_at=datetime.now(UTC),
        )
        self.session.add(rev)
        await self.session.flush()

        items = list(
            (
                await self.session.execute(
                    select(PayrollRunItem).where(PayrollRunItem.payroll_run_id == orig.id)
                )
            )
            .scalars()
            .all()
        )
        for item in items:
            self.session.add(
                PayrollRunItem(
                    payroll_run_id=rev.id,
                    employee_id=item.employee_id,
                    worked_days=-item.worked_days,
                    unpaid_leave_days=-item.unpaid_leave_days,
                    overtime_hours=-item.overtime_hours,
                    gross_pay=-item.gross_pay,
                    taxable_income=-item.taxable_income,
                    employee_tax=-item.employee_tax,
                    other_deductions=-item.other_deductions,
                    employer_contributions=-item.employer_contributions,
                    net_pay=-item.net_pay,
                    currency=item.currency,
                    breakdown_json={"reversal_of": str(item.id)},
                )
            )
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.payroll.run_reversed",
            resource_type="hr_payroll_run",
            resource_id=str(rev.id),
            actor_id=actor_id,
            metadata={"reversal_of_run_id": str(orig.id)},
        )
        return rev


class BenefitExpenseService:
    """Employee benefits enrollment w/ eligibility validation & expense claims."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_benefit_plan(
        self, data: BenefitPlanCreateRequest, *, actor_id: UUID
    ) -> BenefitPlan:
        plan = BenefitPlan(
            company_id=data.company_id,
            code=data.code.strip().lower(),
            name=data.name.strip(),
            category=data.category.strip().lower(),
            employer_contribution=data.employer_contribution,
            employee_contribution=data.employee_contribution,
            eligibility_rules=dict(data.eligibility_rules),
            is_active=True,
        )
        self.session.add(plan)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Benefit plan code already exists for this company.") from exc
        await record_audit_event(
            self.session,
            action="hr.benefits.plan_created",
            resource_type="hr_benefit_plan",
            resource_id=str(plan.id),
            actor_id=actor_id,
            metadata={"code": plan.code},
        )
        return plan

    async def enroll_benefit(
        self, data: BenefitEnrollRequest, *, actor_id: UUID
    ) -> EmployeeBenefit:
        emp = await self.session.get(Employee, data.employee_id)
        if emp is None:
            raise NotFoundError("Employee not found.")
        plan = await self.session.get(BenefitPlan, data.plan_id)
        if plan is None or plan.company_id != emp.company_id or not plan.is_active:
            raise NotFoundError("Active benefit plan not found for employee company.")

        rules = plan.eligibility_rules or {}
        allowed_types = rules.get("allowed_employment_types")
        if allowed_types and emp.employment_type not in allowed_types:
            raise ConflictError(
                f"Employment type '{emp.employment_type}' is not eligible for plan '{plan.code}'."
            )
        allowed_cats = rules.get("allowed_categories")
        if allowed_cats and emp.employee_category not in allowed_cats:
            raise ConflictError("Employee category is not eligible for this benefit plan.")

        enrollment = EmployeeBenefit(
            company_id=emp.company_id,
            employee_id=emp.id,
            plan_id=plan.id,
            enrolled_at=data.enrolled_at,
            status="active",
        )
        self.session.add(enrollment)
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.benefits.enrolled",
            resource_type="hr_employee_benefit",
            resource_id=str(enrollment.id),
            actor_id=actor_id,
            metadata={"plan_code": plan.code, "employee_id": str(emp.id)},
        )
        return enrollment

    async def create_expense_claim(
        self, data: ExpenseClaimCreateRequest, *, actor_id: UUID
    ) -> ExpenseClaim:
        emp = await self.session.get(Employee, data.employee_id)
        if emp is None:
            raise NotFoundError("Employee not found.")

        year = date.today().year
        count = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(ExpenseClaim)
                    .where(ExpenseClaim.company_id == emp.company_id)
                )
            ).scalar_one()
        )
        claim_number = f"EXP-{year}-{count + 1:05d}"
        total_amt = sum((i.amount for i in data.items), Decimal("0.00"))

        claim = ExpenseClaim(
            company_id=emp.company_id,
            employee_id=emp.id,
            claim_number=claim_number,
            total_amount=total_amt,
            currency=data.currency.strip().upper(),
            status="submitted",
        )
        self.session.add(claim)
        await self.session.flush()

        for item in data.items:
            self.session.add(
                ExpenseClaimItem(
                    claim_id=claim.id,
                    category=item.category.strip(),
                    expense_date=item.expense_date,
                    amount=item.amount,
                    description=item.description.strip(),
                    receipt_storage_key=item.receipt_storage_key,
                )
            )
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.expenses.claim_submitted",
            resource_type="hr_expense_claim",
            resource_id=str(claim.id),
            actor_id=actor_id,
            metadata={"claim_number": claim_number, "total": str(total_amt)},
        )
        return claim

    async def decide_expense_claim(
        self, claim_id: UUID, data: ExpenseClaimDecisionRequest, *, actor_id: UUID
    ) -> ExpenseClaim:
        claim = await self.session.get(ExpenseClaim, claim_id)
        if claim is None:
            raise NotFoundError("Expense claim not found.")
        emp = await self.session.get(Employee, claim.employee_id)
        if emp is not None and emp.user_id == actor_id:
            raise AppError("SELF_APPROVAL_BLOCKED", "Employees cannot approve their own expenses.")

        if data.decision in ("approved", "rejected"):
            if claim.status != "submitted":
                raise ConflictError("Only submitted claims can be approved or rejected.")
            claim.status = data.decision
            claim.approved_by = actor_id if data.decision == "approved" else None
            claim.rejection_reason = data.rejection_reason if data.decision == "rejected" else None
        else:
            if claim.status != "approved":
                raise ConflictError("Only approved expense claims can be reimbursed.")
            claim.status = "reimbursed"
            claim.payment_reference = data.payment_reference or f"REIMB-{str(claim.id)[:8].upper()}"
            claim.reimbursed_at = datetime.now(UTC)

        await self.session.flush()
        return claim


class HRAnalyticsService:
    """Workforce headcount, attrition, recruitment, attendance, leave & payroll analytics."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_overview(self, company_id: UUID | None = None) -> dict[str, Any]:
        emp_filter = [Employee.company_id == company_id] if company_id else []
        total_employees = int(
            (
                await self.session.execute(
                    select(func.count()).select_from(Employee).where(*emp_filter)
                )
            ).scalar_one()
        )
        active_employees = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(Employee)
                    .where(
                        *emp_filter,
                        Employee.employment_status.in_(("active", "confirmed", "probation")),
                    )
                )
            ).scalar_one()
        )
        exited = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(Employee)
                    .where(
                        *emp_filter,
                        Employee.employment_status.in_(
                            ("terminated", "retired", "contract_expired", "archived")
                        ),
                    )
                )
            ).scalar_one()
        )
        attrition_rate = (
            round((exited / total_employees) * 100.0, 2) if total_employees > 0 else 0.0
        )

        # Headcount by employment_type
        type_rows = (
            await self.session.execute(
                select(Employee.employment_type, func.count())
                .where(*emp_filter)
                .group_by(Employee.employment_type)
            )
        ).all()
        by_type = {str(k): int(v) for k, v in type_rows}

        # Recruitment funnel
        app_filter = [CandidateApplication.company_id == company_id] if company_id else []
        app_rows = (
            await self.session.execute(
                select(CandidateApplication.status, func.count())
                .where(*app_filter)
                .group_by(CandidateApplication.status)
            )
        ).all()
        recruitment_funnel = {str(k): int(v) for k, v in app_rows}

        # Average time-to-hire in days
        hired_apps = (
            await self.session.execute(
                select(CandidateApplication.applied_at, CandidateApplication.hired_at).where(
                    *app_filter,
                    CandidateApplication.status == "hired",
                    CandidateApplication.hired_at.is_not(None),
                )
            )
        ).all()
        avg_tth_days = (
            round(
                sum((h - a).total_seconds() / 86400.0 for a, h in hired_apps if h is not None)
                / len(hired_apps),
                2,
            )
            if hired_apps
            else 0.0
        )

        # Attendance & Leave
        att_filter = [AttendanceRecord.company_id == company_id] if company_id else []
        total_ot_mins = int(
            (
                await self.session.execute(
                    select(func.coalesce(func.sum(AttendanceRecord.overtime_minutes), 0)).where(
                        *att_filter
                    )
                )
            ).scalar_one()
        )
        leave_filter = [LeaveRequest.company_id == company_id] if company_id else []
        approved_leave_days = float(
            (
                await self.session.execute(
                    select(func.coalesce(func.sum(LeaveRequest.days_requested), 0)).where(
                        *leave_filter, LeaveRequest.status == "approved"
                    )
                )
            ).scalar_one()
        )

        # Training & Performance & Expiring contracts/certs
        cutoff = date.today() + timedelta(days=30)
        exp_contracts = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(EmploymentContract)
                    .where(
                        *([EmploymentContract.company_id == company_id] if company_id else []),
                        EmploymentContract.end_date.is_not(None),
                        EmploymentContract.end_date <= cutoff,
                    )
                )
            ).scalar_one()
        )
        exp_certs = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(EmployeeCertification)
                    .where(
                        *([EmployeeCertification.company_id == company_id] if company_id else []),
                        EmployeeCertification.expiry_date.is_not(None),
                        EmployeeCertification.expiry_date <= cutoff,
                    )
                )
            ).scalar_one()
        )
        completed_onboard = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(OnboardingInstance)
                    .where(
                        *([OnboardingInstance.company_id == company_id] if company_id else []),
                        OnboardingInstance.status == "completed",
                    )
                )
            ).scalar_one()
        )
        completed_offboard = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(OffboardingInstance)
                    .where(
                        *([OffboardingInstance.company_id == company_id] if company_id else []),
                        OffboardingInstance.status == "completed",
                    )
                )
            ).scalar_one()
        )
        completed_training = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(TrainingEnrollment)
                    .where(
                        *([TrainingEnrollment.company_id == company_id] if company_id else []),
                        TrainingEnrollment.status == "completed",
                    )
                )
            ).scalar_one()
        )
        avg_perf: Decimal | None = (
            await self.session.execute(
                select(func.avg(PerformanceReview.final_rating)).where(
                    *([PerformanceReview.company_id == company_id] if company_id else []),
                    PerformanceReview.final_rating.is_not(None),
                )
            )
        ).scalar_one()

        return {
            "total_employees": total_employees,
            "active_employees": active_employees,
            "exited_employees": exited,
            "attrition_rate_percent": attrition_rate,
            "headcount_by_employment_type": by_type,
            "recruitment_funnel": recruitment_funnel,
            "average_time_to_hire_days": avg_tth_days,
            "total_overtime_hours": round(total_ot_mins / 60.0, 2),
            "approved_leave_days": approved_leave_days,
            "expiring_contracts_30d": exp_contracts,
            "expiring_certifications_30d": exp_certs,
            "completed_onboarding_count": completed_onboard,
            "completed_offboarding_count": completed_offboard,
            "completed_training_count": completed_training,
            "average_performance_rating": round(float(avg_perf), 2)
            if avg_perf is not None
            else None,
        }

    async def get_payroll_summary(self, company_id: UUID | None = None) -> dict[str, Any]:
        run_filter = [PayrollRun.company_id == company_id] if company_id else []
        rows = (
            (
                await self.session.execute(
                    select(PayrollRun).where(*run_filter, PayrollRun.status == "finalized")
                )
            )
            .scalars()
            .all()
        )
        return {
            "finalized_runs_count": len(rows),
            "total_gross": str(sum((r.total_gross for r in rows), Decimal("0.00"))),
            "total_deductions": str(sum((r.total_deductions for r in rows), Decimal("0.00"))),
            "total_net": str(sum((r.total_net for r in rows), Decimal("0.00"))),
        }
