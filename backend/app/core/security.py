import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from app.core.config import Settings
from app.core.exceptions import UnauthorizedError

_password_hasher = PasswordHasher()

PrincipalScope = Literal["internal", "tenant"]


def hash_password(plain_password: str) -> str:
    """Hash a password using Argon2id."""
    return str(_password_hasher.hash(plain_password))


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against an Argon2id hash."""
    try:
        return bool(_password_hasher.verify(password_hash, plain_password))
    except VerifyMismatchError:
        return False


def generate_opaque_token(nbytes: int = 48) -> str:
    """Generate a cryptographically secure URL-safe opaque token (refresh/reset/invite)."""
    return secrets.token_urlsafe(nbytes)


def hash_opaque_token(raw_token: str) -> str:
    """Hash an opaque token with SHA-256 before database storage."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def create_access_token(
    *,
    subject: UUID,
    scope: PrincipalScope,
    settings: Settings,
    tenant_id: UUID | None = None,
    roles: list[str] | None = None,
    session_id: UUID | None = None,
) -> str:
    """Create a short-lived signed JWT access token."""
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": str(subject),
        "scope": scope,
        "roles": roles or [],
        "jti": str(uuid4()),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.jwt_access_token_expire_minutes)).timestamp()),
        "type": "access",
    }
    if tenant_id is not None:
        payload["tid"] = str(tenant_id)
    if session_id is not None:
        payload["sid"] = str(session_id)

    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str, settings: Settings) -> dict[str, Any]:
    """Decode and validate a JWT access token."""
    try:
        payload: dict[str, Any] = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
        )
    except jwt.PyJWTError as exc:
        raise UnauthorizedError("Invalid or expired access token.") from exc

    if payload.get("type") != "access" or "sub" not in payload or "scope" not in payload:
        raise UnauthorizedError("Malformed access token.")
    return payload
