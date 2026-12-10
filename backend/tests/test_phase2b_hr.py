"""Phase 2B live PostgreSQL integration tests for Internal ERP HR & Employee Management."""

import os
from collections.abc import AsyncIterator
from datetime import date, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings, get_settings
from app.infrastructure.database import get_db_session
from app.main import create_app
from app.modules.audit.models import AuditLog
from app.modules.identity.models import User
from app.modules.identity.seeder import ensure_bootstrap_super_admin

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL", "")
TEST_JWT_SECRET = "phase2b-hr-integration-test-secret-minimum-32-bytes"

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="Set TEST_DATABASE_URL pointing to PostgreSQL (ubp_app role) to run.",
)


@pytest.fixture
async def hr_session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    try:
        yield factory
    finally:
        await engine.dispose()


@pytest.fixture
async def hr_client(
    hr_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncClient]:
    settings = Settings(
        app_env="test",
        jwt_secret_key=TEST_JWT_SECRET,
        database_url=TEST_DATABASE_URL,
        log_format="console",
        auth_rate_limit_enabled=False,
    )
    app = create_app(settings)

    async def _override_db() -> AsyncIterator[AsyncSession]:
        async with hr_session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_settings] = lambda: settings

    async with hr_session_factory() as seed_session:
        await ensure_bootstrap_super_admin(
            seed_session,
            email="hr-admin@ubp-corp.com",
            password="HrAdminPassword123!",
            full_name="HR Super Admin",
        )
        await seed_session.commit()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


async def _login(client: AsyncClient, email: str, password: str) -> tuple[str, str]:
    resp = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    return str(data["access_token"]), str(data["user"]["id"])


async def test_hr_employees_assignments_reporting_documents_contacts_and_termination(
    hr_client: AsyncClient,
    hr_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    # 1. Unauthenticated -> 401
    assert (await hr_client.get("/api/v1/internal/hr/employees")).status_code == 401

    admin_token, _ = await _login(hr_client, "hr-admin@ubp-corp.com", "HrAdminPassword123!")
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    # 2. Setup two companies + org entities
    c1 = (
        await hr_client.post(
            "/api/v1/internal/organization/companies",
            headers=admin_headers,
            json={"code": "HR-CO1", "name": "HR Company One", "legal_name": "HR Co 1 LLC"},
        )
    ).json()["data"]
    c2 = (
        await hr_client.post(
            "/api/v1/internal/organization/companies",
            headers=admin_headers,
            json={"code": "HR-CO2", "name": "HR Company Two", "legal_name": "HR Co 2 LLC"},
        )
    ).json()["data"]

    dept1 = (
        await hr_client.post(
            f"/api/v1/internal/organization/companies/{c1['id']}/departments",
            headers=admin_headers,
            json={"code": "ENG1", "name": "Engineering"},
        )
    ).json()["data"]
    dept2 = (
        await hr_client.post(
            f"/api/v1/internal/organization/companies/{c2['id']}/departments",
            headers=admin_headers,
            json={"code": "ENG2", "name": "Other Co Engineering"},
        )
    ).json()["data"]
    team1 = (
        await hr_client.post(
            f"/api/v1/internal/organization/companies/{c1['id']}/teams",
            headers=admin_headers,
            json={"code": "CORE", "name": "Core Team", "department_id": dept1["id"]},
        )
    ).json()["data"]
    desig1 = (
        await hr_client.post(
            f"/api/v1/internal/organization/companies/{c1['id']}/designations",
            headers=admin_headers,
            json={"code": "SWE", "name": "Software Engineer", "level": 4},
        )
    ).json()["data"]

    # 3. Create restricted role with ONLY hr:employees:read (NO documents or emergency contacts)
    viewer_role = (
        await hr_client.post(
            "/api/v1/internal/roles",
            headers=admin_headers,
            json={
                "code": "hr_basic_viewer",
                "name": "HR Basic Viewer",
                "scope": "internal",
                "permission_codes": ["hr:employees:read"],
            },
        )
    ).json()["data"]
    viewer_user = (
        await hr_client.post(
            "/api/v1/internal/users",
            headers=admin_headers,
            json={
                "email": "hr-viewer@ubp-corp.com",
                "full_name": "HR Viewer",
                "password": "ViewerPassword123!",
                "account_type": "internal",
                "role_ids": [viewer_role["id"]],
            },
        )
    ).json()["data"]
    viewer_token, _ = await _login(hr_client, "hr-viewer@ubp-corp.com", "ViewerPassword123!")
    viewer_headers = {"Authorization": f"Bearer {viewer_token}"}

    # 4. Create employees: without login account, with login account, duplicate number check
    emp_mgr = (
        await hr_client.post(
            "/api/v1/internal/hr/employees",
            headers=admin_headers,
            json={
                "company_id": c1["id"],
                "employee_number": "EMP-001",
                "first_name": "Maya",
                "last_name": "Lead",
                "work_email": "maya@hr-co1.com",
                "employment_status": "active",
                "joining_date": date.today().isoformat(),
            },
        )
    ).json()["data"]

    # Duplicate employee_number in same company -> 409
    assert (
        await hr_client.post(
            "/api/v1/internal/hr/employees",
            headers=admin_headers,
            json={
                "company_id": c1["id"],
                "employee_number": "emp-001",
                "first_name": "Dup",
                "last_name": "Person",
            },
        )
    ).status_code == 409

    # Same employee_number in Company 2 is allowed
    emp_other_co = (
        await hr_client.post(
            "/api/v1/internal/hr/employees",
            headers=admin_headers,
            json={
                "company_id": c2["id"],
                "employee_number": "EMP-001",
                "first_name": "Other",
                "last_name": "Co",
                "employment_status": "active",
            },
        )
    ).json()["data"]

    # Create employee linked to viewer_user (draft -> active -> optimistic concurrency)
    emp_a = (
        await hr_client.post(
            "/api/v1/internal/hr/employees",
            headers=admin_headers,
            json={
                "company_id": c1["id"],
                "employee_number": "EMP-002",
                "user_id": viewer_user["id"],
                "first_name": "Alex",
                "last_name": "Builder",
                "work_email": "alex@hr-co1.com",
                "employment_status": "draft",
            },
        )
    ).json()["data"]

    # Basic viewer can read employee profile, but gets 403 on documents & emergency contacts!
    assert (
        await hr_client.get(f"/api/v1/internal/hr/employees/{emp_a['id']}", headers=viewer_headers)
    ).status_code == 200
    assert (
        await hr_client.get(
            f"/api/v1/internal/hr/employees/{emp_a['id']}/documents", headers=viewer_headers
        )
    ).status_code == 403
    assert (
        await hr_client.get(
            f"/api/v1/internal/hr/employees/{emp_a['id']}/emergency-contacts",
            headers=viewer_headers,
        )
    ).status_code == 403

    # Lifecycle: draft -> active, stale optimistic lock -> 409
    act = await hr_client.post(
        f"/api/v1/internal/hr/employees/{emp_a['id']}/activate",
        headers=admin_headers,
        json={"reason": "Onboarding complete"},
    )
    assert act.status_code == 200
    assert act.json()["data"]["employment_status"] == "active"

    stale = await hr_client.patch(
        f"/api/v1/internal/hr/employees/{emp_a['id']}",
        headers=admin_headers,
        json={"work_phone": "+15551234567", "expected_version": 1},
    )
    assert stale.status_code == 409

    # 5. Effective-dated assignments (cross-company rejected, current + future preserved)
    today = date.today()
    cross_assign = await hr_client.post(
        f"/api/v1/internal/hr/employees/{emp_a['id']}/assignments",
        headers=admin_headers,
        json={
            "job_title": "Engineer",
            "department_id": dept2["id"],
            "effective_start_date": today.isoformat(),
            "change_reason": "Cross company attempt",
        },
    )
    assert cross_assign.status_code == 400
    assert cross_assign.json()["error"]["code"] == "CROSS_COMPANY_RELATIONSHIP"

    a1 = await hr_client.post(
        f"/api/v1/internal/hr/employees/{emp_a['id']}/assignments",
        headers=admin_headers,
        json={
            "job_title": "Backend Engineer",
            "department_id": dept1["id"],
            "team_id": team1["id"],
            "designation_id": desig1["id"],
            "reporting_manager_id": emp_mgr["id"],
            "effective_start_date": (today - timedelta(days=30)).isoformat(),
            "change_reason": "Initial assignment",
        },
    )
    assert a1.status_code == 201, a1.text
    assert a1.json()["data"]["is_current"] is True

    # Future-dated promotion keeps current assignment active
    a_future = await hr_client.post(
        f"/api/v1/internal/hr/employees/{emp_a['id']}/assignments",
        headers=admin_headers,
        json={
            "job_title": "Senior Backend Engineer",
            "department_id": dept1["id"],
            "effective_start_date": (today + timedelta(days=30)).isoformat(),
            "change_reason": "Scheduled Q2 promotion",
        },
    )
    assert a_future.status_code == 201
    assert a_future.json()["data"]["is_current"] is False

    # Department cannot be archived while current employee assignment references it
    assert (
        await hr_client.post(
            f"/api/v1/internal/organization/departments/{dept1['id']}/archive",
            headers=admin_headers,
        )
    ).status_code == 409

    # 6. Reporting relationships: self-reporting, cross-company, multi-hop cycle prevention
    assert (
        await hr_client.put(
            f"/api/v1/internal/hr/employees/{emp_a['id']}/reporting",
            headers=admin_headers,
            json={"manager_id": emp_a["id"], "reason": "Self report"},
        )
    ).status_code == 400

    assert (
        await hr_client.put(
            f"/api/v1/internal/hr/employees/{emp_a['id']}/reporting",
            headers=admin_headers,
            json={"manager_id": emp_other_co["id"], "reason": "Cross company manager"},
        )
    ).status_code == 400

    # Create 3rd employee emp_c reporting to emp_a (emp_c -> emp_a -> emp_mgr),
    # then attempt emp_mgr -> emp_c (cycle!) -> 400
    emp_c = (
        await hr_client.post(
            "/api/v1/internal/hr/employees",
            headers=admin_headers,
            json={
                "company_id": c1["id"],
                "employee_number": "EMP-003",
                "first_name": "Sam",
                "last_name": "Junior",
                "employment_status": "active",
            },
        )
    ).json()["data"]
    assert (
        await hr_client.put(
            f"/api/v1/internal/hr/employees/{emp_c['id']}/reporting",
            headers=admin_headers,
            json={"manager_id": emp_a["id"], "reason": "Team lead assignment"},
        )
    ).status_code == 200

    cycle = await hr_client.put(
        f"/api/v1/internal/hr/employees/{emp_mgr['id']}/reporting",
        headers=admin_headers,
        json={"manager_id": emp_c["id"], "reason": "Cycle attempt"},
    )
    assert cycle.status_code == 400
    assert cycle.json()["error"]["code"] == "CIRCULAR_REPORTING_HIERARCHY"

    # 7. Documents (traversal-safe S3 key, soft delete) & Emergency contacts
    doc = await hr_client.post(
        f"/api/v1/internal/hr/employees/{emp_a['id']}/documents",
        headers=admin_headers,
        json={
            "document_type": "employment_contract",
            "document_name": "Signed Offer Letter",
            "filename": "../../offer.pdf",
            "mime_type": "application/pdf",
            "file_size_bytes": 204800,
        },
    )
    assert doc.status_code == 201
    doc_data = doc.json()["data"]
    assert ".." not in doc_data["storage_key"]
    assert doc_data["storage_key"].startswith(f"erp/{c1['id']}/hr_documents/{emp_a['id']}/")

    assert (
        await hr_client.delete(
            f"/api/v1/internal/hr/employees/{emp_a['id']}/documents/{doc_data['id']}",
            headers=admin_headers,
        )
    ).status_code == 204

    contact = await hr_client.post(
        f"/api/v1/internal/hr/employees/{emp_a['id']}/emergency-contacts",
        headers=admin_headers,
        json={
            "contact_name": "Jamie Builder",
            "relationship": "Spouse",
            "phone": "+15559876543",
            "email": "jamie@example.com",
            "is_primary": True,
        },
    )
    assert contact.status_code == 201
    contact_id = contact.json()["data"]["id"]
    assert (
        await hr_client.patch(
            f"/api/v1/internal/hr/employees/{emp_a['id']}/emergency-contacts/{contact_id}",
            headers=admin_headers,
            json={"phone": "+15550001111"},
        )
    ).status_code == 200

    # 8. Termination preserves history, does NOT delete user, and immediately revokes user session!
    term = await hr_client.post(
        f"/api/v1/internal/hr/employees/{emp_a['id']}/terminate",
        headers=admin_headers,
        json={"reason": "Voluntary resignation", "revoke_user_access": True},
    )
    assert term.status_code == 200
    assert term.json()["data"]["employment_status"] == "terminated"

    # Linked user's existing access token MUST now be rejected immediately (401)!
    assert (await hr_client.get("/api/v1/auth/me", headers=viewer_headers)).status_code == 401

    # Cannot transition terminated employee back to active -> 409
    assert (
        await hr_client.post(
            f"/api/v1/internal/hr/employees/{emp_a['id']}/activate", headers=admin_headers
        )
    ).status_code == 409

    # History is preserved
    hist = await hr_client.get(
        f"/api/v1/internal/hr/employees/{emp_a['id']}/history", headers=admin_headers
    )
    assert hist.status_code == 200
    assert hist.json()["pagination"]["total_items"] >= 4

    # Verify user row still exists (never deleted) & audit events exist without PII phone numbers
    async with hr_session_factory() as verify_session:
        user_row = await verify_session.get(User, viewer_user["id"])
        assert user_row is not None
        assert user_row.is_active is False

        audit_rows = (
            (await verify_session.execute(select(AuditLog).where(AuditLog.action.like("hr.%"))))
            .scalars()
            .all()
        )
        actions = {r.action for r in audit_rows}
        assert {
            "hr.employee.created",
            "hr.employee.active",
            "hr.employee.terminated",
            "hr.employee.user_access_revoked",
            "hr.assignment.created",
            "hr.document.uploaded",
            "hr.document.deleted",
            "hr.emergency_contact.created",
            "hr.emergency_contact.updated",
        } <= actions
        for row in audit_rows:
            assert "+15559876543" not in str(row.metadata_json)
            assert "jamie@example.com" not in str(row.metadata_json)
