from fastapi import APIRouter

from app.api.v1.health import router as health_router
from app.modules.catalogue.router import (
    internal_catalogue_router,
    tenant_catalogue_router,
)
from app.modules.clients.router import router as clients_router
from app.modules.crm.public_router import router as crm_public_router
from app.modules.crm.router import router as crm_router
from app.modules.hr.ess_router import router as hr_ess_router
from app.modules.hr.router import router as hr_router
from app.modules.hr.tenant_router import router as hr_tenant_router
from app.modules.identity.auth_router import router as auth_router
from app.modules.identity.iam_router import (
    internal_identity_router,
    internal_security_router,
    tenant_identity_router,
    tenant_security_router,
)
from app.modules.identity.rbac_router import router as rbac_router
from app.modules.module_registry.router import router as module_registry_router
from app.modules.notifications.router import (
    internal_delivery_router,
    tenant_delivery_router,
)
from app.modules.organization.router import router as organization_router
from app.modules.tenant_provisioning.router import (
    billing_webhook_router,
    internal_provisioning_router,
    tenant_provisioning_router,
)
from app.modules.tenants.router import internal_router as internal_tenants_router
from app.modules.tenants.router import tenant_runtime_router

api_v1_router = APIRouter()
api_v1_router.include_router(health_router)
api_v1_router.include_router(auth_router)
api_v1_router.include_router(module_registry_router, prefix="/internal")
api_v1_router.include_router(rbac_router, prefix="/internal")
api_v1_router.include_router(internal_identity_router, prefix="/internal")
api_v1_router.include_router(internal_security_router, prefix="/internal")
api_v1_router.include_router(internal_delivery_router, prefix="/internal")
api_v1_router.include_router(internal_tenants_router, prefix="/internal")
api_v1_router.include_router(organization_router, prefix="/internal")
api_v1_router.include_router(hr_router, prefix="/internal")
api_v1_router.include_router(hr_ess_router)
api_v1_router.include_router(crm_router, prefix="/internal")
api_v1_router.include_router(crm_public_router)
api_v1_router.include_router(clients_router, prefix="/internal")
api_v1_router.include_router(internal_catalogue_router, prefix="/internal")
api_v1_router.include_router(internal_provisioning_router, prefix="/internal")
api_v1_router.include_router(tenant_provisioning_router, prefix="/tenant")
api_v1_router.include_router(billing_webhook_router)
api_v1_router.include_router(tenant_runtime_router, prefix="/tenant")
api_v1_router.include_router(tenant_identity_router, prefix="/tenant")
api_v1_router.include_router(tenant_security_router, prefix="/tenant")
api_v1_router.include_router(tenant_delivery_router, prefix="/tenant")
api_v1_router.include_router(hr_tenant_router, prefix="/tenant")
api_v1_router.include_router(tenant_catalogue_router, prefix="/tenant")
