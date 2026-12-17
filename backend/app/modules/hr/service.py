"""Module 3 HR Core Service: Profiles, Lifecycle, Assignments, Contracts, Documents & Approvals."""

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Select, asc, desc, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import AppError, ConflictError, ForbiddenError, NotFoundError
from app.infrastructure.storage import (
    PresignedDownload,
    PresignedUpload,
    S3PresignedStorageClient,
    build_erp_storage_key,
)
from app.modules.audit.service import record_audit_event
from app.modules.hr.models import (
    Employee,
    EmployeeAssignment,
    EmployeeDocument,
    EmployeeEmergencyContact,
    EmployeeHistory,
    EmployeeReportingRelationship,
    EmploymentContract,
    EmploymentContractVersion,
    HRAnnouncement,
    HRApprovalRequest,
    HRApprovalStep,
)
from app.modules.hr.schemas import (
    EmergencyContactCreateRequest,
    EmergencyContactUpdateRequest,
    EmployeeAssignmentCreateRequest,
    EmployeeCreateRequest,
    EmployeeDocumentCreateRequest,
    EmployeeDocumentVerifyRequest,
    EmployeeLifecycleRequest,
    EmployeeReportingSummaryResponse,
    EmployeeTerminateRequest,
    EmployeeTransferPromoteRequest,
    EmployeeUpdateRequest,
    EmploymentContractAmendRequest,
    EmploymentContractCreateRequest,
    HRAnnouncementCreateRequest,
    HRApprovalCreateRequest,
    HRApprovalDecisionRequest,
    ReportingRelationshipResponse,
    ReportingUpdateRequest,
)
from app.modules.identity.models import User, UserSession
from app.modules.organization.models import (
    Branch,
    Company,
    Department,
    Designation,
    Team,
    TeamMembership,
)

ALLOWED_STATUS_TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"pending_onboarding", "probation", "active", "terminated", "archived"}),
    "pending_onboarding": frozenset({"probation", "active", "terminated", "archived"}),
    "probation": frozenset(
        {"confirmed", "active", "suspended", "notice_period", "terminated", "retired"}
    ),
    "confirmed": frozenset(
        {
            "active",
            "on_leave",
            "suspended",
            "notice_period",
            "terminated",
            "retired",
            "contract_expired",
        }
    ),
    "active": frozenset(
        {
            "probation",
            "confirmed",
            "on_leave",
            "suspended",
            "notice_period",
            "terminated",
            "retired",
            "contract_expired",
        }
    ),
    "on_leave": frozenset(
        {"active", "confirmed", "suspended", "notice_period", "terminated", "retired"}
    ),
    "suspended": frozenset({"active", "probation", "confirmed", "notice_period", "terminated"}),
    "notice_period": frozenset({"active", "confirmed", "terminated", "retired"}),
    "terminated": frozenset({"archived"}),
    "retired": frozenset({"archived"}),
    "contract_expired": frozenset({"archived"}),
    "archived": frozenset(),
}

_SENSITIVE_AUDIT_FIELDS = {
    "personal_contact_metadata",
    "address_metadata",
    "identification_metadata",
    "date_of_birth",
    "gender",
}


def _apply_sort[T](
    stmt: Select[T], sort: str | None, allowed: dict[str, Any], default_col: Any
) -> Select[T]:
    if not sort:
        return stmt.order_by(desc(default_col))
    clauses = []
    for raw in sort.split(","):
        token = raw.strip()
        if not token:
            continue
        descending = token.startswith("-")
        field = token[1:] if descending else token
        col = allowed.get(field)
        if col is None:
            raise AppError("INVALID_SORT_FIELD", f"Unsupported sort field '{field}'.")
        clauses.append(desc(col) if descending else asc(col))
    return stmt.order_by(*clauses) if clauses else stmt.order_by(desc(default_col))


class HRService:
    """Internal ERP Human Resources & Employee Management service."""

    def __init__(self, session: AsyncSession, settings: Settings | None = None) -> None:
        self.session = session
        self.settings = settings

    # ------------------------------------------------------------------
    # Employees & Lifecycle
    # ------------------------------------------------------------------

    async def _generate_employee_number(self, company_id: UUID) -> str:
        year = datetime.now(UTC).year
        count = int(
            (
                await self.session.execute(
                    select(func.count(Employee.id)).where(Employee.company_id == company_id)
                )
            ).scalar_one()
        )
        return f"EMP-{year}-{count + 1:04d}-{uuid4().hex[:4].upper()}"

    async def create_employee(self, data: EmployeeCreateRequest, *, actor_id: UUID) -> Employee:
        company = await self._require_active_company(data.company_id)
        if data.branch_id is not None:
            await self._require_active_branch(data.company_id, data.branch_id)
        if data.user_id is not None:
            await self._validate_linkable_user(data.user_id)

        first = data.first_name.strip()
        last = data.last_name.strip()
        display = data.display_name.strip() if data.display_name else f"{first} {last}"
        emp_number = (
            data.employee_number.strip().upper()
            if data.employee_number
            else await self._generate_employee_number(company.id)
        )

        employee = Employee(
            tenant_id=data.tenant_id,
            company_id=company.id,
            branch_id=data.branch_id,
            employee_number=emp_number,
            user_id=data.user_id,
            first_name=first,
            middle_name=data.middle_name.strip() if data.middle_name else None,
            last_name=last,
            preferred_name=data.preferred_name.strip() if data.preferred_name else None,
            display_name=display,
            work_email=data.work_email.strip().lower() if data.work_email else None,
            work_phone=data.work_phone.strip() if data.work_phone else None,
            work_location=data.work_location.strip() if data.work_location else None,
            employee_category=data.employee_category.strip().lower(),
            address_metadata=data.address_metadata,
            identification_metadata=data.identification_metadata,
            personal_contact_metadata=data.personal_contact_metadata,
            date_of_birth=data.date_of_birth,
            gender=data.gender.strip() if data.gender else None,
            employment_status=data.employment_status,
            employment_type=data.employment_type,
            joining_date=data.joining_date,
            probation_end_date=data.probation_end_date,
            confirmation_date=data.confirmation_date,
            notice_period_days=data.notice_period_days,
            version=1,
            created_by=actor_id,
        )
        try:
            async with self.session.begin_nested():
                self.session.add(employee)
                await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError(
                "Employee number already exists in this company or user is already linked."
            ) from exc

        await self.session.refresh(employee)
        await self._append_history(
            employee=employee,
            event_type="profile_created",
            effective_date=employee.joining_date or date.today(),
            previous_values={},
            new_values={
                "employee_number": employee.employee_number,
                "employment_status": employee.employment_status,
                "employment_type": employee.employment_type,
            },
            reason="Initial employee record created",
            actor_id=actor_id,
        )
        await record_audit_event(
            self.session,
            action="hr.employee.created",
            resource_type="employee",
            resource_id=str(employee.id),
            actor_id=actor_id,
            metadata={
                "company_id": str(employee.company_id),
                "employee_number": employee.employee_number,
                "employment_status": employee.employment_status,
            },
        )
        return employee

    async def list_employees(
        self,
        *,
        page: int = 1,
        page_size: int = 25,
        company_id: UUID | None = None,
        branch_id: UUID | None = None,
        employment_status: str | None = None,
        employment_type: str | None = None,
        q: str | None = None,
        sort: str | None = None,
    ) -> tuple[list[Employee], int]:
        base = select(Employee)
        if company_id is not None:
            base = base.where(Employee.company_id == company_id)
        if branch_id is not None:
            base = base.where(Employee.branch_id == branch_id)
        if employment_status:
            base = base.where(Employee.employment_status == employment_status)
        if employment_type:
            base = base.where(Employee.employment_type == employment_type)
        if q:
            pattern = f"%{q.strip()}%"
            base = base.where(
                Employee.display_name.ilike(pattern)
                | Employee.employee_number.ilike(pattern)
                | Employee.work_email.ilike(pattern)
            )
        total = int(
            (
                await self.session.execute(select(func.count()).select_from(base.subquery()))
            ).scalar_one()
        )
        stmt = _apply_sort(
            base,
            sort,
            {
                "employee_number": Employee.employee_number,
                "display_name": Employee.display_name,
                "employment_status": Employee.employment_status,
                "joining_date": Employee.joining_date,
                "created_at": Employee.created_at,
            },
            Employee.created_at,
        )
        items = list(
            (await self.session.execute(stmt.offset((page - 1) * page_size).limit(page_size)))
            .scalars()
            .all()
        )
        return items, total

    async def get_employee(self, employee_id: UUID) -> Employee:
        employee = await self.session.get(Employee, employee_id)
        if employee is None:
            raise NotFoundError("Employee not found.")
        return employee

    async def get_employee_by_user(self, user_id: UUID) -> Employee:
        employee = (
            await self.session.execute(select(Employee).where(Employee.user_id == user_id))
        ).scalar_one_or_none()
        if employee is None:
            raise NotFoundError("No active employee profile is linked to your account.")
        return employee

    async def update_employee(
        self, employee_id: UUID, data: EmployeeUpdateRequest, *, actor_id: UUID
    ) -> Employee:
        employee = await self.get_employee(employee_id)
        if employee.employment_status in ("terminated", "archived"):
            raise ConflictError("Terminated or archived employee records cannot be modified.")
        self._check_version(employee.version, data.expected_version)

        prev_status = employee.employment_status
        prev_type = employee.employment_type

        if (
            data.employment_status is not None
            and data.employment_status != employee.employment_status
        ):
            self._validate_transition(employee.employment_status, data.employment_status)
            employee.employment_status = data.employment_status

        if data.branch_id is not None:
            await self._require_active_branch(employee.company_id, data.branch_id)

        if data.clear_user_id:
            employee.user_id = None
        elif data.user_id is not None and data.user_id != employee.user_id:
            await self._validate_linkable_user(data.user_id)
            employee.user_id = data.user_id

        updates = data.model_dump(
            exclude_unset=True,
            exclude={"expected_version", "clear_user_id", "user_id", "employment_status"},
        )
        for field, value in updates.items():
            if isinstance(value, str):
                value = value.strip()
                if field == "work_email":
                    value = value.lower()
            setattr(employee, field, value)

        employee.version += 1
        try:
            async with self.session.begin_nested():
                await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Employee update violates uniqueness constraints.") from exc

        await self.session.refresh(employee)

        if employee.employment_status != prev_status or employee.employment_type != prev_type:
            await self._append_history(
                employee=employee,
                event_type="status_changed"
                if employee.employment_status != prev_status
                else "profile_updated",
                effective_date=date.today(),
                previous_values={
                    "employment_status": prev_status,
                    "employment_type": prev_type,
                },
                new_values={
                    "employment_status": employee.employment_status,
                    "employment_type": employee.employment_type,
                },
                reason="Profile update",
                actor_id=actor_id,
            )

        safe_fields = sorted(k for k in updates if k not in _SENSITIVE_AUDIT_FIELDS)
        await record_audit_event(
            self.session,
            action="hr.employee.updated",
            resource_type="employee",
            resource_id=str(employee.id),
            actor_id=actor_id,
            metadata={
                "company_id": str(employee.company_id),
                "updated_fields": safe_fields,
                "version": employee.version,
            },
        )
        return employee

    async def transition_status(
        self,
        employee_id: UUID,
        *,
        target_status: str,
        payload: EmployeeLifecycleRequest,
        actor_id: UUID,
    ) -> Employee:
        employee = await self.get_employee(employee_id)
        self._validate_transition(employee.employment_status, target_status)
        prev_status = employee.employment_status
        eff_date = payload.effective_date or date.today()
        employee.employment_status = target_status
        if target_status == "confirmed" and employee.confirmation_date is None:
            employee.confirmation_date = eff_date
        if target_status in ("retired", "contract_expired"):
            employee.employment_end_date = eff_date
        if target_status == "archived":
            employee.archived_at = datetime.now(UTC)
        employee.version += 1
        await self.session.flush()
        await self.session.refresh(employee)

        await self._append_history(
            employee=employee,
            event_type=f"employee_{target_status}",
            effective_date=eff_date,
            previous_values={"employment_status": prev_status},
            new_values={"employment_status": target_status},
            reason=payload.reason,
            actor_id=actor_id,
        )
        await record_audit_event(
            self.session,
            action=f"hr.employee.{target_status}",
            resource_type="employee",
            resource_id=str(employee.id),
            actor_id=actor_id,
            metadata={
                "company_id": str(employee.company_id),
                "previous_status": prev_status,
                "new_status": target_status,
            },
        )
        return employee

    async def rehire_employee(
        self, employee_id: UUID, payload: EmployeeLifecycleRequest, *, actor_id: UUID
    ) -> Employee:
        """Rehire a previously exited/archived employee with immutable audit history."""
        employee = await self.get_employee(employee_id)
        if employee.employment_status not in (
            "terminated",
            "retired",
            "contract_expired",
            "archived",
        ):
            raise ConflictError(f"Cannot rehire employee in '{employee.employment_status}' status.")
        prev_status = employee.employment_status
        rehire_date = payload.effective_date or date.today()
        employee.employment_status = "active"
        employee.joining_date = rehire_date
        employee.termination_date = None
        employee.employment_end_date = None
        employee.last_working_date = None
        employee.termination_reason = None
        employee.archived_at = None
        employee.version += 1
        await self.session.flush()
        await self.session.refresh(employee)

        await self._append_history(
            employee=employee,
            event_type="employee_rehired",
            effective_date=rehire_date,
            previous_values={"employment_status": prev_status},
            new_values={"employment_status": "active", "rehire_date": rehire_date.isoformat()},
            reason=payload.reason or "Rehired",
            actor_id=actor_id,
        )
        await record_audit_event(
            self.session,
            action="hr.employee.rehired",
            resource_type="employee",
            resource_id=str(employee.id),
            actor_id=actor_id,
            metadata={"company_id": str(employee.company_id), "previous_status": prev_status},
        )
        return employee

    async def transfer_or_promote(
        self,
        employee_id: UUID,
        data: EmployeeTransferPromoteRequest,
        *,
        actor_id: UUID,
    ) -> EmployeeAssignment:
        """Execute an atomic transfer, promotion, or demotion via a new primary assignment."""
        employee = await self.get_employee(employee_id)
        if employee.employment_status in ("terminated", "retired", "archived"):
            raise ConflictError("Cannot transfer/promote an inactive/terminated employee.")

        if data.new_branch_id is not None:
            await self._require_active_branch(employee.company_id, data.new_branch_id)
            employee.branch_id = data.new_branch_id

        assignment = await self.create_assignment(
            employee.id,
            EmployeeAssignmentCreateRequest(
                branch_id=data.new_branch_id or employee.branch_id,
                assignment_type="primary",
                job_title=data.new_job_title,
                department_id=data.new_department_id,
                team_id=data.new_team_id,
                designation_id=data.new_designation_id,
                reporting_manager_id=data.new_reporting_manager_id,
                employment_type=employee.employment_type,
                employment_status=employee.employment_status,
                effective_start_date=data.effective_date,
                change_reason=f"[{data.action_type.upper()}] {data.reason}",
            ),
            actor_id=actor_id,
        )
        await self._append_history(
            employee=employee,
            event_type=f"employee_{data.action_type}",
            effective_date=data.effective_date,
            previous_values={},
            new_values={
                "assignment_id": str(assignment.id),
                "job_title": assignment.job_title,
                "branch_id": str(assignment.branch_id) if assignment.branch_id else None,
            },
            reason=data.reason,
            actor_id=actor_id,
        )
        return assignment

    async def terminate_employee(
        self,
        employee_id: UUID,
        payload: EmployeeTerminateRequest,
        *,
        actor_id: UUID,
    ) -> Employee:
        employee = await self.get_employee(employee_id)
        self._validate_transition(employee.employment_status, "terminated")

        term_date = payload.termination_date or date.today()
        prev_status = employee.employment_status
        employee.employment_status = "terminated"
        employee.termination_date = term_date
        employee.employment_end_date = term_date
        employee.last_working_date = payload.last_working_date or term_date
        employee.termination_reason = payload.reason.strip()
        employee.version += 1

        # Close active assignments, reporting relationships & memberships while preserving history
        await self.session.execute(
            update(EmployeeAssignment)
            .where(
                EmployeeAssignment.employee_id == employee.id,
                EmployeeAssignment.is_current.is_(True),
            )
            .values(is_current=False, effective_end_date=term_date)
        )
        await self.session.execute(
            update(EmployeeReportingRelationship)
            .where(
                EmployeeReportingRelationship.employee_id == employee.id,
                EmployeeReportingRelationship.is_current.is_(True),
            )
            .values(is_current=False, effective_end_date=term_date)
        )
        await self.session.execute(
            update(TeamMembership)
            .where(TeamMembership.employee_id == employee.id, TeamMembership.is_active.is_(True))
            .values(
                is_active=False,
                effective_end_date=term_date,
                removed_by=actor_id,
                removal_reason="employee_terminated",
            )
        )

        # Explicit, auditable access revocation policy: NEVER delete core.users!
        access_revoked = False
        if payload.revoke_user_access and employee.user_id is not None:
            linked_user = await self.session.get(User, employee.user_id)
            if linked_user is not None and linked_user.deleted_at is None:
                now = datetime.now(UTC)
                linked_user.is_active = False
                linked_user.status = "suspended"
                await self.session.execute(
                    update(UserSession)
                    .where(
                        UserSession.user_id == linked_user.id,
                        UserSession.revoked_at.is_(None),
                    )
                    .values(revoked_at=now, revocation_reason="employee_terminated")
                )
                access_revoked = True
                await record_audit_event(
                    self.session,
                    action="hr.employee.user_access_revoked",
                    resource_type="user",
                    resource_id=str(linked_user.id),
                    actor_id=actor_id,
                    metadata={"employee_id": str(employee.id), "reason": "employee_terminated"},
                )

        await self.session.flush()
        await self.session.refresh(employee)

        await self._append_history(
            employee=employee,
            event_type="employee_terminated",
            effective_date=term_date,
            previous_values={"employment_status": prev_status},
            new_values={
                "employment_status": "terminated",
                "termination_date": term_date.isoformat(),
                "user_access_revoked": access_revoked,
            },
            reason=payload.reason.strip(),
            actor_id=actor_id,
        )
        await record_audit_event(
            self.session,
            action="hr.employee.terminated",
            resource_type="employee",
            resource_id=str(employee.id),
            actor_id=actor_id,
            metadata={
                "company_id": str(employee.company_id),
                "previous_status": prev_status,
                "user_access_revoked": access_revoked,
            },
        )
        return employee

    # ------------------------------------------------------------------
    # Effective-Dated Assignments & Team Membership Sync
    # ------------------------------------------------------------------

    async def list_assignments(
        self, employee_id: UUID, *, page: int = 1, page_size: int = 25
    ) -> tuple[list[EmployeeAssignment], int]:
        await self.get_employee(employee_id)
        base = select(EmployeeAssignment).where(EmployeeAssignment.employee_id == employee_id)
        total = int(
            (
                await self.session.execute(select(func.count()).select_from(base.subquery()))
            ).scalar_one()
        )
        stmt = (
            base.order_by(
                desc(EmployeeAssignment.effective_start_date), desc(EmployeeAssignment.created_at)
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list((await self.session.execute(stmt)).scalars().all())
        return items, total

    async def create_assignment(
        self,
        employee_id: UUID,
        data: EmployeeAssignmentCreateRequest,
        *,
        actor_id: UUID,
    ) -> EmployeeAssignment:
        employee = await self.get_employee(employee_id)
        if employee.employment_status in ("terminated", "archived"):
            raise ConflictError("Cannot create assignments for a terminated or archived employee.")
        if data.effective_end_date and data.effective_end_date < data.effective_start_date:
            raise AppError(
                "INVALID_DATE_RANGE",
                "effective_end_date cannot be earlier than effective_start_date.",
            )

        await self._validate_org_references(
            company_id=employee.company_id,
            branch_id=data.branch_id,
            department_id=data.department_id,
            team_id=data.team_id,
            designation_id=data.designation_id,
        )
        if data.reporting_manager_id is not None:
            await self._validate_reporting_manager(
                employee=employee, manager_id=data.reporting_manager_id
            )

        today = date.today()
        is_future = data.effective_start_date > today
        is_primary = data.assignment_type == "primary"

        prev_snapshot: dict[str, Any] = {}
        if is_future:
            overlap = (
                await self.session.execute(
                    select(EmployeeAssignment).where(
                        EmployeeAssignment.employee_id == employee.id,
                        EmployeeAssignment.assignment_type == data.assignment_type,
                        EmployeeAssignment.effective_start_date == data.effective_start_date,
                    )
                )
            ).scalar_one_or_none()
            if overlap is not None:
                raise ConflictError(
                    "An assignment of this type already starts on that effective_start_date."
                )
        elif is_primary:
            current = (
                await self.session.execute(
                    select(EmployeeAssignment)
                    .where(
                        EmployeeAssignment.employee_id == employee.id,
                        EmployeeAssignment.assignment_type == "primary",
                        EmployeeAssignment.is_current.is_(True),
                    )
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if current is not None:
                if data.effective_start_date < current.effective_start_date:
                    raise ConflictError(
                        "New effective_start_date cannot precede current active assignment start."
                    )
                prev_snapshot = {
                    "job_title": current.job_title,
                    "branch_id": str(current.branch_id) if current.branch_id else None,
                    "department_id": str(current.department_id) if current.department_id else None,
                    "team_id": str(current.team_id) if current.team_id else None,
                    "designation_id": str(current.designation_id)
                    if current.designation_id
                    else None,
                    "reporting_manager_id": (
                        str(current.reporting_manager_id) if current.reporting_manager_id else None
                    ),
                }
                end_for_prev = max(
                    current.effective_start_date, data.effective_start_date - timedelta(days=1)
                )
                current.is_current = False
                current.effective_end_date = end_for_prev
                await self.session.flush()

        assignment = EmployeeAssignment(
            employee_id=employee.id,
            company_id=employee.company_id,
            branch_id=data.branch_id,
            assignment_type=data.assignment_type,
            job_title=data.job_title.strip(),
            department_id=data.department_id,
            team_id=data.team_id,
            designation_id=data.designation_id,
            reporting_manager_id=data.reporting_manager_id,
            employment_type=data.employment_type,
            employment_status=data.employment_status,
            effective_start_date=data.effective_start_date,
            effective_end_date=data.effective_end_date,
            is_current=not is_future,
            change_reason=data.change_reason.strip(),
            changed_by=actor_id,
        )
        self.session.add(assignment)
        await self.session.flush()
        await self.session.refresh(assignment)

        if not is_future:
            if data.branch_id is not None and is_primary:
                employee.branch_id = data.branch_id
            if data.reporting_manager_id is not None:
                await self._upsert_reporting_row(
                    employee=employee,
                    manager_id=data.reporting_manager_id,
                    effective_start_date=data.effective_start_date,
                    reason=data.change_reason.strip(),
                    actor_id=actor_id,
                )
            if data.team_id is not None:
                await self._sync_team_membership(
                    employee=employee,
                    team_id=data.team_id,
                    effective_start_date=data.effective_start_date,
                    actor_id=actor_id,
                )

        await self._append_history(
            employee=employee,
            event_type="future_assignment_scheduled" if is_future else "assignment_changed",
            effective_date=data.effective_start_date,
            previous_values=prev_snapshot,
            new_values={
                "assignment_id": str(assignment.id),
                "assignment_type": assignment.assignment_type,
                "job_title": assignment.job_title,
                "department_id": str(assignment.department_id)
                if assignment.department_id
                else None,
                "team_id": str(assignment.team_id) if assignment.team_id else None,
                "is_current": assignment.is_current,
            },
            reason=data.change_reason.strip(),
            actor_id=actor_id,
        )
        await record_audit_event(
            self.session,
            action="hr.assignment.created",
            resource_type="employee_assignment",
            resource_id=str(assignment.id),
            actor_id=actor_id,
            metadata={
                "company_id": str(employee.company_id),
                "employee_id": str(employee.id),
                "is_current": assignment.is_current,
            },
        )
        return assignment

    async def activate_due_future_assignments(self, *, as_of_date: date | None = None) -> int:
        """Promote scheduled future assignments whose effective_start_date has arrived."""
        target = as_of_date or date.today()
        due = list(
            (
                await self.session.execute(
                    select(EmployeeAssignment)
                    .where(
                        EmployeeAssignment.is_current.is_(False),
                        EmployeeAssignment.effective_start_date <= target,
                        or_(
                            EmployeeAssignment.effective_end_date.is_(None),
                            EmployeeAssignment.effective_end_date >= target,
                        ),
                    )
                    .order_by(EmployeeAssignment.effective_start_date.asc())
                    .with_for_update(skip_locked=True)
                )
            )
            .scalars()
            .all()
        )
        activated = 0
        for row in due:
            # Skip already ended historical assignments
            prev_active = (
                await self.session.execute(
                    select(EmployeeAssignment).where(
                        EmployeeAssignment.employee_id == row.employee_id,
                        EmployeeAssignment.assignment_type == row.assignment_type,
                        EmployeeAssignment.is_current.is_(True),
                    )
                )
            ).scalar_one_or_none()
            if prev_active and prev_active.effective_start_date > row.effective_start_date:
                continue
            if prev_active and row.effective_start_date > prev_active.effective_start_date:
                prev_active.is_current = False
                prev_active.effective_end_date = row.effective_start_date - timedelta(days=1)
            elif prev_active is not None:
                continue
            row.is_current = True
            emp = await self.session.get(Employee, row.employee_id)
            if emp and row.team_id:
                await self._sync_team_membership(
                    employee=emp,
                    team_id=row.team_id,
                    effective_start_date=row.effective_start_date,
                    actor_id=row.changed_by or emp.created_by,
                )
            activated += 1
        await self.session.flush()
        return activated

    async def list_history(
        self, employee_id: UUID, *, page: int = 1, page_size: int = 25
    ) -> tuple[list[EmployeeHistory], int]:
        await self.get_employee(employee_id)
        base = select(EmployeeHistory).where(EmployeeHistory.employee_id == employee_id)
        total = int(
            (
                await self.session.execute(select(func.count()).select_from(base.subquery()))
            ).scalar_one()
        )
        stmt = (
            base.order_by(desc(EmployeeHistory.created_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list((await self.session.execute(stmt)).scalars().all())
        return items, total

    # ------------------------------------------------------------------
    # Reporting Relationships
    # ------------------------------------------------------------------

    async def get_reporting(self, employee_id: UUID) -> EmployeeReportingSummaryResponse:
        await self.get_employee(employee_id)
        rows = list(
            (
                await self.session.execute(
                    select(EmployeeReportingRelationship)
                    .where(EmployeeReportingRelationship.employee_id == employee_id)
                    .order_by(
                        desc(EmployeeReportingRelationship.is_current),
                        desc(EmployeeReportingRelationship.effective_start_date),
                    )
                )
            )
            .scalars()
            .all()
        )
        current_mgr = next((r.manager_id for r in rows if r.is_current), None)
        return EmployeeReportingSummaryResponse(
            employee_id=employee_id,
            current_manager_id=current_mgr,
            history=[ReportingRelationshipResponse.model_validate(r) for r in rows],
        )

    async def update_reporting(
        self, employee_id: UUID, data: ReportingUpdateRequest, *, actor_id: UUID
    ) -> EmployeeReportingSummaryResponse:
        employee = await self.get_employee(employee_id)
        if employee.employment_status in ("terminated", "archived"):
            raise ConflictError("Cannot update reporting manager for a terminated employee.")
        await self._validate_reporting_manager(employee=employee, manager_id=data.manager_id)

        eff_date = data.effective_start_date or date.today()
        prev_mgr_id = await self._upsert_reporting_row(
            employee=employee,
            manager_id=data.manager_id,
            effective_start_date=eff_date,
            reason=data.reason.strip(),
            actor_id=actor_id,
        )

        await self.session.execute(
            update(EmployeeAssignment)
            .where(
                EmployeeAssignment.employee_id == employee.id,
                EmployeeAssignment.assignment_type == "primary",
                EmployeeAssignment.is_current.is_(True),
            )
            .values(reporting_manager_id=data.manager_id)
        )

        await self._append_history(
            employee=employee,
            event_type="manager_changed",
            effective_date=eff_date,
            previous_values={"manager_id": str(prev_mgr_id) if prev_mgr_id else None},
            new_values={"manager_id": str(data.manager_id)},
            reason=data.reason.strip(),
            actor_id=actor_id,
        )
        await record_audit_event(
            self.session,
            action="hr.reporting.updated",
            resource_type="employee",
            resource_id=str(employee.id),
            actor_id=actor_id,
            metadata={"company_id": str(employee.company_id), "manager_id": str(data.manager_id)},
        )
        return await self.get_reporting(employee.id)

    async def get_direct_reports_ids(self, manager_employee_id: UUID) -> list[UUID]:
        rows = (
            (
                await self.session.execute(
                    select(EmployeeReportingRelationship.employee_id).where(
                        EmployeeReportingRelationship.manager_id == manager_employee_id,
                        EmployeeReportingRelationship.is_current.is_(True),
                    )
                )
            )
            .scalars()
            .all()
        )
        return list(rows)

    # ------------------------------------------------------------------
    # Employee Documents & S3 Presigned Authorization
    # ------------------------------------------------------------------

    async def register_document(
        self, employee_id: UUID, data: EmployeeDocumentCreateRequest, *, actor_id: UUID
    ) -> EmployeeDocument:
        employee = await self.get_employee(employee_id)
        doc_id = uuid4()
        version_num = 1
        if data.parent_document_id is not None:
            parent = await self.get_document(employee_id, data.parent_document_id)
            version_num = parent.version_number + 1

        storage_key = build_erp_storage_key(
            employee.company_id,
            "hr_documents",
            employee.id,
            f"{doc_id.hex}_{data.filename}",
        )
        doc = EmployeeDocument(
            id=doc_id,
            company_id=employee.company_id,
            employee_id=employee.id,
            document_type=data.document_type.strip().lower(),
            category=data.category.strip().lower(),
            document_name=data.document_name.strip(),
            storage_key=storage_key,
            mime_type=data.mime_type.strip().lower(),
            file_size_bytes=data.file_size_bytes,
            version_number=version_num,
            parent_document_id=data.parent_document_id,
            expires_at=data.expires_at,
            retention_until=data.retention_until,
            verification_status="pending",
            uploaded_by=actor_id,
        )
        self.session.add(doc)
        await self.session.flush()
        await self.session.refresh(doc)

        await record_audit_event(
            self.session,
            action="hr.document.uploaded",
            resource_type="employee_document",
            resource_id=str(doc.id),
            actor_id=actor_id,
            metadata={
                "company_id": str(employee.company_id),
                "employee_id": str(employee.id),
                "document_type": doc.document_type,
                "version_number": version_num,
            },
        )
        return doc

    async def verify_document(
        self,
        employee_id: UUID,
        document_id: UUID,
        payload: EmployeeDocumentVerifyRequest,
        *,
        actor_id: UUID,
    ) -> EmployeeDocument:
        doc = await self.get_document(employee_id, document_id)
        doc.verification_status = payload.status
        doc.rejection_reason = payload.rejection_reason
        doc.verified_by = actor_id
        doc.verified_at = datetime.now(UTC)
        await self.session.flush()
        await self.session.refresh(doc)
        await record_audit_event(
            self.session,
            action=f"hr.document.{payload.status}",
            resource_type="employee_document",
            resource_id=str(doc.id),
            actor_id=actor_id,
            metadata={"company_id": str(doc.company_id), "employee_id": str(employee_id)},
        )
        return doc

    async def presign_document_url(
        self,
        employee_id: UUID,
        document_id: UUID,
        *,
        mode: str,
        settings: Settings,
    ) -> PresignedUpload | PresignedDownload:
        doc = await self.get_document(employee_id, document_id)
        client = S3PresignedStorageClient(settings)
        if mode == "upload":
            return await client.create_presigned_upload_for_key(
                object_key=doc.storage_key, expires_in_seconds=900
            )
        return await client.create_presigned_download_for_key(
            object_key=doc.storage_key, expires_in_seconds=300
        )

    async def list_documents(
        self,
        employee_id: UUID,
        *,
        page: int = 1,
        page_size: int = 25,
        document_type: str | None = None,
    ) -> tuple[list[EmployeeDocument], int]:
        await self.get_employee(employee_id)
        base = select(EmployeeDocument).where(
            EmployeeDocument.employee_id == employee_id,
            EmployeeDocument.deleted_at.is_(None),
        )
        if document_type:
            base = base.where(EmployeeDocument.document_type == document_type.strip().lower())
        total = int(
            (
                await self.session.execute(select(func.count()).select_from(base.subquery()))
            ).scalar_one()
        )
        stmt = (
            base.order_by(desc(EmployeeDocument.uploaded_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list((await self.session.execute(stmt)).scalars().all())
        return items, total

    async def get_document(self, employee_id: UUID, document_id: UUID) -> EmployeeDocument:
        doc = (
            await self.session.execute(
                select(EmployeeDocument).where(
                    EmployeeDocument.id == document_id,
                    EmployeeDocument.employee_id == employee_id,
                    EmployeeDocument.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if doc is None:
            raise NotFoundError("Employee document not found.")
        return doc

    async def delete_document(
        self, employee_id: UUID, document_id: UUID, *, actor_id: UUID
    ) -> None:
        doc = await self.get_document(employee_id, document_id)
        if doc.retention_until and doc.retention_until > date.today():
            raise ConflictError(
                "Document is under active legal retention policy until retention_until."
            )
        doc.deleted_at = datetime.now(UTC)
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.document.deleted",
            resource_type="employee_document",
            resource_id=str(doc.id),
            actor_id=actor_id,
            metadata={"company_id": str(doc.company_id), "employee_id": str(employee_id)},
        )

    # ------------------------------------------------------------------
    # Emergency Contacts
    # ------------------------------------------------------------------

    async def list_emergency_contacts(
        self, employee_id: UUID, *, page: int = 1, page_size: int = 25
    ) -> tuple[list[EmployeeEmergencyContact], int]:
        await self.get_employee(employee_id)
        base = select(EmployeeEmergencyContact).where(
            EmployeeEmergencyContact.employee_id == employee_id
        )
        total = int(
            (
                await self.session.execute(select(func.count()).select_from(base.subquery()))
            ).scalar_one()
        )
        stmt = (
            base.order_by(
                desc(EmployeeEmergencyContact.is_primary),
                asc(EmployeeEmergencyContact.contact_name),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list((await self.session.execute(stmt)).scalars().all())
        return items, total

    async def create_emergency_contact(
        self, employee_id: UUID, data: EmergencyContactCreateRequest, *, actor_id: UUID
    ) -> EmployeeEmergencyContact:
        employee = await self.get_employee(employee_id)
        if data.is_primary:
            await self.session.execute(
                update(EmployeeEmergencyContact)
                .where(
                    EmployeeEmergencyContact.employee_id == employee.id,
                    EmployeeEmergencyContact.is_primary.is_(True),
                )
                .values(is_primary=False)
            )
        contact = EmployeeEmergencyContact(
            company_id=employee.company_id,
            employee_id=employee.id,
            contact_name=data.contact_name.strip(),
            relationship=data.relationship.strip(),
            phone=data.phone.strip(),
            email=data.email.strip().lower() if data.email else None,
            is_primary=data.is_primary,
        )
        self.session.add(contact)
        await self.session.flush()
        await self.session.refresh(contact)
        await record_audit_event(
            self.session,
            action="hr.emergency_contact.created",
            resource_type="employee_emergency_contact",
            resource_id=str(contact.id),
            actor_id=actor_id,
            metadata={"company_id": str(employee.company_id), "employee_id": str(employee.id)},
        )
        return contact

    async def update_emergency_contact(
        self,
        employee_id: UUID,
        contact_id: UUID,
        data: EmergencyContactUpdateRequest,
        *,
        actor_id: UUID,
    ) -> EmployeeEmergencyContact:
        contact = (
            await self.session.execute(
                select(EmployeeEmergencyContact).where(
                    EmployeeEmergencyContact.id == contact_id,
                    EmployeeEmergencyContact.employee_id == employee_id,
                )
            )
        ).scalar_one_or_none()
        if contact is None:
            raise NotFoundError("Emergency contact not found.")

        if data.is_primary is True:
            await self.session.execute(
                update(EmployeeEmergencyContact)
                .where(
                    EmployeeEmergencyContact.employee_id == employee_id,
                    EmployeeEmergencyContact.id != contact_id,
                    EmployeeEmergencyContact.is_primary.is_(True),
                )
                .values(is_primary=False)
            )

        updates = data.model_dump(exclude_unset=True)
        for field, value in updates.items():
            if isinstance(value, str):
                value = value.strip().lower() if field == "email" else value.strip()
            setattr(contact, field, value)
        await self.session.flush()
        await self.session.refresh(contact)
        await record_audit_event(
            self.session,
            action="hr.emergency_contact.updated",
            resource_type="employee_emergency_contact",
            resource_id=str(contact.id),
            actor_id=actor_id,
            metadata={"company_id": str(contact.company_id), "employee_id": str(employee_id)},
        )
        return contact

    async def delete_emergency_contact(
        self, employee_id: UUID, contact_id: UUID, *, actor_id: UUID
    ) -> None:
        contact = (
            await self.session.execute(
                select(EmployeeEmergencyContact).where(
                    EmployeeEmergencyContact.id == contact_id,
                    EmployeeEmergencyContact.employee_id == employee_id,
                )
            )
        ).scalar_one_or_none()
        if contact is None:
            raise NotFoundError("Emergency contact not found.")
        company_id = contact.company_id
        await self.session.delete(contact)
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.emergency_contact.deleted",
            resource_type="employee_emergency_contact",
            resource_id=str(contact_id),
            actor_id=actor_id,
            metadata={"company_id": str(company_id), "employee_id": str(employee_id)},
        )

    # ------------------------------------------------------------------
    # Employment Contracts & Immutable Versioning
    # ------------------------------------------------------------------

    async def create_contract(
        self, data: EmploymentContractCreateRequest, *, actor_id: UUID
    ) -> EmploymentContract:
        employee = await self.get_employee(data.employee_id)
        if data.end_date and data.end_date < data.start_date:
            raise AppError("INVALID_DATE_RANGE", "Contract end_date cannot precede start_date.")
        contract = EmploymentContract(
            company_id=employee.company_id,
            employee_id=employee.id,
            contract_number=data.contract_number.strip().upper(),
            contract_type=data.contract_type,
            status="draft",
            start_date=data.start_date,
            end_date=data.end_date,
            probation_end_date=data.probation_end_date,
            notice_period_days=data.notice_period_days,
            work_location=data.work_location,
            base_salary=data.base_salary,
            currency=data.currency.upper(),
            terms_json=data.terms_json,
            document_id=data.document_id,
            version=1,
            created_by=actor_id,
        )
        try:
            async with self.session.begin_nested():
                self.session.add(contract)
                await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Contract number already exists for this company.") from exc

        await self._snapshot_contract_version(
            contract, change_type="created", reason="Initial draft contract", actor_id=actor_id
        )
        await record_audit_event(
            self.session,
            action="hr.contract.created",
            resource_type="employment_contract",
            resource_id=str(contract.id),
            actor_id=actor_id,
            metadata={"company_id": str(employee.company_id), "employee_id": str(employee.id)},
        )
        await self.session.refresh(contract)
        return contract

    async def approve_contract(self, contract_id: UUID, *, actor_id: UUID) -> EmploymentContract:
        contract = await self.session.get(EmploymentContract, contract_id)
        if contract is None:
            raise NotFoundError("Employment contract not found.")
        if contract.status not in ("draft", "pending_approval"):
            raise ConflictError("Only draft/pending contracts can be approved.")
        contract.status = "active"
        contract.version += 1
        contract.approved_by = actor_id
        contract.approved_at = datetime.now(UTC)
        await self.session.flush()
        await self._snapshot_contract_version(
            contract,
            change_type="approved",
            reason="Contract approved & activated",
            actor_id=actor_id,
        )
        await record_audit_event(
            self.session,
            action="hr.contract.approved",
            resource_type="employment_contract",
            resource_id=str(contract.id),
            actor_id=actor_id,
            metadata={"company_id": str(contract.company_id)},
        )
        await self.session.refresh(contract)
        return contract

    async def amend_or_renew_contract(
        self,
        contract_id: UUID,
        data: EmploymentContractAmendRequest,
        *,
        is_renewal: bool = False,
        actor_id: UUID,
    ) -> EmploymentContract:
        contract = await self.session.get(EmploymentContract, contract_id)
        if contract is None:
            raise NotFoundError("Employment contract not found.")
        if data.end_date is not None:
            if data.end_date < contract.start_date:
                raise AppError("INVALID_DATE_RANGE", "Contract end_date cannot precede start_date.")
            contract.end_date = data.end_date
        if data.work_location is not None:
            contract.work_location = data.work_location
        if data.base_salary is not None:
            contract.base_salary = data.base_salary
        if data.notice_period_days is not None:
            contract.notice_period_days = data.notice_period_days
        if data.terms_json is not None:
            contract.terms_json = data.terms_json
        if is_renewal:
            contract.status = "active"
        contract.version += 1
        await self.session.flush()

        await self._snapshot_contract_version(
            contract,
            change_type="renewed" if is_renewal else "amended",
            reason=data.reason,
            actor_id=actor_id,
        )
        await record_audit_event(
            self.session,
            action="hr.contract.renewed" if is_renewal else "hr.contract.amended",
            resource_type="employment_contract",
            resource_id=str(contract.id),
            actor_id=actor_id,
            metadata={"company_id": str(contract.company_id), "version": contract.version},
        )
        await self.session.refresh(contract)
        return contract

    async def list_contracts(
        self, *, company_id: UUID | None = None, employee_id: UUID | None = None
    ) -> list[EmploymentContract]:
        stmt = select(EmploymentContract)
        if company_id is not None:
            stmt = stmt.where(EmploymentContract.company_id == company_id)
        if employee_id is not None:
            stmt = stmt.where(EmploymentContract.employee_id == employee_id)
        return list(
            (await self.session.execute(stmt.order_by(desc(EmploymentContract.start_date))))
            .scalars()
            .all()
        )

    async def list_contract_versions(self, contract_id: UUID) -> list[EmploymentContractVersion]:
        rows = (
            (
                await self.session.execute(
                    select(EmploymentContractVersion)
                    .where(EmploymentContractVersion.contract_id == contract_id)
                    .order_by(EmploymentContractVersion.version_number.asc())
                )
            )
            .scalars()
            .all()
        )
        return list(rows)

    async def _snapshot_contract_version(
        self,
        contract: EmploymentContract,
        *,
        change_type: str,
        reason: str,
        actor_id: UUID,
    ) -> None:
        self.session.add(
            EmploymentContractVersion(
                contract_id=contract.id,
                version_number=contract.version,
                change_type=change_type,
                snapshot={
                    "contract_type": contract.contract_type,
                    "status": contract.status,
                    "start_date": contract.start_date.isoformat(),
                    "end_date": contract.end_date.isoformat() if contract.end_date else None,
                    "base_salary": str(contract.base_salary),
                    "currency": contract.currency,
                    "work_location": contract.work_location,
                    "notice_period_days": contract.notice_period_days,
                },
                reason=reason,
                changed_by=actor_id,
            )
        )
        await self.session.flush()

    # ------------------------------------------------------------------
    # Centralized Multi-Level Approval Engine & Announcements
    # ------------------------------------------------------------------

    async def create_approval_request(
        self, data: HRApprovalCreateRequest, *, actor_id: UUID
    ) -> HRApprovalRequest:
        await self._require_active_company(data.company_id)
        req = HRApprovalRequest(
            company_id=data.company_id,
            request_type=data.request_type.strip().lower(),
            resource_type=data.resource_type.strip().lower(),
            resource_id=data.resource_id,
            requester_employee_id=data.requester_employee_id,
            requester_user_id=actor_id,
            status="pending",
            current_level=1,
            total_levels=len(data.approver_user_ids),
            payload_summary=data.payload_summary,
            due_at=data.due_at,
        )
        self.session.add(req)
        await self.session.flush()
        for idx, approver_id in enumerate(data.approver_user_ids, start=1):
            self.session.add(
                HRApprovalStep(
                    approval_request_id=req.id,
                    step_level=idx,
                    approver_user_id=approver_id,
                    status="pending",
                )
            )
        await self.session.flush()
        await self.session.refresh(req)
        return req

    async def decide_approval_request(
        self,
        approval_id: UUID,
        data: HRApprovalDecisionRequest,
        *,
        actor_id: UUID,
    ) -> HRApprovalRequest:
        req = await self.session.get(HRApprovalRequest, approval_id)
        if req is None:
            raise NotFoundError("Approval request not found.")
        if req.status != "pending":
            raise ConflictError("Approval request is already finalized.")
        # Separation of duties: prevent self-approval of restricted HR actions
        if req.requester_user_id == actor_id and data.delegate_to_user_id is None:
            raise ForbiddenError("Separation of duties prevents approving your own HR request.")

        step = (
            await self.session.execute(
                select(HRApprovalStep).where(
                    HRApprovalStep.approval_request_id == req.id,
                    HRApprovalStep.step_level == req.current_level,
                )
            )
        ).scalar_one_or_none()
        if step is None:
            raise NotFoundError("Active approval step not found.")

        if data.delegate_to_user_id is not None:
            step.delegated_to_user_id = data.delegate_to_user_id
            step.decision_notes = data.notes
            await self.session.flush()
            await self.session.refresh(req)
            return req

        now = datetime.now(UTC)
        step.status = data.decision
        step.decision_notes = data.notes
        step.decided_by = actor_id
        step.decided_at = now

        if data.decision == "rejected":
            req.status = "rejected"
        elif req.current_level >= req.total_levels:
            req.status = "approved"
        else:
            req.current_level += 1

        await self.session.flush()
        await record_audit_event(
            self.session,
            action=f"hr.approval.{data.decision}",
            resource_type="hr_approval_request",
            resource_id=str(req.id),
            actor_id=actor_id,
            metadata={"company_id": str(req.company_id), "request_type": req.request_type},
        )
        await self.session.refresh(req)
        return req

    async def create_announcement(
        self, data: HRAnnouncementCreateRequest, *, actor_id: UUID
    ) -> HRAnnouncement:
        await self._require_active_company(data.company_id)
        ann = HRAnnouncement(
            company_id=data.company_id,
            branch_id=data.branch_id,
            department_id=data.department_id,
            title=data.title.strip(),
            body=data.body.strip(),
            is_published=True,
            expires_at=data.expires_at,
            created_by=actor_id,
        )
        self.session.add(ann)
        await self.session.flush()
        await self.session.refresh(ann)
        return ann

    async def list_announcements(self, *, company_id: UUID) -> list[HRAnnouncement]:
        now = datetime.now(UTC)
        rows = (
            (
                await self.session.execute(
                    select(HRAnnouncement)
                    .where(
                        HRAnnouncement.company_id == company_id,
                        HRAnnouncement.is_published.is_(True),
                        or_(HRAnnouncement.expires_at.is_(None), HRAnnouncement.expires_at > now),
                    )
                    .order_by(desc(HRAnnouncement.published_at))
                )
            )
            .scalars()
            .all()
        )
        return list(rows)

    # ------------------------------------------------------------------
    # Validation & Internal Helpers
    # ------------------------------------------------------------------

    async def _require_active_company(self, company_id: UUID) -> Company:
        company = await self.session.get(Company, company_id)
        if company is None:
            raise NotFoundError("Company not found.")
        if company.status == "archived":
            raise ConflictError("Cannot create employees under an archived company.")
        return company

    async def _require_active_branch(self, company_id: UUID, branch_id: UUID) -> Branch:
        branch = await self.session.get(Branch, branch_id)
        if branch is None:
            raise NotFoundError("Branch not found.")
        if branch.company_id != company_id:
            raise AppError(
                "CROSS_COMPANY_RELATIONSHIP",
                "Branch does not belong to the employee's company.",
            )
        if branch.status == "archived":
            raise ConflictError("Cannot assign employee to an archived branch.")
        return branch

    async def _validate_linkable_user(self, user_id: UUID) -> User:
        user = await self.session.get(User, user_id)
        if user is None or user.deleted_at is not None:
            raise NotFoundError("Linked user account not found.")
        if user.account_type != "internal":
            raise AppError(
                "INVALID_USER_LINK",
                "Only internal ERP user accounts can be linked to employee records.",
            )
        return user

    async def _validate_org_references(
        self,
        *,
        company_id: UUID,
        branch_id: UUID | None = None,
        department_id: UUID | None = None,
        team_id: UUID | None = None,
        designation_id: UUID | None = None,
    ) -> None:
        if branch_id is not None:
            await self._require_active_branch(company_id, branch_id)

        if department_id is not None:
            dept = await self.session.get(Department, department_id)
            if dept is None:
                raise NotFoundError("Department not found.")
            if dept.company_id != company_id:
                raise AppError(
                    "CROSS_COMPANY_RELATIONSHIP",
                    "Department does not belong to the employee's company.",
                )
            if dept.status == "archived":
                raise ConflictError("Cannot assign employee to an archived department.")

        if team_id is not None:
            team = await self.session.get(Team, team_id)
            if team is None:
                raise NotFoundError("Team not found.")
            if team.company_id != company_id:
                raise AppError(
                    "CROSS_COMPANY_RELATIONSHIP",
                    "Team does not belong to the employee's company.",
                )
            if team.status == "archived":
                raise ConflictError("Cannot assign employee to an archived team.")
            if (
                department_id is not None
                and team.department_id is not None
                and team.department_id != department_id
            ):
                raise AppError(
                    "TEAM_DEPARTMENT_MISMATCH",
                    "Team does not belong to the specified department.",
                )

        if designation_id is not None:
            desig = await self.session.get(Designation, designation_id)
            if desig is None:
                raise NotFoundError("Designation not found.")
            if desig.company_id != company_id:
                raise AppError(
                    "CROSS_COMPANY_RELATIONSHIP",
                    "Designation does not belong to the employee's company.",
                )
            if desig.status == "archived":
                raise ConflictError("Cannot assign employee to an archived designation.")

    async def _sync_team_membership(
        self,
        *,
        employee: Employee,
        team_id: UUID,
        effective_start_date: date,
        actor_id: UUID | None,
    ) -> None:
        existing = (
            await self.session.execute(
                select(TeamMembership).where(
                    TeamMembership.employee_id == employee.id,
                    TeamMembership.team_id == team_id,
                    TeamMembership.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            return
        self.session.add(
            TeamMembership(
                company_id=employee.company_id,
                team_id=team_id,
                employee_id=employee.id,
                member_role="member",
                effective_start_date=effective_start_date,
                is_active=True,
                added_by=actor_id,
            )
        )
        await self.session.flush()

    async def _validate_reporting_manager(
        self, *, employee: Employee, manager_id: UUID
    ) -> Employee:
        if manager_id == employee.id:
            raise AppError("SELF_REPORTING_FORBIDDEN", "An employee cannot report to themselves.")

        # Lock employee and manager rows to prevent concurrent cycle races
        manager = (
            await self.session.execute(
                select(Employee).where(Employee.id == manager_id).with_for_update()
            )
        ).scalar_one_or_none()
        if manager is None:
            raise NotFoundError("Reporting manager employee not found.")
        if manager.company_id != employee.company_id:
            raise AppError(
                "CROSS_COMPANY_RELATIONSHIP",
                "Reporting manager must belong to the same company.",
            )
        if manager.employment_status not in ("active", "confirmed", "probation"):
            raise AppError(
                "INELIGIBLE_MANAGER",
                "Reporting manager must have active employment status.",
            )

        visited: set[UUID] = {employee.id, manager.id}
        cursor_id: UUID | None = manager.id
        while cursor_id is not None:
            parent_rel = (
                await self.session.execute(
                    select(EmployeeReportingRelationship.manager_id)
                    .where(
                        EmployeeReportingRelationship.employee_id == cursor_id,
                        EmployeeReportingRelationship.is_current.is_(True),
                    )
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if parent_rel is None:
                break
            if parent_rel in visited:
                raise AppError(
                    "CIRCULAR_REPORTING_HIERARCHY",
                    "Assigning this manager would create a circular reporting hierarchy.",
                )
            visited.add(parent_rel)
            cursor_id = parent_rel
        return manager

    async def _upsert_reporting_row(
        self,
        *,
        employee: Employee,
        manager_id: UUID,
        effective_start_date: date,
        reason: str,
        actor_id: UUID,
    ) -> UUID | None:
        current = (
            await self.session.execute(
                select(EmployeeReportingRelationship)
                .where(
                    EmployeeReportingRelationship.employee_id == employee.id,
                    EmployeeReportingRelationship.is_current.is_(True),
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        prev_mgr_id = current.manager_id if current else None
        if current is not None:
            if current.manager_id == manager_id:
                return prev_mgr_id
            current.is_current = False
            current.effective_end_date = max(
                current.effective_start_date, effective_start_date - timedelta(days=1)
            )
            await self.session.flush()

        self.session.add(
            EmployeeReportingRelationship(
                company_id=employee.company_id,
                employee_id=employee.id,
                manager_id=manager_id,
                effective_start_date=effective_start_date,
                effective_end_date=None,
                is_current=True,
                reason=reason,
                changed_by=actor_id,
            )
        )
        await self.session.flush()
        return prev_mgr_id

    async def _append_history(
        self,
        *,
        employee: Employee,
        event_type: str,
        effective_date: date,
        previous_values: dict[str, Any],
        new_values: dict[str, Any],
        reason: str | None,
        actor_id: UUID,
    ) -> None:
        self.session.add(
            EmployeeHistory(
                employee_id=employee.id,
                company_id=employee.company_id,
                event_type=event_type,
                effective_date=effective_date,
                previous_values=previous_values,
                new_values=new_values,
                reason=reason,
                changed_by=actor_id,
            )
        )
        await self.session.flush()

    @staticmethod
    def _validate_transition(current_status: str, target_status: str) -> None:
        allowed = ALLOWED_STATUS_TRANSITIONS.get(current_status, frozenset())
        if target_status not in allowed:
            raise ConflictError(
                f"Invalid employee lifecycle transition from "
                f"'{current_status}' to '{target_status}'."
            )

    @staticmethod
    def _check_version(current_version: int, expected_version: int | None) -> None:
        if expected_version is not None and expected_version != current_version:
            raise ConflictError(
                f"Employee has been modified concurrently "
                f"(expected version {expected_version}, current version {current_version})."
            )
