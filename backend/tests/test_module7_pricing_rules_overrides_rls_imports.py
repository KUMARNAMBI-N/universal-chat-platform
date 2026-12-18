"""Module 7 tests: Pricing Engine, Price Books, Rules, Client Overrides, RLS, CSV & Celery."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings, get_settings
from app.core.security import hash_password
from app.core.tenant_context import apply_tenant_rls_context
from app.infrastructure import redis as redis_infra
from app.infrastructure.database import dispose_db_engine, init_db_engine
from app.infrastructure.redis import close_redis_client
from app.main import create_app
from app.modules.catalogue.models_pricing import ClientCommercialOverride
from app.modules.catalogue.tasks import (
    run_catalogue_completeness_audit,
    run_scheduled_catalogue_maintenance,
)
from app.modules.clients.models import Client
from app.modules.identity.models import User, UserRole, UserSession
from app.modules.identity.seeder import (
    ensure_bootstrap_super_admin,
    seed_default_tenant_roles,
    seed_permissions_and_internal_roles,
)
from app.modules.tenants.models import Tenant, TenantMembership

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
async def m7p_session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    db_url, _ = _requires_pg_and_redis()
    engine = create_async_engine(db_url, echo=False)
    factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with factory() as session, session.begin():
        await seed_permissions_and_internal_roles(session)
        await ensure_bootstrap_super_admin(
            session,
            email="m7p-admin@ubp-corp.com",
            password="M7PAdminPassword!123",
            full_name="Module7 Pricing Admin",
        )
        await ensure_bootstrap_super_admin(
            session,
            email="m7p-approver@ubp-corp.com",
            password="M7PApproverPass!123",
            full_name="Module7 Pricing Approver",
        )
        await session.commit()
    try:
        yield factory
    finally:
        await engine.dispose()


@pytest.fixture
async def m7p_client(
    m7p_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncClient]:
    db_url, redis_url = _requires_pg_and_redis()
    settings = Settings(
        app_env="development",
        database_url=db_url,
        database_migration_url=TEST_ADMIN_DATABASE_URL or db_url,
        redis_url=redis_url,
        jwt_secret_key="test-module7p-secret-key-at-least-32-bytes-long",
        auth_rate_limit_enabled=False,
    )
    init_db_engine(settings)
    redis_infra._redis_client = None
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
    await close_redis_client()
    await dispose_db_engine()


async def _login(client: AsyncClient, email: str, password: str) -> str:
    resp = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password, "scope": "internal"},
    )
    assert resp.status_code == 200, resp.text
    return str(resp.json()["data"]["access_token"])


@pytest.mark.asyncio
async def test_m7_pricing_pricebooks_fx_rules_csv_and_analytics(
    m7p_client: AsyncClient,
    m7p_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    admin_tok = await _login(m7p_client, "m7p-admin@ubp-corp.com", "M7PAdminPassword!123")
    approver_tok = await _login(m7p_client, "m7p-approver@ubp-corp.com", "M7PApproverPass!123")
    admin_hdr = {"Authorization": f"Bearer {admin_tok}"}
    approver_hdr = {"Authorization": f"Bearer {approver_tok}"}

    comp_resp = await m7p_client.post(
        "/api/v1/internal/organization/companies",
        headers=admin_hdr,
        json={
            "name": f"M7P Corp {uuid4().hex[:6]}",
            "legal_name": f"M7P Corp {uuid4().hex[:6]} LLC",
            "code": f"M7P{uuid4().hex[:6].upper()}",
        },
    )
    assert comp_resp.status_code in (200, 201), comp_resp.text
    company_id = comp_resp.json()["data"]["id"]

    cat_resp = await m7p_client.post(
        "/api/v1/internal/catalogues",
        headers=admin_hdr,
        json={
            "company_id": company_id,
            "code": f"CAT-{uuid4().hex[:5].upper()}",
            "name": "Pricing Catalogue",
            "visibility": "public_published",
        },
    )
    cat_id = cat_resp.json()["id"]

    prod_resp = await m7p_client.post(
        "/api/v1/internal/catalogues/products",
        headers=admin_hdr,
        json={
            "company_id": company_id,
            "catalogue_id": cat_id,
            "sku": f"SEAT-{uuid4().hex[:5].upper()}",
            "name": "Platform Seat",
            "product_type": "saas",
            "internal_cost_amount": "5.0000",
            "internal_cost_currency": "USD",
        },
    )
    assert prod_resp.status_code == 201
    prod_id = prod_resp.json()["id"]

    # 1. Tiered Pricing Model + Separation of Duties approval
    pm_resp = await m7p_client.post(
        "/api/v1/internal/catalogues/pricing-models",
        headers=admin_hdr,
        json={
            "company_id": company_id,
            "code": f"TIER-{uuid4().hex[:5].upper()}",
            "name": "Tiered Per-Seat",
            "pricing_type": "tiered",
            "billing_interval": "monthly",
            "currency": "USD",
            "setup_fee_amount": "100.00",
            "tiers_json": [
                {"min_qty": 1, "max_qty": 5, "unit_amount": "20.00", "flat_amount": "0"},
                {"min_qty": 6, "max_qty": None, "unit_amount": "15.00", "flat_amount": "0"},
            ],
        },
    )
    assert pm_resp.status_code == 201, pm_resp.text
    pm_id = pm_resp.json()["id"]

    assert (
        await m7p_client.post(
            f"/api/v1/internal/catalogues/pricing-models/{pm_id}/approve", headers=admin_hdr
        )
    ).status_code == 403
    assert (
        await m7p_client.post(
            f"/api/v1/internal/catalogues/pricing-models/{pm_id}/approve", headers=approver_hdr
        )
    ).status_code == 200

    # 2. Price Book + Overlap validation + Immutable Publish
    pb_resp = await m7p_client.post(
        "/api/v1/internal/catalogues/price-books",
        headers=admin_hdr,
        json={
            "company_id": company_id,
            "code": f"PB-{uuid4().hex[:5].upper()}",
            "name": "Standard USD Price Book",
            "currency": "USD",
            "is_default": True,
        },
    )
    assert pb_resp.status_code == 201
    pb_id = pb_resp.json()["id"]

    pbi1 = await m7p_client.post(
        f"/api/v1/internal/catalogues/price-books/{pb_id}/items",
        headers=admin_hdr,
        json={
            "offering_type": "product",
            "offering_id": prod_id,
            "pricing_model_id": pm_id,
            "currency": "USD",
            "unit_price": "20.00",
            "effective_from": "2026-01-01",
            "effective_to": "2026-12-31",
        },
    )
    assert pbi1.status_code == 201

    # Overlapping effective dates rejected
    pbi_overlap = await m7p_client.post(
        f"/api/v1/internal/catalogues/price-books/{pb_id}/items",
        headers=admin_hdr,
        json={
            "offering_type": "product",
            "offering_id": prod_id,
            "currency": "USD",
            "unit_price": "18.00",
            "effective_from": "2026-06-01",
            "effective_to": "2026-12-31",
        },
    )
    assert pbi_overlap.status_code == 409

    assert (
        await m7p_client.post(
            f"/api/v1/internal/catalogues/price-books/{pb_id}/approve", headers=approver_hdr
        )
    ).status_code == 200
    assert (
        await m7p_client.post(
            f"/api/v1/internal/catalogues/price-books/{pb_id}/publish", headers=admin_hdr
        )
    ).status_code == 200

    # 3. Quote Resolution (Decimal precision: 5*20 + 2*15 + 100 setup = 230.00 USD)
    q_resp = await m7p_client.post(
        "/api/v1/internal/catalogues/quote-resolve",
        headers=admin_hdr,
        json={
            "company_id": company_id,
            "offering_type": "product",
            "offering_id": prod_id,
            "quantity": 7,
            "as_of": "2026-06-15",
        },
    )
    assert q_resp.status_code == 200, q_resp.text
    assert q_resp.json()["net_total"] == "230.00"

    # Missing FX rate must fail cleanly (never silently convert!)
    q_fx_missing = await m7p_client.post(
        "/api/v1/internal/catalogues/quote-resolve",
        headers=admin_hdr,
        json={
            "company_id": company_id,
            "offering_type": "product",
            "offering_id": prod_id,
            "quantity": 7,
            "target_currency": "EUR",
            "as_of": "2026-06-15",
        },
    )
    assert q_fx_missing.status_code == 422

    # Insert FX rate via SQL and verify conversion works
    async with m7p_session_factory() as s, s.begin():
        await s.execute(
            text(
                "INSERT INTO erp.crm_exchange_rates "
                "(id, company_id, from_currency, to_currency, rate, "
                "rate_date, effective_from, source) "
                "VALUES (:id, :cid, 'USD', 'EUR', 0.90000000, '2026-06-01', '2026-01-01', 'manual')"
            ),
            {"id": uuid4(), "cid": UUID(company_id)},
        )
    q_fx_ok = await m7p_client.post(
        "/api/v1/internal/catalogues/quote-resolve",
        headers=admin_hdr,
        json={
            "company_id": company_id,
            "offering_type": "product",
            "offering_id": prod_id,
            "quantity": 7,
            "target_currency": "EUR",
            "as_of": "2026-06-15",
        },
    )
    assert q_fx_ok.status_code == 200
    assert q_fx_ok.json()["currency"] == "EUR"
    assert q_fx_ok.json()["net_total"] == "207.00"

    # 4. Declarative Eligibility Rules
    rule_resp = await m7p_client.post(
        "/api/v1/internal/catalogues/rules",
        headers=admin_hdr,
        json={
            "company_id": company_id,
            "rule_code": f"ENT-ONLY-{uuid4().hex[:4].upper()}",
            "name": "Enterprise Segment Required",
            "rule_kind": "eligibility",
            "target_type": "product",
            "target_id": prod_id,
            "conditions_json": {"segment": {"eq": "enterprise"}},
            "effect": "require",
        },
    )
    assert rule_resp.status_code == 201
    eval_fail = await m7p_client.post(
        "/api/v1/internal/catalogues/rules/evaluate",
        headers=admin_hdr,
        json={
            "company_id": company_id,
            "target_type": "product",
            "target_id": prod_id,
            "context": {"segment": "smb"},
        },
    )
    assert eval_fail.status_code == 200
    assert eval_fail.json()["eligible"] is False

    # 5. CSV Import (Dry-run + Commit) & Analytics
    csv_data = "sku,name,product_type\nCSV-001,CSV Product One,saas\nCSV-001,Duplicate,saas\n"
    imp_dry = await m7p_client.post(
        "/api/v1/internal/catalogues/import/csv",
        headers=admin_hdr,
        json={
            "company_id": company_id,
            "catalogue_id": cat_id,
            "entity_type": "products",
            "csv_content": csv_data,
            "dry_run": True,
        },
    )
    assert imp_dry.status_code == 201
    assert imp_dry.json()["valid_rows"] == 1
    assert imp_dry.json()["error_rows"] == 1

    ana = await m7p_client.get(
        f"/api/v1/internal/catalogues/analytics/summary?company_id={company_id}",
        headers=admin_hdr,
    )
    assert ana.status_code == 200
    assert ana.json()["products_by_status"]["draft"] >= 1

    # 6. Celery task definitions registered
    assert run_scheduled_catalogue_maintenance.name == (
        "app.modules.catalogue.tasks.run_scheduled_catalogue_maintenance"
    )
    assert run_catalogue_completeness_audit.name == (
        "app.modules.catalogue.tasks.run_catalogue_completeness_audit"
    )


@pytest.mark.asyncio
async def test_m7_tenant_rls_isolation_with_nobyppassrls(
    m7p_client: AsyncClient,
    m7p_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Verify Tenant A cannot read Tenant B commercial overrides under ubp_app NOBYPASSRLS."""
    _requires_pg_and_redis()

    async with m7p_session_factory() as session, session.begin():
        await apply_tenant_rls_context(session, scope="internal", tenant_id=None)
        comp_id = (
            await session.execute(text("SELECT id FROM erp.companies LIMIT 1"))
        ).scalar_one_or_none()
        if comp_id is None:
            comp_id = uuid4()
            await session.execute(
                text(
                    "INSERT INTO erp.companies (id, name, legal_name, code) "
                    "VALUES (:id, 'RLS Co', 'RLS Co LLC', 'RLSC')"
                ),
                {"id": comp_id},
            )
        t_a = Tenant(slug=f"m7-ta-{uuid4().hex[:6]}", name="M7 Tenant A", status="active")
        t_b = Tenant(slug=f"m7-tb-{uuid4().hex[:6]}", name="M7 Tenant B", status="active")
        session.add_all([t_a, t_b])
        await session.flush()

        # Create Client records for Tenant A & Tenant B
        c_a = Client(
            company_id=comp_id,
            client_number=f"CL-A-{uuid4().hex[:4]}",
            name="Client A",
            status="active",
        )
        c_b = Client(
            company_id=comp_id,
            client_number=f"CL-B-{uuid4().hex[:4]}",
            name="Client B",
            status="active",
        )
        session.add_all([c_a, c_b])
        await session.flush()
        c_a_id, c_b_id = c_a.id, c_b.id

        # Seed tenant_admin role & user for Tenant A
        roles_a = await seed_default_tenant_roles(session, t_a.id)
        u_a_email = f"m7-ta-{uuid4().hex[:6]}@tenant-a.com"
        t_a_id_str = str(t_a.id)
        u_a = User(
            email=u_a_email,
            password_hash=hash_password("TenantAPass!123"),
            full_name="Tenant A Admin",
            account_type="tenant",
            status="active",
            email_verified=True,
        )
        session.add(u_a)
        await session.flush()
        await apply_tenant_rls_context(session, scope="tenant", tenant_id=t_a.id)
        session.add(TenantMembership(tenant_id=t_a.id, user_id=u_a.id, status="active"))
        session.add(UserRole(user_id=u_a.id, role_id=roles_a["tenant_admin"].id, tenant_id=t_a.id))
        sess_a = UserSession(
            user_id=u_a.id,
            tenant_id=t_a.id,
            token_family_id=uuid4(),
            refresh_token_hash=uuid4().hex,
            expires_at=datetime.now(UTC) + timedelta(days=1),
        )
        session.add(sess_a)
        ov_a = ClientCommercialOverride(
            company_id=comp_id,
            client_id=c_a_id,
            tenant_id=t_a.id,
            offering_type="product",
            offering_id=uuid4(),
            negotiated_price="99.0000",  # type: ignore[arg-type]
            currency="USD",
            status="active",
        )
        session.add(ov_a)
        await session.flush()

        await apply_tenant_rls_context(session, scope="tenant", tenant_id=t_b.id)
        ov_b = ClientCommercialOverride(
            company_id=comp_id,
            client_id=c_b_id,
            tenant_id=t_b.id,
            offering_type="product",
            offering_id=uuid4(),
            negotiated_price="10.0000",  # type: ignore[arg-type]
            currency="USD",
            status="active",
        )
        session.add(ov_b)
        await session.commit()

    login_resp = await m7p_client.post(
        "/api/v1/auth/login",
        json={
            "email": u_a_email,
            "password": "TenantAPass!123",
            "scope": "tenant",
            "tenant_id": t_a_id_str,
        },
    )
    assert login_resp.status_code == 200, login_resp.text
    tok_a = str(login_resp.json()["data"]["access_token"])

    # Tenant A queries /api/v1/tenant/catalogue/overrides -> MUST see only ov_a, never ov_b!
    resp = await m7p_client.get(
        "/api/v1/tenant/catalogue/overrides",
        headers={"Authorization": f"Bearer {tok_a}"},
    )
    assert resp.status_code == 200, resp.text
    ids = {row["id"] for row in resp.json()}
    assert str(ov_a.id) in ids
    assert str(ov_b.id) not in ids
