"""Business logic and integrity rules for Phase 2A Organization Management."""

from collections import defaultdict
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Select, asc, desc, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.modules.audit.service import record_audit_event
from app.modules.hr.models import Employee, EmployeeAssignment
from app.modules.identity.models import User
from app.modules.organization.models import Company, Department, Designation, Team
from app.modules.organization.schemas import (
    CompanyCreateRequest,
    CompanyResponse,
    CompanyStructureResponse,
    CompanyUpdateRequest,
    DepartmentCreateRequest,
    DepartmentTreeNode,
    DepartmentUpdateRequest,
    DesignationCreateRequest,
    DesignationUpdateRequest,
    ManagerSummary,
    TeamCreateRequest,
    TeamNodeResponse,
    TeamUpdateRequest,
)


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


class OrganizationService:
    """Internal ERP organization structure service (companies, departments, teams, designations)."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ------------------------------------------------------------------
    # Companies
    # ------------------------------------------------------------------

    async def create_company(self, data: CompanyCreateRequest, *, actor_id: UUID) -> Company:
        company = Company(
            code=data.code.strip().upper(),
            name=data.name.strip(),
            legal_name=data.legal_name.strip(),
            registration_number=(
                data.registration_number.strip() if data.registration_number else None
            ),
            tax_metadata=data.tax_metadata,
            email=data.email.strip().lower() if data.email else None,
            phone=data.phone.strip() if data.phone else None,
            website=data.website.strip() if data.website else None,
            logo_metadata=data.logo_metadata,
            address=data.address.strip() if data.address else None,
            country=data.country.strip() if data.country else None,
            state=data.state.strip() if data.state else None,
            city=data.city.strip() if data.city else None,
            postal_code=data.postal_code.strip() if data.postal_code else None,
            timezone=data.timezone.strip(),
            currency=data.currency.strip().upper(),
            status="active",
            version=1,
            created_by=actor_id,
        )
        try:
            async with self.session.begin_nested():
                self.session.add(company)
                await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError(
                "A company with this code or registration number already exists."
            ) from exc

        await self.session.refresh(company)
        await record_audit_event(
            self.session,
            action="organization.company.created",
            resource_type="company",
            resource_id=str(company.id),
            actor_id=actor_id,
            metadata={"code": company.code, "name": company.name},
        )
        return company

    async def list_companies(
        self,
        *,
        page: int = 1,
        page_size: int = 25,
        status_filter: str | None = None,
        q: str | None = None,
        sort: str | None = None,
    ) -> tuple[list[Company], int]:
        base = select(Company)
        if status_filter:
            base = base.where(Company.status == status_filter)
        if q:
            pattern = f"%{q.strip()}%"
            base = base.where(
                Company.name.ilike(pattern)
                | Company.legal_name.ilike(pattern)
                | Company.code.ilike(pattern)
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
                "name": Company.name,
                "code": Company.code,
                "status": Company.status,
                "created_at": Company.created_at,
            },
            Company.created_at,
        )
        items = list(
            (await self.session.execute(stmt.offset((page - 1) * page_size).limit(page_size)))
            .scalars()
            .all()
        )
        return items, total

    async def get_company(self, company_id: UUID) -> Company:
        company = await self.session.get(Company, company_id)
        if company is None:
            raise NotFoundError("Company not found.")
        return company

    async def update_company(
        self, company_id: UUID, data: CompanyUpdateRequest, *, actor_id: UUID
    ) -> Company:
        company = await self.get_company(company_id)
        if company.status == "archived":
            raise ConflictError("Archived companies cannot be modified.")
        self._check_version(company.version, data.expected_version, "Company")

        updates = data.model_dump(exclude_unset=True, exclude={"expected_version"})
        for field, value in updates.items():
            if isinstance(value, str):
                value = value.strip()
                if field == "currency":
                    value = value.upper()
                elif field == "email":
                    value = value.lower()
            setattr(company, field, value)
        company.version += 1

        try:
            async with self.session.begin_nested():
                await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Company update violates uniqueness constraints.") from exc

        await self.session.refresh(company)
        await record_audit_event(
            self.session,
            action="organization.company.updated",
            resource_type="company",
            resource_id=str(company.id),
            actor_id=actor_id,
            metadata={"updated_fields": sorted(updates.keys()), "version": company.version},
        )
        return company

    async def archive_company(self, company_id: UUID, *, actor_id: UUID) -> Company:
        company = await self.get_company(company_id)
        if company.status == "archived":
            return company

        active_depts = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(Department)
                    .where(Department.company_id == company_id, Department.status != "archived")
                )
            ).scalar_one()
        )
        active_teams = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(Team)
                    .where(Team.company_id == company_id, Team.status != "archived")
                )
            ).scalar_one()
        )
        active_desigs = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(Designation)
                    .where(Designation.company_id == company_id, Designation.status != "archived")
                )
            ).scalar_one()
        )
        active_employees = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(Employee)
                    .where(
                        Employee.company_id == company_id,
                        Employee.employment_status != "terminated",
                    )
                )
            ).scalar_one()
        )
        if active_depts or active_teams or active_desigs or active_employees:
            raise ConflictError(
                "Cannot archive company while active departments, teams, "
                "designations, or non-terminated employees exist."
            )

        company.status = "archived"
        company.archived_at = datetime.now(UTC)
        company.version += 1
        await self.session.flush()
        await self.session.refresh(company)

        await record_audit_event(
            self.session,
            action="organization.company.archived",
            resource_type="company",
            resource_id=str(company.id),
            actor_id=actor_id,
            metadata={"code": company.code},
        )
        return company

    # ------------------------------------------------------------------
    # Departments
    # ------------------------------------------------------------------

    async def create_department(
        self, company_id: UUID, data: DepartmentCreateRequest, *, actor_id: UUID
    ) -> Department:
        company = await self._require_active_company(company_id)
        if data.parent_department_id is not None:
            await self._validate_parent_department(
                company_id=company.id,
                parent_id=data.parent_department_id,
                department_id=None,
            )
        if data.head_user_id is not None:
            await self._validate_internal_manager(data.head_user_id, company_id=company.id)

        dept = Department(
            company_id=company.id,
            code=data.code.strip().upper(),
            name=data.name.strip(),
            description=data.description.strip() if data.description else None,
            parent_department_id=data.parent_department_id,
            head_user_id=data.head_user_id,
            status="active",
            version=1,
        )
        try:
            async with self.session.begin_nested():
                self.session.add(dept)
                await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError(
                f"Department code '{dept.code}' already exists in this company."
            ) from exc

        await self.session.refresh(dept)
        await record_audit_event(
            self.session,
            action="organization.department.created",
            resource_type="department",
            resource_id=str(dept.id),
            actor_id=actor_id,
            metadata={"company_id": str(company.id), "code": dept.code},
        )
        return dept

    async def list_departments(
        self,
        company_id: UUID,
        *,
        page: int = 1,
        page_size: int = 25,
        status_filter: str | None = None,
        parent_department_id: UUID | None = None,
        q: str | None = None,
        sort: str | None = None,
    ) -> tuple[list[Department], int]:
        await self.get_company(company_id)
        base = select(Department).where(Department.company_id == company_id)
        if status_filter:
            base = base.where(Department.status == status_filter)
        if parent_department_id is not None:
            base = base.where(Department.parent_department_id == parent_department_id)
        if q:
            pattern = f"%{q.strip()}%"
            base = base.where(Department.name.ilike(pattern) | Department.code.ilike(pattern))

        total = int(
            (
                await self.session.execute(select(func.count()).select_from(base.subquery()))
            ).scalar_one()
        )
        stmt = _apply_sort(
            base,
            sort,
            {
                "name": Department.name,
                "code": Department.code,
                "status": Department.status,
                "created_at": Department.created_at,
            },
            Department.created_at,
        )
        items = list(
            (await self.session.execute(stmt.offset((page - 1) * page_size).limit(page_size)))
            .scalars()
            .all()
        )
        return items, total

    async def get_department(self, department_id: UUID) -> Department:
        dept = await self.session.get(Department, department_id)
        if dept is None:
            raise NotFoundError("Department not found.")
        return dept

    async def update_department(
        self, department_id: UUID, data: DepartmentUpdateRequest, *, actor_id: UUID
    ) -> Department:
        dept = await self.get_department(department_id)
        if dept.status == "archived":
            raise ConflictError("Archived departments cannot be modified.")
        self._check_version(dept.version, data.expected_version, "Department")

        if data.clear_parent_department:
            dept.parent_department_id = None
        elif data.parent_department_id is not None:
            await self._validate_parent_department(
                company_id=dept.company_id,
                parent_id=data.parent_department_id,
                department_id=dept.id,
            )
            dept.parent_department_id = data.parent_department_id

        if data.clear_head_user:
            dept.head_user_id = None
        elif data.head_user_id is not None:
            await self._validate_internal_manager(data.head_user_id, company_id=dept.company_id)
            dept.head_user_id = data.head_user_id

        if data.name is not None:
            dept.name = data.name.strip()
        if data.description is not None:
            dept.description = data.description.strip()
        if data.status is not None:
            dept.status = data.status

        dept.version += 1
        await self.session.flush()
        await self.session.refresh(dept)

        await record_audit_event(
            self.session,
            action="organization.department.updated",
            resource_type="department",
            resource_id=str(dept.id),
            actor_id=actor_id,
            metadata={"company_id": str(dept.company_id), "version": dept.version},
        )
        return dept

    async def archive_department(self, department_id: UUID, *, actor_id: UUID) -> Department:
        dept = await self.get_department(department_id)
        if dept.status == "archived":
            return dept

        active_children = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(Department)
                    .where(
                        Department.parent_department_id == dept.id,
                        Department.status != "archived",
                    )
                )
            ).scalar_one()
        )
        active_teams = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(Team)
                    .where(Team.department_id == dept.id, Team.status != "archived")
                )
            ).scalar_one()
        )
        active_assignments = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(EmployeeAssignment)
                    .where(
                        EmployeeAssignment.department_id == dept.id,
                        EmployeeAssignment.is_current.is_(True),
                    )
                )
            ).scalar_one()
        )
        if active_children or active_teams or active_assignments:
            raise ConflictError(
                "Cannot archive department while active child departments, "
                "teams, or current employee assignments exist."
            )

        dept.status = "archived"
        dept.archived_at = datetime.now(UTC)
        dept.version += 1
        await self.session.flush()
        await self.session.refresh(dept)

        await record_audit_event(
            self.session,
            action="organization.department.archived",
            resource_type="department",
            resource_id=str(dept.id),
            actor_id=actor_id,
            metadata={"company_id": str(dept.company_id), "code": dept.code},
        )
        return dept

    # ------------------------------------------------------------------
    # Teams
    # ------------------------------------------------------------------

    async def create_team(
        self, company_id: UUID, data: TeamCreateRequest, *, actor_id: UUID
    ) -> Team:
        company = await self._require_active_company(company_id)
        if data.department_id is not None:
            await self._validate_department_for_company(company.id, data.department_id)
        if data.manager_user_id is not None:
            await self._validate_internal_manager(data.manager_user_id, company_id=company.id)

        team = Team(
            company_id=company.id,
            department_id=data.department_id,
            code=data.code.strip().upper(),
            name=data.name.strip(),
            description=data.description.strip() if data.description else None,
            manager_user_id=data.manager_user_id,
            status="active",
            version=1,
        )
        try:
            async with self.session.begin_nested():
                self.session.add(team)
                await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError(f"Team code '{team.code}' already exists in this company.") from exc

        await self.session.refresh(team)
        await record_audit_event(
            self.session,
            action="organization.team.created",
            resource_type="team",
            resource_id=str(team.id),
            actor_id=actor_id,
            metadata={"company_id": str(company.id), "code": team.code},
        )
        return team

    async def list_teams(
        self,
        company_id: UUID,
        *,
        page: int = 1,
        page_size: int = 25,
        status_filter: str | None = None,
        department_id: UUID | None = None,
        q: str | None = None,
        sort: str | None = None,
    ) -> tuple[list[Team], int]:
        await self.get_company(company_id)
        base = select(Team).where(Team.company_id == company_id)
        if status_filter:
            base = base.where(Team.status == status_filter)
        if department_id is not None:
            base = base.where(Team.department_id == department_id)
        if q:
            pattern = f"%{q.strip()}%"
            base = base.where(Team.name.ilike(pattern) | Team.code.ilike(pattern))

        total = int(
            (
                await self.session.execute(select(func.count()).select_from(base.subquery()))
            ).scalar_one()
        )
        stmt = _apply_sort(
            base,
            sort,
            {
                "name": Team.name,
                "code": Team.code,
                "status": Team.status,
                "created_at": Team.created_at,
            },
            Team.created_at,
        )
        items = list(
            (await self.session.execute(stmt.offset((page - 1) * page_size).limit(page_size)))
            .scalars()
            .all()
        )
        return items, total

    async def get_team(self, team_id: UUID) -> Team:
        team = await self.session.get(Team, team_id)
        if team is None:
            raise NotFoundError("Team not found.")
        return team

    async def update_team(self, team_id: UUID, data: TeamUpdateRequest, *, actor_id: UUID) -> Team:
        team = await self.get_team(team_id)
        if team.status == "archived":
            raise ConflictError("Archived teams cannot be modified.")
        self._check_version(team.version, data.expected_version, "Team")

        if data.clear_department:
            team.department_id = None
        elif data.department_id is not None:
            await self._validate_department_for_company(team.company_id, data.department_id)
            team.department_id = data.department_id

        if data.clear_manager_user:
            team.manager_user_id = None
        elif data.manager_user_id is not None:
            await self._validate_internal_manager(data.manager_user_id, company_id=team.company_id)
            team.manager_user_id = data.manager_user_id

        if data.name is not None:
            team.name = data.name.strip()
        if data.description is not None:
            team.description = data.description.strip()
        if data.status is not None:
            team.status = data.status

        team.version += 1
        await self.session.flush()
        await self.session.refresh(team)

        await record_audit_event(
            self.session,
            action="organization.team.updated",
            resource_type="team",
            resource_id=str(team.id),
            actor_id=actor_id,
            metadata={"company_id": str(team.company_id), "version": team.version},
        )
        return team

    async def archive_team(self, team_id: UUID, *, actor_id: UUID) -> Team:
        team = await self.get_team(team_id)
        if team.status == "archived":
            return team
        active_assignments = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(EmployeeAssignment)
                    .where(
                        EmployeeAssignment.team_id == team.id,
                        EmployeeAssignment.is_current.is_(True),
                    )
                )
            ).scalar_one()
        )
        if active_assignments:
            raise ConflictError("Cannot archive team while current employee assignments exist.")
        team.status = "archived"
        team.archived_at = datetime.now(UTC)
        team.version += 1
        await self.session.flush()
        await self.session.refresh(team)

        await record_audit_event(
            self.session,
            action="organization.team.archived",
            resource_type="team",
            resource_id=str(team.id),
            actor_id=actor_id,
            metadata={"company_id": str(team.company_id), "code": team.code},
        )
        return team

    # ------------------------------------------------------------------
    # Designations
    # ------------------------------------------------------------------

    async def create_designation(
        self, company_id: UUID, data: DesignationCreateRequest, *, actor_id: UUID
    ) -> Designation:
        company = await self._require_active_company(company_id)
        desig = Designation(
            company_id=company.id,
            code=data.code.strip().upper(),
            name=data.name.strip(),
            description=data.description.strip() if data.description else None,
            level=data.level,
            rank_metadata=data.rank_metadata,
            status="active",
            version=1,
        )
        try:
            async with self.session.begin_nested():
                self.session.add(desig)
                await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError(
                f"Designation code '{desig.code}' already exists in this company."
            ) from exc

        await self.session.refresh(desig)
        await record_audit_event(
            self.session,
            action="organization.designation.created",
            resource_type="designation",
            resource_id=str(desig.id),
            actor_id=actor_id,
            metadata={"company_id": str(company.id), "code": desig.code},
        )
        return desig

    async def list_designations(
        self,
        company_id: UUID,
        *,
        page: int = 1,
        page_size: int = 25,
        status_filter: str | None = None,
        level: int | None = None,
        q: str | None = None,
        sort: str | None = None,
    ) -> tuple[list[Designation], int]:
        await self.get_company(company_id)
        base = select(Designation).where(Designation.company_id == company_id)
        if status_filter:
            base = base.where(Designation.status == status_filter)
        if level is not None:
            base = base.where(Designation.level == level)
        if q:
            pattern = f"%{q.strip()}%"
            base = base.where(Designation.name.ilike(pattern) | Designation.code.ilike(pattern))

        total = int(
            (
                await self.session.execute(select(func.count()).select_from(base.subquery()))
            ).scalar_one()
        )
        stmt = _apply_sort(
            base,
            sort,
            {
                "name": Designation.name,
                "code": Designation.code,
                "level": Designation.level,
                "status": Designation.status,
                "created_at": Designation.created_at,
            },
            Designation.created_at,
        )
        items = list(
            (await self.session.execute(stmt.offset((page - 1) * page_size).limit(page_size)))
            .scalars()
            .all()
        )
        return items, total

    async def get_designation(self, designation_id: UUID) -> Designation:
        desig = await self.session.get(Designation, designation_id)
        if desig is None:
            raise NotFoundError("Designation not found.")
        return desig

    async def update_designation(
        self, designation_id: UUID, data: DesignationUpdateRequest, *, actor_id: UUID
    ) -> Designation:
        desig = await self.get_designation(designation_id)
        if desig.status == "archived":
            raise ConflictError("Archived designations cannot be modified.")
        self._check_version(desig.version, data.expected_version, "Designation")

        if data.name is not None:
            desig.name = data.name.strip()
        if data.description is not None:
            desig.description = data.description.strip()
        if data.level is not None:
            desig.level = data.level
        if data.rank_metadata is not None:
            desig.rank_metadata = data.rank_metadata
        if data.status is not None:
            desig.status = data.status

        desig.version += 1
        await self.session.flush()
        await self.session.refresh(desig)

        await record_audit_event(
            self.session,
            action="organization.designation.updated",
            resource_type="designation",
            resource_id=str(desig.id),
            actor_id=actor_id,
            metadata={"company_id": str(desig.company_id), "version": desig.version},
        )
        return desig

    async def archive_designation(self, designation_id: UUID, *, actor_id: UUID) -> Designation:
        desig = await self.get_designation(designation_id)
        if desig.status == "archived":
            return desig
        active_assignments = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(EmployeeAssignment)
                    .where(
                        EmployeeAssignment.designation_id == desig.id,
                        EmployeeAssignment.is_current.is_(True),
                    )
                )
            ).scalar_one()
        )
        if active_assignments:
            raise ConflictError(
                "Cannot archive designation while current employee assignments exist."
            )
        desig.status = "archived"
        desig.archived_at = datetime.now(UTC)
        desig.version += 1
        await self.session.flush()
        await self.session.refresh(desig)

        await record_audit_event(
            self.session,
            action="organization.designation.archived",
            resource_type="designation",
            resource_id=str(desig.id),
            actor_id=actor_id,
            metadata={"company_id": str(desig.company_id), "code": desig.code},
        )
        return desig

    # ------------------------------------------------------------------
    # Organization Structure Hierarchy
    # ------------------------------------------------------------------

    async def get_company_structure(
        self, company_id: UUID, *, include_archived: bool = False
    ) -> CompanyStructureResponse:
        company = await self.get_company(company_id)

        dept_stmt = select(Department).where(Department.company_id == company_id)
        team_stmt = select(Team).where(Team.company_id == company_id)
        desig_stmt = (
            select(func.count())
            .select_from(Designation)
            .where(Designation.company_id == company_id)
        )
        if not include_archived:
            dept_stmt = dept_stmt.where(Department.status != "archived")
            team_stmt = team_stmt.where(Team.status != "archived")
            desig_stmt = desig_stmt.where(Designation.status != "archived")

        departments = list(
            (await self.session.execute(dept_stmt.order_by(Department.name))).scalars().all()
        )
        teams = list((await self.session.execute(team_stmt.order_by(Team.name))).scalars().all())
        designations_count = int((await self.session.execute(desig_stmt)).scalar_one())

        # Bulk-load manager / head user summaries in a single query
        user_ids: set[UUID] = set()
        for d in departments:
            if d.head_user_id:
                user_ids.add(d.head_user_id)
        for t in teams:
            if t.manager_user_id:
                user_ids.add(t.manager_user_id)

        managers_by_id: dict[UUID, ManagerSummary] = {}
        if user_ids:
            users = (
                (await self.session.execute(select(User).where(User.id.in_(user_ids))))
                .scalars()
                .all()
            )
            managers_by_id = {
                u.id: ManagerSummary(user_id=u.id, email=u.email, full_name=u.full_name)
                for u in users
            }

        teams_by_dept: dict[UUID, list[TeamNodeResponse]] = defaultdict(list)
        unassigned_teams: list[TeamNodeResponse] = []
        for t in teams:
            node = TeamNodeResponse(
                id=t.id,
                code=t.code,
                name=t.name,
                status=t.status,
                manager=managers_by_id.get(t.manager_user_id) if t.manager_user_id else None,
            )
            if t.department_id is not None:
                teams_by_dept[t.department_id].append(node)
            else:
                unassigned_teams.append(node)

        nodes_by_id: dict[UUID, DepartmentTreeNode] = {
            d.id: DepartmentTreeNode(
                id=d.id,
                code=d.code,
                name=d.name,
                description=d.description,
                status=d.status,
                parent_department_id=d.parent_department_id,
                head=managers_by_id.get(d.head_user_id) if d.head_user_id else None,
                teams=teams_by_dept.get(d.id, []),
                children=[],
            )
            for d in departments
        }

        roots: list[DepartmentTreeNode] = []
        for d in departments:
            dept_node = nodes_by_id[d.id]
            if d.parent_department_id and d.parent_department_id in nodes_by_id:
                nodes_by_id[d.parent_department_id].children.append(dept_node)
            else:
                roots.append(dept_node)

        return CompanyStructureResponse(
            company=CompanyResponse.model_validate(company),
            departments=roots,
            unassigned_teams=unassigned_teams,
            designations_count=designations_count,
        )

    # ------------------------------------------------------------------
    # Validation Helpers
    # ------------------------------------------------------------------

    async def _require_active_company(self, company_id: UUID) -> Company:
        company = await self.get_company(company_id)
        if company.status == "archived":
            raise ConflictError("Cannot create or assign records under an archived company.")
        return company

    async def _validate_department_for_company(
        self, company_id: UUID, department_id: UUID
    ) -> Department:
        dept = await self.session.get(Department, department_id)
        if dept is None:
            raise NotFoundError("Department not found.")
        if dept.company_id != company_id:
            raise AppError(
                "CROSS_COMPANY_RELATIONSHIP",
                "Department does not belong to the specified company.",
            )
        if dept.status == "archived":
            raise ConflictError("Archived departments cannot be used for new assignments.")
        return dept

    async def _validate_parent_department(
        self,
        *,
        company_id: UUID,
        parent_id: UUID,
        department_id: UUID | None,
    ) -> None:
        if department_id is not None and parent_id == department_id:
            raise AppError(
                "CIRCULAR_DEPARTMENT_HIERARCHY",
                "A department cannot be its own parent.",
            )
        parent = await self._validate_department_for_company(company_id, parent_id)

        # Walk ancestor chain to prevent multi-hop circular hierarchy (A -> B -> C -> A)
        if department_id is not None:
            visited: set[UUID] = {department_id, parent.id}
            cursor_parent_id = parent.parent_department_id
            while cursor_parent_id is not None:
                if cursor_parent_id in visited:
                    raise AppError(
                        "CIRCULAR_DEPARTMENT_HIERARCHY",
                        "Updating parent department would introduce a circular hierarchy.",
                    )
                visited.add(cursor_parent_id)
                ancestor = await self.session.get(Department, cursor_parent_id)
                if ancestor is None:
                    break
                cursor_parent_id = ancestor.parent_department_id

    async def _validate_internal_manager(self, user_id: UUID, *, company_id: UUID) -> User:
        """Validate manager/head user is an active internal user with an active employee record
        in the specified company (Phase 2B HR integration).
        """
        user = await self.session.get(User, user_id)
        if (
            user is None
            or user.deleted_at is not None
            or not user.is_active
            or user.status != "active"
        ):
            raise AppError("INVALID_MANAGER", "Specified manager/head user is not active.")
        if user.account_type != "internal":
            raise AppError(
                "INVALID_MANAGER",
                "Only internal ERP users can be assigned as department heads or team managers.",
            )
        employee = (
            await self.session.execute(
                select(Employee).where(
                    Employee.user_id == user_id,
                    Employee.company_id == company_id,
                    Employee.employment_status == "active",
                )
            )
        ).scalar_one_or_none()
        if employee is None:
            raise AppError(
                "INVALID_MANAGER",
                "Manager/head must hold an active employee record in this company.",
            )
        return user

    @staticmethod
    def _check_version(
        current_version: int, expected_version: int | None, entity_name: str
    ) -> None:
        if expected_version is not None and expected_version != current_version:
            raise ConflictError(
                f"{entity_name} has been modified concurrently "
                f"(expected version {expected_version}, current version {current_version})."
            )
