"""Transactional outbox processor, retry/DLQ state machine, and delivery admin service."""

import json
import time
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

import structlog
from sqlalchemy import desc, func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from app.core.security import decrypt_secret, encrypt_secret, redact_sensitive_dict
from app.core.tenant_context import apply_tenant_rls_context
from app.infrastructure.rate_limit import (
    RateLimitBucket,
    RedisRateLimiter,
    build_auth_rate_limiter,
)
from app.infrastructure.redis import system_redis_key
from app.modules.audit.models import OutboxEvent
from app.modules.notifications.models import DeliveryAttempt, NotificationProvider
from app.modules.notifications.providers import (
    DeliveryError,
    EmailProvider,
    HTTPEmailProvider,
    HTTPSMSProvider,
    SandboxSMSProvider,
    SMSProvider,
    SMTPEmailProvider,
    build_default_email_provider,
    build_default_sms_provider,
)
from app.modules.notifications.schemas import (
    CeleryWorkerStatus,
    DeliveryStatsResponse,
    NotificationProviderCreateRequest,
    OperationalMonitoringOverviewResponse,
    OutboxMonitoringSummary,
    ProviderHealthCheckResponse,
    SecurityMonitoringSummary,
    SSOMonitoringSummary,
)
from app.modules.notifications.templates import (
    mask_email,
    mask_phone,
    render_email_template,
    render_sms_template,
)

logger = structlog.get_logger(__name__)


async def enqueue_notification_outbox(
    session: AsyncSession,
    *,
    settings: Settings,
    channel: Literal["email", "sms"],
    event_name: str,
    template_code: str,
    recipient: str,
    variables: dict[str, Any] | None = None,
    tenant_id: UUID | None = None,
    idempotency_key: str | None = None,
    locale: str = "en",
    branding: dict[str, Any] | None = None,
) -> OutboxEvent:
    """Persist a deliverable notification inside the caller's atomic DB transaction.

    Sensitive context (raw tokens, OTPs, and unmasked recipient address) is encrypted at
    rest with AES-256-GCM inside `encrypted_context` and purged immediately upon delivery.
    """
    if tenant_id is not None:
        # Ensure transaction-local tenant context permits inserting tenant-scoped outbox rows
        # even on endpoints like /auth/forgot-password where no tenant JWT was bound yet.
        current_scope: str = (
            await session.execute(
                text("SELECT COALESCE(current_setting('app.current_scope', true), '')")
            )
        ).scalar_one()
        if current_scope != "internal":
            await apply_tenant_rls_context(session, tenant_id=tenant_id, scope="tenant")

    recipient_masked = mask_email(recipient) if channel == "email" else mask_phone(recipient)
    encrypted_context = encrypt_secret(
        json.dumps({"recipient": recipient, "variables": variables or {}}),
        settings,
    )
    payload: dict[str, Any] = {
        "template_code": template_code,
        "locale": locale,
        "branding": branding or {},
        "recipient_masked": recipient_masked,
        "safe_metadata": redact_sensitive_dict(variables or {}),
        "encrypted_context": encrypted_context,
    }
    entry = OutboxEvent(
        tenant_id=tenant_id,
        channel=channel,
        event_name=event_name,
        idempotency_key=idempotency_key,
        payload=payload,
        status="pending",
        retry_count=0,
        max_retries=settings.outbox_max_retries,
    )
    try:
        async with session.begin_nested():
            session.add(entry)
            await session.flush()
    except IntegrityError:
        if idempotency_key is None:
            raise
        existing = (
            await session.execute(
                select(OutboxEvent).where(OutboxEvent.idempotency_key == idempotency_key)
            )
        ).scalar_one()
        return existing
    await session.refresh(entry)
    return entry


class OutboxDeliveryService:
    """Claims, dispatches, retries, dead-letters, and administers outbox notifications."""

    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        *,
        email_provider: EmailProvider | None = None,
        sms_provider: SMSProvider | None = None,
        rate_limiter: RedisRateLimiter | None = None,
    ) -> None:
        self.session = session
        self.settings = settings
        self._email_provider = email_provider
        self._sms_provider = sms_provider
        self._rate_limiter = rate_limiter

    async def process_due_events(
        self,
        *,
        worker_id: str = "worker-local",
        batch_size: int | None = None,
        only_event_id: UUID | None = None,
    ) -> dict[str, int]:
        """Claim due pending/retryable/stale-claimed events atomically and deliver them."""
        now = datetime.now(UTC)
        stale_cutoff = now - timedelta(seconds=self.settings.outbox_claim_ttl_seconds)
        limit = batch_size or self.settings.outbox_batch_size

        stmt = (
            select(OutboxEvent)
            .where(
                or_(
                    OutboxEvent.status == "pending",
                    (OutboxEvent.status == "retry_scheduled") & (OutboxEvent.next_retry_at <= now),
                    # Stale-claim recovery after worker crashes
                    (OutboxEvent.status == "claimed") & (OutboxEvent.claimed_at < stale_cutoff),
                )
            )
            .order_by(OutboxEvent.created_at.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        if only_event_id is not None:
            stmt = stmt.where(OutboxEvent.id == only_event_id)

        events = list((await self.session.execute(stmt)).scalars().all())
        if not events:
            return {"claimed": 0, "delivered": 0, "retried": 0, "dead_letter": 0}

        for ev in events:
            ev.status = "claimed"
            ev.claimed_at = now
            ev.claimed_by = worker_id
        await self.session.flush()

        stats = {"claimed": len(events), "delivered": 0, "retried": 0, "dead_letter": 0}
        for ev in events:
            result_status = await self._dispatch_single(ev)
            stats[result_status] += 1
        return stats

    async def _dispatch_single(
        self, ev: OutboxEvent
    ) -> Literal["delivered", "retried", "dead_letter"]:
        start_ns = time.monotonic_ns()
        attempt_no = ev.retry_count + 1
        payload = dict(ev.payload or {})
        template_code = str(payload.get("template_code") or ev.event_name)
        recipient_masked = str(payload.get("recipient_masked") or "***")
        provider_type = "unknown"
        now = datetime.now(UTC)

        # Events without encrypted deliverable context (e.g. non-delivery audit outbox events)
        enc_ctx = payload.get("encrypted_context")
        if not enc_ctx:
            ev.status = "delivered"
            ev.processed_at = now
            ev.provider_reference = "internal_no_dispatch"
            await self.session.flush()
            return "delivered"

        try:
            ctx_raw = decrypt_secret(str(enc_ctx), self.settings)
            ctx_data: dict[str, Any] = json.loads(ctx_raw)
            recipient = str(ctx_data["recipient"])
            variables: dict[str, Any] = dict(ctx_data.get("variables") or {})
        except Exception as exc:
            return await self._record_failure(
                ev=ev,
                attempt_no=attempt_no,
                provider_type=provider_type,
                recipient_masked=recipient_masked,
                template_code=template_code,
                error=DeliveryError(
                    f"Corrupt outbox context: {type(exc).__name__}", classification="permanent"
                ),
                duration_ms=int((time.monotonic_ns() - start_ns) / 1_000_000),
            )

        # Optional delivery rate limiting
        if self.settings.auth_rate_limit_enabled:
            limiter = self._rate_limiter or build_auth_rate_limiter(self.settings)
            bucket = RateLimitBucket(
                key=system_redis_key("rl:delivery", f"{ev.channel}:{ev.tenant_id or 'platform'}"),
                limit=self.settings.delivery_rate_limit_per_minute,
                window_seconds=60,
            )
            decision = await limiter.check_bucket(bucket)
            if not decision.allowed:
                return await self._record_failure(
                    ev=ev,
                    attempt_no=attempt_no,
                    provider_type="rate_limiter",
                    recipient_masked=recipient_masked,
                    template_code=template_code,
                    error=DeliveryError(
                        "Delivery rate limit exceeded.", classification="rate_limited"
                    ),
                    duration_ms=int((time.monotonic_ns() - start_ns) / 1_000_000),
                )

        try:
            if ev.channel == "sms":
                sms_prov = await self._resolve_sms_provider(tenant_id=ev.tenant_id)
                provider_type = sms_prov.provider_type
                rendered_sms = render_sms_template(
                    template_code=template_code,
                    variables=variables,
                    locale=str(payload.get("locale", "en")),
                    branding=payload.get("branding") or {},
                )
                receipt = await sms_prov.send_sms(
                    to_phone=recipient, message_body=rendered_sms.message_body
                )
            else:
                email_prov = await self._resolve_email_provider(tenant_id=ev.tenant_id)
                provider_type = email_prov.provider_type
                rendered_email = render_email_template(
                    template_code=template_code,
                    variables=variables,
                    locale=str(payload.get("locale", "en")),
                    branding=payload.get("branding") or {},
                )
                receipt = await email_prov.send_email(
                    to_email=recipient,
                    subject=rendered_email.subject,
                    html_body=rendered_email.html_body,
                    text_body=rendered_email.text_body,
                )
        except DeliveryError as err:
            return await self._record_failure(
                ev=ev,
                attempt_no=attempt_no,
                provider_type=provider_type,
                recipient_masked=recipient_masked,
                template_code=template_code,
                error=err,
                duration_ms=int((time.monotonic_ns() - start_ns) / 1_000_000),
            )

        duration_ms = int((time.monotonic_ns() - start_ns) / 1_000_000)
        # Purge sensitive encrypted token payload upon successful delivery
        payload.pop("encrypted_context", None)
        ev.payload = payload
        ev.status = "delivered"
        ev.processed_at = now
        ev.provider_reference = receipt.provider_reference
        ev.last_error = None
        ev.error_classification = None

        self.session.add(
            DeliveryAttempt(
                outbox_event_id=ev.id,
                tenant_id=ev.tenant_id,
                channel=ev.channel,
                provider_type=receipt.provider_type,
                recipient_masked=recipient_masked,
                template_code=template_code,
                template_version="v1",
                attempt_number=attempt_no,
                status="delivered",
                provider_reference=receipt.provider_reference,
                duration_ms=duration_ms,
            )
        )
        await self.session.flush()
        logger.info(
            "outbox_delivery_succeeded",
            outbox_event_id=str(ev.id),
            channel=ev.channel,
            template_code=template_code,
            provider_type=receipt.provider_type,
            attempt=attempt_no,
        )
        return "delivered"

    async def _record_failure(
        self,
        *,
        ev: OutboxEvent,
        attempt_no: int,
        provider_type: str,
        recipient_masked: str,
        template_code: str,
        error: DeliveryError,
        duration_ms: int,
    ) -> Literal["retried", "dead_letter"]:
        now = datetime.now(UTC)
        ev.retry_count = attempt_no
        ev.last_error = error.message[:500]
        ev.error_classification = error.classification

        should_retry = error.is_retryable and ev.retry_count < ev.max_retries
        if should_retry:
            backoff = self.settings.outbox_base_backoff_seconds * (2 ** (ev.retry_count - 1))
            ev.status = "retry_scheduled"
            ev.next_retry_at = now + timedelta(seconds=backoff)
            outcome: Literal["retried", "dead_letter"] = "retried"
        else:
            ev.status = "dead_letter"
            ev.dead_lettered_at = now
            outcome = "dead_letter"

        self.session.add(
            DeliveryAttempt(
                outbox_event_id=ev.id,
                tenant_id=ev.tenant_id,
                channel=ev.channel,
                provider_type=provider_type,
                recipient_masked=recipient_masked,
                template_code=template_code,
                template_version="v1",
                attempt_number=attempt_no,
                status="failed",
                error_classification=error.classification,
                error_message=error.message[:500],
                duration_ms=duration_ms,
            )
        )
        await self.session.flush()
        logger.warning(
            "outbox_delivery_failed",
            outbox_event_id=str(ev.id),
            channel=ev.channel,
            classification=error.classification,
            attempt=attempt_no,
            outcome=outcome,
        )
        return outcome

    # ------------------------------------------------------------------
    # Provider Resolution, Configuration & Health
    # ------------------------------------------------------------------

    async def _resolve_email_provider(self, *, tenant_id: UUID | None) -> EmailProvider:
        if self._email_provider is not None:
            return self._email_provider
        row = await self._load_active_provider(channel="email", tenant_id=tenant_id)
        if row is not None:
            secrets = self._decrypt_provider_secrets(row)
            pub = row.config_public or {}
            if row.provider_type == "smtp":
                return SMTPEmailProvider(
                    host=str(pub.get("host") or self.settings.smtp_host),
                    port=int(pub.get("port") or self.settings.smtp_port),
                    username=str(pub.get("username") or secrets.get("username") or ""),
                    password=str(secrets.get("password") or ""),
                    use_tls=bool(pub.get("use_tls", False)),
                    start_tls=bool(pub.get("start_tls", False)),
                    timeout_seconds=float(
                        pub.get("timeout_seconds") or self.settings.smtp_timeout_seconds
                    ),
                    from_email=str(pub.get("from_email") or self.settings.smtp_from_email),
                    from_name=str(pub.get("from_name") or self.settings.smtp_from_name),
                )
            if row.provider_type == "http_webhook":
                return HTTPEmailProvider(
                    endpoint=str(pub.get("endpoint") or ""),
                    api_key=str(secrets.get("api_key") or ""),
                    from_email=str(pub.get("from_email") or self.settings.smtp_from_email),
                    timeout_seconds=float(
                        pub.get("timeout_seconds") or self.settings.smtp_timeout_seconds
                    ),
                )
        return build_default_email_provider(self.settings)

    async def _resolve_sms_provider(self, *, tenant_id: UUID | None) -> SMSProvider:
        if self._sms_provider is not None:
            return self._sms_provider
        row = await self._load_active_provider(channel="sms", tenant_id=tenant_id)
        if row is not None:
            secrets = self._decrypt_provider_secrets(row)
            pub = row.config_public or {}
            if row.provider_type == "sms_webhook":
                return HTTPSMSProvider(
                    endpoint=str(pub.get("endpoint") or ""),
                    api_key=str(secrets.get("api_key") or ""),
                    sender_id=str(pub.get("sender_id") or self.settings.sms_sender_id),
                    timeout_seconds=float(
                        pub.get("timeout_seconds") or self.settings.sms_timeout_seconds
                    ),
                )
            if row.provider_type == "sandbox":
                if self.settings.app_env in ("staging", "production"):
                    raise ForbiddenError("Sandbox SMS provider cannot run in staging/production.")
                return SandboxSMSProvider()
        return build_default_sms_provider(self.settings)

    async def _load_active_provider(
        self, *, channel: str, tenant_id: UUID | None
    ) -> NotificationProvider | None:
        if tenant_id is not None:
            t_row = (
                await self.session.execute(
                    select(NotificationProvider)
                    .where(
                        NotificationProvider.tenant_id == tenant_id,
                        NotificationProvider.channel == channel,
                        NotificationProvider.is_active.is_(True),
                    )
                    .order_by(NotificationProvider.is_default.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if t_row is not None:
                return t_row

        return (
            await self.session.execute(
                select(NotificationProvider)
                .where(
                    NotificationProvider.tenant_id.is_(None),
                    NotificationProvider.channel == channel,
                    NotificationProvider.is_active.is_(True),
                )
                .order_by(NotificationProvider.is_default.desc())
                .limit(1)
            )
        ).scalar_one_or_none()

    def _decrypt_provider_secrets(self, row: NotificationProvider) -> dict[str, Any]:
        if not row.config_encrypted:
            return {}
        return dict(json.loads(decrypt_secret(row.config_encrypted, self.settings)))

    async def configure_provider(
        self,
        data: NotificationProviderCreateRequest,
        *,
        tenant_id: UUID | None,
    ) -> NotificationProvider:
        if data.provider_type == "sandbox" and self.settings.app_env in ("staging", "production"):
            raise ForbiddenError("Sandbox delivery providers are disallowed in staging/production.")
        if data.channel == "email" and data.provider_type not in ("smtp", "http_webhook"):
            raise ConflictError("Email channel requires provider_type 'smtp' or 'http_webhook'.")
        if data.channel == "sms" and data.provider_type not in ("sms_webhook", "sandbox"):
            raise ConflictError("SMS channel requires provider_type 'sms_webhook' or 'sandbox'.")

        sanitized_public = redact_sensitive_dict(data.config_public)
        encrypted = (
            encrypt_secret(json.dumps(data.secrets), self.settings) if data.secrets else None
        )
        row = NotificationProvider(
            tenant_id=tenant_id,
            channel=data.channel,
            code=data.code.strip().lower(),
            name=data.name.strip(),
            provider_type=data.provider_type,
            config_public=sanitized_public,
            config_encrypted=encrypted,
            is_active=True,
            is_default=data.is_default,
        )
        try:
            async with self.session.begin_nested():
                self.session.add(row)
                await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError(f"Provider code '{row.code}' already exists.") from exc
        await self.session.refresh(row)
        return row

    async def list_providers(self, *, tenant_id: UUID | None) -> list[NotificationProvider]:
        stmt = (
            select(NotificationProvider).where(NotificationProvider.tenant_id == tenant_id)
            if tenant_id is not None
            else select(NotificationProvider).where(NotificationProvider.tenant_id.is_(None))
        )
        return list(
            (await self.session.execute(stmt.order_by(NotificationProvider.channel)))
            .scalars()
            .all()
        )

    async def check_providers_health(
        self, *, tenant_id: UUID | None
    ) -> list[ProviderHealthCheckResponse]:
        email_prov = await self._resolve_email_provider(tenant_id=tenant_id)
        sms_prov = await self._resolve_sms_provider(tenant_id=tenant_id)
        e_ok, e_err = await email_prov.check_health()
        s_ok, s_err = await sms_prov.check_health()
        now = datetime.now(UTC)
        return [
            ProviderHealthCheckResponse(
                provider_type=email_prov.provider_type,
                channel="email",
                healthy=e_ok,
                detail=e_err,
                checked_at=now,
            ),
            ProviderHealthCheckResponse(
                provider_type=sms_prov.provider_type,
                channel="sms",
                healthy=s_ok,
                detail=s_err,
                checked_at=now,
            ),
        ]

    # ------------------------------------------------------------------
    # Delivery Status, Failed Queries, Retry & Stats
    # ------------------------------------------------------------------

    async def list_deliveries(
        self,
        *,
        tenant_id: UUID | None,
        status_filter: str | None = None,
        channel: str | None = None,
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[OutboxEvent], int]:
        base = select(OutboxEvent)
        if tenant_id is not None:
            base = base.where(OutboxEvent.tenant_id == tenant_id)
        if status_filter:
            base = base.where(OutboxEvent.status == status_filter)
        if channel:
            base = base.where(OutboxEvent.channel == channel)
        total = int(
            (
                await self.session.execute(select(func.count()).select_from(base.subquery()))
            ).scalar_one()
        )
        items = list(
            (
                await self.session.execute(
                    base.order_by(desc(OutboxEvent.created_at))
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            )
            .scalars()
            .all()
        )
        return items, total

    async def list_attempts(
        self, *, outbox_event_id: UUID, tenant_id: UUID | None
    ) -> list[DeliveryAttempt]:
        ev = await self.session.get(OutboxEvent, outbox_event_id)
        if ev is None or (tenant_id is not None and ev.tenant_id != tenant_id):
            raise NotFoundError("Delivery record not found.")
        rows = (
            (
                await self.session.execute(
                    select(DeliveryAttempt)
                    .where(DeliveryAttempt.outbox_event_id == outbox_event_id)
                    .order_by(DeliveryAttempt.attempt_number.asc())
                )
            )
            .scalars()
            .all()
        )
        return list(rows)

    async def retry_delivery(self, *, outbox_event_id: UUID, tenant_id: UUID | None) -> OutboxEvent:
        ev = await self.session.get(OutboxEvent, outbox_event_id)
        if ev is None or (tenant_id is not None and ev.tenant_id != tenant_id):
            raise NotFoundError("Delivery record not found.")
        if ev.status == "delivered":
            raise ConflictError("Delivered event does not need retry.")
        ev.status = "pending"
        ev.next_retry_at = None
        ev.claimed_at = None
        ev.claimed_by = None
        ev.dead_lettered_at = None
        await self.session.flush()
        await self.session.refresh(ev)
        return ev

    async def get_stats(self, *, tenant_id: UUID | None) -> DeliveryStatsResponse:
        base_ev = select(OutboxEvent.status, func.count()).group_by(OutboxEvent.status)
        if tenant_id is not None:
            base_ev = base_ev.where(OutboxEvent.tenant_id == tenant_id)
        counts = {row[0]: int(row[1]) for row in (await self.session.execute(base_ev)).all()}

        att_stmt = select(func.count()).select_from(DeliveryAttempt)
        fail_stmt = (
            select(func.count())
            .select_from(DeliveryAttempt)
            .where(DeliveryAttempt.status != "delivered")
        )
        if tenant_id is not None:
            att_stmt = att_stmt.where(DeliveryAttempt.tenant_id == tenant_id)
            fail_stmt = fail_stmt.where(DeliveryAttempt.tenant_id == tenant_id)

        total_attempts = int((await self.session.execute(att_stmt)).scalar_one())
        failed_attempts = int((await self.session.execute(fail_stmt)).scalar_one())
        return DeliveryStatsResponse(
            pending=counts.get("pending", 0),
            claimed=counts.get("claimed", 0),
            retry_scheduled=counts.get("retry_scheduled", 0),
            delivered=counts.get("delivered", 0),
            dead_letter=counts.get("dead_letter", 0),
            total_attempts=total_attempts,
            failed_attempts=failed_attempts,
        )

    async def get_operational_overview(self) -> OperationalMonitoringOverviewResponse:
        """Aggregate non-secret PG, Redis, Celery worker, Outbox, SSO & Security metrics."""
        from app.infrastructure.redis import get_redis_client
        from app.modules.identity.models import ExternalIdentityProvider, SecurityEvent

        now = datetime.now(UTC)
        since_24h = now - timedelta(hours=24)
        stale_cutoff = now - timedelta(seconds=self.settings.outbox_claim_ttl_seconds)

        # Database connectivity check
        db_status: Literal["ok", "unavailable"] = "ok"
        try:
            await self.session.execute(text("SELECT 1"))
        except Exception:
            db_status = "unavailable"

        # Redis + Celery worker heartbeat check
        redis_status: Literal["ok", "unavailable"] = "unavailable"
        worker_status = CeleryWorkerStatus(status="unknown")
        try:
            redis = get_redis_client()
            if await redis.ping():
                redis_status = "ok"
                hb_raw = await redis.get(system_redis_key("celery_heartbeat", "notifications"))
                if hb_raw:
                    hb_data = json.loads(hb_raw)
                    worker_status = CeleryWorkerStatus(
                        status="healthy",
                        queue=str(hb_data.get("queue", "notifications")),
                        worker_id=str(hb_data.get("worker_id") or ""),
                        last_heartbeat_at=str(hb_data.get("timestamp") or ""),
                    )
                else:
                    worker_status = CeleryWorkerStatus(status="offline", queue="notifications")
        except Exception:
            redis_status = "unavailable"

        # Outbox metrics & 24h failed channel counts
        ev_counts = {
            row[0]: int(row[1])
            for row in (
                await self.session.execute(
                    select(OutboxEvent.status, func.count()).group_by(OutboxEvent.status)
                )
            ).all()
        }
        stale_claimed = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(OutboxEvent)
                    .where(
                        OutboxEvent.status == "claimed",
                        OutboxEvent.claimed_at < stale_cutoff,
                    )
                )
            ).scalar_one()
        )
        failed_email_24h = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(DeliveryAttempt)
                    .where(
                        DeliveryAttempt.channel == "email",
                        DeliveryAttempt.status != "delivered",
                        DeliveryAttempt.created_at >= since_24h,
                    )
                )
            ).scalar_one()
        )
        failed_sms_24h = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(DeliveryAttempt)
                    .where(
                        DeliveryAttempt.channel == "sms",
                        DeliveryAttempt.status != "delivered",
                        DeliveryAttempt.created_at >= since_24h,
                    )
                )
            ).scalar_one()
        )

        # SSO Provider health summary (OIDC + SAML 2.0)
        sso_rows = (
            await self.session.execute(
                select(
                    ExternalIdentityProvider.protocol,
                    ExternalIdentityProvider.health_status,
                    func.count(),
                )
                .where(ExternalIdentityProvider.is_active.is_(True))
                .group_by(ExternalIdentityProvider.protocol, ExternalIdentityProvider.health_status)
            )
        ).all()
        oidc_total = oidc_healthy = oidc_unhealthy = 0
        saml_total = saml_healthy = saml_unhealthy = 0
        for proto, h_status, cnt in sso_rows:
            c_int = int(cnt)
            if proto == "oidc":
                oidc_total += c_int
                if h_status == "healthy":
                    oidc_healthy += c_int
                elif h_status == "unhealthy":
                    oidc_unhealthy += c_int
            elif proto == "saml":
                saml_total += c_int
                if h_status == "healthy":
                    saml_healthy += c_int
                elif h_status == "unhealthy":
                    saml_unhealthy += c_int

        # Security event counts in last 24h (no PII)
        total_sec_24h = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(SecurityEvent)
                    .where(SecurityEvent.created_at >= since_24h)
                )
            ).scalar_one()
        )
        auth_fail_24h = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(SecurityEvent)
                    .where(
                        SecurityEvent.created_at >= since_24h,
                        SecurityEvent.result == "failure",
                    )
                )
            ).scalar_one()
        )
        lockouts_24h = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(SecurityEvent)
                    .where(
                        SecurityEvent.created_at >= since_24h,
                        SecurityEvent.event_type == "auth.account.locked",
                    )
                )
            ).scalar_one()
        )
        critical_24h = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(SecurityEvent)
                    .where(
                        SecurityEvent.created_at >= since_24h,
                        SecurityEvent.severity == "critical",
                    )
                )
            ).scalar_one()
        )

        return OperationalMonitoringOverviewResponse(
            environment=self.settings.app_env,
            version=self.settings.app_version,
            database_status=db_status,
            redis_status=redis_status,
            celery_worker=worker_status,
            outbox=OutboxMonitoringSummary(
                pending=ev_counts.get("pending", 0),
                claimed=ev_counts.get("claimed", 0),
                stale_claimed=stale_claimed,
                retry_scheduled=ev_counts.get("retry_scheduled", 0),
                delivered=ev_counts.get("delivered", 0),
                dead_letter=ev_counts.get("dead_letter", 0),
                failed_email_24h=failed_email_24h,
                failed_sms_24h=failed_sms_24h,
            ),
            sso_providers=SSOMonitoringSummary(
                oidc_total=oidc_total,
                oidc_healthy=oidc_healthy,
                oidc_unhealthy=oidc_unhealthy,
                saml_total=saml_total,
                saml_healthy=saml_healthy,
                saml_unhealthy=saml_unhealthy,
            ),
            security_last_24h=SecurityMonitoringSummary(
                total_events_24h=total_sec_24h,
                auth_failures_24h=auth_fail_24h,
                lockouts_24h=lockouts_24h,
                critical_events_24h=critical_24h,
            ),
            collected_at=now,
        )
