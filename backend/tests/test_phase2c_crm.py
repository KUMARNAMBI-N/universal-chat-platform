"""Phase 2C live PostgreSQL integration tests for Internal ERP CRM & Sales Management."""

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
from app.modules.identity.seeder import ensure_bootstrap_super_admin

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL", "")
TEST_JWT_SECRET = "phase2c-crm-integration-test-secret-minimum-32-bytes"

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="Set TEST_DATABASE_URL pointing to PostgreSQL (ubp_app role) to run.",
)


@pytest.fixture
async def crm_session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    try:
        yield factory
    finally:
        await engine.dispose()


@pytest.fixture
async def crm_client(
    crm_session_factory: async_sessionmaker[AsyncSession],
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
        async with crm_session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_settings] = lambda: settings

    async with crm_session_factory() as seed_session:
        await ensure_bootstrap_super_admin(
            seed_session,
            email="crm-admin@ubp-corp.com",
            password="CrmAdminPassword123!",
            full_name="CRM Super Admin",
        )
        await seed_session.commit()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


async def _login(client: AsyncClient, email: str, password: str) -> str:
    resp = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return str(resp.json()["data"]["access_token"])


async def test_crm_end_to_end_leads_conversion_pipelines_opportunities_activities_and_reassignment(
    crm_client: AsyncClient,
    crm_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    # 1. Auth guard
    assert (await crm_client.get("/api/v1/internal/crm/leads")).status_code == 401

    admin_token = await _login(crm_client, "crm-admin@ubp-corp.com", "CrmAdminPassword123!")
    headers = {"Authorization": f"Bearer {admin_token}"}

    # 2. Setup two companies + employees (2 in Co1, 1 in Co2)
    c1 = (
        await crm_client.post(
            "/api/v1/internal/organization/companies",
            headers=headers,
            json={"code": "CRM-CO1", "name": "CRM Co 1", "legal_name": "CRM Co 1 LLC"},
        )
    ).json()["data"]
    c2 = (
        await crm_client.post(
            "/api/v1/internal/organization/companies",
            headers=headers,
            json={"code": "CRM-CO2", "name": "CRM Co 2", "legal_name": "CRM Co 2 LLC"},
        )
    ).json()["data"]

    rep1 = (
        await crm_client.post(
            "/api/v1/internal/hr/employees",
            headers=headers,
            json={
                "company_id": c1["id"],
                "employee_number": "REP-001",
                "first_name": "Riya",
                "last_name": "Sales",
                "employment_status": "active",
            },
        )
    ).json()["data"]
    rep2 = (
        await crm_client.post(
            "/api/v1/internal/hr/employees",
            headers=headers,
            json={
                "company_id": c1["id"],
                "employee_number": "REP-002",
                "first_name": "Noah",
                "last_name": "Closer",
                "employment_status": "active",
            },
        )
    ).json()["data"]
    rep_other_co = (
        await crm_client.post(
            "/api/v1/internal/hr/employees",
            headers=headers,
            json={
                "company_id": c2["id"],
                "employee_number": "REP-001",
                "first_name": "Other",
                "last_name": "Rep",
                "employment_status": "active",
            },
        )
    ).json()["data"]

    # 3. Verify seeded global lead sources & add a custom company source
    sources = (
        await crm_client.get(
            "/api/v1/internal/crm/lead-sources", headers=headers, params={"company_id": c1["id"]}
        )
    ).json()["data"]
    source_codes = {s["code"] for s in sources}
    assert {"website", "referral", "social_media", "email", "other"} <= source_codes

    custom_src = (
        await crm_client.post(
            "/api/v1/internal/crm/lead-sources",
            headers=headers,
            json={"company_id": c1["id"], "code": "partner_expo", "name": "Partner Expo"},
        )
    ).json()["data"]

    # 4. Configure dynamic Sales Pipeline & Stages (NOT hardcoded)
    pipeline = (
        await crm_client.post(
            "/api/v1/internal/crm/pipelines",
            headers=headers,
            json={
                "company_id": c1["id"],
                "name": "Enterprise B2B Pipeline",
                "is_default": True,
            },
        )
    ).json()["data"]

    st_discovery = (
        await crm_client.post(
            f"/api/v1/internal/crm/pipelines/{pipeline['id']}/stages",
            headers=headers,
            json={
                "name": "Discovery",
                "stage_order": 1,
                "probability_percent": 20,
                "category": "open",
            },
        )
    ).json()["data"]
    st_negotiation = (
        await crm_client.post(
            f"/api/v1/internal/crm/pipelines/{pipeline['id']}/stages",
            headers=headers,
            json={
                "name": "Negotiation",
                "stage_order": 2,
                "probability_percent": 75,
                "category": "open",
            },
        )
    ).json()["data"]
    st_won = (
        await crm_client.post(
            f"/api/v1/internal/crm/pipelines/{pipeline['id']}/stages",
            headers=headers,
            json={
                "name": "Closed Won",
                "stage_order": 3,
                "probability_percent": 100,
                "category": "won",
            },
        )
    ).json()["data"]

    # 5. Create Lead + reject cross-company employee + assignment history + optimistic locking
    cross_emp_lead = await crm_client.post(
        "/api/v1/internal/crm/leads",
        headers=headers,
        json={
            "company_id": c1["id"],
            "lead_number": "LD-CROSS",
            "title": "Cross Co Attempt",
            "assigned_employee_id": rep_other_co["id"],
        },
    )
    assert cross_emp_lead.status_code == 400
    assert cross_emp_lead.json()["error"]["code"] == "CROSS_COMPANY_RELATIONSHIP"

    lead = (
        await crm_client.post(
            "/api/v1/internal/crm/leads",
            headers=headers,
            json={
                "company_id": c1["id"],
                "lead_number": "LD-1001",
                "title": "Global Retail AI Platform",
                "lead_type": "company",
                "contact_name": "Elena Vance",
                "contact_email": "elena@globalretail.com",
                "prospect_name": "Global Retail Corp",
                "source_id": custom_src["id"],
                "estimated_value": "50000.00",
                "assigned_employee_id": rep1["id"],
            },
        )
    ).json()["data"]

    # Reassign lead -> history preserves both entries
    reassigned = await crm_client.post(
        f"/api/v1/internal/crm/leads/{lead['id']}/assign",
        headers=headers,
        json={"assigned_employee_id": rep2["id"], "reason": "Enterprise specialist handoff"},
    )
    assert reassigned.status_code == 200
    hist = (
        await crm_client.get(
            f"/api/v1/internal/crm/leads/{lead['id']}/assignments", headers=headers
        )
    ).json()["data"]
    assert len(hist) == 2

    # Stale optimistic concurrency update -> 409
    assert (
        await crm_client.patch(
            f"/api/v1/internal/crm/leads/{lead['id']}",
            headers=headers,
            json={"rating": "hot", "expected_version": 1},
        )
    ).status_code == 409

    # 6. Controlled, Idempotent Lead Conversion (creates Prospect + Contact + Opportunity)
    conv1 = await crm_client.post(
        f"/api/v1/internal/crm/leads/{lead['id']}/convert",
        headers=headers,
        json={"idempotency_key": "conv-key-1001"},
    )
    assert conv1.status_code == 200, conv1.text
    c1_data = conv1.json()["data"]
    assert c1_data["idempotent_replay"] is False
    assert c1_data["prospect_id"]
    assert c1_data["contact_id"]
    assert c1_data["opportunity_id"]
    opp_id = c1_data["opportunity_id"]

    # Idempotent retry with same key -> returns identical IDs with idempotent_replay=True
    conv_replay = await crm_client.post(
        f"/api/v1/internal/crm/leads/{lead['id']}/convert",
        headers=headers,
        json={"idempotency_key": "conv-key-1001"},
    )
    assert conv_replay.status_code == 200
    assert conv_replay.json()["data"]["idempotent_replay"] is True
    assert conv_replay.json()["data"]["opportunity_id"] == opp_id

    # Duplicate conversion without matching key -> 409 Conflict
    conv_dup = await crm_client.post(
        f"/api/v1/internal/crm/leads/{lead['id']}/convert",
        headers=headers,
        json={"idempotency_key": "different-key"},
    )
    assert conv_dup.status_code == 409

    # 7. Opportunity derived weighted_value, stage transitions, close permission check, history
    opp_get = (
        await crm_client.get(f"/api/v1/internal/crm/opportunities/{opp_id}", headers=headers)
    ).json()["data"]
    assert opp_get["stage_id"] == st_discovery["id"]
    assert opp_get["weighted_value"] == "10000.00"  # 50000 * 20%

    # Advance stage to Negotiation (75% -> weighted 37500.00)
    adv = await crm_client.post(
        f"/api/v1/internal/crm/opportunities/{opp_id}/stage",
        headers=headers,
        json={"stage_id": st_negotiation["id"], "reason": "Security review passed"},
    )
    assert adv.status_code == 200
    assert adv.json()["data"]["weighted_value"] == "37500.00"

    # Restricted user with crm:opportunities:update ONLY cannot close deal -> 403
    no_close_role = (
        await crm_client.post(
            "/api/v1/internal/roles",
            headers=headers,
            json={
                "code": "sales_no_close",
                "name": "Sales Rep No Close",
                "scope": "internal",
                "permission_codes": ["crm:opportunities:update"],
            },
        )
    ).json()["data"]
    await crm_client.post(
        "/api/v1/internal/users",
        headers=headers,
        json={
            "email": "noclose@ubp-corp.com",
            "full_name": "No Close Rep",
            "password": "NoClosePassword123!",
            "account_type": "internal",
            "role_ids": [no_close_role["id"]],
        },
    )
    no_close_token = await _login(crm_client, "noclose@ubp-corp.com", "NoClosePassword123!")
    assert (
        await crm_client.post(
            f"/api/v1/internal/crm/opportunities/{opp_id}/stage",
            headers={"Authorization": f"Bearer {no_close_token}"},
            json={"stage_id": st_won["id"], "reason": "Attempt close"},
        )
    ).status_code == 403

    # 8. Activities: overdue follow-up & completion
    overdue_act = (
        await crm_client.post(
            "/api/v1/internal/crm/activities",
            headers=headers,
            json={
                "company_id": c1["id"],
                "activity_type": "follow_up",
                "subject": "Follow up on MSA redlines",
                "due_date": (date.today() - timedelta(days=2)).isoformat(),
                "assigned_employee_id": rep2["id"],
                "opportunity_id": opp_id,
            },
        )
    ).json()["data"]

    overdue_list = (
        await crm_client.get(
            "/api/v1/internal/crm/activities",
            headers=headers,
            params={"company_id": c1["id"], "overdue_only": "true"},
        )
    ).json()["data"]
    assert len(overdue_list) == 1

    # 9. HR Termination + CRM Workload Reassignment Integration
    open_lead2 = (
        await crm_client.post(
            "/api/v1/internal/crm/leads",
            headers=headers,
            json={
                "company_id": c1["id"],
                "lead_number": "LD-1002",
                "title": "Mid-market SaaS",
                "assigned_employee_id": rep2["id"],
            },
        )
    ).json()["data"]

    # Terminate rep2 in HR, then reassign rep2's open CRM workload to rep1
    assert (
        await crm_client.post(
            f"/api/v1/internal/hr/employees/{rep2['id']}/terminate",
            headers=headers,
            json={"reason": "Left company", "revoke_user_access": False},
        )
    ).status_code == 200

    # Assigning a new lead to terminated rep2 must fail (400 INELIGIBLE_EMPLOYEE)
    assert (
        await crm_client.post(
            f"/api/v1/internal/crm/leads/{open_lead2['id']}/assign",
            headers=headers,
            json={"assigned_employee_id": rep2["id"], "reason": "Should fail"},
        )
    ).status_code == 400

    reassign_resp = await crm_client.post(
        "/api/v1/internal/crm/employees/reassign-workload",
        headers=headers,
        json={
            "company_id": c1["id"],
            "from_employee_id": rep2["id"],
            "to_employee_id": rep1["id"],
            "reason": "Rep2 offboarding handover",
        },
    )
    assert reassign_resp.status_code == 200
    assert reassign_resp.json()["data"] == {
        "reassigned_leads": 1,
        "reassigned_opportunities": 1,
        "reassigned_activities": 1,
    }

    # Complete activity & close opportunity as Won; verify summary + history + audit logs
    assert (
        await crm_client.patch(
            f"/api/v1/internal/crm/activities/{overdue_act['id']}",
            headers=headers,
            json={"status": "completed", "outcome": "MSA signed"},
        )
    ).status_code == 200

    summary_open = (
        await crm_client.get(f"/api/v1/internal/crm/companies/{c1['id']}/summary", headers=headers)
    ).json()["data"]
    assert summary_open["open_opportunities"] == 1
    assert summary_open["total_pipeline_value"] == "50000.00"
    assert summary_open["weighted_pipeline_value"] == "37500.00"
    assert summary_open["overdue_activities"] == 0

    won = await crm_client.post(
        f"/api/v1/internal/crm/opportunities/{opp_id}/stage",
        headers=headers,
        json={"stage_id": st_won["id"], "reason": "Contract countersigned"},
    )
    assert won.status_code == 200
    assert won.json()["data"]["status"] == "won"

    opp_hist = (
        await crm_client.get(
            f"/api/v1/internal/crm/opportunities/{opp_id}/history", headers=headers
        )
    ).json()["data"]
    assert len(opp_hist) == 3

    async with crm_session_factory() as verify_session:
        actions = set(
            (
                await verify_session.execute(
                    select(AuditLog.action).where(AuditLog.action.like("crm.%"))
                )
            )
            .scalars()
            .all()
        )
        assert {
            "crm.lead.created",
            "crm.lead.assigned",
            "crm.lead.converted",
            "crm.pipeline.created",
            "crm.opportunity.stage_changed",
            "crm.opportunity.closed_won",
            "crm.employee.workload_reassigned",
        } <= actions
