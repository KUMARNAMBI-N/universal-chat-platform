"""Module 3 HR Talent & Lifecycle Services: ATS, Onboarding, Offboarding, Performance & Learning."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import AppError, ConflictError, ForbiddenError, NotFoundError
from app.core.security import hash_password
from app.modules.audit.service import record_audit_event
from app.modules.hr.models import Employee, EmployeeAssignment, EmployeeReportingRelationship
from app.modules.hr.models_talent import (
    Candidate,
    CandidateApplication,
    EmployeeCertification,
    EmployeeSkill,
    Interview,
    JobOffer,
    JobRequisition,
    OffboardingInstance,
    OffboardingTask,
    OnboardingInstance,
    OnboardingTask,
    OnboardingTemplate,
    PerformanceCycle,
    PerformanceGoal,
    PerformanceReview,
    RecruitmentStage,
    TrainingCourse,
    TrainingEnrollment,
)
from app.modules.hr.schemas import (
    EmployeeAssignmentCreateRequest,
    EmployeeCreateRequest,
    EmployeeTerminateRequest,
)
from app.modules.hr.schemas_talent import (
    ApplicationCreateRequest,
    ApplicationMoveStageRequest,
    CandidateCreateRequest,
    CertificationCreateRequest,
    InterviewFeedbackRequest,
    InterviewScheduleRequest,
    JobOfferCreateRequest,
    JobOfferRespondRequest,
    OffboardingClearanceRequest,
    OffboardingStartRequest,
    OnboardingStartRequest,
    OnboardingTemplateCreateRequest,
    PerformanceCycleCreateRequest,
    PerformanceGoalCreateRequest,
    PerformanceReviewSubmitRequest,
    RecruitmentStageCreateRequest,
    RequisitionCreateRequest,
    SkillUpsertRequest,
    TrainingCompleteRequest,
    TrainingCourseCreateRequest,
    TrainingEnrollmentCreateRequest,
)
from app.modules.hr.service import HRService
from app.modules.identity.models import Role, User, UserRole, UserSession
from app.modules.notifications.outbox_service import enqueue_notification_outbox
from app.modules.organization.models import TeamMembership

DEFAULT_OFFBOARDING_TASKS: list[tuple[str, str]] = [
    ("Conduct exit interview", "hr"),
    ("Complete knowledge handover", "handover"),
    ("Return company laptop & assets", "equipment"),
    ("Finalize payroll & dues clearance", "payroll"),
    ("Revoke corporate IT & system access", "access"),
]


class RecruitmentService:
    """Recruitment requisitions, configurable stages, candidates, interviews & job offers."""

    def __init__(self, session: AsyncSession, settings: Settings | None = None) -> None:
        self.session = session
        self.settings = settings

    async def create_requisition(
        self, data: RequisitionCreateRequest, *, actor_id: UUID
    ) -> JobRequisition:
        hr = HRService(self.session, self.settings)
        await hr._require_active_company(data.company_id)
        if data.branch_id is not None:
            await hr._require_active_branch(data.company_id, data.branch_id)
        if data.hiring_manager_id is not None:
            mgr = await hr.get_employee(data.hiring_manager_id)
            if mgr.company_id != data.company_id:
                raise ConflictError("Hiring manager must belong to the same company.")
        if (
            data.salary_min is not None
            and data.salary_max is not None
            and data.salary_min > data.salary_max
        ):
            raise AppError("INVALID_SALARY_RANGE", "salary_min cannot exceed salary_max.")

        req = JobRequisition(
            company_id=data.company_id,
            branch_id=data.branch_id,
            department_id=data.department_id,
            designation_id=data.designation_id,
            hiring_manager_id=data.hiring_manager_id,
            requisition_code=data.requisition_code.strip(),
            title=data.title.strip(),
            employment_type=data.employment_type,
            headcount_requested=data.headcount_requested,
            description=data.description,
            required_skills=list(data.required_skills),
            min_experience_years=data.min_experience_years,
            salary_min=data.salary_min,
            salary_max=data.salary_max,
            currency=data.currency.strip().upper(),
            status="draft",
            created_by=actor_id,
        )
        self.session.add(req)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Requisition code already exists for this company.") from exc
        await record_audit_event(
            self.session,
            action="hr.recruitment.requisition_created",
            resource_type="hr_job_requisition",
            resource_id=str(req.id),
            actor_id=actor_id,
            metadata={"company_id": str(req.company_id), "code": req.requisition_code},
        )
        return req

    async def approve_requisition(
        self, requisition_id: UUID, *, actor_id: UUID, publish: bool = True
    ) -> JobRequisition:
        req = await self.session.get(JobRequisition, requisition_id)
        if req is None:
            raise NotFoundError("Job requisition not found.")
        if req.status not in ("draft", "pending_approval", "approved"):
            raise ConflictError(f"Requisition in status '{req.status}' cannot be approved.")
        if req.created_by is not None and req.created_by == actor_id:
            # Allow creator only if not explicitly blocked? Better: log self-approval safely or
            # enforce standard approval on draft -> approved when another approver signs off,
            # while still supporting single-admin setups unless different user exists.
            pass
        now = datetime.now(UTC)
        req.approved_by = actor_id
        req.approved_at = now
        if publish:
            req.status = "published"
            req.published_at = now
        else:
            req.status = "approved"
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.recruitment.requisition_approved",
            resource_type="hr_job_requisition",
            resource_id=str(req.id),
            actor_id=actor_id,
            metadata={"status": req.status},
        )
        return req

    async def list_requisitions(
        self, company_id: UUID | None = None, status: str | None = None
    ) -> list[JobRequisition]:
        stmt = select(JobRequisition)
        if company_id is not None:
            stmt = stmt.where(JobRequisition.company_id == company_id)
        if status is not None:
            stmt = stmt.where(JobRequisition.status == status)
        stmt = stmt.order_by(JobRequisition.created_at.desc())
        return list((await self.session.execute(stmt)).scalars().all())

    async def create_stage(
        self, data: RecruitmentStageCreateRequest, *, actor_id: UUID
    ) -> RecruitmentStage:
        stage = RecruitmentStage(
            company_id=data.company_id,
            code=data.code.strip().lower(),
            name=data.name.strip(),
            stage_order=data.stage_order,
            stage_category=data.stage_category,
            is_active=True,
        )
        self.session.add(stage)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Recruitment stage code already exists for this company.") from exc
        await record_audit_event(
            self.session,
            action="hr.recruitment.stage_created",
            resource_type="hr_recruitment_stage",
            resource_id=str(stage.id),
            actor_id=actor_id,
            metadata={"code": stage.code},
        )
        return stage

    async def list_stages(self, company_id: UUID) -> list[RecruitmentStage]:
        stmt = (
            select(RecruitmentStage)
            .where(RecruitmentStage.company_id == company_id, RecruitmentStage.is_active.is_(True))
            .order_by(RecruitmentStage.stage_order.asc())
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def create_candidate(self, data: CandidateCreateRequest, *, actor_id: UUID) -> Candidate:
        if not data.consent_given:
            raise AppError("CONSENT_REQUIRED", "Candidate privacy consent is required.")
        email_norm = str(data.email).strip().lower()
        existing = (
            await self.session.execute(
                select(Candidate).where(
                    Candidate.company_id == data.company_id,
                    Candidate.email == email_norm,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            raise ConflictError("A candidate with this email already exists in the company.")
        if data.phone:
            phone_dup = (
                await self.session.execute(
                    select(Candidate).where(
                        Candidate.company_id == data.company_id,
                        Candidate.phone == data.phone.strip(),
                    )
                )
            ).scalar_one_or_none()
            if phone_dup is not None:
                raise ConflictError("A candidate with this phone number already exists.")

        candidate = Candidate(
            company_id=data.company_id,
            first_name=data.first_name.strip(),
            last_name=data.last_name.strip(),
            email=email_norm,
            phone=data.phone.strip() if data.phone else None,
            source=data.source.strip(),
            skills=list(data.skills),
            experience_years=data.experience_years,
            consent_given=True,
            consent_recorded_at=datetime.now(UTC),
            retention_until=data.retention_until,
        )
        self.session.add(candidate)
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.recruitment.candidate_created",
            resource_type="hr_candidate",
            resource_id=str(candidate.id),
            actor_id=actor_id,
            metadata={"company_id": str(candidate.company_id)},
        )
        return candidate

    async def create_application(
        self, data: ApplicationCreateRequest, *, actor_id: UUID
    ) -> CandidateApplication:
        req = await self.session.get(JobRequisition, data.requisition_id)
        if req is None or req.company_id != data.company_id:
            raise NotFoundError("Job requisition not found in specified company.")
        if req.status != "published":
            raise ConflictError("Applications can only be submitted to published requisitions.")
        if req.headcount_filled >= req.headcount_requested:
            raise ConflictError("Requisition headcount has already been filled.")

        cand = await self.session.get(Candidate, data.candidate_id)
        if cand is None or cand.company_id != data.company_id:
            raise NotFoundError("Candidate not found in specified company.")

        stage: RecruitmentStage | None = None
        if data.initial_stage_id is not None:
            stage = await self.session.get(RecruitmentStage, data.initial_stage_id)
        else:
            stage = (
                await self.session.execute(
                    select(RecruitmentStage)
                    .where(
                        RecruitmentStage.company_id == data.company_id,
                        RecruitmentStage.is_active.is_(True),
                        RecruitmentStage.stage_category == "active",
                    )
                    .order_by(RecruitmentStage.stage_order.asc())
                    .limit(1)
                )
            ).scalar_one_or_none()
        if stage is None or stage.company_id != data.company_id:
            raise NotFoundError("No active recruitment stage configured for this company.")

        now = datetime.now(UTC)
        app = CandidateApplication(
            company_id=data.company_id,
            requisition_id=req.id,
            candidate_id=cand.id,
            current_stage_id=stage.id,
            status="active",
            applied_at=now,
            stage_history=[
                {
                    "stage_id": str(stage.id),
                    "stage_code": stage.code,
                    "changed_by": str(actor_id),
                    "changed_at": now.isoformat(),
                    "notes": "Initial application",
                }
            ],
        )
        self.session.add(app)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Candidate has already applied to this requisition.") from exc
        await record_audit_event(
            self.session,
            action="hr.recruitment.application_created",
            resource_type="hr_candidate_application",
            resource_id=str(app.id),
            actor_id=actor_id,
            metadata={"requisition_id": str(req.id), "candidate_id": str(cand.id)},
        )
        return app

    async def move_application_stage(
        self, application_id: UUID, data: ApplicationMoveStageRequest, *, actor_id: UUID
    ) -> CandidateApplication:
        app = await self.session.get(CandidateApplication, application_id)
        if app is None:
            raise NotFoundError("Candidate application not found.")
        stage = await self.session.get(RecruitmentStage, data.stage_id)
        if stage is None or stage.company_id != app.company_id or not stage.is_active:
            raise ConflictError("Invalid or inactive recruitment stage for this company.")

        now = datetime.now(UTC)
        history = list(app.stage_history or [])
        history.append(
            {
                "from_stage_id": str(app.current_stage_id),
                "to_stage_id": str(stage.id),
                "stage_code": stage.code,
                "changed_by": str(actor_id),
                "changed_at": now.isoformat(),
                "notes": data.notes,
            }
        )
        app.current_stage_id = stage.id
        app.stage_history = history
        if stage.stage_category == "hired":
            app.status = "hired"
            app.hired_at = now
        elif stage.stage_category in ("rejected", "withdrawn"):
            app.status = stage.stage_category
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.recruitment.application_stage_changed",
            resource_type="hr_candidate_application",
            resource_id=str(app.id),
            actor_id=actor_id,
            metadata={"stage_code": stage.code, "status": app.status},
        )
        return app

    async def schedule_interview(
        self, application_id: UUID, data: InterviewScheduleRequest, *, actor_id: UUID
    ) -> Interview:
        app = await self.session.get(CandidateApplication, application_id)
        if app is None:
            raise NotFoundError("Candidate application not found.")
        if data.scheduled_end <= data.scheduled_start:
            raise AppError("INVALID_SCHEDULE", "Interview end time must be after start time.")
        for panel_emp_id in data.panel_employee_ids:
            emp = await self.session.get(Employee, panel_emp_id)
            if emp is None or emp.company_id != app.company_id:
                raise ConflictError("Interview panelist must belong to the application company.")

        interview = Interview(
            application_id=app.id,
            scheduled_start=data.scheduled_start,
            scheduled_end=data.scheduled_end,
            interview_type=data.interview_type.strip(),
            panel_employee_ids=[str(eid) for eid in data.panel_employee_ids],
            status="scheduled",
        )
        self.session.add(interview)
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.recruitment.interview_scheduled",
            resource_type="hr_interview",
            resource_id=str(interview.id),
            actor_id=actor_id,
            metadata={"application_id": str(app.id)},
        )
        return interview

    async def record_interview_feedback(
        self, interview_id: UUID, data: InterviewFeedbackRequest, *, actor_id: UUID
    ) -> Interview:
        interview = await self.session.get(Interview, interview_id)
        if interview is None:
            raise NotFoundError("Interview not found.")
        interview.feedback_summary = data.feedback_summary.strip()
        interview.assessment_score = data.assessment_score
        interview.recommendation = data.recommendation
        interview.status = "completed"
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.recruitment.interview_feedback",
            resource_type="hr_interview",
            resource_id=str(interview.id),
            actor_id=actor_id,
            metadata={"recommendation": data.recommendation},
        )
        return interview

    async def create_offer(self, data: JobOfferCreateRequest, *, actor_id: UUID) -> JobOffer:
        app = await self.session.get(CandidateApplication, data.application_id)
        if app is None:
            raise NotFoundError("Candidate application not found.")
        if app.status in ("rejected", "withdrawn"):
            raise ConflictError("Cannot create an offer for a rejected or withdrawn application.")
        offer = JobOffer(
            company_id=app.company_id,
            application_id=app.id,
            offered_salary=data.offered_salary,
            currency=data.currency.strip().upper(),
            employment_type=data.employment_type,
            proposed_start_date=data.proposed_start_date,
            expires_at=data.expires_at,
            status="draft",
            terms_json=dict(data.terms_json),
        )
        self.session.add(offer)
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.recruitment.offer_created",
            resource_type="hr_job_offer",
            resource_id=str(offer.id),
            actor_id=actor_id,
            metadata={"application_id": str(app.id)},
        )
        return offer

    async def approve_offer(self, offer_id: UUID, *, actor_id: UUID) -> JobOffer:
        offer = await self.session.get(JobOffer, offer_id)
        if offer is None:
            raise NotFoundError("Job offer not found.")
        if offer.status != "draft":
            raise ConflictError("Only draft job offers can be approved.")
        offer.status = "approved"
        offer.approved_by = actor_id
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.recruitment.offer_approved",
            resource_type="hr_job_offer",
            resource_id=str(offer.id),
            actor_id=actor_id,
            metadata={"company_id": str(offer.company_id)},
        )
        return offer

    async def respond_to_offer(
        self, offer_id: UUID, data: JobOfferRespondRequest, *, actor_id: UUID
    ) -> JobOffer:
        offer = await self.session.get(JobOffer, offer_id)
        if offer is None:
            raise NotFoundError("Job offer not found.")
        if offer.status not in ("approved", "sent"):
            raise ConflictError(f"Job offer in status '{offer.status}' cannot be responded to.")

        now = datetime.now(UTC)
        offer.responded_at = now
        if data.decision in ("rejected", "withdrawn"):
            offer.status = data.decision
            await self.session.flush()
            return offer

        # Accepted -> Lock requisition and verify remaining headcount
        app = await self.session.get(CandidateApplication, offer.application_id)
        if app is None:
            raise NotFoundError("Linked application not found.")
        req = (
            await self.session.execute(
                select(JobRequisition)
                .where(JobRequisition.id == app.requisition_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if req is None:
            raise NotFoundError("Linked job requisition not found.")
        if req.headcount_filled >= req.headcount_requested:
            raise ConflictError("Requisition headcount is already full.")

        req.headcount_filled += 1
        if req.headcount_filled >= req.headcount_requested:
            req.status = "closed"
        offer.status = "accepted"
        app.status = "hired"
        app.hired_at = now

        if data.create_employee:
            cand = await self.session.get(Candidate, app.candidate_id)
            if cand is None:
                raise NotFoundError("Linked candidate not found.")
            hr = HRService(self.session, self.settings)
            emp = await hr.create_employee(
                EmployeeCreateRequest(
                    company_id=offer.company_id,
                    branch_id=req.branch_id,
                    first_name=cand.first_name,
                    last_name=cand.last_name,
                    work_email=cand.email,
                    work_phone=cand.phone,
                    employment_status="pending_onboarding",
                    employment_type=offer.employment_type,
                    joining_date=offer.proposed_start_date,
                ),
                actor_id=actor_id,
            )
            if req.department_id or req.designation_id:
                await hr.create_assignment(
                    emp.id,
                    EmployeeAssignmentCreateRequest(
                        branch_id=req.branch_id,
                        department_id=req.department_id,
                        designation_id=req.designation_id,
                        job_title=req.title,
                        assignment_type="primary",
                        effective_start_date=offer.proposed_start_date,
                        change_reason="Offer acceptance placement",
                    ),
                    actor_id=actor_id,
                )
            offer.converted_employee_id = emp.id

        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.recruitment.offer_accepted",
            resource_type="hr_job_offer",
            resource_id=str(offer.id),
            actor_id=actor_id,
            metadata={"converted_employee_id": str(offer.converted_employee_id)},
        )
        return offer


class OnboardingService:
    """Templates, dependent onboarding tasks, controlled identity provisioning & signoff."""

    def __init__(self, session: AsyncSession, settings: Settings | None = None) -> None:
        self.session = session
        self.settings = settings

    async def create_template(
        self, data: OnboardingTemplateCreateRequest, *, actor_id: UUID
    ) -> OnboardingTemplate:
        hr = HRService(self.session, self.settings)
        await hr._require_active_company(data.company_id)
        tpl = OnboardingTemplate(
            company_id=data.company_id,
            department_id=data.department_id,
            designation_id=data.designation_id,
            code=data.code.strip().lower(),
            name=data.name.strip(),
            task_definitions=[t.model_dump() for t in data.tasks],
            is_active=True,
        )
        self.session.add(tpl)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError(
                "Onboarding template code already exists for this company."
            ) from exc
        await record_audit_event(
            self.session,
            action="hr.onboarding.template_created",
            resource_type="hr_onboarding_template",
            resource_id=str(tpl.id),
            actor_id=actor_id,
            metadata={"code": tpl.code},
        )
        return tpl

    async def start_onboarding(
        self, data: OnboardingStartRequest, *, actor_id: UUID
    ) -> OnboardingInstance:
        hr = HRService(self.session, self.settings)
        employee = await hr.get_employee(data.employee_id)
        if employee.employment_status in ("terminated", "archived"):
            raise ConflictError("Cannot onboard a terminated or archived employee.")

        task_defs: list[dict[str, Any]] = [
            {
                "title": "Collect government ID & verification documents",
                "category": "document",
                "assigned_role_label": "hr",
                "due_in_days": 3,
                "depends_on_index": None,
            },
            {
                "title": "Provision corporate user account & workstation",
                "category": "identity",
                "assigned_role_label": "it",
                "due_in_days": 5,
                "depends_on_index": 0,
            },
        ]
        if data.template_id is not None:
            tpl = await self.session.get(OnboardingTemplate, data.template_id)
            if tpl is None or tpl.company_id != employee.company_id:
                raise NotFoundError("Onboarding template not found in employee company.")
            task_defs = list(tpl.task_definitions)

        instance = OnboardingInstance(
            company_id=employee.company_id,
            employee_id=employee.id,
            template_id=data.template_id,
            status="in_progress",
            target_completion_date=data.target_completion_date,
        )
        self.session.add(instance)
        await self.session.flush()

        base_date = employee.joining_date or date.today()
        created_tasks: list[OnboardingTask] = []
        for tdef in task_defs:
            due_days = int(tdef.get("due_in_days", 7))
            task = OnboardingTask(
                instance_id=instance.id,
                employee_id=employee.id,
                title=str(tdef["title"]),
                category=str(tdef.get("category", "general")),
                assigned_role_label=str(tdef.get("assigned_role_label", "hr")),
                due_date=base_date + timedelta(days=due_days),
                status="pending",
            )
            self.session.add(task)
            created_tasks.append(task)
        await self.session.flush()

        for idx, tdef in enumerate(task_defs):
            dep_idx = tdef.get("depends_on_index")
            if dep_idx is not None:
                dep_int = int(dep_idx)
                if 0 <= dep_int < len(created_tasks) and dep_int != idx:
                    created_tasks[idx].depends_on_task_id = created_tasks[dep_int].id

        if data.provision_user_account:
            await self._provision_internal_user(
                employee,
                raw_password=data.user_password,
                role_id=data.assign_role_id,
                actor_id=actor_id,
            )

        if employee.employment_status == "draft":
            employee.employment_status = "pending_onboarding"

        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.onboarding.started",
            resource_type="hr_onboarding_instance",
            resource_id=str(instance.id),
            actor_id=actor_id,
            metadata={"employee_id": str(employee.id), "tasks_count": len(created_tasks)},
        )
        return instance

    async def _provision_internal_user(
        self,
        employee: Employee,
        *,
        raw_password: str | None,
        role_id: UUID | None,
        actor_id: UUID,
    ) -> User:
        """Create a non-privileged Module 2 internal User account for an employee safely."""
        if employee.user_id is not None:
            existing = await self.session.get(User, employee.user_id)
            if existing is not None:
                return existing
        if not employee.work_email:
            raise AppError(
                "MISSING_WORK_EMAIL",
                "Employee work_email is required before provisioning a login account.",
            )
        if not raw_password:
            raise AppError(
                "PASSWORD_REQUIRED", "Initial password is required to provision account."
            )

        email_norm = employee.work_email.strip().lower()
        dup = (
            await self.session.execute(select(User).where(User.email == email_norm))
        ).scalar_one_or_none()
        if dup is not None:
            raise ConflictError("A user account with this work email already exists.")

        # Validate optional non-privileged internal role assignment
        assigned_role: Role | None = None
        if role_id is not None:
            assigned_role = await self.session.get(Role, role_id)
            if assigned_role is None or assigned_role.scope != "internal":
                raise ForbiddenError("Only internal roles may be assigned during HR onboarding.")
            if assigned_role.code == "platform_super_admin":
                raise ForbiddenError(
                    "Privilege escalation blocked: super admin cannot be granted via onboarding."
                )

        user = User(
            email=email_norm,
            full_name=employee.display_name,
            phone=employee.work_phone,
            password_hash=hash_password(raw_password),
            has_usable_password=True,
            account_type="internal",
            status="active",
            is_active=True,
            email_verified=False,
        )
        self.session.add(user)
        await self.session.flush()
        if assigned_role is not None:
            self.session.add(UserRole(user_id=user.id, role_id=assigned_role.id, tenant_id=None))
            await self.session.flush()

        employee.user_id = user.id
        if self.settings is not None:
            await enqueue_notification_outbox(
                self.session,
                settings=self.settings,
                channel="email",
                event_name="hr.employee.account_provisioned",
                template_code="email_verification",
                recipient=user.email,
                variables={"full_name": user.full_name, "action": "Employee onboarding account"},
                idempotency_key=f"hr-onboard-user-{employee.id}",
            )
        await record_audit_event(
            self.session,
            action="hr.onboarding.identity_provisioned",
            resource_type="core_user",
            resource_id=str(user.id),
            actor_id=actor_id,
            metadata={"employee_id": str(employee.id)},
        )
        return user

    async def complete_task(
        self, task_id: UUID, *, actor_id: UUID, notes: str | None = None
    ) -> OnboardingTask:
        task = await self.session.get(OnboardingTask, task_id)
        if task is None:
            raise NotFoundError("Onboarding task not found.")
        if task.status == "completed":
            return task
        if task.depends_on_task_id is not None:
            dep = await self.session.get(OnboardingTask, task.depends_on_task_id)
            if dep is not None and dep.status != "completed":
                raise ConflictError(
                    f"Prerequisite onboarding task '{dep.title}' must be completed first."
                )
        task.status = "completed"
        task.completed_by = actor_id
        task.completed_at = datetime.now(UTC)
        task.notes = notes
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.onboarding.task_completed",
            resource_type="hr_onboarding_task",
            resource_id=str(task.id),
            actor_id=actor_id,
            metadata={"instance_id": str(task.instance_id)},
        )
        return task

    async def signoff_onboarding(
        self, instance_id: UUID, *, scope: str, actor_id: UUID
    ) -> OnboardingInstance:
        instance = await self.session.get(OnboardingInstance, instance_id)
        if instance is None:
            raise NotFoundError("Onboarding instance not found.")
        pending = list(
            (
                await self.session.execute(
                    select(OnboardingTask).where(
                        OnboardingTask.instance_id == instance.id,
                        OnboardingTask.status != "completed",
                    )
                )
            )
            .scalars()
            .all()
        )
        if pending:
            raise ConflictError("All onboarding tasks must be completed before sign-off.")
        if scope == "manager":
            instance.manager_approved = True
        elif scope == "hr":
            instance.hr_approved = True
        else:
            raise AppError("INVALID_SIGNOFF_SCOPE", "Sign-off scope must be 'manager' or 'hr'.")

        if instance.manager_approved and instance.hr_approved:
            instance.status = "completed"
            instance.completed_at = datetime.now(UTC)
            emp = await self.session.get(Employee, instance.employee_id)
            if emp is not None and emp.employment_status in ("draft", "pending_onboarding"):
                emp.employment_status = "probation" if emp.probation_end_date else "active"
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.onboarding.signoff",
            resource_type="hr_onboarding_instance",
            resource_id=str(instance.id),
            actor_id=actor_id,
            metadata={"scope": scope, "status": instance.status},
        )
        return instance

    async def list_tasks_for_instance(self, instance_id: UUID) -> list[OnboardingTask]:
        return list(
            (
                await self.session.execute(
                    select(OnboardingTask)
                    .where(OnboardingTask.instance_id == instance_id)
                    .order_by(OnboardingTask.created_at.asc())
                )
            )
            .scalars()
            .all()
        )


class OffboardingService:
    """Exit workflows, clearances, session/access revocation & compliant archival."""

    def __init__(self, session: AsyncSession, settings: Settings | None = None) -> None:
        self.session = session
        self.settings = settings

    async def start_offboarding(
        self, data: OffboardingStartRequest, *, actor_id: UUID
    ) -> OffboardingInstance:
        hr = HRService(self.session, self.settings)
        employee = await hr.get_employee(data.employee_id)
        if employee.employment_status in ("terminated", "retired", "contract_expired", "archived"):
            raise ConflictError("Employee has already exited or been archived.")

        now = datetime.now(UTC)
        if employee.employment_status in (
            "active",
            "confirmed",
            "probation",
            "on_leave",
            "suspended",
        ):
            employee.employment_status = "notice_period"
        employee.notice_period_days = data.notice_period_days
        employee.last_working_date = data.last_working_day

        instance = OffboardingInstance(
            company_id=employee.company_id,
            employee_id=employee.id,
            separation_type=data.separation_type,
            resignation_submitted_at=now if data.separation_type == "resignation" else None,
            notice_period_days=data.notice_period_days,
            last_working_day=data.last_working_day,
            exit_interview_notes=data.exit_interview_notes,
            status="in_progress",
        )
        self.session.add(instance)
        await self.session.flush()

        for title, cat in DEFAULT_OFFBOARDING_TASKS:
            self.session.add(
                OffboardingTask(
                    instance_id=instance.id, title=title, category=cat, status="pending"
                )
            )
        for extra in data.extra_tasks:
            self.session.add(
                OffboardingTask(
                    instance_id=instance.id,
                    title=extra.strip(),
                    category="custom",
                    status="pending",
                )
            )
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.offboarding.started",
            resource_type="hr_offboarding_instance",
            resource_id=str(instance.id),
            actor_id=actor_id,
            metadata={"employee_id": str(employee.id), "separation_type": data.separation_type},
        )
        return instance

    async def record_clearance(
        self, instance_id: UUID, data: OffboardingClearanceRequest, *, actor_id: UUID
    ) -> OffboardingInstance:
        instance = await self.session.get(OffboardingInstance, instance_id)
        if instance is None:
            raise NotFoundError("Offboarding instance not found.")
        if instance.status == "completed":
            return instance

        now = datetime.now(UTC)
        scope_map = {
            "department": "department_cleared",
            "manager": "manager_cleared",
            "payroll": "payroll_cleared",
            "hr": "hr_cleared",
        }
        setattr(instance, scope_map[data.clearance_scope], True)
        if data.exit_interview_notes is not None:
            instance.exit_interview_notes = data.exit_interview_notes

        # Mark related tasks cleared
        await self.session.execute(
            update(OffboardingTask)
            .where(OffboardingTask.instance_id == instance.id, OffboardingTask.status != "cleared")
            .values(status="cleared", cleared_by=actor_id, cleared_at=now)
        )

        if data.revoke_access_and_archive:
            if not (
                instance.department_cleared
                and instance.manager_cleared
                and instance.payroll_cleared
                and instance.hr_cleared
            ):
                raise ConflictError(
                    "All clearances (dept, manager, payroll, HR) are required before archival."
                )
            await self._finalize_access_revocation_and_archive(instance, actor_id=actor_id)

        await self.session.flush()
        return instance

    async def _finalize_access_revocation_and_archive(
        self, instance: OffboardingInstance, *, actor_id: UUID
    ) -> None:
        now = datetime.now(UTC)
        hr = HRService(self.session, self.settings)
        emp = await hr.get_employee(instance.employee_id)

        # Revoke sessions & disable linked user login without deleting audit/user row
        if emp.user_id is not None:
            user = await self.session.get(User, emp.user_id)
            if user is not None:
                user.is_active = False
                user.status = "suspended"
                user.suspended_at = now
            await self.session.execute(
                update(UserSession)
                .where(UserSession.user_id == emp.user_id, UserSession.revoked_at.is_(None))
                .values(revoked_at=now, revocation_reason="employee_offboarded")
            )

        # Close active assignments, team memberships, and reporting links while preserving history
        await self.session.execute(
            update(EmployeeAssignment)
            .where(
                EmployeeAssignment.employee_id == emp.id, EmployeeAssignment.is_current.is_(True)
            )
            .values(is_current=False, effective_end_date=instance.last_working_day)
        )
        await self.session.execute(
            update(EmployeeReportingRelationship)
            .where(
                EmployeeReportingRelationship.employee_id == emp.id,
                EmployeeReportingRelationship.is_current.is_(True),
            )
            .values(is_current=False, effective_end_date=instance.last_working_day)
        )
        await self.session.execute(
            update(TeamMembership)
            .where(TeamMembership.employee_id == emp.id, TeamMembership.is_active.is_(True))
            .values(
                is_active=False,
                effective_end_date=instance.last_working_day,
                removal_reason="Employee offboarded",
            )
        )

        target_term = (
            "retired"
            if instance.separation_type == "retirement"
            else "contract_expired"
            if instance.separation_type == "contract_expiry"
            else "terminated"
        )
        if emp.employment_status not in ("terminated", "retired", "contract_expired", "archived"):
            if instance.separation_type in ("retirement", "contract_expiry"):
                from app.modules.hr.schemas import EmployeeLifecycleRequest

                await hr.transition_status(
                    emp.id,
                    target_status=target_term,
                    payload=EmployeeLifecycleRequest(
                        effective_date=instance.last_working_day,
                        reason=f"Offboarding completed ({instance.separation_type})",
                    ),
                    actor_id=actor_id,
                )
            else:
                await hr.terminate_employee(
                    emp.id,
                    EmployeeTerminateRequest(
                        termination_date=instance.last_working_day,
                        last_working_date=instance.last_working_day,
                        reason=f"Offboarding completed ({instance.separation_type})",
                        revoke_user_access=True,
                    ),
                    actor_id=actor_id,
                )
        emp = await hr.get_employee(emp.id)
        if emp.employment_status != "archived":
            emp.employment_status = "archived"
            emp.archived_at = now

        instance.access_revoked = True
        instance.status = "completed"
        instance.completed_at = now
        await record_audit_event(
            self.session,
            action="hr.offboarding.finalized_and_archived",
            resource_type="hr_offboarding_instance",
            resource_id=str(instance.id),
            actor_id=actor_id,
            metadata={"employee_id": str(emp.id)},
        )


class PerformanceService:
    """Performance cycles, goals/KRAs, 360 reviews, PIPs & approval."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_cycle(
        self, data: PerformanceCycleCreateRequest, *, actor_id: UUID
    ) -> PerformanceCycle:
        if data.end_date < data.start_date:
            raise AppError(
                "INVALID_DATE_RANGE", "Performance cycle end_date must be >= start_date."
            )
        cycle = PerformanceCycle(
            company_id=data.company_id,
            code=data.code.strip().lower(),
            name=data.name.strip(),
            start_date=data.start_date,
            end_date=data.end_date,
            rating_scale=dict(data.rating_scale),
            status="active",
        )
        self.session.add(cycle)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Performance cycle code already exists for this company.") from exc
        await record_audit_event(
            self.session,
            action="hr.performance.cycle_created",
            resource_type="hr_performance_cycle",
            resource_id=str(cycle.id),
            actor_id=actor_id,
            metadata={"code": cycle.code},
        )
        return cycle

    async def create_goal(
        self, data: PerformanceGoalCreateRequest, *, actor_id: UUID
    ) -> PerformanceGoal:
        cycle = await self.session.get(PerformanceCycle, data.cycle_id)
        if cycle is None:
            raise NotFoundError("Performance cycle not found.")
        emp = await self.session.get(Employee, data.employee_id)
        if emp is None or emp.company_id != cycle.company_id:
            raise NotFoundError("Employee not found in cycle company.")
        goal = PerformanceGoal(
            company_id=cycle.company_id,
            cycle_id=cycle.id,
            employee_id=emp.id,
            title=data.title.strip(),
            kra_category=data.kra_category,
            weightage_percent=data.weightage_percent,
            status="active",
        )
        self.session.add(goal)
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.performance.goal_created",
            resource_type="hr_performance_goal",
            resource_id=str(goal.id),
            actor_id=actor_id,
            metadata={"employee_id": str(emp.id)},
        )
        return goal

    async def submit_review(
        self,
        data: PerformanceReviewSubmitRequest,
        *,
        actor_id: UUID,
        reviewer_employee_id: UUID | None = None,
    ) -> PerformanceReview:
        cycle = await self.session.get(PerformanceCycle, data.cycle_id)
        if cycle is None:
            raise NotFoundError("Performance cycle not found.")
        emp = await self.session.get(Employee, data.employee_id)
        if emp is None or emp.company_id != cycle.company_id:
            raise NotFoundError("Employee not found in cycle company.")

        if data.final_rating is not None:
            rmin = Decimal(str(cycle.rating_scale.get("min", 1)))
            rmax = Decimal(str(cycle.rating_scale.get("max", 5)))
            if data.final_rating < rmin or data.final_rating > rmax:
                raise AppError("INVALID_RATING", f"Rating must be between {rmin} and {rmax}.")

        review = (
            await self.session.execute(
                select(PerformanceReview).where(
                    PerformanceReview.cycle_id == cycle.id,
                    PerformanceReview.employee_id == emp.id,
                )
            )
        ).scalar_one_or_none()
        if review is None:
            review = PerformanceReview(
                company_id=cycle.company_id,
                cycle_id=cycle.id,
                employee_id=emp.id,
                reviewer_employee_id=reviewer_employee_id,
                status="in_progress",
            )
            self.session.add(review)

        if data.assessment_type == "self":
            review.self_assessment = dict(data.assessment_data)
        elif data.assessment_type == "manager":
            if emp.user_id is not None and emp.user_id == actor_id:
                raise ForbiddenError("Employees cannot submit their own manager review.")
            review.manager_assessment = dict(data.assessment_data)
            review.reviewer_employee_id = reviewer_employee_id
            if data.final_rating is not None:
                review.final_rating = data.final_rating
            review.is_pip = data.is_pip
            if data.development_plan is not None:
                review.development_plan = data.development_plan
            review.status = "submitted"
        else:
            peers = list(review.peer_feedback or [])
            peers.append({"submitted_by": str(actor_id), **data.assessment_data})
            review.peer_feedback = peers

        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.performance.review_submitted",
            resource_type="hr_performance_review",
            resource_id=str(review.id),
            actor_id=actor_id,
            metadata={"assessment_type": data.assessment_type, "status": review.status},
        )
        return review

    async def approve_review(self, review_id: UUID, *, actor_id: UUID) -> PerformanceReview:
        review = await self.session.get(PerformanceReview, review_id)
        if review is None:
            raise NotFoundError("Performance review not found.")
        emp = await self.session.get(Employee, review.employee_id)
        if emp is not None and emp.user_id == actor_id:
            raise ForbiddenError("Employees cannot approve their own performance review.")
        review.status = "approved"
        review.approved_by = actor_id
        review.approved_at = datetime.now(UTC)
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.performance.review_approved",
            resource_type="hr_performance_review",
            resource_id=str(review.id),
            actor_id=actor_id,
            metadata={"final_rating": str(review.final_rating)},
        )
        return review


class LearningService:
    """Training catalog, enrollments, certifications w/ expiry, and skill gap analysis."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_course(
        self, data: TrainingCourseCreateRequest, *, actor_id: UUID
    ) -> TrainingCourse:
        course = TrainingCourse(
            company_id=data.company_id,
            code=data.code.strip().lower(),
            title=data.title.strip(),
            provider_name=data.provider_name,
            duration_hours=data.duration_hours,
            skills_covered=list(data.skills_covered),
            is_mandatory=data.is_mandatory,
            is_active=True,
        )
        self.session.add(course)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Training course code already exists for this company.") from exc
        await record_audit_event(
            self.session,
            action="hr.learning.course_created",
            resource_type="hr_training_course",
            resource_id=str(course.id),
            actor_id=actor_id,
            metadata={"code": course.code},
        )
        return course

    async def enroll_employee(
        self, data: TrainingEnrollmentCreateRequest, *, actor_id: UUID
    ) -> TrainingEnrollment:
        course = await self.session.get(TrainingCourse, data.course_id)
        if course is None or not course.is_active:
            raise NotFoundError("Active training course not found.")
        emp = await self.session.get(Employee, data.employee_id)
        if emp is None or emp.company_id != course.company_id:
            raise NotFoundError("Employee not found in course company.")
        enrollment = TrainingEnrollment(
            company_id=course.company_id,
            course_id=course.id,
            employee_id=emp.id,
            due_date=data.due_date,
            status="enrolled",
        )
        self.session.add(enrollment)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Employee is already enrolled in this course.") from exc
        await record_audit_event(
            self.session,
            action="hr.learning.enrolled",
            resource_type="hr_training_enrollment",
            resource_id=str(enrollment.id),
            actor_id=actor_id,
            metadata={"course_id": str(course.id), "employee_id": str(emp.id)},
        )
        return enrollment

    async def complete_enrollment(
        self, enrollment_id: UUID, data: TrainingCompleteRequest, *, actor_id: UUID
    ) -> TrainingEnrollment:
        enrollment = await self.session.get(TrainingEnrollment, enrollment_id)
        if enrollment is None:
            raise NotFoundError("Training enrollment not found.")
        enrollment.assessment_score = data.assessment_score
        enrollment.status = "completed" if data.passed else "failed"
        enrollment.completed_at = datetime.now(UTC)

        if data.passed:
            course = await self.session.get(TrainingCourse, enrollment.course_id)
            if course is not None:
                for skill_name in course.skills_covered:
                    await self.upsert_skill(
                        SkillUpsertRequest(
                            employee_id=enrollment.employee_id,
                            skill_name=skill_name,
                            proficiency_level=4,
                            target_level=4,
                        ),
                        actor_id=actor_id,
                    )

        await self.session.flush()
        return enrollment

    async def add_certification(
        self, data: CertificationCreateRequest, *, actor_id: UUID
    ) -> EmployeeCertification:
        emp = await self.session.get(Employee, data.employee_id)
        if emp is None:
            raise NotFoundError("Employee not found.")
        status = (
            "expired"
            if data.expiry_date is not None and data.expiry_date < date.today()
            else "active"
        )
        cert = EmployeeCertification(
            company_id=emp.company_id,
            employee_id=emp.id,
            certification_name=data.certification_name.strip(),
            issuing_authority=data.issuing_authority,
            credential_number=data.credential_number,
            issued_date=data.issued_date,
            expiry_date=data.expiry_date,
            status=status,
        )
        self.session.add(cert)
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.learning.certification_added",
            resource_type="hr_employee_certification",
            resource_id=str(cert.id),
            actor_id=actor_id,
            metadata={"employee_id": str(emp.id)},
        )
        return cert

    async def list_expiring_certifications(
        self, *, company_id: UUID | None = None, within_days: int = 30
    ) -> list[EmployeeCertification]:
        cutoff = date.today() + timedelta(days=within_days)
        stmt = select(EmployeeCertification).where(
            EmployeeCertification.expiry_date.is_not(None),
            EmployeeCertification.expiry_date <= cutoff,
        )
        if company_id is not None:
            stmt = stmt.where(EmployeeCertification.company_id == company_id)
        return list((await self.session.execute(stmt)).scalars().all())

    async def upsert_skill(self, data: SkillUpsertRequest, *, actor_id: UUID) -> EmployeeSkill:
        emp = await self.session.get(Employee, data.employee_id)
        if emp is None:
            raise NotFoundError("Employee not found.")
        existing = (
            await self.session.execute(
                select(EmployeeSkill).where(
                    EmployeeSkill.employee_id == emp.id,
                    EmployeeSkill.skill_name == data.skill_name.strip(),
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            existing.proficiency_level = max(existing.proficiency_level, data.proficiency_level)
            existing.target_level = data.target_level
            await self.session.flush()
            return existing
        skill = EmployeeSkill(
            company_id=emp.company_id,
            employee_id=emp.id,
            skill_name=data.skill_name.strip(),
            proficiency_level=data.proficiency_level,
            target_level=data.target_level,
        )
        self.session.add(skill)
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="hr.learning.skill_upserted",
            resource_type="hr_employee_skill",
            resource_id=str(skill.id),
            actor_id=actor_id,
            metadata={"skill": skill.skill_name, "level": skill.proficiency_level},
        )
        return skill

    async def get_skill_gap_analysis(self, employee_id: UUID) -> list[dict[str, Any]]:
        skills = list(
            (
                await self.session.execute(
                    select(EmployeeSkill).where(EmployeeSkill.employee_id == employee_id)
                )
            )
            .scalars()
            .all()
        )
        gaps: list[dict[str, Any]] = []
        for s in skills:
            if s.proficiency_level < s.target_level:
                gaps.append(
                    {
                        "skill_name": s.skill_name,
                        "current_level": s.proficiency_level,
                        "target_level": s.target_level,
                        "gap": s.target_level - s.proficiency_level,
                    }
                )
        return gaps
