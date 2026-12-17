"""Versioned, localized, HTML-escaped email & SMS templates for Module 2 security events."""

from dataclasses import dataclass
from typing import Any

from markupsafe import escape

TEMPLATE_VERSION = "v1"


@dataclass(frozen=True)
class RenderedEmail:
    template_code: str
    template_version: str
    subject: str
    html_body: str
    text_body: str


@dataclass(frozen=True)
class RenderedSMS:
    template_code: str
    template_version: str
    message_body: str


_EMAIL_CATALOG: dict[str, dict[str, dict[str, str]]] = {
    "en": {
        "email_verification": {
            "subject": "[{brand_name}] Verify your email address",
            "title": "Verify your email address",
            "intro": "Confirm your email address using the verification token below.",
            "action_label": "Verification Token",
            "footer": "This token expires in {expires_in}. If you did not request this, ignore it.",
        },
        "password_reset": {
            "subject": "[{brand_name}] Password reset instructions",
            "title": "Reset your password",
            "intro": "A password reset was requested for your account.",
            "action_label": "Reset Token",
            "footer": "Expires in {expires_in}. Never share this token with anyone.",
        },
        "passwordless_login": {
            "subject": "[{brand_name}] Your single-use sign-in link",
            "title": "Sign in to {brand_name}",
            "intro": "Use the single-use sign-in token below to authenticate.",
            "action_label": "Sign-In Token",
            "footer": "Expires in {expires_in}.",
        },
        "mfa_event": {
            "subject": "[{brand_name}] Multi-factor authentication updated",
            "title": "MFA configuration changed",
            "intro": "Multi-factor authentication status changed ({event_detail}).",
            "action_label": "Security Status",
            "footer": "If this was not you, contact your security administrator immediately.",
        },
        "new_login": {
            "subject": "[{brand_name}] New sign-in detected",
            "title": "New sign-in to your account",
            "intro": "A new session was created from IP {ip_address}.",
            "action_label": "Event Summary",
            "footer": "If this was not you, revoke your active sessions immediately.",
        },
        "suspicious_login": {
            "subject": "[{brand_name}] Suspicious authentication activity detected",
            "title": "Security alert: unusual activity",
            "intro": "We detected suspicious activity ({event_detail}) from IP {ip_address}.",
            "action_label": "Alert Reference",
            "footer": "Please change your password and review active sessions.",
        },
        "account_suspended": {
            "subject": "[{brand_name}] Your account access has been suspended",
            "title": "Account suspended",
            "intro": "Your account access was suspended ({reason}).",
            "action_label": "Status",
            "footer": "Contact your administrator if you believe this is in error.",
        },
        "account_recovery": {
            "subject": "[{brand_name}] Account recovery confirmation",
            "title": "Account recovery action completed",
            "intro": "An account recovery action ({event_detail}) was completed on your account.",
            "action_label": "Recovery Status",
            "footer": "If unauthorized, contact your security team immediately.",
        },
        "security_change": {
            "subject": "[{brand_name}] Security-sensitive account update",
            "title": "Account security updated",
            "intro": "A security-sensitive change ({event_detail}) was applied to your account.",
            "action_label": "Change Summary",
            "footer": "Review your recent security events if you did not initiate this change.",
        },
    }
}

_SMS_CATALOG: dict[str, dict[str, str]] = {
    "en": {
        "sms_otp": (
            "{brand_name}: Your verification code is {otp_code}. Valid for {expires_in}."
            " Do not share."
        ),
        "sms_security_alert": (
            "{brand_name} Security Alert: {event_detail}. Check your account immediately."
        ),
    }
}


def render_email_template(
    *,
    template_code: str,
    variables: dict[str, Any],
    locale: str = "en",
    branding: dict[str, Any] | None = None,
) -> RenderedEmail:
    """Render an HTML-escaped and plain-text security email template."""
    lang_map = _EMAIL_CATALOG.get(locale, _EMAIL_CATALOG["en"])
    spec = lang_map.get(template_code, lang_map["security_change"])

    brand_name = str(
        (branding or {}).get("brand_name")
        or variables.get("brand_name")
        or "Universal Business Platform"
    )
    primary_color = str((branding or {}).get("primary_color") or "#26313F")

    ctx: dict[str, str] = {
        "brand_name": brand_name,
        "expires_in": str(variables.get("expires_in", "15 minutes")),
        "event_detail": str(variables.get("event_detail", "security event")),
        "ip_address": str(variables.get("ip_address", "unknown")),
        "reason": str(variables.get("reason", "administrative action")),
    }
    action_value = str(
        variables.get("token")
        or variables.get("action_value")
        or variables.get("event_detail")
        or "Confirmed"
    )

    subject = spec["subject"].format(**ctx)
    title_text = spec["title"].format(**ctx)
    intro_text = spec["intro"].format(**ctx)
    footer_text = spec["footer"].format(**ctx)

    html_body = (
        '<!DOCTYPE html><html><body style="font-family:Arial,sans-serif;'
        'color:#26313F;background:#F8FAFB;padding:24px;">'
        '<div style="max-width:600px;margin:0 auto;background:#FFFFFF;'
        'border:1px solid #E9EDF2;border-radius:8px;padding:24px;">'
        f'<p style="font-size:12px;color:#89939F;margin:0 0 8px 0;">{escape(brand_name)}</p>'
        f'<h2 style="color:{escape(primary_color)};margin:0 0 12px 0;">{escape(title_text)}</h2>'
        f'<p style="font-size:14px;line-height:1.6;">{escape(intro_text)}</p>'
        '<div style="margin:16px 0;padding:12px;background:#F4F7FF;border-radius:6px;">'
        f'<strong style="font-size:12px;color:#89939F;">{escape(spec["action_label"])}:'
        "</strong><br/>"
        f'<code style="font-size:14px;word-break:break-all;">{escape(action_value)}</code>'
        "</div>"
        f'<p style="font-size:12px;color:#89939F;margin-top:16px;">{escape(footer_text)}</p>'
        "</div></body></html>"
    )
    text_body = (
        f"{brand_name}\n"
        f"{title_text}\n\n"
        f"{intro_text}\n\n"
        f"{spec['action_label']}: {action_value}\n\n"
        f"{footer_text}\n"
    )
    return RenderedEmail(
        template_code=template_code,
        template_version=TEMPLATE_VERSION,
        subject=subject,
        html_body=html_body,
        text_body=text_body,
    )


def render_sms_template(
    *,
    template_code: str,
    variables: dict[str, Any],
    locale: str = "en",
    branding: dict[str, Any] | None = None,
) -> RenderedSMS:
    """Render an SMS notification template without HTML markup."""
    lang_map = _SMS_CATALOG.get(locale, _SMS_CATALOG["en"])
    template_str = lang_map.get(template_code, lang_map["sms_security_alert"])
    brand_name = str((branding or {}).get("brand_name") or variables.get("brand_name") or "UBP")
    ctx = {
        "brand_name": brand_name,
        "otp_code": str(variables.get("otp_code", "")),
        "expires_in": str(variables.get("expires_in", "10 minutes")),
        "event_detail": str(variables.get("event_detail", "Security alert")),
    }
    return RenderedSMS(
        template_code=template_code,
        template_version=TEMPLATE_VERSION,
        message_body=template_str.format(**ctx),
    )


def mask_email(email: str) -> str:
    local, _, domain = email.partition("@")
    if not domain:
        return "***"
    visible = local[:2] if len(local) >= 2 else local[:1]
    return f"{visible}***@{domain}"


def mask_phone(phone: str) -> str:
    digits = "".join(c for c in phone if c.isdigit() or c == "+")
    if len(digits) <= 4:
        return "****"
    return f"***{digits[-4:]}"
