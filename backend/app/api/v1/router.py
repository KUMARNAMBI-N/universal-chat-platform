from fastapi import APIRouter

from app.api.v1.health import router as health_router
from app.modules.identity.auth_router import router as auth_router
from app.modules.identity.rbac_router import router as rbac_router
from app.modules.module_registry.router import router as module_registry_router
from app.modules.tenants.router import internal_router as internal_tenants_router
from app.modules.tenants.router import tenant_runtime_router

api_v1_router = APIRouter()
api_v1_router.include_router(health_router)
api_v1_router.include_router(auth_router)
api_v1_router.include_router(module_registry_router, prefix="/internal")
api_v1_router.include_router(rbac_router, prefix="/internal")
api_v1_router.include_router(internal_tenants_router, prefix="/internal")
api_v1_router.include_router(tenant_runtime_router, prefix="/tenant")
