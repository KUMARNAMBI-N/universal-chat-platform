"""Module 5 Client Operations Service."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from app.infrastructure.storage import S3PresignedStorageClient, build_erp_storage_key
from app.modules.audit.service import record_audit_event
from app.modules.clients.models import Client, ClientContact
from app.modules.clients.models_operations import (
    ClientActivity,
    ClientCommunication,
    ClientDocument,
    ClientDocumentVersion,
    ClientNote,
    ClientOnboardingHistory,
    ClientOnboardingProfile,
    ClientOnboardingTask,
    ClientServiceHistory,
    ClientServiceRelationship,
)
from app.modules.clients.ports import (
    DefaultTenantProvisioningAdapter,
    TenantProvisioningPort,
)
from app.modules.clients.schemas_operations import (
    ClientActivityCreateRequest,
    ClientCommunicationCreateRequest,
    ClientDocumentCreateRequest,
    ClientNoteCreateRequest,
    ClientNoteUpdateRequest,
    ClientOnboardingInitRequest,
    ClientOnboardingTaskVerifyRequest,
    ClientServiceCreateRequest,
    ClientServiceTransitionRequest,
)
from app.modules.hr.models import Employee
from app.modules.notifications.outbox_service import enqueue_notification_outbox


class ClientOperationsService:
    """Manages onboarding, service relationships, comms, S3 docs, notes & activities."""

    def __init__(self, session: AsyncSession, settings: Settings | None = None) -> None:
        self.session = session
        self.settings = settings

    async def _require_client(self, client_id: UUID) -> Client:
        client = (
            await self.session.execute(
                select(Client).where(Client.id == client_id, Client.deleted_at.is_(None))
            )
        ).scalar_one_or_none()
        if client is None:
            raise NotFoundError("Client not found.")
        return client

    async def _require_active_employee(self, company_id: UUID, employee_id: UUID) -> Employee:
        emp = await self.session.get(Employee, employee_id)
        if emp is None or emp.company_id != company_id:
            raise NotFoundError("Employee not found in company.")
        if emp.employment_status not in ("active", "probation", "confirmed"):
            raise ConflictError("Inactive employee cannot be assigned.")
        return emp

    # --- Onboarding & Module 6 Handoff ---

    async def init_onboarding(
        self, client_id: UUID, data: ClientOnboardingInitRequest, *, actor_id: UUID
    ) -> ClientOnboardingProfile:
        client = await self._require_client(client_id)
        if data.onboarding_manager_employee_id is not None:
            await self._require_active_employee(
                client.company_id, data.onboarding_manager_employee_id
            )
        existing = (
            await self.session.execute(
                select(ClientOnboardingProfile).where(
                    ClientOnboardingProfile.client_id == client.id
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            return existing

        profile = ClientOnboardingProfile(
            company_id=client.company_id,
            client_id=client.id,
            onboarding_manager_employee_id=data.onboarding_manager_employee_id,
            status="in_progress",
            required_info_json=dict(data.required_info_json),
        )
        self.session.add(profile)
        await self.session.flush()

        for t in data.tasks:
            self.session.add(
                ClientOnboardingTask(
                    company_id=client.company_id,
                    profile_id=profile.id,
                    client_id=client.id,
                    title=str(t.get("title", "Onboarding step")),
                    category=str(t.get("category", "checklist")),
                    is_milestone=bool(t.get("is_milestone", False)),
                    is_required=bool(t.get("is_required", True)),
                    required_document_category=t.get("required_document_category"),
                )
            )
        self.session.add(
            ClientOnboardingHistory(
                company_id=client.company_id,
                client_id=client.id,
                event_type="initialized",
                from_status=None,
                to_status="in_progress",
                actor_id=actor_id,
            )
        )
        await self.session.flush()
        return profile

    async def verify_onboarding_task(
        self,
        client_id: UUID,
        task_id: UUID,
        data: ClientOnboardingTaskVerifyRequest,
        *,
        actor_id: UUID,
    ) -> ClientOnboardingTask:
        task = await self.session.get(ClientOnboardingTask, task_id)
        if task is None or task.client_id != client_id:
            raise NotFoundError("Onboarding task not found.")
        task.verification_status = data.verification_status
        task.notes = data.notes
        if data.verification_status in ("completed", "verified"):
            task.completed_at = datetime.now(UTC)

        await self.session.flush()
        all_tasks = (
            (
                await self.session.execute(
                    select(ClientOnboardingTask).where(ClientOnboardingTask.client_id == client_id)
                )
            )
            .scalars()
            .all()
        )
        req_tasks = [t for t in all_tasks if t.is_required]
        done = sum(1 for t in req_tasks if t.verification_status in ("completed", "verified"))
        profile = (
            await self.session.execute(
                select(ClientOnboardingProfile).where(
                    ClientOnboardingProfile.client_id == client_id
                )
            )
        ).scalar_one()
        profile.checklist_progress_percent = (
            int((done / len(req_tasks)) * 100) if req_tasks else 100
        )
        profile.missing_info_json = [
            t.title for t in req_tasks if t.verification_status not in ("completed", "verified")
        ]
        if profile.checklist_progress_percent == 100:
            profile.status = "pending_approval"
        self.session.add(
            ClientOnboardingHistory(
                company_id=task.company_id,
                client_id=client_id,
                event_type="task_updated",
                from_status=None,
                to_status=profile.status,
                notes=f"Task '{task.title}' -> {data.verification_status}",
                actor_id=actor_id,
            )
        )
        return task

    async def handoff_onboarding_to_provisioning(
        self,
        client_id: UUID,
        *,
        actor_id: UUID,
        provisioning_port: TenantProvisioningPort | None = None,
    ) -> ClientOnboardingProfile:
        client = await self._require_client(client_id)
        profile = (
            await self.session.execute(
                select(ClientOnboardingProfile).where(
                    ClientOnboardingProfile.client_id == client_id
                )
            )
        ).scalar_one_or_none()
        if profile is None:
            raise NotFoundError("Client onboarding profile not initialized.")
        if profile.missing_info_json:
            raise ConflictError("Required onboarding tasks remain incomplete.")

        adapter = provisioning_port or DefaultTenantProvisioningAdapter()
        res = await adapter.handoff_client_onboarding(
            company_id=client.company_id,
            client_id=client.id,
            client_number=client.client_number,
            client_name=client.name,
            requested_by=actor_id,
        )
        prev = profile.status
        profile.status = "handed_off_to_provisioning"
        profile.handoff_reference = res.handoff_reference
        profile.handoff_tenant_id = res.tenant_id
        profile.handoff_status = res.status
        profile.approved_by = actor_id
        profile.approved_at = datetime.now(UTC)
        profile.completed_at = datetime.now(UTC)

        self.session.add(
            ClientOnboardingHistory(
                company_id=client.company_id,
                client_id=client.id,
                event_type="module6_handoff",
                from_status=prev,
                to_status=profile.status,
                notes=f"Handoff ref: {res.handoff_reference}",
                actor_id=actor_id,
            )
        )
        await record_audit_event(
            self.session,
            action="clients.onboarding.handed_off_to_m6",
            resource_type="client",
            resource_id=str(client.id),
            actor_id=actor_id,
            metadata={"handoff_reference": res.handoff_reference},
        )
        return profile

    # --- Service Relationships ---

    async def add_service_relationship(
        self, client_id: UUID, data: ClientServiceCreateRequest, *, actor_id: UUID
    ) -> ClientServiceRelationship:
        client = await self._require_client(client_id)
        if data.owner_employee_id is not None:
            await self._require_active_employee(client.company_id, data.owner_employee_id)
        rel = ClientServiceRelationship(
            company_id=client.company_id,
            client_id=client.id,
            item_type=data.item_type,
            external_catalogue_item_id=data.external_catalogue_item_id,
            item_code=data.item_code,
            item_name=data.item_name,
            external_contract_id=data.external_contract_id,
            owner_employee_id=data.owner_employee_id,
            delivery_team_id=data.delivery_team_id,
            start_date=data.start_date,
            end_date=data.end_date,
            renewal_date=data.renewal_date,
            status="active",
            tier_or_plan=data.tier_or_plan,
            notes=data.notes,
        )
        self.session.add(rel)
        await self.session.flush()
        self.session.add(
            ClientServiceHistory(
                company_id=client.company_id,
                service_relationship_id=rel.id,
                action="created",
                from_status=None,
                to_status="active",
                changed_by=actor_id,
            )
        )
        return rel

    async def transition_service_relationship(
        self,
        client_id: UUID,
        service_id: UUID,
        data: ClientServiceTransitionRequest,
        *,
        actor_id: UUID,
    ) -> ClientServiceRelationship:
        rel = await self.session.get(ClientServiceRelationship, service_id)
        if rel is None or rel.client_id != client_id:
            raise NotFoundError("Client service relationship not found.")
        status_map = {
            "activate": "active",
            "suspend": "suspended",
            "upgrade": "upgraded",
            "downgrade": "downgraded",
            "cancel": "cancelled",
        }
        prev = rel.status
        rel.status = status_map[data.action]
        if data.tier_or_plan is not None:
            rel.tier_or_plan = data.tier_or_plan
        rel.version += 1
        self.session.add(
            ClientServiceHistory(
                company_id=rel.company_id,
                service_relationship_id=rel.id,
                action=data.action,
                from_status=prev,
                to_status=rel.status,
                reason=data.reason,
                changed_by=actor_id,
            )
        )
        return rel

    # --- Communications (Outbox + Consent) ---

    async def log_or_send_communication(
        self, client_id: UUID, data: ClientCommunicationCreateRequest, *, actor_id: UUID
    ) -> ClientCommunication:
        client = await self._require_client(client_id)
        consent_ok = True
        if data.related_contact_id is not None:
            contact = await self.session.get(ClientContact, data.related_contact_id)
            if contact is None or contact.client_id != client.id:
                raise NotFoundError("Related client contact not found.")
            if contact.consent_preferences.get("opted_out") is True:
                raise ConflictError("Contact has opted out of communications.")

        outbox_id: UUID | None = None
        status = "logged"
        if data.dispatch_via_outbox and data.channel == "email":
            recipient = str(data.to_email or client.primary_email or "")
            if not recipient:
                raise ConflictError("Recipient email is required for outbox dispatch.")
            if self.settings is not None:
                outbox = await enqueue_notification_outbox(
                    self.session,
                    settings=self.settings,
                    channel="email",
                    event_name="clients.communication.outbound",
                    template_code="email_verification",
                    recipient=recipient,
                    variables={"full_name": client.name, "action": data.subject},
                    idempotency_key=f"client-comm-{uuid4().hex}",
                )
                outbox_id = outbox.id
                status = "queued"

        comm = ClientCommunication(
            company_id=client.company_id,
            client_id=client.id,
            related_contact_id=data.related_contact_id,
            related_service_id=data.related_service_id,
            external_project_id=data.external_project_id,
            direction=data.direction,
            channel=data.channel,
            status=status,
            subject=data.subject,
            body=data.body,
            participants_json=list(data.participants_json),
            outbox_event_id=outbox_id,
            consent_verified=consent_ok,
        )
        client.last_activity_at = datetime.now(UTC)
        self.session.add(comm)
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="clients.communication.recorded",
            resource_type="client_communication",
            resource_id=str(comm.id),
            actor_id=actor_id,
        )
        return comm

    # --- Documents (S3 Object Storage & Signed URLs) ---

    async def create_document_upload(
        self, client_id: UUID, data: ClientDocumentCreateRequest, *, actor_id: UUID
    ) -> dict[str, Any]:
        client = await self._require_client(client_id)
        doc_id = uuid4()
        object_key = build_erp_storage_key(client.company_id, "clients", doc_id, data.file_name)
        doc = ClientDocument(
            id=doc_id,
            company_id=client.company_id,
            client_id=client.id,
            category=data.category,
            title=data.title,
            file_name=data.file_name,
            storage_key=object_key,
            mime_type=data.mime_type,
            file_size_bytes=data.file_size_bytes,
            expiry_date=data.expiry_date,
            retention_until=data.retention_until,
            access_level=data.access_level,
            uploaded_by=actor_id,
        )
        self.session.add(doc)
        await self.session.flush()
        self.session.add(
            ClientDocumentVersion(
                document_id=doc.id,
                version_number=1,
                storage_key=object_key,
                mime_type=data.mime_type,
                file_size_bytes=data.file_size_bytes,
                uploaded_by=actor_id,
            )
        )
        upload_url = ""
        if self.settings is not None:
            presigned = await S3PresignedStorageClient(
                self.settings
            ).create_presigned_upload_for_key(object_key=object_key)
            upload_url = presigned.upload_url
        return {"document": doc, "upload_url": upload_url}

    async def get_document_download(
        self, client_id: UUID, document_id: UUID, *, can_verify_or_restricted: bool
    ) -> dict[str, Any]:
        doc = await self.session.get(ClientDocument, document_id)
        if doc is None or doc.client_id != client_id or doc.deleted_at is not None:
            raise NotFoundError("Client document not found.")
        if doc.access_level == "restricted" and not can_verify_or_restricted:
            raise ForbiddenError(
                "Permission 'clients:documents:verify' required for restricted docs."
            )
        download_url = ""
        if self.settings is not None:
            presigned = await S3PresignedStorageClient(
                self.settings
            ).create_presigned_download_for_key(object_key=doc.storage_key)
            download_url = presigned.download_url
        return {"document": doc, "download_url": download_url}

    async def verify_document(
        self, client_id: UUID, document_id: UUID, *, status: str, actor_id: UUID
    ) -> ClientDocument:
        doc = await self.session.get(ClientDocument, document_id)
        if doc is None or doc.client_id != client_id or doc.deleted_at is not None:
            raise NotFoundError("Client document not found.")
        doc.verification_status = status
        doc.verified_by = actor_id
        doc.verified_at = datetime.now(UTC)
        await record_audit_event(
            self.session,
            action="clients.document.verified",
            resource_type="client_document",
            resource_id=str(doc.id),
            actor_id=actor_id,
            metadata={"status": status},
        )
        return doc

    # --- Notes & Activities ---

    async def create_note(
        self, client_id: UUID, data: ClientNoteCreateRequest, *, actor_id: UUID
    ) -> ClientNote:
        client = await self._require_client(client_id)
        note = ClientNote(
            company_id=client.company_id,
            client_id=client.id,
            category=data.category,
            visibility=data.visibility,
            is_pinned=data.is_pinned,
            title=data.title,
            body=data.body,
            related_contact_id=data.related_contact_id,
            related_service_id=data.related_service_id,
            external_project_id=data.external_project_id,
            author_id=actor_id,
        )
        self.session.add(note)
        await self.session.flush()
        return note

    async def list_notes(self, client_id: UUID, *, include_private: bool) -> list[ClientNote]:
        stmt = select(ClientNote).where(ClientNote.client_id == client_id)
        if not include_private:
            stmt = stmt.where(ClientNote.visibility != "private_internal")
        return list(
            (
                await self.session.execute(
                    stmt.order_by(ClientNote.is_pinned.desc(), ClientNote.created_at.desc())
                )
            )
            .scalars()
            .all()
        )

    async def update_note(
        self,
        client_id: UUID,
        note_id: UUID,
        data: ClientNoteUpdateRequest,
        *,
        actor_id: UUID,
        include_private: bool,
    ) -> ClientNote:
        note = await self.session.get(ClientNote, note_id)
        if note is None or note.client_id != client_id:
            raise NotFoundError("Client note not found.")
        if note.visibility == "private_internal" and not include_private:
            raise ForbiddenError("Permission 'clients:notes:private_read' required.")
        history = list(note.edit_history_json or [])
        history.append(
            {
                "previous_title": note.title,
                "previous_body": note.body,
                "edited_by": str(actor_id),
                "edited_at": datetime.now(UTC).isoformat(),
            }
        )
        if data.title is not None:
            note.title = data.title
        if data.body is not None:
            note.body = data.body
        if data.is_pinned is not None:
            note.is_pinned = data.is_pinned
        note.edit_history_json = history
        return note

    async def create_activity(
        self, client_id: UUID, data: ClientActivityCreateRequest, *, actor_id: UUID
    ) -> ClientActivity:
        client = await self._require_client(client_id)
        if data.assigned_employee_id is not None:
            await self._require_active_employee(client.company_id, data.assigned_employee_id)
        act = ClientActivity(
            company_id=client.company_id,
            client_id=client.id,
            activity_type=data.activity_type,
            subject=data.subject,
            description=data.description,
            due_date=data.due_date,
            reminder_at=data.reminder_at,
            assigned_employee_id=data.assigned_employee_id,
            created_by=actor_id,
        )
        client.last_activity_at = datetime.now(UTC)
        self.session.add(act)
        await self.session.flush()
        return act

    async def complete_activity(
        self, client_id: UUID, activity_id: UUID, *, outcome: str | None
    ) -> ClientActivity:
        act = await self.session.get(ClientActivity, activity_id)
        if act is None or act.client_id != client_id:
            raise NotFoundError("Client activity not found.")
        act.status = "completed"
        act.completed_at = datetime.now(UTC)
        act.outcome = outcome
        return act
