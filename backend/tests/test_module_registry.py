from httpx import AsyncClient

from app.modules.module_registry.catalog import PLATFORM_MODULES


async def test_module_registry_requires_authentication(async_client: AsyncClient) -> None:
    response = await async_client.get("/api/v1/internal/modules")
    assert response.status_code == 401


def test_module_registry_catalog_contains_all_25_domains() -> None:
    assert len(PLATFORM_MODULES) == 25
    codes = {m.code for m in PLATFORM_MODULES}
    expected = {"identity", "tenants", "crm", "websites", "ai", "agents", "workflows", "ecommerce"}
    assert expected <= codes
    internal_erp = [m for m in PLATFORM_MODULES if m.plane == "internal_erp"]
    assert len(internal_erp) == 7
