"""Module 1 Final Hardening tests: settings inheritance, concurrent cycle safety,
lifecycle dependencies, and granular RBAC security.
"""

import asyncio
import os
from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings, get_settings
from app.core.exceptions import AppError
from app.core.security import hash_password
from app.infrastructure.database import get_db_session
from app.main import create_app
from app.modules.identity.models import Permission, Role, RolePermission, User, UserRole
from app.modules.identity.seeder import ensure_bootstrap_super_admin
from app.modules.organization.models import Branch, Company, Department, Designation, Team
from app.modules.organization.schemas import (
    BranchUpdateRequest,
    CompanyUpdateRequest,
    DepartmentUpdateRequest,
    DesignationUpdateRequest,
    TeamUpdateRequest,
)
from app.modules.organization.service import OrganizationService
from app.modules.tenants.models import TenantMembership

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL", "")
TEST_JWT_SECRET = "module1-hardening-integration-test-secret-minimum-32-bytes"

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="Set TEST_DATABASE_URL pointing to PostgreSQL (ubp_app role) to run.",
)


@pytest.fixture
async def hard_session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    try:
        yield factory
    finally:
        await engine.dispose()


@pytest.fixture
async def hard_client(
    hard_session_factory: async_sessionmaker[AsyncSession],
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
        async with hard_session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_settings] = lambda: settings

    async with hard_session_factory() as seed_session:
        await ensure_bootstrap_super_admin(
            seed_session,
            email="m1-hardening-admin@ubp-corp.com",
            password="M1HardeningPassword123!",
            full_name="Module 1 Hardening Admin",
        )
        await seed_session.commit()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


async def _login(
    client: AsyncClient, email: str, password: str, *, tenant_id: UUID | None = None
) -> tuple[str, str]:
    payload: dict[str, str] = {"email": email, "password": password}
    if tenant_id is not None:
        payload["tenant_id"] = str(tenant_id)
    resp = await client.post("/api/v1/auth/login", json=payload)
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    return str(data["access_token"]), str(data["user"]["id"])


async def test_hierarchical_settings_inheritance_provenance_null_and_reset(
    hard_client: AsyncClient,
) -> None:
    token, _ = await _login(
        hard_client, "m1-hardening-admin@ubp-corp.com", "M1HardeningPassword123!"
    )
    headers = {"Authorization": f"Bearer {token}"}
    suffix = uuid4().hex[:6].upper()

    # Create Company -> Branch -> Department
    comp_id = (
        await hard_client.post(
            "/api/v1/internal/organization/companies",
            headers=headers,
            json={
                "code": f"INH-{suffix}",
                "name": f"Inheritance Co {suffix}",
                "legal_name": f"Inheritance Co Inc {suffix}",
            },
        )
    ).json()["data"]["id"]

    branch_id = (
        await hard_client.post(
            f"/api/v1/internal/organization/companies/{comp_id}/branches",
            headers=headers,
            json={"code": "BR-LON", "name": "London Branch", "branch_type": "regional"},
        )
    ).json()["data"]["id"]

    dept_id = (
        await hard_client.post(
            f"/api/v1/internal/organization/companies/{comp_id}/departments",
            headers=headers,
            json={"code": "ENG-LON", "name": "London Engineering", "branch_id": branch_id},
        )
    ).json()["data"]["id"]

    # 1. Company sets timezone, currency, holiday_calendar_ref, start_time, and operational policy
    assert (
        await hard_client.put(
            f"/api/v1/internal/organization/companies/{comp_id}/settings",
            headers=headers,
            json={
                "change_reason": "Company baseline",
                "settings": {
                    "timezone": "America/New_York",
                    "currency": "USD",
                    "calendar": {
                        "holiday_calendar_ref": "US-FED-2026",
                        "business_hours": {"start_time": "08:30"},
                    },
                    "operational_preferences": {"allow_multi_team_membership": False},
                },
            },
        )
    ).status_code == 200

    # 2. Branch overrides ONLY timezone and currency (omits calendar & operational_preferences)
    assert (
        await hard_client.put(
            f"/api/v1/internal/organization/branches/{branch_id}/settings",
            headers=headers,
            json={
                "change_reason": "UK regional override",
                "settings": {"timezone": "Europe/London", "currency": "GBP"},
            },
        )
    ).status_code == 200

    # 3. Department overrides start_time and explicitly sets nullable holiday_calendar_ref = null
    assert (
        await hard_client.put(
            f"/api/v1/internal/organization/departments/{dept_id}/settings",
            headers=headers,
            json={
                "change_reason": "Engineering flexible hours, custom holiday override",
                "settings": {
                    "calendar": {
                        "holiday_calendar_ref": None,
                        "business_hours": {"start_time": "10:00"},
                    }
                },
            },
        )
    ).status_code == 200

    # 4. Effective settings on Department resolve Defaults -> Company -> Branch -> Department
    eff_resp = await hard_client.get(
        f"/api/v1/internal/organization/departments/{dept_id}/settings/effective",
        headers=headers,
    )
    assert eff_resp.status_code == 200, eff_resp.text
    eff = eff_resp.json()["data"]
    assert [c["scope_type"] for c in eff["inheritance_chain"]] == [
        "company",
        "branch",
        "department",
    ]
    es = eff["effective_settings"]
    src = eff["sources"]

    assert es["timezone"] == "Europe/London" and src["timezone"] == "branch"
    assert es["currency"] == "GBP" and src["currency"] == "branch"
    assert (
        es["calendar"]["business_hours"]["start_time"] == "10:00"
        and src["calendar.business_hours.start_time"] == "department"
    )
    assert (
        es["calendar"]["business_hours"]["end_time"] == "18:00"
        and src["calendar.business_hours.end_time"] == "default"
    )
    assert (
        es["calendar"]["holiday_calendar_ref"] is None
        and src["calendar.holiday_calendar_ref"] == "department"
    )
    assert (
        es["operational_preferences"]["allow_multi_team_membership"] is False
        and src["operational_preferences.allow_multi_team_membership"] == "company"
    )

    # 5. Parent company stored settings were NOT mutated
    comp_stored = (
        await hard_client.get(
            f"/api/v1/internal/organization/companies/{comp_id}/settings", headers=headers
        )
    ).json()["data"]
    assert comp_stored["settings_data"]["timezone"] == "America/New_York"
    assert comp_stored["settings_data"]["currency"] == "USD"

    # 6. Explicit null on non-nullable field is rejected (422)
    null_err = await hard_client.patch(
        f"/api/v1/internal/organization/departments/{dept_id}/settings",
        headers=headers,
        json={"change_reason": "Invalid null", "settings": {"timezone": None}},
    )
    assert null_err.status_code == 422

    # 7. Invalid reset_fields path rejected (400)
    bad_reset = await hard_client.patch(
        f"/api/v1/internal/organization/departments/{dept_id}/settings",
        headers=headers,
        json={"change_reason": "Bad reset", "reset_fields": ["not.a.real.field"]},
    )
    assert bad_reset.status_code == 400
    assert bad_reset.json()["error"]["code"] == "INVALID_RESET_FIELD"

    # 8. Resetting department overrides restores inheritance from Company
    reset_resp = await hard_client.patch(
        f"/api/v1/internal/organization/departments/{dept_id}/settings",
        headers=headers,
        json={
            "change_reason": "Revert to inherited company calendar",
            "expected_config_version": 1,
            "reset_fields": [
                "calendar.holiday_calendar_ref",
                "calendar.business_hours.start_time",
            ],
        },
    )
    assert reset_resp.status_code == 200, reset_resp.text
    assert reset_resp.json()["data"]["config_version"] == 2

    eff_after = (
        await hard_client.get(
            f"/api/v1/internal/organization/departments/{dept_id}/settings/effective",
            headers=headers,
        )
    ).json()["data"]
    assert eff_after["effective_settings"]["calendar"]["holiday_calendar_ref"] == "US-FED-2026"
    assert eff_after["sources"]["calendar.holiday_calendar_ref"] == "company"
    assert eff_after["effective_settings"]["calendar"]["business_hours"]["start_time"] == "08:30"
    assert eff_after["sources"]["calendar.business_hours.start_time"] == "company"


async def test_concurrent_hierarchy_cycle_prevention_and_db_triggers(
    hard_client: AsyncClient,
    hard_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    token, actor_id_str = await _login(
        hard_client, "m1-hardening-admin@ubp-corp.com", "M1HardeningPassword123!"
    )
    headers = {"Authorization": f"Bearer {token}"}
    actor_id = UUID(actor_id_str)
    suffix = uuid4().hex[:6].upper()

    # Create two companies (A & B) + two branches, two depts, two teams, two designations
    c_a = UUID(
        (
            await hard_client.post(
                "/api/v1/internal/organization/companies",
                headers=headers,
                json={"code": f"CA-{suffix}", "name": f"Co A {suffix}", "legal_name": "Co A LLC"},
            )
        ).json()["data"]["id"]
    )
    c_b = UUID(
        (
            await hard_client.post(
                "/api/v1/internal/organization/companies",
                headers=headers,
                json={"code": f"CB-{suffix}", "name": f"Co B {suffix}", "legal_name": "Co B LLC"},
            )
        ).json()["data"]["id"]
    )
    br_a = UUID(
        (
            await hard_client.post(
                f"/api/v1/internal/organization/companies/{c_a}/branches",
                headers=headers,
                json={"code": "BRA", "name": "Branch A"},
            )
        ).json()["data"]["id"]
    )
    br_b = UUID(
        (
            await hard_client.post(
                f"/api/v1/internal/organization/companies/{c_a}/branches",
                headers=headers,
                json={"code": "BRB", "name": "Branch B"},
            )
        ).json()["data"]["id"]
    )
    d_a = UUID(
        (
            await hard_client.post(
                f"/api/v1/internal/organization/companies/{c_a}/departments",
                headers=headers,
                json={"code": "DA", "name": "Dept A"},
            )
        ).json()["data"]["id"]
    )
    d_b = UUID(
        (
            await hard_client.post(
                f"/api/v1/internal/organization/companies/{c_a}/departments",
                headers=headers,
                json={"code": "DB", "name": "Dept B"},
            )
        ).json()["data"]["id"]
    )
    t_a = UUID(
        (
            await hard_client.post(
                f"/api/v1/internal/organization/companies/{c_a}/teams",
                headers=headers,
                json={"code": "TA", "name": "Team A"},
            )
        ).json()["data"]["id"]
    )
    t_b = UUID(
        (
            await hard_client.post(
                f"/api/v1/internal/organization/companies/{c_a}/teams",
                headers=headers,
                json={"code": "TB", "name": "Team B"},
            )
        ).json()["data"]["id"]
    )
    dg_a = UUID(
        (
            await hard_client.post(
                f"/api/v1/internal/organization/companies/{c_a}/designations",
                headers=headers,
                json={"code": "DGA", "name": "Desig A"},
            )
        ).json()["data"]["id"]
    )
    dg_b = UUID(
        (
            await hard_client.post(
                f"/api/v1/internal/organization/companies/{c_a}/designations",
                headers=headers,
                json={"code": "DGB", "name": "Desig B"},
            )
        ).json()["data"]["id"]
    )

    async def _race(coro_1, coro_2) -> list[str]:
        async def _run(coro) -> str:
            try:
                await coro
                return "ok"
            except AppError as exc:
                return exc.code

        return list(await asyncio.gather(_run(coro_1), _run(coro_2)))

    # 1. Simultaneous Company race: A->B vs B->A
    async def _set_comp_parent(target: UUID, parent: UUID) -> None:
        async with hard_session_factory() as s:
            await OrganizationService(s).update_company(
                target, CompanyUpdateRequest(parent_company_id=parent), actor_id=actor_id
            )
            await s.commit()

    res = await _race(_set_comp_parent(c_a, c_b), _set_comp_parent(c_b, c_a))
    assert sorted(res) == ["CIRCULAR_COMPANY_HIERARCHY", "ok"]

    # 2. Simultaneous Branch race: A->B vs B->A
    async def _set_branch_parent(target: UUID, parent: UUID) -> None:
        async with hard_session_factory() as s:
            await OrganizationService(s).update_branch(
                target, BranchUpdateRequest(parent_branch_id=parent), actor_id=actor_id
            )
            await s.commit()

    res = await _race(_set_branch_parent(br_a, br_b), _set_branch_parent(br_b, br_a))
    assert sorted(res) == ["CIRCULAR_BRANCH_HIERARCHY", "ok"]

    # 3. Simultaneous Department race: A->B vs B->A
    async def _set_dept_parent(target: UUID, parent: UUID) -> None:
        async with hard_session_factory() as s:
            await OrganizationService(s).update_department(
                target, DepartmentUpdateRequest(parent_department_id=parent), actor_id=actor_id
            )
            await s.commit()

    res = await _race(_set_dept_parent(d_a, d_b), _set_dept_parent(d_b, d_a))
    assert sorted(res) == ["CIRCULAR_DEPARTMENT_HIERARCHY", "ok"]

    # 4. Simultaneous Team race: A->B vs B->A
    async def _set_team_parent(target: UUID, parent: UUID) -> None:
        async with hard_session_factory() as s:
            await OrganizationService(s).update_team(
                target, TeamUpdateRequest(parent_team_id=parent), actor_id=actor_id
            )
            await s.commit()

    res = await _race(_set_team_parent(t_a, t_b), _set_team_parent(t_b, t_a))
    assert sorted(res) == ["CIRCULAR_TEAM_HIERARCHY", "ok"]

    # 5. Simultaneous Designation race: A->B vs B->A
    async def _set_desig_parent(target: UUID, parent: UUID) -> None:
        async with hard_session_factory() as s:
            await OrganizationService(s).update_designation(
                target, DesignationUpdateRequest(parent_designation_id=parent), actor_id=actor_id
            )
            await s.commit()

    res = await _race(_set_desig_parent(dg_a, dg_b), _set_desig_parent(dg_b, dg_a))
    assert sorted(res) == ["CIRCULAR_DESIGNATION_HIERARCHY", "ok"]

    # 6. Direct SQL bypass test: PostgreSQL trigger MUST block cycles even without Python service!
    async with hard_session_factory() as verify_session:
        # Determine which department won the race, then try to close the cycle via raw SQL
        dept_a = await verify_session.get(Department, d_a)
        dept_b = await verify_session.get(Department, d_b)
        assert dept_a is not None and dept_b is not None
        assert not (dept_a.parent_department_id == d_b and dept_b.parent_department_id == d_a)
        parent_id, child_id = (d_b, d_a) if dept_a.parent_department_id == d_b else (d_a, d_b)
        with pytest.raises(IntegrityError):
            await verify_session.execute(
                text(
                    "UPDATE erp.departments SET parent_department_id = :child_id "
                    "WHERE id = :parent_id"
                ),
                {"child_id": child_id, "parent_id": parent_id},
            )
        await verify_session.rollback()

        # Verify no cycles exist in any of the 5 tables
        for model, col in (
            (Company, Company.parent_company_id),
            (Branch, Branch.parent_branch_id),
            (Department, Department.parent_department_id),
            (Team, Team.parent_team_id),
            (Designation, Designation.parent_designation_id),
        ):
            rows = (await verify_session.execute(select(model.id, col))).all()
            parent_map = {r[0]: r[1] for r in rows}
            for node_id in parent_map:
                seen: set[UUID] = set()
                cur = node_id
                while cur is not None:
                    assert cur not in seen, f"Cycle detected in {model.__tablename__}!"
                    seen.add(cur)
                    cur = parent_map.get(cur)


async def test_lifecycle_dependencies_and_granular_rbac_security(
    hard_client: AsyncClient,
    hard_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    admin_token, _ = await _login(
        hard_client, "m1-hardening-admin@ubp-corp.com", "M1HardeningPassword123!"
    )
    admin_headers = {"Authorization": f"Bearer {admin_token}"}
    suffix = uuid4().hex[:6].upper()

    # Create read-only internal user (ONLY organization:companies:read) & tenant-only user
    ro_email = f"org-readonly-{suffix.lower()}@ubp-corp.com"
    tenant_email = f"tenant-only-{suffix.lower()}@ubp-corp.com"
    async with hard_session_factory() as s:
        ro_role = Role(
            code=f"org_ro_{suffix.lower()}",
            name="Org Read Only",
            scope="internal",
            is_system=False,
        )
        ro_user = User(
            email=ro_email,
            full_name="Read Only Internal",
            password_hash=hash_password("ReadOnlyPass123!"),
            account_type="internal",
            status="active",
            is_active=True,
        )
        t_user = User(
            email=tenant_email,
            full_name="Tenant Only User",
            password_hash=hash_password("TenantPass123!"),
            account_type="tenant",
            status="active",
            is_active=True,
        )
        s.add_all([ro_role, ro_user, t_user])
        await s.flush()
        comp_read_perm = (
            await s.execute(
                select(Permission).where(Permission.code == "organization:companies:read")
            )
        ).scalar_one()
        s.add(RolePermission(role_id=ro_role.id, permission_id=comp_read_perm.id))
        s.add(UserRole(user_id=ro_user.id, role_id=ro_role.id))
        await s.commit()

    # Create a real client tenant + membership so tenant_user gets a genuine tenant-scoped JWT
    tenant_slug = f"m1-sec-tenant-{suffix.lower()}"
    tenant_resp = await hard_client.post(
        "/api/v1/internal/tenants",
        headers=admin_headers,
        json={"name": f"Sec Tenant {suffix}", "slug": tenant_slug},
    )
    assert tenant_resp.status_code == 201, tenant_resp.text
    tenant_id = UUID(tenant_resp.json()["data"]["id"])

    async with hard_session_factory() as s:
        await s.execute(
            text("SELECT set_config('app.current_tenant_id', :tid, true)"),
            {"tid": str(tenant_id)},
        )
        t_user_row = (await s.execute(select(User).where(User.email == tenant_email))).scalar_one()
        s.add(
            TenantMembership(
                tenant_id=tenant_id,
                user_id=t_user_row.id,
                status="active",
            )
        )
        await s.commit()

    ro_token, _ = await _login(hard_client, ro_email, "ReadOnlyPass123!")
    ro_headers = {"Authorization": f"Bearer {ro_token}"}
    tenant_token, _ = await _login(hard_client, tenant_email, "TenantPass123!", tenant_id=tenant_id)
    tenant_headers = {"Authorization": f"Bearer {tenant_token}"}

    # Setup parent company, branch, department, team, designation
    comp_id = (
        await hard_client.post(
            "/api/v1/internal/organization/companies",
            headers=admin_headers,
            json={"code": f"SEC-{suffix}", "name": f"Sec Co {suffix}", "legal_name": "Sec Co Inc"},
        )
    ).json()["data"]["id"]
    branch_id = (
        await hard_client.post(
            f"/api/v1/internal/organization/companies/{comp_id}/branches",
            headers=admin_headers,
            json={"code": "BR1", "name": "Branch 1"},
        )
    ).json()["data"]["id"]
    dept_id = (
        await hard_client.post(
            f"/api/v1/internal/organization/companies/{comp_id}/departments",
            headers=admin_headers,
            json={"code": "D1", "name": "Dept 1", "branch_id": branch_id},
        )
    ).json()["data"]["id"]
    team_id = (
        await hard_client.post(
            f"/api/v1/internal/organization/companies/{comp_id}/teams",
            headers=admin_headers,
            json={"code": "T1", "name": "Team 1", "branch_id": branch_id, "department_id": dept_id},
        )
    ).json()["data"]["id"]
    desig_id = (
        await hard_client.post(
            f"/api/v1/internal/organization/companies/{comp_id}/designations",
            headers=admin_headers,
            json={"code": "DG1", "name": "Desig 1"},
        )
    ).json()["data"]["id"]

    # 1. Lifecycle dependency rules: suspended company blocks creating new children
    assert (
        await hard_client.post(
            f"/api/v1/internal/organization/companies/{comp_id}/suspend", headers=admin_headers
        )
    ).status_code == 200
    assert (
        await hard_client.post(
            f"/api/v1/internal/organization/companies/{comp_id}/branches",
            headers=admin_headers,
            json={"code": "BR-BLOCK", "name": "Blocked Branch"},
        )
    ).status_code == 409

    # Suspended branch blocks activating suspended child department until branch is active
    assert (
        await hard_client.post(
            f"/api/v1/internal/organization/branches/{branch_id}/suspend", headers=admin_headers
        )
    ).status_code == 200
    assert (
        await hard_client.post(
            f"/api/v1/internal/organization/departments/{dept_id}/suspend", headers=admin_headers
        )
    ).status_code == 200
    assert (
        await hard_client.post(
            f"/api/v1/internal/organization/companies/{comp_id}/activate", headers=admin_headers
        )
    ).status_code == 200
    # Branch is still suspended -> activating department must fail (409)
    assert (
        await hard_client.post(
            f"/api/v1/internal/organization/departments/{dept_id}/activate", headers=admin_headers
        )
    ).status_code == 409
    # Activate branch -> now department activation succeeds
    assert (
        await hard_client.post(
            f"/api/v1/internal/organization/branches/{branch_id}/activate", headers=admin_headers
        )
    ).status_code == 200
    assert (
        await hard_client.post(
            f"/api/v1/internal/organization/departments/{dept_id}/activate", headers=admin_headers
        )
    ).status_code == 200

    # 2. Granular RBAC & Tenant Isolation enforcement across all mutations & settings
    # Read-only user CAN read company, CANNOT mutate anything or read/manage settings
    assert (
        await hard_client.get(
            f"/api/v1/internal/organization/companies/{comp_id}", headers=ro_headers
        )
    ).status_code == 200

    forbidden_calls = [
        (
            "POST",
            "/api/v1/internal/organization/companies",
            {"code": "X", "name": "X", "legal_name": "X"},
        ),
        ("PATCH", f"/api/v1/internal/organization/companies/{comp_id}", {"name": "Hacked"}),
        ("POST", f"/api/v1/internal/organization/companies/{comp_id}/suspend", None),
        ("POST", f"/api/v1/internal/organization/companies/{comp_id}/deactivate", None),
        ("POST", f"/api/v1/internal/organization/companies/{comp_id}/archive", None),
        ("POST", f"/api/v1/internal/organization/companies/{comp_id}/restore", None),
        (
            "POST",
            f"/api/v1/internal/organization/companies/{comp_id}/branches",
            {"code": "X", "name": "X"},
        ),
        ("PATCH", f"/api/v1/internal/organization/branches/{branch_id}", {"name": "Hacked"}),
        ("POST", f"/api/v1/internal/organization/branches/{branch_id}/suspend", None),
        (
            "POST",
            f"/api/v1/internal/organization/companies/{comp_id}/departments",
            {"code": "X", "name": "X"},
        ),
        ("PATCH", f"/api/v1/internal/organization/departments/{dept_id}", {"name": "Hacked"}),
        (
            "POST",
            f"/api/v1/internal/organization/companies/{comp_id}/teams",
            {"code": "X", "name": "X"},
        ),
        ("PATCH", f"/api/v1/internal/organization/teams/{team_id}", {"name": "Hacked"}),
        (
            "POST",
            f"/api/v1/internal/organization/companies/{comp_id}/designations",
            {"code": "X", "name": "X"},
        ),
        ("PATCH", f"/api/v1/internal/organization/designations/{desig_id}", {"name": "Hacked"}),
        ("GET", f"/api/v1/internal/organization/companies/{comp_id}/settings/effective", None),
        (
            "PUT",
            f"/api/v1/internal/organization/companies/{comp_id}/settings",
            {"change_reason": "Privilege escalation", "settings": {"timezone": "UTC"}},
        ),
        (
            "PATCH",
            f"/api/v1/internal/organization/branches/{branch_id}/settings",
            {"change_reason": "Privilege escalation", "settings": {"timezone": "UTC"}},
        ),
    ]
    for method, url, body in forbidden_calls:
        # Read-only internal user -> 403
        r_ro = await hard_client.request(method, url, headers=ro_headers, json=body)
        assert r_ro.status_code == 403, (
            f"Expected 403 for RO on {method} {url}, got {r_ro.status_code}"
        )
        # Tenant-only user -> 403
        r_t = await hard_client.request(method, url, headers=tenant_headers, json=body)
        assert r_t.status_code == 403, (
            f"Expected 403 for tenant on {method} {url}, got {r_t.status_code}"
        )
        # Unauthenticated -> 401
        r_unauth = await hard_client.request(method, url, json=body)
        assert r_unauth.status_code == 401, (
            f"Expected 401 unauth on {method} {url}, got {r_unauth.status_code}"
        )
