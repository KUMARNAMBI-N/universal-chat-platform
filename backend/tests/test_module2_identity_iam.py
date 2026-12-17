"""Module 2 — Identity, Authentication & Access Management live PostgreSQL + Redis tests."""

import os
from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings, get_settings
from app.core.exceptions import UnauthorizedError
from app.core.security import (
    create_access_token,
    decode_access_token,
    generate_totp_code,
    redact_sensitive_dict,
)
from app.infrastructure.database import get_db_session
from app.main import create_app
from app.modules.audit.models import OutboxEvent
from app.modules.identity.models import (
    APIKey,
    ExternalIdentityProvider,
    Role,
    SecurityEvent,
    ServiceAccount,
    UserMFAMethod,
    UserMFARecoveryCode,
    UserRole,
)
from app.modules.identity.seeder import ensure_bootstrap_super_admin
from app.modules.tenants.models import TenantMembership

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL", "")
TEST_JWT_SECRET = "module2-identity-iam-integration-test-secret-minimum-32-bytes"
TEST_ENC_KEY = "module2-encryption-master-key-test-value-minimum-32-bytes"

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="Set TEST_DATABASE_URL pointing to PostgreSQL (ubp_app role) to run.",
)


@pytest.fixture
async def m2_session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    try:
        yield factory
    finally:
        await engine.dispose()


@pytest.fixture
async def m2_client(
    m2_session_factory: async_sessionmaker[AsyncSession],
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
        async with m2_session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_settings] = lambda: settings

    async with m2_session_factory() as seed_session:
        await ensure_bootstrap_super_admin(
            seed_session,
            email="m2-iam-admin@ubp-corp.com",
            password="M2IamAdminPassword123!",
            full_name="Module 2 IAM Admin",
        )
        await seed_session.commit()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


async def _login(
    client: AsyncClient, email: str, password: str, *, tenant_id: UUID | None = None
) -> dict[str, object]:
    payload: dict[str, str] = {"email": email, "password": password}
    if tenant_id is not None:
        payload["tenant_id"] = str(tenant_id)
    resp = await client.post("/api/v1/auth/login", json=payload)
    assert resp.status_code == 200, resp.text
    return dict(resp.json()["data"])


def test_jwt_iss_aud_key_rotation_and_secret_redaction() -> None:
    old_settings = Settings(
        app_env="test",
        jwt_secret_key="old-signing-key-value-with-at-least-32-bytes!!",
        jwt_key_id="v1",
        jwt_issuer="ubp-platform",
        jwt_audience="ubp-api",
    )
    rotated_settings = Settings(
        app_env="test",
        jwt_secret_key="new-signing-key-value-with-at-least-32-bytes!!",
        jwt_previous_secret_keys=["old-signing-key-value-with-at-least-32-bytes!!"],
        jwt_key_id="v2",
        jwt_issuer="ubp-platform",
        jwt_audience="ubp-api",
    )
    wrong_aud_settings = Settings(
        app_env="test",
        jwt_secret_key="new-signing-key-value-with-at-least-32-bytes!!",
        jwt_previous_secret_keys=["old-signing-key-value-with-at-least-32-bytes!!"],
        jwt_issuer="ubp-platform",
        jwt_audience="wrong-audience",
    )

    uid = uuid4()
    old_token = create_access_token(subject=uid, scope="internal", settings=old_settings)
    # Token signed with previous key still validates during rotation window
    decoded = decode_access_token(old_token, rotated_settings)
    assert decoded["sub"] == str(uid)
    assert decoded["iss"] == "ubp-platform"
    assert decoded["aud"] == "ubp-api"

    # Wrong audience is strictly rejected
    with pytest.raises(UnauthorizedError):
        decode_access_token(old_token, wrong_aud_settings)

    # Secret redaction never leaks sensitive keys
    redacted = redact_sensitive_dict(
        {
            "event": "login",
            "password": "MySecretPassword1!",
            "nested": {"totp_code": "123456", "api_key": "ubp_live_abc.xyz", "safe": "ok"},
        }
    )
    assert redacted["password"] == "[REDACTED]"
    assert redacted["nested"]["totp_code"] == "[REDACTED]"
    assert redacted["nested"]["api_key"] == "[REDACTED]"
    assert redacted["nested"]["safe"] == "ok"


async def test_account_lifecycle_password_policy_mfa_passwordless_and_oidc(
    m2_client: AsyncClient,
    m2_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    admin_data = await _login(m2_client, "m2-iam-admin@ubp-corp.com", "M2IamAdminPassword123!")
    admin_headers = {"Authorization": f"Bearer {admin_data['access_token']}"}
    suffix = uuid4().hex[:6].lower()

    # 1. Weak password rejected by SecurityPolicy
    weak_resp = await m2_client.post(
        "/api/v1/internal/users",
        headers=admin_headers,
        json={
            "email": f"weak-{suffix}@ubp-corp.com",
            "full_name": "Weak User",
            "password": "lowercaseonly",
            "account_type": "internal",
        },
    )
    assert weak_resp.status_code == 400
    assert weak_resp.json()["error"]["code"] == "WEAK_PASSWORD"

    # 2. Create internal user with unique username + test duplicate rejection + profile update
    user_email = f"iam-user-{suffix}@ubp-corp.com"
    create_resp = await m2_client.post(
        "/api/v1/internal/users",
        headers=admin_headers,
        json={
            "email": user_email,
            "username": f"iam_{suffix}",
            "full_name": "IAM Test User",
            "password": "StrongPassword123!",
            "account_type": "internal",
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    user_id = create_resp.json()["data"]["id"]

    # Privilege escalation via extra field on profile PATCH rejected (422)
    esc_patch = await m2_client.patch(
        f"/api/v1/internal/identity/users/{user_id}",
        headers=admin_headers,
        json={"full_name": "Updated", "account_type": "internal", "mfa_enabled": True},
    )
    assert esc_patch.status_code == 422

    # Valid profile update + paginated search
    upd_resp = await m2_client.patch(
        f"/api/v1/internal/identity/users/{user_id}",
        headers=admin_headers,
        json={"full_name": "IAM Updated User", "phone": "+1-555-0100"},
    )
    assert upd_resp.status_code == 200
    assert upd_resp.json()["data"]["full_name"] == "IAM Updated User"

    search_resp = await m2_client.get(
        "/api/v1/internal/identity/users",
        headers=admin_headers,
        params={"q": f"iam_{suffix}"},
    )
    assert search_resp.status_code == 200
    assert search_resp.json()["pagination"]["total_items"] == 1

    # 3. Email verification resend + verify (single-use)
    resend_resp = await m2_client.post(
        "/api/v1/auth/resend-verification", json={"email": user_email}
    )
    assert resend_resp.status_code == 200
    verify_tok = resend_resp.json()["data"]["debug_verification_token"]
    assert verify_tok is not None
    assert (
        await m2_client.post("/api/v1/auth/verify-email", json={"token": verify_tok})
    ).status_code == 200
    # Reusing verification token fails
    assert (
        await m2_client.post("/api/v1/auth/verify-email", json={"token": verify_tok})
    ).status_code == 400

    # 4. Password change revokes other sessions & enforces password history
    sess1 = await _login(m2_client, user_email, "StrongPassword123!")
    sess2 = await _login(m2_client, user_email, "StrongPassword123!")
    h1 = {"Authorization": f"Bearer {sess1['access_token']}"}
    h2 = {"Authorization": f"Bearer {sess2['access_token']}"}

    chg = await m2_client.post(
        "/api/v1/auth/change-password",
        headers=h1,
        json={"current_password": "StrongPassword123!", "new_password": "NewStrongPassword456!"},
    )
    assert chg.status_code == 200, chg.text
    # Session 1 stays valid, Session 2 immediately revoked!
    assert (await m2_client.get("/api/v1/auth/me", headers=h1)).status_code == 200
    assert (await m2_client.get("/api/v1/auth/me", headers=h2)).status_code == 401

    # Reusing previous password rejected by password history
    reuse_pwd = await m2_client.post(
        "/api/v1/auth/change-password",
        headers=h1,
        json={"current_password": "NewStrongPassword456!", "new_password": "StrongPassword123!"},
    )
    assert reuse_pwd.status_code == 400
    assert reuse_pwd.json()["error"]["code"] == "PASSWORD_REUSED"

    # Outbox event created for password change
    async with m2_session_factory() as s:
        outbox = (
            (
                await s.execute(
                    select(OutboxEvent).where(OutboxEvent.event_name == "identity.password.changed")
                )
            )
            .scalars()
            .all()
        )
        assert len(outbox) >= 1

    # 5. MFA TOTP enrollment, encryption at rest, replay protection, recovery code, admin reset
    enroll = await m2_client.post(
        "/api/v1/auth/mfa/enroll", headers=h1, json={"label": "Primary Phone"}
    )
    assert enroll.status_code == 200, enroll.text
    method_id = enroll.json()["data"]["method_id"]
    totp_secret = enroll.json()["data"]["secret"]

    # Secret MUST be encrypted at rest in PostgreSQL (not stored in plaintext!)
    async with m2_session_factory() as s:
        method_row = await s.get(UserMFAMethod, UUID(method_id))
        assert method_row is not None
        assert method_row.secret_encrypted.startswith("v1:")
        assert totp_secret not in method_row.secret_encrypted

    totp_code = generate_totp_code(totp_secret)
    verify_mfa = await m2_client.post(
        "/api/v1/auth/mfa/verify-setup",
        headers=h1,
        json={"method_id": method_id, "code": totp_code},
    )
    assert verify_mfa.status_code == 200, verify_mfa.text
    recovery_codes = verify_mfa.json()["data"]["recovery_codes"]
    assert len(recovery_codes) == 10

    # Recovery codes MUST be stored hashed, never plaintext
    async with m2_session_factory() as s:
        rc_rows = (
            (
                await s.execute(
                    select(UserMFARecoveryCode).where(UserMFARecoveryCode.user_id == UUID(user_id))
                )
            )
            .scalars()
            .all()
        )
        assert len(rc_rows) == 10
        assert all(rc.code_hash != recovery_codes[0] for rc in rc_rows)

    # Login now requires MFA challenge!
    mfa_login = await _login(m2_client, user_email, "NewStrongPassword456!")
    assert mfa_login["mfa_required"] is True
    assert mfa_login["access_token"] is None
    challenge_tok = str(mfa_login["mfa_challenge_token"])

    # Replaying the exact same TOTP code used during setup MUST be rejected (replay protection)
    replay_resp = await m2_client.post(
        "/api/v1/auth/mfa/challenge",
        json={"mfa_challenge_token": challenge_tok, "code": totp_code},
    )
    assert replay_resp.status_code == 401

    # Completing challenge with a single-use recovery code succeeds
    rc_resp = await m2_client.post(
        "/api/v1/auth/mfa/challenge",
        json={"mfa_challenge_token": challenge_tok, "code": recovery_codes[0]},
    )
    assert rc_resp.status_code == 200, rc_resp.text
    assert rc_resp.json()["data"]["access_token"] is not None

    # Reusing the same recovery code is rejected!
    rc_reuse = await m2_client.post(
        "/api/v1/auth/mfa/challenge",
        json={"mfa_challenge_token": challenge_tok, "code": recovery_codes[0]},
    )
    assert rc_reuse.status_code == 401

    # Admin MFA reset disables MFA & revokes sessions
    reset_mfa = await m2_client.post(
        f"/api/v1/internal/identity/users/{user_id}/mfa/reset",
        headers=admin_headers,
        json={"reason": "Lost authenticator device"},
    )
    assert reset_mfa.status_code == 200
    assert (await m2_client.get("/api/v1/auth/me", headers=h1)).status_code == 401

    # 6. Passwordless login flow (single-use)
    pl_req = await m2_client.post("/api/v1/auth/passwordless/request", json={"email": user_email})
    assert pl_req.status_code == 200
    pl_tok = pl_req.json()["data"]["debug_login_token"]
    assert pl_tok is not None
    pl_ver = await m2_client.post("/api/v1/auth/passwordless/verify", json={"token": pl_tok})
    assert pl_ver.status_code == 200
    pl_headers = {"Authorization": f"Bearer {pl_ver.json()['data']['access_token']}"}
    # Reusing passwordless token fails
    assert (
        await m2_client.post("/api/v1/auth/passwordless/verify", json={"token": pl_tok})
    ).status_code == 401

    # 7. External OIDC provider & takeover-safe account linking/unlinking
    idp_resp = await m2_client.post(
        "/api/v1/internal/identity/providers",
        headers=admin_headers,
        json={
            "code": f"okta-{suffix}",
            "name": "Corporate Okta",
            "protocol": "oidc",
            "issuer_url": "https://corp.okta.com/oauth2/default",
            "client_id": "client-123",
            "client_secret": "super-secret-oidc-client-credential",
        },
    )
    assert idp_resp.status_code == 201, idp_resp.text
    idp_id = idp_resp.json()["data"]["id"]

    # Verify OIDC client secret is encrypted at rest
    async with m2_session_factory() as s:
        await s.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
        idp_row = await s.get(ExternalIdentityProvider, UUID(idp_id))
        assert idp_row is not None and idp_row.client_secret_encrypted is not None
        assert idp_row.client_secret_encrypted.startswith("v1:")
        assert "super-secret-oidc" not in idp_row.client_secret_encrypted

    # Wrong password blocks linking (takeover protection)
    bad_link = await m2_client.post(
        "/api/v1/auth/external-identities/link",
        headers=pl_headers,
        json={
            "provider_id": idp_id,
            "external_subject": f"sub-{suffix}",
            "password": "WrongPassword999!",
        },
    )
    assert bad_link.status_code == 401

    good_link = await m2_client.post(
        "/api/v1/auth/external-identities/link",
        headers=pl_headers,
        json={
            "provider_id": idp_id,
            "external_subject": f"sub-{suffix}",
            "external_email": user_email,
            "password": "NewStrongPassword456!",
        },
    )
    assert good_link.status_code == 201
    link_id = good_link.json()["data"]["id"]
    assert (
        await m2_client.delete(f"/api/v1/auth/external-identities/{link_id}", headers=pl_headers)
    ).status_code == 200

    # 8. Deactivate -> login blocked -> reactivate -> archive
    assert (
        await m2_client.post(
            f"/api/v1/internal/identity/users/{user_id}/deactivate",
            headers=admin_headers,
            json={"reason": "Temporary leave"},
        )
    ).status_code == 200
    assert (
        await m2_client.post(
            "/api/v1/auth/login",
            json={"email": user_email, "password": "NewStrongPassword456!"},
        )
    ).status_code == 403
    assert (
        await m2_client.post(
            f"/api/v1/internal/identity/users/{user_id}/reactivate", headers=admin_headers
        )
    ).status_code == 200
    assert (
        await m2_client.post(
            f"/api/v1/internal/identity/users/{user_id}/archive",
            headers=admin_headers,
            json={"reason": "Offboarded"},
        )
    ).status_code == 200


async def test_rbac_anti_escalation_service_accounts_api_keys_and_rls_isolation(
    m2_client: AsyncClient,
    m2_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    admin_data = await _login(m2_client, "m2-iam-admin@ubp-corp.com", "M2IamAdminPassword123!")
    admin_headers = {"Authorization": f"Bearer {admin_data['access_token']}"}
    admin_user_id = str(admin_data["user"]["id"])  # type: ignore[index]
    suffix = uuid4().hex[:6].lower()

    # 1. Create two isolated client tenants (Tenant A and Tenant B)
    t_a_id = UUID(
        (
            await m2_client.post(
                "/api/v1/internal/tenants",
                headers=admin_headers,
                json={"name": f"IAM Tenant A {suffix}", "slug": f"iam-ta-{suffix}"},
            )
        ).json()["data"]["id"]
    )
    t_b_id = UUID(
        (
            await m2_client.post(
                "/api/v1/internal/tenants",
                headers=admin_headers,
                json={"name": f"IAM Tenant B {suffix}", "slug": f"iam-tb-{suffix}"},
            )
        ).json()["data"]["id"]
    )

    # Create tenant admin users for Tenant A and Tenant B
    ta_email = f"ta-admin-{suffix}@ubp-corp.com"
    tb_email = f"tb-admin-{suffix}@ubp-corp.com"
    ta_user_id = UUID(
        (
            await m2_client.post(
                "/api/v1/internal/users",
                headers=admin_headers,
                json={
                    "email": ta_email,
                    "full_name": "Tenant A Admin",
                    "password": "TenantAdminPass123!",
                    "account_type": "tenant",
                },
            )
        ).json()["data"]["id"]
    )
    tb_user_id = UUID(
        (
            await m2_client.post(
                "/api/v1/internal/users",
                headers=admin_headers,
                json={
                    "email": tb_email,
                    "full_name": "Tenant B Admin",
                    "password": "TenantAdminPass123!",
                    "account_type": "tenant",
                },
            )
        ).json()["data"]["id"]
    )

    # Bind memberships and tenant_admin roles under RLS
    async with m2_session_factory() as s:
        for tid, uid in ((t_a_id, ta_user_id), (t_b_id, tb_user_id)):
            await s.execute(
                text("SELECT set_config('app.current_tenant_id', :tid, true)"),
                {"tid": str(tid)},
            )
            s.add(TenantMembership(tenant_id=tid, user_id=uid, status="active"))
            t_admin_role = (
                await s.execute(
                    select(Role).where(Role.tenant_id == tid, Role.code == "tenant_admin")
                )
            ).scalar_one()
            s.add(UserRole(user_id=uid, role_id=t_admin_role.id, tenant_id=tid))
        await s.commit()

    ta_login = await _login(m2_client, ta_email, "TenantAdminPass123!", tenant_id=t_a_id)
    tb_login = await _login(m2_client, tb_email, "TenantAdminPass123!", tenant_id=t_b_id)
    ta_headers = {"Authorization": f"Bearer {ta_login['access_token']}"}
    tb_headers = {"Authorization": f"Bearer {tb_login['access_token']}"}

    # 2. RBAC Anti-Escalation: Tenant admin CANNOT create role with internal platform permissions!
    esc_role = await m2_client.post(
        "/api/v1/tenant/identity/roles",
        headers=ta_headers,
        json={
            "code": f"evil_{suffix}",
            "name": "Evil Role",
            "permission_codes": ["platform:dashboard:read"],
        },
    )
    assert esc_role.status_code == 403

    # Self-assignment of roles blocked (403)
    async with m2_session_factory() as s:
        super_role = (
            await s.execute(
                select(Role).where(Role.tenant_id.is_(None), Role.code == "platform_super_admin")
            )
        ).scalar_one()
        super_role_id = str(super_role.id)

    self_assign = await m2_client.post(
        f"/api/v1/internal/users/{admin_user_id}/roles",
        headers=admin_headers,
        json={"role_id": super_role_id},
    )
    assert self_assign.status_code == 403

    # Assigning internal role to a tenant account blocked (403)
    cross_acct_assign = await m2_client.post(
        f"/api/v1/internal/users/{ta_user_id}/roles",
        headers=admin_headers,
        json={"role_id": super_role_id},
    )
    assert cross_acct_assign.status_code == 403

    # 3. Tenant Service Account + API Key lifecycle + Hash-Only Persistence + Rotation + Revocation
    # Tenant SA cannot request internal permissions (403)
    bad_sa = await m2_client.post(
        "/api/v1/tenant/security/service-accounts",
        headers=ta_headers,
        json={"name": "Bad SA", "permission_codes": ["identity:user:manage"]},
    )
    assert bad_sa.status_code == 403

    sa_resp = await m2_client.post(
        "/api/v1/tenant/security/service-accounts",
        headers=ta_headers,
        json={"name": "Tenant A Bot", "permission_codes": ["tenant:settings:read"]},
    )
    assert sa_resp.status_code == 201, sa_resp.text
    sa_id = sa_resp.json()["data"]["id"]

    key_resp = await m2_client.post(
        f"/api/v1/tenant/security/service-accounts/{sa_id}/api-keys",
        headers=ta_headers,
        json={"name": "Primary Key", "permission_codes": ["tenant:settings:read"]},
    )
    assert key_resp.status_code == 201, key_resp.text
    key_id = key_resp.json()["data"]["api_key"]["id"]
    raw_key = key_resp.json()["data"]["plaintext_key"]

    # Plaintext key is NEVER stored in DB (only SHA-256 hash)
    async with m2_session_factory() as s:
        await s.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
        key_row = await s.get(APIKey, UUID(key_id))
        assert key_row is not None
        assert key_row.key_hash != raw_key

    # Authenticate using X-API-Key -> succeeds for Tenant A, blocked for Tenant B header!
    whoami_ok = await m2_client.get(
        "/api/v1/auth/api-key/whoami",
        headers={"X-API-Key": raw_key, "X-Tenant-ID": str(t_a_id)},
    )
    assert whoami_ok.status_code == 200, whoami_ok.text
    assert whoami_ok.json()["data"]["tenant_id"] == str(t_a_id)

    whoami_cross = await m2_client.get(
        "/api/v1/auth/api-key/whoami",
        headers={"X-API-Key": raw_key, "X-Tenant-ID": str(t_b_id)},
    )
    assert whoami_cross.status_code == 403

    # Rotate API key -> old key immediately returns 401, new key works!
    rot_resp = await m2_client.post(
        f"/api/v1/tenant/security/api-keys/{key_id}/rotate", headers=ta_headers
    )
    assert rot_resp.status_code == 200
    new_key_id = rot_resp.json()["data"]["api_key"]["id"]
    new_raw_key = rot_resp.json()["data"]["plaintext_key"]

    assert (
        await m2_client.get("/api/v1/auth/api-key/whoami", headers={"X-API-Key": raw_key})
    ).status_code == 401
    assert (
        await m2_client.get("/api/v1/auth/api-key/whoami", headers={"X-API-Key": new_raw_key})
    ).status_code == 200

    # Revoke rotated key -> immediately returns 401
    assert (
        await m2_client.post(
            f"/api/v1/tenant/security/api-keys/{new_key_id}/revoke", headers=ta_headers
        )
    ).status_code == 200
    assert (
        await m2_client.get("/api/v1/auth/api-key/whoami", headers={"X-API-Key": new_raw_key})
    ).status_code == 401

    # 4. PostgreSQL FORCE RLS Verification under ubp_app (NOBYPASSRLS):
    # Tenant B MUST see ZERO of Tenant A's service accounts, API keys, or security events!
    tb_sas = (
        await m2_client.get("/api/v1/tenant/security/service-accounts", headers=tb_headers)
    ).json()["data"]
    assert all(sa["id"] != sa_id for sa in tb_sas)

    tb_events = (await m2_client.get("/api/v1/tenant/security/events", headers=tb_headers)).json()[
        "data"
    ]
    assert all(ev["tenant_id"] == str(t_b_id) for ev in tb_events)

    # Direct DB-level RLS verification using ubp_app with tenant B context
    async with m2_session_factory() as rls_s:
        role_info = (
            await rls_s.execute(
                text(
                    "SELECT current_user, rolsuper, rolbypassrls "
                    "FROM pg_roles WHERE rolname = current_user"
                )
            )
        ).one()
        assert role_info[0] == "ubp_app"
        assert role_info[1] is False and role_info[2] is False

        await rls_s.execute(text("SELECT set_config('app.current_scope', 'tenant', true)"))
        await rls_s.execute(
            text("SELECT set_config('app.current_tenant_id', :tid, true)"),
            {"tid": str(t_b_id)},
        )
        leaked_sa = (
            await rls_s.execute(select(ServiceAccount).where(ServiceAccount.id == UUID(sa_id)))
        ).scalar_one_or_none()
        assert leaked_sa is None

        leaked_events = (
            (await rls_s.execute(select(SecurityEvent).where(SecurityEvent.tenant_id == t_a_id)))
            .scalars()
            .all()
        )
        assert len(leaked_events) == 0

    # 5. OpenAPI specification validation
    openapi_resp = await m2_client.get("/api/v1/openapi.json")
    assert openapi_resp.status_code == 200
    paths = openapi_resp.json()["paths"]
    assert "/api/v1/auth/mfa/enroll" in paths
    assert "/api/v1/internal/security/service-accounts" in paths
    assert "/api/v1/tenant/security/events" in paths
