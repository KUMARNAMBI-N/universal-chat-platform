from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.core.config import get_settings
from app.infrastructure.database import check_database_health
from app.infrastructure.redis import check_redis_health
from app.shared.schemas import APIResponse, ResponseMeta

router = APIRouter(prefix="/health", tags=["Health"])


class HealthStatus(BaseModel):
    status: str
    service: str
    version: str
    environment: str


class ReadinessStatus(BaseModel):
    status: str
    checks: dict[str, str]


@router.get("", response_model=APIResponse[HealthStatus])
async def liveness_probe(request: Request) -> APIResponse[HealthStatus]:
    settings = get_settings()
    return APIResponse(
        data=HealthStatus(
            status="ok",
            service=settings.app_name,
            version=settings.app_version,
            environment=settings.app_env,
        ),
        meta=ResponseMeta(request_id=getattr(request.state, "request_id", None)),
    )


@router.get("/ready", response_model=APIResponse[ReadinessStatus])
async def readiness_probe(request: Request) -> JSONResponse:
    db_ok = await check_database_health()
    redis_ok = await check_redis_health()
    all_ok = db_ok and redis_ok

    payload: APIResponse[ReadinessStatus] = APIResponse(
        data=ReadinessStatus(
            status="ready" if all_ok else "degraded",
            checks={
                "database": "ok" if db_ok else "unavailable",
                "redis": "ok" if redis_ok else "unavailable",
            },
        ),
        meta=ResponseMeta(request_id=getattr(request.state, "request_id", None)),
    )
    return JSONResponse(
        status_code=status.HTTP_200_OK if all_ok else status.HTTP_503_SERVICE_UNAVAILABLE,
        content=payload.model_dump(),
    )
