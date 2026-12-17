"""Module 5 Client Master Service: CRUD, CRM Conversion, Lifecycle, Hierarchy, Contacts & Merge."""

from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.modules.audit.service import record_audit_event
from app.modules.clients.models import (
    Client,
    ClientAccountTeamMember,
    ClientAddress,
    ClientContact,
    ClientContactRelationshipHistory,
    ClientIdentifier,
    ClientOwnershipHistory,
    ClientStatusHistory,
)
from app.modules.clients.models_intelligence import ClientSettings
from app.modules.clients.models_operations import (
    ClientActivity,
    ClientCommunication,
    ClientDocument,
    ClientNote,
    ClientServiceRelationship,
)
from app.modules.clients.schemas import (
    ClientAccountTeamAddRequest,
    ClientAddressCreateRequest,
    ClientContactCreateRequest,
    ClientContactUpdateRequest,
    ClientConvertFromCRMRequest,
    ClientCreateRequest,
    ClientIdentifierCreateRequest,
    ClientLifecycleTransitionRequest,
    ClientMergeRequest,
    ClientOwnershipTransferRequest,
    ClientUpdateRequest,
)
from app.modules.crm.models import Contact as CRMContact
from app.modules.crm.models import Opportunity as CRMOpportunity
from app.modules.crm.models import Prospect as CRMProspect
from app.modules.hr.models import Employee
from app.modules.organization.models import Company

_ALLOWED_CLIENT_TRANSITIONS: dict[str, set[str]] = {
    "prospect_linked": {"onboarding", "active", "closed", "archived"},
    "onboarding": {"active", "inactive", "suspended", "closed", "archived"},
    "active": {"inactive", "suspended", "dormant", "at_risk", "closed", "archived"},
    "inactive": {"active", "dormant", "closed", "archived"},
    "suspended": {"active", "inactive", "closed", "archived"},
    "dormant": {"active", "at_risk", "inactive", "closed", "archived"},
    "at_risk": {"active", "suspended", "dormant", "closed", "archived"},
    "closed": {"archived", "active"},
    "archived": {"inactive", "active"},
}


class ClientMasterService:
    """Manages internal client profiles, lifecycle, hierarchy, contacts, teams, and merges."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _require_company(self, company_id: UUID) -> Company:
        co = await self.session.get(Company, company_id)
        if co is None:
            raise NotFoundError("Company not found.")
        return co

    async def _require_active_employee(self, company_id: UUID, employee_id: UUID) -> Employee:
        emp = await self.session.get(Employee, employee_id)
        if emp is None or emp.company_id != company_id:
            raise NotFoundError("Employee not found in company.")
        if emp.employment_status not in ("active", "probation", "confirmed"):
            raise ConflictError(
                "Inactive or terminated employee cannot be assigned client ownership."
            )
        return emp

    async def _require_client(self, client_id: UUID, *, for_update: bool = False) -> Client:
        stmt = select(Client).where(Client.id == client_id, Client.deleted_at.is_(None))
        if for_update:
            stmt = stmt.with_for_update()
        client = (await self.session.execute(stmt)).scalar_one_or_none()
        if client is None:
            raise NotFoundError("Client not found.")
        return client

    async def _validate_parent_client(
        self, *, company_id: UUID, client_id: UUID | None, parent_client_id: UUID
    ) -> None:
        if client_id is not None and parent_client_id == client_id:
            raise ConflictError("Client cannot be its own parent.")
        parent = await self._require_client(parent_client_id)
        if parent.company_id != company_id:
            raise ConflictError("Parent client must belong to the same company.")
        visited: set[UUID] = {parent_client_id}
        cur_parent = parent.parent_client_id
        while cur_parent is not None:
            if client_id is not None and cur_parent == client_id:
                raise ConflictError("Circular client hierarchy detected.")
            if cur_parent in visited:
                raise ConflictError("Circular client hierarchy detected.")
            visited.add(cur_parent)
            node = await self.session.get(Client, cur_parent)
            cur_parent = node.parent_client_id if node else None

    async def _generate_client_number(self, company_id: UUID) -> str:
        settings_row = (
            await self.session.execute(
                select(ClientSettings).where(ClientSettings.company_id == company_id)
            )
        ).scalar_one_or_none()
        prefix = settings_row.number_prefix if settings_row else "CLI"
        return f"{prefix}-{uuid4().hex[:8].upper()}"

    async def create_client(self, data: ClientCreateRequest, *, actor_id: UUID) -> Client:
        await self._require_company(data.company_id)
        if data.owner_employee_id is not None:
            await self._require_active_employee(data.company_id, data.owner_employee_id)
        if data.secondary_owner_employee_id is not None:
            await self._require_active_employee(data.company_id, data.secondary_owner_employee_id)
        if data.parent_client_id is not None:
            await self._validate_parent_client(
                company_id=data.company_id,
                client_id=None,
                parent_client_id=data.parent_client_id,
            )

        number = data.client_number or await self._generate_client_number(data.company_id)
        client = Client(
            company_id=data.company_id,
            client_number=number,
            client_type=data.client_type,
            geographic_scope=data.geographic_scope,
            name=data.name,
            legal_name=data.legal_name,
            display_name=data.display_name or data.name,
            client_group=data.client_group,
            classification=data.classification,
            category=data.category,
            industry=data.industry,
            company_size=data.company_size,
            registration_number=data.registration_number,
            tax_id=data.tax_id,
            website=data.website,
            primary_email=str(data.primary_email) if data.primary_email else None,
            primary_phone=data.primary_phone,
            country=data.country,
            timezone=data.timezone,
            preferred_currency=data.preferred_currency.upper(),
            parent_client_id=data.parent_client_id,
            hierarchy_type=data.hierarchy_type,
            owner_employee_id=data.owner_employee_id,
            secondary_owner_employee_id=data.secondary_owner_employee_id,
            status="onboarding",
            source=data.source,
            tags=list(data.tags),
            custom_fields=dict(data.custom_fields),
            notes_summary=data.notes_summary,
            visibility_scope=data.visibility_scope,
            created_by=actor_id,
        )
        self.session.add(client)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Client number already exists for this company.") from exc

        self.session.add(
            ClientStatusHistory(
                company_id=data.company_id,
                client_id=client.id,
                from_status=None,
                to_status="onboarding",
                reason="Initial client creation",
                changed_by=actor_id,
            )
        )
        if data.owner_employee_id is not None:
            self.session.add(
                ClientOwnershipHistory(
                    company_id=data.company_id,
                    client_id=client.id,
                    previous_owner_employee_id=None,
                    new_owner_employee_id=data.owner_employee_id,
                    reason="Initial ownership assignment",
                    changed_by=actor_id,
                )
            )
        await record_audit_event(
            self.session,
            action="clients.client.created",
            resource_type="client",
            resource_id=str(client.id),
            actor_id=actor_id,
            metadata={"client_number": client.client_number, "company_id": str(data.company_id)},
        )
        return client

    async def convert_from_crm(
        self, data: ClientConvertFromCRMRequest, *, actor_id: UUID
    ) -> Client:
        await self._require_company(data.company_id)
        prospect = await self.session.get(CRMProspect, data.crm_prospect_id)
        if prospect is None or prospect.company_id != data.company_id:
            raise NotFoundError("CRM prospect not found in company.")

        existing = (
            await self.session.execute(
                select(Client).where(
                    Client.company_id == data.company_id,
                    Client.crm_prospect_id == prospect.id,
                    Client.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            return existing

        if data.crm_opportunity_id is not None:
            opp = await self.session.get(CRMOpportunity, data.crm_opportunity_id)
            if opp is None or opp.company_id != data.company_id:
                raise NotFoundError("CRM opportunity not found in company.")

        owner_id = data.owner_employee_id or prospect.owner_employee_id
        if owner_id is not None:
            await self._require_active_employee(data.company_id, owner_id)

        number = await self._generate_client_number(data.company_id)
        client = Client(
            company_id=data.company_id,
            client_number=number,
            client_type=data.client_type,
            name=prospect.name,
            display_name=prospect.name,
            classification=data.classification,
            industry=prospect.industry,
            company_size=prospect.company_size,
            registration_number=prospect.registration_number,
            tax_id=prospect.tax_id,
            website=prospect.website,
            primary_email=prospect.email,
            primary_phone=prospect.phone,
            country=prospect.country,
            crm_prospect_id=prospect.id,
            crm_opportunity_id=data.crm_opportunity_id,
            owner_employee_id=owner_id,
            status="prospect_linked",
            source="crm_conversion",
            tags=list(prospect.tags or []),
            created_by=actor_id,
        )
        self.session.add(client)
        await self.session.flush()

        self.session.add(
            ClientStatusHistory(
                company_id=data.company_id,
                client_id=client.id,
                from_status=None,
                to_status="prospect_linked",
                reason="Converted from CRM prospect",
                changed_by=actor_id,
            )
        )

        if data.copy_crm_contacts:
            crm_contacts = (
                (
                    await self.session.execute(
                        select(CRMContact).where(
                            CRMContact.company_id == data.company_id,
                            CRMContact.prospect_id == prospect.id,
                            CRMContact.merged_into_contact_id.is_(None),
                        )
                    )
                )
                .scalars()
                .all()
            )
            for idx, cc in enumerate(crm_contacts):
                self.session.add(
                    ClientContact(
                        company_id=data.company_id,
                        client_id=client.id,
                        crm_contact_id=cc.id,
                        first_name=cc.first_name,
                        last_name=cc.last_name,
                        full_name=cc.display_name,
                        job_title=cc.job_title,
                        email=cc.email,
                        phone=cc.phone,
                        contact_role="primary" if (idx == 0 or cc.is_primary) else "secondary",
                        is_primary=bool(idx == 0 or cc.is_primary),
                        owner_employee_id=owner_id,
                    )
                )

        await record_audit_event(
            self.session,
            action="clients.client.converted_from_crm",
            resource_type="client",
            resource_id=str(client.id),
            actor_id=actor_id,
            metadata={"crm_prospect_id": str(prospect.id)},
        )
        return client

    async def list_clients(
        self,
        *,
        company_id: UUID,
        q: str | None = None,
        status: str | None = None,
        industry: str | None = None,
        country: str | None = None,
        owner_employee_id: UUID | None = None,
        service_item_code: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[Client], int]:
        stmt = select(Client).where(Client.company_id == company_id, Client.deleted_at.is_(None))
        if status:
            stmt = stmt.where(Client.status == status)
        if industry:
            stmt = stmt.where(Client.industry == industry)
        if country:
            stmt = stmt.where(Client.country == country)
        if owner_employee_id:
            stmt = stmt.where(Client.owner_employee_id == owner_employee_id)
        if service_item_code:
            stmt = stmt.join(
                ClientServiceRelationship,
                ClientServiceRelationship.client_id == Client.id,
            ).where(ClientServiceRelationship.item_code == service_item_code)
        if q:
            pattern = f"%{q.strip()}%"
            stmt = stmt.where(
                or_(
                    Client.name.ilike(pattern),
                    Client.client_number.ilike(pattern),
                    Client.primary_email.ilike(pattern),
                    Client.primary_phone.ilike(pattern),
                    Client.registration_number.ilike(pattern),
                )
            )
        count_stmt = select(func.count()).select_from(stmt.subquery())
        total = int((await self.session.execute(count_stmt)).scalar_one())
        rows = (
            (
                await self.session.execute(
                    stmt.order_by(Client.created_at.desc())
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            )
            .scalars()
            .all()
        )
        return list(rows), total

    async def get_client(self, client_id: UUID) -> Client:
        return await self._require_client(client_id)

    async def update_client(
        self, client_id: UUID, data: ClientUpdateRequest, *, actor_id: UUID
    ) -> Client:
        client = await self._require_client(client_id, for_update=True)
        if client.status in ("archived", "closed"):
            raise ConflictError(
                "Archived or closed clients cannot be modified via standard update."
            )
        if data.expected_version != client.version:
            raise ConflictError("Optimistic concurrency conflict: client version mismatch.")

        if data.parent_client_id is not None:
            await self._validate_parent_client(
                company_id=client.company_id,
                client_id=client.id,
                parent_client_id=data.parent_client_id,
            )

        updates = data.model_dump(exclude_unset=True, exclude={"expected_version"})
        for field, value in updates.items():
            if field == "primary_email" and value is not None:
                setattr(client, field, str(value))
            elif field == "preferred_currency" and value is not None:
                setattr(client, field, str(value).upper())
            else:
                setattr(client, field, value)
        client.version += 1
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="clients.client.updated",
            resource_type="client",
            resource_id=str(client.id),
            actor_id=actor_id,
        )
        return client

    async def transition_lifecycle(
        self,
        client_id: UUID,
        data: ClientLifecycleTransitionRequest,
        *,
        actor_id: UUID,
    ) -> Client:
        client = await self._require_client(client_id, for_update=True)
        if data.expected_version is not None and data.expected_version != client.version:
            raise ConflictError("Client version mismatch during lifecycle transition.")
        allowed = _ALLOWED_CLIENT_TRANSITIONS.get(client.status, set())
        if data.target_status not in allowed:
            raise ConflictError(
                f"Invalid lifecycle transition from '{client.status}' to '{data.target_status}'."
            )

        prev_status = client.status
        client.status = data.target_status
        now = datetime.now(UTC)
        if data.target_status == "active":
            client.activated_at = now
        elif data.target_status == "suspended":
            client.suspended_at = now
        elif data.target_status == "closed":
            client.closed_at = now
        elif data.target_status == "archived":
            client.archived_at = now
        client.version += 1

        self.session.add(
            ClientStatusHistory(
                company_id=client.company_id,
                client_id=client.id,
                from_status=prev_status,
                to_status=data.target_status,
                reason=data.reason,
                effective_date=data.effective_date or date.today(),
                approved_by=actor_id,
                changed_by=actor_id,
            )
        )
        await record_audit_event(
            self.session,
            action="clients.client.lifecycle_changed",
            resource_type="client",
            resource_id=str(client.id),
            actor_id=actor_id,
            metadata={"from": prev_status, "to": data.target_status, "reason": data.reason},
        )
        return client

    async def transfer_ownership(
        self,
        client_id: UUID,
        data: ClientOwnershipTransferRequest,
        *,
        actor_id: UUID,
    ) -> Client:
        client = await self._require_client(client_id, for_update=True)
        await self._require_active_employee(client.company_id, data.new_owner_employee_id)
        if data.secondary_owner_employee_id is not None:
            await self._require_active_employee(client.company_id, data.secondary_owner_employee_id)
        prev_owner = client.owner_employee_id
        client.owner_employee_id = data.new_owner_employee_id
        if data.secondary_owner_employee_id is not None:
            client.secondary_owner_employee_id = data.secondary_owner_employee_id
        client.version += 1

        self.session.add(
            ClientOwnershipHistory(
                company_id=client.company_id,
                client_id=client.id,
                previous_owner_employee_id=prev_owner,
                new_owner_employee_id=data.new_owner_employee_id,
                reason=data.reason,
                changed_by=actor_id,
            )
        )
        await record_audit_event(
            self.session,
            action="clients.client.ownership_transferred",
            resource_type="client",
            resource_id=str(client.id),
            actor_id=actor_id,
            metadata={"new_owner": str(data.new_owner_employee_id)},
        )
        return client

    async def add_identifier(
        self, client_id: UUID, data: ClientIdentifierCreateRequest
    ) -> ClientIdentifier:
        client = await self._require_client(client_id)
        ident = ClientIdentifier(
            company_id=client.company_id,
            client_id=client.id,
            identifier_type=data.identifier_type.lower(),
            identifier_value=data.identifier_value.strip(),
            issuing_country=data.issuing_country,
            is_primary=data.is_primary,
        )
        self.session.add(ident)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Duplicate client identifier within company.") from exc
        return ident

    async def add_address(self, client_id: UUID, data: ClientAddressCreateRequest) -> ClientAddress:
        client = await self._require_client(client_id)
        addr = ClientAddress(
            company_id=client.company_id,
            client_id=client.id,
            address_type=data.address_type,
            label=data.label,
            line1=data.line1,
            line2=data.line2,
            city=data.city,
            state=data.state,
            postal_code=data.postal_code,
            country=data.country,
            is_primary=data.is_primary,
        )
        self.session.add(addr)
        await self.session.flush()
        return addr

    async def add_team_member(
        self, client_id: UUID, data: ClientAccountTeamAddRequest
    ) -> ClientAccountTeamMember:
        client = await self._require_client(client_id)
        await self._require_active_employee(client.company_id, data.employee_id)
        member = ClientAccountTeamMember(
            company_id=client.company_id,
            client_id=client.id,
            employee_id=data.employee_id,
            role_label=data.role_label,
            access_level=data.access_level,
        )
        self.session.add(member)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Employee is already on this client's account team.") from exc
        return member

    async def get_hierarchy_tree(self, client_id: UUID) -> dict[str, Any]:
        root = await self._require_client(client_id)
        children = (
            (
                await self.session.execute(
                    select(Client).where(
                        Client.parent_client_id == root.id,
                        Client.deleted_at.is_(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        return {
            "id": str(root.id),
            "client_number": root.client_number,
            "name": root.name,
            "parent_client_id": str(root.parent_client_id) if root.parent_client_id else None,
            "children": [
                {
                    "id": str(c.id),
                    "client_number": c.client_number,
                    "name": c.name,
                    "status": c.status,
                }
                for c in children
            ],
        }

    async def add_contact(
        self, client_id: UUID, data: ClientContactCreateRequest, *, actor_id: UUID
    ) -> ClientContact:
        client = await self._require_client(client_id)
        if data.crm_contact_id is not None:
            crm_c = await self.session.get(CRMContact, data.crm_contact_id)
            if crm_c is None or crm_c.company_id != client.company_id:
                raise NotFoundError("CRM contact not found in company.")
        if data.owner_employee_id is not None:
            await self._require_active_employee(client.company_id, data.owner_employee_id)

        contact = ClientContact(
            company_id=client.company_id,
            client_id=client.id,
            crm_contact_id=data.crm_contact_id,
            first_name=data.first_name,
            last_name=data.last_name,
            full_name=f"{data.first_name} {data.last_name}".strip(),
            job_title=data.job_title,
            department=data.department,
            email=str(data.email) if data.email else None,
            phone=data.phone,
            alt_phone=data.alt_phone,
            address=data.address,
            contact_role=data.contact_role,
            custom_role_label=data.custom_role_label,
            preferred_channel=data.preferred_channel,
            consent_preferences=dict(data.consent_preferences),
            owner_employee_id=data.owner_employee_id,
            is_primary=data.is_primary,
            notes=data.notes,
        )
        self.session.add(contact)
        await self.session.flush()
        self.session.add(
            ClientContactRelationshipHistory(
                company_id=client.company_id,
                client_id=client.id,
                contact_id=contact.id,
                event_type="created",
                details_json={"role": contact.contact_role, "channel": contact.preferred_channel},
                changed_by=actor_id,
            )
        )
        return contact

    async def update_contact(
        self,
        client_id: UUID,
        contact_id: UUID,
        data: ClientContactUpdateRequest,
        *,
        actor_id: UUID,
    ) -> ClientContact:
        contact = await self.session.get(ClientContact, contact_id)
        if contact is None or contact.client_id != client_id or contact.deleted_at is not None:
            raise NotFoundError("Client contact not found.")
        if data.expected_version != contact.version:
            raise ConflictError("Client contact version conflict.")

        updates = data.model_dump(exclude_unset=True, exclude={"expected_version"})
        for k, v in updates.items():
            if k == "email" and v is not None:
                setattr(contact, k, str(v))
            else:
                setattr(contact, k, v)
        contact.version += 1
        self.session.add(
            ClientContactRelationshipHistory(
                company_id=contact.company_id,
                client_id=client_id,
                contact_id=contact.id,
                event_type="updated",
                details_json=list(updates.keys()) if False else {"fields": list(updates.keys())},
                changed_by=actor_id,
            )
        )
        await self.session.flush()
        return contact

    async def merge_clients(self, data: ClientMergeRequest, *, actor_id: UUID) -> Client:
        if data.source_client_id == data.target_client_id:
            raise AppError("INVALID_MERGE", "Cannot merge a client into itself.")
        src = await self._require_client(data.source_client_id, for_update=True)
        tgt = await self._require_client(data.target_client_id, for_update=True)
        if src.company_id != tgt.company_id:
            raise ConflictError("Both clients must belong to the same company.")
        if src.merged_into_client_id is not None:
            raise ConflictError("Source client has already been merged.")

        rel_models: tuple[type[Any], ...] = (
            ClientContact,
            ClientServiceRelationship,
            ClientCommunication,
            ClientDocument,
            ClientNote,
            ClientActivity,
            ClientAddress,
        )
        for model in rel_models:
            rows: Any = (
                (await self.session.execute(select(model).where(model.client_id == src.id)))
                .scalars()
                .all()
            )
            for r in rows:
                r.client_id = tgt.id

        src.merged_into_client_id = tgt.id
        src.status = "archived"
        src.archived_at = datetime.now(UTC)
        tgt.version += 1

        self.session.add(
            ClientStatusHistory(
                company_id=src.company_id,
                client_id=src.id,
                from_status="active",
                to_status="archived",
                reason=f"Merged into {tgt.client_number}: {data.reason}",
                changed_by=actor_id,
            )
        )
        await record_audit_event(
            self.session,
            action="clients.client.merged",
            resource_type="client",
            resource_id=str(tgt.id),
            actor_id=actor_id,
            metadata={"source_client_id": str(src.id), "reason": data.reason},
        )
        await self.session.flush()
        return tgt
