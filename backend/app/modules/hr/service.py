"""Business logic, lifecycle rules, and audit logging for Phase 2B HR & Employee Management."""

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Select, asc, desc, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.infrastructure.storage import build_erp_storage_key
from app.modules.audit.service import record_audit_event
from app.modules.hr.models import (
    Employee,
    EmployeeAssignment,
    EmployeeDocument,
    EmployeeEmergencyContact,
    EmployeeHistory,
    EmployeeReportingRelationship,
)
from app.modules.hr.schemas import (
    EmergencyContactCreateRequest,
    EmergencyContactUpdateRequest,
    EmployeeAssignmentCreateRequest,
    EmployeeCreateRequest,
    EmployeeDocumentCreateRequest,
    EmployeeLifecycleRequest,
    EmployeeReportingSummaryResponse,
    EmployeeTerminateRequest,
    EmployeeUpdateRequest,
    ReportingRelationshipResponse,
    ReportingUpdateRequest,
)
from app.modules.identity.models import User, UserSession
from app.modules.organization.models import Company, Department, Designation, Team

ALLOWED_STATUS_TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"active", "terminated"}),
    "active": frozenset({"on_leave", "suspended", "notice_period", "terminated"}),
    "on_leave": frozenset({"active", "suspended", "notice_period", "terminated"}),
    "suspended": frozenset({"active", "notice_period", "terminated"}),
    "notice_period": frozenset({"active", "terminated"}),
    "terminated": frozenset(),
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

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ------------------------------------------------------------------
    # Employees & Lifecycle
    # ------------------------------------------------------------------

    async def create_employee(self, data: EmployeeCreateRequest, *, actor_id: UUID) -> Employee:
        company = await self._require_active_company(data.company_id)
        if data.user_id is not None:
            await self._validate_linkable_user(data.user_id)

        first = data.first_name.strip()
        last = data.last_name.strip()
        display = data.display_name.strip() if data.display_name else f"{first} {last}"

        employee = Employee(
            company_id=company.id,
            employee_number=data.employee_number.strip().upper(),
            user_id=data.user_id,
            first_name=first,
            middle_name=data.middle_name.strip() if data.middle_name else None,
            last_name=last,
            display_name=display,
            work_email=data.work_email.strip().lower() if data.work_email else None,
            work_phone=data.work_phone.strip() if data.work_phone else None,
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
        employment_status: str | None = None,
        employment_type: str | None = None,
        q: str | None = None,
        sort: str | None = None,
    ) -> tuple[list[Employee], int]:
        base = select(Employee)
        if company_id is not None:
            base = base.where(Employee.company_id == company_id)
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

    async def update_employee(
        self, employee_id: UUID, data: EmployeeUpdateRequest, *, actor_id: UUID
    ) -> Employee:
        employee = await self.get_employee(employee_id)
        if employee.employment_status == "terminated":
            raise ConflictError("Terminated employee records cannot be modified.")
        self._check_version(employee.version, data.expected_version)

        prev_status = employee.employment_status
        prev_type = employee.employment_type

        if (
            data.employment_status is not None
            and data.employment_status != employee.employment_status
        ):
            self._validate_transition(employee.employment_status, data.employment_status)
            employee.employment_status = data.employment_status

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

        # Never log PII fields (personal_contact_metadata, dob, gender) into audit metadata
        safe_fields = sorted(
            k for k in updates if k not in ("personal_contact_metadata", "date_of_birth", "gender")
        )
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
        employee.employment_status = target_status
        employee.version += 1
        await self.session.flush()
        await self.session.refresh(employee)

        await self._append_history(
            employee=employee,
            event_type=f"employee_{target_status}",
            effective_date=payload.effective_date or date.today(),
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
        employee.last_working_date = payload.last_working_date or term_date
        employee.termination_reason = payload.reason.strip()
        employee.version += 1

        # Close any active current assignment & reporting relationship while preserving history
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
    # Effective-Dated Assignments & History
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
        if employee.employment_status == "terminated":
            raise ConflictError("Cannot create assignments for a terminated employee.")
        if data.effective_end_date and data.effective_end_date < data.effective_start_date:
            raise AppError(
                "INVALID_DATE_RANGE",
                "effective_end_date cannot be earlier than effective_start_date.",
            )

        await self._validate_org_references(
            company_id=employee.company_id,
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

        current = (
            await self.session.execute(
                select(EmployeeAssignment).where(
                    EmployeeAssignment.employee_id == employee.id,
                    EmployeeAssignment.is_current.is_(True),
                )
            )
        ).scalar_one_or_none()

        prev_snapshot: dict[str, Any] = {}
        if is_future:
            # Prevent overlapping future-dated assignments
            overlap = (
                await self.session.execute(
                    select(EmployeeAssignment).where(
                        EmployeeAssignment.employee_id == employee.id,
                        EmployeeAssignment.effective_start_date == data.effective_start_date,
                    )
                )
            ).scalar_one_or_none()
            if overlap is not None:
                raise ConflictError(
                    "An assignment already exists starting on the specified effective_start_date."
                )
        elif current is not None:
            if data.effective_start_date < current.effective_start_date:
                raise ConflictError(
                    "New effective_start_date cannot precede the current active assignment start."
                )
            prev_snapshot = {
                "job_title": current.job_title,
                "department_id": str(current.department_id) if current.department_id else None,
                "team_id": str(current.team_id) if current.team_id else None,
                "designation_id": str(current.designation_id) if current.designation_id else None,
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

        # Sync reporting relationship if effective now and manager provided
        if not is_future and data.reporting_manager_id is not None:
            await self._upsert_reporting_row(
                employee=employee,
                manager_id=data.reporting_manager_id,
                effective_start_date=data.effective_start_date,
                reason=data.change_reason.strip(),
                actor_id=actor_id,
            )

        await self._append_history(
            employee=employee,
            event_type="future_assignment_scheduled" if is_future else "assignment_changed",
            effective_date=data.effective_start_date,
            previous_values=prev_snapshot,
            new_values={
                "assignment_id": str(assignment.id),
                "job_title": assignment.job_title,
                "department_id": str(assignment.department_id)
                if assignment.department_id
                else None,
                "team_id": str(assignment.team_id) if assignment.team_id else None,
                "designation_id": (
                    str(assignment.designation_id) if assignment.designation_id else None
                ),
                "reporting_manager_id": (
                    str(assignment.reporting_manager_id)
                    if assignment.reporting_manager_id
                    else None
                ),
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
        if employee.employment_status == "terminated":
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

        # Keep current assignment's reporting_manager_id in sync if one exists
        await self.session.execute(
            update(EmployeeAssignment)
            .where(
                EmployeeAssignment.employee_id == employee.id,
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
            metadata={
                "company_id": str(employee.company_id),
                "manager_id": str(data.manager_id),
            },
        )
        return await self.get_reporting(employee.id)

    # ------------------------------------------------------------------
    # Employee Documents (Metadata + S3 Key Interface)
    # ------------------------------------------------------------------

    async def register_document(
        self, employee_id: UUID, data: EmployeeDocumentCreateRequest, *, actor_id: UUID
    ) -> EmployeeDocument:
        employee = await self.get_employee(employee_id)
        doc_id = uuid4()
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
            document_name=data.document_name.strip(),
            storage_key=storage_key,
            mime_type=data.mime_type.strip().lower(),
            file_size_bytes=data.file_size_bytes,
            expires_at=data.expires_at,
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
            },
        )
        return doc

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

        # Never log personal phone/email in audit metadata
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
                value = value.strip()
                if field == "email":
                    value = value.lower()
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
    # Validation & Internal Helpers
    # ------------------------------------------------------------------

    async def _require_active_company(self, company_id: UUID) -> Company:
        company = await self.session.get(Company, company_id)
        if company is None:
            raise NotFoundError("Company not found.")
        if company.status == "archived":
            raise ConflictError("Cannot create employees under an archived company.")
        return company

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
        department_id: UUID | None,
        team_id: UUID | None,
        designation_id: UUID | None,
    ) -> None:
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

    async def _validate_reporting_manager(
        self, *, employee: Employee, manager_id: UUID
    ) -> Employee:
        if manager_id == employee.id:
            raise AppError("SELF_REPORTING_FORBIDDEN", "An employee cannot report to themselves.")

        manager = await self.session.get(Employee, manager_id)
        if manager is None:
            raise NotFoundError("Reporting manager employee not found.")
        if manager.company_id != employee.company_id:
            raise AppError(
                "CROSS_COMPANY_RELATIONSHIP",
                "Reporting manager must belong to the same company.",
            )
        if manager.employment_status != "active":
            raise AppError(
                "INELIGIBLE_MANAGER",
                "Reporting manager must have active employment status.",
            )

        # Walk upward along current reporting chain to prevent cycles (A -> B -> C -> A)
        visited: set[UUID] = {employee.id, manager.id}
        cursor_id: UUID | None = manager.id
        while cursor_id is not None:
            parent_rel = (
                await self.session.execute(
                    select(EmployeeReportingRelationship.manager_id).where(
                        EmployeeReportingRelationship.employee_id == cursor_id,
                        EmployeeReportingRelationship.is_current.is_(True),
                    )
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
                select(EmployeeReportingRelationship).where(
                    EmployeeReportingRelationship.employee_id == employee.id,
                    EmployeeReportingRelationship.is_current.is_(True),
                )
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
