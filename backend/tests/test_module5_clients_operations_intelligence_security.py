"""Module 5 Client tests: Onboarding, Services, Comms, S3 Docs, Health, Approvals, Celery & RLS."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from datetime import date, timedelta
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
from app.modules.clients.tasks import (
    _run_document_expiry_alerts,
    _run_dormancy_and_health_recalculation,
    _run_onboarding_and_renewal_reminders,
)
from app.modules.identity.models import Role, RolePermission, User, UserRole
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
async def m5_ops_session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    db_url, _ = _requires_pg_and_redis()
    engine = create_async_engine(db_url, echo=False)
    factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with factory() as session, session.begin():
        await seed_permissions_and_internal_roles(session)
        await ensure_bootstrap_super_admin(
            session,
            email="m5-ops-admin@ubp-corp.com",
            password="M5OpsAdminPass!123",
            full_name="Module5 Ops Admin",
        )
        # Second approver user for Separation of Duties + restricted permissions
        approver = (
            await session.execute(
                text("SELECT id FROM core.users WHERE email = 'm5-approver@ubp-corp.com'")
            )
        ).scalar_one_or_none()
        if approver is None:
            u = User(
                email="m5-approver@ubp-corp.com",
                password_hash=hash_password("M5ApproverPass!123"),
                full_name="Module5 Second Approver",
                account_type="internal",
                status="active",
                email_verified=True,
            )
            session.add(u)
            await session.flush()
            r_id = (
                await session.execute(
                    text("SELECT id FROM core.roles WHERE code = 'm5_approver_limited'")
                )
            ).scalar_one_or_none()
            if r_id is None:
                r = Role(
                    code="m5_approver_limited",
                    name="M5 Approver Limited",
                    description="Approver without private notes or financial summary",
                    scope="internal",
                    is_system=False,
                )
                session.add(r)
                await session.flush()
                r_id = r.id
                for code in (
                    "clients:read",
                    "clients:notes:read",
                    "clients:documents:read",
                    "clients:approvals:manage",
                    "clients:export",
                ):
                    pid = (
                        await session.execute(
                            text("SELECT id FROM core.permissions WHERE code = :c"), {"c": code}
                        )
                    ).scalar_one()
                    session.add(RolePermission(role_id=r_id, permission_id=pid))
            session.add(UserRole(user_id=u.id, role_id=r_id, tenant_id=None))
    yield factory
    await engine.dispose()


@pytest.fixture
async def m5_ops_client(
    m5_ops_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncClient]:
    db_url, redis_url = _requires_pg_and_redis()
    settings = Settings(
        app_env="test",
        database_url=db_url,
        redis_url=redis_url,
        jwt_secret_key="test-secret-key-for-module5-ops-32-bytes-min",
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
async def test_onboarding_services_comms_s3_health_approvals_import_celery_and_rls(
    m5_ops_client: AsyncClient,
    m5_ops_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    admin_h = await _login(m5_ops_client, "m5-ops-admin@ubp-corp.com", "M5OpsAdminPass!123")
    approver_h = await _login(m5_ops_client, "m5-approver@ubp-corp.com", "M5ApproverPass!123")

    code = f"M5O-{uuid4().hex[:6].upper()}"
    c1 = (
        await m5_ops_client.post(
            "/api/v1/internal/organization/companies",
            headers=admin_h,
            json={"name": "M5 Ops Corp", "legal_name": "M5 Ops Corp LLC", "code": code},
        )
    ).json()["data"]

    client_obj = (
        await m5_ops_client.post(
            "/api/v1/internal/clients",
            headers=admin_h,
            json={
                "company_id": c1["id"],
                "name": "Enterprise Client One",
                "primary_email": "ops@clientone.io",
                "industry": "Healthcare",
                "country": "US",
            },
        )
    ).json()["data"]
    cid = client_obj["id"]

    # 1. Onboarding + checklist verification + Module 6 provisioning handoff
    ob = await m5_ops_client.post(
        f"/api/v1/internal/clients/{cid}/onboarding",
        headers=admin_h,
        json={"tasks": [{"title": "KYC Verification", "is_milestone": True, "is_required": True}]},
    )
    assert ob.status_code == 201, ob.text

    # Fetch task id & verify
    async with m5_ops_session_factory() as s:
        tid = (
            await s.execute(
                text("SELECT id FROM erp.client_onboarding_tasks WHERE client_id = :cid LIMIT 1"),
                {"cid": cid},
            )
        ).scalar_one()
    ver_task = await m5_ops_client.post(
        f"/api/v1/internal/clients/{cid}/onboarding/tasks/{tid}/verify",
        headers=admin_h,
        json={"verification_status": "verified", "notes": "KYC approved"},
    )
    assert ver_task.status_code == 200

    handoff = await m5_ops_client.post(
        f"/api/v1/internal/clients/{cid}/onboarding/handoff-provisioning", headers=admin_h
    )
    assert handoff.status_code == 200, handoff.text
    assert handoff.json()["data"]["status"] == "handed_off_to_provisioning"
    assert handoff.json()["data"]["handoff_reference"].startswith("M6-HANDOFF-")

    # 2. Service relationship (M7 ref) + upgrade
    svc = await m5_ops_client.post(
        f"/api/v1/internal/clients/{cid}/services",
        headers=admin_h,
        json={
            "item_type": "service",
            "external_catalogue_item_id": str(uuid4()),
            "item_code": "AI-COPILOT",
            "item_name": "Enterprise AI Copilot",
            "start_date": str(date.today()),
            "renewal_date": str(date.today() + timedelta(days=15)),
            "tier_or_plan": "standard",
        },
    )
    assert svc.status_code == 201, svc.text
    svc_id = svc.json()["data"]["id"]
    upg = await m5_ops_client.post(
        f"/api/v1/internal/clients/{cid}/services/{svc_id}/transition",
        headers=admin_h,
        json={"action": "upgrade", "tier_or_plan": "enterprise", "reason": "Added seats"},
    )
    assert upg.status_code == 200
    assert upg.json()["data"]["tier_or_plan"] == "enterprise"

    # 3. Contact consent opt-out + Outbox email dispatch
    opted_out = (
        await m5_ops_client.post(
            f"/api/v1/internal/clients/{cid}/contacts",
            headers=admin_h,
            json={
                "first_name": "No",
                "last_name": "Email",
                "email": "optout@clientone.io",
                "consent_preferences": {"opted_out": True},
            },
        )
    ).json()["data"]
    blocked_comm = await m5_ops_client.post(
        f"/api/v1/internal/clients/{cid}/communications",
        headers=admin_h,
        json={
            "related_contact_id": opted_out["id"],
            "channel": "email",
            "subject": "Blocked",
            "body": "Should fail due to opt-out",
        },
    )
    assert blocked_comm.status_code == 409

    sent_comm = await m5_ops_client.post(
        f"/api/v1/internal/clients/{cid}/communications",
        headers=admin_h,
        json={
            "channel": "email",
            "subject": "Welcome to UBP",
            "body": "Onboarding complete.",
            "dispatch_via_outbox": True,
        },
    )
    assert sent_comm.status_code == 201, sent_comm.text
    assert sent_comm.json()["data"]["outbox_event_id"] is not None

    # 4. S3 Document upload/download + restricted document gating
    doc_up = await m5_ops_client.post(
        f"/api/v1/internal/clients/{cid}/documents",
        headers=admin_h,
        json={
            "category": "compliance",
            "title": "SOC2 NDA",
            "file_name": "nda.pdf",
            "file_size_bytes": 4096,
            "expiry_date": str(date.today() + timedelta(days=10)),
            "access_level": "restricted",
        },
    )
    assert doc_up.status_code == 201, doc_up.text
    doc_id = doc_up.json()["data"]["document"]["id"]
    assert "X-Amz-Signature=" in doc_up.json()["data"]["upload_url"]

    assert (
        await m5_ops_client.get(
            f"/api/v1/internal/clients/{cid}/documents/{doc_id}/download", headers=approver_h
        )
    ).status_code == 403
    dl_ok = await m5_ops_client.get(
        f"/api/v1/internal/clients/{cid}/documents/{doc_id}/download", headers=admin_h
    )
    assert dl_ok.status_code == 200
    assert "X-Amz-Signature=" in dl_ok.json()["data"]["download_url"]

    # 5. Private notes visibility gating
    await m5_ops_client.post(
        f"/api/v1/internal/clients/{cid}/notes",
        headers=admin_h,
        json={"visibility": "shared_team", "title": "Shared Note", "body": "Public to team"},
    )
    await m5_ops_client.post(
        f"/api/v1/internal/clients/{cid}/notes",
        headers=admin_h,
        json={
            "visibility": "private_internal",
            "title": "Exec Risk Note",
            "body": "Private escalation context",
        },
    )
    notes_limited = await m5_ops_client.get(
        f"/api/v1/internal/clients/{cid}/notes", headers=approver_h
    )
    assert len(notes_limited.json()["data"]) == 1
    notes_admin = await m5_ops_client.get(f"/api/v1/internal/clients/{cid}/notes", headers=admin_h)
    assert len(notes_admin.json()["data"]) == 2

    # 6. Health rules, score calculation, feedback, renewal & segmentation
    hr = await m5_ops_client.post(
        "/api/v1/internal/clients/health/rules",
        headers=admin_h,
        json={
            "company_id": c1["id"],
            "code": f"ENG-{uuid4().hex[:4]}",
            "name": "Engagement Weight",
            "data_source": "engagement",
            "weight_percent": "50.00",
        },
    )
    assert hr.status_code == 201
    await m5_ops_client.post(
        f"/api/v1/internal/clients/{cid}/feedback",
        headers=admin_h,
        json={"feedback_type": "nps", "rating": 9, "comments": "Great onboarding"},
    )
    await m5_ops_client.post(
        f"/api/v1/internal/clients/{cid}/renewals",
        headers=admin_h,
        json={"renewal_date": str(date.today() + timedelta(days=10)), "churn_risk_level": "low"},
    )
    health = await m5_ops_client.post(
        f"/api/v1/internal/clients/{cid}/health/calculate", headers=admin_h
    )
    assert health.status_code == 200
    assert health.json()["data"]["explanation_json"]["financial_verified"] is False

    seg = await m5_ops_client.post(
        "/api/v1/internal/clients/segments",
        headers=admin_h,
        json={
            "company_id": c1["id"],
            "code": f"HC-{uuid4().hex[:4]}",
            "name": "Healthcare Clients",
            "rules_json": {"industry": "Healthcare"},
        },
    )
    assert seg.status_code == 201
    assert seg.json()["data"]["matched_clients"] >= 1

    # 7. Approvals with Separation of Duties (requester != approver)
    appr = (
        await m5_ops_client.post(
            f"/api/v1/internal/clients/{cid}/approvals",
            headers=admin_h,
            json={"approval_type": "activation"},
        )
    ).json()["data"]
    self_approve = await m5_ops_client.post(
        f"/api/v1/internal/clients/{cid}/approvals/{appr['id']}/decide",
        headers=admin_h,
        json={"decision": "approved", "decision_reason": "Self-approve should fail"},
    )
    assert self_approve.status_code == 409
    peer_approve = await m5_ops_client.post(
        f"/api/v1/internal/clients/{cid}/approvals/{appr['id']}/decide",
        headers=approver_h,
        json={"decision": "approved", "decision_reason": "Verified by second approver"},
    )
    assert peer_approve.status_code == 200
    assert peer_approve.json()["data"]["status"] == "approved"

    # 8. Bulk CSV import/export + financial summary permission gating + analytics
    imp = await m5_ops_client.post(
        "/api/v1/internal/clients/data/import-csv",
        headers=admin_h,
        json={
            "company_id": c1["id"],
            "csv_content": "name,primary_email,industry\nImported Client,imp@test.io,Retail\n",
            "preview_only": False,
        },
    )
    assert imp.status_code == 200
    assert imp.json()["data"]["processed_rows"] == 1

    exp_redacted = await m5_ops_client.get(
        "/api/v1/internal/clients/data/export-csv",
        headers=approver_h,
        params={"company_id": c1["id"], "include_pii": False},
    )
    assert exp_redacted.status_code == 200
    assert "[REDACTED]" in exp_redacted.json()["data"]["csv"]

    assert (
        await m5_ops_client.get(
            f"/api/v1/internal/clients/{cid}/summaries",
            headers=approver_h,
            params={"include_financial": True},
        )
    ).status_code == 403
    sum_ok = await m5_ops_client.get(
        f"/api/v1/internal/clients/{cid}/summaries",
        headers=admin_h,
        params={"include_financial": True},
    )
    assert sum_ok.status_code == 200
    assert sum_ok.json()["data"]["financial"]["verified_by_finance"] is False

    rep = await m5_ops_client.get(
        "/api/v1/internal/clients/reports/analytics",
        headers=admin_h,
        params={"company_id": c1["id"]},
    )
    assert rep.status_code == 200
    assert rep.json()["data"]["total_clients"] >= 2

    # 9. Celery task helpers execute cleanly against live DB
    rem_res = await _run_onboarding_and_renewal_reminders()
    assert rem_res["reminded_renewals"] >= 1
    health_res = await _run_dormancy_and_health_recalculation()
    assert health_res["recalculated"] >= 1
    doc_res = await _run_document_expiry_alerts()
    assert doc_res["expiring_documents"] >= 1

    # 10. PostgreSQL FORCE ROW LEVEL SECURITY verification under ubp_app (NOBYPASSRLS)
    async with m5_ops_session_factory() as rls_sess, rls_sess.begin():
        await apply_tenant_rls_context(rls_sess, scope="tenant", tenant_id=uuid4())
        cnt_clients = (
            await rls_sess.execute(text("SELECT count(*) FROM erp.clients"))
        ).scalar_one()
        cnt_docs = (
            await rls_sess.execute(text("SELECT count(*) FROM erp.client_documents"))
        ).scalar_one()
        assert cnt_clients == 0
        assert cnt_docs == 0
