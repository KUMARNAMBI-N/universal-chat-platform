"""Module 5 Client Intelligence Service."""

import csv
import io
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError
from app.modules.audit.service import record_audit_event
from app.modules.clients.models import Client
from app.modules.clients.models_intelligence import (
    ClientApprovalRecord,
    ClientFeedback,
    ClientHealthHistory,
    ClientHealthRule,
    ClientHealthScore,
    ClientImportExportJob,
    ClientRenewal,
    ClientSegment,
    ClientSegmentMembership,
    ClientSettings,
)
from app.modules.clients.models_operations import (
    ClientActivity,
    ClientCommunication,
    ClientOnboardingProfile,
    ClientServiceRelationship,
)
from app.modules.clients.ports import (
    DefaultFinanceLedgerAdapter,
    DefaultProjectDeliveryAdapter,
    DefaultSupportTicketsAdapter,
    FinanceLedgerPort,
    ProjectDeliveryPort,
    SupportTicketsPort,
)
from app.modules.clients.schemas_operations import (
    ClientApprovalCreateRequest,
    ClientApprovalDecisionRequest,
    ClientBulkImportRequest,
    ClientFeedbackCreateRequest,
    ClientHealthRuleCreateRequest,
    ClientRenewalCreateRequest,
    ClientSegmentCreateRequest,
    ClientSettingsUpsertRequest,
)


class ClientIntelligenceService:
    """Manages health scoring, feedback, renewals, segments, approvals, CSV & reporting."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _require_client(self, client_id: UUID) -> Client:
        client = (
            await self.session.execute(
                select(Client).where(Client.id == client_id, Client.deleted_at.is_(None))
            )
        ).scalar_one_or_none()
        if client is None:
            raise NotFoundError("Client not found.")
        return client

    # --- Health Scoring & Dormancy ---

    async def create_health_rule(self, data: ClientHealthRuleCreateRequest) -> ClientHealthRule:
        rule = ClientHealthRule(
            company_id=data.company_id,
            code=data.code.strip().lower(),
            name=data.name,
            data_source=data.data_source,
            weight_percent=data.weight_percent,
            criteria_json=dict(data.criteria_json),
        )
        self.session.add(rule)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Health rule code already exists for this company.") from exc
        return rule

    async def calculate_client_health(
        self,
        client_id: UUID,
        *,
        support_port: SupportTicketsPort | None = None,
        finance_port: FinanceLedgerPort | None = None,
    ) -> ClientHealthScore:
        client = await self._require_client(client_id)
        settings_row = (
            await self.session.execute(
                select(ClientSettings).where(ClientSettings.company_id == client.company_id)
            )
        ).scalar_one_or_none()
        dormant_days = settings_row.dormant_after_days if settings_row else 60
        cutoff = datetime.now(UTC) - timedelta(days=dormant_days)
        is_dormant = bool(client.last_activity_at is None or client.last_activity_at < cutoff)

        comm_count = int(
            (
                await self.session.execute(
                    select(func.count(ClientCommunication.id)).where(
                        ClientCommunication.client_id == client.id
                    )
                )
            ).scalar_one()
        )
        act_count = int(
            (
                await self.session.execute(
                    select(func.count(ClientActivity.id)).where(
                        ClientActivity.client_id == client.id
                    )
                )
            ).scalar_one()
        )
        engagement_score = min(100, 40 + (comm_count + act_count) * 15) if not is_dormant else 25

        active_svcs = int(
            (
                await self.session.execute(
                    select(func.count(ClientServiceRelationship.id)).where(
                        ClientServiceRelationship.client_id == client.id,
                        ClientServiceRelationship.status.in_(("active", "upgraded")),
                    )
                )
            ).scalar_one()
        )
        service_score = min(100, 50 + active_svcs * 25) if active_svcs > 0 else 40

        feedbacks = (
            (
                await self.session.execute(
                    select(ClientFeedback).where(ClientFeedback.client_id == client.id)
                )
            )
            .scalars()
            .all()
        )
        satisfaction_score = (
            min(100, int(sum(f.rating for f in feedbacks) / len(feedbacks) * 10))
            if feedbacks
            else 75
        )

        high_risk_renewals = int(
            (
                await self.session.execute(
                    select(func.count(ClientRenewal.id)).where(
                        ClientRenewal.client_id == client.id,
                        ClientRenewal.churn_risk_level.in_(("high", "critical")),
                    )
                )
            ).scalar_one()
        )
        renewal_score = max(10, 100 - high_risk_renewals * 35)

        sup_dto = await (support_port or DefaultSupportTicketsAdapter()).get_client_support_summary(
            client_id=client.id
        )
        support_score = (
            max(10, 100 - sup_dto.escalated_tickets * 20 - sup_dto.sla_breached_count * 25)
            if sup_dto.source_available
            else 80
        )

        fin_dto = await (
            finance_port or DefaultFinanceLedgerAdapter()
        ).get_client_financial_summary(client_id=client.id, currency=client.preferred_currency)

        rules = (
            (
                await self.session.execute(
                    select(ClientHealthRule).where(
                        ClientHealthRule.company_id == client.company_id,
                        ClientHealthRule.is_active.is_(True),
                    )
                )
            )
            .scalars()
            .all()
        )
        source_scores = {
            "engagement": engagement_score,
            "service_utilization": service_score,
            "support": support_score,
            "renewal": renewal_score,
            "satisfaction": satisfaction_score,
            "financial_verified": 100
            if fin_dto.verified_by_finance and fin_dto.overdue_amount == 0
            else 50,
        }
        if rules:
            total_w = sum(float(r.weight_percent) for r in rules) or 1.0
            overall = int(
                sum(source_scores.get(r.data_source, 70) * float(r.weight_percent) for r in rules)
                / total_w
            )
            sources_used = sorted({r.data_source for r in rules})
        else:
            overall = int(
                (
                    engagement_score
                    + service_score
                    + support_score
                    + renewal_score
                    + satisfaction_score
                )
                / 5
            )
            sources_used = [
                "engagement",
                "service_utilization",
                "renewal",
                "satisfaction",
                "support_default" if not sup_dto.source_available else "support",
            ]

        risk = (
            "healthy"
            if overall >= 75
            else "watch"
            if overall >= 55
            else "at_risk"
            if overall >= 35
            else "critical"
        )
        explanation = {
            "financial_verified": fin_dto.verified_by_finance,
            "support_source_available": sup_dto.source_available,
            "is_dormant": is_dormant,
            "component_scores": source_scores,
        }

        existing = (
            await self.session.execute(
                select(ClientHealthScore).where(ClientHealthScore.client_id == client.id)
            )
        ).scalar_one_or_none()
        if existing is None:
            existing = ClientHealthScore(company_id=client.company_id, client_id=client.id)
            self.session.add(existing)
        existing.overall_score = overall
        existing.engagement_score = engagement_score
        existing.service_score = service_score
        existing.support_score = support_score
        existing.renewal_risk_score = renewal_score
        existing.satisfaction_score = satisfaction_score
        existing.risk_classification = risk
        existing.is_dormant = is_dormant
        existing.escalation_recommended = risk in ("at_risk", "critical")
        existing.contributing_sources_json = sources_used
        existing.explanation_json = explanation
        existing.calculated_at = datetime.now(UTC)

        self.session.add(
            ClientHealthHistory(
                company_id=client.company_id,
                client_id=client.id,
                overall_score=overall,
                risk_classification=risk,
                explanation_json=explanation,
            )
        )
        await self.session.flush()
        return existing

    # --- Feedback & Renewals ---

    async def create_feedback(
        self, client_id: UUID, data: ClientFeedbackCreateRequest
    ) -> ClientFeedback:
        client = await self._require_client(client_id)
        fb = ClientFeedback(
            company_id=client.company_id,
            client_id=client.id,
            contact_id=data.contact_id,
            feedback_type=data.feedback_type,
            category=data.category,
            rating=data.rating,
            comments=data.comments,
            owner_employee_id=data.owner_employee_id,
            external_survey_id=data.external_survey_id,
        )
        self.session.add(fb)
        await self.session.flush()
        return fb

    async def create_renewal(
        self, client_id: UUID, data: ClientRenewalCreateRequest
    ) -> ClientRenewal:
        client = await self._require_client(client_id)
        ren = ClientRenewal(
            company_id=client.company_id,
            client_id=client.id,
            service_relationship_id=data.service_relationship_id,
            renewal_date=data.renewal_date,
            renewal_owner_employee_id=data.renewal_owner_employee_id,
            crm_opportunity_id=data.crm_opportunity_id,
            external_contract_id=data.external_contract_id,
            churn_risk_level=data.churn_risk_level,
        )
        self.session.add(ren)
        await self.session.flush()
        return ren

    # --- Segmentation ---

    async def create_and_evaluate_segment(self, data: ClientSegmentCreateRequest) -> dict[str, Any]:
        seg = ClientSegment(
            company_id=data.company_id,
            code=data.code.strip().lower(),
            name=data.name,
            segmentation_mode=data.segmentation_mode,
            rules_json=dict(data.rules_json),
        )
        self.session.add(seg)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Segment code already exists for this company.") from exc

        matched = 0
        if data.segmentation_mode == "rule_based":
            stmt = select(Client).where(
                Client.company_id == data.company_id, Client.deleted_at.is_(None)
            )
            if ind := data.rules_json.get("industry"):
                stmt = stmt.where(Client.industry == str(ind))
            if st := data.rules_json.get("status"):
                stmt = stmt.where(Client.status == str(st))
            if ctype := data.rules_json.get("client_type"):
                stmt = stmt.where(Client.client_type == str(ctype))
            if country := data.rules_json.get("country"):
                stmt = stmt.where(Client.country == str(country))
            rows = (await self.session.execute(stmt.limit(500))).scalars().all()
            for c in rows:
                self.session.add(
                    ClientSegmentMembership(
                        segment_id=seg.id, client_id=c.id, assigned_by_rule=True
                    )
                )
                matched += 1
            await self.session.flush()
        return {"segment_id": str(seg.id), "code": seg.code, "matched_clients": matched}

    # --- Approvals (Separation of Duties) ---

    async def request_approval(
        self, client_id: UUID, data: ClientApprovalCreateRequest, *, actor_id: UUID
    ) -> ClientApprovalRecord:
        client = await self._require_client(client_id)
        rec = ClientApprovalRecord(
            company_id=client.company_id,
            client_id=client.id,
            approval_type=data.approval_type,
            payload_json=dict(data.payload_json),
            requested_by=actor_id,
            status="pending",
        )
        self.session.add(rec)
        await self.session.flush()
        return rec

    async def decide_approval(
        self,
        client_id: UUID,
        approval_id: UUID,
        data: ClientApprovalDecisionRequest,
        *,
        actor_id: UUID,
    ) -> ClientApprovalRecord:
        rec = await self.session.get(ClientApprovalRecord, approval_id)
        if rec is None or rec.client_id != client_id:
            raise NotFoundError("Client approval record not found.")
        if rec.status != "pending":
            raise ConflictError("Approval request has already been decided.")
        if rec.requested_by == actor_id:
            raise ConflictError("Separation of duties violation: requester cannot self-approve.")
        rec.approver_user_id = actor_id
        rec.status = data.decision
        rec.decision_reason = data.decision_reason
        rec.decided_at = datetime.now(UTC)
        await record_audit_event(
            self.session,
            action=f"clients.approval.{data.decision}",
            resource_type="client_approval",
            resource_id=str(rec.id),
            actor_id=actor_id,
            metadata={"client_id": str(client_id)},
        )
        return rec

    # --- Bulk CSV Import / Export ---

    async def import_clients_csv(
        self, data: ClientBulkImportRequest, *, actor_id: UUID
    ) -> ClientImportExportJob:
        reader = csv.DictReader(io.StringIO(data.csv_content))
        rows = list(reader)
        processed = 0
        errors: list[dict[str, Any]] = []
        suggestions: list[dict[str, Any]] = []

        for idx, row in enumerate(rows, start=1):
            name = (row.get("name") or "").strip()
            email = (row.get("primary_email") or "").strip().lower()
            if not name:
                errors.append({"row": idx, "error": "Missing required client name."})
                continue
            dup = (
                (
                    await self.session.execute(
                        select(Client).where(
                            Client.company_id == data.company_id,
                            Client.deleted_at.is_(None),
                            (Client.name == name)
                            | (Client.primary_email == email if email else False),
                        )
                    )
                )
                .scalars()
                .first()
            )
            if dup is not None:
                suggestions.append(
                    {"row": idx, "existing_client_id": str(dup.id), "name": dup.name}
                )
                if data.skip_duplicates:
                    continue
            if not data.preview_only:
                self.session.add(
                    Client(
                        company_id=data.company_id,
                        client_number=f"CLI-{uuid4().hex[:8].upper()}",
                        name=name,
                        display_name=name,
                        primary_email=email or None,
                        industry=(row.get("industry") or "").strip() or None,
                        country=(row.get("country") or "").strip() or None,
                        status="onboarding",
                        source="csv_import",
                        created_by=actor_id,
                    )
                )
            processed += 1

        job = ClientImportExportJob(
            company_id=data.company_id,
            job_type="import_preview" if data.preview_only else "import",
            status="completed",
            total_rows=len(rows),
            processed_rows=processed,
            error_rows=len(errors),
            errors_json=errors,
            duplicate_suggestions_json=suggestions,
            created_by=actor_id,
        )
        self.session.add(job)
        await self.session.flush()
        return job

    async def export_clients_csv(
        self, *, company_id: UUID, include_pii: bool, actor_id: UUID
    ) -> dict[str, Any]:
        clients = (
            (
                await self.session.execute(
                    select(Client)
                    .where(Client.company_id == company_id, Client.deleted_at.is_(None))
                    .limit(1000)
                )
            )
            .scalars()
            .all()
        )
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            ["client_number", "name", "status", "industry", "primary_email", "primary_phone"]
        )
        for c in clients:
            writer.writerow(
                [
                    c.client_number,
                    c.name,
                    c.status,
                    c.industry or "",
                    (c.primary_email or "") if include_pii else "[REDACTED]",
                    (c.primary_phone or "") if include_pii else "[REDACTED]",
                ]
            )
        job = ClientImportExportJob(
            company_id=company_id,
            job_type="export",
            status="completed",
            total_rows=len(clients),
            processed_rows=len(clients),
            created_by=actor_id,
        )
        self.session.add(job)
        await self.session.flush()
        return {"job_id": str(job.id), "total_rows": len(clients), "csv": buf.getvalue()}

    # --- Cross-Module Boundaries (M9 Projects, M10 Finance, M13 Support) ---

    async def get_boundary_summaries(
        self,
        client_id: UUID,
        *,
        include_financial: bool,
        project_port: ProjectDeliveryPort | None = None,
        support_port: SupportTicketsPort | None = None,
        finance_port: FinanceLedgerPort | None = None,
    ) -> dict[str, Any]:
        client = await self._require_client(client_id)
        proj = await (project_port or DefaultProjectDeliveryAdapter()).get_client_project_summary(
            client_id=client.id
        )
        supp = await (support_port or DefaultSupportTicketsAdapter()).get_client_support_summary(
            client_id=client.id
        )
        out: dict[str, Any] = {
            "client_id": str(client.id),
            "projects": {
                "active_projects": proj.active_projects,
                "completed_projects": proj.completed_projects,
                "delayed_projects": proj.delayed_projects,
                "source_available": proj.source_available,
            },
            "support": {
                "open_tickets": supp.open_tickets,
                "resolved_tickets": supp.resolved_tickets,
                "escalated_tickets": supp.escalated_tickets,
                "sla_breached_count": supp.sla_breached_count,
                "source_available": supp.source_available,
            },
        }
        if include_financial:
            fin = await (
                finance_port or DefaultFinanceLedgerAdapter()
            ).get_client_financial_summary(client_id=client.id, currency=client.preferred_currency)
            out["financial"] = {
                "currency": fin.currency,
                "total_invoiced": str(fin.total_invoiced),
                "paid_amount": str(fin.paid_amount),
                "outstanding_balance": str(fin.outstanding_balance),
                "overdue_amount": str(fin.overdue_amount),
                "credit_status": fin.credit_status,
                "verified_by_finance": fin.verified_by_finance,
            }
        return out

    # --- Reporting & Settings ---

    async def get_analytics_report(self, company_id: UUID) -> dict[str, Any]:
        clients = (
            (
                await self.session.execute(
                    select(Client).where(
                        Client.company_id == company_id, Client.deleted_at.is_(None)
                    )
                )
            )
            .scalars()
            .all()
        )
        by_status: dict[str, int] = {}
        by_industry: dict[str, int] = {}
        for c in clients:
            by_status[c.status] = by_status.get(c.status, 0) + 1
            ind = c.industry or "unspecified"
            by_industry[ind] = by_industry.get(ind, 0) + 1

        at_risk = int(
            (
                await self.session.execute(
                    select(func.count(ClientHealthScore.id)).where(
                        ClientHealthScore.company_id == company_id,
                        ClientHealthScore.risk_classification.in_(("at_risk", "critical")),
                    )
                )
            ).scalar_one()
        )
        onboarding_pending = int(
            (
                await self.session.execute(
                    select(func.count(ClientOnboardingProfile.id)).where(
                        ClientOnboardingProfile.company_id == company_id,
                        ClientOnboardingProfile.status != "handed_off_to_provisioning",
                    )
                )
            ).scalar_one()
        )
        upcoming_renewals = int(
            (
                await self.session.execute(
                    select(func.count(ClientRenewal.id)).where(
                        ClientRenewal.company_id == company_id,
                        ClientRenewal.status.in_(("upcoming", "reminded", "in_negotiation")),
                    )
                )
            ).scalar_one()
        )
        return {
            "company_id": str(company_id),
            "total_clients": len(clients),
            "active_clients": by_status.get("active", 0),
            "by_status": by_status,
            "by_industry": by_industry,
            "at_risk_clients": at_risk,
            "onboarding_in_progress": onboarding_pending,
            "upcoming_renewals": upcoming_renewals,
        }

    async def upsert_settings(
        self, company_id: UUID, data: ClientSettingsUpsertRequest, *, actor_id: UUID
    ) -> ClientSettings:
        row = (
            await self.session.execute(
                select(ClientSettings).where(ClientSettings.company_id == company_id)
            )
        ).scalar_one_or_none()
        if row is None:
            row = ClientSettings(company_id=company_id)
            self.session.add(row)
        row.number_prefix = data.number_prefix
        row.dormant_after_days = data.dormant_after_days
        row.default_visibility_scope = data.default_visibility_scope
        row.classifications_json = list(data.classifications_json)
        row.contact_roles_json = list(data.contact_roles_json)
        row.document_categories_json = list(data.document_categories_json)
        row.custom_fields_schema_json = dict(data.custom_fields_schema_json)
        row.version += 1
        await record_audit_event(
            self.session,
            action="clients.settings.updated",
            resource_type="client_settings",
            resource_id=str(company_id),
            actor_id=actor_id,
        )
        await self.session.flush()
        return row
