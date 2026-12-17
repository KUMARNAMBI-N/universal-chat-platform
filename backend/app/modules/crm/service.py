"""Business logic, conversion workflow, pipeline engine, and audit logging for Phase 2C CRM."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Select, asc, desc, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, ConflictError, ForbiddenError, NotFoundError
from app.modules.audit.service import record_audit_event
from app.modules.crm.models import (
    Activity,
    Contact,
    Lead,
    LeadAssignmentHistory,
    LeadSource,
    Opportunity,
    OpportunityStageHistory,
    Prospect,
    SalesPipeline,
    SalesPipelineStage,
)
from app.modules.crm.models_revenue import OpportunityCloseDateHistory
from app.modules.crm.revenue_service import CurrencyService
from app.modules.crm.schemas import (
    ActivityCreateRequest,
    ActivityUpdateRequest,
    ContactCreateRequest,
    ContactUpdateRequest,
    CRMSummaryResponse,
    EmployeeWorkloadReassignRequest,
    EmployeeWorkloadReassignResponse,
    LeadAssignRequest,
    LeadConversionResponse,
    LeadConvertRequest,
    LeadCreateRequest,
    LeadResponse,
    LeadSourceCreateRequest,
    LeadUpdateRequest,
    OpportunityCreateRequest,
    OpportunityStageChangeRequest,
    OpportunityUpdateRequest,
    PipelineCreateRequest,
    PipelineStageCreateRequest,
    PipelineStageUpdateRequest,
    PipelineUpdateRequest,
    ProspectCreateRequest,
    ProspectUpdateRequest,
)
from app.modules.hr.models import Employee
from app.modules.organization.models import Company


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


class CRMService:
    """Internal ERP CRM & Sales Management service."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ------------------------------------------------------------------
    # Lead Sources
    # ------------------------------------------------------------------

    async def list_lead_sources(self, *, company_id: UUID | None = None) -> list[LeadSource]:
        stmt = select(LeadSource).where(LeadSource.is_active.is_(True))
        if company_id is not None:
            stmt = stmt.where(
                LeadSource.company_id.is_(None) | (LeadSource.company_id == company_id)
            )
        stmt = stmt.order_by(asc(LeadSource.name))
        return list((await self.session.execute(stmt)).scalars().all())

    async def create_lead_source(
        self, data: LeadSourceCreateRequest, *, actor_id: UUID
    ) -> LeadSource:
        if data.company_id is not None:
            await self._require_active_company(data.company_id)
        src = LeadSource(
            company_id=data.company_id,
            code=data.code.strip().lower(),
            name=data.name.strip(),
            is_active=True,
        )
        try:
            async with self.session.begin_nested():
                self.session.add(src)
                await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError(f"Lead source code '{src.code}' already exists.") from exc
        await self.session.refresh(src)
        await record_audit_event(
            self.session,
            action="crm.lead_source.created",
            resource_type="lead_source",
            resource_id=str(src.id),
            actor_id=actor_id,
            metadata={"code": src.code},
        )
        return src

    # ------------------------------------------------------------------
    # Prospects
    # ------------------------------------------------------------------

    async def create_prospect(self, data: ProspectCreateRequest, *, actor_id: UUID) -> Prospect:
        company = await self._require_active_company(data.company_id)
        if data.source_id is not None:
            await self._validate_source(data.source_id, company.id)
        if data.owner_employee_id is not None:
            await self._validate_active_employee(data.owner_employee_id, company.id)
        if data.parent_prospect_id is not None:
            await self._validate_prospect(data.parent_prospect_id, company.id)

        prospect = Prospect(
            company_id=company.id,
            name=data.name.strip(),
            website=data.website.strip() if data.website else None,
            industry=data.industry.strip() if data.industry else None,
            company_size=data.company_size.strip() if data.company_size else None,
            address=data.address.strip() if data.address else None,
            country=data.country.strip() if data.country else None,
            phone=data.phone.strip() if data.phone else None,
            email=data.email.strip().lower() if data.email else None,
            source_id=data.source_id,
            owner_employee_id=data.owner_employee_id,
            parent_prospect_id=data.parent_prospect_id,
            account_classification=data.account_classification,
            registration_number=data.registration_number,
            tax_id=data.tax_id,
            billing_address=dict(data.billing_address),
            shipping_address=dict(data.shipping_address),
            additional_phones=list(data.additional_phones),
            additional_emails=list(data.additional_emails),
            social_profiles=dict(data.social_profiles),
            tags=list(data.tags),
            custom_fields=dict(data.custom_fields),
            visibility_scope=data.visibility_scope,
            status="active",
            notes=data.notes,
            version=1,
            created_by=actor_id,
        )
        self.session.add(prospect)
        await self.session.flush()
        await self.session.refresh(prospect)

        await record_audit_event(
            self.session,
            action="crm.prospect.created",
            resource_type="prospect",
            resource_id=str(prospect.id),
            actor_id=actor_id,
            metadata={"company_id": str(company.id)},
        )
        return prospect

    async def list_prospects(
        self,
        *,
        page: int = 1,
        page_size: int = 25,
        company_id: UUID | None = None,
        status_filter: str | None = None,
        owner_employee_id: UUID | None = None,
        q: str | None = None,
        sort: str | None = None,
    ) -> tuple[list[Prospect], int]:
        base = select(Prospect)
        if company_id is not None:
            base = base.where(Prospect.company_id == company_id)
        if status_filter:
            base = base.where(Prospect.status == status_filter)
        if owner_employee_id is not None:
            base = base.where(Prospect.owner_employee_id == owner_employee_id)
        if q:
            pattern = f"%{q.strip()}%"
            base = base.where(Prospect.name.ilike(pattern) | Prospect.industry.ilike(pattern))

        total = int(
            (
                await self.session.execute(select(func.count()).select_from(base.subquery()))
            ).scalar_one()
        )
        stmt = _apply_sort(
            base,
            sort,
            {"name": Prospect.name, "status": Prospect.status, "created_at": Prospect.created_at},
            Prospect.created_at,
        )
        items = list(
            (await self.session.execute(stmt.offset((page - 1) * page_size).limit(page_size)))
            .scalars()
            .all()
        )
        return items, total

    async def get_prospect(self, prospect_id: UUID) -> Prospect:
        prospect = await self.session.get(Prospect, prospect_id)
        if prospect is None:
            raise NotFoundError("Prospect not found.")
        return prospect

    async def update_prospect(
        self, prospect_id: UUID, data: ProspectUpdateRequest, *, actor_id: UUID
    ) -> Prospect:
        prospect = await self.get_prospect(prospect_id)
        self._check_version(prospect.version, data.expected_version, "Prospect")
        if data.owner_employee_id is not None:
            await self._validate_active_employee(data.owner_employee_id, prospect.company_id)
        if data.parent_prospect_id is not None:
            await self._validate_prospect_parent_no_cycle(
                prospect_id=prospect.id,
                parent_id=data.parent_prospect_id,
                company_id=prospect.company_id,
            )

        updates = data.model_dump(exclude_unset=True, exclude={"expected_version"})
        for field, value in updates.items():
            if isinstance(value, str):
                value = value.strip()
                if field == "email":
                    value = value.lower()
            setattr(prospect, field, value)
        prospect.version += 1
        await self.session.flush()
        await self.session.refresh(prospect)

        await record_audit_event(
            self.session,
            action="crm.prospect.updated",
            resource_type="prospect",
            resource_id=str(prospect.id),
            actor_id=actor_id,
            metadata={"company_id": str(prospect.company_id), "version": prospect.version},
        )
        return prospect

    # ------------------------------------------------------------------
    # Contacts
    # ------------------------------------------------------------------

    async def create_contact(self, data: ContactCreateRequest, *, actor_id: UUID) -> Contact:
        company = await self._require_active_company(data.company_id)
        if data.prospect_id is not None:
            await self._validate_prospect(data.prospect_id, company.id)
            if data.is_primary:
                await self.session.execute(
                    update(Contact)
                    .where(Contact.prospect_id == data.prospect_id, Contact.is_primary.is_(True))
                    .values(is_primary=False)
                )

        first = data.first_name.strip()
        last = data.last_name.strip()
        contact = Contact(
            company_id=company.id,
            prospect_id=data.prospect_id,
            first_name=first,
            last_name=last,
            display_name=data.display_name.strip() if data.display_name else f"{first} {last}",
            email=data.email.strip().lower() if data.email else None,
            phone=data.phone.strip() if data.phone else None,
            job_title=data.job_title.strip() if data.job_title else None,
            contact_type=data.contact_type,
            decision_authority=data.decision_authority,
            is_primary=data.is_primary,
            additional_phones=list(data.additional_phones),
            additional_emails=list(data.additional_emails),
            social_profiles=dict(data.social_profiles),
            tags=list(data.tags),
            custom_fields=dict(data.custom_fields),
            sensitive_metadata=dict(data.sensitive_metadata),
            notes=data.notes,
            status="active",
            version=1,
            created_by=actor_id,
        )
        self.session.add(contact)
        await self.session.flush()
        await self.session.refresh(contact)

        await record_audit_event(
            self.session,
            action="crm.contact.created",
            resource_type="contact",
            resource_id=str(contact.id),
            actor_id=actor_id,
            metadata={"company_id": str(company.id)},
        )
        return contact

    async def list_contacts(
        self,
        *,
        page: int = 1,
        page_size: int = 25,
        company_id: UUID | None = None,
        prospect_id: UUID | None = None,
        q: str | None = None,
        sort: str | None = None,
    ) -> tuple[list[Contact], int]:
        base = select(Contact)
        if company_id is not None:
            base = base.where(Contact.company_id == company_id)
        if prospect_id is not None:
            base = base.where(Contact.prospect_id == prospect_id)
        if q:
            pattern = f"%{q.strip()}%"
            base = base.where(Contact.display_name.ilike(pattern) | Contact.email.ilike(pattern))

        total = int(
            (
                await self.session.execute(select(func.count()).select_from(base.subquery()))
            ).scalar_one()
        )
        stmt = _apply_sort(
            base,
            sort,
            {"display_name": Contact.display_name, "created_at": Contact.created_at},
            Contact.created_at,
        )
        items = list(
            (await self.session.execute(stmt.offset((page - 1) * page_size).limit(page_size)))
            .scalars()
            .all()
        )
        return items, total

    async def get_contact(self, contact_id: UUID) -> Contact:
        contact = await self.session.get(Contact, contact_id)
        if contact is None:
            raise NotFoundError("Contact not found.")
        return contact

    async def update_contact(
        self, contact_id: UUID, data: ContactUpdateRequest, *, actor_id: UUID
    ) -> Contact:
        contact = await self.get_contact(contact_id)
        self._check_version(contact.version, data.expected_version, "Contact")
        if data.prospect_id is not None:
            await self._validate_prospect(data.prospect_id, contact.company_id)

        target_prospect_id = (
            data.prospect_id if data.prospect_id is not None else contact.prospect_id
        )
        if data.is_primary is True and target_prospect_id is not None:
            await self.session.execute(
                update(Contact)
                .where(
                    Contact.prospect_id == target_prospect_id,
                    Contact.id != contact.id,
                    Contact.is_primary.is_(True),
                )
                .values(is_primary=False)
            )

        updates = data.model_dump(exclude_unset=True, exclude={"expected_version"})
        for field, value in updates.items():
            if isinstance(value, str):
                value = value.strip()
                if field == "email":
                    value = value.lower()
            setattr(contact, field, value)
        contact.version += 1
        await self.session.flush()
        await self.session.refresh(contact)

        await record_audit_event(
            self.session,
            action="crm.contact.updated",
            resource_type="contact",
            resource_id=str(contact.id),
            actor_id=actor_id,
            metadata={"company_id": str(contact.company_id), "version": contact.version},
        )
        return contact

    # ------------------------------------------------------------------
    # Leads, Assignment & Idempotent Conversion
    # ------------------------------------------------------------------

    async def create_lead(self, data: LeadCreateRequest, *, actor_id: UUID) -> Lead:
        company = await self._require_active_company(data.company_id)
        if data.source_id is not None:
            await self._validate_source(data.source_id, company.id)
        if data.assigned_employee_id is not None:
            await self._validate_active_employee(data.assigned_employee_id, company.id)

        lead = Lead(
            company_id=company.id,
            lead_number=data.lead_number.strip().upper(),
            title=data.title.strip(),
            lead_type=data.lead_type,
            contact_name=data.contact_name.strip() if data.contact_name else None,
            contact_email=data.contact_email.strip().lower() if data.contact_email else None,
            contact_phone=data.contact_phone.strip() if data.contact_phone else None,
            prospect_name=data.prospect_name.strip() if data.prospect_name else None,
            source_id=data.source_id,
            status="new",
            rating=data.rating,
            priority=data.priority,
            industry=data.industry.strip() if data.industry else None,
            estimated_value=data.estimated_value,
            currency=data.currency.strip().upper(),
            assigned_employee_id=data.assigned_employee_id,
            qualification_status=data.qualification_status,
            next_follow_up_date=data.next_follow_up_date,
            description=data.description,
            version=1,
            created_by=actor_id,
        )
        try:
            async with self.session.begin_nested():
                self.session.add(lead)
                await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError(
                f"Lead number '{lead.lead_number}' already exists in this company."
            ) from exc

        await self.session.refresh(lead)
        if lead.assigned_employee_id is not None:
            self.session.add(
                LeadAssignmentHistory(
                    company_id=company.id,
                    lead_id=lead.id,
                    previous_employee_id=None,
                    assigned_employee_id=lead.assigned_employee_id,
                    reason="Initial lead assignment",
                    assigned_by=actor_id,
                )
            )
            await self.session.flush()

        await record_audit_event(
            self.session,
            action="crm.lead.created",
            resource_type="lead",
            resource_id=str(lead.id),
            actor_id=actor_id,
            metadata={"company_id": str(company.id), "lead_number": lead.lead_number},
        )
        return lead

    async def list_leads(
        self,
        *,
        page: int = 1,
        page_size: int = 25,
        company_id: UUID | None = None,
        status_filter: str | None = None,
        assigned_employee_id: UUID | None = None,
        source_id: UUID | None = None,
        priority: str | None = None,
        q: str | None = None,
        sort: str | None = None,
    ) -> tuple[list[Lead], int]:
        base = select(Lead)
        if company_id is not None:
            base = base.where(Lead.company_id == company_id)
        if status_filter:
            base = base.where(Lead.status == status_filter)
        if assigned_employee_id is not None:
            base = base.where(Lead.assigned_employee_id == assigned_employee_id)
        if source_id is not None:
            base = base.where(Lead.source_id == source_id)
        if priority:
            base = base.where(Lead.priority == priority)
        if q:
            pattern = f"%{q.strip()}%"
            base = base.where(
                Lead.title.ilike(pattern)
                | Lead.lead_number.ilike(pattern)
                | Lead.prospect_name.ilike(pattern)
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
                "lead_number": Lead.lead_number,
                "status": Lead.status,
                "priority": Lead.priority,
                "next_follow_up_date": Lead.next_follow_up_date,
                "created_at": Lead.created_at,
            },
            Lead.created_at,
        )
        items = list(
            (await self.session.execute(stmt.offset((page - 1) * page_size).limit(page_size)))
            .scalars()
            .all()
        )
        return items, total

    async def get_lead(self, lead_id: UUID) -> Lead:
        lead = await self.session.get(Lead, lead_id)
        if lead is None:
            raise NotFoundError("Lead not found.")
        return lead

    async def update_lead(self, lead_id: UUID, data: LeadUpdateRequest, *, actor_id: UUID) -> Lead:
        lead = await self.get_lead(lead_id)
        if lead.status == "converted":
            raise ConflictError("Converted leads are immutable.")
        self._check_version(lead.version, data.expected_version, "Lead")
        if data.source_id is not None:
            await self._validate_source(data.source_id, lead.company_id)

        updates = data.model_dump(exclude_unset=True, exclude={"expected_version"})
        for field, value in updates.items():
            if isinstance(value, str):
                value = value.strip()
                if field == "currency":
                    value = value.upper()
                elif field == "contact_email":
                    value = value.lower()
            setattr(lead, field, value)
        lead.version += 1
        await self.session.flush()
        await self.session.refresh(lead)

        await record_audit_event(
            self.session,
            action="crm.lead.updated",
            resource_type="lead",
            resource_id=str(lead.id),
            actor_id=actor_id,
            metadata={"company_id": str(lead.company_id), "version": lead.version},
        )
        return lead

    async def assign_lead(self, lead_id: UUID, data: LeadAssignRequest, *, actor_id: UUID) -> Lead:
        lead = await self.get_lead(lead_id)
        if lead.status in ("converted", "archived"):
            raise ConflictError("Cannot reassign a converted or archived lead.")
        await self._validate_active_employee(data.assigned_employee_id, lead.company_id)

        prev_emp = lead.assigned_employee_id
        lead.assigned_employee_id = data.assigned_employee_id
        lead.version += 1
        self.session.add(
            LeadAssignmentHistory(
                company_id=lead.company_id,
                lead_id=lead.id,
                previous_employee_id=prev_emp,
                assigned_employee_id=data.assigned_employee_id,
                reason=data.reason.strip(),
                assigned_by=actor_id,
            )
        )
        await self.session.flush()
        await self.session.refresh(lead)

        await record_audit_event(
            self.session,
            action="crm.lead.assigned",
            resource_type="lead",
            resource_id=str(lead.id),
            actor_id=actor_id,
            metadata={
                "company_id": str(lead.company_id),
                "assigned_employee_id": str(data.assigned_employee_id),
            },
        )
        return lead

    async def list_lead_assignments(
        self, lead_id: UUID, *, page: int = 1, page_size: int = 25
    ) -> tuple[list[LeadAssignmentHistory], int]:
        await self.get_lead(lead_id)
        base = select(LeadAssignmentHistory).where(LeadAssignmentHistory.lead_id == lead_id)
        total = int(
            (
                await self.session.execute(select(func.count()).select_from(base.subquery()))
            ).scalar_one()
        )
        stmt = (
            base.order_by(desc(LeadAssignmentHistory.assigned_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list((await self.session.execute(stmt)).scalars().all())
        return items, total

    async def convert_lead(
        self, lead_id: UUID, data: LeadConvertRequest, *, actor_id: UUID
    ) -> LeadConversionResponse:
        lead = (
            await self.session.execute(select(Lead).where(Lead.id == lead_id).with_for_update())
        ).scalar_one_or_none()
        if lead is None:
            raise NotFoundError("Lead not found.")

        # Idempotent replay vs duplicate conversion prevention
        if lead.status == "converted":
            if (
                data.idempotency_key
                and lead.conversion_idempotency_key
                and data.idempotency_key == lead.conversion_idempotency_key
                and lead.converted_prospect_id is not None
            ):
                return LeadConversionResponse(
                    lead=LeadResponse.model_validate(lead),
                    prospect_id=lead.converted_prospect_id,
                    contact_id=lead.converted_contact_id,
                    opportunity_id=lead.converted_opportunity_id,
                    idempotent_replay=True,
                )
            raise ConflictError("Lead has already been converted.")

        if lead.status == "archived":
            raise ConflictError("Archived leads cannot be converted.")

        owner_id = data.owner_employee_id or lead.assigned_employee_id
        if owner_id is not None:
            await self._validate_active_employee(owner_id, lead.company_id)

        # 1. Create or associate Prospect
        if data.existing_prospect_id is not None:
            prospect = await self._validate_prospect(data.existing_prospect_id, lead.company_id)
        else:
            p_name = (
                data.prospect_name or lead.prospect_name or lead.contact_name or lead.title
            ).strip()
            prospect = Prospect(
                company_id=lead.company_id,
                name=p_name,
                industry=lead.industry,
                phone=lead.contact_phone,
                email=lead.contact_email,
                source_id=lead.source_id,
                owner_employee_id=owner_id,
                status="active",
                version=1,
                created_by=actor_id,
            )
            self.session.add(prospect)
            await self.session.flush()

        # 2. Optionally create Contact
        contact_id: UUID | None = None
        if data.create_contact:
            first, last = self._split_contact_name(
                data.contact_first_name, data.contact_last_name, lead.contact_name
            )
            contact = Contact(
                company_id=lead.company_id,
                prospect_id=prospect.id,
                first_name=first,
                last_name=last,
                display_name=f"{first} {last}".strip(),
                email=lead.contact_email,
                phone=lead.contact_phone,
                contact_type="decision_maker",
                is_primary=True,
                status="active",
                version=1,
                created_by=actor_id,
            )
            self.session.add(contact)
            await self.session.flush()
            contact_id = contact.id

        # 3. Optionally create Opportunity (uses configurable pipeline & stage!)
        opportunity_id: UUID | None = None
        if data.create_opportunity:
            pipeline, stage = await self._resolve_conversion_pipeline_and_stage(
                company_id=lead.company_id,
                pipeline_id=data.pipeline_id,
                stage_id=data.stage_id,
            )
            opp_num = (
                data.opportunity_number.strip().upper()
                if data.opportunity_number
                else f"OPP-{uuid4().hex[:8].upper()}"
            )
            opp = Opportunity(
                company_id=lead.company_id,
                opportunity_number=opp_num,
                title=(data.opportunity_title or lead.title).strip(),
                prospect_id=prospect.id,
                primary_contact_id=contact_id,
                pipeline_id=pipeline.id,
                stage_id=stage.id,
                owner_employee_id=owner_id,
                estimated_value=lead.estimated_value or Decimal("0.00"),
                currency=lead.currency,
                probability_percent=stage.probability_percent,
                status="open",
                description=lead.description,
                version=1,
                created_by=actor_id,
            )
            try:
                async with self.session.begin_nested():
                    self.session.add(opp)
                    await self.session.flush()
            except IntegrityError as exc:
                raise ConflictError(
                    f"Opportunity number '{opp_num}' already exists in this company."
                ) from exc

            self.session.add(
                OpportunityStageHistory(
                    company_id=lead.company_id,
                    opportunity_id=opp.id,
                    from_pipeline_id=None,
                    to_pipeline_id=pipeline.id,
                    from_stage_id=None,
                    to_stage_id=stage.id,
                    from_probability=None,
                    to_probability=stage.probability_percent,
                    reason=f"Created from lead {lead.lead_number}",
                    changed_by=actor_id,
                )
            )
            opportunity_id = opp.id

        # 4. Mark lead converted (preserving original history; NEVER creates client/tenant)
        lead.status = "converted"
        lead.qualification_status = "qualified"
        lead.converted_at = datetime.now(UTC)
        lead.converted_by = actor_id
        lead.converted_prospect_id = prospect.id
        lead.converted_contact_id = contact_id
        lead.converted_opportunity_id = opportunity_id
        lead.conversion_idempotency_key = data.idempotency_key
        lead.version += 1
        await self.session.flush()
        await self.session.refresh(lead)

        await record_audit_event(
            self.session,
            action="crm.lead.converted",
            resource_type="lead",
            resource_id=str(lead.id),
            actor_id=actor_id,
            metadata={
                "company_id": str(lead.company_id),
                "prospect_id": str(prospect.id),
                "opportunity_id": str(opportunity_id) if opportunity_id else None,
            },
        )
        return LeadConversionResponse(
            lead=LeadResponse.model_validate(lead),
            prospect_id=prospect.id,
            contact_id=contact_id,
            opportunity_id=opportunity_id,
            idempotent_replay=False,
        )

    # ------------------------------------------------------------------
    # Sales Pipelines & Stages
    # ------------------------------------------------------------------

    async def create_pipeline(
        self, data: PipelineCreateRequest, *, actor_id: UUID
    ) -> SalesPipeline:
        company = await self._require_active_company(data.company_id)
        if data.is_default:
            await self.session.execute(
                update(SalesPipeline)
                .where(SalesPipeline.company_id == company.id, SalesPipeline.is_default.is_(True))
                .values(is_default=False)
            )
        pipeline = SalesPipeline(
            company_id=company.id,
            name=data.name.strip(),
            description=data.description.strip() if data.description else None,
            is_default=data.is_default,
            is_active=True,
            version=1,
            created_by=actor_id,
        )
        try:
            async with self.session.begin_nested():
                self.session.add(pipeline)
                await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError(
                "A pipeline with this name already exists in this company."
            ) from exc
        await self.session.refresh(pipeline)
        await record_audit_event(
            self.session,
            action="crm.pipeline.created",
            resource_type="sales_pipeline",
            resource_id=str(pipeline.id),
            actor_id=actor_id,
            metadata={"company_id": str(company.id), "name": pipeline.name},
        )
        return pipeline

    async def list_pipelines(
        self, *, company_id: UUID | None = None, page: int = 1, page_size: int = 25
    ) -> tuple[list[SalesPipeline], int]:
        base = select(SalesPipeline)
        if company_id is not None:
            base = base.where(SalesPipeline.company_id == company_id)
        total = int(
            (
                await self.session.execute(select(func.count()).select_from(base.subquery()))
            ).scalar_one()
        )
        stmt = (
            base.order_by(desc(SalesPipeline.is_default), asc(SalesPipeline.name))
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list((await self.session.execute(stmt)).scalars().all())
        return items, total

    async def update_pipeline(
        self, pipeline_id: UUID, data: PipelineUpdateRequest, *, actor_id: UUID
    ) -> SalesPipeline:
        pipeline = await self.session.get(SalesPipeline, pipeline_id)
        if pipeline is None:
            raise NotFoundError("Sales pipeline not found.")
        self._check_version(pipeline.version, data.expected_version, "SalesPipeline")

        if data.is_default is True:
            await self.session.execute(
                update(SalesPipeline)
                .where(
                    SalesPipeline.company_id == pipeline.company_id,
                    SalesPipeline.id != pipeline.id,
                    SalesPipeline.is_default.is_(True),
                )
                .values(is_default=False)
            )
        if data.name is not None:
            pipeline.name = data.name.strip()
        if data.description is not None:
            pipeline.description = data.description.strip()
        if data.is_default is not None:
            pipeline.is_default = data.is_default
        if data.is_active is not None:
            pipeline.is_active = data.is_active
        pipeline.version += 1

        try:
            async with self.session.begin_nested():
                await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Pipeline name conflict in this company.") from exc
        await self.session.refresh(pipeline)
        await record_audit_event(
            self.session,
            action="crm.pipeline.updated",
            resource_type="sales_pipeline",
            resource_id=str(pipeline.id),
            actor_id=actor_id,
            metadata={"company_id": str(pipeline.company_id), "version": pipeline.version},
        )
        return pipeline

    async def create_pipeline_stage(
        self, pipeline_id: UUID, data: PipelineStageCreateRequest, *, actor_id: UUID
    ) -> SalesPipelineStage:
        pipeline = await self.session.get(SalesPipeline, pipeline_id)
        if pipeline is None:
            raise NotFoundError("Sales pipeline not found.")
        stage = SalesPipelineStage(
            company_id=pipeline.company_id,
            pipeline_id=pipeline.id,
            name=data.name.strip(),
            stage_order=data.stage_order,
            probability_percent=data.probability_percent,
            category=data.category,
            required_fields=list(data.required_fields),
            entry_rules=dict(data.entry_rules),
            exit_rules=dict(data.exit_rules),
            stalled_after_days=data.stalled_after_days,
            is_active=True,
        )
        try:
            async with self.session.begin_nested():
                self.session.add(stage)
                await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Stage name or order already exists in this pipeline.") from exc
        await self.session.refresh(stage)
        await record_audit_event(
            self.session,
            action="crm.pipeline_stage.created",
            resource_type="sales_pipeline_stage",
            resource_id=str(stage.id),
            actor_id=actor_id,
            metadata={"pipeline_id": str(pipeline.id), "name": stage.name},
        )
        return stage

    async def list_pipeline_stages(self, pipeline_id: UUID) -> list[SalesPipelineStage]:
        pipeline = await self.session.get(SalesPipeline, pipeline_id)
        if pipeline is None:
            raise NotFoundError("Sales pipeline not found.")
        stmt = (
            select(SalesPipelineStage)
            .where(SalesPipelineStage.pipeline_id == pipeline_id)
            .order_by(asc(SalesPipelineStage.stage_order))
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def update_pipeline_stage(
        self, stage_id: UUID, data: PipelineStageUpdateRequest, *, actor_id: UUID
    ) -> SalesPipelineStage:
        stage = await self.session.get(SalesPipelineStage, stage_id)
        if stage is None:
            raise NotFoundError("Pipeline stage not found.")
        updates = data.model_dump(exclude_unset=True)
        for field, value in updates.items():
            setattr(stage, field, value.strip() if isinstance(value, str) else value)
        try:
            async with self.session.begin_nested():
                await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Stage name or order conflicts in this pipeline.") from exc
        await self.session.refresh(stage)
        await record_audit_event(
            self.session,
            action="crm.pipeline_stage.updated",
            resource_type="sales_pipeline_stage",
            resource_id=str(stage.id),
            actor_id=actor_id,
            metadata={"pipeline_id": str(stage.pipeline_id)},
        )
        return stage

    # ------------------------------------------------------------------
    # Opportunities & Stage Transitions
    # ------------------------------------------------------------------

    async def create_opportunity(
        self, data: OpportunityCreateRequest, *, actor_id: UUID
    ) -> Opportunity:
        company = await self._require_active_company(data.company_id)
        await self._validate_prospect(data.prospect_id, company.id)
        if data.primary_contact_id is not None:
            await self._validate_contact(data.primary_contact_id, company.id)
        pipeline, stage = await self._validate_pipeline_and_stage(
            company.id, data.pipeline_id, data.stage_id
        )
        if data.owner_employee_id is not None:
            await self._validate_active_employee(data.owner_employee_id, company.id)

        prob = (
            data.probability_percent
            if data.probability_percent is not None
            else stage.probability_percent
        )
        opp = Opportunity(
            company_id=company.id,
            opportunity_number=data.opportunity_number.strip().upper(),
            title=data.title.strip(),
            prospect_id=data.prospect_id,
            primary_contact_id=data.primary_contact_id,
            pipeline_id=pipeline.id,
            stage_id=stage.id,
            owner_employee_id=data.owner_employee_id,
            estimated_value=data.estimated_value,
            currency=data.currency.strip().upper(),
            expected_close_date=data.expected_close_date,
            probability_percent=prob,
            status=stage.category,
            closed_at=datetime.now(UTC) if stage.category in ("won", "lost") else None,
            description=data.description,
            version=1,
            created_by=actor_id,
        )
        try:
            async with self.session.begin_nested():
                self.session.add(opp)
                await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError(
                f"Opportunity number '{opp.opportunity_number}' already exists in this company."
            ) from exc

        self.session.add(
            OpportunityStageHistory(
                company_id=company.id,
                opportunity_id=opp.id,
                from_pipeline_id=None,
                to_pipeline_id=pipeline.id,
                from_stage_id=None,
                to_stage_id=stage.id,
                from_probability=None,
                to_probability=prob,
                reason="Initial opportunity creation",
                changed_by=actor_id,
            )
        )
        await self.session.flush()
        await self.session.refresh(opp)

        await record_audit_event(
            self.session,
            action="crm.opportunity.created",
            resource_type="opportunity",
            resource_id=str(opp.id),
            actor_id=actor_id,
            metadata={"company_id": str(company.id), "opportunity_number": opp.opportunity_number},
        )
        return opp

    async def list_opportunities(
        self,
        *,
        page: int = 1,
        page_size: int = 25,
        company_id: UUID | None = None,
        pipeline_id: UUID | None = None,
        stage_id: UUID | None = None,
        owner_employee_id: UUID | None = None,
        status_filter: str | None = None,
        q: str | None = None,
        sort: str | None = None,
    ) -> tuple[list[Opportunity], int]:
        base = select(Opportunity)
        if company_id is not None:
            base = base.where(Opportunity.company_id == company_id)
        if pipeline_id is not None:
            base = base.where(Opportunity.pipeline_id == pipeline_id)
        if stage_id is not None:
            base = base.where(Opportunity.stage_id == stage_id)
        if owner_employee_id is not None:
            base = base.where(Opportunity.owner_employee_id == owner_employee_id)
        if status_filter:
            base = base.where(Opportunity.status == status_filter)
        if q:
            pattern = f"%{q.strip()}%"
            base = base.where(
                Opportunity.title.ilike(pattern) | Opportunity.opportunity_number.ilike(pattern)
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
                "estimated_value": Opportunity.estimated_value,
                "expected_close_date": Opportunity.expected_close_date,
                "status": Opportunity.status,
                "created_at": Opportunity.created_at,
            },
            Opportunity.created_at,
        )
        items = list(
            (await self.session.execute(stmt.offset((page - 1) * page_size).limit(page_size)))
            .scalars()
            .all()
        )
        return items, total

    async def get_opportunity(self, opportunity_id: UUID) -> Opportunity:
        opp = await self.session.get(Opportunity, opportunity_id)
        if opp is None:
            raise NotFoundError("Opportunity not found.")
        return opp

    async def update_opportunity(
        self, opportunity_id: UUID, data: OpportunityUpdateRequest, *, actor_id: UUID
    ) -> Opportunity:
        opp = await self.get_opportunity(opportunity_id)
        self._check_version(opp.version, data.expected_version, "Opportunity")
        if data.primary_contact_id is not None:
            await self._validate_contact(data.primary_contact_id, opp.company_id)
        if data.owner_employee_id is not None:
            await self._validate_active_employee(data.owner_employee_id, opp.company_id)

        prev_close_date = opp.expected_close_date
        updates = data.model_dump(exclude_unset=True, exclude={"expected_version"})
        for field, value in updates.items():
            if isinstance(value, str):
                value = value.strip()
                if field == "currency":
                    value = value.upper()
            setattr(opp, field, value)
        if data.expected_close_date is not None and data.expected_close_date != prev_close_date:
            self.session.add(
                OpportunityCloseDateHistory(
                    opportunity_id=opp.id,
                    previous_close_date=prev_close_date,
                    new_close_date=data.expected_close_date,
                    reason="Expected close date updated",
                    changed_by=actor_id,
                )
            )
        opp.version += 1
        await self.session.flush()
        await self.session.refresh(opp)

        await record_audit_event(
            self.session,
            action="crm.opportunity.updated",
            resource_type="opportunity",
            resource_id=str(opp.id),
            actor_id=actor_id,
            metadata={"company_id": str(opp.company_id), "version": opp.version},
        )
        return opp

    async def change_opportunity_stage(
        self,
        opportunity_id: UUID,
        data: OpportunityStageChangeRequest,
        *,
        actor_id: UUID,
        can_close: bool,
    ) -> Opportunity:
        opp = (
            await self.session.execute(
                select(Opportunity).where(Opportunity.id == opportunity_id).with_for_update()
            )
        ).scalar_one_or_none()
        if opp is None:
            raise NotFoundError("Opportunity not found.")
        self._check_version(opp.version, data.expected_version, "Opportunity")

        target_pipeline_id = data.pipeline_id or opp.pipeline_id
        pipeline, stage = await self._validate_pipeline_and_stage(
            opp.company_id, target_pipeline_id, data.stage_id
        )
        if stage.category in ("won", "lost") and not can_close:
            raise ForbiddenError("Permission 'crm:opportunities:close' is required to close deals.")

        # Validate target stage required_fields before allowing stage transition
        for req_field in stage.required_fields or []:
            val = getattr(opp, req_field, None)
            if val is None and req_field == "win_loss_reason":
                val = data.win_loss_reason
            if val is None or (isinstance(val, str) and not val.strip()):
                raise AppError(
                    "STAGE_REQUIRED_FIELDS_MISSING",
                    f"Stage '{stage.name}' requires field '{req_field}' to be set.",
                )

        from_pipeline_id = opp.pipeline_id
        from_stage_id = opp.stage_id
        from_prob = opp.probability_percent
        to_prob = (
            data.probability_percent
            if data.probability_percent is not None
            else stage.probability_percent
        )

        # Calculate stage duration since previous stage change
        last_hist = (
            await self.session.execute(
                select(OpportunityStageHistory)
                .where(OpportunityStageHistory.opportunity_id == opp.id)
                .order_by(OpportunityStageHistory.changed_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        now = datetime.now(UTC)
        duration_sec = (
            max(0, int((now - last_hist.changed_at).total_seconds()))
            if last_hist is not None
            else None
        )

        opp.pipeline_id = pipeline.id
        opp.stage_id = stage.id
        opp.probability_percent = to_prob
        opp.status = stage.category
        if stage.category in ("won", "lost"):
            opp.closed_at = now
            opp.actual_close_date = now.date()
            opp.forecast_category = "closed" if stage.category == "won" else "omitted"
            opp.win_loss_reason = data.win_loss_reason or data.reason.strip()
        else:
            opp.closed_at = None
        opp.version += 1

        self.session.add(
            OpportunityStageHistory(
                company_id=opp.company_id,
                opportunity_id=opp.id,
                from_pipeline_id=from_pipeline_id,
                to_pipeline_id=pipeline.id,
                from_stage_id=from_stage_id,
                to_stage_id=stage.id,
                from_probability=from_prob,
                to_probability=to_prob,
                reason=data.reason.strip(),
                duration_seconds=duration_sec,
                changed_by=actor_id,
            )
        )
        await self.session.flush()
        await self.session.refresh(opp)

        audit_action = (
            f"crm.opportunity.closed_{stage.category}"
            if stage.category in ("won", "lost")
            else "crm.opportunity.stage_changed"
        )
        await record_audit_event(
            self.session,
            action=audit_action,
            resource_type="opportunity",
            resource_id=str(opp.id),
            actor_id=actor_id,
            metadata={
                "company_id": str(opp.company_id),
                "to_stage_id": str(stage.id),
                "status": opp.status,
            },
        )
        return opp

    async def list_opportunity_history(
        self, opportunity_id: UUID, *, page: int = 1, page_size: int = 25
    ) -> tuple[list[OpportunityStageHistory], int]:
        await self.get_opportunity(opportunity_id)
        base = select(OpportunityStageHistory).where(
            OpportunityStageHistory.opportunity_id == opportunity_id
        )
        total = int(
            (
                await self.session.execute(select(func.count()).select_from(base.subquery()))
            ).scalar_one()
        )
        stmt = (
            base.order_by(desc(OpportunityStageHistory.changed_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list((await self.session.execute(stmt)).scalars().all())
        return items, total

    # ------------------------------------------------------------------
    # Activities & Overdue Follow-ups
    # ------------------------------------------------------------------

    async def create_activity(self, data: ActivityCreateRequest, *, actor_id: UUID) -> Activity:
        company = await self._require_active_company(data.company_id)
        if data.start_time and data.end_time and data.end_time < data.start_time:
            raise AppError("INVALID_TIME_RANGE", "end_time cannot be earlier than start_time.")
        if data.assigned_employee_id is not None:
            await self._validate_active_employee(data.assigned_employee_id, company.id)
        if data.lead_id is not None:
            lead = await self.get_lead(data.lead_id)
            if lead.company_id != company.id:
                raise AppError("CROSS_COMPANY_RELATIONSHIP", "Lead belongs to another company.")
        if data.contact_id is not None:
            await self._validate_contact(data.contact_id, company.id)
        if data.prospect_id is not None:
            await self._validate_prospect(data.prospect_id, company.id)
        if data.opportunity_id is not None:
            opp = await self.get_opportunity(data.opportunity_id)
            if opp.company_id != company.id:
                raise AppError(
                    "CROSS_COMPANY_RELATIONSHIP", "Opportunity belongs to another company."
                )

        activity = Activity(
            company_id=company.id,
            activity_type=data.activity_type,
            subject=data.subject.strip(),
            description=data.description,
            due_date=data.due_date,
            start_time=data.start_time,
            end_time=data.end_time,
            assigned_employee_id=data.assigned_employee_id,
            lead_id=data.lead_id,
            contact_id=data.contact_id,
            prospect_id=data.prospect_id,
            opportunity_id=data.opportunity_id,
            status="open",
            created_by=actor_id,
        )
        self.session.add(activity)
        await self.session.flush()
        await self.session.refresh(activity)

        await record_audit_event(
            self.session,
            action="crm.activity.created",
            resource_type="activity",
            resource_id=str(activity.id),
            actor_id=actor_id,
            metadata={"company_id": str(company.id), "activity_type": activity.activity_type},
        )
        return activity

    async def list_activities(
        self,
        *,
        page: int = 1,
        page_size: int = 25,
        company_id: UUID | None = None,
        activity_type: str | None = None,
        status_filter: str | None = None,
        assigned_employee_id: UUID | None = None,
        lead_id: UUID | None = None,
        opportunity_id: UUID | None = None,
        overdue_only: bool = False,
    ) -> tuple[list[Activity], int]:
        base = select(Activity)
        if company_id is not None:
            base = base.where(Activity.company_id == company_id)
        if activity_type:
            base = base.where(Activity.activity_type == activity_type)
        if status_filter:
            base = base.where(Activity.status == status_filter)
        if assigned_employee_id is not None:
            base = base.where(Activity.assigned_employee_id == assigned_employee_id)
        if lead_id is not None:
            base = base.where(Activity.lead_id == lead_id)
        if opportunity_id is not None:
            base = base.where(Activity.opportunity_id == opportunity_id)
        if overdue_only:
            base = base.where(Activity.status == "open", Activity.due_date < date.today())

        total = int(
            (
                await self.session.execute(select(func.count()).select_from(base.subquery()))
            ).scalar_one()
        )
        stmt = (
            base.order_by(asc(Activity.due_date), desc(Activity.created_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list((await self.session.execute(stmt)).scalars().all())
        return items, total

    async def update_activity(
        self, activity_id: UUID, data: ActivityUpdateRequest, *, actor_id: UUID
    ) -> Activity:
        activity = await self.session.get(Activity, activity_id)
        if activity is None:
            raise NotFoundError("Activity not found.")
        if data.assigned_employee_id is not None:
            await self._validate_active_employee(data.assigned_employee_id, activity.company_id)

        updates = data.model_dump(exclude_unset=True)
        for field, value in updates.items():
            setattr(activity, field, value.strip() if isinstance(value, str) else value)
        if data.status == "completed" and activity.completed_at is None:
            activity.completed_at = datetime.now(UTC)
        await self.session.flush()
        await self.session.refresh(activity)

        await record_audit_event(
            self.session,
            action="crm.activity.updated",
            resource_type="activity",
            resource_id=str(activity.id),
            actor_id=actor_id,
            metadata={"company_id": str(activity.company_id), "status": activity.status},
        )
        return activity

    # ------------------------------------------------------------------
    # Employee Workload Reassignment & Sales Summary
    # ------------------------------------------------------------------

    async def reassign_employee_workload(
        self, data: EmployeeWorkloadReassignRequest, *, actor_id: UUID
    ) -> EmployeeWorkloadReassignResponse:
        await self._require_active_company(data.company_id)
        if data.from_employee_id == data.to_employee_id:
            raise AppError("INVALID_REASSIGNMENT", "Source and target employees must differ.")
        await self._validate_active_employee(data.to_employee_id, data.company_id)

        # Reassign open leads with full assignment history
        open_leads = list(
            (
                await self.session.execute(
                    select(Lead).where(
                        Lead.company_id == data.company_id,
                        Lead.assigned_employee_id == data.from_employee_id,
                        Lead.status.notin_(("converted", "archived")),
                    )
                )
            )
            .scalars()
            .all()
        )
        for lead in open_leads:
            lead.assigned_employee_id = data.to_employee_id
            lead.version += 1
            self.session.add(
                LeadAssignmentHistory(
                    company_id=data.company_id,
                    lead_id=lead.id,
                    previous_employee_id=data.from_employee_id,
                    assigned_employee_id=data.to_employee_id,
                    reason=data.reason.strip(),
                    assigned_by=actor_id,
                )
            )

        open_opps = list(
            (
                await self.session.execute(
                    select(Opportunity).where(
                        Opportunity.company_id == data.company_id,
                        Opportunity.owner_employee_id == data.from_employee_id,
                        Opportunity.status == "open",
                    )
                )
            )
            .scalars()
            .all()
        )
        for opp in open_opps:
            opp.owner_employee_id = data.to_employee_id
            opp.version += 1

        open_acts = list(
            (
                await self.session.execute(
                    select(Activity).where(
                        Activity.company_id == data.company_id,
                        Activity.assigned_employee_id == data.from_employee_id,
                        Activity.status == "open",
                    )
                )
            )
            .scalars()
            .all()
        )
        for act in open_acts:
            act.assigned_employee_id = data.to_employee_id

        await self.session.flush()
        await record_audit_event(
            self.session,
            action="crm.employee.workload_reassigned",
            resource_type="employee",
            resource_id=str(data.from_employee_id),
            actor_id=actor_id,
            metadata={
                "company_id": str(data.company_id),
                "to_employee_id": str(data.to_employee_id),
                "leads": len(open_leads),
                "opportunities": len(open_opps),
                "activities": len(open_acts),
            },
        )
        return EmployeeWorkloadReassignResponse(
            reassigned_leads=len(open_leads),
            reassigned_opportunities=len(open_opps),
            reassigned_activities=len(open_acts),
        )

    async def get_company_summary(
        self, company_id: UUID, *, base_currency: str | None = None
    ) -> CRMSummaryResponse:
        company = await self._require_active_company(company_id)
        target_ccy = (base_currency or getattr(company, "currency", None) or "USD").strip().upper()
        fx = CurrencyService(self.session)

        total_leads = int(
            (
                await self.session.execute(
                    select(func.count()).select_from(Lead).where(Lead.company_id == company_id)
                )
            ).scalar_one()
        )
        converted_leads = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(Lead)
                    .where(Lead.company_id == company_id, Lead.status == "converted")
                )
            ).scalar_one()
        )
        open_leads = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(Lead)
                    .where(
                        Lead.company_id == company_id,
                        Lead.status.notin_(("converted", "archived")),
                    )
                )
            ).scalar_one()
        )
        total_prospects = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(Prospect)
                    .where(Prospect.company_id == company_id)
                )
            ).scalar_one()
        )
        opps = list(
            (
                await self.session.execute(
                    select(Opportunity).where(Opportunity.company_id == company_id)
                )
            )
            .scalars()
            .all()
        )
        open_opps = [o for o in opps if o.status == "open"]
        won_opps = [o for o in opps if o.status == "won"]
        lost_opps = [o for o in opps if o.status == "lost"]

        total_val = Decimal("0.00")
        weighted_val = Decimal("0.00")
        ccy_breakdown: dict[str, Decimal] = {}
        for o in open_opps:
            orig_amt = Decimal(o.estimated_value)
            ccy_breakdown[o.currency] = ccy_breakdown.get(o.currency, Decimal("0.00")) + orig_amt
            norm_amt, _ = await fx.convert_amount(
                company_id=company_id,
                amount=orig_amt,
                from_currency=o.currency,
                to_currency=target_ccy,
            )
            total_val += norm_amt
            weighted_val += fx.round_currency(
                norm_amt * Decimal(o.probability_percent) / Decimal(100), target_ccy
            )

        overdue_acts = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(Activity)
                    .where(
                        Activity.company_id == company_id,
                        Activity.status == "open",
                        Activity.due_date < date.today(),
                    )
                )
            ).scalar_one()
        )
        return CRMSummaryResponse(
            company_id=company_id,
            total_leads=total_leads,
            open_leads=open_leads,
            converted_leads=converted_leads,
            total_prospects=total_prospects,
            open_opportunities=len(open_opps),
            won_opportunities=len(won_opps),
            lost_opportunities=len(lost_opps),
            total_pipeline_value=fx.round_currency(total_val, target_ccy),
            weighted_pipeline_value=fx.round_currency(weighted_val, target_ccy),
            base_currency=target_ccy,
            currency_breakdown={k: v.quantize(Decimal("0.01")) for k, v in ccy_breakdown.items()},
            overdue_activities=overdue_acts,
        )

    async def _validate_prospect_parent_no_cycle(
        self, *, prospect_id: UUID, parent_id: UUID, company_id: UUID
    ) -> None:
        if parent_id == prospect_id:
            raise ConflictError("Account cannot be its own parent.")
        cur_id: UUID | None = parent_id
        visited: set[UUID] = set()
        while cur_id is not None:
            if cur_id == prospect_id:
                raise ConflictError("Circular parent account hierarchy detected.")
            if cur_id in visited:
                break
            visited.add(cur_id)
            row = await self.session.get(Prospect, cur_id)
            if row is None or row.company_id != company_id:
                raise NotFoundError("Parent account not found in company.")
            cur_id = row.parent_prospect_id

    # ------------------------------------------------------------------
    # Validation Helpers
    # ------------------------------------------------------------------

    async def _require_active_company(self, company_id: UUID) -> Company:
        company = await self.session.get(Company, company_id)
        if company is None:
            raise NotFoundError("Company not found.")
        if company.status == "archived":
            raise ConflictError("Cannot perform CRM operations on an archived company.")
        return company

    async def _validate_active_employee(self, employee_id: UUID, company_id: UUID) -> Employee:
        emp = await self.session.get(Employee, employee_id)
        if emp is None:
            raise NotFoundError("Assigned employee not found.")
        if emp.company_id != company_id:
            raise AppError(
                "CROSS_COMPANY_RELATIONSHIP",
                "Assigned employee does not belong to the specified company.",
            )
        if emp.employment_status != "active":
            raise AppError(
                "INELIGIBLE_EMPLOYEE",
                "Only active employees can be assigned CRM ownership.",
            )
        return emp

    async def _validate_source(self, source_id: UUID, company_id: UUID) -> LeadSource:
        src = await self.session.get(LeadSource, source_id)
        if src is None or not src.is_active:
            raise NotFoundError("Lead source not found or inactive.")
        if src.company_id is not None and src.company_id != company_id:
            raise AppError(
                "CROSS_COMPANY_RELATIONSHIP",
                "Lead source belongs to another company.",
            )
        return src

    async def _validate_prospect(self, prospect_id: UUID, company_id: UUID) -> Prospect:
        prospect = await self.session.get(Prospect, prospect_id)
        if prospect is None:
            raise NotFoundError("Prospect not found.")
        if prospect.company_id != company_id:
            raise AppError("CROSS_COMPANY_RELATIONSHIP", "Prospect belongs to another company.")
        return prospect

    async def _validate_contact(self, contact_id: UUID, company_id: UUID) -> Contact:
        contact = await self.session.get(Contact, contact_id)
        if contact is None:
            raise NotFoundError("Contact not found.")
        if contact.company_id != company_id:
            raise AppError("CROSS_COMPANY_RELATIONSHIP", "Contact belongs to another company.")
        return contact

    async def _validate_pipeline_and_stage(
        self, company_id: UUID, pipeline_id: UUID, stage_id: UUID
    ) -> tuple[SalesPipeline, SalesPipelineStage]:
        pipeline = await self.session.get(SalesPipeline, pipeline_id)
        if pipeline is None or not pipeline.is_active:
            raise NotFoundError("Sales pipeline not found or inactive.")
        if pipeline.company_id != company_id:
            raise AppError(
                "CROSS_COMPANY_RELATIONSHIP", "Sales pipeline belongs to another company."
            )
        stage = await self.session.get(SalesPipelineStage, stage_id)
        if stage is None or not stage.is_active:
            raise NotFoundError("Pipeline stage not found or inactive.")
        if stage.pipeline_id != pipeline.id:
            raise AppError(
                "INVALID_STAGE_FOR_PIPELINE",
                "Specified stage does not belong to the target sales pipeline.",
            )
        return pipeline, stage

    async def _resolve_conversion_pipeline_and_stage(
        self,
        *,
        company_id: UUID,
        pipeline_id: UUID | None,
        stage_id: UUID | None,
    ) -> tuple[SalesPipeline, SalesPipelineStage]:
        if pipeline_id is not None and stage_id is not None:
            return await self._validate_pipeline_and_stage(company_id, pipeline_id, stage_id)

        if pipeline_id is not None:
            pipeline = await self.session.get(SalesPipeline, pipeline_id)
            if pipeline is None or not pipeline.is_active or pipeline.company_id != company_id:
                raise NotFoundError("Sales pipeline not found for this company.")
        else:
            pipeline = (
                await self.session.execute(
                    select(SalesPipeline)
                    .where(
                        SalesPipeline.company_id == company_id,
                        SalesPipeline.is_active.is_(True),
                    )
                    .order_by(desc(SalesPipeline.is_default), asc(SalesPipeline.created_at))
                    .limit(1)
                )
            ).scalar_one_or_none()
            if pipeline is None:
                raise AppError(
                    "NO_PIPELINE_CONFIGURED",
                    "Configure an active sales pipeline before converting leads to opportunities.",
                )

        if stage_id is not None:
            return await self._validate_pipeline_and_stage(company_id, pipeline.id, stage_id)

        stage = (
            await self.session.execute(
                select(SalesPipelineStage)
                .where(
                    SalesPipelineStage.pipeline_id == pipeline.id,
                    SalesPipelineStage.is_active.is_(True),
                    SalesPipelineStage.category == "open",
                )
                .order_by(asc(SalesPipelineStage.stage_order))
                .limit(1)
            )
        ).scalar_one_or_none()
        if stage is None:
            raise AppError(
                "NO_OPEN_STAGE_CONFIGURED",
                "Target pipeline has no active open stages configured.",
            )
        return pipeline, stage

    @staticmethod
    def _split_contact_name(
        first_override: str | None, last_override: str | None, full_name: str | None
    ) -> tuple[str, str]:
        if first_override and last_override:
            return first_override.strip(), last_override.strip()
        parts = (full_name or "Primary Contact").strip().split()
        first = first_override or (parts[0] if parts else "Primary")
        last = last_override or (" ".join(parts[1:]) if len(parts) > 1 else "Contact")
        return first[:100], last[:100]

    @staticmethod
    def _check_version(current_version: int, expected_version: int | None, entity: str) -> None:
        if expected_version is not None and expected_version != current_version:
            raise ConflictError(
                f"{entity} has been modified concurrently "
                f"(expected version {expected_version}, current version {current_version})."
            )
