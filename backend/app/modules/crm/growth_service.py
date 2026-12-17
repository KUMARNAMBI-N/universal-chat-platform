"""Module 4 CRM Growth Services: Accounts, Contacts, Scoring, Campaigns, Territories & Teams."""

from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.modules.audit.service import record_audit_event
from app.modules.crm.models import (
    Activity,
    Contact,
    Lead,
    LeadAssignmentHistory,
    LeadSource,
    Opportunity,
    Prospect,
    SalesPipeline,
    SalesPipelineStage,
)
from app.modules.crm.models_growth import (
    AccountNote,
    AccountTeamMember,
    Campaign,
    CampaignAttribution,
    CampaignMember,
    ContactRelationship,
    LeadAssignmentRule,
    LeadScoreHistory,
    SalesTeam,
    SalesTeamMember,
    SalesTerritory,
    ScoringRule,
    TerritoryAssignment,
)
from app.modules.crm.revenue_service import CurrencyService
from app.modules.crm.schemas_growth import (
    AccountMergeRequest,
    AccountNoteCreateRequest,
    AccountTeamMemberAddRequest,
    AssignmentRuleCreateRequest,
    CampaignAttributionCreateRequest,
    CampaignCreateRequest,
    CampaignMemberAddRequest,
    ContactMergeRequest,
    ContactRelationshipCreateRequest,
    LeadDisqualifyOrLostRequest,
    LeadManualScoreAdjustRequest,
    LeadMergeRequest,
    PublicLeadCaptureRequest,
    SalesTeamCreateRequest,
    SalesTeamMemberAddRequest,
    ScoringRuleCreateRequest,
    TerritoryAssignEmployeeRequest,
    TerritoryCreateRequest,
)
from app.modules.hr.models import Employee
from app.modules.organization.models import Company, Team


def _compute_grade(score: int) -> str:
    if score >= 80:
        return "A"
    if score >= 50:
        return "B"
    if score >= 20:
        return "C"
    return "D"


class CRMGrowthService:
    """Accounts hierarchy/merge, Contacts merge, Capture, Scoring, Campaigns & Territories."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _require_active_emp(self, employee_id: UUID, company_id: UUID) -> Employee:
        emp = await self.session.get(Employee, employee_id)
        if emp is None:
            raise NotFoundError("Employee not found.")
        if emp.company_id != company_id:
            raise ConflictError("Employee does not belong to the specified CRM company.")
        if emp.employment_status in (
            "suspended",
            "terminated",
            "retired",
            "contract_expired",
            "archived",
        ):
            raise ConflictError(
                f"Employee in status '{emp.employment_status}' cannot own CRM records."
            )
        return emp

    # ------------------------------------------------------------------
    # Accounts (Prospects) Teams, Notes & Auditable Merge
    # ------------------------------------------------------------------

    async def add_account_team_member(
        self, prospect_id: UUID, data: AccountTeamMemberAddRequest, *, actor_id: UUID
    ) -> AccountTeamMember:
        prospect = await self.session.get(Prospect, prospect_id)
        if prospect is None:
            raise NotFoundError("Account not found.")
        await self._require_active_emp(data.employee_id, prospect.company_id)
        member = AccountTeamMember(
            company_id=prospect.company_id,
            prospect_id=prospect.id,
            employee_id=data.employee_id,
            team_role=data.team_role.strip(),
            access_level=data.access_level,
        )
        self.session.add(member)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Employee is already on this account team.") from exc
        await record_audit_event(
            self.session,
            action="crm.account.team_member_added",
            resource_type="crm_account_team_member",
            resource_id=str(member.id),
            actor_id=actor_id,
            metadata={"prospect_id": str(prospect.id), "employee_id": str(data.employee_id)},
        )
        return member

    async def add_account_note(
        self, prospect_id: UUID, data: AccountNoteCreateRequest, *, actor_id: UUID
    ) -> AccountNote:
        prospect = await self.session.get(Prospect, prospect_id)
        if prospect is None:
            raise NotFoundError("Account not found.")
        note = AccountNote(
            company_id=prospect.company_id,
            prospect_id=prospect.id,
            contact_id=data.contact_id,
            title=data.title.strip(),
            body=data.body.strip(),
            is_pinned=data.is_pinned,
            created_by=actor_id,
        )
        self.session.add(note)
        await self.session.flush()
        return note

    async def merge_accounts(self, data: AccountMergeRequest, *, actor_id: UUID) -> Prospect:
        if data.source_prospect_id == data.target_prospect_id:
            raise AppError("INVALID_MERGE", "Cannot merge an account into itself.")
        src = await self.session.get(Prospect, data.source_prospect_id)
        tgt = await self.session.get(Prospect, data.target_prospect_id)
        if src is None or tgt is None or src.company_id != tgt.company_id:
            raise ConflictError("Both accounts must belong to the same company.")
        if src.merged_into_prospect_id is not None:
            raise ConflictError("Source account has already been merged.")

        acct_models: tuple[type[Any], ...] = (Contact, Opportunity, Activity, AccountNote)
        for model in acct_models:
            rows: Any = (
                (await self.session.execute(select(model).where(model.prospect_id == src.id)))
                .scalars()
                .all()
            )
            for r in rows:
                r.prospect_id = tgt.id
        leads = (
            (await self.session.execute(select(Lead).where(Lead.converted_prospect_id == src.id)))
            .scalars()
            .all()
        )
        for ld in leads:
            ld.converted_prospect_id = tgt.id
        children = (
            (
                await self.session.execute(
                    select(Prospect).where(Prospect.parent_prospect_id == src.id)
                )
            )
            .scalars()
            .all()
        )
        for ch in children:
            ch.parent_prospect_id = tgt.id

        src.merged_into_prospect_id = tgt.id
        src.status = "archived"
        tgt.version += 1
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="crm.account.merged",
            resource_type="prospect",
            resource_id=str(tgt.id),
            actor_id=actor_id,
            metadata={"source_id": str(src.id), "reason": data.reason},
        )
        return tgt

    # ------------------------------------------------------------------
    # Contacts Relationships & Merge
    # ------------------------------------------------------------------

    async def add_contact_relationship(
        self, contact_id: UUID, data: ContactRelationshipCreateRequest, *, actor_id: UUID
    ) -> ContactRelationship:
        c1 = await self.session.get(Contact, contact_id)
        c2 = await self.session.get(Contact, data.related_contact_id)
        if c1 is None or c2 is None or c1.company_id != c2.company_id:
            raise ConflictError("Both contacts must exist in the same company.")
        if c1.id == c2.id:
            raise AppError("INVALID_RELATIONSHIP", "Contact cannot relate to itself.")
        rel = ContactRelationship(
            company_id=c1.company_id,
            contact_id=c1.id,
            related_contact_id=c2.id,
            relationship_type=data.relationship_type.strip(),
            notes=data.notes,
        )
        self.session.add(rel)
        await self.session.flush()
        return rel

    async def merge_contacts(self, data: ContactMergeRequest, *, actor_id: UUID) -> Contact:
        if data.source_contact_id == data.target_contact_id:
            raise AppError("INVALID_MERGE", "Cannot merge a contact into itself.")
        src = await self.session.get(Contact, data.source_contact_id)
        tgt = await self.session.get(Contact, data.target_contact_id)
        if src is None or tgt is None or src.company_id != tgt.company_id:
            raise ConflictError("Both contacts must belong to the same company.")
        if src.merged_into_contact_id is not None:
            raise ConflictError("Source contact has already been merged.")

        opps = (
            (
                await self.session.execute(
                    select(Opportunity).where(Opportunity.primary_contact_id == src.id)
                )
            )
            .scalars()
            .all()
        )
        for o in opps:
            o.primary_contact_id = tgt.id
        contact_models: tuple[type[Any], ...] = (Activity, CampaignMember)
        for model in contact_models:
            rows: Any = (
                (await self.session.execute(select(model).where(model.contact_id == src.id)))
                .scalars()
                .all()
            )
            for r in rows:
                r.contact_id = tgt.id

        src.merged_into_contact_id = tgt.id
        src.status = "archived"
        tgt.version += 1
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="crm.contact.merged",
            resource_type="contact",
            resource_id=str(tgt.id),
            actor_id=actor_id,
            metadata={"source_id": str(src.id), "reason": data.reason},
        )
        return tgt

    # ------------------------------------------------------------------
    # Public Lead Capture, Disqualification, Re-engagement & Merge
    # ------------------------------------------------------------------

    async def capture_public_lead(self, data: PublicLeadCaptureRequest) -> Lead:
        company = (
            await self.session.execute(
                select(Company).where(
                    Company.code == data.company_code.strip().upper(),
                    Company.status == "active",
                )
            )
        ).scalar_one_or_none()
        if company is None:
            raise NotFoundError("Active company code not found for lead capture.")

        source = (
            await self.session.execute(
                select(LeadSource)
                .where(
                    LeadSource.code == data.source_code.strip().lower(),
                    (LeadSource.company_id == company.id) | LeadSource.company_id.is_(None),
                )
                .order_by(LeadSource.company_id.asc())
                .limit(1)
            )
        ).scalar_one_or_none()

        campaign_id: UUID | None = None
        if data.campaign_code:
            camp = (
                await self.session.execute(
                    select(Campaign).where(
                        Campaign.company_id == company.id,
                        Campaign.code == data.campaign_code.strip().lower(),
                    )
                )
            ).scalar_one_or_none()
            if camp is not None:
                campaign_id = camp.id

        lead = Lead(
            company_id=company.id,
            lead_number=f"CAP-{uuid4().hex[:8].upper()}",
            title=data.title.strip(),
            lead_type="company" if data.prospect_name else "individual",
            contact_name=data.contact_name.strip(),
            contact_email=str(data.contact_email).strip().lower(),
            contact_phone=data.contact_phone.strip() if data.contact_phone else None,
            prospect_name=data.prospect_name.strip() if data.prospect_name else None,
            source_id=source.id if source else None,
            campaign_id=campaign_id,
            capture_channel="website",
            status="new",
            qualification_status="unqualified",
            description=data.description,
        )
        self.session.add(lead)
        await self.session.flush()
        if campaign_id is not None:
            self.session.add(
                CampaignAttribution(
                    company_id=company.id,
                    campaign_id=campaign_id,
                    lead_id=lead.id,
                    attribution_model="first_touch",
                    touch_weight=Decimal("1.0000"),
                )
            )
            await self.session.flush()
        return lead

    async def disqualify_or_lose_lead(
        self, lead_id: UUID, data: LeadDisqualifyOrLostRequest, *, actor_id: UUID
    ) -> Lead:
        lead = await self.session.get(Lead, lead_id)
        if lead is None:
            raise NotFoundError("Lead not found.")
        if lead.status == "converted":
            raise ConflictError("Converted leads cannot be disqualified.")
        lead.status = data.status
        if data.is_lost:
            lead.lost_reason = data.reason.strip()
        else:
            lead.qualification_status = "disqualified"
            lead.disqualification_reason = data.reason.strip()
        lead.version += 1
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="crm.lead.disqualified",
            resource_type="lead",
            resource_id=str(lead.id),
            actor_id=actor_id,
            metadata={"status": lead.status, "reason": data.reason},
        )
        return lead

    async def reengage_lead(self, lead_id: UUID, *, actor_id: UUID) -> Lead:
        lead = await self.session.get(Lead, lead_id)
        if lead is None:
            raise NotFoundError("Lead not found.")
        if lead.status == "converted":
            raise ConflictError("Converted lead cannot be re-engaged.")
        lead.status = "contacted"
        lead.qualification_status = "in_review"
        lead.reengaged_at = datetime.now(UTC)
        lead.version += 1
        await self.session.flush()
        return lead

    async def merge_leads(self, data: LeadMergeRequest, *, actor_id: UUID) -> Lead:
        if data.source_lead_id == data.target_lead_id:
            raise AppError("INVALID_MERGE", "Cannot merge a lead into itself.")
        src = await self.session.get(Lead, data.source_lead_id)
        tgt = await self.session.get(Lead, data.target_lead_id)
        if src is None or tgt is None or src.company_id != tgt.company_id:
            raise ConflictError("Both leads must belong to the same company.")
        if src.status == "converted" or src.merged_into_lead_id is not None:
            raise ConflictError("Converted or already-merged lead cannot be merged.")

        acts = (
            (await self.session.execute(select(Activity).where(Activity.lead_id == src.id)))
            .scalars()
            .all()
        )
        for act in acts:
            act.lead_id = tgt.id
        src.merged_into_lead_id = tgt.id
        src.status = "archived"
        tgt.version += 1
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="crm.lead.merged",
            resource_type="lead",
            resource_id=str(tgt.id),
            actor_id=actor_id,
            metadata={"source_id": str(src.id), "reason": data.reason},
        )
        return tgt

    # ------------------------------------------------------------------
    # Configurable Lead Scoring, Decay & Rule / Round-Robin Assignment
    # ------------------------------------------------------------------

    async def create_scoring_rule(
        self, data: ScoringRuleCreateRequest, *, actor_id: UUID
    ) -> ScoringRule:
        rule = ScoringRule(
            company_id=data.company_id,
            code=data.code.strip().lower(),
            name=data.name.strip(),
            category=data.category,
            field_name=data.field_name.strip(),
            operator=data.operator,
            expected_value=data.expected_value.strip(),
            points_delta=data.points_delta,
            qualification_threshold=data.qualification_threshold,
            is_active=True,
        )
        self.session.add(rule)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Scoring rule code already exists for this company.") from exc
        return rule

    async def evaluate_lead_score(self, lead_id: UUID, *, actor_id: UUID | None) -> Lead:
        lead = await self.session.get(Lead, lead_id)
        if lead is None:
            raise NotFoundError("Lead not found.")
        rules = (
            (
                await self.session.execute(
                    select(ScoringRule).where(
                        ScoringRule.company_id == lead.company_id,
                        ScoringRule.is_active.is_(True),
                    )
                )
            )
            .scalars()
            .all()
        )

        score = 0
        auto_qualify_threshold: int | None = None
        for r in rules:
            raw_val = getattr(lead, r.field_name, None)
            if raw_val is None and isinstance(lead.custom_fields, dict):
                raw_val = lead.custom_fields.get(r.field_name)
            matched = False
            if r.operator == "exists":
                matched = raw_val is not None and str(raw_val).strip() != ""
            elif r.operator == "equals":
                matched = (
                    raw_val is not None and str(raw_val).strip().lower() == r.expected_value.lower()
                )
            elif r.operator == "contains":
                matched = raw_val is not None and r.expected_value.lower() in str(raw_val).lower()
            elif r.operator == "gte" and raw_val is not None:
                try:
                    matched = Decimal(str(raw_val)) >= Decimal(r.expected_value)
                except Exception:
                    matched = False
            if matched:
                score += r.points_delta
                if r.qualification_threshold is not None:
                    auto_qualify_threshold = (
                        r.qualification_threshold
                        if auto_qualify_threshold is None
                        else min(auto_qualify_threshold, r.qualification_threshold)
                    )

        prev = lead.lead_score
        lead.lead_score = max(0, score)
        lead.lead_grade = _compute_grade(lead.lead_score)
        if auto_qualify_threshold is not None and lead.lead_score >= auto_qualify_threshold:
            lead.qualification_status = "qualified"
            if lead.status == "new":
                lead.status = "qualified"
        self.session.add(
            LeadScoreHistory(
                company_id=lead.company_id,
                lead_id=lead.id,
                previous_score=prev,
                new_score=lead.lead_score,
                delta=lead.lead_score - prev,
                reason="Rule engine score evaluation",
                changed_by=actor_id,
            )
        )
        await self.session.flush()
        return lead

    async def adjust_lead_score(
        self, lead_id: UUID, data: LeadManualScoreAdjustRequest, *, actor_id: UUID
    ) -> Lead:
        lead = await self.session.get(Lead, lead_id)
        if lead is None:
            raise NotFoundError("Lead not found.")
        prev = lead.lead_score
        lead.lead_score = max(0, prev + data.delta)
        lead.lead_grade = _compute_grade(lead.lead_score)
        self.session.add(
            LeadScoreHistory(
                company_id=lead.company_id,
                lead_id=lead.id,
                previous_score=prev,
                new_score=lead.lead_score,
                delta=lead.lead_score - prev,
                reason=data.reason.strip(),
                changed_by=actor_id,
            )
        )
        await self.session.flush()
        return lead

    async def create_assignment_rule(
        self, data: AssignmentRuleCreateRequest, *, actor_id: UUID
    ) -> LeadAssignmentRule:
        for eid in data.candidate_employee_ids:
            await self._require_active_emp(eid, data.company_id)
        rule = LeadAssignmentRule(
            company_id=data.company_id,
            code=data.code.strip().lower(),
            name=data.name.strip(),
            assignment_mode=data.assignment_mode,
            criteria_json=dict(data.criteria_json),
            candidate_employee_ids=[str(eid) for eid in data.candidate_employee_ids],
            territory_id=data.territory_id,
            priority_order=data.priority_order,
            is_active=True,
        )
        self.session.add(rule)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Assignment rule code already exists for company.") from exc
        return rule

    async def auto_assign_lead(self, lead_id: UUID, *, actor_id: UUID) -> Lead:
        lead = await self.session.get(Lead, lead_id)
        if lead is None:
            raise NotFoundError("Lead not found.")
        rules = (
            (
                await self.session.execute(
                    select(LeadAssignmentRule)
                    .where(
                        LeadAssignmentRule.company_id == lead.company_id,
                        LeadAssignmentRule.is_active.is_(True),
                    )
                    .order_by(LeadAssignmentRule.priority_order.asc())
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )

        selected_rule: LeadAssignmentRule | None = None
        for r in rules:
            crit = r.criteria_json or {}
            ind = crit.get("industry")
            if ind and (lead.industry or "").lower() != str(ind).lower():
                continue
            selected_rule = r
            break

        if selected_rule is None:
            raise NotFoundError("No matching active assignment rule found.")

        candidates: list[UUID] = [UUID(x) for x in selected_rule.candidate_employee_ids]
        if selected_rule.assignment_mode == "territory" and selected_rule.territory_id:
            t_assigns = (
                (
                    await self.session.execute(
                        select(TerritoryAssignment.employee_id).where(
                            TerritoryAssignment.territory_id == selected_rule.territory_id,
                            TerritoryAssignment.is_active.is_(True),
                        )
                    )
                )
                .scalars()
                .all()
            )
            candidates = list(t_assigns)
        if not candidates:
            raise ConflictError("Selected assignment rule has no eligible employees.")

        idx = selected_rule.round_robin_cursor % len(candidates)
        chosen_emp_id = candidates[idx]
        await self._require_active_emp(chosen_emp_id, lead.company_id)
        selected_rule.round_robin_cursor += 1

        prev_emp = lead.assigned_employee_id
        lead.assigned_employee_id = chosen_emp_id
        lead.territory_id = selected_rule.territory_id or lead.territory_id
        lead.version += 1
        self.session.add(
            LeadAssignmentHistory(
                company_id=lead.company_id,
                lead_id=lead.id,
                previous_employee_id=prev_emp,
                assigned_employee_id=chosen_emp_id,
                assignment_method=selected_rule.assignment_mode,
                assignment_rule_id=selected_rule.id,
                reason=f"Auto-assigned via rule '{selected_rule.code}'",
                assigned_by=actor_id,
            )
        )
        await self.session.flush()
        return lead

    # ------------------------------------------------------------------
    # Campaigns & Attribution + ROI
    # ------------------------------------------------------------------

    async def create_campaign(self, data: CampaignCreateRequest, *, actor_id: UUID) -> Campaign:
        if data.owner_employee_id is not None:
            await self._require_active_emp(data.owner_employee_id, data.company_id)
        camp = Campaign(
            company_id=data.company_id,
            code=data.code.strip().lower(),
            name=data.name.strip(),
            campaign_type=data.campaign_type,
            objective=data.objective,
            status="active",
            budget_amount=data.budget_amount,
            actual_cost=data.actual_cost,
            currency=data.currency.strip().upper(),
            start_date=data.start_date,
            end_date=data.end_date,
            owner_employee_id=data.owner_employee_id,
            created_by=actor_id,
        )
        self.session.add(camp)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Campaign code already exists for company.") from exc
        return camp

    async def add_campaign_member(
        self, campaign_id: UUID, data: CampaignMemberAddRequest
    ) -> CampaignMember:
        camp = await self.session.get(Campaign, campaign_id)
        if camp is None:
            raise NotFoundError("Campaign not found.")
        m = CampaignMember(
            company_id=camp.company_id,
            campaign_id=camp.id,
            lead_id=data.lead_id,
            contact_id=data.contact_id,
            response_status=data.response_status,
            responded_at=datetime.now(UTC) if data.response_status != "sent" else None,
        )
        self.session.add(m)
        await self.session.flush()
        return m

    async def record_attribution(
        self, data: CampaignAttributionCreateRequest
    ) -> CampaignAttribution:
        camp = await self.session.get(Campaign, data.campaign_id)
        if camp is None:
            raise NotFoundError("Campaign not found.")
        attr = CampaignAttribution(
            company_id=camp.company_id,
            campaign_id=camp.id,
            lead_id=data.lead_id,
            opportunity_id=data.opportunity_id,
            attribution_model=data.attribution_model,
            touch_weight=data.touch_weight,
        )
        self.session.add(attr)
        await self.session.flush()
        return attr

    async def get_campaign_roi(self, campaign_id: UUID) -> dict[str, Any]:
        camp = await self.session.get(Campaign, campaign_id)
        if camp is None:
            raise NotFoundError("Campaign not found.")
        attrs = (
            (
                await self.session.execute(
                    select(CampaignAttribution).where(
                        CampaignAttribution.campaign_id == camp.id,
                        CampaignAttribution.opportunity_id.is_not(None),
                    )
                )
            )
            .scalars()
            .all()
        )

        fx = CurrencyService(self.session)
        attributed_won = Decimal("0.00")
        seen_opps: set[UUID] = set()
        for a in attrs:
            if a.opportunity_id is None:
                continue
            opp = await self.session.get(Opportunity, a.opportunity_id)
            if opp is not None and opp.status == "won":
                seen_opps.add(opp.id)
                conv, _ = await fx.convert_amount(
                    company_id=camp.company_id,
                    amount=Decimal(opp.estimated_value),
                    from_currency=opp.currency,
                    to_currency=camp.currency,
                )
                attributed_won += (conv * a.touch_weight).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )

        roi_pct = (
            round(float((attributed_won - camp.actual_cost) / camp.actual_cost * Decimal("100")), 2)
            if camp.actual_cost > Decimal("0.00")
            else 0.0
        )
        return {
            "campaign_id": str(camp.id),
            "currency": camp.currency,
            "actual_cost": str(camp.actual_cost),
            "attributed_won_revenue": str(attributed_won),
            "won_opportunities_count": len(seen_opps),
            "roi_percent": roi_pct,
        }

    # ------------------------------------------------------------------
    # Territories, Sales Teams & Pipeline Cloning/Stalled
    # ------------------------------------------------------------------

    async def create_territory(
        self, data: TerritoryCreateRequest, *, actor_id: UUID
    ) -> SalesTerritory:
        if data.owner_employee_id is not None:
            await self._require_active_emp(data.owner_employee_id, data.company_id)
        if data.parent_territory_id is not None:
            parent = await self.session.get(SalesTerritory, data.parent_territory_id)
            if parent is None or parent.company_id != data.company_id:
                raise NotFoundError("Parent territory not found in company.")
        ter = SalesTerritory(
            company_id=data.company_id,
            parent_territory_id=data.parent_territory_id,
            code=data.code.strip().lower(),
            name=data.name.strip(),
            territory_type=data.territory_type,
            region_rules=dict(data.region_rules),
            owner_employee_id=data.owner_employee_id,
            is_active=True,
        )
        self.session.add(ter)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Territory code already exists for company.") from exc
        return ter

    async def assign_employee_to_territory(
        self, territory_id: UUID, data: TerritoryAssignEmployeeRequest, *, actor_id: UUID
    ) -> TerritoryAssignment:
        ter = await self.session.get(SalesTerritory, territory_id)
        if ter is None:
            raise NotFoundError("Territory not found.")
        await self._require_active_emp(data.employee_id, ter.company_id)
        row = TerritoryAssignment(
            company_id=ter.company_id,
            territory_id=ter.id,
            employee_id=data.employee_id,
            role_label=data.role_label.strip(),
            is_active=True,
            assigned_by=actor_id,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def create_sales_team(self, data: SalesTeamCreateRequest, *, actor_id: UUID) -> SalesTeam:
        if data.org_team_id is not None:
            org_t = await self.session.get(Team, data.org_team_id)
            if org_t is None or org_t.company_id != data.company_id:
                raise NotFoundError("Referenced organization team not found in company.")
        if data.leader_employee_id is not None:
            await self._require_active_emp(data.leader_employee_id, data.company_id)
        st = SalesTeam(
            company_id=data.company_id,
            org_team_id=data.org_team_id,
            territory_id=data.territory_id,
            code=data.code.strip().lower(),
            name=data.name.strip(),
            leader_employee_id=data.leader_employee_id,
            is_active=True,
        )
        self.session.add(st)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Sales team code already exists for company.") from exc
        return st

    async def add_sales_team_member(
        self, sales_team_id: UUID, data: SalesTeamMemberAddRequest
    ) -> SalesTeamMember:
        st = await self.session.get(SalesTeam, sales_team_id)
        if st is None:
            raise NotFoundError("Sales team not found.")
        await self._require_active_emp(data.employee_id, st.company_id)
        m = SalesTeamMember(
            company_id=st.company_id,
            sales_team_id=st.id,
            employee_id=data.employee_id,
            member_role=data.member_role.strip(),
            is_active=True,
        )
        self.session.add(m)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Employee is already on this sales team.") from exc
        return m

    async def clone_pipeline(
        self, pipeline_id: UUID, *, new_name: str, actor_id: UUID
    ) -> SalesPipeline:
        src = await self.session.get(SalesPipeline, pipeline_id)
        if src is None:
            raise NotFoundError("Pipeline not found.")
        clone = SalesPipeline(
            company_id=src.company_id,
            name=new_name.strip(),
            description=src.description,
            is_default=False,
            is_active=True,
            owner_employee_id=src.owner_employee_id,
            visibility_scope=src.visibility_scope,
            created_by=actor_id,
        )
        self.session.add(clone)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Pipeline name already exists for this company.") from exc

        stages = (
            (
                await self.session.execute(
                    select(SalesPipelineStage)
                    .where(SalesPipelineStage.pipeline_id == src.id)
                    .order_by(SalesPipelineStage.stage_order.asc())
                )
            )
            .scalars()
            .all()
        )
        for s in stages:
            self.session.add(
                SalesPipelineStage(
                    company_id=src.company_id,
                    pipeline_id=clone.id,
                    name=s.name,
                    stage_order=s.stage_order,
                    probability_percent=s.probability_percent,
                    category=s.category,
                    required_fields=list(s.required_fields),
                    entry_rules=dict(s.entry_rules),
                    exit_rules=dict(s.exit_rules),
                    stalled_after_days=s.stalled_after_days,
                    is_active=s.is_active,
                )
            )
        await self.session.flush()
        return clone

    async def list_stalled_opportunities(self, company_id: UUID) -> list[Opportunity]:
        cutoff = datetime.now(UTC) - timedelta(days=14)
        return list(
            (
                await self.session.execute(
                    select(Opportunity).where(
                        Opportunity.company_id == company_id,
                        Opportunity.status == "open",
                        Opportunity.updated_at < cutoff,
                    )
                )
            )
            .scalars()
            .all()
        )
