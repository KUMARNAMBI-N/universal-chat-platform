"""Provider-independent Email & SMS adapters with timeouts, error classification & health checks."""

from dataclasses import dataclass
from email.message import EmailMessage
from typing import Any, Literal, Protocol
from uuid import uuid4

import aiosmtplib
import httpx

from app.core.config import Settings

ErrorClassification = Literal[
    "transient",
    "permanent",
    "auth_error",
    "timeout",
    "rate_limited",
    "disabled",
]


class DeliveryError(Exception):
    """Classified delivery failure raised by email or SMS provider adapters."""

    def __init__(self, message: str, *, classification: ErrorClassification) -> None:
        super().__init__(message)
        self.message = message
        self.classification = classification

    @property
    def is_retryable(self) -> bool:
        return self.classification in ("transient", "timeout", "rate_limited")


@dataclass(frozen=True)
class DeliveryReceipt:
    provider_type: str
    provider_reference: str
    sandbox: bool = False


class EmailProvider(Protocol):
    provider_type: str

    async def send_email(
        self,
        *,
        to_email: str,
        subject: str,
        html_body: str,
        text_body: str,
    ) -> DeliveryReceipt: ...

    async def check_health(self) -> tuple[bool, str | None]: ...


class SMSProvider(Protocol):
    provider_type: str

    async def send_sms(self, *, to_phone: str, message_body: str) -> DeliveryReceipt: ...

    async def check_health(self) -> tuple[bool, str | None]: ...


class SMTPEmailProvider:
    """Async SMTP email adapter using aiosmtplib with explicit timeouts & error classification."""

    provider_type = "smtp"

    def __init__(
        self,
        *,
        host: str,
        port: int,
        username: str = "",
        password: str = "",
        use_tls: bool = False,
        start_tls: bool = False,
        timeout_seconds: float = 10.0,
        from_email: str = "no-reply@ubp-platform.local",
        from_name: str = "Universal Business Platform",
    ) -> None:
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.use_tls = use_tls
        self.start_tls = start_tls
        self.timeout_seconds = timeout_seconds
        self.from_email = from_email
        self.from_name = from_name

    async def send_email(
        self,
        *,
        to_email: str,
        subject: str,
        html_body: str,
        text_body: str,
    ) -> DeliveryReceipt:
        msg = EmailMessage()
        msg_id = f"<{uuid4().hex}@ubp-platform>"
        msg["Message-ID"] = msg_id
        msg["From"] = f"{self.from_name} <{self.from_email}>"
        msg["To"] = to_email
        msg["Subject"] = subject
        msg.set_content(text_body)
        msg.add_alternative(html_body, subtype="html")

        try:
            await aiosmtplib.send(
                msg,
                hostname=self.host,
                port=self.port,
                username=self.username or None,
                password=self.password or None,
                use_tls=self.use_tls,
                start_tls=self.start_tls,
                timeout=self.timeout_seconds,
            )
            return DeliveryReceipt(provider_type=self.provider_type, provider_reference=msg_id)
        except aiosmtplib.SMTPAuthenticationError as exc:
            raise DeliveryError("SMTP authentication failed.", classification="auth_error") from exc
        except aiosmtplib.SMTPRecipientRefused as exc:
            raise DeliveryError("SMTP recipient refused.", classification="permanent") from exc
        except (TimeoutError, aiosmtplib.SMTPTimeoutError) as exc:
            raise DeliveryError("SMTP connection timed out.", classification="timeout") from exc
        except (aiosmtplib.SMTPException, OSError) as exc:
            raise DeliveryError(
                f"SMTP transient error: {type(exc).__name__}", classification="transient"
            ) from exc

    async def check_health(self) -> tuple[bool, str | None]:
        client = aiosmtplib.SMTP(
            hostname=self.host,
            port=self.port,
            use_tls=self.use_tls,
            start_tls=self.start_tls,
            timeout=self.timeout_seconds,
        )
        try:
            await client.connect()
            if self.username and self.password:
                await client.login(self.username, self.password)
            await client.noop()
            await client.quit()
            return True, None
        except Exception as exc:
            return False, f"{type(exc).__name__}: {exc}"


class HTTPEmailProvider:
    """Configurable HTTP API webhook email adapter (e.g. SendGrid/Postmark/Resend compatible)."""

    provider_type = "http_webhook"

    def __init__(
        self,
        *,
        endpoint: str,
        api_key: str,
        from_email: str,
        timeout_seconds: float = 10.0,
    ) -> None:
        self.endpoint = endpoint
        self.api_key = api_key
        self.from_email = from_email
        self.timeout_seconds = timeout_seconds

    async def send_email(
        self,
        *,
        to_email: str,
        subject: str,
        html_body: str,
        text_body: str,
    ) -> DeliveryReceipt:
        if not self.endpoint:
            raise DeliveryError("HTTP email endpoint not configured.", classification="permanent")
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                resp = await client.post(
                    self.endpoint,
                    headers={"Authorization": f"Bearer {self.api_key}"} if self.api_key else {},
                    json={
                        "from": self.from_email,
                        "to": to_email,
                        "subject": subject,
                        "html": html_body,
                        "text": text_body,
                    },
                )
        except httpx.TimeoutException as exc:
            raise DeliveryError("HTTP email request timed out.", classification="timeout") from exc
        except httpx.HTTPError as exc:
            raise DeliveryError("HTTP email transport error.", classification="transient") from exc

        if resp.status_code in (401, 403):
            raise DeliveryError(
                "HTTP email provider rejected credentials.", classification="auth_error"
            )
        if resp.status_code == 429:
            raise DeliveryError("HTTP email provider rate limited.", classification="rate_limited")
        if 400 <= resp.status_code < 500:
            raise DeliveryError(
                f"HTTP email provider rejected payload ({resp.status_code}).",
                classification="permanent",
            )
        if resp.status_code >= 500:
            raise DeliveryError(
                f"HTTP email provider server error ({resp.status_code}).",
                classification="transient",
            )
        ref = resp.headers.get("X-Message-Id") or f"http_{uuid4().hex[:12]}"
        return DeliveryReceipt(provider_type=self.provider_type, provider_reference=ref)

    async def check_health(self) -> tuple[bool, str | None]:
        if not self.endpoint:
            return False, "HTTP email endpoint not configured."
        return True, None


class DisabledEmailProvider:
    provider_type = "disabled"

    async def send_email(
        self, *, to_email: str, subject: str, html_body: str, text_body: str
    ) -> DeliveryReceipt:
        raise DeliveryError("Email delivery provider is disabled.", classification="disabled")

    async def check_health(self) -> tuple[bool, str | None]:
        return False, "Email provider mode is disabled."


class HTTPSMSProvider:
    """Configurable HTTP webhook SMS provider adapter (Twilio/Vonage/MessageBird gateway style)."""

    provider_type = "sms_webhook"

    def __init__(
        self,
        *,
        endpoint: str,
        api_key: str,
        sender_id: str,
        timeout_seconds: float = 10.0,
    ) -> None:
        self.endpoint = endpoint
        self.api_key = api_key
        self.sender_id = sender_id
        self.timeout_seconds = timeout_seconds

    async def send_sms(self, *, to_phone: str, message_body: str) -> DeliveryReceipt:
        if not self.endpoint:
            raise DeliveryError("SMS HTTP endpoint is not configured.", classification="permanent")
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                resp = await client.post(
                    self.endpoint,
                    headers={"Authorization": f"Bearer {self.api_key}"} if self.api_key else {},
                    json={"from": self.sender_id, "to": to_phone, "body": message_body},
                )
        except httpx.TimeoutException as exc:
            raise DeliveryError("SMS HTTP request timed out.", classification="timeout") from exc
        except httpx.HTTPError as exc:
            raise DeliveryError("SMS HTTP transport error.", classification="transient") from exc

        if resp.status_code in (401, 403):
            raise DeliveryError("SMS provider rejected credentials.", classification="auth_error")
        if resp.status_code == 429:
            raise DeliveryError("SMS provider rate limited.", classification="rate_limited")
        if 400 <= resp.status_code < 500:
            raise DeliveryError(
                f"SMS provider rejected request ({resp.status_code}).",
                classification="permanent",
            )
        if resp.status_code >= 500:
            raise DeliveryError(
                f"SMS provider error ({resp.status_code}).", classification="transient"
            )
        ref = resp.headers.get("X-SMS-Id") or f"sms_{uuid4().hex[:12]}"
        return DeliveryReceipt(provider_type=self.provider_type, provider_reference=ref)

    async def check_health(self) -> tuple[bool, str | None]:
        if not self.endpoint:
            return False, "SMS HTTP endpoint not configured."
        return True, None


class SandboxSMSProvider:
    """Controlled test/dev SMS sandbox adapter (explicitly flagged sandbox=True)."""

    provider_type = "sandbox"
    sent_messages: list[dict[str, Any]] = []

    async def send_sms(self, *, to_phone: str, message_body: str) -> DeliveryReceipt:
        ref = f"sandbox_sms_{uuid4().hex[:12]}"
        self.sent_messages.append({"ref": ref, "to_phone": to_phone, "length": len(message_body)})
        return DeliveryReceipt(
            provider_type=self.provider_type, provider_reference=ref, sandbox=True
        )

    async def check_health(self) -> tuple[bool, str | None]:
        return True, "Sandbox adapter active (non-production)."


class DisabledSMSProvider:
    provider_type = "disabled"

    async def send_sms(self, *, to_phone: str, message_body: str) -> DeliveryReceipt:
        raise DeliveryError("SMS delivery provider is disabled.", classification="disabled")

    async def check_health(self) -> tuple[bool, str | None]:
        return False, "SMS provider mode is disabled."


def build_default_email_provider(settings: Settings) -> EmailProvider:
    if settings.email_provider_mode == "smtp":
        return SMTPEmailProvider(
            host=settings.smtp_host,
            port=settings.smtp_port,
            username=settings.smtp_username,
            password=settings.smtp_password,
            use_tls=settings.smtp_use_tls,
            start_tls=settings.smtp_starttls,
            timeout_seconds=settings.smtp_timeout_seconds,
            from_email=settings.smtp_from_email,
            from_name=settings.smtp_from_name,
        )
    if settings.email_provider_mode == "http":
        return HTTPEmailProvider(
            endpoint=settings.email_http_endpoint,
            api_key=settings.email_http_api_key,
            from_email=settings.smtp_from_email,
            timeout_seconds=settings.smtp_timeout_seconds,
        )
    return DisabledEmailProvider()


def build_default_sms_provider(settings: Settings) -> SMSProvider:
    if settings.sms_provider_mode == "http":
        return HTTPSMSProvider(
            endpoint=settings.sms_http_endpoint,
            api_key=settings.sms_http_api_key,
            sender_id=settings.sms_sender_id,
            timeout_seconds=settings.sms_timeout_seconds,
        )
    if settings.sms_provider_mode == "sandbox":
        return SandboxSMSProvider()
    return DisabledSMSProvider()
