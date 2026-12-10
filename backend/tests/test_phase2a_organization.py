"""Phase 2A live PostgreSQL integration tests for Internal ERP Organization Management."""

import os
from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings, get_settings
from app.infrastructure.database import get_db_session
from app.main import create_app
from app.modules.audit.models import AuditLog
from app.modules.identity.seeder import ensure_bootstrap_super_admin

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL", "")
TEST_JWT_SECRET = "phase2a-org-integration-test-secret-minimum-32-bytes"

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="Set TEST_DATABASE_URL pointing to PostgreSQL (ubp_app role) to run.",
)


@pytest.fixture
async def org_session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    try:
        yield factory
    finally:
        await engine.dispose()


@pytest.fixture
async def org_client(
    org_session_factory: async_sessionmaker[AsyncSession],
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
        async with org_session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_settings] = lambda: settings

    async with org_session_factory() as seed_session:
        await ensure_bootstrap_super_admin(
            seed_session,
            email="org-admin@ubp-corp.com",
            password="OrgAdminPassword123!",
            full_name="Organization Admin",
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


async def test_organization_authorization_and_crud_lifecycle(
    org_client: AsyncClient,
    org_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    # 1. Unauthenticated request -> 401
    assert (await org_client.get("/api/v1/internal/organization/companies")).status_code == 401

    admin_token, admin_user_id = await _login(
        org_client, "org-admin@ubp-corp.com", "OrgAdminPassword123!"
    )
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    # 2. Internal user without organization permissions -> 403
    low = await org_client.post(
        "/api/v1/internal/users",
        headers=admin_headers,
        json={
            "email": "org-noperms@ubp-corp.com",
            "full_name": "No Org Perms",
            "password": "NoPermsPassword123!",
            "account_type": "internal",
        },
    )
    assert low.status_code == 201
    low_token, _ = await _login(org_client, "org-noperms@ubp-corp.com", "NoPermsPassword123!")
    assert (
        await org_client.get(
            "/api/v1/internal/organization/companies",
            headers={"Authorization": f"Bearer {low_token}"},
        )
    ).status_code == 403

    # 3. Create two companies + duplicate code & registration_number checks
    c1_resp = await org_client.post(
        "/api/v1/internal/organization/companies",
        headers=admin_headers,
        json={
            "code": "UBP-US",
            "name": "UBP Americas",
            "legal_name": "UBP Americas Inc.",
            "registration_number": "REG-US-1001",
            "tax_metadata": {"ein": "12-3456789"},
            "email": "hq@ubp-us.com",
            "country": "USA",
            "timezone": "America/New_York",
            "currency": "usd",
        },
    )
    assert c1_resp.status_code == 201, c1_resp.text
    c1 = c1_resp.json()["data"]
    assert c1["currency"] == "USD"
    assert c1["version"] == 1

    # Duplicate code -> 409
    dup_code = await org_client.post(
        "/api/v1/internal/organization/companies",
        headers=admin_headers,
        json={"code": "ubp-us", "name": "Dup", "legal_name": "Dup LLC"},
    )
    assert dup_code.status_code == 409

    # Duplicate registration_number -> 409
    dup_reg = await org_client.post(
        "/api/v1/internal/organization/companies",
        headers=admin_headers,
        json={
            "code": "UBP-DUP",
            "name": "Dup Reg",
            "legal_name": "Dup Reg LLC",
            "registration_number": "REG-US-1001",
        },
    )
    assert dup_reg.status_code == 409

    c2_resp = await org_client.post(
        "/api/v1/internal/organization/companies",
        headers=admin_headers,
        json={"code": "UBP-IN", "name": "UBP India", "legal_name": "UBP India Pvt Ltd"},
    )
    assert c2_resp.status_code == 201
    c2 = c2_resp.json()["data"]

    # 4. Update company + optimistic concurrency conflict check
    upd = await org_client.patch(
        f"/api/v1/internal/organization/companies/{c1['id']}",
        headers=admin_headers,
        json={"city": "Austin", "expected_version": 1},
    )
    assert upd.status_code == 200
    assert upd.json()["data"]["city"] == "Austin"
    assert upd.json()["data"]["version"] == 2

    stale_upd = await org_client.patch(
        f"/api/v1/internal/organization/companies/{c1['id']}",
        headers=admin_headers,
        json={"city": "Denver", "expected_version": 1},
    )
    assert stale_upd.status_code == 409

    # 5. Pagination, filtering, and sorting on companies
    listed = await org_client.get(
        "/api/v1/internal/organization/companies",
        headers=admin_headers,
        params={"page": 1, "page_size": 1, "sort": "code", "q": "UBP"},
    )
    assert listed.status_code == 200
    assert listed.json()["pagination"]["total_items"] >= 2
    assert len(listed.json()["data"]) == 1

    bad_sort = await org_client.get(
        "/api/v1/internal/organization/companies",
        headers=admin_headers,
        params={"sort": "nonexistent_col"},
    )
    assert bad_sort.status_code == 400

    # 6. Departments: Phase 2B integration — manager must hold active employee record in company
    unemployed_head = await org_client.post(
        f"/api/v1/internal/organization/companies/{c1['id']}/departments",
        headers=admin_headers,
        json={"code": "NOEMP", "name": "No Emp Head", "head_user_id": admin_user_id},
    )
    assert unemployed_head.status_code == 400
    assert unemployed_head.json()["error"]["code"] == "INVALID_MANAGER"

    # Create active employee record for admin_user_id in Company 1
    admin_emp_resp = await org_client.post(
        "/api/v1/internal/hr/employees",
        headers=admin_headers,
        json={
            "company_id": c1["id"],
            "employee_number": "EMP-ORG-001",
            "user_id": admin_user_id,
            "first_name": "Org",
            "last_name": "Admin",
            "employment_status": "active",
        },
    )
    assert admin_emp_resp.status_code == 201, admin_emp_resp.text
    admin_emp_id = admin_emp_resp.json()["data"]["id"]

    eng = (
        await org_client.post(
            f"/api/v1/internal/organization/companies/{c1['id']}/departments",
            headers=admin_headers,
            json={"code": "ENG", "name": "Engineering", "head_user_id": admin_user_id},
        )
    ).json()["data"]

    # Same code in Company 2 is allowed
    eng_c2 = await org_client.post(
        f"/api/v1/internal/organization/companies/{c2['id']}/departments",
        headers=admin_headers,
        json={"code": "ENG", "name": "India Engineering"},
    )
    assert eng_c2.status_code == 201
    eng_c2_id = eng_c2.json()["data"]["id"]

    # Duplicate code in Company 1 -> 409
    assert (
        await org_client.post(
            f"/api/v1/internal/organization/companies/{c1['id']}/departments",
            headers=admin_headers,
            json={"code": "ENG", "name": "Dup Eng"},
        )
    ).status_code == 409

    # Cross-company parent department -> 400
    cross_dept = await org_client.post(
        f"/api/v1/internal/organization/companies/{c1['id']}/departments",
        headers=admin_headers,
        json={"code": "CROSS", "name": "Cross", "parent_department_id": eng_c2_id},
    )
    assert cross_dept.status_code == 400
    assert cross_dept.json()["error"]["code"] == "CROSS_COMPANY_RELATIONSHIP"

    # Multi-level hierarchy: ENG -> PLATFORM -> INFRA
    plat = (
        await org_client.post(
            f"/api/v1/internal/organization/companies/{c1['id']}/departments",
            headers=admin_headers,
            json={"code": "PLAT", "name": "Platform", "parent_department_id": eng["id"]},
        )
    ).json()["data"]
    infra = (
        await org_client.post(
            f"/api/v1/internal/organization/companies/{c1['id']}/departments",
            headers=admin_headers,
            json={"code": "INFRA", "name": "Infrastructure", "parent_department_id": plat["id"]},
        )
    ).json()["data"]

    # Self-parent cycle -> 400
    self_cycle = await org_client.patch(
        f"/api/v1/internal/organization/departments/{eng['id']}",
        headers=admin_headers,
        json={"parent_department_id": eng["id"]},
    )
    assert self_cycle.status_code == 400
    assert self_cycle.json()["error"]["code"] == "CIRCULAR_DEPARTMENT_HIERARCHY"

    # Multi-hop cycle (ENG -> INFRA while INFRA -> PLAT -> ENG) -> 400
    multi_cycle = await org_client.patch(
        f"/api/v1/internal/organization/departments/{eng['id']}",
        headers=admin_headers,
        json={"parent_department_id": infra["id"]},
    )
    assert multi_cycle.status_code == 400
    assert multi_cycle.json()["error"]["code"] == "CIRCULAR_DEPARTMENT_HIERARCHY"

    # Invalid manager UUID -> 400
    bad_mgr = await org_client.post(
        f"/api/v1/internal/organization/companies/{c1['id']}/departments",
        headers=admin_headers,
        json={"code": "BADMGR", "name": "Bad Mgr", "head_user_id": str(uuid4())},
    )
    assert bad_mgr.status_code == 400

    # 7. Teams & Designations + cross-company rejection
    team_api = (
        await org_client.post(
            f"/api/v1/internal/organization/companies/{c1['id']}/teams",
            headers=admin_headers,
            json={
                "code": "CORE-API",
                "name": "Core API Team",
                "department_id": plat["id"],
                "manager_user_id": admin_user_id,
            },
        )
    ).json()["data"]

    team_unassigned = (
        await org_client.post(
            f"/api/v1/internal/organization/companies/{c1['id']}/teams",
            headers=admin_headers,
            json={"code": "TASKFORCE", "name": "Special Taskforce"},
        )
    ).json()["data"]

    # Team referencing Company 2's department -> 400
    cross_team = await org_client.post(
        f"/api/v1/internal/organization/companies/{c1['id']}/teams",
        headers=admin_headers,
        json={"code": "BAD-TEAM", "name": "Bad Team", "department_id": eng_c2_id},
    )
    assert cross_team.status_code == 400

    desig = (
        await org_client.post(
            f"/api/v1/internal/organization/companies/{c1['id']}/designations",
            headers=admin_headers,
            json={
                "code": "PRINC-ENG",
                "name": "Principal Engineer",
                "level": 8,
                "rank_metadata": {"band": "L8", "track": "IC"},
            },
        )
    ).json()["data"]

    # 8. Organization structure hierarchy
    struct_resp = await org_client.get(
        f"/api/v1/internal/organization/companies/{c1['id']}/structure",
        headers=admin_headers,
    )
    assert struct_resp.status_code == 200
    structure = struct_resp.json()["data"]
    assert structure["designations_count"] == 1
    assert len(structure["unassigned_teams"]) == 1
    assert structure["departments"][0]["code"] == "ENG"
    assert structure["departments"][0]["head"]["user_id"] == admin_user_id
    plat_node = structure["departments"][0]["children"][0]
    assert plat_node["code"] == "PLAT"
    assert plat_node["teams"][0]["code"] == "CORE-API"
    assert plat_node["children"][0]["code"] == "INFRA"

    # 9. Archive dependency protection & archived record immutability
    # Cannot archive PLAT while INFRA (child) and CORE-API (team) are active
    assert (
        await org_client.post(
            f"/api/v1/internal/organization/departments/{plat['id']}/archive",
            headers=admin_headers,
        )
    ).status_code == 409

    # Cannot archive Company 1 while active departments/teams/designations exist
    assert (
        await org_client.post(
            f"/api/v1/internal/organization/companies/{c1['id']}/archive",
            headers=admin_headers,
        )
    ).status_code == 409

    # Terminate Company 1's active employee (preserving admin user login) before archiving Company 1
    term_emp = await org_client.post(
        f"/api/v1/internal/hr/employees/{admin_emp_id}/terminate",
        headers=admin_headers,
        json={"reason": "Entity wind-down", "revoke_user_access": False},
    )
    assert term_emp.status_code == 200

    # Archive leaf-up: INFRA, CORE-API, TASKFORCE, PLAT, ENG, PRINC-ENG, then Company 1
    for path in (
        f"/departments/{infra['id']}/archive",
        f"/teams/{team_api['id']}/archive",
        f"/teams/{team_unassigned['id']}/archive",
        f"/departments/{plat['id']}/archive",
        f"/departments/{eng['id']}/archive",
        f"/designations/{desig['id']}/archive",
        f"/companies/{c1['id']}/archive",
    ):
        arch = await org_client.post(f"/api/v1/internal/organization{path}", headers=admin_headers)
        assert arch.status_code == 200, arch.text
        assert arch.json()["data"]["status"] == "archived"

    # Cannot create new department under archived company -> 409
    assert (
        await org_client.post(
            f"/api/v1/internal/organization/companies/{c1['id']}/departments",
            headers=admin_headers,
            json={"code": "LATE", "name": "Late Dept"},
        )
    ).status_code == 409

    # Cannot update archived company -> 409
    assert (
        await org_client.patch(
            f"/api/v1/internal/organization/companies/{c1['id']}",
            headers=admin_headers,
            json={"name": "Cannot Modify"},
        )
    ).status_code == 409

    # 10. Audit log verification directly in PostgreSQL
    async with org_session_factory() as verify_session:
        actions = set(
            (
                await verify_session.execute(
                    select(AuditLog.action).where(AuditLog.action.like("organization.%"))
                )
            )
            .scalars()
            .all()
        )
        assert {
            "organization.company.created",
            "organization.company.updated",
            "organization.company.archived",
            "organization.department.created",
            "organization.department.archived",
            "organization.team.created",
            "organization.team.archived",
            "organization.designation.created",
            "organization.designation.archived",
        } <= actions
