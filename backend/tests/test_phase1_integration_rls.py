"""Phase 1 & 1.5 live PostgreSQL integration & Row-Level Security (RLS) test suite.

Runs against an actual PostgreSQL database using the non-superuser `ubp_app`
(`NOBYPASSRLS`) role when `TEST_DATABASE_URL` is configured.
"""

import os
from collections.abc import AsyncIterator
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.core.tenant_context import apply_tenant_rls_context
from app.infrastructure.database import get_db_session
from app.main import create_app
from app.modules.identity.seeder import ensure_bootstrap_super_admin
from app.modules.identity.service import AuthService
from app.modules.tenants.models import TenantDomain

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL", "")
TEST_JWT_SECRET = "phase1-integration-test-secret-key-minimum-32-bytes"

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="Set TEST_DATABASE_URL pointing to PostgreSQL (ubp_app NOBYPASSRLS role) to run.",
)


@pytest.fixture
async def pg_session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    try:
        yield factory
    finally:
        await engine.dispose()


@pytest.fixture
async def pg_client(
    pg_session_factory: async_sessionmaker[AsyncSession],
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
        async with pg_session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_settings] = lambda: settings

    async with pg_session_factory() as seed_session:
        await ensure_bootstrap_super_admin(
            seed_session,
            email="superadmin@ubp-corp.com",
            password="SuperAdminPassword123!",
        )
        await seed_session.commit()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


async def _login_internal(client: AsyncClient, email: str, password: str) -> dict[str, object]:
    resp = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return dict(resp.json()["data"])


async def test_auth_login_refresh_rotation_reuse_immediate_revocation_and_reset(
    pg_client: AsyncClient,
) -> None:
    # 1. Invalid credentials
    bad = await pg_client.post(
        "/api/v1/auth/login",
        json={"email": "superadmin@ubp-corp.com", "password": "WrongPassword!"},
    )
    assert bad.status_code == 401

    # 2. Successful login + /me
    auth = await _login_internal(pg_client, "superadmin@ubp-corp.com", "SuperAdminPassword123!")
    access1 = str(auth["access_token"])
    refresh1 = str(auth["refresh_token"])

    me = await pg_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {access1}"})
    assert me.status_code == 200
    assert "platform_super_admin" in me.json()["data"]["roles"]
    assert "tenants:tenant:create" in me.json()["data"]["permissions"]

    # 3. Refresh token rotation -> old access token is superseded, new access token works
    ref = await pg_client.post("/api/v1/auth/refresh", json={"refresh_token": refresh1})
    assert ref.status_code == 200
    access2 = str(ref.json()["data"]["access_token"])
    refresh2 = str(ref.json()["data"]["refresh_token"])
    assert refresh2 != refresh1

    old_access_check = await pg_client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {access1}"}
    )
    assert old_access_check.status_code == 401

    # 4. Refresh token reuse detection -> revokes entire family (refresh2 AND access2 immediately!)
    reuse = await pg_client.post("/api/v1/auth/refresh", json={"refresh_token": refresh1})
    assert reuse.status_code == 401

    after_reuse_refresh = await pg_client.post(
        "/api/v1/auth/refresh", json={"refresh_token": refresh2}
    )
    assert after_reuse_refresh.status_code == 401

    after_reuse_access = await pg_client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {access2}"}
    )
    assert after_reuse_access.status_code == 401

    # 5. Re-login & logout -> access token MUST be rejected immediately
    auth2 = await _login_internal(pg_client, "superadmin@ubp-corp.com", "SuperAdminPassword123!")
    access3 = str(auth2["access_token"])
    refresh3 = str(auth2["refresh_token"])
    logout = await pg_client.post(
        "/api/v1/auth/logout",
        headers={"Authorization": f"Bearer {access3}"},
        json={"refresh_token": refresh3},
    )
    assert logout.status_code == 200

    post_logout_me = await pg_client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {access3}"}
    )
    assert post_logout_me.status_code == 401

    revoked_ref = await pg_client.post("/api/v1/auth/refresh", json={"refresh_token": refresh3})
    assert revoked_ref.status_code == 401

    # 6. Session revocation endpoint invalidates access token immediately
    auth_sess = await _login_internal(
        pg_client, "superadmin@ubp-corp.com", "SuperAdminPassword123!"
    )
    sess_access = str(auth_sess["access_token"])
    sessions = await pg_client.get(
        "/api/v1/auth/sessions", headers={"Authorization": f"Bearer {sess_access}"}
    )
    assert sessions.status_code == 200
    current_sid = next(s["id"] for s in sessions.json()["data"] if s["is_current"])
    del_sess = await pg_client.delete(
        f"/api/v1/auth/sessions/{current_sid}",
        headers={"Authorization": f"Bearer {sess_access}"},
    )
    assert del_sess.status_code == 204
    revoked_me = await pg_client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {sess_access}"}
    )
    assert revoked_me.status_code == 401

    # 7. JWT without session_id is rejected
    no_sid_token = create_access_token(
        subject=UUID(str(me.json()["data"]["user"]["id"])),
        scope="internal",
        settings=Settings(app_env="test", jwt_secret_key=TEST_JWT_SECRET),
    )
    no_sid_resp = await pg_client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {no_sid_token}"}
    )
    assert no_sid_resp.status_code == 401

    # 8. Account suspension, lockout after 5 failures, and password reset
    auth3 = await _login_internal(pg_client, "superadmin@ubp-corp.com", "SuperAdminPassword123!")
    admin_headers = {"Authorization": f"Bearer {auth3['access_token']}"}
    created = await pg_client.post(
        "/api/v1/internal/users",
        headers=admin_headers,
        json={
            "email": "operator@ubp-corp.com",
            "full_name": "Ops User",
            "password": "InitialPassword123!",
            "account_type": "internal",
        },
    )
    assert created.status_code == 201
    op_id = created.json()["data"]["id"]

    # 5 consecutive failed logins -> 6th attempt returns 403 locked
    for _ in range(5):
        fail_attempt = await pg_client.post(
            "/api/v1/auth/login",
            json={"email": "operator@ubp-corp.com", "password": "BadPassword!"},
        )
        assert fail_attempt.status_code == 401
    locked_attempt = await pg_client.post(
        "/api/v1/auth/login",
        json={"email": "operator@ubp-corp.com", "password": "InitialPassword123!"},
    )
    assert locked_attempt.status_code == 403

    # Reactivate clears lockout; suspend blocks login with 403
    act = await pg_client.post(f"/api/v1/internal/users/{op_id}/activate", headers=admin_headers)
    assert act.status_code == 200
    susp = await pg_client.post(f"/api/v1/internal/users/{op_id}/suspend", headers=admin_headers)
    assert susp.status_code == 200
    blocked = await pg_client.post(
        "/api/v1/auth/login",
        json={"email": "operator@ubp-corp.com", "password": "InitialPassword123!"},
    )
    assert blocked.status_code == 403

    # Reactivate -> forgot-password -> reset-password -> login with new password
    await pg_client.post(f"/api/v1/internal/users/{op_id}/activate", headers=admin_headers)
    forgot = await pg_client.post(
        "/api/v1/auth/forgot-password", json={"email": "operator@ubp-corp.com"}
    )
    assert forgot.status_code == 200
    reset_token = forgot.json()["data"]["debug_reset_token"]
    assert reset_token

    reset = await pg_client.post(
        "/api/v1/auth/reset-password",
        json={"token": reset_token, "new_password": "RotatedPassword456!"},
    )
    assert reset.status_code == 200

    new_login = await pg_client.post(
        "/api/v1/auth/login",
        json={"email": "operator@ubp-corp.com", "password": "RotatedPassword456!"},
    )
    assert new_login.status_code == 200


async def test_rbac_module_registry_tenant_suspension_and_rls_isolation(
    pg_client: AsyncClient,
    pg_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    admin_auth = await _login_internal(
        pg_client, "superadmin@ubp-corp.com", "SuperAdminPassword123!"
    )
    admin_headers = {"Authorization": f"Bearer {admin_auth['access_token']}"}

    # 1. Module registry authorization: unauth=401, low-priv=403, authorized=200
    unauth_mod = await pg_client.get("/api/v1/internal/modules")
    assert unauth_mod.status_code == 401

    low_user = await pg_client.post(
        "/api/v1/internal/users",
        headers=admin_headers,
        json={
            "email": "no-perms@ubp-corp.com",
            "full_name": "No Perms",
            "password": "NoPermsPassword123!",
            "account_type": "internal",
        },
    )
    assert low_user.status_code == 201
    low_auth = await _login_internal(pg_client, "no-perms@ubp-corp.com", "NoPermsPassword123!")
    low_headers = {"Authorization": f"Bearer {low_auth['access_token']}"}

    assert (await pg_client.get("/api/v1/internal/modules", headers=low_headers)).status_code == 403
    assert (
        await pg_client.post(
            "/api/v1/internal/tenants",
            headers=low_headers,
            json={"slug": "should-fail", "name": "Denied Tenant"},
        )
    ).status_code == 403

    ok_mods = await pg_client.get("/api/v1/internal/modules", headers=admin_headers)
    assert ok_mods.status_code == 200
    assert len(ok_mods.json()["data"]) == 25

    # 2. Provision Tenant A and Tenant B
    t_a_resp = await pg_client.post(
        "/api/v1/internal/tenants",
        headers=admin_headers,
        json={"slug": "tenant-alpha", "name": "Tenant Alpha", "plan_tier": "enterprise"},
    )
    assert t_a_resp.status_code == 201
    tenant_a_id = t_a_resp.json()["data"]["id"]

    t_b_resp = await pg_client.post(
        "/api/v1/internal/tenants",
        headers=admin_headers,
        json={"slug": "tenant-beta", "name": "Tenant Beta", "plan_tier": "starter"},
    )
    assert t_b_resp.status_code == 201
    tenant_b_id = t_b_resp.json()["data"]["id"]

    # 3. Domain creation + duplicate domain 409 conflict (via begin_nested + IntegrityError)
    dom_a = await pg_client.post(
        f"/api/v1/internal/tenants/{tenant_a_id}/domains",
        headers=admin_headers,
        json={"domain": "alpha.example.com", "is_primary": True},
    )
    assert dom_a.status_code == 201

    dup_dom = await pg_client.post(
        f"/api/v1/internal/tenants/{tenant_a_id}/domains",
        headers=admin_headers,
        json={"domain": "alpha.example.com", "is_primary": False},
    )
    assert dup_dom.status_code == 409

    dom_b = await pg_client.post(
        f"/api/v1/internal/tenants/{tenant_b_id}/domains",
        headers=admin_headers,
        json={"domain": "beta.example.com", "is_primary": True},
    )
    assert dom_b.status_code == 201

    mem_a = await pg_client.post(
        f"/api/v1/internal/tenants/{tenant_a_id}/members",
        headers=admin_headers,
        json={
            "email": "alice@alpha.example.com",
            "full_name": "Alice Alpha",
            "password": "AlicePassword123!",
            "role_code": "tenant_admin",
        },
    )
    assert mem_a.status_code == 201

    # 4. Tenant A user logs in -> sees ONLY Tenant A domains; cannot access internal modules/tenants
    alice_login = await pg_client.post(
        "/api/v1/auth/login",
        json={
            "email": "alice@alpha.example.com",
            "password": "AlicePassword123!",
            "tenant_id": tenant_a_id,
        },
    )
    assert alice_login.status_code == 200
    alice_token = alice_login.json()["data"]["access_token"]
    alice_refresh = alice_login.json()["data"]["refresh_token"]
    alice_headers = {"Authorization": f"Bearer {alice_token}"}

    my_domains = await pg_client.get("/api/v1/tenant/me/domains", headers=alice_headers)
    assert my_domains.status_code == 200
    assert [d["domain"] for d in my_domains.json()["data"]] == ["alpha.example.com"]

    assert (
        await pg_client.get(
            "/api/v1/tenant/me/domains",
            headers={**alice_headers, "X-Tenant-ID": tenant_b_id},
        )
    ).status_code == 403
    assert (
        await pg_client.get("/api/v1/internal/tenants", headers=alice_headers)
    ).status_code == 403
    assert (
        await pg_client.get("/api/v1/internal/modules", headers=alice_headers)
    ).status_code == 403

    # 5. Suspend Tenant A -> revokes active tenant sessions immediately!
    susp_t = await pg_client.post(
        f"/api/v1/internal/tenants/{tenant_a_id}/suspend", headers=admin_headers
    )
    assert susp_t.status_code == 200

    # Active access token & refresh token & new login all fail
    assert (
        await pg_client.get("/api/v1/tenant/me/domains", headers=alice_headers)
    ).status_code == 401
    assert (
        await pg_client.post("/api/v1/auth/refresh", json={"refresh_token": alice_refresh})
    ).status_code == 401
    assert (
        await pg_client.post(
            "/api/v1/auth/login",
            json={
                "email": "alice@alpha.example.com",
                "password": "AlicePassword123!",
                "tenant_id": tenant_a_id,
            },
        )
    ).status_code == 403

    # Reactivate Tenant A -> fresh login works again; then deactivate revokes active session
    act_t = await pg_client.post(
        f"/api/v1/internal/tenants/{tenant_a_id}/activate", headers=admin_headers
    )
    assert act_t.status_code == 200
    alice_relogin = await pg_client.post(
        "/api/v1/auth/login",
        json={
            "email": "alice@alpha.example.com",
            "password": "AlicePassword123!",
            "tenant_id": tenant_a_id,
        },
    )
    assert alice_relogin.status_code == 200
    alice_token2 = alice_relogin.json()["data"]["access_token"]

    deact_t = await pg_client.delete(
        f"/api/v1/internal/tenants/{tenant_a_id}", headers=admin_headers
    )
    assert deact_t.status_code == 204
    assert (
        await pg_client.get(
            "/api/v1/tenant/me/domains",
            headers={"Authorization": f"Bearer {alice_token2}"},
        )
    ).status_code == 401

    # 6. Direct PostgreSQL RLS verification under non-superuser `ubp_app` role
    async with pg_session_factory() as rls_session:
        # 6a. Fail-closed when app.current_tenant_id is NOT set
        rows_unset = (
            (await rls_session.execute(text("SELECT domain FROM core.tenant_domains")))
            .scalars()
            .all()
        )
        assert rows_unset == []

        # 6b. Scoped to Tenant B -> only Tenant B rows visible
        await apply_tenant_rls_context(rls_session, tenant_id=UUID(tenant_b_id), scope="tenant")
        rows_b = (
            (await rls_session.execute(text("SELECT domain FROM core.tenant_domains")))
            .scalars()
            .all()
        )
        assert rows_b == ["beta.example.com"]

        # 6c. Cross-tenant INSERT violates RLS WITH CHECK (must raise ProgrammingError, NOT 409)
        with pytest.raises(ProgrammingError):
            async with rls_session.begin_nested():
                rls_session.add(
                    TenantDomain(
                        tenant_id=UUID(tenant_a_id),
                        domain="evil-cross-tenant.example.com",
                        is_primary=False,
                        is_verified=False,
                        ssl_status="pending",
                    )
                )
                await rls_session.flush()


async def test_auth_router_rolls_back_on_unexpected_exception(
    pg_session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify unexpected errors roll back the session rather than committing an aborted tx."""
    settings = Settings(
        app_env="test",
        jwt_secret_key=TEST_JWT_SECRET,
        database_url=TEST_DATABASE_URL,
        log_format="console",
        auth_rate_limit_enabled=False,
    )
    app = create_app(settings)

    commit_mock = AsyncMock()
    rollback_mock = AsyncMock()

    async def _override_db() -> AsyncIterator[AsyncSession]:
        async with pg_session_factory() as session:
            monkeypatch.setattr(session, "commit", commit_mock)
            monkeypatch.setattr(session, "rollback", rollback_mock)
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_settings] = lambda: settings

    async def _boom(*args: object, **kwargs: object) -> object:
        raise RuntimeError("Simulated database outage")

    monkeypatch.setattr(AuthService, "login", _boom)

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.post(
            "/api/v1/auth/login",
            json={"email": "superadmin@ubp-corp.com", "password": "SuperAdminPassword123!"},
        )
        assert resp.status_code == 500
    assert commit_mock.await_count == 0
    assert rollback_mock.await_count == 1
