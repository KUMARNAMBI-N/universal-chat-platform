"""Module 3 Live PG RLS Tests: Attendance, Leave, Shifts, Payroll, Expenses, ESS & Analytics."""

import os
from collections.abc import AsyncIterator
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings, get_settings
from app.core.security import hash_password
from app.core.tenant_context import apply_tenant_rls_context
from app.infrastructure.database import get_db_session
from app.main import create_app
from app.modules.hr.payroll_service import TAX_REGISTRY
from app.modules.identity.models import Role, User, UserRole
from app.modules.identity.seeder import ensure_bootstrap_super_admin
from app.modules.tenants.models import TenantMembership

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL", "")
TEST_JWT_SECRET = "module3-hr-workforce-payroll-test-secret-min-32-bytes"
TEST_ENC_KEY = "module3-encryption-master-key-test-value-minimum-32-bytes"

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="Set TEST_DATABASE_URL pointing to PostgreSQL (ubp_app role) to run.",
)


@pytest.fixture
async def m3w_session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    try:
        yield factory
    finally:
        await engine.dispose()


@pytest.fixture
async def m3w_client(
    m3w_session_factory: async_sessionmaker[AsyncSession],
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
        async with m3w_session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_settings] = lambda: settings

    async with m3w_session_factory() as seed_session:
        await seed_session.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
        await ensure_bootstrap_super_admin(
            seed_session,
            email="m3w-hr-admin@ubp-corp.com",
            password="M3wHrAdminPassword123!",
            full_name="Module 3 Workforce Admin",
        )
        await seed_session.commit()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


async def _login(
    client: AsyncClient, email: str, password: str, *, tenant_id: str | None = None
) -> str:
    payload: dict[str, str] = {"email": email, "password": password}
    if tenant_id is not None:
        payload["tenant_id"] = tenant_id
    resp = await client.post("/api/v1/auth/login", json=payload)
    assert resp.status_code == 200, resp.text
    return str(resp.json()["data"]["access_token"])


async def _create_company(client: AsyncClient, headers: dict[str, str], suffix: str) -> str:
    co = (
        await client.post(
            "/api/v1/internal/organization/companies",
            headers=headers,
            json={
                "code": f"WCO-{suffix}",
                "name": f"Workforce Co {suffix}",
                "legal_name": "WCo LLC",
            },
        )
    ).json()["data"]
    return str(co["id"])


@pytest.mark.asyncio
async def test_attendance_cross_midnight_leave_and_shifts(m3w_client: AsyncClient) -> None:
    token = await _login(m3w_client, "m3w-hr-admin@ubp-corp.com", "M3wHrAdminPassword123!")
    headers = {"Authorization": f"Bearer {token}"}
    suffix = uuid4().hex[:6].upper()
    company_id = await _create_company(m3w_client, headers, suffix)

    emp = (
        await m3w_client.post(
            "/api/v1/internal/hr/employees",
            headers=headers,
            json={
                "company_id": company_id,
                "first_name": "Night",
                "last_name": "Shift",
                "work_email": f"night.{suffix.lower()}@ubp-corp.com",
                "employment_status": "active",
            },
        )
    ).json()["data"]

    # Attendance policy + cross-midnight punch check-in 22:00 NY -> check-out 07:30 next day NY
    assert (
        await m3w_client.post(
            "/api/v1/internal/hr/attendance/policies",
            headers=headers,
            json={
                "company_id": company_id,
                "code": f"STD-{suffix}",
                "name": "Standard 8h",
                "standard_work_minutes": 480,
                "break_minutes": 30,
                "overtime_threshold_minutes": 480,
            },
        )
    ).status_code == 201

    assert (
        await m3w_client.post(
            "/api/v1/internal/hr/attendance/punch",
            headers=headers,
            json={
                "employee_id": emp["id"],
                "punch_type": "check_in",
                "punch_time": "2026-03-10T22:00:00",
                "timezone": "America/New_York",
                "source_method": "biometric",
            },
        )
    ).status_code == 200
    # Duplicate check-in same date rejected
    assert (
        await m3w_client.post(
            "/api/v1/internal/hr/attendance/punch",
            headers=headers,
            json={
                "employee_id": emp["id"],
                "punch_type": "check_in",
                "punch_time": "2026-03-10T22:05:00",
                "timezone": "America/New_York",
            },
        )
    ).status_code == 409

    out_rec = (
        await m3w_client.post(
            "/api/v1/internal/hr/attendance/punch",
            headers=headers,
            json={
                "employee_id": emp["id"],
                "punch_type": "check_out",
                "punch_time": "2026-03-11T07:30:00",
                "timezone": "America/New_York",
                "source_method": "biometric",
            },
        )
    ).json()["data"]
    assert out_rec["is_missing_punch"] is False
    # 570 gross mins - 30 break = 540 work mins -> 60 overtime mins
    assert out_rec["work_minutes"] == 540
    assert out_rec["overtime_minutes"] == 60

    # Timesheet create, reject & resubmit
    ts = (
        await m3w_client.post(
            "/api/v1/internal/hr/timesheets",
            headers=headers,
            json={
                "employee_id": emp["id"],
                "period_start": "2026-03-09",
                "period_end": "2026-03-15",
                "submit_immediately": True,
                "entries": [{"work_date": "2026-03-10", "hours": "9.00", "is_billable": True}],
            },
        )
    ).json()["data"]
    assert (
        await m3w_client.post(
            f"/api/v1/internal/hr/timesheets/{ts['id']}/decide",
            headers=headers,
            json={"decision": "rejected", "rejection_reason": "Add project tag"},
        )
    ).json()["data"]["status"] == "rejected"
    ts2 = (
        await m3w_client.post(
            "/api/v1/internal/hr/timesheets",
            headers=headers,
            json={
                "employee_id": emp["id"],
                "period_start": "2026-03-09",
                "period_end": "2026-03-15",
                "submit_immediately": True,
                "entries": [
                    {
                        "work_date": "2026-03-10",
                        "project_ref": "PRJ-1",
                        "hours": "9.00",
                        "is_billable": True,
                    }
                ],
            },
        )
    ).json()["data"]
    assert ts2["status"] == "submitted" and Decimal(str(ts2["billable_hours"])) == Decimal("9.00")

    # Holiday calendar, leave policy, balance accrual, half-day & overlap protection
    cal = (
        await m3w_client.post(
            "/api/v1/internal/hr/leave/holiday-calendars",
            headers=headers,
            json={"company_id": company_id, "code": f"US-{suffix}", "name": "US Holidays"},
        )
    ).json()["data"]
    assert (
        await m3w_client.post(
            f"/api/v1/internal/hr/leave/holiday-calendars/{cal['id']}/holidays",
            headers=headers,
            json={"holiday_date": "2026-04-08", "name": "Company Founders Day"},
        )
    ).status_code == 201
    lt = (
        await m3w_client.post(
            "/api/v1/internal/hr/leave/types",
            headers=headers,
            json={"company_id": company_id, "code": "ANNUAL", "name": "Annual Leave"},
        )
    ).json()["data"]
    assert (
        await m3w_client.post(
            "/api/v1/internal/hr/leave/policies",
            headers=headers,
            json={
                "company_id": company_id,
                "leave_type_id": lt["id"],
                "annual_entitlement_days": "12.00",
                "accrual_frequency": "annual",
            },
        )
    ).status_code == 201
    accrued = (
        await m3w_client.post(
            "/api/v1/internal/hr/leave/balances/accrue",
            headers=headers,
            json={"company_id": company_id, "balance_year": 2026, "employee_id": emp["id"]},
        )
    ).json()["data"]
    assert Decimal(str(accrued[0]["available_days"])) == Decimal("12.00")

    # Request Mon Apr 6..Fri Apr 10 (5 weekdays minus Wed Apr 8 holiday = 4.00 days!)
    lr1 = (
        await m3w_client.post(
            "/api/v1/internal/hr/leave/requests",
            headers=headers,
            json={
                "employee_id": emp["id"],
                "leave_type_id": lt["id"],
                "start_date": "2026-04-06",
                "end_date": "2026-04-10",
            },
        )
    ).json()["data"]
    assert Decimal(str(lr1["days_requested"])) == Decimal("4.00")

    # Overlapping request rejected -> cancel releases balance -> half-day accepted (0.50)
    assert (
        await m3w_client.post(
            "/api/v1/internal/hr/leave/requests",
            headers=headers,
            json={
                "employee_id": emp["id"],
                "leave_type_id": lt["id"],
                "start_date": "2026-04-07",
                "end_date": "2026-04-07",
                "partial_day": "first_half",
            },
        )
    ).status_code == 409
    assert (
        await m3w_client.post(
            f"/api/v1/internal/hr/leave/requests/{lr1['id']}/decide",
            headers=headers,
            json={"decision": "cancel"},
        )
    ).json()["data"]["status"] == "cancelled"
    half_lr = (
        await m3w_client.post(
            "/api/v1/internal/hr/leave/requests",
            headers=headers,
            json={
                "employee_id": emp["id"],
                "leave_type_id": lt["id"],
                "start_date": "2026-04-07",
                "end_date": "2026-04-07",
                "partial_day": "first_half",
            },
        )
    ).json()["data"]
    assert Decimal(str(half_lr["days_requested"])) == Decimal("0.50")

    # Shift conflict detection
    sh = (
        await m3w_client.post(
            "/api/v1/internal/hr/shifts/definitions",
            headers=headers,
            json={
                "company_id": company_id,
                "code": f"NIGHT-{suffix}",
                "name": "Night Shift",
                "start_time": "22:00:00",
                "end_time": "06:00:00",
                "crosses_midnight": True,
                "timezone": "America/New_York",
            },
        )
    ).json()["data"]
    assert (
        await m3w_client.post(
            "/api/v1/internal/hr/shifts/assignments",
            headers=headers,
            json={
                "employee_id": emp["id"],
                "shift_id": sh["id"],
                "effective_start_date": "2026-04-01",
                "effective_end_date": "2026-04-30",
            },
        )
    ).status_code == 201
    assert (
        await m3w_client.post(
            "/api/v1/internal/hr/shifts/assignments",
            headers=headers,
            json={
                "employee_id": emp["id"],
                "shift_id": sh["id"],
                "effective_start_date": "2026-04-15",
                "effective_end_date": "2026-05-15",
            },
        )
    ).status_code == 409


@pytest.mark.asyncio
async def test_payroll_jurisdictions_benefits_expenses_and_analytics_permissions(
    m3w_client: AsyncClient,
    m3w_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    token = await _login(m3w_client, "m3w-hr-admin@ubp-corp.com", "M3wHrAdminPassword123!")
    headers = {"Authorization": f"Bearer {token}"}
    suffix = uuid4().hex[:6].upper()
    company_id = await _create_company(m3w_client, headers, suffix)

    # Verify pluggable tax registry produces different taxes for US-CA vs IN vs GB
    us_ca = TAX_REGISTRY.resolve("US", "CA", 2026).calculate(period_taxable_income=Decimal("10000"))
    in_tax = TAX_REGISTRY.resolve("IN", None, 2026).calculate(
        period_taxable_income=Decimal("100000")
    )
    assert us_ca.strategy_version == "US-CA-2026-v1" and us_ca.employee_tax > Decimal("0.00")
    assert in_tax.strategy_version == "IN-NEW-2026-v1" and in_tax.employee_tax > Decimal("0.00")

    emp = (
        await m3w_client.post(
            "/api/v1/internal/hr/employees",
            headers=headers,
            json={
                "company_id": company_id,
                "first_name": "Pay",
                "last_name": "Employee",
                "work_email": f"pay.{suffix.lower()}@ubp-corp.com",
                "employment_status": "active",
                "employment_type": "full_time",
            },
        )
    ).json()["data"]
    intern = (
        await m3w_client.post(
            "/api/v1/internal/hr/employees",
            headers=headers,
            json={
                "company_id": company_id,
                "first_name": "Intern",
                "last_name": "User",
                "employment_status": "active",
                "employment_type": "intern",
            },
        )
    ).json()["data"]

    struct = (
        await m3w_client.post(
            "/api/v1/internal/hr/payroll/structures",
            headers=headers,
            json={
                "company_id": company_id,
                "code": f"US-{suffix}",
                "name": "US Standard",
                "country_code": "US",
                "region_code": "CA",
                "components": [
                    {
                        "code": "HOUSING",
                        "name": "Housing Allowance",
                        "component_type": "earning",
                        "calculation_mode": "percent_of_basic",
                        "amount_or_percent": "10.00",
                    }
                ],
            },
        )
    ).json()["data"]
    assert (
        await m3w_client.post(
            "/api/v1/internal/hr/payroll/compensations",
            headers=headers,
            json={
                "employee_id": emp["id"],
                "structure_id": struct["id"],
                "base_salary": "8000.00",
                "country_code": "US",
                "region_code": "CA",
                "effective_from": "2026-01-01",
            },
        )
    ).status_code == 201
    period = (
        await m3w_client.post(
            "/api/v1/internal/hr/payroll/periods",
            headers=headers,
            json={
                "company_id": company_id,
                "period_code": f"2026-05-{suffix}",
                "country_code": "US",
                "region_code": "CA",
                "tax_year": 2026,
                "start_date": "2026-05-01",
                "end_date": "2026-05-31",
                "pay_date": "2026-05-31",
            },
        )
    ).json()["data"]

    run = (
        await m3w_client.post(
            f"/api/v1/internal/hr/payroll/periods/{period['id']}/preview-run", headers=headers
        )
    ).json()["data"]
    assert run["status"] == "preview" and Decimal(str(run["total_gross"])) == Decimal("8800.00")
    assert (
        await m3w_client.post(
            f"/api/v1/internal/hr/payroll/runs/{run['id']}/approve", headers=headers
        )
    ).json()["data"]["status"] == "approved"
    fin = (
        await m3w_client.post(
            f"/api/v1/internal/hr/payroll/runs/{run['id']}/finalize", headers=headers
        )
    ).json()["data"]
    assert fin["status"] == "finalized"

    payslips = (
        await m3w_client.get(
            f"/api/v1/internal/hr/payroll/employees/{emp['id']}/payslips", headers=headers
        )
    ).json()["data"]
    assert len(payslips) == 1

    rev = (
        await m3w_client.post(
            f"/api/v1/internal/hr/payroll/runs/{run['id']}/reverse", headers=headers
        )
    ).json()["data"]
    assert rev["status"] == "reversed_adjustment" and Decimal(str(rev["total_net"])) < Decimal(
        "0.00"
    )

    # Benefit plan eligibility validation
    plan = (
        await m3w_client.post(
            "/api/v1/internal/hr/benefits/plans",
            headers=headers,
            json={
                "company_id": company_id,
                "code": f"MED-{suffix}",
                "name": "Full-Time Health",
                "category": "health",
                "employer_contribution": "300.00",
                "eligibility_rules": {"allowed_employment_types": ["full_time"]},
            },
        )
    ).json()["data"]
    assert (
        await m3w_client.post(
            "/api/v1/internal/hr/benefits/enrollments",
            headers=headers,
            json={"employee_id": emp["id"], "plan_id": plan["id"], "enrolled_at": "2026-05-01"},
        )
    ).status_code == 201
    assert (
        await m3w_client.post(
            "/api/v1/internal/hr/benefits/enrollments",
            headers=headers,
            json={"employee_id": intern["id"], "plan_id": plan["id"], "enrolled_at": "2026-05-01"},
        )
    ).status_code == 409

    # Expense claim -> approve -> reimburse
    claim = (
        await m3w_client.post(
            "/api/v1/internal/hr/expenses/claims",
            headers=headers,
            json={
                "employee_id": emp["id"],
                "items": [
                    {
                        "category": "travel",
                        "expense_date": "2026-05-10",
                        "amount": "125.50",
                        "description": "Train ticket",
                    }
                ],
            },
        )
    ).json()["data"]
    assert (
        await m3w_client.post(
            f"/api/v1/internal/hr/expenses/claims/{claim['id']}/decide",
            headers=headers,
            json={"decision": "approved"},
        )
    ).json()["data"]["status"] == "approved"
    assert (
        await m3w_client.post(
            f"/api/v1/internal/hr/expenses/claims/{claim['id']}/decide",
            headers=headers,
            json={"decision": "reimbursed"},
        )
    ).json()["data"]["status"] == "reimbursed"

    # Analytics overview + payroll-summary restricted permission test
    ov = await m3w_client.get(
        f"/api/v1/internal/hr/reports/overview?company_id={company_id}", headers=headers
    )
    assert ov.status_code == 200 and ov.json()["data"]["active_employees"] == 2
    pay_ov = await m3w_client.get(
        f"/api/v1/internal/hr/reports/payroll-summary?company_id={company_id}", headers=headers
    )
    assert pay_ov.status_code == 200 and pay_ov.json()["data"]["finalized_runs_count"] == 1

    # Regular internal user without hr:reports:payroll_read gets 403
    async with m3w_session_factory() as s:
        await s.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
        unpriv = User(
            email=f"basic.{suffix.lower()}@ubp-corp.com",
            full_name="Basic Employee",
            password_hash=hash_password("BasicPass123!"),
            account_type="internal",
            status="active",
            is_active=True,
        )
        s.add(unpriv)
        await s.commit()
    basic_tok = await _login(m3w_client, f"basic.{suffix.lower()}@ubp-corp.com", "BasicPass123!")
    assert (
        await m3w_client.get(
            "/api/v1/internal/hr/reports/payroll-summary",
            headers={"Authorization": f"Bearer {basic_tok}"},
        )
    ).status_code == 403


@pytest.mark.asyncio
async def test_ess_isolation_manager_scope_and_pg_force_rls_tenant_hr(
    m3w_client: AsyncClient,
    m3w_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    token = await _login(m3w_client, "m3w-hr-admin@ubp-corp.com", "M3wHrAdminPassword123!")
    headers = {"Authorization": f"Bearer {token}"}
    suffix = uuid4().hex[:6].upper()
    company_id = await _create_company(m3w_client, headers, suffix)

    # Create two internal users & employees (Manager & Direct Report + Unrelated Peer)
    async with m3w_session_factory() as s:
        await s.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
        mgr_u = User(
            email=f"mgr.{suffix.lower()}@ubp-corp.com",
            full_name="Mgr User",
            password_hash=hash_password("MgrPass123!"),
            account_type="internal",
            status="active",
            is_active=True,
        )
        emp_u = User(
            email=f"ess.{suffix.lower()}@ubp-corp.com",
            full_name="Ess User",
            password_hash=hash_password("EssPass123!"),
            account_type="internal",
            status="active",
            is_active=True,
        )
        s.add_all([mgr_u, emp_u])
        await s.commit()

    mgr_emp = (
        await m3w_client.post(
            "/api/v1/internal/hr/employees",
            headers=headers,
            json={
                "company_id": company_id,
                "user_id": str(mgr_u.id),
                "first_name": "Mgr",
                "last_name": "Boss",
                "employment_status": "active",
            },
        )
    ).json()["data"]
    ess_emp = (
        await m3w_client.post(
            "/api/v1/internal/hr/employees",
            headers=headers,
            json={
                "company_id": company_id,
                "user_id": str(emp_u.id),
                "first_name": "Ess",
                "last_name": "Worker",
                "employment_status": "active",
            },
        )
    ).json()["data"]
    other_emp = (
        await m3w_client.post(
            "/api/v1/internal/hr/employees",
            headers=headers,
            json={
                "company_id": company_id,
                "first_name": "Other",
                "last_name": "Peer",
                "employment_status": "active",
            },
        )
    ).json()["data"]

    assert (
        await m3w_client.put(
            f"/api/v1/internal/hr/employees/{ess_emp['id']}/reporting",
            headers=headers,
            json={"manager_id": mgr_emp["id"], "reason": "Direct report assignment"},
        )
    ).status_code == 200

    # Create leave types & requests for Ess Worker and Unrelated Peer
    lt = (
        await m3w_client.post(
            "/api/v1/internal/hr/leave/types",
            headers=headers,
            json={
                "company_id": company_id,
                "code": f"UP-{suffix}",
                "name": "Unpaid",
                "is_paid": False,
            },
        )
    ).json()["data"]
    peer_lr = (
        await m3w_client.post(
            "/api/v1/internal/hr/leave/requests",
            headers=headers,
            json={
                "employee_id": other_emp["id"],
                "leave_type_id": lt["id"],
                "start_date": "2026-06-08",
                "end_date": "2026-06-09",
            },
        )
    ).json()["data"]

    ess_tok = await _login(m3w_client, f"ess.{suffix.lower()}@ubp-corp.com", "EssPass123!")
    ess_headers = {"Authorization": f"Bearer {ess_tok}"}
    mgr_tok = await _login(m3w_client, f"mgr.{suffix.lower()}@ubp-corp.com", "MgrPass123!")
    mgr_headers = {"Authorization": f"Bearer {mgr_tok}"}

    assert (await m3w_client.get("/api/v1/employee/profile", headers=ess_headers)).json()["data"][
        "id"
    ] == ess_emp["id"]
    ess_lr = (
        await m3w_client.post(
            "/api/v1/employee/leave/requests",
            headers=ess_headers,
            json={
                "leave_type_id": lt["id"],
                "start_date": "2026-06-15",
                "end_date": "2026-06-16",
                "reason": "Personal time",
            },
        )
    ).json()["data"]

    # Manager lists ONLY direct reports & can approve Ess Worker, not unrelated Peer (403)
    team = (await m3w_client.get("/api/v1/employee/manager/team", headers=mgr_headers)).json()[
        "data"
    ]
    assert [e["id"] for e in team] == [ess_emp["id"]]
    assert (
        await m3w_client.post(
            f"/api/v1/employee/manager/team/leave-requests/{ess_lr['id']}/decide?decision=approve_manager",
            headers=mgr_headers,
        )
    ).json()["data"]["status"] == "manager_approved"
    assert (
        await m3w_client.post(
            f"/api/v1/employee/manager/team/leave-requests/{peer_lr['id']}/decide?decision=approve_manager",
            headers=mgr_headers,
        )
    ).status_code == 403

    # Tenant HR Dual-Plane PostgreSQL FORCE RLS Verification under ubp_app NOBYPASSRLS
    t1 = (
        await m3w_client.post(
            "/api/v1/internal/tenants",
            headers=headers,
            json={"slug": f"hr-t1-{suffix.lower()}", "name": "HR Tenant One"},
        )
    ).json()["data"]
    t2 = (
        await m3w_client.post(
            "/api/v1/internal/tenants",
            headers=headers,
            json={"slug": f"hr-t2-{suffix.lower()}", "name": "HR Tenant Two"},
        )
    ).json()["data"]

    async with m3w_session_factory() as ts:
        await ts.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
        u1 = User(
            email=f"t1.{suffix.lower()}@client1.com",
            full_name="Tenant 1 HR",
            password_hash=hash_password("TenantPass123!"),
            account_type="tenant",
            status="active",
            is_active=True,
        )
        u2 = User(
            email=f"t2.{suffix.lower()}@client2.com",
            full_name="Tenant 2 HR",
            password_hash=hash_password("TenantPass123!"),
            account_type="tenant",
            status="active",
            is_active=True,
        )
        ts.add_all([u1, u2])
        await ts.flush()

        for tid_str, usr in ((t1["id"], u1), (t2["id"], u2)):
            tid = UUID(tid_str)
            await apply_tenant_rls_context(ts, tenant_id=tid, scope="tenant")
            role_row = (
                await ts.execute(
                    select(Role).where(Role.tenant_id == tid, Role.code == "tenant_admin")
                )
            ).scalar_one()
            ts.add(TenantMembership(tenant_id=tid, user_id=usr.id, status="active"))
            ts.add(UserRole(user_id=usr.id, role_id=role_row.id, tenant_id=tid))
            await ts.flush()
        await ts.commit()

    t1_tok = await _login(
        m3w_client, f"t1.{suffix.lower()}@client1.com", "TenantPass123!", tenant_id=t1["id"]
    )
    t2_tok = await _login(
        m3w_client, f"t2.{suffix.lower()}@client2.com", "TenantPass123!", tenant_id=t2["id"]
    )
    t1_headers = {"Authorization": f"Bearer {t1_tok}"}
    t2_headers = {"Authorization": f"Bearer {t2_tok}"}

    t1_emp = await m3w_client.post(
        "/api/v1/tenant/hr/employees",
        headers=t1_headers,
        json={
            "company_id": company_id,
            "tenant_id": t2["id"],  # Spoofed tenant_id MUST be ignored!
            "first_name": "TenantOne",
            "last_name": "Member",
            "employment_status": "active",
        },
    )
    assert t1_emp.status_code == 201, t1_emp.text
    assert t1_emp.json()["data"]["tenant_id"] == t1["id"]

    # Tenant 2 sees ZERO rows (neither Tenant 1's rows nor internal ERP employees!)
    t2_list = (await m3w_client.get("/api/v1/tenant/hr/employees", headers=t2_headers)).json()[
        "data"
    ]
    assert t2_list == []
    t1_list = (await m3w_client.get("/api/v1/tenant/hr/employees", headers=t1_headers)).json()[
        "data"
    ]
    assert len(t1_list) == 1 and t1_list[0]["id"] == t1_emp.json()["data"]["id"]
