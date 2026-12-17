"""Module 6 tests: Tenant isolation, FORCE RLS, S3 storage isolation, billing webhook & Celery."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from uuid import UUID, uuid4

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
from app.modules.identity.models import User, UserRole
from app.modules.identity.seeder import (
    ensure_bootstrap_super_admin,
    seed_permissions_and_internal_roles,
)
from app.modules.tenant_provisioning.tasks import (
    _run_deletion_and_quota_checks,
    _run_domain_and_ssl_checks,
)
from app.modules.tenants.models import TenantMembership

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
async def m6_iso_session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    db_url, _ = _requires_pg_and_redis()
    engine = create_async_engine(db_url, echo=False)
    factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with factory() as session, session.begin():
        await seed_permissions_and_internal_roles(session)
        await ensure_bootstrap_super_admin(
            session,
            email="m6-iso-admin@ubp-corp.com",
            password="M6IsoAdminPass!123",
            full_name="Module6 Iso Admin",
        )
    yield factory
    await engine.dispose()


@pytest.fixture
async def m6_iso_client(
    m6_iso_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncClient]:
    db_url, redis_url = _requires_pg_and_redis()
    settings = Settings(
        app_env="test",
        database_url=db_url,
        redis_url=redis_url,
        jwt_secret_key="test-secret-key-for-module6-iso-32-bytes-min",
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


async def _login(
    client: AsyncClient, email: str, password: str, *, tenant_id: str | None = None
) -> dict[str, str]:
    payload: dict[str, str] = {"email": email, "password": password}
    if tenant_id is not None:
        payload["tenant_id"] = tenant_id
    resp = await client.post("/api/v1/auth/login", json=payload)
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['data']['access_token']}"}


async def _provision_tenant_for_client(
    client: AsyncClient, admin_h: dict[str, str], company_id: str, client_name: str, slug: str
) -> str:
    cl = (
        await client.post(
            "/api/v1/internal/clients",
            headers=admin_h,
            json={"company_id": company_id, "name": client_name},
        )
    ).json()["data"]
    req = (
        await client.post(
            "/api/v1/internal/provisioning/requests",
            headers=admin_h,
            json={
                "company_id": company_id,
                "erp_client_id": cl["id"],
                "idempotency_key": f"idem-{slug}-{uuid4().hex[:6]}",
                "requested_slug": slug,
                "tenant_name": client_name,
                "package_code": "starter",
            },
        )
    ).json()["data"]
    await client.post(
        f"/api/v1/internal/provisioning/requests/{req['id']}/approve", headers=admin_h
    )
    ex = (
        await client.post(
            f"/api/v1/internal/provisioning/requests/{req['id']}/execute", headers=admin_h
        )
    ).json()["data"]
    assert ex["status"] == "active"
    return str(ex["tenant_id"])


@pytest.mark.asyncio
async def test_tenant_isolation_rls_config_storage_quotas_billing_webhook_and_celery(
    m6_iso_client: AsyncClient,
    m6_iso_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    admin_h = await _login(m6_iso_client, "m6-iso-admin@ubp-corp.com", "M6IsoAdminPass!123")
    code = f"M6I-{uuid4().hex[:6].upper()}"
    c1 = (
        await m6_iso_client.post(
            "/api/v1/internal/organization/companies",
            headers=admin_h,
            json={"name": "M6 Iso Corp", "legal_name": "M6 Iso Corp LLC", "code": code},
        )
    ).json()["data"]

    tid_a = await _provision_tenant_for_client(
        m6_iso_client, admin_h, c1["id"], "Tenant Alpha", f"alpha-{uuid4().hex[:6]}"
    )
    tid_b = await _provision_tenant_for_client(
        m6_iso_client, admin_h, c1["id"], "Tenant Beta", f"beta-{uuid4().hex[:6]}"
    )

    # Create tenant admin users for Tenant A and Tenant B
    email_a = f"admin.a.{uuid4().hex[:5]}@alpha.io"
    email_b = f"admin.b.{uuid4().hex[:5]}@beta.io"
    async with m6_iso_session_factory() as s, s.begin():
        for em, tid in ((email_a, UUID(tid_a)), (email_b, UUID(tid_b))):
            await apply_tenant_rls_context(s, scope="tenant", tenant_id=tid)
            u = User(
                email=em,
                password_hash=hash_password("TenantAdmin!1234"),
                full_name="Tenant Admin",
                account_type="tenant",
                status="active",
                email_verified=True,
            )
            s.add(u)
            await s.flush()
            s.add(TenantMembership(tenant_id=tid, user_id=u.id, status="active"))
            role = (
                await s.execute(
                    text(
                        "SELECT id FROM core.roles WHERE tenant_id = :tid AND code = 'tenant_admin'"
                    ),
                    {"tid": tid},
                )
            ).scalar_one()
            s.add(UserRole(user_id=u.id, role_id=role, tenant_id=tid))

    ha = await _login(m6_iso_client, email_a, "TenantAdmin!1234", tenant_id=tid_a)
    hb = await _login(m6_iso_client, email_b, "TenantAdmin!1234", tenant_id=tid_b)

    # 1. Tenant A creates versioned config & storage object
    cfg_v2 = await m6_iso_client.post(
        "/api/v1/tenant/provisioning/config",
        headers=ha,
        json={"branding_json": {"primary_color": "#0A84FF"}},
    )
    assert cfg_v2.status_code == 201
    assert cfg_v2.json()["data"]["version_number"] == 2

    up = await m6_iso_client.post(
        "/api/v1/tenant/provisioning/storage/upload",
        headers=ha,
        json={"module_code": "cms", "file_name": "hero.png", "size_bytes": 1024},
    )
    assert up.status_code == 201, up.text
    obj_id = up.json()["data"]["object_id"]
    assert up.json()["data"]["object_key"].startswith(f"tenants/{tid_a}/cms/")

    # Tenant B cannot download Tenant A's object (RLS blocks visibility -> 404)
    cross_dl = await m6_iso_client.get(
        f"/api/v1/tenant/provisioning/storage/{obj_id}/download", headers=hb
    )
    assert cross_dl.status_code in (403, 404)

    # Quota exceeded check
    over_quota = await m6_iso_client.post(
        "/api/v1/tenant/provisioning/storage/upload",
        headers=ha,
        json={
            "module_code": "cms",
            "file_name": "huge.zip",
            "size_bytes": 5000 * 1024 * 1024,
        },
    )
    assert over_quota.status_code == 409

    # 2. PostgreSQL FORCE ROW LEVEL SECURITY verification under ubp_app (NOBYPASSRLS)
    async with m6_iso_session_factory() as rls_sess, rls_sess.begin():
        await apply_tenant_rls_context(rls_sess, scope="tenant", tenant_id=UUID(tid_b))
        cnt_a_cfg = (
            await rls_sess.execute(
                text(
                    "SELECT count(*) FROM core.tenant_configuration_versions WHERE tenant_id = :tid"
                ),
                {"tid": UUID(tid_a)},
            )
        ).scalar_one()
        cnt_a_obj = (
            await rls_sess.execute(
                text("SELECT count(*) FROM core.tenant_storage_objects WHERE tenant_id = :tid"),
                {"tid": UUID(tid_a)},
            )
        ).scalar_one()
        assert cnt_a_cfg == 0
        assert cnt_a_obj == 0

    # 3. Billing webhook upgrades Tenant A -> enterprise, then suspends Tenant B
    wh_up = await m6_iso_client.post(
        "/api/v1/webhooks/billing/subscription-events",
        json={
            "event_id": f"evt-{uuid4().hex[:6]}",
            "tenant_id": tid_a,
            "event_type": "upgraded",
            "package_code": "enterprise",
        },
    )
    assert wh_up.status_code == 200
    wh_susp = await m6_iso_client.post(
        "/api/v1/webhooks/billing/subscription-events",
        json={
            "event_id": f"evt-{uuid4().hex[:6]}",
            "tenant_id": tid_b,
            "event_type": "suspended",
            "reason": "Payment past due",
        },
    )
    assert wh_susp.status_code == 200
    assert wh_susp.json()["data"]["status"] == "suspended"

    # 4. Celery task helpers execute cleanly against live PG
    ssl_res = await _run_domain_and_ssl_checks()
    assert "ssl_checked" in ssl_res
    del_res = await _run_deletion_and_quota_checks()
    assert "quota_alerts" in del_res
