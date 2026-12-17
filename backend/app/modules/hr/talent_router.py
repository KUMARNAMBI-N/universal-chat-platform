"""Talent & Lifecycle Router: Recruitment, Onboarding, Offboarding, Performance & Learning."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import AuthenticatedPrincipal, require_permissions
from app.core.config import Settings, get_settings
from app.infrastructure.database import get_db_session
from app.modules.hr.schemas_talent import (
    ApplicationCreateRequest,
    ApplicationMoveStageRequest,
    ApplicationResponse,
    CandidateCreateRequest,
    CandidateResponse,
    CertificationCreateRequest,
    CertificationResponse,
    InterviewFeedbackRequest,
    InterviewResponse,
    InterviewScheduleRequest,
    JobOfferCreateRequest,
    JobOfferRespondRequest,
    JobOfferResponse,
    OffboardingClearanceRequest,
    OffboardingInstanceResponse,
    OffboardingStartRequest,
    OnboardingInstanceResponse,
    OnboardingStartRequest,
    OnboardingTaskResponse,
    OnboardingTemplateCreateRequest,
    OnboardingTemplateResponse,
    PerformanceCycleCreateRequest,
    PerformanceCycleResponse,
    PerformanceGoalCreateRequest,
    PerformanceGoalResponse,
    PerformanceReviewResponse,
    PerformanceReviewSubmitRequest,
    RecruitmentStageCreateRequest,
    RecruitmentStageResponse,
    RequisitionCreateRequest,
    RequisitionResponse,
    SkillResponse,
    SkillUpsertRequest,
    TrainingCompleteRequest,
    TrainingCourseCreateRequest,
    TrainingCourseResponse,
    TrainingEnrollmentCreateRequest,
    TrainingEnrollmentResponse,
)
from app.modules.hr.talent_service import (
    LearningService,
    OffboardingService,
    OnboardingService,
    PerformanceService,
    RecruitmentService,
)
from app.shared.schemas import APIResponse, ResponseMeta

router = APIRouter()


def _meta(request: Request) -> ResponseMeta:
    return ResponseMeta(request_id=getattr(request.state, "request_id", None))


# --- Recruitment / ATS ---


@router.post(
    "/recruitment/requisitions",
    response_model=APIResponse[RequisitionResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_requisition(
    payload: RequisitionCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:recruitment:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[RequisitionResponse]:
    req = await RecruitmentService(session).create_requisition(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=RequisitionResponse.model_validate(req), meta=_meta(request))


@router.post(
    "/recruitment/requisitions/{requisition_id}/approve",
    response_model=APIResponse[RequisitionResponse],
)
async def approve_requisition(
    requisition_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:recruitment:approve"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    publish: Annotated[bool, Query()] = True,
) -> APIResponse[RequisitionResponse]:
    req = await RecruitmentService(session).approve_requisition(
        requisition_id, actor_id=principal.user_id, publish=publish
    )
    await session.commit()
    return APIResponse(data=RequisitionResponse.model_validate(req), meta=_meta(request))


@router.get(
    "/recruitment/requisitions",
    response_model=APIResponse[list[RequisitionResponse]],
)
async def list_requisitions(
    request: Request,
    _principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:recruitment:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    company_id: Annotated[UUID | None, Query()] = None,
    req_status: Annotated[str | None, Query(alias="status")] = None,
) -> APIResponse[list[RequisitionResponse]]:
    rows = await RecruitmentService(session).list_requisitions(
        company_id=company_id, status=req_status
    )
    return APIResponse(
        data=[RequisitionResponse.model_validate(r) for r in rows], meta=_meta(request)
    )


@router.post(
    "/recruitment/stages",
    response_model=APIResponse[RecruitmentStageResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_recruitment_stage(
    payload: RecruitmentStageCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:recruitment:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[RecruitmentStageResponse]:
    stage = await RecruitmentService(session).create_stage(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=RecruitmentStageResponse.model_validate(stage), meta=_meta(request))


@router.post(
    "/recruitment/candidates",
    response_model=APIResponse[CandidateResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_candidate(
    payload: CandidateCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:recruitment:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[CandidateResponse]:
    cand = await RecruitmentService(session).create_candidate(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=CandidateResponse.model_validate(cand), meta=_meta(request))


@router.post(
    "/recruitment/applications",
    response_model=APIResponse[ApplicationResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_application(
    payload: ApplicationCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:recruitment:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ApplicationResponse]:
    app = await RecruitmentService(session).create_application(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=ApplicationResponse.model_validate(app), meta=_meta(request))


@router.post(
    "/recruitment/applications/{application_id}/stage",
    response_model=APIResponse[ApplicationResponse],
)
async def move_application_stage(
    application_id: UUID,
    payload: ApplicationMoveStageRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:recruitment:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ApplicationResponse]:
    app = await RecruitmentService(session).move_application_stage(
        application_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ApplicationResponse.model_validate(app), meta=_meta(request))


@router.post(
    "/recruitment/applications/{application_id}/interviews",
    response_model=APIResponse[InterviewResponse],
    status_code=status.HTTP_201_CREATED,
)
async def schedule_interview(
    application_id: UUID,
    payload: InterviewScheduleRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:recruitment:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[InterviewResponse]:
    iv = await RecruitmentService(session).schedule_interview(
        application_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=InterviewResponse.model_validate(iv), meta=_meta(request))


@router.post(
    "/recruitment/interviews/{interview_id}/feedback",
    response_model=APIResponse[InterviewResponse],
)
async def record_interview_feedback(
    interview_id: UUID,
    payload: InterviewFeedbackRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:recruitment:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[InterviewResponse]:
    iv = await RecruitmentService(session).record_interview_feedback(
        interview_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=InterviewResponse.model_validate(iv), meta=_meta(request))


@router.post(
    "/recruitment/offers",
    response_model=APIResponse[JobOfferResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_job_offer(
    payload: JobOfferCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:recruitment:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[JobOfferResponse]:
    offer = await RecruitmentService(session).create_offer(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=JobOfferResponse.model_validate(offer), meta=_meta(request))


@router.post(
    "/recruitment/offers/{offer_id}/approve",
    response_model=APIResponse[JobOfferResponse],
)
async def approve_job_offer(
    offer_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:recruitment:approve"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[JobOfferResponse]:
    offer = await RecruitmentService(session).approve_offer(offer_id, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=JobOfferResponse.model_validate(offer), meta=_meta(request))


@router.post(
    "/recruitment/offers/{offer_id}/respond",
    response_model=APIResponse[JobOfferResponse],
)
async def respond_to_job_offer(
    offer_id: UUID,
    payload: JobOfferRespondRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:recruitment:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[JobOfferResponse]:
    offer = await RecruitmentService(session, settings).respond_to_offer(
        offer_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=JobOfferResponse.model_validate(offer), meta=_meta(request))


# --- Onboarding & Offboarding ---


@router.post(
    "/onboarding/templates",
    response_model=APIResponse[OnboardingTemplateResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_onboarding_template(
    payload: OnboardingTemplateCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:onboarding:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[OnboardingTemplateResponse]:
    tpl = await OnboardingService(session).create_template(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=OnboardingTemplateResponse.model_validate(tpl), meta=_meta(request))


@router.post(
    "/onboarding/instances",
    response_model=APIResponse[OnboardingInstanceResponse],
    status_code=status.HTTP_201_CREATED,
)
async def start_onboarding(
    payload: OnboardingStartRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:onboarding:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[OnboardingInstanceResponse]:
    inst = await OnboardingService(session, settings).start_onboarding(
        payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=OnboardingInstanceResponse.model_validate(inst), meta=_meta(request))


@router.get(
    "/onboarding/instances/{instance_id}/tasks",
    response_model=APIResponse[list[OnboardingTaskResponse]],
)
async def list_onboarding_tasks(
    instance_id: UUID,
    request: Request,
    _principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:onboarding:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[list[OnboardingTaskResponse]]:
    tasks = await OnboardingService(session).list_tasks_for_instance(instance_id)
    return APIResponse(
        data=[OnboardingTaskResponse.model_validate(t) for t in tasks], meta=_meta(request)
    )


@router.post(
    "/onboarding/tasks/{task_id}/complete",
    response_model=APIResponse[OnboardingTaskResponse],
)
async def complete_onboarding_task(
    task_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:onboarding:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    notes: Annotated[str | None, Query()] = None,
) -> APIResponse[OnboardingTaskResponse]:
    task = await OnboardingService(session).complete_task(
        task_id, actor_id=principal.user_id, notes=notes
    )
    await session.commit()
    return APIResponse(data=OnboardingTaskResponse.model_validate(task), meta=_meta(request))


@router.post(
    "/onboarding/instances/{instance_id}/signoff",
    response_model=APIResponse[OnboardingInstanceResponse],
)
async def signoff_onboarding(
    instance_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:onboarding:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    scope: Annotated[str, Query(pattern="^(manager|hr)$")],
) -> APIResponse[OnboardingInstanceResponse]:
    inst = await OnboardingService(session).signoff_onboarding(
        instance_id, scope=scope, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=OnboardingInstanceResponse.model_validate(inst), meta=_meta(request))


@router.post(
    "/offboarding/instances",
    response_model=APIResponse[OffboardingInstanceResponse],
    status_code=status.HTTP_201_CREATED,
)
async def start_offboarding(
    payload: OffboardingStartRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:offboarding:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[OffboardingInstanceResponse]:
    inst = await OffboardingService(session).start_offboarding(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=OffboardingInstanceResponse.model_validate(inst), meta=_meta(request))


@router.post(
    "/offboarding/instances/{instance_id}/clearance",
    response_model=APIResponse[OffboardingInstanceResponse],
)
async def record_offboarding_clearance(
    instance_id: UUID,
    payload: OffboardingClearanceRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:offboarding:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[OffboardingInstanceResponse]:
    inst = await OffboardingService(session).record_clearance(
        instance_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=OffboardingInstanceResponse.model_validate(inst), meta=_meta(request))


# --- Performance & Learning ---


@router.post(
    "/performance/cycles",
    response_model=APIResponse[PerformanceCycleResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_performance_cycle(
    payload: PerformanceCycleCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:performance:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[PerformanceCycleResponse]:
    cyc = await PerformanceService(session).create_cycle(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=PerformanceCycleResponse.model_validate(cyc), meta=_meta(request))


@router.post(
    "/performance/goals",
    response_model=APIResponse[PerformanceGoalResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_performance_goal(
    payload: PerformanceGoalCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:performance:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[PerformanceGoalResponse]:
    goal = await PerformanceService(session).create_goal(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=PerformanceGoalResponse.model_validate(goal), meta=_meta(request))


@router.post(
    "/performance/reviews",
    response_model=APIResponse[PerformanceReviewResponse],
)
async def submit_performance_review(
    payload: PerformanceReviewSubmitRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:performance:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[PerformanceReviewResponse]:
    rev = await PerformanceService(session).submit_review(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=PerformanceReviewResponse.model_validate(rev), meta=_meta(request))


@router.post(
    "/performance/reviews/{review_id}/approve",
    response_model=APIResponse[PerformanceReviewResponse],
)
async def approve_performance_review(
    review_id: UUID,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:performance:approve"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[PerformanceReviewResponse]:
    rev = await PerformanceService(session).approve_review(review_id, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=PerformanceReviewResponse.model_validate(rev), meta=_meta(request))


@router.post(
    "/learning/courses",
    response_model=APIResponse[TrainingCourseResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_training_course(
    payload: TrainingCourseCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:learning:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[TrainingCourseResponse]:
    course = await LearningService(session).create_course(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=TrainingCourseResponse.model_validate(course), meta=_meta(request))


@router.post(
    "/learning/enrollments",
    response_model=APIResponse[TrainingEnrollmentResponse],
    status_code=status.HTTP_201_CREATED,
)
async def enroll_training(
    payload: TrainingEnrollmentCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:learning:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[TrainingEnrollmentResponse]:
    enr = await LearningService(session).enroll_employee(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=TrainingEnrollmentResponse.model_validate(enr), meta=_meta(request))


@router.post(
    "/learning/enrollments/{enrollment_id}/complete",
    response_model=APIResponse[TrainingEnrollmentResponse],
)
async def complete_training(
    enrollment_id: UUID,
    payload: TrainingCompleteRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:learning:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[TrainingEnrollmentResponse]:
    enr = await LearningService(session).complete_enrollment(
        enrollment_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=TrainingEnrollmentResponse.model_validate(enr), meta=_meta(request))


@router.post(
    "/learning/certifications",
    response_model=APIResponse[CertificationResponse],
    status_code=status.HTTP_201_CREATED,
)
async def add_certification(
    payload: CertificationCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:learning:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[CertificationResponse]:
    cert = await LearningService(session).add_certification(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=CertificationResponse.model_validate(cert), meta=_meta(request))


@router.get(
    "/learning/certifications/expiring",
    response_model=APIResponse[list[CertificationResponse]],
)
async def list_expiring_certifications(
    request: Request,
    _principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("hr:learning:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    company_id: Annotated[UUID | None, Query()] = None,
    within_days: Annotated[int, Query(ge=1, le=365)] = 30,
) -> APIResponse[list[CertificationResponse]]:
    certs = await LearningService(session).list_expiring_certifications(
        company_id=company_id, within_days=within_days
    )
    return APIResponse(
        data=[CertificationResponse.model_validate(c) for c in certs], meta=_meta(request)
    )


@router.post(
    "/learning/skills",
    response_model=APIResponse[SkillResponse],
)
async def upsert_skill(
    payload: SkillUpsertRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("hr:learning:manage"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[SkillResponse]:
    sk = await LearningService(session).upsert_skill(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=SkillResponse.model_validate(sk), meta=_meta(request))


@router.get(
    "/learning/employees/{employee_id}/skill-gaps",
    response_model=APIResponse[list[dict[str, Any]]],
)
async def get_skill_gaps(
    employee_id: UUID,
    request: Request,
    _principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("hr:learning:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[list[dict[str, Any]]]:
    gaps = await LearningService(session).get_skill_gap_analysis(employee_id)
    return APIResponse(data=gaps, meta=_meta(request))
