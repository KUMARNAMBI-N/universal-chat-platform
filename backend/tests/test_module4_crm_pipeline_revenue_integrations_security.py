"""Module 4 Internal CRM integration tests: Pipeline, Revenue, FX, Comms, Celery & RLS."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.core.security import hash_password
from app.core.tenant_context import apply_tenant_rls_context
from app.infrastructure import redis as redis_infra
from app.infrastructure.database import dispose_db_engine, init_db_engine
from app.infrastructure.redis import close_redis_client
from app.main import create_app
from app.modules.crm.tasks import _run_score_decay_and_stalled_alerts, _run_sequence_steps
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
async def m4_rev_session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    db_url, _ = _requires_pg_and_redis()
    engine = create_async_engine(db_url, echo=False)
    factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with factory() as session, session.begin():
        await seed_permissions_and_internal_roles(session)
        await ensure_bootstrap_super_admin(
            session,
            email="m4-rev-admin@ubp-corp.com",
            password="M4RevAdminPass!123",
            full_name="Module4 Revenue Admin",
        )
        limited = (
            await session.execute(
                text("SELECT id FROM core.users WHERE email = 'm4-rev-limited@ubp-corp.com'")
            )
        ).scalar_one_or_none()
        if limited is None:
            u = User(
                email="m4-rev-limited@ubp-corp.com",
                password_hash=hash_password("M4RevLimited!123"),
                full_name="Module4 Rev Limited",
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
async def m4_rev_client(
    m4_rev_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncClient]:
    db_url, redis_url = _requires_pg_and_redis()
    settings = Settings(
        app_env="test",
        database_url=db_url,
        redis_url=redis_url,
        jwt_secret_key="test-secret-key-for-module4-rev-32-bytes-min",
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
    return {"Authorization": f"Bearer {resp.json()['data']['access_token']}"}


@pytest.mark.asyncio
async def test_pipeline_opportunities_fx_and_normalized_summary(
    m4_rev_client: AsyncClient,
) -> None:
    admin_h = await _login(m4_rev_client, "m4-rev-admin@ubp-corp.com", "M4RevAdminPass!123")
    code = f"M4R-{uuid4().hex[:6].upper()}"
    c1 = (
        await m4_rev_client.post(
            "/api/v1/internal/organization/companies",
            headers=admin_h,
            json={"name": "M4 Revenue Corp", "legal_name": "M4 Revenue Corp LLC", "code": code},
        )
    ).json()["data"]

    rep1 = (
        await m4_rev_client.post(
            "/api/v1/internal/hr/employees",
            headers=admin_h,
            json={
                "company_id": c1["id"],
                "employee_number": f"REV1-{uuid4().hex[:5]}",
                "first_name": "Sam",
                "last_name": "Closer",
                "employment_status": "active",
            },
        )
    ).json()["data"]
    rep2 = (
        await m4_rev_client.post(
            "/api/v1/internal/hr/employees",
            headers=admin_h,
            json={
                "company_id": c1["id"],
                "employee_number": f"REV2-{uuid4().hex[:5]}",
                "first_name": "Mia",
                "last_name": "Overlay",
                "employment_status": "active",
            },
        )
    ).json()["data"]

    # Pipeline + stages (with required_fields on Won stage) + clone
    pipe = (
        await m4_rev_client.post(
            "/api/v1/internal/crm/pipelines",
            headers=admin_h,
            json={"company_id": c1["id"], "name": "Enterprise Deals", "is_default": True},
        )
    ).json()["data"]
    st_open = (
        await m4_rev_client.post(
            f"/api/v1/internal/crm/pipelines/{pipe['id']}/stages",
            headers=admin_h,
            json={
                "name": "Discovery",
                "stage_order": 1,
                "probability_percent": 25,
                "category": "open",
            },
        )
    ).json()["data"]
    st_won = (
        await m4_rev_client.post(
            f"/api/v1/internal/crm/pipelines/{pipe['id']}/stages",
            headers=admin_h,
            json={
                "name": "Closed Won",
                "stage_order": 2,
                "probability_percent": 100,
                "category": "won",
                "required_fields": ["expected_close_date"],
            },
        )
    ).json()["data"]

    cloned_pipe = await m4_rev_client.post(
        f"/api/v1/internal/crm/pipelines/{pipe['id']}/clone",
        headers=admin_h,
        json={"new_name": "Enterprise Deals v2"},
    )
    assert cloned_pipe.status_code == 200, cloned_pipe.text

    # Create prospect & EUR opportunity without FX rate first -> summary must fail explicitly
    prospect = (
        await m4_rev_client.post(
            "/api/v1/internal/crm/prospects",
            headers=admin_h,
            json={"company_id": c1["id"], "name": "EuroTech GmbH"},
        )
    ).json()["data"]

    opp_eur = (
        await m4_rev_client.post(
            "/api/v1/internal/crm/opportunities",
            headers=admin_h,
            json={
                "company_id": c1["id"],
                "opportunity_number": f"OPP-{uuid4().hex[:6].upper()}",
                "title": "EU Expansion",
                "prospect_id": prospect["id"],
                "pipeline_id": pipe["id"],
                "stage_id": st_open["id"],
                "owner_employee_id": rep1["id"],
                "estimated_value": "10000.00",
                "currency": "EUR",
            },
        )
    ).json()["data"]

    missing_fx = await m4_rev_client.get(
        f"/api/v1/internal/crm/companies/{c1['id']}/summary", headers=admin_h
    )
    assert missing_fx.status_code in (400, 422), missing_fx.text
    assert "MISSING_EXCHANGE_RATE" in missing_fx.text

    # Fetch FX rate via ControlledTestExchangeRateProvider
    fx_fetch = await m4_rev_client.post(
        "/api/v1/internal/crm/exchange-rates/fetch",
        headers=admin_h,
        params={
            "company_id": c1["id"],
            "from_currency": "EUR",
            "to_currency": "USD",
            "rate_date": str(date.today()),
        },
    )
    assert fx_fetch.status_code == 201, fx_fetch.text

    summary_ok = await m4_rev_client.get(
        f"/api/v1/internal/crm/companies/{c1['id']}/summary", headers=admin_h
    )
    assert summary_ok.status_code == 200, summary_ok.text
    assert summary_ok.json()["data"]["base_currency"] == "USD"
    assert Decimal(str(summary_ok.json()["data"]["total_pipeline_value"])) > Decimal("10000.00")

    # Line items (M7 boundary) + commercial link (M8 boundary) + splits (<=100%)
    li = await m4_rev_client.post(
        f"/api/v1/internal/crm/opportunities/{opp_eur['id']}/line-items",
        headers=admin_h,
        json={
            "item_type": "service",
            "external_item_id": str(uuid4()),
            "item_code": "SVC-PRO",
            "item_name": "Enterprise Implementation",
            "quantity": "2.00",
            "unit_price": "5000.00",
            "currency": "EUR",
            "sync_opportunity_amount": True,
        },
    )
    assert li.status_code == 201, li.text

    clink = await m4_rev_client.post(
        f"/api/v1/internal/crm/opportunities/{opp_eur['id']}/commercial-links",
        headers=admin_h,
        json={
            "doc_type": "quote",
            "external_doc_id": str(uuid4()),
            "doc_reference": "QT-2026-001",
            "commercial_value": "10000.00",
            "currency": "EUR",
        },
    )
    assert clink.status_code == 201, clink.text

    s1 = await m4_rev_client.post(
        f"/api/v1/internal/crm/opportunities/{opp_eur['id']}/splits",
        headers=admin_h,
        json={"employee_id": rep1["id"], "split_percent": "80.00", "split_type": "revenue"},
    )
    assert s1.status_code == 201
    s_over = await m4_rev_client.post(
        f"/api/v1/internal/crm/opportunities/{opp_eur['id']}/splits",
        headers=admin_h,
        json={"employee_id": rep2["id"], "split_percent": "30.00", "split_type": "revenue"},
    )
    assert s_over.status_code in (400, 409, 422), s_over.text

    # Stage transition to Won fails when expected_close_date is missing, succeeds after setting it
    fail_won = await m4_rev_client.post(
        f"/api/v1/internal/crm/opportunities/{opp_eur['id']}/stage",
        headers=admin_h,
        json={"stage_id": st_won["id"], "reason": "Attempt close", "expected_version": 2},
    )
    assert fail_won.status_code in (400, 422), fail_won.text

    upd = await m4_rev_client.patch(
        f"/api/v1/internal/crm/opportunities/{opp_eur['id']}",
        headers=admin_h,
        json={"expected_close_date": str(date.today()), "expected_version": 2},
    )
    assert upd.status_code == 200

    ok_won = await m4_rev_client.post(
        f"/api/v1/internal/crm/opportunities/{opp_eur['id']}/stage",
        headers=admin_h,
        json={
            "stage_id": st_won["id"],
            "reason": "Contract signed",
            "expected_version": 3,
            "win_loss_reason": "Signed MSA",
        },
    )
    assert ok_won.status_code == 200, ok_won.text
    assert ok_won.json()["data"]["status"] == "won"

    # Clone & merge second opportunity
    opp_clone = await m4_rev_client.post(
        f"/api/v1/internal/crm/opportunities/{opp_eur['id']}/clone",
        headers=admin_h,
        params={"new_number": f"CLONE-{uuid4().hex[:6].upper()}"},
    )
    assert opp_clone.status_code == 201, opp_clone.text
    opp2_id = opp_clone.json()["data"]["id"]

    m_opp = await m4_rev_client.post(
        "/api/v1/internal/crm/opportunities/merge",
        headers=admin_h,
        json={
            "source_opportunity_id": opp2_id,
            "target_opportunity_id": opp_eur["id"],
            "reason": "Duplicate renewal",
        },
    )
    assert m_opp.status_code == 200

    stalled = await m4_rev_client.get(
        "/api/v1/internal/crm/opportunities/stalled",
        headers=admin_h,
        params={"company_id": c1["id"]},
    )
    assert stalled.status_code == 200


@pytest.mark.asyncio
async def test_comms_calendar_targets_forecasts_commissions_sequences_data_celery_and_rls(
    m4_rev_client: AsyncClient,
    m4_rev_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    admin_h = await _login(m4_rev_client, "m4-rev-admin@ubp-corp.com", "M4RevAdminPass!123")
    rep_h = await _login(m4_rev_client, "m4-rev-limited@ubp-corp.com", "M4RevLimited!123")

    code = f"M4I-{uuid4().hex[:6].upper()}"
    c1 = (
        await m4_rev_client.post(
            "/api/v1/internal/organization/companies",
            headers=admin_h,
            json={
                "name": "M4 Integrations Corp",
                "legal_name": "M4 Integrations Corp LLC",
                "code": code,
            },
        )
    ).json()["data"]

    rep1 = (
        await m4_rev_client.post(
            "/api/v1/internal/hr/employees",
            headers=admin_h,
            json={
                "company_id": c1["id"],
                "employee_number": f"INT1-{uuid4().hex[:5]}",
                "first_name": "Elena",
                "last_name": "Quota",
                "employment_status": "active",
            },
        )
    ).json()["data"]

    # Email template + outbound outbox enqueue + suppression + bounce
    tpl = await m4_rev_client.post(
        "/api/v1/internal/crm/emails/templates",
        headers=admin_h,
        json={
            "company_id": c1["id"],
            "code": f"WELCOME-{uuid4().hex[:4]}",
            "name": "Intro Email",
            "subject_template": "Hello {{name}}",
            "body_html": "<p>Hi {{name}}</p>",
            "body_text": "Hi {{name}}",
        },
    )
    assert tpl.status_code == 201
    tpl_data = tpl.json()["data"]

    target_email = f"buyer.{uuid4().hex[:5]}@client.io"
    sent = await m4_rev_client.post(
        "/api/v1/internal/crm/emails/send",
        headers=admin_h,
        json={
            "company_id": c1["id"],
            "to_email": target_email,
            "template_code": tpl_data["code"],
            "variables": {"name": "Jordan"},
        },
    )
    assert sent.status_code == 200, sent.text
    assert sent.json()["data"]["outbox_event_id"] is not None

    # Suppress email -> subsequent send & sequence enrollment must be blocked
    sup = await m4_rev_client.post(
        "/api/v1/internal/crm/emails/suppress",
        headers=admin_h,
        json={"company_id": c1["id"], "email": target_email, "reason": "unsubscribed"},
    )
    assert sup.status_code == 201

    blocked_send = await m4_rev_client.post(
        "/api/v1/internal/crm/emails/send",
        headers=admin_h,
        json={
            "company_id": c1["id"],
            "to_email": target_email,
            "subject": "Follow up",
            "body_text": "Should be blocked",
        },
    )
    assert blocked_send.status_code in (400, 409, 422), blocked_send.text

    # Calendar connect + sync + conflict rejection + disconnect
    cal = await m4_rev_client.post(
        "/api/v1/internal/crm/calendar/connections",
        headers=admin_h,
        json={
            "company_id": c1["id"],
            "employee_id": rep1["id"],
            "provider": "controlled_test",
            "account_email": "elena@ubp-corp.com",
            "access_token": "oauth-secret-token-value",
        },
    )
    assert cal.status_code == 200, cal.text
    cal_id = cal.json()["data"]["id"]

    t0 = datetime.now(UTC) + timedelta(hours=2)
    t1 = t0 + timedelta(hours=1)
    ev1 = await m4_rev_client.post(
        "/api/v1/internal/crm/calendar/events",
        headers=admin_h,
        json={
            "connection_id": cal_id,
            "title": "Discovery Call",
            "start_time": t0.isoformat(),
            "end_time": t1.isoformat(),
        },
    )
    assert ev1.status_code == 200, ev1.text

    ev_conflict = await m4_rev_client.post(
        "/api/v1/internal/crm/calendar/events",
        headers=admin_h,
        json={
            "connection_id": cal_id,
            "title": "Overlapping Call",
            "start_time": (t0 + timedelta(minutes=15)).isoformat(),
            "end_time": (t1 + timedelta(minutes=15)).isoformat(),
        },
    )
    assert ev_conflict.status_code == 409, ev_conflict.text

    disc = await m4_rev_client.post(
        f"/api/v1/internal/crm/calendar/connections/{cal_id}/disconnect", headers=admin_h
    )
    assert disc.status_code == 200
    assert disc.json()["data"]["status"] == "disconnected"

    # Sales target, forecast snapshot, commission plan/period/calculate/finalize
    today = date.today()
    tgt = await m4_rev_client.post(
        "/api/v1/internal/crm/targets",
        headers=admin_h,
        json={
            "company_id": c1["id"],
            "target_scope": "employee",
            "employee_id": rep1["id"],
            "period_type": "quarterly",
            "period_start": str(today - timedelta(days=10)),
            "period_end": str(today + timedelta(days=80)),
            "target_amount": "100000.00",
            "currency": "USD",
        },
    )
    assert tgt.status_code == 201

    snap = await m4_rev_client.post(
        "/api/v1/internal/crm/forecasts/snapshot",
        headers=admin_h,
        json={
            "company_id": c1["id"],
            "period_start": str(today - timedelta(days=10)),
            "period_end": str(today + timedelta(days=80)),
            "reporting_currency": "USD",
            "adjusted_commit_amount": "45000.00",
            "adjustment_reason": "VP override",
        },
    )
    assert snap.status_code == 201
    assert Decimal(str(snap.json()["data"]["target_amount"])) == Decimal("100000.00")

    plan = (
        await m4_rev_client.post(
            "/api/v1/internal/crm/commissions/plans",
            headers=admin_h,
            json={
                "company_id": c1["id"],
                "code": f"TIER-{uuid4().hex[:4]}",
                "name": "Standard AE Plan",
                "default_rate_percent": "8.000",
                "currency": "USD",
            },
        )
    ).json()["data"]
    period = (
        await m4_rev_client.post(
            "/api/v1/internal/crm/commissions/periods",
            headers=admin_h,
            json={
                "company_id": c1["id"],
                "period_code": f"2026-Q1-{uuid4().hex[:4]}",
                "start_date": str(today - timedelta(days=10)),
                "end_date": str(today + timedelta(days=80)),
                "reporting_currency": "USD",
            },
        )
    ).json()["data"]

    calc = await m4_rev_client.post(
        f"/api/v1/internal/crm/commissions/periods/{period['period_id']}/calculate",
        headers=admin_h,
        json={"plan_id": plan["plan_id"], "clawback_amount": "0.00"},
    )
    assert calc.status_code == 200
    fin = await m4_rev_client.post(
        f"/api/v1/internal/crm/commissions/periods/{period['period_id']}/finalize",
        headers=admin_h,
    )
    assert fin.status_code == 200
    assert fin.json()["data"]["status"] == "ready_for_finance_posting"

    # Sales sequence + enrollment + automation rule + CSV import/export + reports permission gating
    seq = (
        await m4_rev_client.post(
            "/api/v1/internal/crm/sequences",
            headers=admin_h,
            json={
                "company_id": c1["id"],
                "code": f"SEQ-{uuid4().hex[:4]}",
                "name": "Outbound Cadence",
                "steps": [
                    {
                        "step_order": 1,
                        "step_type": "task",
                        "wait_days": 0,
                        "subject_or_title": "Call",
                    },
                ],
            },
        )
    ).json()["data"]

    lead_ok = (
        await m4_rev_client.post(
            "/api/v1/internal/crm/leads",
            headers=admin_h,
            json={
                "company_id": c1["id"],
                "lead_number": f"LDSEQ-{uuid4().hex[:6].upper()}",
                "title": "Sequence Candidate",
                "contact_name": "Seq User",
                "contact_email": f"seq.{uuid4().hex[:5]}@valid.io",
            },
        )
    ).json()["data"]

    enroll = await m4_rev_client.post(
        f"/api/v1/internal/crm/sequences/{seq['sequence_id']}/enroll",
        headers=admin_h,
        json={"lead_id": lead_ok["id"]},
    )
    assert enroll.status_code == 201, enroll.text

    rule = await m4_rev_client.post(
        "/api/v1/internal/crm/automation/rules",
        headers=admin_h,
        json={
            "company_id": c1["id"],
            "code": f"AUTO-{uuid4().hex[:4]}",
            "name": "Flag Stalled",
            "trigger_event": "opportunity.stalled",
            "action_type": "flag_stalled",
        },
    )
    assert rule.status_code == 201

    csv_imp = await m4_rev_client.post(
        "/api/v1/internal/crm/data/import-csv",
        headers=admin_h,
        json={
            "company_id": c1["id"],
            "entity_type": "leads",
            "csv_content": "title,contact_name,email\nImported Deal,Pat Import,pat@import.io\n",
            "preview_only": False,
        },
    )
    assert csv_imp.status_code == 200
    assert csv_imp.json()["data"]["processed_rows"] == 1

    csv_exp = await m4_rev_client.get(
        "/api/v1/internal/crm/data/export-leads",
        headers=admin_h,
        params={"company_id": c1["id"], "include_sensitive": False},
    )
    assert csv_exp.status_code == 200
    assert "[REDACTED]" in csv_exp.json()["data"]["csv"]

    # Financial report gated by crm:reports:financial_read
    op_rep = await m4_rev_client.get(
        "/api/v1/internal/crm/reports/operational",
        headers=admin_h,
        params={"company_id": c1["id"]},
    )
    assert op_rep.status_code == 200
    fin_rep_ok = await m4_rev_client.get(
        "/api/v1/internal/crm/reports/financial",
        headers=admin_h,
        params={"company_id": c1["id"]},
    )
    assert fin_rep_ok.status_code == 200
    fin_rep_denied = await m4_rev_client.get(
        "/api/v1/internal/crm/reports/financial",
        headers=rep_h,
        params={"company_id": c1["id"]},
    )
    assert fin_rep_denied.status_code == 403

    # Celery task helpers execute cleanly against live DB
    seq_res = await _run_sequence_steps()
    assert seq_res["executed_steps"] >= 1
    decay_res = await _run_score_decay_and_stalled_alerts()
    assert "decayed_leads" in decay_res

    # PostgreSQL FORCE ROW LEVEL SECURITY verification under ubp_app (NOBYPASSRLS):
    # A tenant-plane session must see 0 rows in internal CRM tables.
    async with m4_rev_session_factory() as rls_sess, rls_sess.begin():
        await apply_tenant_rls_context(
            rls_sess,
            scope="tenant",
            tenant_id=uuid4(),
        )
        cnt_campaigns = (
            await rls_sess.execute(text("SELECT count(*) FROM erp.crm_campaigns"))
        ).scalar_one()
        cnt_fx = (
            await rls_sess.execute(text("SELECT count(*) FROM erp.crm_exchange_rates"))
        ).scalar_one()
        assert cnt_campaigns == 0
        assert cnt_fx == 0
