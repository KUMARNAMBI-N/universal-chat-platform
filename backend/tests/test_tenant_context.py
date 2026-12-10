from uuid import uuid4

from app.core.tenant_context import TenantContext, get_tenant_context, set_tenant_context
from app.infrastructure.redis import tenant_redis_key
from app.infrastructure.storage import build_tenant_storage_key


def test_tenant_context_roundtrip() -> None:
    tid = uuid4()
    ctx = TenantContext(scope="tenant", tenant_id=tid)
    set_tenant_context(ctx)
    assert get_tenant_context() == ctx
    set_tenant_context(None)
    assert get_tenant_context() is None


def test_tenant_scoped_redis_and_storage_keys() -> None:
    tid = uuid4()
    assert tenant_redis_key(tid, "rate", "login") == f"ubp:t:{tid}:rate:login"
    storage_key = build_tenant_storage_key(tid, "knowledge", "../secret.pdf")
    assert storage_key == f"tenants/{tid}/knowledge/secret.pdf"
    assert ".." not in storage_key
