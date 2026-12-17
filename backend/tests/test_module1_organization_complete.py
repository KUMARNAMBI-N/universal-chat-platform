"""Module 1 — Complete Organization Management live PostgreSQL integration tests."""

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
TEST_JWT_SECRET = "module1-org-complete-integration-test-secret-32-bytes"

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="Set TEST_DATABASE_URL pointing to PostgreSQL (ubp_app role) to run.",
)


@pytest.fixture
async def m1_session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    try:
        yield factory
    finally:
        await engine.dispose()


@pytest.fixture
async def m1_client(
    m1_session_factory: async_sessionmaker[AsyncSession],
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
        async with m1_session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_settings] = lambda: settings

    async with m1_session_factory() as seed_session:
        await ensure_bootstrap_super_admin(
            seed_session,
            email="m1-org-admin@ubp-corp.com",
            password="M1OrgAdminPassword123!",
            full_name="Module 1 Org Admin",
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


async def test_company_hierarchy_lifecycle_restore_and_history(
    m1_client: AsyncClient,
    m1_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    token, _ = await _login(m1_client, "m1-org-admin@ubp-corp.com", "M1OrgAdminPassword123!")
    headers = {"Authorization": f"Bearer {token}"}
    suffix = uuid4().hex[:6].upper()

    # Create parent company with structured billing, business info, fiscal year, calendar
    parent_resp = await m1_client.post(
        "/api/v1/internal/organization/companies",
        headers=headers,
        json={
            "code": f"HOLD-{suffix}",
            "name": f"Holdings {suffix}",
            "display_name": f"Holdings Group {suffix}",
            "legal_name": f"Holdings Group Inc {suffix}",
            "country": "US",
            "billing_address": {"line1": "100 Main St", "city": "Austin", "country": "US"},
            "business_info": {"industry": "Enterprise SaaS", "founded_year": 2020},
            "fiscal_year_config": {"start_month": 4, "start_day": 1, "label_format": "FY{year}"},
            "business_calendar_config": {
                "working_days": ["mon", "tue", "wed", "thu", "fri"],
                "business_hours": {"start_time": "09:00", "end_time": "17:30", "break_minutes": 45},
                "holiday_calendar_ref": "US-FED-2026",
            },
        },
    )
    assert parent_resp.status_code == 201, parent_resp.text
    parent = parent_resp.json()["data"]
    parent_id = parent["id"]
    assert parent["display_name"] == f"Holdings Group {suffix}"
    assert parent["fiscal_year_config"]["start_month"] == 4

    # Create subsidiary
    sub_resp = await m1_client.post(
        "/api/v1/internal/organization/companies",
        headers=headers,
        json={
            "code": f"SUB-{suffix}",
            "name": f"Subsidiary {suffix}",
            "legal_name": f"Subsidiary LLC {suffix}",
            "parent_company_id": parent_id,
        },
    )
    assert sub_resp.status_code == 201, sub_resp.text
    sub_id = sub_resp.json()["data"]["id"]

    # Company hierarchy includes parent -> subsidiary
    hier_resp = await m1_client.get(
        "/api/v1/internal/organization/companies/hierarchy", headers=headers
    )
    assert hier_resp.status_code == 200
    roots = hier_resp.json()["data"]
    parent_node = next(n for n in roots if n["id"] == parent_id)
    assert [s["id"] for s in parent_node["subsidiaries"]] == [sub_id]

    # Prevent circular company hierarchy (parent -> subsidiary -> parent)
    cycle_resp = await m1_client.patch(
        f"/api/v1/internal/organization/companies/{parent_id}",
        headers=headers,
        json={"parent_company_id": sub_id},
    )
    assert cycle_resp.status_code == 400
    assert cycle_resp.json()["error"]["code"] == "CIRCULAR_COMPANY_HIERARCHY"

    # Full lifecycle transitions: suspend -> activate -> deactivate -> activate
    assert (
        await m1_client.post(
            f"/api/v1/internal/organization/companies/{parent_id}/suspend",
            headers=headers,
            json={"reason": "Compliance review"},
        )
    ).json()["data"]["status"] == "suspended"

    assert (
        await m1_client.post(
            f"/api/v1/internal/organization/companies/{parent_id}/activate",
            headers=headers,
            json={"reason": "Cleared"},
        )
    ).json()["data"]["status"] == "active"

    assert (
        await m1_client.post(
            f"/api/v1/internal/organization/companies/{parent_id}/deactivate",
            headers=headers,
            json={"reason": "Temporary pause"},
        )
    ).json()["data"]["status"] == "deactivated"

    assert (
        await m1_client.post(
            f"/api/v1/internal/organization/companies/{parent_id}/activate",
            headers=headers,
        )
    ).json()["data"]["status"] == "active"

    # Archiving parent blocked while subsidiary is active
    blocked = await m1_client.post(
        f"/api/v1/internal/organization/companies/{parent_id}/archive", headers=headers
    )
    assert blocked.status_code == 409

    # Archive subsidiary then archive parent, then restore parent
    assert (
        await m1_client.post(
            f"/api/v1/internal/organization/companies/{sub_id}/archive", headers=headers
        )
    ).status_code == 200
    assert (
        await m1_client.post(
            f"/api/v1/internal/organization/companies/{parent_id}/archive", headers=headers
        )
    ).status_code == 200

    restored = await m1_client.post(
        f"/api/v1/internal/organization/companies/{parent_id}/restore",
        headers=headers,
        json={"reason": "Reactivating holding entity"},
    )
    assert restored.status_code == 200
    assert restored.json()["data"]["status"] == "active"
    assert restored.json()["data"]["archived_at"] is None

    # History contains created, suspended, activated, deactivated, archived, restored
    hist_resp = await m1_client.get(
        f"/api/v1/internal/organization/companies/{parent_id}/history", headers=headers
    )
    assert hist_resp.status_code == 200
    event_types = {h["event_type"] for h in hist_resp.json()["data"]}
    assert {"created", "suspended", "activated", "deactivated", "archived", "restored"}.issubset(
        event_types
    )

    # Audit log recorded company restore
    async with m1_session_factory() as check_session:
        audit_rows = (
            (
                await check_session.execute(
                    select(AuditLog).where(
                        AuditLog.resource_id == parent_id,
                        AuditLog.action == "organization.company.restored",
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(audit_rows) == 1


async def test_branches_departments_teams_memberships_designations_settings_and_structure(
    m1_client: AsyncClient,
) -> None:
    token, _ = await _login(m1_client, "m1-org-admin@ubp-corp.com", "M1OrgAdminPassword123!")
    headers = {"Authorization": f"Bearer {token}"}
    suffix = uuid4().hex[:6].upper()

    # Create two companies (Company A + Company B for cross-company negative checks)
    comp_a = (
        await m1_client.post(
            "/api/v1/internal/organization/companies",
            headers=headers,
            json={
                "code": f"M1A-{suffix}",
                "name": f"Alpha Corp {suffix}",
                "legal_name": f"Alpha Corp Ltd {suffix}",
            },
        )
    ).json()["data"]
    comp_a_id = comp_a["id"]

    comp_b = (
        await m1_client.post(
            "/api/v1/internal/organization/companies",
            headers=headers,
            json={
                "code": f"M1B-{suffix}",
                "name": f"Beta Corp {suffix}",
                "legal_name": f"Beta Corp Ltd {suffix}",
            },
        )
    ).json()["data"]
    comp_b_id = comp_b["id"]

    # 1. Branches: HQ + Child Regional Branch + HQ uniqueness + Cycle check + Lifecycle
    hq_resp = await m1_client.post(
        f"/api/v1/internal/organization/companies/{comp_a_id}/branches",
        headers=headers,
        json={
            "code": "HQ-NYC",
            "name": "New York HQ",
            "branch_type": "headquarters",
            "city": "New York",
            "country": "US",
            "is_headquarters": True,
        },
    )
    assert hq_resp.status_code == 201, hq_resp.text
    hq_id = hq_resp.json()["data"]["id"]

    # Second HQ rejected
    dup_hq = await m1_client.post(
        f"/api/v1/internal/organization/companies/{comp_a_id}/branches",
        headers=headers,
        json={"code": "HQ-2", "name": "Second HQ", "is_headquarters": True},
    )
    assert dup_hq.status_code == 409

    # Child branch under HQ
    west_resp = await m1_client.post(
        f"/api/v1/internal/organization/companies/{comp_a_id}/branches",
        headers=headers,
        json={
            "code": "REG-SF",
            "name": "San Francisco Regional",
            "branch_type": "regional",
            "parent_branch_id": hq_id,
            "city": "San Francisco",
        },
    )
    assert west_resp.status_code == 201
    west_id = west_resp.json()["data"]["id"]

    # Branch cycle check (HQ -> SF -> HQ)
    br_cycle = await m1_client.patch(
        f"/api/v1/internal/organization/branches/{hq_id}",
        headers=headers,
        json={"parent_branch_id": west_id},
    )
    assert br_cycle.status_code == 400
    assert br_cycle.json()["error"]["code"] == "CIRCULAR_BRANCH_HIERARCHY"

    # Branch suspend -> activate
    assert (
        await m1_client.post(
            f"/api/v1/internal/organization/branches/{west_id}/suspend", headers=headers
        )
    ).json()["data"]["status"] == "suspended"
    assert (
        await m1_client.post(
            f"/api/v1/internal/organization/branches/{west_id}/activate", headers=headers
        )
    ).json()["data"]["status"] == "active"

    # 2. Departments with branch, location, structured budget_metadata
    dept_resp = await m1_client.post(
        f"/api/v1/internal/organization/companies/{comp_a_id}/departments",
        headers=headers,
        json={
            "code": "ENG",
            "name": "Engineering",
            "branch_id": hq_id,
            "location": "Floor 12, Tower A",
            "budget_metadata": {
                "annual_budget": "1500000.00",
                "currency": "USD",
                "cost_center": "CC-ENG-01",
                "fiscal_year": "FY2026",
            },
        },
    )
    assert dept_resp.status_code == 201, dept_resp.text
    dept_id = dept_resp.json()["data"]["id"]
    assert dept_resp.json()["data"]["branch_id"] == hq_id
    assert dept_resp.json()["data"]["budget_metadata"]["cost_center"] == "CC-ENG-01"

    # Cross-company branch on department rejected
    cross_dept = await m1_client.post(
        f"/api/v1/internal/organization/companies/{comp_b_id}/departments",
        headers=headers,
        json={"code": "CROSS", "name": "Cross Dept", "branch_id": hq_id},
    )
    assert cross_dept.status_code == 400
    assert cross_dept.json()["error"]["code"] == "CROSS_COMPANY_RELATIONSHIP"

    # Department suspend -> activate
    assert (
        await m1_client.post(
            f"/api/v1/internal/organization/departments/{dept_id}/suspend", headers=headers
        )
    ).json()["data"]["status"] == "suspended"
    assert (
        await m1_client.post(
            f"/api/v1/internal/organization/departments/{dept_id}/activate", headers=headers
        )
    ).json()["data"]["status"] == "active"

    # 3. Designations with job_title, job_grade, hierarchy & cycle prevention
    vp_desig = (
        await m1_client.post(
            f"/api/v1/internal/organization/companies/{comp_a_id}/designations",
            headers=headers,
            json={
                "code": "VP-ENG",
                "name": "VP Engineering",
                "job_title": "Vice President of Engineering",
                "level": 10,
                "job_grade": "E5",
            },
        )
    ).json()["data"]
    vp_id = vp_desig["id"]

    prin_desig = (
        await m1_client.post(
            f"/api/v1/internal/organization/companies/{comp_a_id}/designations",
            headers=headers,
            json={
                "code": "PRIN-ENG",
                "name": "Principal Engineer",
                "job_title": "Principal Software Architect",
                "level": 8,
                "job_grade": "IC6",
                "parent_designation_id": vp_id,
            },
        )
    ).json()["data"]
    prin_id = prin_desig["id"]

    desig_cycle = await m1_client.patch(
        f"/api/v1/internal/organization/designations/{vp_id}",
        headers=headers,
        json={"parent_designation_id": prin_id},
    )
    assert desig_cycle.status_code == 400
    assert desig_cycle.json()["error"]["code"] == "CIRCULAR_DESIGNATION_HIERARCHY"

    desig_tree = (
        await m1_client.get(
            f"/api/v1/internal/organization/companies/{comp_a_id}/designations/hierarchy",
            headers=headers,
        )
    ).json()["data"]
    assert len(desig_tree) == 1
    assert desig_tree[0]["id"] == vp_id
    assert desig_tree[0]["children"][0]["id"] == prin_id

    # 4. Teams with parent hierarchy + HR-validated Team Memberships
    team_a = (
        await m1_client.post(
            f"/api/v1/internal/organization/companies/{comp_a_id}/teams",
            headers=headers,
            json={
                "code": "PLAT",
                "name": "Platform Core",
                "branch_id": hq_id,
                "department_id": dept_id,
            },
        )
    ).json()["data"]
    team_a_id = team_a["id"]

    team_sub = (
        await m1_client.post(
            f"/api/v1/internal/organization/companies/{comp_a_id}/teams",
            headers=headers,
            json={
                "code": "PLAT-DB",
                "name": "Database Reliability",
                "branch_id": hq_id,
                "department_id": dept_id,
                "parent_team_id": team_a_id,
            },
        )
    ).json()["data"]
    team_sub_id = team_sub["id"]

    # Team cycle prevention
    team_cycle = await m1_client.patch(
        f"/api/v1/internal/organization/teams/{team_a_id}",
        headers=headers,
        json={"parent_team_id": team_sub_id},
    )
    assert team_cycle.status_code == 400
    assert team_cycle.json()["error"]["code"] == "CIRCULAR_TEAM_HIERARCHY"

    # Create active HR employees in Company A and Company B
    emp_a_resp = await m1_client.post(
        "/api/v1/internal/hr/employees",
        headers=headers,
        json={
            "company_id": comp_a_id,
            "employee_number": f"EMP-A-{suffix}",
            "first_name": "Ada",
            "last_name": "Lovelace",
            "work_email": f"ada.{suffix.lower()}@ubp-corp.com",
            "employment_type": "full_time",
            "joining_date": "2026-01-10",
            "job_title": "Principal Software Architect",
            "department_id": dept_id,
            "designation_id": prin_id,
        },
    )
    assert emp_a_resp.status_code == 201, emp_a_resp.text
    emp_a_id = emp_a_resp.json()["data"]["id"]
    assert (
        await m1_client.post(
            f"/api/v1/internal/hr/employees/{emp_a_id}/activate",
            headers=headers,
            json={"reason": "Onboarded"},
        )
    ).status_code == 200
    assign_resp = await m1_client.post(
        f"/api/v1/internal/hr/employees/{emp_a_id}/assignments",
        headers=headers,
        json={
            "department_id": dept_id,
            "designation_id": prin_id,
            "job_title": "Principal Software Architect",
            "employment_type": "full_time",
            "employment_status": "active",
            "effective_start_date": "2026-01-10",
            "change_reason": "Initial placement",
        },
    )
    assert assign_resp.status_code == 201, assign_resp.text

    emp_b_resp = await m1_client.post(
        "/api/v1/internal/hr/employees",
        headers=headers,
        json={
            "company_id": comp_b_id,
            "employee_number": f"EMP-B-{suffix}",
            "first_name": "Grace",
            "last_name": "Hopper",
            "work_email": f"grace.{suffix.lower()}@ubp-corp.com",
            "employment_type": "full_time",
            "joining_date": "2026-01-10",
        },
    )
    assert emp_b_resp.status_code == 201
    emp_b_id = emp_b_resp.json()["data"]["id"]
    assert (
        await m1_client.post(
            f"/api/v1/internal/hr/employees/{emp_b_id}/activate",
            headers=headers,
            json={"reason": "Onboarded"},
        )
    ).status_code == 200

    # Add Ada to Team A and Sub-team (multi-team allowed by default)
    add1 = await m1_client.post(
        f"/api/v1/internal/organization/teams/{team_a_id}/members",
        headers=headers,
        json={"employee_id": emp_a_id, "member_role": "lead"},
    )
    assert add1.status_code == 201, add1.text
    assert add1.json()["data"]["member_role"] == "lead"

    # Duplicate active membership in same team rejected
    dup_add = await m1_client.post(
        f"/api/v1/internal/organization/teams/{team_a_id}/members",
        headers=headers,
        json={"employee_id": emp_a_id, "member_role": "member"},
    )
    assert dup_add.status_code == 409

    # Cross-company employee rejected
    cross_add = await m1_client.post(
        f"/api/v1/internal/organization/teams/{team_a_id}/members",
        headers=headers,
        json={"employee_id": emp_b_id, "member_role": "member"},
    )
    assert cross_add.status_code == 400
    assert cross_add.json()["error"]["code"] == "CROSS_COMPANY_RELATIONSHIP"

    # Multi-team membership works when allow_multi_team_membership=True
    add2 = await m1_client.post(
        f"/api/v1/internal/organization/teams/{team_sub_id}/members",
        headers=headers,
        json={"employee_id": emp_a_id, "member_role": "advisor"},
    )
    assert add2.status_code == 201

    # Remove from sub-team preserves historical record
    rem = await m1_client.delete(
        f"/api/v1/internal/organization/teams/{team_sub_id}/members/{emp_a_id}",
        headers=headers,
        params={"reason": "Rotated off sub-team"},
    )
    assert rem.status_code == 200
    assert rem.json()["data"]["is_active"] is False
    assert rem.json()["data"]["removal_reason"] == "Rotated off sub-team"

    hist_members = (
        await m1_client.get(
            f"/api/v1/internal/organization/teams/{team_sub_id}/members",
            headers=headers,
            params={"active_only": "false"},
        )
    ).json()["data"]
    assert len(hist_members) == 1
    assert hist_members[0]["is_active"] is False

    # 5. Versioned Organization Settings (strict validation + optimistic locking + policy)
    default_settings = (
        await m1_client.get(
            f"/api/v1/internal/organization/companies/{comp_a_id}/settings", headers=headers
        )
    ).json()["data"]
    assert default_settings["config_version"] == 0

    # Extra unknown key rejected (422)
    invalid_settings = await m1_client.put(
        f"/api/v1/internal/organization/companies/{comp_a_id}/settings",
        headers=headers,
        json={
            "change_reason": "Attempt invalid blob",
            "settings": {"timezone": "UTC", "currency": "USD", "rogue_key": True},
        },
    )
    assert invalid_settings.status_code == 422

    # First valid PUT -> config_version=1 (disables multi-team membership)
    put1 = await m1_client.put(
        f"/api/v1/internal/organization/companies/{comp_a_id}/settings",
        headers=headers,
        json={
            "change_reason": "Enforce single-team policy",
            "settings": {
                "timezone": "America/New_York",
                "currency": "USD",
                "operational_preferences": {
                    "allow_multi_team_membership": False,
                    "require_department_for_team": True,
                },
            },
        },
    )
    assert put1.status_code == 200, put1.text
    assert put1.json()["data"]["config_version"] == 1

    # Policy enforced: Ada (already in Team A) cannot be added to Sub-team now!
    policy_block = await m1_client.post(
        f"/api/v1/internal/organization/teams/{team_sub_id}/members",
        headers=headers,
        json={"employee_id": emp_a_id, "member_role": "member"},
    )
    assert policy_block.status_code == 409

    # Policy enforced: creating team without department is rejected!
    dept_req_block = await m1_client.post(
        f"/api/v1/internal/organization/companies/{comp_a_id}/teams",
        headers=headers,
        json={"code": "ORPHAN", "name": "Orphan Team"},
    )
    assert dept_req_block.status_code == 400
    assert dept_req_block.json()["error"]["code"] == "DEPARTMENT_REQUIRED"

    # Stale expected_config_version rejected (409)
    stale_put = await m1_client.put(
        f"/api/v1/internal/organization/companies/{comp_a_id}/settings",
        headers=headers,
        json={
            "change_reason": "Stale write",
            "expected_config_version": 99,
            "settings": {"timezone": "UTC", "currency": "EUR"},
        },
    )
    assert stale_put.status_code == 409

    # Valid version 2 update + history verification
    put2 = await m1_client.put(
        f"/api/v1/internal/organization/companies/{comp_a_id}/settings",
        headers=headers,
        json={
            "change_reason": "Re-enable multi-team",
            "expected_config_version": 1,
            "settings": {"timezone": "America/New_York", "currency": "USD"},
        },
    )
    assert put2.status_code == 200
    assert put2.json()["data"]["config_version"] == 2

    settings_hist = (
        await m1_client.get(
            f"/api/v1/internal/organization/companies/{comp_a_id}/settings/history", headers=headers
        )
    ).json()["data"]
    assert [h["config_version"] for h in settings_hist] == [2, 1]

    # Branch & department settings scopes
    br_put = await m1_client.put(
        f"/api/v1/internal/organization/branches/{hq_id}/settings",
        headers=headers,
        json={
            "change_reason": "HQ local timezone",
            "settings": {"timezone": "America/New_York", "currency": "USD"},
        },
    )
    assert br_put.status_code == 200
    assert br_put.json()["data"]["scope_type"] == "branch"

    # 6. Organization Structure Engine + Branch Structure + Dept Subtree + Structure Search
    full_struct = (
        await m1_client.get(
            f"/api/v1/internal/organization/companies/{comp_a_id}/structure", headers=headers
        )
    ).json()["data"]
    assert len(full_struct["branches"]) == 1
    assert full_struct["branches"][0]["id"] == hq_id
    assert full_struct["branches"][0]["children"][0]["id"] == west_id
    assert full_struct["designations_count"] == 2

    eng_node = full_struct["departments"][0]
    assert eng_node["id"] == dept_id
    assert any(e["employee_id"] == emp_a_id for e in eng_node["employees"])
    assert eng_node["teams"][0]["id"] == team_a_id
    assert any(m["employee_id"] == emp_a_id for m in eng_node["teams"][0]["members"])
    assert eng_node["teams"][0]["sub_teams"][0]["id"] == team_sub_id

    # Branch-specific structure
    br_struct = (
        await m1_client.get(
            f"/api/v1/internal/organization/branches/{hq_id}/structure", headers=headers
        )
    ).json()["data"]
    assert br_struct["branch"]["id"] == hq_id
    assert len(br_struct["child_branches"]) == 1
    assert br_struct["departments"][0]["id"] == dept_id

    # Department-specific subtree
    dept_sub = (
        await m1_client.get(
            f"/api/v1/internal/organization/departments/{dept_id}/hierarchy", headers=headers
        )
    ).json()["data"]
    assert dept_sub["id"] == dept_id

    # Structure search across entity types
    search_all = (
        await m1_client.get(
            f"/api/v1/internal/organization/companies/{comp_a_id}/structure/search",
            headers=headers,
            params={"q": "Ada"},
        )
    ).json()["data"]
    assert any(
        item["entity_type"] == "employee" and item["entity_id"] == emp_a_id for item in search_all
    )

    search_branch = (
        await m1_client.get(
            f"/api/v1/internal/organization/companies/{comp_a_id}/structure/search",
            headers=headers,
            params={"entity_type": "department", "branch_id": hq_id},
        )
    ).json()["data"]
    assert [item["entity_id"] for item in search_branch] == [dept_id]
