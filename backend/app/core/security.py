"""Core cryptographic, password, JWT, TOTP MFA, API key, and secret-redaction utilities."""

import base64
import hashlib
import hmac
import os
import secrets
import struct
import time
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from urllib.parse import quote
from uuid import UUID, uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import Settings
from app.core.exceptions import AppError, UnauthorizedError

_password_hasher = PasswordHasher()

PrincipalScope = Literal["internal", "tenant"]

_SENSITIVE_KEY_MARKERS: tuple[str, ...] = (
    "password",
    "secret",
    "token",
    "otp",
    "totp",
    "recovery_code",
    "api_key",
    "authorization",
    "private_key",
)


def hash_password(plain_password: str) -> str:
    """Hash a password using Argon2id."""
    return str(_password_hasher.hash(plain_password))


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against an Argon2id hash."""
    try:
        return bool(_password_hasher.verify(password_hash, plain_password))
    except VerifyMismatchError:
        return False


def validate_password_policy(
    plain_password: str,
    *,
    min_length: int = 10,
    require_uppercase: bool = True,
    require_lowercase: bool = True,
    require_digit: bool = True,
    require_special: bool = False,
) -> None:
    """Enforce configurable password complexity policy."""
    errors: list[str] = []
    if len(plain_password) < min_length:
        errors.append(f"at least {min_length} characters")
    if require_uppercase and not any(c.isupper() for c in plain_password):
        errors.append("at least one uppercase letter")
    if require_lowercase and not any(c.islower() for c in plain_password):
        errors.append("at least one lowercase letter")
    if require_digit and not any(c.isdigit() for c in plain_password):
        errors.append("at least one digit")
    if require_special and not any(not c.isalnum() for c in plain_password):
        errors.append("at least one special character")
    if errors:
        raise AppError(
            "WEAK_PASSWORD",
            "Password does not meet security policy: requires " + ", ".join(errors) + ".",
        )


def generate_opaque_token(nbytes: int = 48) -> str:
    """Generate a cryptographically secure URL-safe opaque token (refresh/reset/invite)."""
    return secrets.token_urlsafe(nbytes)


def hash_opaque_token(raw_token: str) -> str:
    """Hash an opaque token with SHA-256 before database storage."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_api_key(*, environment_tag: str = "live") -> tuple[str, str, str]:
    """Generate a machine-to-machine API key.

    Returns (raw_key, key_prefix, key_hash). Only key_prefix and key_hash are persisted;
    raw_key is displayed to the caller once at creation/rotation time.
    """
    prefix_token = secrets.token_hex(4)
    secret_body = secrets.token_urlsafe(32)
    key_prefix = f"ubp_{environment_tag}_{prefix_token}"
    raw_key = f"{key_prefix}.{secret_body}"
    return raw_key, key_prefix, hash_opaque_token(raw_key)


# ------------------------------------------------------------------
# Authenticated Application-Level Encryption (AES-256-GCM)
# ------------------------------------------------------------------


def _derive_aes_key(master_secret: str) -> bytes:
    return hashlib.sha256(master_secret.encode("utf-8")).digest()


def encrypt_secret(plaintext: str, settings: Settings) -> str:
    """Encrypt a sensitive secret (e.g. TOTP seed, OIDC client secret) using AES-256-GCM."""
    aesgcm = AESGCM(_derive_aes_key(settings.encryption_master_key))
    nonce = os.urandom(12)
    ciphertext = aesgcm.encrypt(nonce, plaintext.encode("utf-8"), None)
    encoded = base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")
    return f"v1:{encoded}"


def decrypt_secret(encrypted_value: str, settings: Settings) -> str:
    """Decrypt an AES-256-GCM encrypted secret."""
    if not encrypted_value.startswith("v1:"):
        raise AppError("DECRYPTION_ERROR", "Unsupported encrypted secret format.")
    try:
        raw = base64.urlsafe_b64decode(encrypted_value[3:].encode("ascii"))
        nonce, ciphertext = raw[:12], raw[12:]
        aesgcm = AESGCM(_derive_aes_key(settings.encryption_master_key))
        plaintext = aesgcm.decrypt(nonce, ciphertext, None)
        return plaintext.decode("utf-8")
    except (ValueError, InvalidTag) as exc:
        raise AppError("DECRYPTION_ERROR", "Failed to decrypt protected secret.") from exc


# ------------------------------------------------------------------
# RFC 6238 TOTP & Recovery Codes
# ------------------------------------------------------------------


def generate_totp_secret(nbytes: int = 20) -> str:
    """Generate a Base32-encoded 160-bit TOTP shared secret (RFC 6238)."""
    return base64.b32encode(secrets.token_bytes(nbytes)).decode("ascii").rstrip("=")


def build_totp_provisioning_uri(*, secret: str, account_name: str, issuer: str) -> str:
    """Build standard otpauth://totp URI for authenticator apps."""
    label = quote(f"{issuer}:{account_name}")
    iss = quote(issuer)
    return f"otpauth://totp/{label}?secret={secret}&issuer={iss}&algorithm=SHA1&digits=6&period=30"


def _hotp_value(secret: str, counter: int, digits: int = 6) -> str:
    padded = secret.upper() + "=" * ((8 - len(secret) % 8) % 8)
    key = base64.b32decode(padded, casefold=True)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % (10**digits)
    return f"{code_int:0{digits}d}"


def generate_totp_code(secret: str, *, at_time: float | None = None, step_seconds: int = 30) -> str:
    """Generate the current 6-digit RFC 6238 TOTP code."""
    ts = time.time() if at_time is None else at_time
    counter = int(ts // step_seconds)
    return _hotp_value(secret, counter)


def verify_totp_code(
    secret: str,
    code: str,
    *,
    at_time: float | None = None,
    step_seconds: int = 30,
    window: int = 1,
    last_used_step: int | None = None,
) -> int | None:
    """Verify a 6-digit TOTP code with strict replay prevention.

    Returns the matched time step if valid and strictly newer than `last_used_step`,
    or None if invalid or replayed.
    """
    cleaned = code.strip().replace(" ", "")
    if len(cleaned) != 6 or not cleaned.isdigit():
        return None
    ts = time.time() if at_time is None else at_time
    current_step = int(ts // step_seconds)
    for offset in range(-window, window + 1):
        candidate_step = current_step + offset
        if last_used_step is not None and candidate_step <= last_used_step:
            continue
        expected = _hotp_value(secret, candidate_step)
        if hmac.compare_digest(cleaned, expected):
            return candidate_step
    return None


def generate_recovery_codes(count: int = 10) -> list[str]:
    """Generate human-readable single-use MFA recovery codes (e.g. A1B2-C3D4)."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    codes: list[str] = []
    for _ in range(count):
        part1 = "".join(secrets.choice(alphabet) for _ in range(4))
        part2 = "".join(secrets.choice(alphabet) for _ in range(4))
        codes.append(f"{part1}-{part2}")
    return codes


def normalize_recovery_code(code: str) -> str:
    return code.strip().upper().replace("-", "").replace(" ", "")


# ------------------------------------------------------------------
# JWT Access & MFA Challenge Tokens (with iss, aud, kid rotation)
# ------------------------------------------------------------------


def create_access_token(
    *,
    subject: UUID,
    scope: PrincipalScope,
    settings: Settings,
    tenant_id: UUID | None = None,
    roles: list[str] | None = None,
    session_id: UUID | None = None,
) -> str:
    """Create a short-lived signed JWT access token with iss, aud, and kid claims."""
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": str(subject),
        "scope": scope,
        "roles": roles or [],
        "jti": str(uuid4()),
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.jwt_access_token_expire_minutes)).timestamp()),
        "type": "access",
    }
    if tenant_id is not None:
        payload["tid"] = str(tenant_id)
    if session_id is not None:
        payload["sid"] = str(session_id)

    return jwt.encode(
        payload,
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
        headers={"kid": settings.jwt_key_id},
    )


def _decode_jwt_with_rotation(token: str, settings: Settings) -> dict[str, Any]:
    """Verify JWT against active signing key, falling back to configured previous keys."""
    candidate_keys = [settings.jwt_secret_key, *settings.jwt_previous_secret_keys]
    last_error: Exception | None = None
    for key in candidate_keys:
        if not key:
            continue
        try:
            payload: dict[str, Any] = jwt.decode(
                token,
                key,
                algorithms=[settings.jwt_algorithm],
                issuer=settings.jwt_issuer,
                audience=settings.jwt_audience,
                options={"require": ["sub", "exp", "iat", "iss", "aud"]},
            )
            return payload
        except jwt.PyJWTError as exc:
            last_error = exc
    raise UnauthorizedError("Invalid or expired authentication token.") from last_error


def decode_access_token(token: str, settings: Settings) -> dict[str, Any]:
    """Decode and strictly validate a JWT access token (signature, iss, aud, alg, type)."""
    payload = _decode_jwt_with_rotation(token, settings)
    if payload.get("type") != "access" or "sub" not in payload or "scope" not in payload:
        raise UnauthorizedError("Malformed access token.")
    return payload


def create_mfa_challenge_token(
    *,
    subject: UUID,
    scope: PrincipalScope,
    settings: Settings,
    tenant_id: UUID | None = None,
    ttl_seconds: int = 300,
) -> str:
    """Issue a short-lived signed token representing a pending MFA challenge after password auth."""
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": str(subject),
        "scope": scope,
        "jti": str(uuid4()),
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl_seconds)).timestamp()),
        "type": "mfa_challenge",
    }
    if tenant_id is not None:
        payload["tid"] = str(tenant_id)
    return jwt.encode(
        payload,
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
        headers={"kid": settings.jwt_key_id},
    )


def decode_mfa_challenge_token(token: str, settings: Settings) -> dict[str, Any]:
    """Decode and validate an MFA challenge token."""
    payload = _decode_jwt_with_rotation(token, settings)
    if payload.get("type") != "mfa_challenge" or "sub" not in payload or "scope" not in payload:
        raise UnauthorizedError("Invalid MFA challenge token.")
    return payload


# ------------------------------------------------------------------
# Secret Redaction for Security Events & Audit Logs
# ------------------------------------------------------------------


def redact_sensitive_dict(data: dict[str, Any]) -> dict[str, Any]:
    """Recursively redact sensitive keys so secrets never enter security/audit logs."""
    cleaned: dict[str, Any] = {}
    for key, value in data.items():
        lowered = key.lower()
        if any(marker in lowered for marker in _SENSITIVE_KEY_MARKERS):
            cleaned[key] = "[REDACTED]"
        elif isinstance(value, dict):
            cleaned[key] = redact_sensitive_dict(value)
        else:
            cleaned[key] = value
    return cleaned
