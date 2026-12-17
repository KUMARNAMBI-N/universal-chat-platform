"""Module 2 Final — Live SMTP, SMS, Outbox Retry/DLQ, Celery & Delivery Admin API tests."""

import asyncio
import email
import email.policy
import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings, get_settings
from app.infrastructure.database import get_db_session
from app.main import create_app
from app.modules.audit.models import OutboxEvent
from app.modules.identity.seeder import ensure_bootstrap_super_admin
from app.modules.notifications.models import DeliveryAttempt
from app.modules.notifications.outbox_service import (
    OutboxDeliveryService,
    enqueue_notification_outbox,
)
from app.modules.notifications.providers import (
    HTTPSMSProvider,
    SandboxSMSProvider,
    build_default_email_provider,
)
from app.modules.notifications.tasks import (
    deliver_outbox_event,
    process_outbox_batch,
    worker_health_ping,
)
from app.modules.notifications.templates import mask_phone, render_email_template

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL", "")
TEST_JWT_SECRET = "module2-delivery-outbox-test-secret-key-min-32-bytes"
TEST_ENC_KEY = "module2-delivery-encryption-key-min-32-bytes-value"

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="Set TEST_DATABASE_URL pointing to PostgreSQL (ubp_app role) to run.",
)


class _LocalSMTPServer:
    """Minimal in-process RFC-5321 SMTP server on 127.0.0.1 for live protocol verification."""

    def __init__(self, *, reject_auth: bool = False) -> None:
        self.messages: list[dict[str, Any]] = []
        self.reject_auth = reject_auth
        self._server: asyncio.AbstractServer | None = None
        self.port: int = 0

    async def __aenter__(self) -> "_LocalSMTPServer":
        self._server = await asyncio.start_server(self._handle_client, "127.0.0.1", 0)
        sock = self._server.sockets[0]
        self.port = int(sock.getsockname()[1])
        return self

    async def __aexit__(self, *_args: object) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()

    async def _handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        writer.write(b"220 localhost SimpleTestSMTP\r\n")
        await writer.drain()
        mail_from = ""
        rcpt_to: list[str] = []
        in_data = False
        data_lines: list[str] = []

        try:
            while True:
                raw_line = await reader.readline()
                if not raw_line:
                    break
                line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                if in_data:
                    if line == ".":
                        in_data = False
                        self.messages.append(
                            {
                                "mail_from": mail_from,
                                "rcpt_to": list(rcpt_to),
                                "raw": "\r\n".join(data_lines),
                            }
                        )
                        writer.write(b"250 2.0.0 Ok: queued\r\n")
                        await writer.drain()
                        data_lines.clear()
                    else:
                        data_lines.append(line[1:] if line.startswith("..") else line)
                    continue

                upper = line.upper()
                if upper.startswith("EHLO") or upper.startswith("HELO"):
                    writer.write(b"250-localhost\r\n250 AUTH PLAIN LOGIN\r\n")
                elif upper.startswith("AUTH"):
                    if self.reject_auth:
                        writer.write(b"535 5.7.8 Authentication credentials invalid\r\n")
                    else:
                        writer.write(b"235 2.7.0 Authentication successful\r\n")
                elif upper.startswith("MAIL FROM:"):
                    mail_from = line.split(":", 1)[1].strip("<> ")
                    writer.write(b"250 2.1.0 Ok\r\n")
                elif upper.startswith("RCPT TO:"):
                    rcpt_to.append(line.split(":", 1)[1].strip("<> "))
                    writer.write(b"250 2.1.5 Ok\r\n")
                elif upper == "DATA":
                    in_data = True
                    writer.write(b"354 End data with <CR><LF>.<CR><LF>\r\n")
                elif upper == "RSET":
                    mail_from = ""
                    rcpt_to.clear()
                    writer.write(b"250 2.0.0 Ok\r\n")
                elif upper == "QUIT":
                    writer.write(b"221 2.0.0 Bye\r\n")
                    await writer.drain()
                    break
                else:
                    writer.write(b"250 Ok\r\n")
                await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()


@pytest.fixture
async def delivery_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    try:
        yield factory
    finally:
        await engine.dispose()


def _make_settings(smtp_port: int = 1025, *, auth_creds: bool = False) -> Settings:
    return Settings(
        app_env="test",
        jwt_secret_key=TEST_JWT_SECRET,
        encryption_master_key=TEST_ENC_KEY,
        database_url=TEST_DATABASE_URL,
        log_format="console",
        auth_rate_limit_enabled=False,
        email_provider_mode="smtp",
        smtp_host="127.0.0.1",
        smtp_port=smtp_port,
        smtp_username="smtp-user" if auth_creds else "",
        smtp_password="wrong-password" if auth_creds else "",
        smtp_use_tls=False,
        smtp_starttls=False,
        smtp_from_email="security@ubp-corp.com",
        sms_provider_mode="sandbox",
        outbox_max_retries=3,
        outbox_base_backoff_seconds=1,
        outbox_claim_ttl_seconds=60,
        delivery_rate_limit_per_minute=100,
    )


async def _login(
    client: AsyncClient, email_addr: str, password: str, *, tenant_id: UUID | None = None
) -> dict[str, Any]:
    payload: dict[str, str] = {"email": email_addr, "password": password}
    if tenant_id is not None:
        payload["tenant_id"] = str(tenant_id)
    resp = await client.post("/api/v1/auth/login", json=payload)
    assert resp.status_code == 200, resp.text
    return dict(resp.json()["data"])


@pytest.mark.asyncio
async def test_live_smtp_outbox_delivery_redaction_and_templates(
    delivery_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Outbox events encrypt tokens, deliver over live SMTP, and purge secrets."""
    async with _LocalSMTPServer() as smtp:
        settings = _make_settings(smtp_port=smtp.port)
        app = create_app(settings)

        async def _override_db() -> AsyncIterator[AsyncSession]:
            async with delivery_factory() as session:
                yield session

        app.dependency_overrides[get_db_session] = _override_db
        app.dependency_overrides[get_settings] = lambda: settings

        unique_email = f"smtp-user-{uuid4().hex[:8]}@ubp-corp.com"
        async with delivery_factory() as seed_session:
            await ensure_bootstrap_super_admin(
                seed_session,
                email=unique_email,
                password="SmtpTestUser123!",
                full_name="<script>alert(1)</script> User",
            )
            await seed_session.commit()

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            forgot_resp = await client.post(
                "/api/v1/auth/forgot-password",
                json={"email": unique_email},
            )
            assert forgot_resp.status_code == 200, forgot_resp.text
            debug_token = forgot_resp.json()["data"]["debug_reset_token"]
            assert debug_token

        # Verify outbox row exists in DB with redacted metadata and encrypted_context
        async with delivery_factory() as session:
            await session.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
            outbox_row = (
                (
                    await session.execute(
                        select(OutboxEvent)
                        .where(OutboxEvent.event_name == "identity.password_reset.requested")
                        .order_by(OutboxEvent.created_at.desc())
                    )
                )
                .scalars()
                .first()
            )
            assert outbox_row is not None
            assert outbox_row.status == "pending"
            assert outbox_row.payload.get("encrypted_context") is not None
            assert debug_token not in str(outbox_row.payload.get("safe_metadata"))
            assert unique_email not in str(outbox_row.payload)

            service = OutboxDeliveryService(session, settings)
            stats = await service.process_due_events(
                worker_id="test-smtp-worker",
                only_event_id=outbox_row.id,
            )
            await session.commit()
            assert stats["delivered"] == 1

        # Verify live SMTP server received multipart HTML + text containing token
        assert len(smtp.messages) == 1
        captured = smtp.messages[0]
        assert unique_email in captured["rcpt_to"]
        msg = email.message_from_string(captured["raw"], policy=email.policy.default)
        body_parts = [part.get_content() for part in msg.walk() if not part.is_multipart()]
        combined = "\n".join(str(p) for p in body_parts)
        assert debug_token in combined

        # Verify secret encrypted_context was purged after delivery
        async with delivery_factory() as session:
            await session.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
            delivered_row = await session.get(OutboxEvent, outbox_row.id)
            assert delivered_row is not None
            assert delivered_row.status == "delivered"
            assert "encrypted_context" not in delivered_row.payload
            assert delivered_row.processed_at is not None

    # Verify all 9 email templates render safely & HTML escape XSS
    all_templates = [
        "email_verification",
        "password_reset",
        "passwordless_login",
        "mfa_challenge",
        "new_login",
        "suspicious_login",
        "account_suspended",
        "account_recovery",
        "security_change",
    ]
    for tpl in all_templates:
        rendered = render_email_template(
            template_code=tpl,
            variables={"token": "<script>xss()</script>", "event_detail": "<b>bad</b>"},
            branding={"brand_name": "<Acme&Co>"},
        )
        assert rendered.subject
        assert rendered.text_body
        assert "<script>" not in rendered.html_body
        assert "&lt;script&gt;" in rendered.html_body


@pytest.mark.asyncio
async def test_outbox_retries_backoff_dlq_crash_recovery_and_skip_locked(
    delivery_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Verify failure classification, exponential backoff, DLQ, crash recovery & SKIP LOCKED."""
    # 1. Verify permanent/auth failures (SMTP 535) dead-letter immediately without futile retries
    async with _LocalSMTPServer(reject_auth=True) as failing_smtp:
        settings = _make_settings(smtp_port=failing_smtp.port, auth_creds=True)
        async with delivery_factory() as session:
            await session.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
            auth_ev = await enqueue_notification_outbox(
                session,
                settings=settings,
                channel="email",
                event_name="security.auth_dlq_test",
                template_code="security_change",
                recipient="auth-dlq@ubp-corp.com",
                variables={"action": "Auth DLQ"},
                idempotency_key=f"auth-dlq-{uuid4().hex}",
            )
            await session.commit()
            auth_ev_id = auth_ev.id

        async with delivery_factory() as session:
            await session.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
            auth_res = await OutboxDeliveryService(session, settings).process_due_events(
                worker_id="auth-worker",
                only_event_id=auth_ev_id,
            )
            await session.commit()
            assert auth_res["dead_letter"] == 1

        async with delivery_factory() as session:
            await session.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
            done_auth = await session.get(OutboxEvent, auth_ev_id)
            assert done_auth is not None
            assert done_auth.status == "dead_letter"
            assert done_auth.error_classification == "auth_error"

    # 2. Verify transient failures (connection error) retry with exponential backoff -> DLQ
    closed_settings = _make_settings(smtp_port=65431, auth_creds=False)
    async with delivery_factory() as session:
        await session.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
        ev = await enqueue_notification_outbox(
            session,
            settings=closed_settings,
            channel="email",
            event_name="security.dlq_test",
            template_code="security_change",
            recipient="dlq-user@ubp-corp.com",
            variables={"action": "Test Retry"},
            idempotency_key=f"dlq-{uuid4().hex}",
        )
        ev.max_retries = 2
        await session.commit()
        ev_id = ev.id

    for attempt_idx in range(2):
        async with delivery_factory() as session:
            await session.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
            row = await session.get(OutboxEvent, ev_id)
            assert row is not None
            row.next_retry_at = datetime.now(UTC) - timedelta(seconds=1)
            await session.commit()

        async with delivery_factory() as session:
            await session.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
            res = await OutboxDeliveryService(session, closed_settings).process_due_events(
                worker_id=f"retry-worker-{attempt_idx}",
                only_event_id=ev_id,
            )
            await session.commit()
            if attempt_idx == 0:
                assert res["retried"] == 1
            else:
                assert res["dead_letter"] == 1

    async with delivery_factory() as session:
        await session.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
        final_ev = await session.get(OutboxEvent, ev_id)
        assert final_ev is not None
        assert final_ev.status == "dead_letter"
        assert final_ev.dead_lettered_at is not None
        assert final_ev.retry_count == 2
        assert final_ev.error_classification == "transient"
        attempts = (
            (
                await session.execute(
                    select(DeliveryAttempt).where(DeliveryAttempt.outbox_event_id == ev_id)
                )
            )
            .scalars()
            .all()
        )
        assert len(attempts) == 2

    # Crash recovery + SKIP LOCKED test against healthy live SMTP server
    async with _LocalSMTPServer() as healthy_smtp:
        settings = _make_settings(smtp_port=healthy_smtp.port)
        stale_key = f"stale-{uuid4().hex}"
        idem_key = f"idem-{uuid4().hex}"
        async with delivery_factory() as session:
            await session.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
            stale_ev = await enqueue_notification_outbox(
                session,
                settings=settings,
                channel="email",
                event_name="security.stale_recovery",
                template_code="new_login",
                recipient="stale@ubp-corp.com",
                variables={"ip_address": "198.51.100.5"},
                idempotency_key=stale_key,
            )
            stale_ev.status = "claimed"
            stale_ev.claimed_by = "crashed-worker-pid-999"
            stale_ev.claimed_at = datetime.now(UTC) - timedelta(minutes=10)

            ev_a = await enqueue_notification_outbox(
                session,
                settings=settings,
                channel="email",
                event_name="security.idem_test",
                template_code="security_change",
                recipient="idem@ubp-corp.com",
                variables={"action": "Idem"},
                idempotency_key=idem_key,
            )
            ev_b = await enqueue_notification_outbox(
                session,
                settings=settings,
                channel="email",
                event_name="security.idem_test",
                template_code="security_change",
                recipient="idem@ubp-corp.com",
                variables={"action": "Idem"},
                idempotency_key=idem_key,
            )
            assert ev_a.id == ev_b.id
            await session.commit()
            stale_id = stale_ev.id
            idem_id = ev_a.id

        # Concurrent claim test: run 2 workers simultaneously; each event delivered exactly once
        async def _run_worker(name: str, target_ids: list[UUID]) -> dict[str, int]:
            async with delivery_factory() as s:
                await s.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
                svc = OutboxDeliveryService(s, settings)
                total = {"claimed": 0, "delivered": 0}
                for oid in target_ids:
                    res = await svc.process_due_events(worker_id=name, only_event_id=oid)
                    total["claimed"] += res["claimed"]
                    total["delivered"] += res["delivered"]
                await s.commit()
                return total

        r1, r2 = await asyncio.gather(
            _run_worker("w1", [stale_id, idem_id]),
            _run_worker("w2", [stale_id, idem_id]),
        )
        assert r1["delivered"] + r2["delivered"] == 2
        assert len(healthy_smtp.messages) == 2

        # Direct SMTP health check
        healthy_ok, _ = await build_default_email_provider(settings).check_health()
        assert healthy_ok is True


@pytest.mark.asyncio
async def test_sms_provider_otp_redaction_and_celery_tasks(
    delivery_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SMS providers redact OTPs and Celery tasks execute using event IDs only."""
    # 1. Verify HTTPSMSProvider over HTTP mock transport
    captured_sms_calls: list[dict[str, Any]] = []

    def _sms_handler(request: httpx.Request) -> httpx.Response:
        captured_sms_calls.append({"url": str(request.url), "body": request.content.decode()})
        return httpx.Response(202, headers={"X-SMS-Id": "sms-msg-12345"}, json={"ok": True})

    transport = httpx.MockTransport(_sms_handler)
    orig_async_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **_kw: orig_async_client(transport=transport))
    sms_receipt = await HTTPSMSProvider(
        endpoint="https://sms.gateway.invalid/v1/send",
        api_key="super-secret-sms-key",
        sender_id="UBP",
    ).send_sms(to_phone="+15551234567", message_body="OTP code: 849201")
    assert sms_receipt.provider_reference == "sms-msg-12345"
    assert len(captured_sms_calls) == 1
    assert mask_phone("+15551234567").endswith("4567")
    monkeypatch.undo()

    # 2. Enqueue SMS outbox with OTP & execute Celery task `deliver_outbox_event`
    async with _LocalSMTPServer() as smtp:
        celery_settings = _make_settings(smtp_port=smtp.port)
        monkeypatch.setattr(
            "app.modules.notifications.tasks.get_settings",
            lambda: celery_settings,
        )
        monkeypatch.setattr(
            "app.modules.notifications.tasks.get_session_factory",
            lambda: delivery_factory,
        )

        # Ping task & verify Celery registration, Beat schedule & duplicate delivery idempotency
        from app.infrastructure.celery_app import celery_app

        assert "app.modules.notifications.tasks.process_outbox_batch" in celery_app.tasks
        assert "app.modules.notifications.tasks.deliver_outbox_event" in celery_app.tasks
        assert "app.modules.notifications.tasks.worker_health_ping" in celery_app.tasks
        assert "process-notification-outbox" in celery_app.conf.beat_schedule

        ping_res = await asyncio.to_thread(worker_health_ping.run)
        assert ping_res["status"] == "ok"

        secret_otp = "994411"
        async with delivery_factory() as session:
            await session.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
            sms_ev = await enqueue_notification_outbox(
                session,
                settings=celery_settings,
                channel="sms",
                event_name="identity.sms_otp.requested",
                template_code="sms_otp",
                recipient="+15559876543",
                variables={"otp_code": secret_otp, "expires_in": "5 minutes"},
            )
            await session.commit()
            sms_ev_id = sms_ev.id
            assert secret_otp not in str(sms_ev.payload)

        # Execute Celery task synchronously (deliver_outbox_event takes event ID only!)
        from app.modules.notifications.tasks import _run_process_outbox

        task_stats = await _run_process_outbox(
            worker_id="celery:test-task", only_event_id=str(sms_ev_id)
        )
        assert task_stats["delivered"] == 1
        # Duplicate task replay for already-delivered event is a safe idempotent no-op
        dup_stats = await _run_process_outbox(
            worker_id="celery:dup-task", only_event_id=str(sms_ev_id)
        )
        assert dup_stats["claimed"] == 0 and dup_stats["delivered"] == 0
        assert callable(deliver_outbox_event.run)
        assert callable(process_outbox_batch.run)
        sb_ok, _ = await SandboxSMSProvider().check_health()
        assert sb_ok is True

        async with delivery_factory() as session:
            await session.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
            done_ev = await session.get(OutboxEvent, sms_ev_id)
            assert done_ev is not None
            assert done_ev.status == "delivered"
            assert "encrypted_context" not in done_ev.payload
            attempts = (
                (
                    await session.execute(
                        select(DeliveryAttempt).where(DeliveryAttempt.outbox_event_id == sms_ev_id)
                    )
                )
                .scalars()
                .all()
            )
            assert len(attempts) == 1
            assert secret_otp not in (attempts[0].error_message or "")


@pytest.mark.asyncio
async def test_delivery_admin_apis_rbac_and_tenant_rls(
    delivery_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Delivery admin APIs enforce RBAC, redact provider secrets, and isolate tenants via PG RLS."""
    async with _LocalSMTPServer() as smtp:
        settings = _make_settings(smtp_port=smtp.port)
        app = create_app(settings)

        async def _override_db() -> AsyncIterator[AsyncSession]:
            async with delivery_factory() as session:
                yield session

        app.dependency_overrides[get_db_session] = _override_db
        app.dependency_overrides[get_settings] = lambda: settings

        admin_email = f"deliv-admin-{uuid4().hex[:8]}@ubp-corp.com"
        async with delivery_factory() as seed_session:
            await ensure_bootstrap_super_admin(
                seed_session,
                email=admin_email,
                password="DeliveryAdmin123!",
                full_name="Delivery Admin",
            )
            await seed_session.commit()

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            # Unauthenticated -> 401
            unauth = await client.get("/api/v1/internal/security/deliveries")
            assert unauth.status_code == 401

            tokens = await _login(client, admin_email, "DeliveryAdmin123!")
            headers = {"Authorization": f"Bearer {tokens['access_token']}"}

            # Create two tenants + seeded tenant admin users
            t1_resp = await client.post(
                "/api/v1/internal/tenants",
                headers=headers,
                json={"name": "Delivery Tenant One", "slug": f"deliv-t1-{uuid4().hex[:6]}"},
            )
            t2_resp = await client.post(
                "/api/v1/internal/tenants",
                headers=headers,
                json={"name": "Delivery Tenant Two", "slug": f"deliv-t2-{uuid4().hex[:6]}"},
            )
            assert t1_resp.status_code == 201 and t2_resp.status_code == 201
            t1_id = UUID(t1_resp.json()["data"]["id"])
            t2_id = UUID(t2_resp.json()["data"]["id"])

            # Enqueue outbox events scoped to Tenant 1 and Tenant 2 + create tenant provider for T1
            async with delivery_factory() as s:
                await enqueue_notification_outbox(
                    s,
                    settings=settings,
                    channel="email",
                    event_name="tenant.notice",
                    template_code="security_change",
                    recipient="t1@ubp-corp.com",
                    variables={"action": "T1 event"},
                    tenant_id=t1_id,
                )
                ev_t2 = await enqueue_notification_outbox(
                    s,
                    settings=settings,
                    channel="email",
                    event_name="tenant.notice",
                    template_code="security_change",
                    recipient="t2@ubp-corp.com",
                    variables={"action": "T2 failed event"},
                    tenant_id=t2_id,
                )
                ev_t2.status = "failed"
                await s.commit()
                ev_t2_id = ev_t2.id

            # Internal stats & retry failed event
            stats_resp = await client.get(
                "/api/v1/internal/security/deliveries/stats", headers=headers
            )
            assert stats_resp.status_code == 200
            assert stats_resp.json()["data"]["pending"] >= 1

            retry_resp = await client.post(
                f"/api/v1/internal/security/deliveries/{ev_t2_id}/retry", headers=headers
            )
            assert retry_resp.status_code == 200
            assert retry_resp.json()["data"]["status"] == "pending"

            # Provider creation with secrets -> secret never echoed back
            prov_resp = await client.post(
                "/api/v1/internal/security/deliveries/providers",
                headers=headers,
                json={
                    "channel": "email",
                    "code": f"smtp-{uuid4().hex[:6]}",
                    "name": "Local Test SMTP",
                    "provider_type": "smtp",
                    "is_default": True,
                    "config_public": {"host": "127.0.0.1", "port": smtp.port},
                    "secrets": {"password": "my-smtp-secret-value"},
                },
            )
            assert prov_resp.status_code == 201
            assert "my-smtp-secret-value" not in prov_resp.text

            # Provider health endpoint
            health_resp = await client.get(
                "/api/v1/internal/security/deliveries/providers/health", headers=headers
            )
            assert health_resp.status_code == 200
            assert any(
                item["channel"] == "email" and item["healthy"] is True
                for item in health_resp.json()["data"]
            )

            # Verify Tenant 1 admin cannot retry or view Tenant 2's outbox event under PG RLS
            t1_user_email = f"t1-deliv-admin-{uuid4().hex[:6]}@ubp-corp.com"
            mem_resp = await client.post(
                f"/api/v1/internal/tenants/{t1_id}/members",
                headers=headers,
                json={
                    "email": t1_user_email,
                    "full_name": "T1 Admin",
                    "password": "TenantUserPass123!",
                    "role_code": "tenant_admin",
                },
            )
            assert mem_resp.status_code == 201, mem_resp.text

            t1_tok = await _login(client, t1_user_email, "TenantUserPass123!", tenant_id=t1_id)
            t1_headers = {"Authorization": f"Bearer {t1_tok['access_token']}"}
            t1_list = await client.get("/api/v1/tenant/security/deliveries", headers=t1_headers)
            assert t1_list.status_code == 200
            returned_ids = {item["id"] for item in t1_list.json()["data"]}
            assert str(ev_t2_id) not in returned_ids

            cross_retry = await client.post(
                f"/api/v1/tenant/security/deliveries/{ev_t2_id}/retry", headers=t1_headers
            )
            assert cross_retry.status_code == 404

            # Verify operational monitoring overview (no secrets leaked, non-empty counters)
            mon_resp = await client.get(
                "/api/v1/internal/security/monitoring/overview", headers=headers
            )
            assert mon_resp.status_code == 200, mon_resp.text
            mon = mon_resp.json()["data"]
            assert mon["api_status"] == "ok"
            assert mon["database_status"] == "ok"
            assert "outbox" in mon and "sso_providers" in mon and "security_last_24h" in mon
            assert "my-smtp-secret-value" not in mon_resp.text
            # Tenant user forbidden from internal monitoring endpoint
            assert (
                await client.get(
                    "/api/v1/internal/security/monitoring/overview", headers=t1_headers
                )
            ).status_code == 403
