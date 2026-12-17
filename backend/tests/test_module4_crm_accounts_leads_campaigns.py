"""Module 4 CRM integration tests: Accounts, Contacts, Leads, Scoring, Campaigns & Territories."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.core.security import hash_password
from app.infrastructure import redis as redis_infra
from app.infrastructure.database import dispose_db_engine, init_db_engine
from app.infrastructure.redis import close_redis_client
from app.main import create_app
from app.modules.identity.models import Role, User, UserRole
from app.modules.identity.seeder import (
    ensure_bootstrap_super_admin,
    seed_permissions_and_internal_roles,
)

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")
TEST_ADMIN_DATABASE_URL = os.getenv("TEST_ADMIN_DATABASE_URL")
TEST_REDIS_URL = os.getenv("TEST_REDIS_URL", "redis://127.0.0.1:6379/0")


def _requires_pg_and_redis() -> tuple[str, str]:
    if not TEST_DATABASE_URL or not TEST_ADMIN_DATABASE_URL:
        pytest.skip("Set TEST_DATABASE_URL and TEST_ADMIN_DATABASE_URL to run live PG/Redis tests.")
    assert TEST_DATABASE_URL is not None
    assert TEST_REDIS_URL is not None
    return TEST_DATABASE_URL, TEST_REDIS_URL


@pytest.fixture
async def m4_session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    db_url, _ = _requires_pg_and_redis()
    engine = create_async_engine(db_url, echo=False)
    factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with factory() as session, session.begin():
        await seed_permissions_and_internal_roles(session)
        await ensure_bootstrap_super_admin(
            session,
            email="m4-admin@ubp-corp.com",
            password="M4AdminPassword!123",
            full_name="Module4 CRM Admin",
        )
        # Create a restricted internal user WITHOUT crm:contacts:sensitive_read
        limited = (
            await session.execute(
                text("SELECT id FROM core.users WHERE email = 'm4-limited@ubp-corp.com'")
            )
        ).scalar_one_or_none()
        if limited is None:
            u = User(
                email="m4-limited@ubp-corp.com",
                password_hash=hash_password("M4LimitedPass!123"),
                full_name="Module4 Limited Rep",
                account_type="internal",
                status="active",
                email_verified=True,
            )
            session.add(u)
            await session.flush()
            role = (
                await session.execute(
                    text("SELECT id FROM core.roles WHERE code = 'm4_basic_viewer'")
                )
            ).scalar_one_or_none()
            if role is None:
                r_new = Role(
                    code="m4_basic_viewer",
                    name="M4 Basic Viewer",
                    description="Test role without sensitive PII or financial read",
                    scope="internal",
                    is_system=False,
                )
                session.add(r_new)
                await session.flush()
                role = r_new.id
            session.add(UserRole(user_id=u.id, role_id=role, tenant_id=None))
    yield factory
    await engine.dispose()


@pytest.fixture
async def m4_client(
    m4_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncClient]:
    db_url, redis_url = _requires_pg_and_redis()
    settings = Settings(
        app_env="test",
        database_url=db_url,
        redis_url=redis_url,
        jwt_secret_key="test-secret-key-for-module4-crm-32-bytes-min",
        log_format="console",
        rate_limit_enabled=True,
    )
    redis_infra._redis_client = None
    init_db_engine(settings)
    app = create_app(settings)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
    await close_redis_client()
    await dispose_db_engine()


async def _login(client: AsyncClient, email: str, password: str) -> dict[str, str]:
    resp = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    token = resp.json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_accounts_contacts_hierarchy_pii_and_merges(
    m4_client: AsyncClient,
) -> None:
    admin_h = await _login(m4_client, "m4-admin@ubp-corp.com", "M4AdminPassword!123")
    rep_h = await _login(m4_client, "m4-limited@ubp-corp.com", "M4LimitedPass!123")

    code = f"M4A-{uuid4().hex[:6].upper()}"
    c1 = (
        await m4_client.post(
            "/api/v1/internal/organization/companies",
            headers=admin_h,
            json={"name": "M4 Alpha Corp", "legal_name": "M4 Alpha Corp LLC", "code": code},
        )
    ).json()["data"]

    e1 = (
        await m4_client.post(
            "/api/v1/internal/hr/employees",
            headers=admin_h,
            json={
                "company_id": c1["id"],
                "employee_number": f"EMP-{uuid4().hex[:5]}",
                "first_name": "Alice",
                "last_name": "Account",
                "employment_status": "active",
            },
        )
    ).json()["data"]

    # Create parent & child prospect accounts
    parent = await m4_client.post(
        "/api/v1/internal/crm/prospects",
        headers=admin_h,
        json={
            "company_id": c1["id"],
            "name": "Global Parent Holdings",
            "industry": "Technology",
            "account_tier": "enterprise",
        },
    )
    assert parent.status_code == 201, parent.text
    parent_id = parent.json()["data"]["id"]

    child = await m4_client.post(
        "/api/v1/internal/crm/prospects",
        headers=admin_h,
        json={
            "company_id": c1["id"],
            "name": "Regional Subsidiary Ltd",
            "parent_prospect_id": parent_id,
        },
    )
    assert child.status_code == 201, child.text
    child_id = child.json()["data"]["id"]

    # Prevent hierarchy cycle: parent cannot have child as parent
    cycle_resp = await m4_client.patch(
        f"/api/v1/internal/crm/prospects/{parent_id}",
        headers=admin_h,
        json={"parent_prospect_id": child_id, "version": 1},
    )
    assert cycle_resp.status_code in (400, 409, 422), cycle_resp.text

    # Account team & account note
    team_resp = await m4_client.post(
        f"/api/v1/internal/crm/prospects/{parent_id}/team",
        headers=admin_h,
        json={"employee_id": e1["id"], "team_role": "executive_sponsor", "access_level": "owner"},
    )
    assert team_resp.status_code == 201, team_resp.text

    note_resp = await m4_client.post(
        f"/api/v1/internal/crm/prospects/{child_id}/notes",
        headers=admin_h,
        json={"title": "Q1 Renewal", "body": "Discuss multi-year expansion", "is_pinned": True},
    )
    assert note_resp.status_code == 201, note_resp.text

    # Create 2 contacts: one on child, one on parent
    c_src = (
        await m4_client.post(
            "/api/v1/internal/crm/contacts",
            headers=admin_h,
            json={
                "company_id": c1["id"],
                "prospect_id": child_id,
                "first_name": "Bob",
                "last_name": "Buyer",
                "email": f"bob.{uuid4().hex[:6]}@example.com",
                "phone": "+1-555-0101",
                "decision_authority": "decision_maker",
                "sensitive_metadata": {"tax_id": "SENSITIVE-999"},
            },
        )
    ).json()["data"]
    c_tgt = (
        await m4_client.post(
            "/api/v1/internal/crm/contacts",
            headers=admin_h,
            json={
                "company_id": c1["id"],
                "prospect_id": parent_id,
                "first_name": "Clara",
                "last_name": "Champion",
                "email": f"clara.{uuid4().hex[:6]}@example.com",
            },
        )
    ).json()["data"]

    # Sensitive PII endpoint gated by crm:contacts:sensitive_read
    sens_ok = await m4_client.get(
        f"/api/v1/internal/crm/contacts/{c_src['id']}/sensitive", headers=admin_h
    )
    assert sens_ok.status_code == 200, sens_ok.text
    assert sens_ok.json()["data"]["sensitive_metadata"]["tax_id"] == "SENSITIVE-999"

    sens_denied = await m4_client.get(
        f"/api/v1/internal/crm/contacts/{c_src['id']}/sensitive", headers=rep_h
    )
    assert sens_denied.status_code == 403, sens_denied.text

    # Contact relationship
    rel_resp = await m4_client.post(
        f"/api/v1/internal/crm/contacts/{c_src['id']}/relationships",
        headers=admin_h,
        json={"related_contact_id": c_tgt["id"], "relationship_type": "reports_to"},
    )
    assert rel_resp.status_code == 201, rel_resp.text

    # Merge child account into parent account
    merge_acct = await m4_client.post(
        "/api/v1/internal/crm/prospects/merge",
        headers=admin_h,
        json={
            "source_prospect_id": child_id,
            "target_prospect_id": parent_id,
            "reason": "Consolidate subsidiary",
        },
    )
    assert merge_acct.status_code == 200, merge_acct.text

    # Contact c_src now points to parent_id; merge c_src into c_tgt
    c_src_after = (
        await m4_client.get(f"/api/v1/internal/crm/contacts/{c_src['id']}", headers=admin_h)
    ).json()["data"]
    assert c_src_after["prospect_id"] == parent_id

    merge_contact = await m4_client.post(
        "/api/v1/internal/crm/contacts/merge",
        headers=admin_h,
        json={
            "source_contact_id": c_src["id"],
            "target_contact_id": c_tgt["id"],
            "reason": "Duplicate record",
        },
    )
    assert merge_contact.status_code == 200, merge_contact.text


@pytest.mark.asyncio
async def test_public_lead_capture_rate_limit_scoring_assignment_campaigns_territories(
    m4_client: AsyncClient,
) -> None:
    admin_h = await _login(m4_client, "m4-admin@ubp-corp.com", "M4AdminPassword!123")
    code = f"M4B-{uuid4().hex[:6].upper()}"
    c1 = (
        await m4_client.post(
            "/api/v1/internal/organization/companies",
            headers=admin_h,
            json={"name": "M4 Beta Corp", "legal_name": "M4 Beta Corp LLC", "code": code},
        )
    ).json()["data"]

    rep1 = (
        await m4_client.post(
            "/api/v1/internal/hr/employees",
            headers=admin_h,
            json={
                "company_id": c1["id"],
                "employee_number": f"R1-{uuid4().hex[:5]}",
                "first_name": "Rep",
                "last_name": "One",
                "employment_status": "active",
            },
        )
    ).json()["data"]
    rep2 = (
        await m4_client.post(
            "/api/v1/internal/hr/employees",
            headers=admin_h,
            json={
                "company_id": c1["id"],
                "employee_number": f"R2-{uuid4().hex[:5]}",
                "first_name": "Rep",
                "last_name": "Two",
                "employment_status": "active",
            },
        )
    ).json()["data"]

    # Public lead capture (returns ONLY lead_number + captured=true) & live Redis 429 burst check
    captured_numbers: list[str] = []
    got_429 = False
    for i in range(15):
        r = await m4_client.post(
            "/api/v1/public/crm/leads/capture",
            json={
                "company_code": code,
                "title": f"Inbound Inquiry {i}",
                "contact_name": "Prospect User",
                "contact_email": f"inbound{i}.{uuid4().hex[:5]}@example.com",
                "prospect_name": "Inbound Co",
                "source_code": "website",
            },
        )
        if r.status_code == 429:
            got_429 = True
            assert "Retry-After" in r.headers
            break
        assert r.status_code == 201, r.text
        data = r.json()["data"]
        assert set(data.keys()) == {"lead_number", "captured"}
        assert data["captured"] is True
        captured_numbers.append(data["lead_number"])
    assert len(captured_numbers) >= 2
    assert got_429 is True

    # Create two leads via internal API for scoring, assignment, disqualify/reengage & merge
    l1 = (
        await m4_client.post(
            "/api/v1/internal/crm/leads",
            headers=admin_h,
            json={
                "company_id": c1["id"],
                "lead_number": f"LD1-{uuid4().hex[:6].upper()}",
                "title": "Enterprise SaaS Evaluation",
                "contact_name": "Dana Lead",
                "contact_email": f"dana.{uuid4().hex[:5]}@acme.io",
                "industry": "FinTech",
                "estimated_value": "50000.00",
                "currency": "USD",
            },
        )
    ).json()["data"]
    l2 = (
        await m4_client.post(
            "/api/v1/internal/crm/leads",
            headers=admin_h,
            json={
                "company_id": c1["id"],
                "lead_number": f"LD2-{uuid4().hex[:6].upper()}",
                "title": "Duplicate Inquiry",
                "contact_name": "Dana Duplicate",
                "contact_email": f"dana2.{uuid4().hex[:5]}@acme.io",
            },
        )
    ).json()["data"]

    # Scoring rule + auto-qualification threshold
    rule_resp = await m4_client.post(
        "/api/v1/internal/crm/scoring/rules",
        headers=admin_h,
        json={
            "company_id": c1["id"],
            "code": f"FINTECH-{uuid4().hex[:4]}",
            "name": "FinTech Fit",
            "category": "company_fit",
            "field_name": "industry",
            "operator": "equals",
            "expected_value": "FinTech",
            "points_delta": 65,
            "qualification_threshold": 60,
        },
    )
    assert rule_resp.status_code == 201, rule_resp.text

    eval_resp = await m4_client.post(
        f"/api/v1/internal/crm/leads/{l1['id']}/score/evaluate", headers=admin_h
    )
    assert eval_resp.status_code == 200, eval_resp.text
    assert eval_resp.json()["data"]["lead_score"] >= 65
    assert eval_resp.json()["data"]["qualification_status"] == "qualified"

    adj_resp = await m4_client.post(
        f"/api/v1/internal/crm/leads/{l1['id']}/score/adjust",
        headers=admin_h,
        json={"delta": 10, "reason": "Requested demo"},
    )
    assert adj_resp.status_code == 200, adj_resp.text
    assert adj_resp.json()["data"]["lead_score"] >= 75

    hist_resp = await m4_client.get(
        f"/api/v1/internal/crm/leads/{l1['id']}/score-history", headers=admin_h
    )
    assert hist_resp.status_code == 200
    assert len(hist_resp.json()["data"]) >= 2

    # Round-robin assignment rule
    ar_resp = await m4_client.post(
        "/api/v1/internal/crm/assignment-rules",
        headers=admin_h,
        json={
            "company_id": c1["id"],
            "code": f"RR-{uuid4().hex[:4]}",
            "name": "Standard Round Robin",
            "assignment_mode": "round_robin",
            "candidate_employee_ids": [rep1["id"], rep2["id"]],
            "priority_order": 1,
        },
    )
    assert ar_resp.status_code == 201, ar_resp.text

    a1 = await m4_client.post(f"/api/v1/internal/crm/leads/{l1['id']}/auto-assign", headers=admin_h)
    a2 = await m4_client.post(f"/api/v1/internal/crm/leads/{l2['id']}/auto-assign", headers=admin_h)
    assert a1.status_code == 200 and a2.status_code == 200
    assert a1.json()["data"]["assigned_employee_id"] != a2.json()["data"]["assigned_employee_id"]

    # Disqualify & reengage l2, then merge l2 into l1
    dq = await m4_client.post(
        f"/api/v1/internal/crm/leads/{l2['id']}/disqualify",
        headers=admin_h,
        json={"status": "unqualified", "reason": "No budget right now", "is_lost": False},
    )
    assert dq.status_code == 200
    assert dq.json()["data"]["status"] == "unqualified"

    reeng = await m4_client.post(f"/api/v1/internal/crm/leads/{l2['id']}/reengage", headers=admin_h)
    assert reeng.status_code == 200
    assert reeng.json()["data"]["status"] == "contacted"

    m_lead = await m4_client.post(
        "/api/v1/internal/crm/leads/merge",
        headers=admin_h,
        json={"source_lead_id": l2["id"], "target_lead_id": l1["id"], "reason": "Same deal"},
    )
    assert m_lead.status_code == 200

    # Campaigns & multi-touch attribution
    camp = await m4_client.post(
        "/api/v1/internal/crm/campaigns",
        headers=admin_h,
        json={
            "company_id": c1["id"],
            "code": f"CAMP-{uuid4().hex[:5]}",
            "name": "Q2 Webinar",
            "campaign_type": "webinar",
            "budget_amount": "5000.00",
            "actual_cost": "2000.00",
            "currency": "USD",
            "start_date": str(date.today()),
        },
    )
    assert camp.status_code == 201, camp.text
    camp_id = camp.json()["data"]["id"]

    cm = await m4_client.post(
        f"/api/v1/internal/crm/campaigns/{camp_id}/members",
        headers=admin_h,
        json={"lead_id": l1["id"], "response_status": "responded"},
    )
    assert cm.status_code == 201

    attr = await m4_client.post(
        "/api/v1/internal/crm/campaigns/attributions",
        headers=admin_h,
        json={
            "campaign_id": camp_id,
            "lead_id": l1["id"],
            "attribution_model": "multi_touch",
            "touch_weight": "0.5000",
        },
    )
    assert attr.status_code == 201

    roi = await m4_client.get(f"/api/v1/internal/crm/campaigns/{camp_id}/roi", headers=admin_h)
    assert roi.status_code == 200
    assert Decimal(str(roi.json()["data"]["actual_cost"])) == Decimal("2000.00")

    # Territories (hierarchy + cycle prevention) & Sales Teams
    t_parent = await m4_client.post(
        "/api/v1/internal/crm/territories",
        headers=admin_h,
        json={
            "company_id": c1["id"],
            "code": f"NA-{uuid4().hex[:4]}",
            "name": "North America",
            "territory_type": "geographic",
        },
    )
    assert t_parent.status_code == 201
    tp_id = t_parent.json()["data"]["id"]

    t_child = await m4_client.post(
        "/api/v1/internal/crm/territories",
        headers=admin_h,
        json={
            "company_id": c1["id"],
            "parent_territory_id": tp_id,
            "code": f"USW-{uuid4().hex[:4]}",
            "name": "US West",
        },
    )
    assert t_child.status_code == 201

    t_assign = await m4_client.post(
        f"/api/v1/internal/crm/territories/{tp_id}/assign",
        headers=admin_h,
        json={"employee_id": rep1["id"], "role_label": "director"},
    )
    assert t_assign.status_code == 201

    st = await m4_client.post(
        "/api/v1/internal/crm/sales-teams",
        headers=admin_h,
        json={
            "company_id": c1["id"],
            "territory_id": tp_id,
            "code": f"ENT-{uuid4().hex[:4]}",
            "name": "Enterprise Pod",
            "leader_employee_id": rep1["id"],
        },
    )
    assert st.status_code == 201
    st_id = st.json()["data"]["id"]

    stm = await m4_client.post(
        f"/api/v1/internal/crm/sales-teams/{st_id}/members",
        headers=admin_h,
        json={"employee_id": rep2["id"], "member_role": "ae"},
    )
    assert stm.status_code == 201
