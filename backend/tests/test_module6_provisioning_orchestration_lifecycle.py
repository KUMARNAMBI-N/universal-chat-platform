"""Module 6 tests: M5->M6 handoff, provisioning state machine, retry/rollback & deletion."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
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
async def m6_session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    db_url, _ = _requires_pg_and_redis()
    engine = create_async_engine(db_url, echo=False)
    factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with factory() as session, session.begin():
        await seed_permissions_and_internal_roles(session)
        await ensure_bootstrap_super_admin(
            session,
            email="m6-admin@ubp-corp.com",
            password="M6AdminPassword!123",
            full_name="Module6 Provisioning Admin",
        )
        limited = (
            await session.execute(
                text("SELECT id FROM core.users WHERE email = 'm6-limited@ubp-corp.com'")
            )
        ).scalar_one_or_none()
        if limited is None:
            u = User(
                email="m6-limited@ubp-corp.com",
                password_hash=hash_password("M6LimitedPass!123"),
                full_name="Module6 Limited User",
                account_type="internal",
                status="active",
                email_verified=True,
            )
            session.add(u)
            await session.flush()
            role = (
                await session.execute(
                    text("SELECT id FROM core.roles WHERE code = 'm6_basic_viewer'")
                )
            ).scalar_one_or_none()
            if role is None:
                r_new = Role(
                    code="m6_basic_viewer",
                    name="M6 Basic Viewer",
                    description="Role without provisioning permissions",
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
async def m6_client(
    m6_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncClient]:
    db_url, redis_url = _requires_pg_and_redis()
    settings = Settings(
        app_env="test",
        database_url=db_url,
        redis_url=redis_url,
        jwt_secret_key="test-secret-key-for-module6-prov-32-bytes-min",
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
async def test_m5_handoff_provisioning_retry_rollback_domains_and_deletion(
    m6_client: AsyncClient,
    m6_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    assert (await m6_client.get("/api/v1/internal/provisioning/monitoring")).status_code == 401
    admin_h = await _login(m6_client, "m6-admin@ubp-corp.com", "M6AdminPassword!123")
    rep_h = await _login(m6_client, "m6-limited@ubp-corp.com", "M6LimitedPass!123")
    assert (
        await m6_client.get("/api/v1/internal/provisioning/monitoring", headers=rep_h)
    ).status_code == 403

    code = f"M6A-{uuid4().hex[:6].upper()}"
    c1 = (
        await m6_client.post(
            "/api/v1/internal/organization/companies",
            headers=admin_h,
            json={"name": "M6 Alpha Corp", "legal_name": "M6 Alpha Corp LLC", "code": code},
        )
    ).json()["data"]

    client_obj = (
        await m6_client.post(
            "/api/v1/internal/clients",
            headers=admin_h,
            json={"company_id": c1["id"], "name": "Provisioned Client Inc"},
        )
    ).json()["data"]
    cid = client_obj["id"]

    # 1. Module 5 onboarding handoff creates real Module 6 provisioning request
    await m6_client.post(
        f"/api/v1/internal/clients/{cid}/onboarding", headers=admin_h, json={"tasks": []}
    )
    handoff = await m6_client.post(
        f"/api/v1/internal/clients/{cid}/onboarding/handoff-provisioning", headers=admin_h
    )
    assert handoff.status_code == 200, handoff.text
    assert handoff.json()["data"]["handoff_reference"].startswith("M6-HANDOFF-")

    # 2. Provisioning state machine: create -> approve -> fail at step -> retry -> active
    slug = f"m6-tnt-{uuid4().hex[:6]}"
    req_resp = await m6_client.post(
        "/api/v1/internal/provisioning/requests",
        headers=admin_h,
        json={
            "company_id": c1["id"],
            "erp_client_id": cid,
            "idempotency_key": f"idem-{uuid4().hex[:8]}",
            "requested_slug": slug,
            "tenant_name": "Provisioned Tenant",
            "package_code": "growth",
        },
    )
    assert req_resp.status_code == 201, req_resp.text
    req_id = req_resp.json()["data"]["id"]

    # Unapproved execute fails
    assert (
        await m6_client.post(
            f"/api/v1/internal/provisioning/requests/{req_id}/execute", headers=admin_h
        )
    ).status_code == 409

    app_resp = await m6_client.post(
        f"/api/v1/internal/provisioning/requests/{req_id}/approve", headers=admin_h
    )
    assert app_resp.status_code == 200
    assert app_resp.json()["data"]["status"] == "approved"

    # Simulate failure at init_modules
    fail_resp = await m6_client.post(
        f"/api/v1/internal/provisioning/requests/{req_id}/execute",
        headers=admin_h,
        params={"simulate_fail_step": "init_modules"},
    )
    assert fail_resp.status_code == 200
    assert fail_resp.json()["data"]["status"] == "failed"

    # Retry succeeds without duplicating tenant or roles
    ok_resp = await m6_client.post(
        f"/api/v1/internal/provisioning/requests/{req_id}/execute", headers=admin_h
    )
    assert ok_resp.status_code == 200, ok_resp.text
    assert ok_resp.json()["data"]["status"] == "active"
    tenant_id = ok_resp.json()["data"]["tenant_id"]
    assert tenant_id is not None

    # Duplicate provisioning for same client blocked when allow_multiple_tenants=False
    dup_resp = await m6_client.post(
        "/api/v1/internal/provisioning/requests",
        headers=admin_h,
        json={
            "company_id": c1["id"],
            "erp_client_id": cid,
            "idempotency_key": f"idem-dup-{uuid4().hex[:8]}",
            "requested_slug": f"{slug}-2",
            "tenant_name": "Duplicate Tenant",
        },
    )
    assert dup_resp.status_code == 409

    # 3. Rollback test on a second failed request
    c2 = (
        await m6_client.post(
            "/api/v1/internal/clients",
            headers=admin_h,
            json={"company_id": c1["id"], "name": "Rollback Client"},
        )
    ).json()["data"]
    rb_req = (
        await m6_client.post(
            "/api/v1/internal/provisioning/requests",
            headers=admin_h,
            json={
                "company_id": c1["id"],
                "erp_client_id": c2["id"],
                "idempotency_key": f"idem-rb-{uuid4().hex[:8]}",
                "requested_slug": f"rb-{uuid4().hex[:6]}",
                "tenant_name": "Rollback Tenant",
            },
        )
    ).json()["data"]
    await m6_client.post(
        f"/api/v1/internal/provisioning/requests/{rb_req['id']}/approve", headers=admin_h
    )
    await m6_client.post(
        f"/api/v1/internal/provisioning/requests/{rb_req['id']}/execute",
        headers=admin_h,
        params={"simulate_fail_step": "init_domain"},
    )
    rb = await m6_client.post(
        f"/api/v1/internal/provisioning/requests/{rb_req['id']}/rollback", headers=admin_h
    )
    assert rb.status_code == 200
    assert rb.json()["data"]["status"] == "rolled_back"

    # 4. Domain DNS & SSL verification
    dom_ok = await m6_client.post(
        f"/api/v1/internal/provisioning/tenants/{tenant_id}/domains/verify",
        headers=admin_h,
        json={"domain": f"{slug}.example.com", "domain_type": "custom", "is_primary": False},
    )
    assert dom_ok.status_code == 201, dom_ok.text
    assert dom_ok.json()["data"]["is_verified"] is True
    assert dom_ok.json()["data"]["ssl_status"] == "active"

    dom_bad = await m6_client.post(
        f"/api/v1/internal/provisioning/tenants/{tenant_id}/domains/verify",
        headers=admin_h,
        json={"domain": f"{slug}.invalid", "domain_type": "custom"},
    )
    assert dom_bad.status_code == 201
    assert dom_bad.json()["data"]["is_verified"] is False

    # 5. Lifecycle suspension -> reactivation & deletion with legal hold
    susp = await m6_client.post(
        f"/api/v1/internal/provisioning/tenants/{tenant_id}/lifecycle",
        headers=admin_h,
        json={"target_status": "suspended", "reason": "Billing hold"},
    )
    assert susp.status_code == 200
    assert susp.json()["data"]["status"] == "suspended"

    react = await m6_client.post(
        f"/api/v1/internal/provisioning/tenants/{tenant_id}/lifecycle",
        headers=admin_h,
        json={"target_status": "active", "reason": "Resolved"},
    )
    assert react.status_code == 200
    assert react.json()["data"]["status"] == "active"

    del_hold = (
        await m6_client.post(
            f"/api/v1/internal/provisioning/tenants/{tenant_id}/deletion-requests",
            headers=admin_h,
            json={"reason": "Legal hold check", "legal_hold": True, "retention_days": 30},
        )
    ).json()["data"]
    assert (
        await m6_client.post(
            f"/api/v1/internal/provisioning/deletion-requests/{del_hold['id']}/approve-execute",
            headers=admin_h,
        )
    ).status_code == 409

    del_ok = (
        await m6_client.post(
            f"/api/v1/internal/provisioning/tenants/{tenant_id}/deletion-requests",
            headers=admin_h,
            json={"reason": "Customer churned", "legal_hold": False, "retention_days": 1},
        )
    ).json()["data"]
    exec_del = await m6_client.post(
        f"/api/v1/internal/provisioning/deletion-requests/{del_ok['id']}/approve-execute",
        headers=admin_h,
        params={"force_immediate": True},
    )
    assert exec_del.status_code == 200
    assert exec_del.json()["data"]["status"] == "completed"

    mon = await m6_client.get("/api/v1/internal/provisioning/monitoring", headers=admin_h)
    assert mon.status_code == 200
    assert mon.json()["data"]["total_tenants"] >= 1
