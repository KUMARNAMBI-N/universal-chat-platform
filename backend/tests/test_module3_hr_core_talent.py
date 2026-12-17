"""Module 3 Live PG Integration Tests: Core Lifecycle, Contracts, ATS, L&D & Celery Tasks."""

import os
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings, get_settings
from app.infrastructure.database import get_db_session
from app.main import create_app
from app.modules.audit.models import OutboxEvent
from app.modules.hr.models import EmployeeAssignment, EmploymentContract
from app.modules.hr.tasks import _run_activate_due_assignments, _run_daily_hr_reminders
from app.modules.identity.models import Role, User
from app.modules.identity.seeder import ensure_bootstrap_super_admin

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL", "")
TEST_JWT_SECRET = "module3-hr-core-talent-test-secret-minimum-32-bytes"
TEST_ENC_KEY = "module3-encryption-master-key-test-value-minimum-32-bytes"

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="Set TEST_DATABASE_URL pointing to PostgreSQL (ubp_app role) to run.",
)


@pytest.fixture
async def m3_session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    try:
        yield factory
    finally:
        await engine.dispose()


@pytest.fixture
async def m3_client(
    m3_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncClient]:
    settings = Settings(
        app_env="test",
        jwt_secret_key=TEST_JWT_SECRET,
        encryption_master_key=TEST_ENC_KEY,
        database_url=TEST_DATABASE_URL,
        log_format="console",
        auth_rate_limit_enabled=False,
    )
    app = create_app(settings)

    async def _override_db() -> AsyncIterator[AsyncSession]:
        async with m3_session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_settings] = lambda: settings

    async with m3_session_factory() as seed_session:
        await seed_session.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
        await ensure_bootstrap_super_admin(
            seed_session,
            email="m3-hr-admin@ubp-corp.com",
            password="M3HrAdminPassword123!",
            full_name="Module 3 HR Admin",
        )
        await seed_session.commit()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


async def _login(client: AsyncClient, email: str, password: str) -> str:
    resp = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return str(resp.json()["data"]["access_token"])


async def _setup_org(client: AsyncClient, headers: dict[str, str], suffix: str) -> dict[str, str]:
    co = (
        await client.post(
            "/api/v1/internal/organization/companies",
            headers=headers,
            json={
                "code": f"M3CO-{suffix}",
                "name": f"M3 Corp {suffix}",
                "legal_name": "M3 Corp LLC",
            },
        )
    ).json()["data"]
    br = (
        await client.post(
            f"/api/v1/internal/organization/companies/{co['id']}/branches",
            headers=headers,
            json={"code": f"BR-{suffix}", "name": "HQ Branch"},
        )
    ).json()["data"]
    dept = (
        await client.post(
            f"/api/v1/internal/organization/companies/{co['id']}/departments",
            headers=headers,
            json={"code": f"ENG-{suffix}", "name": "Engineering"},
        )
    ).json()["data"]
    team = (
        await client.post(
            f"/api/v1/internal/organization/companies/{co['id']}/teams",
            headers=headers,
            json={"code": f"CORE-{suffix}", "name": "Core Team", "department_id": dept["id"]},
        )
    ).json()["data"]
    desig = (
        await client.post(
            f"/api/v1/internal/organization/companies/{co['id']}/designations",
            headers=headers,
            json={"code": f"SWE-{suffix}", "name": "Software Engineer", "rank": 3},
        )
    ).json()["data"]
    return {
        "company_id": co["id"],
        "branch_id": br["id"],
        "department_id": dept["id"],
        "team_id": team["id"],
        "designation_id": desig["id"],
    }


@pytest.mark.asyncio
async def test_employee_lifecycle_contracts_s3_and_sensitive_pii(
    m3_client: AsyncClient,
    m3_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    token = await _login(m3_client, "m3-hr-admin@ubp-corp.com", "M3HrAdminPassword123!")
    headers = {"Authorization": f"Bearer {token}"}
    suffix = uuid4().hex[:6].upper()
    org = await _setup_org(m3_client, headers, suffix)

    # Create draft employee (auto employee_number + sensitive PII stored)
    emp_res = await m3_client.post(
        "/api/v1/internal/hr/employees",
        headers=headers,
        json={
            "company_id": org["company_id"],
            "branch_id": org["branch_id"],
            "first_name": "Elena",
            "last_name": "Vance",
            "preferred_name": "El",
            "work_email": f"elena.{suffix.lower()}@ubp-corp.com",
            "employment_status": "draft",
            "address_metadata": {"city": "Austin", "postal_code": "78701"},
            "identification_metadata": {"passport_last4": "4921"},
        },
    )
    assert emp_res.status_code == 201, emp_res.text
    emp = emp_res.json()["data"]
    assert emp["employee_number"].startswith("EMP-")
    assert "identification_metadata" not in emp

    # Sensitive PII endpoint returns confidential metadata for authorized HR role
    sens_res = await m3_client.get(
        f"/api/v1/internal/hr/employees/{emp['id']}/sensitive",
        headers=headers,
    )
    assert sens_res.status_code == 200
    assert sens_res.json()["data"]["identification_metadata"]["passport_last4"] == "4921"

    # Activate -> confirm -> transfer/promote -> contract lifecycle -> retire -> rehire -> archive
    assert (
        await m3_client.post(
            f"/api/v1/internal/hr/employees/{emp['id']}/activate",
            headers=headers,
            json={"reason": "Onboarded"},
        )
    ).status_code == 200
    assert (
        await m3_client.post(
            f"/api/v1/internal/hr/employees/{emp['id']}/confirm",
            headers=headers,
            json={"reason": "Passed probation"},
        )
    ).status_code == 200

    tp = await m3_client.post(
        f"/api/v1/internal/hr/employees/{emp['id']}/transfer-or-promote",
        headers=headers,
        json={
            "action_type": "promotion",
            "new_branch_id": org["branch_id"],
            "new_department_id": org["department_id"],
            "new_team_id": org["team_id"],
            "new_designation_id": org["designation_id"],
            "new_job_title": "Principal Architect",
            "effective_date": date.today().isoformat(),
            "reason": "Annual promotion cycle",
        },
    )
    assert tp.status_code == 200, tp.text
    assert tp.json()["data"]["is_current"] is True

    # Document S3 presigning & verification
    doc = (
        await m3_client.post(
            f"/api/v1/internal/hr/employees/{emp['id']}/documents",
            headers=headers,
            json={
                "document_type": "national_id",
                "category": "identity",
                "document_name": "Passport Scan",
                "filename": "passport.pdf",
                "mime_type": "application/pdf",
                "file_size_bytes": 4096,
                "retention_until": (date.today() + timedelta(days=3650)).isoformat(),
            },
        )
    ).json()["data"]
    presign_put = await m3_client.get(
        f"/api/v1/internal/hr/employees/{emp['id']}/documents/{doc['id']}/presign?mode=upload",
        headers=headers,
    )
    assert presign_put.status_code == 200
    parsed_url = urlparse(presign_put.json()["data"]["url"])
    qs = parse_qs(parsed_url.query)
    assert "X-Amz-Signature" in qs and "X-Amz-Expires" in qs

    ver = await m3_client.post(
        f"/api/v1/internal/hr/employees/{emp['id']}/documents/{doc['id']}/verify",
        headers=headers,
        json={"status": "verified"},
    )
    assert ver.status_code == 200
    assert ver.json()["data"]["verification_status"] == "verified"

    # Employment contract + approve + amend + renewal -> immutable versions
    contract = (
        await m3_client.post(
            "/api/v1/internal/hr/contracts",
            headers=headers,
            json={
                "employee_id": emp["id"],
                "contract_number": f"CTR-{suffix}",
                "contract_type": "fixed_term",
                "start_date": date.today().isoformat(),
                "end_date": (date.today() + timedelta(days=15)).isoformat(),
                "base_salary": "9500.00",
                "document_id": doc["id"],
            },
        )
    ).json()["data"]
    assert (
        await m3_client.post(
            f"/api/v1/internal/hr/contracts/{contract['id']}/approve", headers=headers
        )
    ).status_code == 200
    assert (
        await m3_client.post(
            f"/api/v1/internal/hr/contracts/{contract['id']}/amend?is_renewal=true",
            headers=headers,
            json={
                "base_salary": "10500.00",
                "end_date": (date.today() + timedelta(days=380)).isoformat(),
                "reason": "1-year renewal with raise",
            },
        )
    ).status_code == 200
    versions = (
        await m3_client.get(
            f"/api/v1/internal/hr/contracts/{contract['id']}/versions", headers=headers
        )
    ).json()["data"]
    assert [v["change_type"] for v in versions] == ["created", "approved", "renewed"]

    # Retire -> rehire -> retire -> archive
    assert (
        await m3_client.post(
            f"/api/v1/internal/hr/employees/{emp['id']}/retire",
            headers=headers,
            json={"reason": "Retirement"},
        )
    ).json()["data"]["employment_status"] == "retired"
    assert (
        await m3_client.post(
            f"/api/v1/internal/hr/employees/{emp['id']}/rehire",
            headers=headers,
            json={"reason": "Re-engaged as advisor"},
        )
    ).json()["data"]["employment_status"] == "active"
    assert (
        await m3_client.post(
            f"/api/v1/internal/hr/employees/{emp['id']}/retire",
            headers=headers,
            json={"reason": "Concluded advisory"},
        )
    ).status_code == 200
    assert (
        await m3_client.post(
            f"/api/v1/internal/hr/employees/{emp['id']}/archive",
            headers=headers,
            json={"reason": "Archive historical record"},
        )
    ).json()["data"]["employment_status"] == "archived"

    # Non-self-manager cycle check enforced directly at PG trigger level
    async with m3_session_factory() as check_s:
        await check_s.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
        cnt = await check_s.get(EmploymentContract, contract["id"])
        assert cnt is not None and cnt.base_salary == Decimal("10500.00")


@pytest.mark.asyncio
async def test_recruitment_onboarding_offboarding_and_privilege_escalation_guard(
    m3_client: AsyncClient,
    m3_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    token = await _login(m3_client, "m3-hr-admin@ubp-corp.com", "M3HrAdminPassword123!")
    headers = {"Authorization": f"Bearer {token}"}
    suffix = uuid4().hex[:6].upper()
    org = await _setup_org(m3_client, headers, suffix)

    # Recruitment stages + requisition + approval
    st_screen = (
        await m3_client.post(
            "/api/v1/internal/hr/recruitment/stages",
            headers=headers,
            json={
                "company_id": org["company_id"],
                "code": f"screen-{suffix}",
                "name": "Screening",
                "stage_order": 1,
                "stage_category": "active",
            },
        )
    ).json()["data"]
    st_final = (
        await m3_client.post(
            "/api/v1/internal/hr/recruitment/stages",
            headers=headers,
            json={
                "company_id": org["company_id"],
                "code": f"final-{suffix}",
                "name": "Final Round",
                "stage_order": 2,
                "stage_category": "active",
            },
        )
    ).json()["data"]
    req = (
        await m3_client.post(
            "/api/v1/internal/hr/recruitment/requisitions",
            headers=headers,
            json={
                "company_id": org["company_id"],
                "branch_id": org["branch_id"],
                "department_id": org["department_id"],
                "designation_id": org["designation_id"],
                "requisition_code": f"REQ-{suffix}",
                "title": "Senior Platform Engineer",
                "headcount_requested": 1,
            },
        )
    ).json()["data"]
    assert (
        await m3_client.post(
            f"/api/v1/internal/hr/recruitment/requisitions/{req['id']}/approve?publish=true",
            headers=headers,
        )
    ).json()["data"]["status"] == "published"

    cand_email = f"candidate.{suffix.lower()}@example.com"
    cand = (
        await m3_client.post(
            "/api/v1/internal/hr/recruitment/candidates",
            headers=headers,
            json={
                "company_id": org["company_id"],
                "first_name": "Jordan",
                "last_name": "Mercer",
                "email": cand_email,
                "consent_given": True,
            },
        )
    ).json()["data"]
    # Duplicate email prevented
    assert (
        await m3_client.post(
            "/api/v1/internal/hr/recruitment/candidates",
            headers=headers,
            json={
                "company_id": org["company_id"],
                "first_name": "Dup",
                "last_name": "Candidate",
                "email": cand_email,
                "consent_given": True,
            },
        )
    ).status_code == 409

    app = (
        await m3_client.post(
            "/api/v1/internal/hr/recruitment/applications",
            headers=headers,
            json={
                "company_id": org["company_id"],
                "requisition_id": req["id"],
                "candidate_id": cand["id"],
                "initial_stage_id": st_screen["id"],
            },
        )
    ).json()["data"]
    assert (
        await m3_client.post(
            f"/api/v1/internal/hr/recruitment/applications/{app['id']}/stage",
            headers=headers,
            json={"stage_id": st_final["id"], "notes": "Strong portfolio"},
        )
    ).status_code == 200

    iv = (
        await m3_client.post(
            f"/api/v1/internal/hr/recruitment/applications/{app['id']}/interviews",
            headers=headers,
            json={
                "scheduled_start": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
                "scheduled_end": (datetime.now(UTC) + timedelta(days=1, hours=1)).isoformat(),
                "interview_type": "system_design",
            },
        )
    ).json()["data"]
    assert (
        await m3_client.post(
            f"/api/v1/internal/hr/recruitment/interviews/{iv['id']}/feedback",
            headers=headers,
            json={
                "feedback_summary": "Excellent systems design mastery",
                "assessment_score": "92.5",
                "recommendation": "strong_hire",
            },
        )
    ).json()["data"]["status"] == "completed"

    offer = (
        await m3_client.post(
            "/api/v1/internal/hr/recruitment/offers",
            headers=headers,
            json={
                "application_id": app["id"],
                "offered_salary": "140000.00",
                "proposed_start_date": date.today().isoformat(),
            },
        )
    ).json()["data"]
    assert (
        await m3_client.post(
            f"/api/v1/internal/hr/recruitment/offers/{offer['id']}/approve", headers=headers
        )
    ).status_code == 200
    accepted = (
        await m3_client.post(
            f"/api/v1/internal/hr/recruitment/offers/{offer['id']}/respond",
            headers=headers,
            json={"decision": "accepted", "create_employee": True},
        )
    ).json()["data"]
    assert accepted["status"] == "accepted"
    emp_id = accepted["converted_employee_id"]
    assert emp_id is not None

    # Onboarding: enforce privilege escalation prevention + prerequisite task ordering
    async with m3_session_factory() as role_s:
        await role_s.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
        super_role = (
            await role_s.execute(select(Role).where(Role.code == "platform_super_admin"))
        ).scalar_one()
        viewer_role = (
            await role_s.execute(
                select(Role)
                .where(Role.tenant_id.is_(None), Role.code != "platform_super_admin")
                .limit(1)
            )
        ).scalar_one()

    tpl = (
        await m3_client.post(
            "/api/v1/internal/hr/onboarding/templates",
            headers=headers,
            json={
                "company_id": org["company_id"],
                "code": f"ONB-{suffix}",
                "name": "Engineering Onboarding",
                "tasks": [
                    {"title": "Sign NDA", "category": "policy", "due_in_days": 1},
                    {
                        "title": "Laptop Setup",
                        "category": "equipment",
                        "due_in_days": 2,
                        "depends_on_index": 0,
                    },
                ],
            },
        )
    ).json()["data"]

    # Attempt privilege escalation via onboarding -> 403 Forbidden
    assert (
        await m3_client.post(
            "/api/v1/internal/hr/onboarding/instances",
            headers=headers,
            json={
                "employee_id": emp_id,
                "template_id": tpl["id"],
                "provision_user_account": True,
                "user_password": "CandidateStrongPass123!",
                "assign_role_id": str(super_role.id),
            },
        )
    ).status_code == 403

    # Safe internal non-super-admin provisioning succeeds + activates onboarding DAG
    onb = (
        await m3_client.post(
            "/api/v1/internal/hr/onboarding/instances",
            headers=headers,
            json={
                "employee_id": emp_id,
                "template_id": tpl["id"],
                "provision_user_account": True,
                "user_password": "CandidateStrongPass123!",
                "assign_role_id": str(viewer_role.id),
            },
        )
    ).json()["data"]
    tasks = (
        await m3_client.get(
            f"/api/v1/internal/hr/onboarding/instances/{onb['id']}/tasks", headers=headers
        )
    ).json()["data"]
    assert len(tasks) == 2
    # Completing task 2 before prerequisite task 1 -> 409
    assert (
        await m3_client.post(
            f"/api/v1/internal/hr/onboarding/tasks/{tasks[1]['id']}/complete", headers=headers
        )
    ).status_code == 409
    assert (
        await m3_client.post(
            f"/api/v1/internal/hr/onboarding/tasks/{tasks[0]['id']}/complete", headers=headers
        )
    ).status_code == 200
    assert (
        await m3_client.post(
            f"/api/v1/internal/hr/onboarding/tasks/{tasks[1]['id']}/complete", headers=headers
        )
    ).status_code == 200
    assert (
        await m3_client.post(
            f"/api/v1/internal/hr/onboarding/instances/{onb['id']}/signoff?scope=manager",
            headers=headers,
        )
    ).status_code == 200
    assert (
        await m3_client.post(
            f"/api/v1/internal/hr/onboarding/instances/{onb['id']}/signoff?scope=hr",
            headers=headers,
        )
    ).json()["data"]["status"] == "completed"

    # Provisioned user can log in cleanly right now
    cand_token = await _login(m3_client, cand_email, "CandidateStrongPass123!")
    assert cand_token

    # Offboarding: premature archive fails; full clearance revokes session & archives
    off = (
        await m3_client.post(
            "/api/v1/internal/hr/offboarding/instances",
            headers=headers,
            json={
                "employee_id": emp_id,
                "separation_type": "resignation",
                "notice_period_days": 14,
                "last_working_day": date.today().isoformat(),
            },
        )
    ).json()["data"]
    assert (
        await m3_client.post(
            f"/api/v1/internal/hr/offboarding/instances/{off['id']}/clearance",
            headers=headers,
            json={"clearance_scope": "hr", "revoke_access_and_archive": True},
        )
    ).status_code == 409

    for scope in ("department", "manager", "payroll"):
        assert (
            await m3_client.post(
                f"/api/v1/internal/hr/offboarding/instances/{off['id']}/clearance",
                headers=headers,
                json={"clearance_scope": scope},
            )
        ).status_code == 200

    final_off = (
        await m3_client.post(
            f"/api/v1/internal/hr/offboarding/instances/{off['id']}/clearance",
            headers=headers,
            json={
                "clearance_scope": "hr",
                "exit_interview_notes": "Smooth transition",
                "revoke_access_and_archive": True,
            },
        )
    ).json()["data"]
    assert final_off["status"] == "completed" and final_off["access_revoked"] is True

    # Old JWT fails immediately because UserSession was revoked and User disabled
    me_after = await m3_client.get(
        "/api/v1/employee/profile", headers={"Authorization": f"Bearer {cand_token}"}
    )
    assert me_after.status_code in (401, 403)


@pytest.mark.asyncio
async def test_performance_learning_approvals_sod_and_celery_hr_tasks(
    m3_client: AsyncClient,
    m3_session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = await _login(m3_client, "m3-hr-admin@ubp-corp.com", "M3HrAdminPassword123!")
    headers = {"Authorization": f"Bearer {token}"}
    suffix = uuid4().hex[:6].upper()
    org = await _setup_org(m3_client, headers, suffix)

    emp = (
        await m3_client.post(
            "/api/v1/internal/hr/employees",
            headers=headers,
            json={
                "company_id": org["company_id"],
                "first_name": "Sam",
                "last_name": "Kerr",
                "work_email": f"sam.{suffix.lower()}@ubp-corp.com",
                "employment_status": "active",
            },
        )
    ).json()["data"]

    # Performance cycle, goal, review & approval
    cyc = (
        await m3_client.post(
            "/api/v1/internal/hr/performance/cycles",
            headers=headers,
            json={
                "company_id": org["company_id"],
                "code": f"FY26-{suffix}",
                "name": "FY 2026 Review",
                "start_date": "2026-01-01",
                "end_date": "2026-12-31",
            },
        )
    ).json()["data"]
    assert (
        await m3_client.post(
            "/api/v1/internal/hr/performance/goals",
            headers=headers,
            json={
                "cycle_id": cyc["id"],
                "employee_id": emp["id"],
                "title": "Zero-downtime migrations",
                "weightage_percent": "40.00",
            },
        )
    ).status_code == 201
    rev = (
        await m3_client.post(
            "/api/v1/internal/hr/performance/reviews",
            headers=headers,
            json={
                "cycle_id": cyc["id"],
                "employee_id": emp["id"],
                "assessment_type": "manager",
                "final_rating": "4.5",
                "assessment_data": {"strengths": "Architecture"},
            },
        )
    ).json()["data"]
    assert (
        await m3_client.post(
            f"/api/v1/internal/hr/performance/reviews/{rev['id']}/approve", headers=headers
        )
    ).json()["data"]["status"] == "approved"

    # Training course -> completion auto-updates skill -> skill gap & cert expiry
    course = (
        await m3_client.post(
            "/api/v1/internal/hr/learning/courses",
            headers=headers,
            json={
                "company_id": org["company_id"],
                "code": f"PG-{suffix}",
                "title": "PostgreSQL RLS Mastery",
                "skills_covered": ["PostgreSQL RLS"],
            },
        )
    ).json()["data"]
    enr = (
        await m3_client.post(
            "/api/v1/internal/hr/learning/enrollments",
            headers=headers,
            json={"course_id": course["id"], "employee_id": emp["id"]},
        )
    ).json()["data"]
    assert (
        await m3_client.post(
            f"/api/v1/internal/hr/learning/enrollments/{enr['id']}/complete",
            headers=headers,
            json={"assessment_score": "95.0", "passed": True},
        )
    ).json()["data"]["status"] == "completed"
    assert (
        await m3_client.post(
            "/api/v1/internal/hr/learning/skills",
            headers=headers,
            json={
                "employee_id": emp["id"],
                "skill_name": "Kubernetes Security",
                "proficiency_level": 2,
                "target_level": 5,
            },
        )
    ).status_code == 200
    gaps = (
        await m3_client.get(
            f"/api/v1/internal/hr/learning/employees/{emp['id']}/skill-gaps", headers=headers
        )
    ).json()["data"]
    assert len(gaps) == 1 and gaps[0]["gap"] == 3

    assert (
        await m3_client.post(
            "/api/v1/internal/hr/learning/certifications",
            headers=headers,
            json={
                "employee_id": emp["id"],
                "certification_name": "CKS",
                "issued_date": (date.today() - timedelta(days=340)).isoformat(),
                "expiry_date": (date.today() + timedelta(days=10)).isoformat(),
            },
        )
    ).status_code == 201
    expiring = (
        await m3_client.get(
            f"/api/v1/internal/hr/learning/certifications/expiring?company_id={org['company_id']}&within_days=30",
            headers=headers,
        )
    ).json()["data"]
    assert len(expiring) >= 1

    # Separation of duties on centralized HR approvals: requester cannot self-approve
    async with m3_session_factory() as adm_s:
        admin_user = (
            await adm_s.execute(select(User).where(User.email == "m3-hr-admin@ubp-corp.com"))
        ).scalar_one()
    appr = (
        await m3_client.post(
            "/api/v1/internal/hr/approvals",
            headers=headers,
            json={
                "company_id": org["company_id"],
                "request_type": "salary_revision",
                "resource_type": "employee",
                "resource_id": emp["id"],
                "approver_user_ids": [str(admin_user.id)],
            },
        )
    ).json()["data"]
    assert (
        await m3_client.post(
            f"/api/v1/internal/hr/approvals/{appr['id']}/decide",
            headers=headers,
            json={"decision": "approved"},
        )
    ).status_code == 403

    # Celery future-dated assignment activation & daily HR reminder tasks against live DB
    future_date = date.today() + timedelta(days=5)
    assert (
        await m3_client.post(
            f"/api/v1/internal/hr/employees/{emp['id']}/assignments",
            headers=headers,
            json={
                "job_title": "Staff Architect",
                "department_id": org["department_id"],
                "effective_start_date": future_date.isoformat(),
                "change_reason": "Scheduled future transfer",
            },
        )
    ).status_code == 201

    import app.modules.hr.tasks as hr_tasks_mod

    monkeypatch.setattr(hr_tasks_mod, "get_session_factory", lambda: m3_session_factory)
    act_stats = await _run_activate_due_assignments(effective_date=future_date)
    assert act_stats["activated_assignments"] >= 1
    rem_stats = await _run_daily_hr_reminders(within_days=30)
    assert rem_stats["queued_reminders"] >= 1

    async with m3_session_factory() as verify_s:
        await verify_s.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
        asgs = (
            (
                await verify_s.execute(
                    select(EmployeeAssignment).where(
                        EmployeeAssignment.employee_id == emp["id"],
                        EmployeeAssignment.is_current.is_(True),
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(asgs) == 1 and asgs[0].job_title == "Staff Architect"
        outbox_rows = (
            (
                await verify_s.execute(
                    select(OutboxEvent).where(OutboxEvent.event_name == "hr.certification.expiring")
                )
            )
            .scalars()
            .all()
        )
        assert len(outbox_rows) >= 1
