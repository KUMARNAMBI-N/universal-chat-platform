from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from app.api.dependencies import AuthenticatedPrincipal, require_permissions
from app.modules.module_registry.catalog import PLATFORM_MODULES, ModuleStatus, PlatformPlane
from app.shared.schemas import APIResponse, ResponseMeta

router = APIRouter(prefix="/modules", tags=["Module Registry"])


class ModuleDescriptorResponse(BaseModel):
    code: str
    name: str
    plane: PlatformPlane
    version: str
    status: ModuleStatus
    dependencies: list[str]
    description: str


@router.get("", response_model=APIResponse[list[ModuleDescriptorResponse]])
async def list_platform_modules(
    request: Request,
    _: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permissions("modules:registry:read", scope="internal")),
    ],
    plane: PlatformPlane | None = None,
) -> APIResponse[list[ModuleDescriptorResponse]]:
    """Return the registered platform modules and their architectural dependencies."""
    items = [
        ModuleDescriptorResponse(**asdict(mod))
        for mod in PLATFORM_MODULES
        if plane is None or mod.plane == plane
    ]
    return APIResponse(
        data=items,
        meta=ResponseMeta(request_id=getattr(request.state, "request_id", None)),
    )
