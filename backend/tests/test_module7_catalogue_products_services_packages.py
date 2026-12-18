"""Module 7 tests: Catalogues, Categories, Products, Services, Packages, Features & RBAC."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings, get_settings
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
async def m7_session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    db_url, _ = _requires_pg_and_redis()
    engine = create_async_engine(db_url, echo=False)
    factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with factory() as session, session.begin():
        await seed_permissions_and_internal_roles(session)
        await ensure_bootstrap_super_admin(
            session,
            email="m7-admin@ubp-corp.com",
            password="M7AdminPassword!123",
            full_name="Module7 Catalogue Admin",
        )
        # Second super admin for Separation of Duties approvals
        await ensure_bootstrap_super_admin(
            session,
            email="m7-approver@ubp-corp.com",
            password="M7ApproverPass!123",
            full_name="Module7 Catalogue Approver",
        )
        # Limited user with platform_operator (no catalogue:cost:read)
        limited = (
            await session.execute(
                text("SELECT id FROM core.users WHERE email = 'm7-nocost@ubp-corp.com'")
            )
        ).scalar_one_or_none()
        if limited is None:
            u = User(
                email="m7-nocost@ubp-corp.com",
                password_hash=hash_password("M7NoCostPass!123"),
                full_name="Module7 NoCost User",
                account_type="internal",
                status="active",
                email_verified=True,
            )
            session.add(u)
            await session.flush()
            op_role = (
                await session.execute(
                    text("SELECT id FROM core.roles WHERE code = 'platform_operator'")
                )
            ).scalar_one_or_none()
            if op_role is not None:
                session.add(UserRole(user_id=u.id, role_id=op_role))
        # Ensure a role with products:read but without catalogue:cost:read
        viewer_role = (
            await session.execute(
                text("SELECT id FROM core.roles WHERE code = 'm7_viewer_nocost'")
            )
        ).scalar_one_or_none()
        if viewer_role is None:
            r = Role(
                code="m7_viewer_nocost",
                name="M7 Viewer No Cost",
                scope="internal",
                description="M7 Viewer No Cost",
            )
            session.add(r)
            await session.flush()
            await session.execute(
                text(
                    "INSERT INTO core.role_permissions (role_id, permission_id) "
                    "SELECT :rid, id FROM core.permissions "
                    "WHERE code IN ('catalogue:read', 'products:read', 'catalogue:export')"
                ),
                {"rid": r.id},
            )
            u_id = (
                await session.execute(
                    text("SELECT id FROM core.users WHERE email = 'm7-nocost@ubp-corp.com'")
                )
            ).scalar_one()
            session.add(UserRole(user_id=u_id, role_id=r.id))
        await session.commit()
    try:
        yield factory
    finally:
        await engine.dispose()


@pytest.fixture
async def m7_client(
    m7_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncClient]:
    db_url, redis_url = _requires_pg_and_redis()
    settings = Settings(
        app_env="development",
        database_url=db_url,
        database_migration_url=TEST_ADMIN_DATABASE_URL or db_url,
        redis_url=redis_url,
        jwt_secret_key="test-module7-secret-key-at-least-32-bytes-long",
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
async def test_m7_catalogue_lifecycle_sod_categories_products_services_packages(
    m7_client: AsyncClient,
) -> None:
    admin_tok = await _login(m7_client, "m7-admin@ubp-corp.com", "M7AdminPassword!123")
    approver_tok = await _login(m7_client, "m7-approver@ubp-corp.com", "M7ApproverPass!123")
    nocost_tok = await _login(m7_client, "m7-nocost@ubp-corp.com", "M7NoCostPass!123")

    admin_hdr = {"Authorization": f"Bearer {admin_tok}"}
    approver_hdr = {"Authorization": f"Bearer {approver_tok}"}
    nocost_hdr = {"Authorization": f"Bearer {nocost_tok}"}

    # 1. Create Company (Module 1 integration)
    comp_resp = await m7_client.post(
        "/api/v1/internal/organization/companies",
        headers=admin_hdr,
        json={
            "name": f"M7 Corp {uuid4().hex[:6]}",
            "legal_name": f"M7 Corp {uuid4().hex[:6]} LLC",
            "code": f"M7C{uuid4().hex[:6].upper()}",
        },
    )
    assert comp_resp.status_code in (200, 201), comp_resp.text
    company_id = comp_resp.json()["data"]["id"]

    # 2. Create Catalogue & test Separation of Duties on Approval
    cat_resp = await m7_client.post(
        "/api/v1/internal/catalogues",
        headers=admin_hdr,
        json={
            "company_id": company_id,
            "code": f"STD-{uuid4().hex[:6].upper()}",
            "name": "Enterprise Solutions Catalogue",
            "catalogue_type": "enterprise",
            "visibility": "public_published",
            "is_default": True,
        },
    )
    assert cat_resp.status_code == 201, cat_resp.text
    cat_id = cat_resp.json()["id"]

    rev_resp = await m7_client.post(
        f"/api/v1/internal/catalogues/{cat_id}/submit-review",
        headers=admin_hdr,
        json={"reason": "Ready for commercial review"},
    )
    assert rev_resp.status_code == 200
    assert rev_resp.json()["status"] == "in_review"

    # Same actor cannot approve own submission
    sod_fail = await m7_client.post(
        f"/api/v1/internal/catalogues/{cat_id}/approve",
        headers=admin_hdr,
        json={"reason": "Self approve attempt"},
    )
    assert sod_fail.status_code == 403

    # Distinct approver succeeds, then publish
    app_resp = await m7_client.post(
        f"/api/v1/internal/catalogues/{cat_id}/approve",
        headers=approver_hdr,
        json={"reason": "Approved by commercial director"},
    )
    assert app_resp.status_code == 200
    pub_resp = await m7_client.post(
        f"/api/v1/internal/catalogues/{cat_id}/publish",
        headers=admin_hdr,
        json={"change_summary": "Initial v1 release"},
    )
    assert pub_resp.status_code == 200
    assert pub_resp.json()["status"] == "published"

    # Published catalogue is immutable until new-version is created
    imm_resp = await m7_client.patch(
        f"/api/v1/internal/catalogues/{cat_id}",
        headers=admin_hdr,
        json={"version": pub_resp.json()["version"], "name": "Mutate Published"},
    )
    assert imm_resp.status_code == 409

    # 3. Hierarchical Categories + DB-level cycle prevention
    p_cat = await m7_client.post(
        "/api/v1/internal/catalogues/categories",
        headers=admin_hdr,
        json={
            "company_id": company_id,
            "domain_type": "product",
            "code": "AI-SUITE",
            "name": "AI & Automation",
        },
    )
    assert p_cat.status_code == 201
    c_cat = await m7_client.post(
        "/api/v1/internal/catalogues/categories",
        headers=admin_hdr,
        json={
            "company_id": company_id,
            "domain_type": "product",
            "parent_id": p_cat.json()["id"],
            "code": "CHATBOTS",
            "name": "AI Chatbots",
        },
    )
    assert c_cat.status_code == 201
    cycle_resp = await m7_client.patch(
        f"/api/v1/internal/catalogues/categories/{p_cat.json()['id']}",
        headers=admin_hdr,
        json={"parent_id": c_cat.json()["id"]},
    )
    assert cycle_resp.status_code == 409

    # 4. Product creation, internal cost redaction, publication & deletion protection
    prod_resp = await m7_client.post(
        "/api/v1/internal/catalogues/products",
        headers=admin_hdr,
        json={
            "company_id": company_id,
            "catalogue_id": cat_id,
            "category_id": c_cat.json()["id"],
            "sku": f"BOT-{uuid4().hex[:6].upper()}",
            "name": "Enterprise AI Chatbot",
            "product_type": "saas",
            "tags_json": ["ai", "chatbot"],
            "internal_cost_amount": "120.5000",
            "internal_cost_currency": "USD",
            "tax_classification_code": "SAAS-STD",
        },
    )
    assert prod_resp.status_code == 201, prod_resp.text
    prod_id = prod_resp.json()["id"]
    assert prod_resp.json()["internal_cost_amount"] == "120.5000"

    # User without catalogue:cost:read cannot see internal_cost_amount
    nocost_get = await m7_client.get(
        f"/api/v1/internal/catalogues/products/{prod_id}", headers=nocost_hdr
    )
    assert nocost_get.status_code == 200
    assert nocost_get.json()["internal_cost_amount"] is None

    # Publish product -> immutable -> cannot delete
    for st in ("in_review", "approved", "published"):
        tr = await m7_client.post(
            f"/api/v1/internal/catalogues/products/{prod_id}/transition?target_status={st}",
            headers=admin_hdr,
            json={"reason": f"Move to {st}"},
        )
        assert tr.status_code == 200, tr.text

    del_pub = await m7_client.delete(
        f"/api/v1/internal/catalogues/products/{prod_id}", headers=admin_hdr
    )
    assert del_pub.status_code == 409

    # 5. SLA & Service creation + publication
    sla_resp = await m7_client.post(
        "/api/v1/internal/catalogues/slas",
        headers=admin_hdr,
        json={
            "company_id": company_id,
            "sla_code": f"ENT-SLA-{uuid4().hex[:4].upper()}",
            "name": "Enterprise 24x7 SLA",
            "support_tier": "enterprise",
            "availability_target_percent": "99.950",
            "response_time_minutes": 15,
            "resolution_time_minutes": 240,
            "support_hours": "24x7",
        },
    )
    assert sla_resp.status_code == 201
    svc_resp = await m7_client.post(
        "/api/v1/internal/catalogues/services",
        headers=admin_hdr,
        json={
            "company_id": company_id,
            "catalogue_id": cat_id,
            "service_code": f"IMPL-{uuid4().hex[:6].upper()}",
            "name": "AI Chatbot Implementation",
            "service_type": "implementation",
            "sla_definition_id": sla_resp.json()["id"],
            "deliverables_json": [{"name": "Bot Deployment", "milestone": "Go-Live"}],
        },
    )
    assert svc_resp.status_code == 201
    svc_id = svc_resp.json()["id"]

    # 6. Packages & Circular Composition Prevention
    pkg_a = await m7_client.post(
        "/api/v1/internal/catalogues/packages",
        headers=admin_hdr,
        json={
            "company_id": company_id,
            "catalogue_id": cat_id,
            "package_code": f"PKGA-{uuid4().hex[:5].upper()}",
            "name": "AI Starter Bundle",
            "bundle_discount_percent": "10.00",
        },
    )
    assert pkg_a.status_code == 201
    pkg_a_id = pkg_a.json()["id"]

    pkg_b = await m7_client.post(
        "/api/v1/internal/catalogues/packages",
        headers=admin_hdr,
        json={
            "company_id": company_id,
            "catalogue_id": cat_id,
            "package_code": f"PKGB-{uuid4().hex[:5].upper()}",
            "name": "AI Enterprise Bundle",
        },
    )
    assert pkg_b.status_code == 201
    pkg_b_id = pkg_b.json()["id"]

    # Add product & service to Package A, then nest Package A inside Package B
    c1 = await m7_client.post(
        f"/api/v1/internal/catalogues/packages/{pkg_a_id}/components",
        headers=admin_hdr,
        json={"component_type": "product", "component_id": prod_id, "default_quantity": 1},
    )
    assert c1.status_code == 201
    c2 = await m7_client.post(
        f"/api/v1/internal/catalogues/packages/{pkg_a_id}/components",
        headers=admin_hdr,
        json={"component_type": "service", "component_id": svc_id, "default_quantity": 1},
    )
    assert c2.status_code == 201
    c3 = await m7_client.post(
        f"/api/v1/internal/catalogues/packages/{pkg_b_id}/components",
        headers=admin_hdr,
        json={"component_type": "package", "component_id": pkg_a_id, "default_quantity": 1},
    )
    assert c3.status_code == 201

    # Circular composition: Package A cannot include Package B
    circ = await m7_client.post(
        f"/api/v1/internal/catalogues/packages/{pkg_a_id}/components",
        headers=admin_hdr,
        json={"component_type": "package", "component_id": pkg_b_id, "default_quantity": 1},
    )
    assert circ.status_code == 409

    # Features
    feat = await m7_client.post(
        "/api/v1/internal/catalogues/features",
        headers=admin_hdr,
        json={
            "company_id": company_id,
            "feature_code": f"max_chatbots_{uuid4().hex[:4]}",
            "name": "Max Chatbot Deployments",
            "value_type": "numeric",
            "default_value_json": {"value": 5},
        },
    )
    assert feat.status_code == 201
    link_f = await m7_client.post(
        f"/api/v1/internal/catalogues/offerings/package/{pkg_a_id}/features?company_id={company_id}",
        headers=admin_hdr,
        json={"feature_id": feat.json()["id"], "value_json": {"value": 10}, "is_included": True},
    )
    assert link_f.status_code == 201
