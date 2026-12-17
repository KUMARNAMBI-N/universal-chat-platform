"""Business logic and integrity rules for Module 1 — Organization Management."""

from collections import defaultdict
from copy import deepcopy
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Select, asc, desc, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.modules.audit.service import record_audit_event
from app.modules.hr.models import Employee, EmployeeAssignment
from app.modules.identity.models import User
from app.modules.organization.models import (
    Branch,
    Company,
    Department,
    Designation,
    OrganizationHistory,
    OrganizationSettings,
    OrganizationSettingsHistory,
    Team,
    TeamMembership,
)
from app.modules.organization.schemas import (
    BranchCreateRequest,
    BranchResponse,
    BranchStructureResponse,
    BranchTreeNode,
    BranchUpdateRequest,
    CompanyCreateRequest,
    CompanyHierarchyNode,
    CompanyResponse,
    CompanyStructureResponse,
    CompanyUpdateRequest,
    DepartmentCreateRequest,
    DepartmentTreeNode,
    DepartmentUpdateRequest,
    DesignationCreateRequest,
    DesignationTreeNode,
    DesignationUpdateRequest,
    EffectiveOrganizationSettingsResponse,
    EmployeePlacementSummary,
    ManagerSummary,
    OrganizationSettingsPayload,
    OrganizationSettingsResponse,
    OrganizationSettingsUpdateRequest,
    OrgStructureSearchItem,
    SettingsScopeRef,
    SettingsScopeType,
    SettingsSourceType,
    TeamCreateRequest,
    TeamMemberAddRequest,
    TeamMemberRemoveRequest,
    TeamNodeResponse,
    TeamUpdateRequest,
)


def _collect_valid_settings_paths(data: dict[str, Any], prefix: str = "") -> set[str]:
    paths: set[str] = set()
    for key, val in data.items():
        full = f"{prefix}.{key}" if prefix else key
        paths.add(full)
        if isinstance(val, dict):
            paths.update(_collect_valid_settings_paths(val, full))
    return paths


_DEFAULT_SETTINGS_DICT: dict[str, Any] = OrganizationSettingsPayload().model_dump(mode="json")
_VALID_SETTINGS_PATHS: frozenset[str] = frozenset(
    _collect_valid_settings_paths(_DEFAULT_SETTINGS_DICT)
)


def _init_sources(data: dict[str, Any], prefix: str = "") -> dict[str, SettingsSourceType]:
    sources: dict[str, SettingsSourceType] = {}
    for key, val in data.items():
        full = f"{prefix}.{key}" if prefix else key
        if isinstance(val, dict):
            sources.update(_init_sources(val, full))
        else:
            sources[full] = "default"
    return sources


def _deep_merge_settings(
    base: dict[str, Any],
    overrides: dict[str, Any],
    *,
    source: SettingsSourceType | None = None,
    sources: dict[str, SettingsSourceType] | None = None,
    prefix: str = "",
) -> dict[str, Any]:
    """Return a new dict merging overrides into base without mutating either input."""
    result = deepcopy(base)
    for key, val in overrides.items():
        full = f"{prefix}.{key}" if prefix else key
        if isinstance(val, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge_settings(
                result[key], val, source=source, sources=sources, prefix=full
            )
        else:
            result[key] = deepcopy(val)
            if sources is not None and source is not None:
                if isinstance(val, dict):
                    for leaf_key in _init_sources(val, full):
                        sources[leaf_key] = source
                else:
                    sources[full] = source
    return result


def _apply_reset_fields(stored: dict[str, Any], reset_fields: list[str]) -> dict[str, Any]:
    """Remove specified dot-path overrides from stored settings without mutating input."""
    result = deepcopy(stored)
    for path in reset_fields:
        clean_path = path.strip()
        if clean_path not in _VALID_SETTINGS_PATHS:
            raise AppError(
                "INVALID_RESET_FIELD",
                f"Unknown settings reset path '{clean_path}'.",
            )
        parts = clean_path.split(".")
        stack: list[tuple[dict[str, Any], str]] = []
        cursor: Any = result
        found = True
        for part in parts[:-1]:
            if isinstance(cursor, dict) and part in cursor:
                stack.append((cursor, part))
                cursor = cursor[part]
            else:
                found = False
                break
        if found and isinstance(cursor, dict) and parts[-1] in cursor:
            del cursor[parts[-1]]
            # Prune empty intermediate dicts so omitted sub-objects stay clean
            for parent_dict, key in reversed(stack):
                if isinstance(parent_dict.get(key), dict) and not parent_dict[key]:
                    del parent_dict[key]
    return result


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
    """Internal ERP organization structure service (companies, branches, departments, teams,
    designations, team memberships, versioned settings, and structure engine).
    """

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ------------------------------------------------------------------
    # Companies
    # ------------------------------------------------------------------

    async def create_company(self, data: CompanyCreateRequest, *, actor_id: UUID) -> Company:
        if data.parent_company_id is not None:
            await self._validate_parent_company(parent_id=data.parent_company_id, company_id=None)

        company = Company(
            code=data.code.strip().upper(),
            name=data.name.strip(),
            display_name=data.display_name.strip() if data.display_name else None,
            legal_name=data.legal_name.strip(),
            parent_company_id=data.parent_company_id,
            registration_number=(
                data.registration_number.strip() if data.registration_number else None
            ),
            tax_metadata=data.tax_metadata,
            email=data.email.strip().lower() if data.email else None,
            phone=data.phone.strip() if data.phone else None,
            website=data.website.strip() if data.website else None,
            logo_metadata=data.logo_metadata,
            address=data.address.strip() if data.address else None,
            billing_address=(
                data.billing_address.model_dump(mode="json") if data.billing_address else {}
            ),
            business_info=(
                data.business_info.model_dump(mode="json") if data.business_info else {}
            ),
            fiscal_year_config=(
                data.fiscal_year_config.model_dump(mode="json") if data.fiscal_year_config else {}
            ),
            business_calendar_config=(
                data.business_calendar_config.model_dump(mode="json")
                if data.business_calendar_config
                else {}
            ),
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
        await self._record_history(
            company_id=company.id,
            entity_type="company",
            entity_id=company.id,
            event_type="created",
            actor_id=actor_id,
            new_values={"code": company.code, "name": company.name, "status": company.status},
        )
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
        parent_company_id: UUID | None = None,
        country: str | None = None,
        q: str | None = None,
        sort: str | None = None,
    ) -> tuple[list[Company], int]:
        base = select(Company)
        if status_filter:
            base = base.where(Company.status == status_filter)
        if parent_company_id is not None:
            base = base.where(Company.parent_company_id == parent_company_id)
        if country:
            base = base.where(Company.country.ilike(country.strip()))
        if q:
            pattern = f"%{q.strip()}%"
            base = base.where(
                Company.name.ilike(pattern)
                | Company.display_name.ilike(pattern)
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

        prev_snapshot: dict[str, Any] = {}
        new_snapshot: dict[str, Any] = {}

        if data.clear_parent_company:
            prev_snapshot["parent_company_id"] = (
                str(company.parent_company_id) if company.parent_company_id else None
            )
            company.parent_company_id = None
            new_snapshot["parent_company_id"] = None
        elif data.parent_company_id is not None:
            await self._validate_parent_company(
                parent_id=data.parent_company_id, company_id=company.id
            )
            prev_snapshot["parent_company_id"] = (
                str(company.parent_company_id) if company.parent_company_id else None
            )
            company.parent_company_id = data.parent_company_id
            new_snapshot["parent_company_id"] = str(data.parent_company_id)

        structured_fields = {
            "billing_address",
            "business_info",
            "fiscal_year_config",
            "business_calendar_config",
        }
        updates = data.model_dump(
            exclude_unset=True,
            exclude={"expected_version", "parent_company_id", "clear_parent_company"},
            mode="json",
        )
        for field, value in updates.items():
            prev_snapshot[field] = getattr(company, field)
            if isinstance(value, str):
                value = value.strip()
                if field == "currency":
                    value = value.upper()
                elif field == "email":
                    value = value.lower()
            elif field in structured_fields and value is None:
                value = {}
            setattr(company, field, value)
            new_snapshot[field] = value

        company.version += 1

        try:
            async with self.session.begin_nested():
                await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Company update violates uniqueness constraints.") from exc

        await self.session.refresh(company)
        await self._record_history(
            company_id=company.id,
            entity_type="company",
            entity_id=company.id,
            event_type="updated",
            actor_id=actor_id,
            previous_values={"fields": sorted(prev_snapshot.keys())},
            new_values={"fields": sorted(new_snapshot.keys()), "version": company.version},
        )
        await record_audit_event(
            self.session,
            action="organization.company.updated",
            resource_type="company",
            resource_id=str(company.id),
            actor_id=actor_id,
            metadata={"updated_fields": sorted(new_snapshot.keys()), "version": company.version},
        )
        return company

    async def activate_company(
        self, company_id: UUID, *, actor_id: UUID, reason: str | None = None
    ) -> Company:
        company = await self.get_company(company_id)
        if company.status == "archived":
            raise ConflictError("Archived companies must be restored before activation.")
        if company.status == "active":
            return company

        prev_status = company.status
        company.status = "active"
        company.suspended_at = None
        company.deactivated_at = None
        company.version += 1
        await self.session.flush()
        await self.session.refresh(company)

        await self._record_history(
            company_id=company.id,
            entity_type="company",
            entity_id=company.id,
            event_type="activated",
            actor_id=actor_id,
            previous_values={"status": prev_status},
            new_values={"status": "active"},
            reason=reason,
        )
        await record_audit_event(
            self.session,
            action="organization.company.activated",
            resource_type="company",
            resource_id=str(company.id),
            actor_id=actor_id,
            metadata={"code": company.code, "previous_status": prev_status},
        )
        return company

    async def suspend_company(
        self, company_id: UUID, *, actor_id: UUID, reason: str | None = None
    ) -> Company:
        company = await self.get_company(company_id)
        if company.status == "archived":
            raise ConflictError("Archived companies cannot be suspended.")
        if company.status == "suspended":
            return company

        prev_status = company.status
        company.status = "suspended"
        company.suspended_at = datetime.now(UTC)
        company.version += 1
        await self.session.flush()
        await self.session.refresh(company)

        await self._record_history(
            company_id=company.id,
            entity_type="company",
            entity_id=company.id,
            event_type="suspended",
            actor_id=actor_id,
            previous_values={"status": prev_status},
            new_values={"status": "suspended"},
            reason=reason,
        )
        await record_audit_event(
            self.session,
            action="organization.company.suspended",
            resource_type="company",
            resource_id=str(company.id),
            actor_id=actor_id,
            metadata={"code": company.code, "previous_status": prev_status},
        )
        return company

    async def deactivate_company(
        self, company_id: UUID, *, actor_id: UUID, reason: str | None = None
    ) -> Company:
        company = await self.get_company(company_id)
        if company.status == "archived":
            raise ConflictError("Archived companies cannot be deactivated.")
        if company.status == "deactivated":
            return company

        prev_status = company.status
        company.status = "deactivated"
        company.deactivated_at = datetime.now(UTC)
        company.version += 1
        await self.session.flush()
        await self.session.refresh(company)

        await self._record_history(
            company_id=company.id,
            entity_type="company",
            entity_id=company.id,
            event_type="deactivated",
            actor_id=actor_id,
            previous_values={"status": prev_status},
            new_values={"status": "deactivated"},
            reason=reason,
        )
        await record_audit_event(
            self.session,
            action="organization.company.deactivated",
            resource_type="company",
            resource_id=str(company.id),
            actor_id=actor_id,
            metadata={"code": company.code, "previous_status": prev_status},
        )
        return company

    async def archive_company(
        self, company_id: UUID, *, actor_id: UUID, reason: str | None = None
    ) -> Company:
        company = await self.get_company(company_id)
        if company.status == "archived":
            return company

        active_subs = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(Company)
                    .where(Company.parent_company_id == company_id, Company.status != "archived")
                )
            ).scalar_one()
        )
        active_branches = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(Branch)
                    .where(Branch.company_id == company_id, Branch.status != "archived")
                )
            ).scalar_one()
        )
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
        if (
            active_subs
            or active_branches
            or active_depts
            or active_teams
            or active_desigs
            or active_employees
        ):
            raise ConflictError(
                "Cannot archive company while active subsidiaries, branches, departments, "
                "teams, designations, or non-terminated employees exist."
            )

        prev_status = company.status
        company.status = "archived"
        company.archived_at = datetime.now(UTC)
        company.version += 1
        await self.session.flush()
        await self.session.refresh(company)

        await self._record_history(
            company_id=company.id,
            entity_type="company",
            entity_id=company.id,
            event_type="archived",
            actor_id=actor_id,
            previous_values={"status": prev_status},
            new_values={"status": "archived"},
            reason=reason,
        )
        await record_audit_event(
            self.session,
            action="organization.company.archived",
            resource_type="company",
            resource_id=str(company.id),
            actor_id=actor_id,
            metadata={"code": company.code},
        )
        return company

    async def restore_company(
        self, company_id: UUID, *, actor_id: UUID, reason: str | None = None
    ) -> Company:
        company = await self.get_company(company_id)
        if company.status != "archived":
            raise ConflictError("Only archived companies can be restored.")
        if company.parent_company_id is not None:
            parent = await self.session.get(Company, company.parent_company_id)
            if parent is not None and parent.status != "active":
                raise ConflictError(
                    "Cannot restore subsidiary while its parent company is not active."
                )

        company.status = "active"
        company.archived_at = None
        company.suspended_at = None
        company.deactivated_at = None
        company.version += 1
        await self.session.flush()
        await self.session.refresh(company)

        await self._record_history(
            company_id=company.id,
            entity_type="company",
            entity_id=company.id,
            event_type="restored",
            actor_id=actor_id,
            previous_values={"status": "archived"},
            new_values={"status": "active"},
            reason=reason,
        )
        await record_audit_event(
            self.session,
            action="organization.company.restored",
            resource_type="company",
            resource_id=str(company.id),
            actor_id=actor_id,
            metadata={"code": company.code},
        )
        return company

    async def get_company_hierarchy(
        self, *, include_archived: bool = False
    ) -> list[CompanyHierarchyNode]:
        stmt = select(Company).order_by(Company.name)
        if not include_archived:
            stmt = stmt.where(Company.status != "archived")
        companies = list((await self.session.execute(stmt)).scalars().all())
        nodes = {
            c.id: CompanyHierarchyNode(
                id=c.id,
                code=c.code,
                name=c.name,
                status=c.status,
                parent_company_id=c.parent_company_id,
                subsidiaries=[],
            )
            for c in companies
        }
        roots: list[CompanyHierarchyNode] = []
        for c in companies:
            node = nodes[c.id]
            if c.parent_company_id and c.parent_company_id in nodes:
                nodes[c.parent_company_id].subsidiaries.append(node)
            else:
                roots.append(node)
        return roots

    # ------------------------------------------------------------------
    # Branches
    # ------------------------------------------------------------------

    async def create_branch(
        self, company_id: UUID, data: BranchCreateRequest, *, actor_id: UUID
    ) -> Branch:
        company = await self._require_active_company(company_id)
        if data.parent_branch_id is not None:
            await self._validate_parent_branch(
                company_id=company.id, parent_id=data.parent_branch_id, branch_id=None
            )
        if data.manager_user_id is not None:
            await self._validate_internal_manager(data.manager_user_id, company_id=company.id)
        if data.is_headquarters:
            await self._ensure_single_headquarters(company.id, exclude_branch_id=None)

        branch = Branch(
            company_id=company.id,
            parent_branch_id=data.parent_branch_id,
            code=data.code.strip().upper(),
            name=data.name.strip(),
            branch_type=data.branch_type,
            address=data.address.strip() if data.address else None,
            country=data.country.strip() if data.country else None,
            state=data.state.strip() if data.state else None,
            city=data.city.strip() if data.city else None,
            postal_code=data.postal_code.strip() if data.postal_code else None,
            email=data.email.strip().lower() if data.email else None,
            phone=data.phone.strip() if data.phone else None,
            manager_user_id=data.manager_user_id,
            is_headquarters=data.is_headquarters,
            status="active",
            version=1,
            created_by=actor_id,
        )
        try:
            async with self.session.begin_nested():
                self.session.add(branch)
                await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError(
                f"Branch code '{branch.code}' already exists in this company."
            ) from exc

        await self.session.refresh(branch)
        await self._record_history(
            company_id=company.id,
            entity_type="branch",
            entity_id=branch.id,
            event_type="created",
            actor_id=actor_id,
            new_values={
                "code": branch.code,
                "name": branch.name,
                "branch_type": branch.branch_type,
                "is_headquarters": branch.is_headquarters,
            },
        )
        await record_audit_event(
            self.session,
            action="organization.branch.created",
            resource_type="branch",
            resource_id=str(branch.id),
            actor_id=actor_id,
            metadata={"company_id": str(company.id), "code": branch.code},
        )
        return branch

    async def list_branches(
        self,
        company_id: UUID,
        *,
        page: int = 1,
        page_size: int = 25,
        status_filter: str | None = None,
        branch_type: str | None = None,
        parent_branch_id: UUID | None = None,
        q: str | None = None,
        sort: str | None = None,
    ) -> tuple[list[Branch], int]:
        await self.get_company(company_id)
        base = select(Branch).where(Branch.company_id == company_id)
        if status_filter:
            base = base.where(Branch.status == status_filter)
        if branch_type:
            base = base.where(Branch.branch_type == branch_type)
        if parent_branch_id is not None:
            base = base.where(Branch.parent_branch_id == parent_branch_id)
        if q:
            pattern = f"%{q.strip()}%"
            base = base.where(
                Branch.name.ilike(pattern) | Branch.code.ilike(pattern) | Branch.city.ilike(pattern)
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
                "name": Branch.name,
                "code": Branch.code,
                "branch_type": Branch.branch_type,
                "status": Branch.status,
                "created_at": Branch.created_at,
            },
            Branch.created_at,
        )
        items = list(
            (await self.session.execute(stmt.offset((page - 1) * page_size).limit(page_size)))
            .scalars()
            .all()
        )
        return items, total

    async def get_branch(self, branch_id: UUID) -> Branch:
        branch = await self.session.get(Branch, branch_id)
        if branch is None:
            raise NotFoundError("Branch not found.")
        return branch

    async def update_branch(
        self, branch_id: UUID, data: BranchUpdateRequest, *, actor_id: UUID
    ) -> Branch:
        branch = await self.get_branch(branch_id)
        if branch.status == "archived":
            raise ConflictError("Archived branches cannot be modified.")
        self._check_version(branch.version, data.expected_version, "Branch")

        if data.clear_parent_branch:
            branch.parent_branch_id = None
        elif data.parent_branch_id is not None:
            await self._validate_parent_branch(
                company_id=branch.company_id, parent_id=data.parent_branch_id, branch_id=branch.id
            )
            branch.parent_branch_id = data.parent_branch_id

        if data.clear_manager_user:
            branch.manager_user_id = None
        elif data.manager_user_id is not None:
            await self._validate_internal_manager(
                data.manager_user_id, company_id=branch.company_id
            )
            branch.manager_user_id = data.manager_user_id

        if data.is_headquarters is True and not branch.is_headquarters:
            await self._ensure_single_headquarters(branch.company_id, exclude_branch_id=branch.id)

        updates = data.model_dump(
            exclude_unset=True,
            exclude={
                "expected_version",
                "parent_branch_id",
                "clear_parent_branch",
                "manager_user_id",
                "clear_manager_user",
            },
        )
        for field, value in updates.items():
            if isinstance(value, str):
                value = value.strip()
                if field == "email":
                    value = value.lower()
            setattr(branch, field, value)

        branch.version += 1
        await self.session.flush()
        await self.session.refresh(branch)

        await self._record_history(
            company_id=branch.company_id,
            entity_type="branch",
            entity_id=branch.id,
            event_type="updated",
            actor_id=actor_id,
            new_values={"updated_fields": sorted(updates.keys()), "version": branch.version},
        )
        await record_audit_event(
            self.session,
            action="organization.branch.updated",
            resource_type="branch",
            resource_id=str(branch.id),
            actor_id=actor_id,
            metadata={"company_id": str(branch.company_id), "version": branch.version},
        )
        return branch

    async def activate_branch(
        self, branch_id: UUID, *, actor_id: UUID, reason: str | None = None
    ) -> Branch:
        branch = await self.get_branch(branch_id)
        if branch.status == "archived":
            raise ConflictError("Archived branches cannot be activated.")
        if branch.status == "active":
            return branch
        await self._require_active_company(branch.company_id)
        if branch.parent_branch_id is not None:
            await self._validate_branch_for_company(branch.company_id, branch.parent_branch_id)

        prev = branch.status
        branch.status = "active"
        branch.version += 1
        await self.session.flush()
        await self.session.refresh(branch)

        await self._record_history(
            company_id=branch.company_id,
            entity_type="branch",
            entity_id=branch.id,
            event_type="activated",
            actor_id=actor_id,
            previous_values={"status": prev},
            new_values={"status": "active"},
            reason=reason,
        )
        await record_audit_event(
            self.session,
            action="organization.branch.activated",
            resource_type="branch",
            resource_id=str(branch.id),
            actor_id=actor_id,
            metadata={"company_id": str(branch.company_id), "code": branch.code},
        )
        return branch

    async def suspend_branch(
        self, branch_id: UUID, *, actor_id: UUID, reason: str | None = None
    ) -> Branch:
        branch = await self.get_branch(branch_id)
        if branch.status == "archived":
            raise ConflictError("Archived branches cannot be suspended.")
        if branch.status == "suspended":
            return branch

        prev = branch.status
        branch.status = "suspended"
        branch.version += 1
        await self.session.flush()
        await self.session.refresh(branch)

        await self._record_history(
            company_id=branch.company_id,
            entity_type="branch",
            entity_id=branch.id,
            event_type="suspended",
            actor_id=actor_id,
            previous_values={"status": prev},
            new_values={"status": "suspended"},
            reason=reason,
        )
        await record_audit_event(
            self.session,
            action="organization.branch.suspended",
            resource_type="branch",
            resource_id=str(branch.id),
            actor_id=actor_id,
            metadata={"company_id": str(branch.company_id), "code": branch.code},
        )
        return branch

    async def archive_branch(
        self, branch_id: UUID, *, actor_id: UUID, reason: str | None = None
    ) -> Branch:
        branch = await self.get_branch(branch_id)
        if branch.status == "archived":
            return branch

        active_children = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(Branch)
                    .where(Branch.parent_branch_id == branch.id, Branch.status != "archived")
                )
            ).scalar_one()
        )
        active_depts = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(Department)
                    .where(Department.branch_id == branch.id, Department.status != "archived")
                )
            ).scalar_one()
        )
        active_teams = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(Team)
                    .where(Team.branch_id == branch.id, Team.status != "archived")
                )
            ).scalar_one()
        )
        if active_children or active_depts or active_teams:
            raise ConflictError(
                "Cannot archive branch while active child branches, departments, or teams exist."
            )

        prev = branch.status
        branch.status = "archived"
        branch.archived_at = datetime.now(UTC)
        branch.version += 1
        await self.session.flush()
        await self.session.refresh(branch)

        await self._record_history(
            company_id=branch.company_id,
            entity_type="branch",
            entity_id=branch.id,
            event_type="archived",
            actor_id=actor_id,
            previous_values={"status": prev},
            new_values={"status": "archived"},
            reason=reason,
        )
        await record_audit_event(
            self.session,
            action="organization.branch.archived",
            resource_type="branch",
            resource_id=str(branch.id),
            actor_id=actor_id,
            metadata={"company_id": str(branch.company_id), "code": branch.code},
        )
        return branch

    async def get_branch_hierarchy(
        self, company_id: UUID, *, include_archived: bool = False
    ) -> list[BranchTreeNode]:
        await self.get_company(company_id)
        stmt = select(Branch).where(Branch.company_id == company_id).order_by(Branch.name)
        if not include_archived:
            stmt = stmt.where(Branch.status != "archived")
        branches = list((await self.session.execute(stmt)).scalars().all())
        managers = await self._load_manager_summaries(
            {b.manager_user_id for b in branches if b.manager_user_id}
        )
        return self._build_branch_tree(branches, managers)

    # ------------------------------------------------------------------
    # Departments
    # ------------------------------------------------------------------

    async def create_department(
        self, company_id: UUID, data: DepartmentCreateRequest, *, actor_id: UUID
    ) -> Department:
        company = await self._require_active_company(company_id)
        if data.branch_id is not None:
            await self._validate_branch_for_company(company.id, data.branch_id)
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
            branch_id=data.branch_id,
            code=data.code.strip().upper(),
            name=data.name.strip(),
            description=data.description.strip() if data.description else None,
            location=data.location.strip() if data.location else None,
            budget_metadata=(
                data.budget_metadata.model_dump(mode="json") if data.budget_metadata else {}
            ),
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
        await self._record_history(
            company_id=company.id,
            entity_type="department",
            entity_id=dept.id,
            event_type="created",
            actor_id=actor_id,
            new_values={"code": dept.code, "name": dept.name, "status": dept.status},
        )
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
        branch_id: UUID | None = None,
        parent_department_id: UUID | None = None,
        q: str | None = None,
        sort: str | None = None,
    ) -> tuple[list[Department], int]:
        await self.get_company(company_id)
        base = select(Department).where(Department.company_id == company_id)
        if status_filter:
            base = base.where(Department.status == status_filter)
        if branch_id is not None:
            base = base.where(Department.branch_id == branch_id)
        if parent_department_id is not None:
            base = base.where(Department.parent_department_id == parent_department_id)
        if q:
            pattern = f"%{q.strip()}%"
            base = base.where(
                Department.name.ilike(pattern)
                | Department.code.ilike(pattern)
                | Department.location.ilike(pattern)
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

        if data.clear_branch:
            dept.branch_id = None
        elif data.branch_id is not None:
            await self._validate_branch_for_company(dept.company_id, data.branch_id)
            dept.branch_id = data.branch_id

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
        if data.location is not None:
            dept.location = data.location.strip()
        if data.budget_metadata is not None:
            dept.budget_metadata = data.budget_metadata.model_dump(mode="json")
        if data.status is not None:
            dept.status = data.status

        dept.version += 1
        await self.session.flush()
        await self.session.refresh(dept)

        await self._record_history(
            company_id=dept.company_id,
            entity_type="department",
            entity_id=dept.id,
            event_type="updated",
            actor_id=actor_id,
            new_values={"version": dept.version, "status": dept.status},
        )
        await record_audit_event(
            self.session,
            action="organization.department.updated",
            resource_type="department",
            resource_id=str(dept.id),
            actor_id=actor_id,
            metadata={"company_id": str(dept.company_id), "version": dept.version},
        )
        return dept

    async def activate_department(
        self, department_id: UUID, *, actor_id: UUID, reason: str | None = None
    ) -> Department:
        dept = await self.get_department(department_id)
        if dept.status == "archived":
            raise ConflictError("Archived departments cannot be activated.")
        if dept.status == "active":
            return dept
        await self._require_active_company(dept.company_id)
        if dept.branch_id is not None:
            await self._validate_branch_for_company(dept.company_id, dept.branch_id)
        if dept.parent_department_id is not None:
            await self._validate_department_for_company(dept.company_id, dept.parent_department_id)

        prev = dept.status
        dept.status = "active"
        dept.version += 1
        await self.session.flush()
        await self.session.refresh(dept)

        await self._record_history(
            company_id=dept.company_id,
            entity_type="department",
            entity_id=dept.id,
            event_type="activated",
            actor_id=actor_id,
            previous_values={"status": prev},
            new_values={"status": "active"},
            reason=reason,
        )
        await record_audit_event(
            self.session,
            action="organization.department.activated",
            resource_type="department",
            resource_id=str(dept.id),
            actor_id=actor_id,
            metadata={"company_id": str(dept.company_id), "code": dept.code},
        )
        return dept

    async def suspend_department(
        self, department_id: UUID, *, actor_id: UUID, reason: str | None = None
    ) -> Department:
        dept = await self.get_department(department_id)
        if dept.status == "archived":
            raise ConflictError("Archived departments cannot be suspended.")
        if dept.status == "suspended":
            return dept

        prev = dept.status
        dept.status = "suspended"
        dept.version += 1
        await self.session.flush()
        await self.session.refresh(dept)

        await self._record_history(
            company_id=dept.company_id,
            entity_type="department",
            entity_id=dept.id,
            event_type="suspended",
            actor_id=actor_id,
            previous_values={"status": prev},
            new_values={"status": "suspended"},
            reason=reason,
        )
        await record_audit_event(
            self.session,
            action="organization.department.suspended",
            resource_type="department",
            resource_id=str(dept.id),
            actor_id=actor_id,
            metadata={"company_id": str(dept.company_id), "code": dept.code},
        )
        return dept

    async def archive_department(
        self, department_id: UUID, *, actor_id: UUID, reason: str | None = None
    ) -> Department:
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

        prev = dept.status
        dept.status = "archived"
        dept.archived_at = datetime.now(UTC)
        dept.version += 1
        await self.session.flush()
        await self.session.refresh(dept)

        await self._record_history(
            company_id=dept.company_id,
            entity_type="department",
            entity_id=dept.id,
            event_type="archived",
            actor_id=actor_id,
            previous_values={"status": prev},
            new_values={"status": "archived"},
            reason=reason,
        )
        await record_audit_event(
            self.session,
            action="organization.department.archived",
            resource_type="department",
            resource_id=str(dept.id),
            actor_id=actor_id,
            metadata={"company_id": str(dept.company_id), "code": dept.code},
        )
        return dept

    async def get_department_hierarchy(
        self, department_id: UUID, *, include_archived: bool = False
    ) -> DepartmentTreeNode:
        target = await self.get_department(department_id)
        structure = await self.get_company_structure(
            target.company_id, include_archived=include_archived
        )

        def _find(nodes: list[DepartmentTreeNode]) -> DepartmentTreeNode | None:
            for node in nodes:
                if node.id == department_id:
                    return node
                found = _find(node.children)
                if found is not None:
                    return found
            return None

        match = _find(structure.departments)
        if match is None:
            raise NotFoundError("Department not found in active hierarchy.")
        return match

    # ------------------------------------------------------------------
    # Teams & Team Memberships
    # ------------------------------------------------------------------

    async def create_team(
        self, company_id: UUID, data: TeamCreateRequest, *, actor_id: UUID
    ) -> Team:
        company = await self._require_active_company(company_id)
        prefs = await self._get_operational_preferences(company.id)
        if prefs.require_department_for_team and data.department_id is None:
            raise AppError(
                "DEPARTMENT_REQUIRED",
                "Company policy requires every team to be assigned to a department.",
            )
        if data.branch_id is not None:
            await self._validate_branch_for_company(company.id, data.branch_id)
        if data.department_id is not None:
            await self._validate_department_for_company(company.id, data.department_id)
        if data.parent_team_id is not None:
            await self._validate_parent_team(
                company_id=company.id, parent_id=data.parent_team_id, team_id=None
            )
        if data.manager_user_id is not None:
            await self._validate_internal_manager(data.manager_user_id, company_id=company.id)

        team = Team(
            company_id=company.id,
            branch_id=data.branch_id,
            department_id=data.department_id,
            parent_team_id=data.parent_team_id,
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
        await self._record_history(
            company_id=company.id,
            entity_type="team",
            entity_id=team.id,
            event_type="created",
            actor_id=actor_id,
            new_values={"code": team.code, "name": team.name, "status": team.status},
        )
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
        branch_id: UUID | None = None,
        department_id: UUID | None = None,
        parent_team_id: UUID | None = None,
        q: str | None = None,
        sort: str | None = None,
    ) -> tuple[list[Team], int]:
        await self.get_company(company_id)
        base = select(Team).where(Team.company_id == company_id)
        if status_filter:
            base = base.where(Team.status == status_filter)
        if branch_id is not None:
            base = base.where(Team.branch_id == branch_id)
        if department_id is not None:
            base = base.where(Team.department_id == department_id)
        if parent_team_id is not None:
            base = base.where(Team.parent_team_id == parent_team_id)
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

        if data.clear_branch:
            team.branch_id = None
        elif data.branch_id is not None:
            await self._validate_branch_for_company(team.company_id, data.branch_id)
            team.branch_id = data.branch_id

        if data.clear_department:
            prefs = await self._get_operational_preferences(team.company_id)
            if prefs.require_department_for_team:
                raise AppError(
                    "DEPARTMENT_REQUIRED",
                    "Company policy requires every team to belong to a department.",
                )
            team.department_id = None
        elif data.department_id is not None:
            await self._validate_department_for_company(team.company_id, data.department_id)
            team.department_id = data.department_id

        if data.clear_parent_team:
            team.parent_team_id = None
        elif data.parent_team_id is not None:
            await self._validate_parent_team(
                company_id=team.company_id, parent_id=data.parent_team_id, team_id=team.id
            )
            team.parent_team_id = data.parent_team_id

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

        await self._record_history(
            company_id=team.company_id,
            entity_type="team",
            entity_id=team.id,
            event_type="updated",
            actor_id=actor_id,
            new_values={"version": team.version, "status": team.status},
        )
        await record_audit_event(
            self.session,
            action="organization.team.updated",
            resource_type="team",
            resource_id=str(team.id),
            actor_id=actor_id,
            metadata={"company_id": str(team.company_id), "version": team.version},
        )
        return team

    async def activate_team(
        self, team_id: UUID, *, actor_id: UUID, reason: str | None = None
    ) -> Team:
        team = await self.get_team(team_id)
        if team.status == "archived":
            raise ConflictError("Archived teams cannot be activated.")
        if team.status == "active":
            return team
        await self._require_active_company(team.company_id)
        if team.branch_id is not None:
            await self._validate_branch_for_company(team.company_id, team.branch_id)
        if team.department_id is not None:
            await self._validate_department_for_company(team.company_id, team.department_id)
        if team.parent_team_id is not None:
            await self._validate_parent_team(
                company_id=team.company_id, parent_id=team.parent_team_id, team_id=team.id
            )

        prev = team.status
        team.status = "active"
        team.version += 1
        await self.session.flush()
        await self.session.refresh(team)

        await self._record_history(
            company_id=team.company_id,
            entity_type="team",
            entity_id=team.id,
            event_type="activated",
            actor_id=actor_id,
            previous_values={"status": prev},
            new_values={"status": "active"},
            reason=reason,
        )
        await record_audit_event(
            self.session,
            action="organization.team.activated",
            resource_type="team",
            resource_id=str(team.id),
            actor_id=actor_id,
            metadata={"company_id": str(team.company_id), "code": team.code},
        )
        return team

    async def suspend_team(
        self, team_id: UUID, *, actor_id: UUID, reason: str | None = None
    ) -> Team:
        team = await self.get_team(team_id)
        if team.status == "archived":
            raise ConflictError("Archived teams cannot be suspended.")
        if team.status == "suspended":
            return team

        prev = team.status
        team.status = "suspended"
        team.version += 1
        await self.session.flush()
        await self.session.refresh(team)

        await self._record_history(
            company_id=team.company_id,
            entity_type="team",
            entity_id=team.id,
            event_type="suspended",
            actor_id=actor_id,
            previous_values={"status": prev},
            new_values={"status": "suspended"},
            reason=reason,
        )
        await record_audit_event(
            self.session,
            action="organization.team.suspended",
            resource_type="team",
            resource_id=str(team.id),
            actor_id=actor_id,
            metadata={"company_id": str(team.company_id), "code": team.code},
        )
        return team

    async def archive_team(
        self, team_id: UUID, *, actor_id: UUID, reason: str | None = None
    ) -> Team:
        team = await self.get_team(team_id)
        if team.status == "archived":
            return team

        active_subteams = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(Team)
                    .where(Team.parent_team_id == team.id, Team.status != "archived")
                )
            ).scalar_one()
        )
        active_members = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(TeamMembership)
                    .where(TeamMembership.team_id == team.id, TeamMembership.is_active.is_(True))
                )
            ).scalar_one()
        )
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
        if active_subteams or active_members or active_assignments:
            raise ConflictError(
                "Cannot archive team while active sub-teams, active team members, "
                "or current employee assignments exist."
            )

        prev = team.status
        team.status = "archived"
        team.archived_at = datetime.now(UTC)
        team.version += 1
        await self.session.flush()
        await self.session.refresh(team)

        await self._record_history(
            company_id=team.company_id,
            entity_type="team",
            entity_id=team.id,
            event_type="archived",
            actor_id=actor_id,
            previous_values={"status": prev},
            new_values={"status": "archived"},
            reason=reason,
        )
        await record_audit_event(
            self.session,
            action="organization.team.archived",
            resource_type="team",
            resource_id=str(team.id),
            actor_id=actor_id,
            metadata={"company_id": str(team.company_id), "code": team.code},
        )
        return team

    async def add_team_member(
        self, team_id: UUID, data: TeamMemberAddRequest, *, actor_id: UUID
    ) -> TeamMembership:
        team = await self.get_team(team_id)
        if team.status != "active":
            raise ConflictError("Members can only be added to active teams.")
        employee = await self._validate_employee_for_company(team.company_id, data.employee_id)

        prefs = await self._get_operational_preferences(team.company_id)
        if not prefs.allow_multi_team_membership:
            other_active = int(
                (
                    await self.session.execute(
                        select(func.count())
                        .select_from(TeamMembership)
                        .where(
                            TeamMembership.company_id == team.company_id,
                            TeamMembership.employee_id == employee.id,
                            TeamMembership.team_id != team.id,
                            TeamMembership.is_active.is_(True),
                        )
                    )
                ).scalar_one()
            )
            if other_active > 0:
                raise ConflictError(
                    "Company policy prohibits multi-team membership; "
                    "remove existing membership first."
                )

        membership = TeamMembership(
            company_id=team.company_id,
            team_id=team.id,
            employee_id=employee.id,
            member_role=data.member_role,
            effective_start_date=data.effective_start_date or datetime.now(UTC).date(),
            is_active=True,
            added_by=actor_id,
        )
        try:
            async with self.session.begin_nested():
                self.session.add(membership)
                await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Employee is already an active member of this team.") from exc

        await self.session.refresh(membership)
        await self._record_history(
            company_id=team.company_id,
            entity_type="team",
            entity_id=team.id,
            event_type="member_added",
            actor_id=actor_id,
            new_values={
                "employee_id": str(employee.id),
                "member_role": membership.member_role,
            },
        )
        await record_audit_event(
            self.session,
            action="organization.team.member_added",
            resource_type="team",
            resource_id=str(team.id),
            actor_id=actor_id,
            metadata={
                "company_id": str(team.company_id),
                "employee_id": str(employee.id),
                "member_role": membership.member_role,
            },
        )
        return membership

    async def remove_team_member(
        self,
        team_id: UUID,
        employee_id: UUID,
        data: TeamMemberRemoveRequest,
        *,
        actor_id: UUID,
    ) -> TeamMembership:
        team = await self.get_team(team_id)
        membership = (
            await self.session.execute(
                select(TeamMembership).where(
                    TeamMembership.team_id == team.id,
                    TeamMembership.employee_id == employee_id,
                    TeamMembership.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()
        if membership is None:
            raise NotFoundError("Active team membership not found for this employee.")

        end_date = data.effective_end_date or datetime.now(UTC).date()
        if end_date < membership.effective_start_date:
            raise AppError(
                "INVALID_EFFECTIVE_DATE",
                "Membership end date cannot precede its effective start date.",
            )

        membership.is_active = False
        membership.effective_end_date = end_date
        membership.removed_by = actor_id
        membership.removal_reason = data.reason.strip() if data.reason else None
        await self.session.flush()
        await self.session.refresh(membership)

        await self._record_history(
            company_id=team.company_id,
            entity_type="team",
            entity_id=team.id,
            event_type="member_removed",
            actor_id=actor_id,
            previous_values={"employee_id": str(employee_id), "is_active": True},
            new_values={"employee_id": str(employee_id), "is_active": False},
            reason=membership.removal_reason,
        )
        await record_audit_event(
            self.session,
            action="organization.team.member_removed",
            resource_type="team",
            resource_id=str(team.id),
            actor_id=actor_id,
            metadata={"company_id": str(team.company_id), "employee_id": str(employee_id)},
        )
        return membership

    async def list_team_members(
        self,
        team_id: UUID,
        *,
        active_only: bool = True,
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[TeamMembership], int]:
        await self.get_team(team_id)
        base = select(TeamMembership).where(TeamMembership.team_id == team_id)
        if active_only:
            base = base.where(TeamMembership.is_active.is_(True))
        total = int(
            (
                await self.session.execute(select(func.count()).select_from(base.subquery()))
            ).scalar_one()
        )
        stmt = (
            base.order_by(desc(TeamMembership.is_active), desc(TeamMembership.created_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list((await self.session.execute(stmt)).scalars().all())
        return items, total

    # ------------------------------------------------------------------
    # Designations
    # ------------------------------------------------------------------

    async def create_designation(
        self, company_id: UUID, data: DesignationCreateRequest, *, actor_id: UUID
    ) -> Designation:
        company = await self._require_active_company(company_id)
        if data.parent_designation_id is not None:
            await self._validate_parent_designation(
                company_id=company.id,
                parent_id=data.parent_designation_id,
                designation_id=None,
            )

        desig = Designation(
            company_id=company.id,
            parent_designation_id=data.parent_designation_id,
            code=data.code.strip().upper(),
            name=data.name.strip(),
            job_title=data.job_title.strip() if data.job_title else None,
            description=data.description.strip() if data.description else None,
            level=data.level,
            job_grade=data.job_grade.strip() if data.job_grade else None,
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
        await self._record_history(
            company_id=company.id,
            entity_type="designation",
            entity_id=desig.id,
            event_type="created",
            actor_id=actor_id,
            new_values={
                "code": desig.code,
                "name": desig.name,
                "level": desig.level,
                "job_grade": desig.job_grade,
            },
        )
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
        job_grade: str | None = None,
        parent_designation_id: UUID | None = None,
        q: str | None = None,
        sort: str | None = None,
    ) -> tuple[list[Designation], int]:
        await self.get_company(company_id)
        base = select(Designation).where(Designation.company_id == company_id)
        if status_filter:
            base = base.where(Designation.status == status_filter)
        if level is not None:
            base = base.where(Designation.level == level)
        if job_grade:
            base = base.where(Designation.job_grade == job_grade.strip())
        if parent_designation_id is not None:
            base = base.where(Designation.parent_designation_id == parent_designation_id)
        if q:
            pattern = f"%{q.strip()}%"
            base = base.where(
                Designation.name.ilike(pattern)
                | Designation.code.ilike(pattern)
                | Designation.job_title.ilike(pattern)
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
                "name": Designation.name,
                "code": Designation.code,
                "level": Designation.level,
                "job_grade": Designation.job_grade,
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

        if data.clear_parent_designation:
            desig.parent_designation_id = None
        elif data.parent_designation_id is not None:
            await self._validate_parent_designation(
                company_id=desig.company_id,
                parent_id=data.parent_designation_id,
                designation_id=desig.id,
            )
            desig.parent_designation_id = data.parent_designation_id

        if data.name is not None:
            desig.name = data.name.strip()
        if data.job_title is not None:
            desig.job_title = data.job_title.strip()
        if data.description is not None:
            desig.description = data.description.strip()
        if data.level is not None:
            desig.level = data.level
        if data.job_grade is not None:
            desig.job_grade = data.job_grade.strip()
        if data.rank_metadata is not None:
            desig.rank_metadata = data.rank_metadata
        if data.status is not None:
            desig.status = data.status

        desig.version += 1
        await self.session.flush()
        await self.session.refresh(desig)

        await self._record_history(
            company_id=desig.company_id,
            entity_type="designation",
            entity_id=desig.id,
            event_type="updated",
            actor_id=actor_id,
            new_values={"version": desig.version, "status": desig.status},
        )
        await record_audit_event(
            self.session,
            action="organization.designation.updated",
            resource_type="designation",
            resource_id=str(desig.id),
            actor_id=actor_id,
            metadata={"company_id": str(desig.company_id), "version": desig.version},
        )
        return desig

    async def activate_designation(
        self, designation_id: UUID, *, actor_id: UUID, reason: str | None = None
    ) -> Designation:
        desig = await self.get_designation(designation_id)
        if desig.status == "archived":
            raise ConflictError("Archived designations cannot be activated.")
        if desig.status == "active":
            return desig
        await self._require_active_company(desig.company_id)
        if desig.parent_designation_id is not None:
            await self._validate_parent_designation(
                company_id=desig.company_id,
                parent_id=desig.parent_designation_id,
                designation_id=desig.id,
            )

        prev = desig.status
        desig.status = "active"
        desig.version += 1
        await self.session.flush()
        await self.session.refresh(desig)

        await self._record_history(
            company_id=desig.company_id,
            entity_type="designation",
            entity_id=desig.id,
            event_type="activated",
            actor_id=actor_id,
            previous_values={"status": prev},
            new_values={"status": "active"},
            reason=reason,
        )
        await record_audit_event(
            self.session,
            action="organization.designation.activated",
            resource_type="designation",
            resource_id=str(desig.id),
            actor_id=actor_id,
            metadata={"company_id": str(desig.company_id), "code": desig.code},
        )
        return desig

    async def suspend_designation(
        self, designation_id: UUID, *, actor_id: UUID, reason: str | None = None
    ) -> Designation:
        desig = await self.get_designation(designation_id)
        if desig.status == "archived":
            raise ConflictError("Archived designations cannot be suspended.")
        if desig.status == "suspended":
            return desig

        prev = desig.status
        desig.status = "suspended"
        desig.version += 1
        await self.session.flush()
        await self.session.refresh(desig)

        await self._record_history(
            company_id=desig.company_id,
            entity_type="designation",
            entity_id=desig.id,
            event_type="suspended",
            actor_id=actor_id,
            previous_values={"status": prev},
            new_values={"status": "suspended"},
            reason=reason,
        )
        await record_audit_event(
            self.session,
            action="organization.designation.suspended",
            resource_type="designation",
            resource_id=str(desig.id),
            actor_id=actor_id,
            metadata={"company_id": str(desig.company_id), "code": desig.code},
        )
        return desig

    async def archive_designation(
        self, designation_id: UUID, *, actor_id: UUID, reason: str | None = None
    ) -> Designation:
        desig = await self.get_designation(designation_id)
        if desig.status == "archived":
            return desig

        active_children = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(Designation)
                    .where(
                        Designation.parent_designation_id == desig.id,
                        Designation.status != "archived",
                    )
                )
            ).scalar_one()
        )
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
        if active_children or active_assignments:
            raise ConflictError(
                "Cannot archive designation while active child designations "
                "or current employee assignments exist."
            )

        prev = desig.status
        desig.status = "archived"
        desig.archived_at = datetime.now(UTC)
        desig.version += 1
        await self.session.flush()
        await self.session.refresh(desig)

        await self._record_history(
            company_id=desig.company_id,
            entity_type="designation",
            entity_id=desig.id,
            event_type="archived",
            actor_id=actor_id,
            previous_values={"status": prev},
            new_values={"status": "archived"},
            reason=reason,
        )
        await record_audit_event(
            self.session,
            action="organization.designation.archived",
            resource_type="designation",
            resource_id=str(desig.id),
            actor_id=actor_id,
            metadata={"company_id": str(desig.company_id), "code": desig.code},
        )
        return desig

    async def get_designation_hierarchy(
        self, company_id: UUID, *, include_archived: bool = False
    ) -> list[DesignationTreeNode]:
        await self.get_company(company_id)
        stmt = (
            select(Designation)
            .where(Designation.company_id == company_id)
            .order_by(Designation.level, Designation.name)
        )
        if not include_archived:
            stmt = stmt.where(Designation.status != "archived")
        items = list((await self.session.execute(stmt)).scalars().all())
        nodes = {
            d.id: DesignationTreeNode(
                id=d.id,
                code=d.code,
                name=d.name,
                job_title=d.job_title,
                level=d.level,
                job_grade=d.job_grade,
                status=d.status,
                parent_designation_id=d.parent_designation_id,
                children=[],
            )
            for d in items
        }
        roots: list[DesignationTreeNode] = []
        for d in items:
            node = nodes[d.id]
            if d.parent_designation_id and d.parent_designation_id in nodes:
                nodes[d.parent_designation_id].children.append(node)
            else:
                roots.append(node)
        return roots

    # ------------------------------------------------------------------
    # Organization Settings & Versioned Configuration History
    # ------------------------------------------------------------------

    async def get_settings(
        self, scope_type: SettingsScopeType, scope_id: UUID
    ) -> OrganizationSettingsResponse:
        company_id, scope_created_at, scope_updated_at, _ = await self._resolve_settings_scope(
            scope_type, scope_id
        )
        row = (
            await self.session.execute(
                select(OrganizationSettings).where(
                    OrganizationSettings.scope_type == scope_type,
                    OrganizationSettings.scope_id == scope_id,
                )
            )
        ).scalar_one_or_none()
        if row is not None:
            return OrganizationSettingsResponse.model_validate(row)
        default_payload = OrganizationSettingsPayload().model_dump(mode="json")
        return OrganizationSettingsResponse(
            id=scope_id,
            company_id=company_id,
            scope_type=scope_type,
            scope_id=scope_id,
            config_version=0,
            settings_data=default_payload,
            updated_by=None,
            created_at=scope_created_at,
            updated_at=scope_updated_at,
        )

    async def update_settings(
        self,
        scope_type: SettingsScopeType,
        scope_id: UUID,
        data: OrganizationSettingsUpdateRequest,
        *,
        actor_id: UUID,
        replace: bool = True,
    ) -> OrganizationSettings:
        company_id, _, _, scope_status = await self._resolve_settings_scope(scope_type, scope_id)
        if scope_status == "archived":
            raise ConflictError(f"Cannot update settings for an archived {scope_type}.")

        row = (
            await self.session.execute(
                select(OrganizationSettings).where(
                    OrganizationSettings.scope_type == scope_type,
                    OrganizationSettings.scope_id == scope_id,
                )
            )
        ).scalar_one_or_none()

        incoming_overrides = data.settings.model_dump(exclude_unset=True, mode="json")
        if replace:
            candidate_overrides = _apply_reset_fields(incoming_overrides, data.reset_fields)
        else:
            existing_base = deepcopy(row.settings_data) if row is not None else {}
            merged_overrides = _deep_merge_settings(existing_base, incoming_overrides)
            candidate_overrides = _apply_reset_fields(merged_overrides, data.reset_fields)

        # Validate that overrides + defaults form a strictly valid OrganizationSettingsPayload
        OrganizationSettingsPayload.model_validate(
            _deep_merge_settings(_DEFAULT_SETTINGS_DICT, candidate_overrides)
        )

        if row is None:
            if data.expected_config_version is not None:
                raise ConflictError(
                    "Settings have not been initialized yet; expected_config_version mismatch."
                )
            previous_settings: dict[str, Any] = {}
            row = OrganizationSettings(
                company_id=company_id,
                scope_type=scope_type,
                scope_id=scope_id,
                config_version=1,
                settings_data=candidate_overrides,
                updated_by=actor_id,
            )
            self.session.add(row)
            await self.session.flush()
        else:
            self._check_version(
                row.config_version, data.expected_config_version, f"{scope_type.title()} settings"
            )
            previous_settings = deepcopy(row.settings_data)
            row.settings_data = candidate_overrides
            row.config_version += 1
            row.updated_by = actor_id
            await self.session.flush()

        await self.session.refresh(row)
        history = OrganizationSettingsHistory(
            company_id=company_id,
            settings_id=row.id,
            scope_type=scope_type,
            scope_id=scope_id,
            config_version=row.config_version,
            previous_settings=previous_settings,
            new_settings=candidate_overrides,
            change_reason=data.change_reason.strip(),
            changed_by=actor_id,
        )
        self.session.add(history)
        await self.session.flush()

        await self._record_history(
            company_id=company_id,
            entity_type=scope_type,
            entity_id=scope_id,
            event_type="settings_updated",
            actor_id=actor_id,
            new_values={
                "config_version": row.config_version,
                "mode": "replace" if replace else "patch",
                "reset_fields": data.reset_fields,
            },
            reason=data.change_reason.strip(),
        )
        await record_audit_event(
            self.session,
            action="organization.settings.updated",
            resource_type=f"{scope_type}_settings",
            resource_id=str(scope_id),
            actor_id=actor_id,
            metadata={
                "company_id": str(company_id),
                "scope_type": scope_type,
                "config_version": row.config_version,
            },
        )
        return row

    async def get_effective_settings(
        self, scope_type: SettingsScopeType, scope_id: UUID
    ) -> EffectiveOrganizationSettingsResponse:
        """Resolve hierarchical effective settings: Platform Defaults -> Company -> Branch -> Dept.

        Never mutates stored parent settings. Returns strictly validated effective settings
        together with per-field source provenance.
        """
        chain_scopes: list[tuple[SettingsScopeType, UUID]] = []
        if scope_type == "company":
            company = await self.get_company(scope_id)
            company_id = company.id
            chain_scopes.append(("company", company.id))
        elif scope_type == "branch":
            branch = await self.get_branch(scope_id)
            company_id = branch.company_id
            chain_scopes.append(("company", company_id))
            chain_scopes.append(("branch", branch.id))
        else:
            dept = await self.get_department(scope_id)
            company_id = dept.company_id
            chain_scopes.append(("company", company_id))
            if dept.branch_id is not None:
                chain_scopes.append(("branch", dept.branch_id))
            chain_scopes.append(("department", dept.id))

        scope_ids = [sid for _, sid in chain_scopes]
        rows = (
            (
                await self.session.execute(
                    select(OrganizationSettings).where(OrganizationSettings.scope_id.in_(scope_ids))
                )
            )
            .scalars()
            .all()
        )
        by_scope: dict[tuple[str, UUID], OrganizationSettings] = {
            (r.scope_type, r.scope_id): r for r in rows
        }

        merged = deepcopy(_DEFAULT_SETTINGS_DICT)
        sources = _init_sources(_DEFAULT_SETTINGS_DICT)
        chain_refs: list[SettingsScopeRef] = []

        for s_type, s_id in chain_scopes:
            row = by_scope.get((s_type, s_id))
            chain_refs.append(
                SettingsScopeRef(
                    scope_type=s_type,
                    scope_id=s_id,
                    config_version=row.config_version if row is not None else 0,
                )
            )
            if row is not None and row.settings_data:
                merged = _deep_merge_settings(
                    merged, row.settings_data, source=s_type, sources=sources
                )

        validated = OrganizationSettingsPayload.model_validate(merged)
        return EffectiveOrganizationSettingsResponse(
            company_id=company_id,
            scope_type=scope_type,
            scope_id=scope_id,
            inheritance_chain=chain_refs,
            effective_settings=validated,
            sources=sources,
        )

    async def list_settings_history(
        self,
        scope_type: SettingsScopeType,
        scope_id: UUID,
        *,
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[OrganizationSettingsHistory], int]:
        await self._resolve_settings_scope(scope_type, scope_id)
        base = select(OrganizationSettingsHistory).where(
            OrganizationSettingsHistory.scope_type == scope_type,
            OrganizationSettingsHistory.scope_id == scope_id,
        )
        total = int(
            (
                await self.session.execute(select(func.count()).select_from(base.subquery()))
            ).scalar_one()
        )
        stmt = (
            base.order_by(desc(OrganizationSettingsHistory.config_version))
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list((await self.session.execute(stmt)).scalars().all())
        return items, total

    async def list_entity_history(
        self,
        entity_type: str,
        entity_id: UUID,
        *,
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[OrganizationHistory], int]:
        # Verify the target entity exists before querying its history
        if entity_type == "company":
            await self.get_company(entity_id)
        elif entity_type == "branch":
            await self.get_branch(entity_id)
        elif entity_type == "department":
            await self.get_department(entity_id)
        elif entity_type == "team":
            await self.get_team(entity_id)
        elif entity_type == "designation":
            await self.get_designation(entity_id)
        else:
            raise AppError("INVALID_ENTITY_TYPE", f"Unsupported entity type '{entity_type}'.")

        base = select(OrganizationHistory).where(
            OrganizationHistory.entity_type == entity_type,
            OrganizationHistory.entity_id == entity_id,
        )
        total = int(
            (
                await self.session.execute(select(func.count()).select_from(base.subquery()))
            ).scalar_one()
        )
        stmt = (
            base.order_by(desc(OrganizationHistory.created_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list((await self.session.execute(stmt)).scalars().all())
        return items, total

    # ------------------------------------------------------------------
    # Organization Structure Engine
    # ------------------------------------------------------------------

    async def get_company_structure(
        self, company_id: UUID, *, include_archived: bool = False
    ) -> CompanyStructureResponse:
        company = await self.get_company(company_id)

        branch_stmt = select(Branch).where(Branch.company_id == company_id)
        dept_stmt = select(Department).where(Department.company_id == company_id)
        team_stmt = select(Team).where(Team.company_id == company_id)
        desig_stmt = (
            select(func.count())
            .select_from(Designation)
            .where(Designation.company_id == company_id)
        )
        if not include_archived:
            branch_stmt = branch_stmt.where(Branch.status != "archived")
            dept_stmt = dept_stmt.where(Department.status != "archived")
            team_stmt = team_stmt.where(Team.status != "archived")
            desig_stmt = desig_stmt.where(Designation.status != "archived")

        branches = list(
            (await self.session.execute(branch_stmt.order_by(Branch.name))).scalars().all()
        )
        departments = list(
            (await self.session.execute(dept_stmt.order_by(Department.name))).scalars().all()
        )
        teams = list((await self.session.execute(team_stmt.order_by(Team.name))).scalars().all())
        designations_count = int((await self.session.execute(desig_stmt)).scalar_one())

        # Subsidiaries tree for this company
        all_company_hierarchy = await self.get_company_hierarchy(include_archived=include_archived)
        subsidiaries = self._find_company_subsidiaries(all_company_hierarchy, company_id)

        # Bulk-load manager/head user summaries
        user_ids: set[UUID] = set()
        for b in branches:
            if b.manager_user_id:
                user_ids.add(b.manager_user_id)
        for d in departments:
            if d.head_user_id:
                user_ids.add(d.head_user_id)
        for t in teams:
            if t.manager_user_id:
                user_ids.add(t.manager_user_id)
        managers_by_id = await self._load_manager_summaries(user_ids)

        # Bulk-load active team memberships + employee placement in departments
        members_by_team = await self._load_active_team_members(company_id)
        employees_by_dept = await self._load_department_employee_placements(company_id)

        branch_tree = self._build_branch_tree(branches, managers_by_id)
        dept_roots, unassigned_teams = self._build_department_and_team_trees(
            departments=departments,
            teams=teams,
            managers_by_id=managers_by_id,
            members_by_team=members_by_team,
            employees_by_dept=employees_by_dept,
        )

        return CompanyStructureResponse(
            company=CompanyResponse.model_validate(company),
            subsidiaries=subsidiaries,
            branches=branch_tree,
            departments=dept_roots,
            unassigned_teams=unassigned_teams,
            designations_count=designations_count,
        )

    async def get_branch_structure(
        self, branch_id: UUID, *, include_archived: bool = False
    ) -> BranchStructureResponse:
        branch = await self.get_branch(branch_id)
        child_stmt = select(Branch).where(
            Branch.company_id == branch.company_id, Branch.parent_branch_id == branch.id
        )
        dept_stmt = select(Department).where(
            Department.company_id == branch.company_id, Department.branch_id == branch.id
        )
        team_stmt = select(Team).where(
            Team.company_id == branch.company_id, Team.branch_id == branch.id
        )
        if not include_archived:
            child_stmt = child_stmt.where(Branch.status != "archived")
            dept_stmt = dept_stmt.where(Department.status != "archived")
            team_stmt = team_stmt.where(Team.status != "archived")

        child_branches = list(
            (await self.session.execute(child_stmt.order_by(Branch.name))).scalars().all()
        )
        departments = list(
            (await self.session.execute(dept_stmt.order_by(Department.name))).scalars().all()
        )
        teams = list((await self.session.execute(team_stmt.order_by(Team.name))).scalars().all())

        user_ids: set[UUID] = set()
        for b in child_branches:
            if b.manager_user_id:
                user_ids.add(b.manager_user_id)
        for d in departments:
            if d.head_user_id:
                user_ids.add(d.head_user_id)
        for t in teams:
            if t.manager_user_id:
                user_ids.add(t.manager_user_id)
        managers_by_id = await self._load_manager_summaries(user_ids)
        members_by_team = await self._load_active_team_members(branch.company_id)
        employees_by_dept = await self._load_department_employee_placements(branch.company_id)

        dept_roots, unassigned_teams = self._build_department_and_team_trees(
            departments=departments,
            teams=teams,
            managers_by_id=managers_by_id,
            members_by_team=members_by_team,
            employees_by_dept=employees_by_dept,
        )
        child_nodes = [
            BranchTreeNode(
                id=cb.id,
                code=cb.code,
                name=cb.name,
                branch_type=cb.branch_type,
                is_headquarters=cb.is_headquarters,
                status=cb.status,
                parent_branch_id=cb.parent_branch_id,
                manager=managers_by_id.get(cb.manager_user_id) if cb.manager_user_id else None,
                children=[],
            )
            for cb in child_branches
        ]
        return BranchStructureResponse(
            branch=BranchResponse.model_validate(branch),
            child_branches=child_nodes,
            departments=dept_roots,
            teams=unassigned_teams,
        )

    async def search_company_structure(
        self,
        company_id: UUID,
        *,
        q: str | None = None,
        entity_type: str | None = None,
        branch_id: UUID | None = None,
        status_filter: str | None = None,
        limit: int = 50,
    ) -> list[OrgStructureSearchItem]:
        await self.get_company(company_id)
        pattern = f"%{q.strip()}%" if q and q.strip() else None
        results: list[OrgStructureSearchItem] = []

        if entity_type in (None, "branch"):
            stmt = select(Branch).where(Branch.company_id == company_id)
            if status_filter:
                stmt = stmt.where(Branch.status == status_filter)
            if branch_id is not None:
                stmt = stmt.where(Branch.id == branch_id)
            if pattern:
                stmt = stmt.where(Branch.name.ilike(pattern) | Branch.code.ilike(pattern))
            for b in (await self.session.execute(stmt.limit(limit))).scalars().all():
                results.append(
                    OrgStructureSearchItem(
                        entity_type="branch",
                        entity_id=b.id,
                        code=b.code,
                        name=b.name,
                        status=b.status,
                        branch_id=b.id,
                    )
                )

        if entity_type in (None, "department"):
            dept_stmt = select(Department).where(Department.company_id == company_id)
            if status_filter:
                dept_stmt = dept_stmt.where(Department.status == status_filter)
            if branch_id is not None:
                dept_stmt = dept_stmt.where(Department.branch_id == branch_id)
            if pattern:
                dept_stmt = dept_stmt.where(
                    Department.name.ilike(pattern) | Department.code.ilike(pattern)
                )
            for d in (await self.session.execute(dept_stmt.limit(limit))).scalars().all():
                results.append(
                    OrgStructureSearchItem(
                        entity_type="department",
                        entity_id=d.id,
                        code=d.code,
                        name=d.name,
                        status=d.status,
                        branch_id=d.branch_id,
                        department_id=d.id,
                    )
                )

        if entity_type in (None, "team"):
            team_stmt = select(Team).where(Team.company_id == company_id)
            if status_filter:
                team_stmt = team_stmt.where(Team.status == status_filter)
            if branch_id is not None:
                team_stmt = team_stmt.where(Team.branch_id == branch_id)
            if pattern:
                team_stmt = team_stmt.where(Team.name.ilike(pattern) | Team.code.ilike(pattern))
            for t in (await self.session.execute(team_stmt.limit(limit))).scalars().all():
                results.append(
                    OrgStructureSearchItem(
                        entity_type="team",
                        entity_id=t.id,
                        code=t.code,
                        name=t.name,
                        status=t.status,
                        branch_id=t.branch_id,
                        department_id=t.department_id,
                    )
                )

        if entity_type in (None, "designation") and branch_id is None:
            desig_stmt = select(Designation).where(Designation.company_id == company_id)
            if status_filter:
                desig_stmt = desig_stmt.where(Designation.status == status_filter)
            if pattern:
                desig_stmt = desig_stmt.where(
                    Designation.name.ilike(pattern)
                    | Designation.code.ilike(pattern)
                    | Designation.job_title.ilike(pattern)
                )
            for dg in (await self.session.execute(desig_stmt.limit(limit))).scalars().all():
                results.append(
                    OrgStructureSearchItem(
                        entity_type="designation",
                        entity_id=dg.id,
                        code=dg.code,
                        name=dg.name,
                        status=dg.status,
                    )
                )

        if entity_type in (None, "employee") and branch_id is None:
            emp_stmt = select(Employee).where(Employee.company_id == company_id)
            if status_filter:
                emp_stmt = emp_stmt.where(Employee.employment_status == status_filter)
            if pattern:
                emp_stmt = emp_stmt.where(
                    Employee.display_name.ilike(pattern) | Employee.employee_number.ilike(pattern)
                )
            for e in (await self.session.execute(emp_stmt.limit(limit))).scalars().all():
                results.append(
                    OrgStructureSearchItem(
                        entity_type="employee",
                        entity_id=e.id,
                        code=e.employee_number,
                        name=e.display_name,
                        status=e.employment_status,
                    )
                )

        return results[:limit]

    # ------------------------------------------------------------------
    # Internal Tree Builders & Data Loaders
    # ------------------------------------------------------------------

    async def _load_manager_summaries(self, user_ids: set[UUID]) -> dict[UUID, ManagerSummary]:
        if not user_ids:
            return {}
        users = (
            (await self.session.execute(select(User).where(User.id.in_(user_ids)))).scalars().all()
        )
        return {
            u.id: ManagerSummary(user_id=u.id, email=u.email, full_name=u.full_name) for u in users
        }

    async def _load_active_team_members(
        self, company_id: UUID
    ) -> dict[UUID, list[EmployeePlacementSummary]]:
        rows = (
            await self.session.execute(
                select(TeamMembership, Employee)
                .join(Employee, Employee.id == TeamMembership.employee_id)
                .where(
                    TeamMembership.company_id == company_id,
                    TeamMembership.is_active.is_(True),
                )
                .order_by(Employee.display_name)
            )
        ).all()
        by_team: dict[UUID, list[EmployeePlacementSummary]] = defaultdict(list)
        for membership, emp in rows:
            by_team[membership.team_id].append(
                EmployeePlacementSummary(
                    employee_id=emp.id,
                    employee_number=emp.employee_number,
                    display_name=emp.display_name,
                    member_role=membership.member_role,
                )
            )
        return by_team

    async def _load_department_employee_placements(
        self, company_id: UUID
    ) -> dict[UUID, list[EmployeePlacementSummary]]:
        rows = (
            await self.session.execute(
                select(EmployeeAssignment, Employee)
                .join(Employee, Employee.id == EmployeeAssignment.employee_id)
                .where(
                    EmployeeAssignment.company_id == company_id,
                    EmployeeAssignment.is_current.is_(True),
                    EmployeeAssignment.department_id.is_not(None),
                )
                .order_by(Employee.display_name)
            )
        ).all()
        by_dept: dict[UUID, list[EmployeePlacementSummary]] = defaultdict(list)
        for assignment, emp in rows:
            if assignment.department_id is not None:
                by_dept[assignment.department_id].append(
                    EmployeePlacementSummary(
                        employee_id=emp.id,
                        employee_number=emp.employee_number,
                        display_name=emp.display_name,
                        job_title=assignment.job_title,
                    )
                )
        return by_dept

    @staticmethod
    def _build_branch_tree(
        branches: list[Branch], managers_by_id: dict[UUID, ManagerSummary]
    ) -> list[BranchTreeNode]:
        nodes = {
            b.id: BranchTreeNode(
                id=b.id,
                code=b.code,
                name=b.name,
                branch_type=b.branch_type,
                is_headquarters=b.is_headquarters,
                status=b.status,
                parent_branch_id=b.parent_branch_id,
                manager=managers_by_id.get(b.manager_user_id) if b.manager_user_id else None,
                children=[],
            )
            for b in branches
        }
        roots: list[BranchTreeNode] = []
        for b in branches:
            node = nodes[b.id]
            if b.parent_branch_id and b.parent_branch_id in nodes:
                nodes[b.parent_branch_id].children.append(node)
            else:
                roots.append(node)
        return roots

    @staticmethod
    def _build_department_and_team_trees(
        *,
        departments: list[Department],
        teams: list[Team],
        managers_by_id: dict[UUID, ManagerSummary],
        members_by_team: dict[UUID, list[EmployeePlacementSummary]],
        employees_by_dept: dict[UUID, list[EmployeePlacementSummary]],
    ) -> tuple[list[DepartmentTreeNode], list[TeamNodeResponse]]:
        team_nodes: dict[UUID, TeamNodeResponse] = {
            t.id: TeamNodeResponse(
                id=t.id,
                code=t.code,
                name=t.name,
                status=t.status,
                parent_team_id=t.parent_team_id,
                branch_id=t.branch_id,
                manager=managers_by_id.get(t.manager_user_id) if t.manager_user_id else None,
                members=members_by_team.get(t.id, []),
                sub_teams=[],
            )
            for t in teams
        }
        teams_by_dept: dict[UUID, list[TeamNodeResponse]] = defaultdict(list)
        unassigned_teams: list[TeamNodeResponse] = []
        for t in teams:
            t_node = team_nodes[t.id]
            if t.parent_team_id and t.parent_team_id in team_nodes:
                team_nodes[t.parent_team_id].sub_teams.append(t_node)
            elif t.department_id is not None:
                teams_by_dept[t.department_id].append(t_node)
            else:
                unassigned_teams.append(t_node)

        dept_nodes: dict[UUID, DepartmentTreeNode] = {
            d.id: DepartmentTreeNode(
                id=d.id,
                code=d.code,
                name=d.name,
                description=d.description,
                location=d.location,
                branch_id=d.branch_id,
                status=d.status,
                parent_department_id=d.parent_department_id,
                head=managers_by_id.get(d.head_user_id) if d.head_user_id else None,
                employees=employees_by_dept.get(d.id, []),
                teams=teams_by_dept.get(d.id, []),
                children=[],
            )
            for d in departments
        }
        dept_roots: list[DepartmentTreeNode] = []
        for d in departments:
            d_node = dept_nodes[d.id]
            if d.parent_department_id and d.parent_department_id in dept_nodes:
                dept_nodes[d.parent_department_id].children.append(d_node)
            else:
                dept_roots.append(d_node)
        return dept_roots, unassigned_teams

    @staticmethod
    def _find_company_subsidiaries(
        roots: list[CompanyHierarchyNode], target_id: UUID
    ) -> list[CompanyHierarchyNode]:
        for node in roots:
            if node.id == target_id:
                return node.subsidiaries
            found = OrganizationService._find_company_subsidiaries(node.subsidiaries, target_id)
            if found:
                return found
        return []

    # ------------------------------------------------------------------
    # Validation & History Helpers
    # ------------------------------------------------------------------

    async def _record_history(
        self,
        *,
        company_id: UUID,
        entity_type: str,
        entity_id: UUID,
        event_type: str,
        actor_id: UUID,
        previous_values: dict[str, Any] | None = None,
        new_values: dict[str, Any] | None = None,
        reason: str | None = None,
    ) -> None:
        entry = OrganizationHistory(
            company_id=company_id,
            entity_type=entity_type,
            entity_id=entity_id,
            event_type=event_type,
            previous_values=previous_values or {},
            new_values=new_values or {},
            reason=reason,
            changed_by=actor_id,
        )
        self.session.add(entry)
        await self.session.flush()

    async def _get_operational_preferences(self, company_id: UUID) -> Any:
        effective = await self.get_effective_settings("company", company_id)
        return effective.effective_settings.operational_preferences

    async def _acquire_hierarchy_lock(self, lock_key: str) -> None:
        """Acquire a transaction-scoped PostgreSQL advisory lock to serialize concurrent
        hierarchy mutations and prevent race-condition cycles (e.g., A->B and B->A).
        """
        await self.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"),
            {"lock_key": lock_key},
        )

    async def _resolve_settings_scope(
        self, scope_type: SettingsScopeType, scope_id: UUID
    ) -> tuple[UUID, datetime, datetime, str]:
        if scope_type == "company":
            c = await self.get_company(scope_id)
            return c.id, c.created_at, c.updated_at, c.status
        if scope_type == "branch":
            b = await self.get_branch(scope_id)
            return b.company_id, b.created_at, b.updated_at, b.status
        d = await self.get_department(scope_id)
        return d.company_id, d.created_at, d.updated_at, d.status

    async def _require_active_company(self, company_id: UUID) -> Company:
        company = await self.get_company(company_id)
        if company.status != "active":
            raise ConflictError(
                f"Cannot create or assign records under a company with status '{company.status}'."
            )
        return company

    async def _validate_parent_company(
        self, *, parent_id: UUID, company_id: UUID | None
    ) -> Company:
        if company_id is not None and parent_id == company_id:
            raise AppError("CIRCULAR_COMPANY_HIERARCHY", "A company cannot be its own parent.")
        await self._acquire_hierarchy_lock("org_hierarchy:company")
        parent = (
            await self.session.execute(
                select(Company)
                .where(Company.id == parent_id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if parent is None:
            raise NotFoundError("Company not found.")
        if parent.status != "active":
            raise ConflictError("Only active companies can be assigned as parent companies.")
        if company_id is not None:
            visited: set[UUID] = {company_id, parent.id}
            cursor = parent.parent_company_id
            while cursor is not None:
                if cursor in visited:
                    raise AppError(
                        "CIRCULAR_COMPANY_HIERARCHY",
                        "Updating parent company would introduce a circular hierarchy.",
                    )
                visited.add(cursor)
                ancestor = (
                    await self.session.execute(
                        select(Company)
                        .where(Company.id == cursor)
                        .execution_options(populate_existing=True)
                    )
                ).scalar_one_or_none()
                if ancestor is None:
                    break
                cursor = ancestor.parent_company_id
        return parent

    async def _validate_branch_for_company(self, company_id: UUID, branch_id: UUID) -> Branch:
        branch = (
            await self.session.execute(
                select(Branch)
                .where(Branch.id == branch_id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if branch is None:
            raise NotFoundError("Branch not found.")
        if branch.company_id != company_id:
            raise AppError(
                "CROSS_COMPANY_RELATIONSHIP",
                "Branch does not belong to the specified company.",
            )
        if branch.status != "active":
            raise ConflictError(
                f"Branches with status '{branch.status}' cannot be used for new assignments."
            )
        return branch

    async def _validate_parent_branch(
        self, *, company_id: UUID, parent_id: UUID, branch_id: UUID | None
    ) -> None:
        if branch_id is not None and parent_id == branch_id:
            raise AppError("CIRCULAR_BRANCH_HIERARCHY", "A branch cannot be its own parent.")
        await self._acquire_hierarchy_lock(f"org_hierarchy:branch:{company_id}")
        parent = await self._validate_branch_for_company(company_id, parent_id)
        if branch_id is not None:
            visited: set[UUID] = {branch_id, parent.id}
            cursor = parent.parent_branch_id
            while cursor is not None:
                if cursor in visited:
                    raise AppError(
                        "CIRCULAR_BRANCH_HIERARCHY",
                        "Updating parent branch would introduce a circular hierarchy.",
                    )
                visited.add(cursor)
                ancestor = (
                    await self.session.execute(
                        select(Branch)
                        .where(Branch.id == cursor)
                        .execution_options(populate_existing=True)
                    )
                ).scalar_one_or_none()
                if ancestor is None:
                    break
                cursor = ancestor.parent_branch_id

    async def _ensure_single_headquarters(
        self, company_id: UUID, *, exclude_branch_id: UUID | None
    ) -> None:
        stmt = (
            select(func.count())
            .select_from(Branch)
            .where(
                Branch.company_id == company_id,
                Branch.is_headquarters.is_(True),
                Branch.status != "archived",
            )
        )
        if exclude_branch_id is not None:
            stmt = stmt.where(Branch.id != exclude_branch_id)
        if int((await self.session.execute(stmt)).scalar_one()) > 0:
            raise ConflictError("This company already has an active headquarters branch.")

    async def _validate_department_for_company(
        self, company_id: UUID, department_id: UUID
    ) -> Department:
        dept = (
            await self.session.execute(
                select(Department)
                .where(Department.id == department_id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if dept is None:
            raise NotFoundError("Department not found.")
        if dept.company_id != company_id:
            raise AppError(
                "CROSS_COMPANY_RELATIONSHIP",
                "Department does not belong to the specified company.",
            )
        if dept.status != "active":
            raise ConflictError(
                f"Departments with status '{dept.status}' cannot be used for new assignments."
            )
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
        await self._acquire_hierarchy_lock(f"org_hierarchy:department:{company_id}")
        parent = await self._validate_department_for_company(company_id, parent_id)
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
                ancestor = (
                    await self.session.execute(
                        select(Department)
                        .where(Department.id == cursor_parent_id)
                        .execution_options(populate_existing=True)
                    )
                ).scalar_one_or_none()
                if ancestor is None:
                    break
                cursor_parent_id = ancestor.parent_department_id

    async def _validate_parent_team(
        self, *, company_id: UUID, parent_id: UUID, team_id: UUID | None
    ) -> None:
        if team_id is not None and parent_id == team_id:
            raise AppError("CIRCULAR_TEAM_HIERARCHY", "A team cannot be its own parent.")
        await self._acquire_hierarchy_lock(f"org_hierarchy:team:{company_id}")
        parent = (
            await self.session.execute(
                select(Team).where(Team.id == parent_id).execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if parent is None:
            raise NotFoundError("Parent team not found.")
        if parent.company_id != company_id:
            raise AppError(
                "CROSS_COMPANY_RELATIONSHIP",
                "Parent team does not belong to the specified company.",
            )
        if parent.status != "active":
            raise ConflictError(
                f"Teams with status '{parent.status}' cannot be used as parent teams."
            )
        if team_id is not None:
            visited: set[UUID] = {team_id, parent.id}
            cursor = parent.parent_team_id
            while cursor is not None:
                if cursor in visited:
                    raise AppError(
                        "CIRCULAR_TEAM_HIERARCHY",
                        "Updating parent team would introduce a circular hierarchy.",
                    )
                visited.add(cursor)
                ancestor = (
                    await self.session.execute(
                        select(Team)
                        .where(Team.id == cursor)
                        .execution_options(populate_existing=True)
                    )
                ).scalar_one_or_none()
                if ancestor is None:
                    break
                cursor = ancestor.parent_team_id

    async def _validate_parent_designation(
        self, *, company_id: UUID, parent_id: UUID, designation_id: UUID | None
    ) -> None:
        if designation_id is not None and parent_id == designation_id:
            raise AppError(
                "CIRCULAR_DESIGNATION_HIERARCHY",
                "A designation cannot be its own parent.",
            )
        await self._acquire_hierarchy_lock(f"org_hierarchy:designation:{company_id}")
        parent = (
            await self.session.execute(
                select(Designation)
                .where(Designation.id == parent_id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if parent is None:
            raise NotFoundError("Parent designation not found.")
        if parent.company_id != company_id:
            raise AppError(
                "CROSS_COMPANY_RELATIONSHIP",
                "Parent designation does not belong to the specified company.",
            )
        if parent.status != "active":
            raise ConflictError(
                f"Designations with status '{parent.status}' cannot be used as parent designations."
            )
        if designation_id is not None:
            visited: set[UUID] = {designation_id, parent.id}
            cursor = parent.parent_designation_id
            while cursor is not None:
                if cursor in visited:
                    raise AppError(
                        "CIRCULAR_DESIGNATION_HIERARCHY",
                        "Updating parent designation would introduce a circular hierarchy.",
                    )
                visited.add(cursor)
                ancestor = (
                    await self.session.execute(
                        select(Designation)
                        .where(Designation.id == cursor)
                        .execution_options(populate_existing=True)
                    )
                ).scalar_one_or_none()
                if ancestor is None:
                    break
                cursor = ancestor.parent_designation_id

    async def _validate_employee_for_company(self, company_id: UUID, employee_id: UUID) -> Employee:
        employee = await self.session.get(Employee, employee_id)
        if employee is None:
            raise NotFoundError("Employee not found.")
        if employee.company_id != company_id:
            raise AppError(
                "CROSS_COMPANY_RELATIONSHIP",
                "Employee does not belong to this company.",
            )
        if employee.employment_status != "active":
            raise ConflictError("Only active employees can be added to a team.")
        return employee

    async def _validate_internal_manager(self, user_id: UUID, *, company_id: UUID) -> User:
        """Validate manager/head user is an active internal user with an active employee record
        in the specified company (HR integration).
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
                "Only internal ERP users can be assigned as branch/department/team managers.",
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
