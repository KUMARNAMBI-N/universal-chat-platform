"""Rate-limited public lead capture router (/api/v1/public/crm/*) with zero internal exposure."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.infrastructure.database import get_db_session
from app.infrastructure.rate_limit import (
    RateLimitBucket,
    RedisRateLimiter,
    extract_client_ip,
    hash_rate_limit_identifier,
)
from app.infrastructure.redis import get_redis_client, system_redis_key
from app.modules.crm.growth_service import CRMGrowthService
from app.modules.crm.schemas_growth import PublicLeadCaptureRequest, PublicLeadCaptureResponse
from app.shared.schemas import APIResponse, ResponseMeta

router = APIRouter(prefix="/public/crm", tags=["Public CRM Lead Capture"])


@router.post(
    "/leads/capture",
    response_model=APIResponse[PublicLeadCaptureResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Rate-limited public web/form lead capture (returns reference number only)",
)
async def capture_public_lead(
    payload: PublicLeadCaptureRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[PublicLeadCaptureResponse]:
    client_ip = extract_client_ip(request, settings.trusted_proxy_cidrs)
    limiter = RedisRateLimiter(redis_client=get_redis_client(), fail_mode="fail_open")
    await limiter.enforce(
        [
            RateLimitBucket(
                key=system_redis_key("rl_pub_crm_ip", hash_rate_limit_identifier(client_ip)),
                limit=10,
                window_seconds=60,
            ),
            RateLimitBucket(
                key=system_redis_key(
                    "rl_pub_crm_email", hash_rate_limit_identifier(str(payload.contact_email))
                ),
                limit=5,
                window_seconds=60,
            ),
        ]
    )

    # Set internal scope inside this transaction strictly for public capture insert only
    await session.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
    lead = await CRMGrowthService(session).capture_public_lead(payload)
    await session.commit()
    return APIResponse(
        data=PublicLeadCaptureResponse(lead_number=lead.lead_number, captured=True),
        meta=ResponseMeta(request_id=getattr(request.state, "request_id", None)),
    )
