"""Module 5 Client Management tests: Master, CRM Conversion, Lifecycle, Hierarchy & Merge."""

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
async def m5_session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    db_url, _ = _requires_pg_and_redis()
    engine = create_async_engine(db_url, echo=False)
    factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with factory() as session, session.begin():
        await seed_permissions_and_internal_roles(session)
        await ensure_bootstrap_super_admin(
            session,
            email="m5-admin@ubp-corp.com",
            password="M5AdminPassword!123",
            full_name="Module5 Client Admin",
        )
        limited = (
            await session.execute(
                text("SELECT id FROM core.users WHERE email = 'm5-limited@ubp-corp.com'")
            )
        ).scalar_one_or_none()
        if limited is None:
            u = User(
                email="m5-limited@ubp-corp.com",
                password_hash=hash_password("M5LimitedPass!123"),
                full_name="Module5 Limited User",
                account_type="internal",
                status="active",
                email_verified=True,
            )
            session.add(u)
            await session.flush()
            role = (
                await session.execute(
                    text("SELECT id FROM core.roles WHERE code = 'm5_basic_viewer'")
                )
            ).scalar_one_or_none()
            if role is None:
                r_new = Role(
                    code="m5_basic_viewer",
                    name="M5 Basic Viewer",
                    description="Test role without sensitive client permissions",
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
async def m5_client(
    m5_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncClient]:
    db_url, redis_url = _requires_pg_and_redis()
    settings = Settings(
        app_env="test",
        database_url=db_url,
        redis_url=redis_url,
        jwt_secret_key="test-secret-key-for-module5-clients-32-bytes-min",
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
async def test_client_master_crm_conversion_lifecycle_hierarchy_and_merge(
    m5_client: AsyncClient,
) -> None:
    assert (
        await m5_client.get("/api/v1/internal/clients", params={"company_id": str(uuid4())})
    ).status_code == 401

    admin_h = await _login(m5_client, "m5-admin@ubp-corp.com", "M5AdminPassword!123")
    rep_h = await _login(m5_client, "m5-limited@ubp-corp.com", "M5LimitedPass!123")

    code = f"M5A-{uuid4().hex[:6].upper()}"
    c1 = (
        await m5_client.post(
            "/api/v1/internal/organization/companies",
            headers=admin_h,
            json={"name": "M5 Alpha Corp", "legal_name": "M5 Alpha Corp LLC", "code": code},
        )
    ).json()["data"]

    emp_active = (
        await m5_client.post(
            "/api/v1/internal/hr/employees",
            headers=admin_h,
            json={
                "company_id": c1["id"],
                "employee_number": f"C5A-{uuid4().hex[:5]}",
                "first_name": "Maya",
                "last_name": "Account",
                "employment_status": "active",
            },
        )
    ).json()["data"]
    emp_inactive = (
        await m5_client.post(
            "/api/v1/internal/hr/employees",
            headers=admin_h,
            json={
                "company_id": c1["id"],
                "employee_number": f"C5T-{uuid4().hex[:5]}",
                "first_name": "Former",
                "last_name": "Staff",
                "employment_status": "active",
            },
        )
    ).json()["data"]
    term_resp = await m5_client.post(
        f"/api/v1/internal/hr/employees/{emp_inactive['id']}/terminate",
        headers=admin_h,
        json={"reason": "Resigned"},
    )
    assert term_resp.status_code == 200, term_resp.text

    # Create parent client & child client + verify hierarchy cycle rejection
    parent_resp = await m5_client.post(
        "/api/v1/internal/clients",
        headers=admin_h,
        json={
            "company_id": c1["id"],
            "name": "Global Parent Client",
            "client_type": "corporate",
            "industry": "FinTech",
            "country": "US",
            "owner_employee_id": emp_active["id"],
        },
    )
    assert parent_resp.status_code == 201, parent_resp.text
    parent = parent_resp.json()["data"]

    # Unauthorized user rejected
    assert (
        await m5_client.get(
            "/api/v1/internal/clients", headers=rep_h, params={"company_id": c1["id"]}
        )
    ).status_code == 403

    child_resp = await m5_client.post(
        "/api/v1/internal/clients",
        headers=admin_h,
        json={
            "company_id": c1["id"],
            "name": "Subsidiary Client",
            "parent_client_id": parent["id"],
            "industry": "FinTech",
        },
    )
    assert child_resp.status_code == 201, child_resp.text
    child = child_resp.json()["data"]

    # Hierarchy cycle rejected
    cycle = await m5_client.patch(
        f"/api/v1/internal/clients/{parent['id']}",
        headers=admin_h,
        json={"parent_client_id": child["id"], "expected_version": 1},
    )
    assert cycle.status_code == 409

    # Optimistic concurrency version mismatch rejected
    stale = await m5_client.patch(
        f"/api/v1/internal/clients/{parent['id']}",
        headers=admin_h,
        json={"display_name": "Stale Update", "expected_version": 99},
    )
    assert stale.status_code == 409

    # Unique identifier enforcement
    id1 = await m5_client.post(
        f"/api/v1/internal/clients/{parent['id']}/identifiers",
        headers=admin_h,
        json={"identifier_type": "tax_id", "identifier_value": "TAX-9911"},
    )
    assert id1.status_code == 201
    id_dup = await m5_client.post(
        f"/api/v1/internal/clients/{child['id']}/identifiers",
        headers=admin_h,
        json={"identifier_type": "tax_id", "identifier_value": "TAX-9911"},
    )
    assert id_dup.status_code == 409

    # Inactive employee ownership transfer rejected
    bad_owner = await m5_client.post(
        f"/api/v1/internal/clients/{parent['id']}/ownership",
        headers=admin_h,
        json={"new_owner_employee_id": emp_inactive["id"], "reason": "Test inactive"},
    )
    assert bad_owner.status_code == 409

    # Convert CRM Prospect & Contact into Client without duplicating identities
    prospect = (
        await m5_client.post(
            "/api/v1/internal/crm/prospects",
            headers=admin_h,
            json={"company_id": c1["id"], "name": "CRM Converted Co", "industry": "SaaS"},
        )
    ).json()["data"]
    await m5_client.post(
        "/api/v1/internal/crm/contacts",
        headers=admin_h,
        json={
            "company_id": c1["id"],
            "prospect_id": prospect["id"],
            "first_name": "Elena",
            "last_name": "Contact",
            "email": f"elena.{uuid4().hex[:5]}@converted.io",
            "is_primary": True,
        },
    )
    conv = await m5_client.post(
        "/api/v1/internal/clients/convert-from-crm",
        headers=admin_h,
        json={"company_id": c1["id"], "crm_prospect_id": prospect["id"]},
    )
    assert conv.status_code == 201, conv.text
    crm_client_id = conv.json()["data"]["id"]

    # Lifecycle transition + archived update protection
    act = await m5_client.post(
        f"/api/v1/internal/clients/{crm_client_id}/lifecycle",
        headers=admin_h,
        json={"target_status": "active", "reason": "Contract signed"},
    )
    assert act.status_code == 200
    assert act.json()["data"]["status"] == "active"

    # Merge child into parent preserving relationships
    addr = await m5_client.post(
        f"/api/v1/internal/clients/{child['id']}/addresses",
        headers=admin_h,
        json={"line1": "100 Main St", "country": "US", "is_primary": True},
    )
    assert addr.status_code == 201

    merged = await m5_client.post(
        "/api/v1/internal/clients/merge",
        headers=admin_h,
        json={
            "source_client_id": child["id"],
            "target_client_id": parent["id"],
            "reason": "Consolidate subsidiary",
        },
    )
    assert merged.status_code == 200

    # Archived source client cannot be modified via standard PATCH
    archived_patch = await m5_client.patch(
        f"/api/v1/internal/clients/{child['id']}",
        headers=admin_h,
        json={"display_name": "Should Fail", "expected_version": 1},
    )
    assert archived_patch.status_code == 409

    # Hierarchy & search
    tree = await m5_client.get(
        f"/api/v1/internal/clients/{parent['id']}/hierarchy", headers=admin_h
    )
    assert tree.status_code == 200
    listed = await m5_client.get(
        "/api/v1/internal/clients",
        headers=admin_h,
        params={"company_id": c1["id"], "q": "Global Parent"},
    )
    assert listed.status_code == 200
    assert listed.json()["pagination"]["total_items"] >= 1
