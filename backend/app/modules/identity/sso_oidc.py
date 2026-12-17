"""Complete OIDC Single Sign-On engine: discovery, JWKS rotation cache, PKCE S256 & verification."""

import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

import httpx
import jwt
import structlog
from jwt import InvalidTokenError, PyJWK
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import (
    AppError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
)
from app.core.security import (
    decrypt_secret,
    encrypt_secret,
    generate_opaque_token,
    hash_opaque_token,
)
from app.core.tenant_context import apply_tenant_rls_context
from app.infrastructure.redis import get_redis_client, system_redis_key
from app.modules.identity.models import ExternalIdentityProvider, SSOAuthTransaction
from app.modules.identity.schemas import AuthTokenResponse
from app.modules.identity.security_events import record_security_event
from app.modules.identity.sso_security import generate_pkce_pair, validate_external_url
from app.modules.identity.sso_unified import UnifiedSSOService, extract_mapped_attributes

_ALLOWED_OIDC_ALGS = ["RS256", "RS384", "RS512", "ES256", "ES384", "ES512"]
_PROCESS_JWKS_CACHE: dict[str, tuple[datetime, dict[str, Any]]] = {}


class OIDCService:
    """Standards-compliant OpenID Connect Relying Party (Authorization Code + PKCE S256)."""

    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        *,
        http_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.session = session
        self.settings = settings
        self._http_transport = http_transport
        self.unified = UnifiedSSOService(session, settings)

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=self._http_transport,
            timeout=float(self.settings.oidc_http_timeout_seconds),
            follow_redirects=False,
        )

    async def discover_provider_metadata(
        self, provider: ExternalIdentityProvider, *, force_refresh: bool = False
    ) -> dict[str, Any]:
        """Fetch & validate OIDC `.well-known/openid-configuration` (with DB metadata cache)."""
        cached = (provider.metadata_json or {}).get("oidc_discovery")
        if isinstance(cached, dict) and not force_refresh:
            cached_at_raw = cached.get("_cached_at")
            if isinstance(cached_at_raw, str):
                try:
                    cached_at = datetime.fromisoformat(cached_at_raw)
                    if datetime.now(UTC) - cached_at < timedelta(minutes=15):
                        return cached
                except ValueError:
                    pass

        issuer_url = validate_external_url(
            provider.issuer_url, settings=self.settings, purpose="OIDC issuer URL"
        ).rstrip("/")
        discovery_url = f"{issuer_url}/.well-known/openid-configuration"
        validate_external_url(discovery_url, settings=self.settings, purpose="OIDC discovery URL")

        try:
            async with self._client() as client:
                resp = await client.get(discovery_url)
                resp.raise_for_status()
                doc = resp.json()
        except Exception as exc:
            provider.health_status = "unhealthy"
            provider.last_checked_at = datetime.now(UTC)
            provider.last_error = f"OIDC discovery failed: {type(exc).__name__}"[:500]
            await self.session.flush()
            raise AppError(
                "OIDC_PROVIDER_UNAVAILABLE",
                "Unable to retrieve OIDC provider discovery metadata.",
                status_code=502,
            ) from exc

        if not isinstance(doc, dict):
            raise AppError(
                "OIDC_INVALID_METADATA",
                "OIDC discovery document is not a JSON object.",
                status_code=502,
            )

        doc_issuer = str(doc.get("issuer") or "").rstrip("/")
        if doc_issuer != issuer_url:
            raise AppError(
                "OIDC_INVALID_METADATA",
                "OIDC discovery issuer mismatch.",
                status_code=502,
            )

        required_endpoints = ("authorization_endpoint", "token_endpoint", "jwks_uri")
        for key in required_endpoints:
            val = doc.get(key)
            if not isinstance(val, str) or not val:
                raise AppError(
                    "OIDC_INVALID_METADATA",
                    f"OIDC discovery metadata missing '{key}'.",
                    status_code=502,
                )
            validate_external_url(val, settings=self.settings, purpose=f"OIDC {key}")

        doc["_cached_at"] = datetime.now(UTC).isoformat()
        meta = dict(provider.metadata_json or {})
        meta["oidc_discovery"] = doc
        provider.metadata_json = meta
        provider.health_status = "healthy"
        provider.last_checked_at = datetime.now(UTC)
        provider.last_error = None
        await self.session.flush()
        return doc

    async def fetch_jwks(self, jwks_uri: str, *, force_refresh: bool = False) -> dict[str, Any]:
        """Retrieve JWKS via Redis cache (with process fallback) and refresh cleanly on rotation."""
        validate_external_url(jwks_uri, settings=self.settings, purpose="OIDC JWKS URI")
        cache_key = system_redis_key(
            "sso_jwks", hashlib.sha256(jwks_uri.encode("utf-8")).hexdigest()
        )

        if not force_refresh:
            redis = await get_redis_client()
            if redis is not None:
                try:
                    raw = await redis.get(cache_key)
                    if raw:
                        parsed = json.loads(raw)
                        if isinstance(parsed, dict) and isinstance(parsed.get("keys"), list):
                            return parsed
                except Exception as exc:
                    structlog.get_logger(__name__).debug(
                        "jwks_cache_read_skipped", error=type(exc).__name__
                    )
            local_hit = _PROCESS_JWKS_CACHE.get(jwks_uri)
            if local_hit and local_hit[0] > datetime.now(UTC):
                return local_hit[1]

        try:
            async with self._client() as client:
                resp = await client.get(jwks_uri)
                resp.raise_for_status()
                jwks = resp.json()
        except Exception as exc:
            raise AppError(
                "OIDC_JWKS_UNAVAILABLE",
                "Unable to retrieve OIDC signing keys (JWKS).",
                status_code=502,
            ) from exc

        if not isinstance(jwks, dict) or not isinstance(jwks.get("keys"), list) or not jwks["keys"]:
            raise AppError("OIDC_INVALID_JWKS", "Invalid or empty JWKS payload.", status_code=502)

        redis = await get_redis_client()
        if redis is not None:
            try:
                await redis.set(cache_key, json.dumps(jwks), ex=300)
            except Exception as exc:
                structlog.get_logger(__name__).debug(
                    "jwks_cache_write_skipped", error=type(exc).__name__
                )
        _PROCESS_JWKS_CACHE[jwks_uri] = (datetime.now(UTC) + timedelta(minutes=5), jwks)
        return jwks

    async def initiate_authorization(
        self,
        provider_id: UUID,
        *,
        redirect_uri: str,
        tenant_id: UUID | None = None,
        ip_address: str | None = None,
    ) -> dict[str, Any]:
        """Initiate OIDC Authorization Code flow with state, nonce, and PKCE S256."""
        await self.session.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
        provider = await self.session.get(ExternalIdentityProvider, provider_id)
        if provider is None or not provider.is_active or provider.protocol != "oidc":
            raise NotFoundError("Active OIDC provider not found.")
        if tenant_id is not None and provider.tenant_id != tenant_id:
            raise NotFoundError("Active OIDC provider not found.")
        if provider.tenant_id is not None:
            await apply_tenant_rls_context(
                self.session, tenant_id=provider.tenant_id, scope="tenant"
            )

        if not redirect_uri.startswith(("https://", "http://localhost", "http://127.0.0.1")) and (
            not self.settings.sso_allow_insecure_test_urls
        ):
            raise AppError("INVALID_REDIRECT_URI", "OIDC redirect_uri must use HTTPS.")

        discovery = await self.discover_provider_metadata(provider)
        state = generate_opaque_token(32)
        nonce = generate_opaque_token(24)
        code_verifier, code_challenge = generate_pkce_pair()
        expires_at = datetime.now(UTC) + timedelta(minutes=10)

        txn = SSOAuthTransaction(
            provider_id=provider.id,
            tenant_id=provider.tenant_id,
            protocol="oidc",
            flow_type="sp_initiated",
            state_hash=hash_opaque_token(state),
            nonce=nonce,
            pkce_verifier_encrypted=encrypt_secret(code_verifier, self.settings),
            redirect_uri=redirect_uri,
            expires_at=expires_at,
        )
        self.session.add(txn)
        await self.session.flush()

        scopes = provider.scopes or ["openid", "email", "profile"]
        if "openid" not in scopes:
            scopes = ["openid", *scopes]

        params = urlencode(
            {
                "response_type": "code",
                "client_id": provider.client_id,
                "redirect_uri": redirect_uri,
                "scope": " ".join(scopes),
                "state": state,
                "nonce": nonce,
                "code_challenge": code_challenge,
                "code_challenge_method": "S256",
            }
        )
        auth_url = f"{discovery['authorization_endpoint']}?{params}"

        await record_security_event(
            self.session,
            event_type="sso.oidc.initiated",
            severity="info",
            result="success",
            tenant_id=provider.tenant_id,
            ip_address=ip_address,
            details={"provider_id": str(provider.id)},
        )
        return {
            "provider_id": provider.id,
            "protocol": "oidc",
            "authorization_url": auth_url,
            "state": state,
            "expires_at": expires_at,
        }

    async def handle_callback(
        self,
        *,
        state: str,
        code: str,
        redirect_uri: str | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> AuthTokenResponse:
        """Validate OIDC callback state/PKCE/nonce/ID-token signature and complete login."""
        if not state.strip() or not code.strip():
            raise UnauthorizedError("Invalid OIDC callback parameters.")

        # Resolve transaction safely under internal lookup, then lock into tenant RLS scope.
        await self.session.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
        state_hash = hash_opaque_token(state.strip())
        txn = (
            await self.session.execute(
                select(SSOAuthTransaction)
                .where(SSOAuthTransaction.state_hash == state_hash)
                .with_for_update()
            )
        ).scalar_one_or_none()

        now = datetime.now(UTC)
        if (
            txn is None
            or txn.protocol != "oidc"
            or txn.used_at is not None
            or txn.expires_at <= now
        ):
            raise UnauthorizedError("Invalid or expired OIDC transaction state.")

        if redirect_uri and txn.redirect_uri and redirect_uri != txn.redirect_uri:
            raise UnauthorizedError("OIDC callback redirect_uri mismatch.")

        # Mark single-use BEFORE remote network call to block concurrent replay.
        txn.used_at = now
        await self.session.flush()

        provider = await self.session.get(ExternalIdentityProvider, txn.provider_id)
        if provider is None or not provider.is_active or provider.protocol != "oidc":
            raise ForbiddenError("OIDC provider is inactive or unavailable.")
        if provider.tenant_id is not None:
            await apply_tenant_rls_context(
                self.session, tenant_id=provider.tenant_id, scope="tenant"
            )

        discovery = await self.discover_provider_metadata(provider)
        token_payload: dict[str, str] = {
            "grant_type": "authorization_code",
            "code": code.strip(),
            "redirect_uri": txn.redirect_uri or (redirect_uri or ""),
            "client_id": provider.client_id,
        }
        if txn.pkce_verifier_encrypted:
            token_payload["code_verifier"] = decrypt_secret(
                txn.pkce_verifier_encrypted, self.settings
            )
        if provider.client_secret_encrypted:
            token_payload["client_secret"] = decrypt_secret(
                provider.client_secret_encrypted, self.settings
            )

        try:
            async with self._client() as client:
                token_resp = await client.post(
                    discovery["token_endpoint"],
                    data=token_payload,
                    headers={"Accept": "application/json"},
                )
        except Exception as exc:
            await record_security_event(
                self.session,
                event_type="sso.oidc.token_exchange_failed",
                severity="warning",
                result="failure",
                tenant_id=provider.tenant_id,
                ip_address=ip_address,
                details={"provider_id": str(provider.id), "reason": type(exc).__name__},
            )
            raise AppError(
                "OIDC_PROVIDER_UNAVAILABLE",
                "Failed to contact OIDC token endpoint.",
                status_code=502,
            ) from exc

        if token_resp.status_code >= 500:
            await record_security_event(
                self.session,
                event_type="sso.oidc.token_endpoint_outage",
                severity="warning",
                result="failure",
                tenant_id=provider.tenant_id,
                ip_address=ip_address,
                details={"provider_id": str(provider.id), "status": token_resp.status_code},
            )
            raise AppError(
                "OIDC_PROVIDER_UNAVAILABLE",
                "OIDC provider token endpoint is temporarily unavailable.",
                status_code=502,
            )

        if token_resp.status_code >= 400:
            await record_security_event(
                self.session,
                event_type="sso.oidc.token_exchange_rejected",
                severity="warning",
                result="failure",
                tenant_id=provider.tenant_id,
                ip_address=ip_address,
                details={"provider_id": str(provider.id), "status": token_resp.status_code},
            )
            raise UnauthorizedError("OIDC provider rejected authorization code exchange.")

        token_data = token_resp.json()
        raw_id_token = token_data.get("id_token") if isinstance(token_data, dict) else None
        if not isinstance(raw_id_token, str) or not raw_id_token:
            raise UnauthorizedError("OIDC token response did not include an id_token.")

        claims = await self._verify_id_token(
            raw_id_token=raw_id_token,
            provider=provider,
            discovery=discovery,
            expected_nonce=txn.nonce,
        )

        subject = str(claims.get("sub") or "").strip()
        if not subject:
            raise UnauthorizedError("OIDC ID token is missing required 'sub' claim.")

        email, email_verified, full_name, normalized_attrs = extract_mapped_attributes(
            claims, provider.attribute_mapping
        )
        return await self.unified.complete_sso_authentication(
            provider=provider,
            external_subject=subject,
            email=email,
            email_verified=email_verified,
            full_name=full_name,
            attributes=normalized_attrs,
            ip_address=ip_address,
            user_agent=user_agent,
        )

    async def _verify_id_token(
        self,
        *,
        raw_id_token: str,
        provider: ExternalIdentityProvider,
        discovery: dict[str, Any],
        expected_nonce: str | None,
    ) -> dict[str, Any]:
        """Verify ID token signature against JWKS (supporting key rotation) and validate claims."""
        try:
            header = jwt.get_unverified_header(raw_id_token)
        except InvalidTokenError as exc:
            raise UnauthorizedError("Malformed OIDC ID token header.") from exc

        alg = header.get("alg")
        if alg not in _ALLOWED_OIDC_ALGS:
            raise UnauthorizedError("Unsupported or insecure OIDC ID token signing algorithm.")

        kid = header.get("kid")
        jwks_uri = str(discovery["jwks_uri"])
        jwks = await self.fetch_jwks(jwks_uri, force_refresh=False)
        jwk_dict = self._select_jwk(jwks, kid=kid)
        if jwk_dict is None:
            # Handle key rotation by refreshing JWKS once
            jwks = await self.fetch_jwks(jwks_uri, force_refresh=True)
            jwk_dict = self._select_jwk(jwks, kid=kid)
        if jwk_dict is None:
            raise UnauthorizedError("Signing key (kid) not found in OIDC JWKS.")

        signing_key = PyJWK.from_dict(jwk_dict).key
        try:
            claims = jwt.decode(
                raw_id_token,
                signing_key,
                algorithms=_ALLOWED_OIDC_ALGS,
                issuer=str(discovery["issuer"]),
                audience=provider.client_id,
                leeway=self.settings.sso_clock_skew_seconds,
                options={
                    "require": ["exp", "iss", "aud", "sub"],
                    "verify_signature": True,
                    "verify_exp": True,
                    "verify_iat": True,
                    "verify_nbf": True,
                    "verify_iss": True,
                    "verify_aud": True,
                },
            )
        except InvalidTokenError as exc:
            raise UnauthorizedError("OIDC ID token verification failed.") from exc

        # OIDC Core §3.1.3.7: if `aud` is an array with >1 audience, `azp` must match client_id.
        aud_claim = claims.get("aud")
        if (
            isinstance(aud_claim, list)
            and len(aud_claim) > 1
            and claims.get("azp") != provider.client_id
        ):
            raise UnauthorizedError("OIDC ID token authorized party (azp) mismatch.")

        # Validate nonce
        token_nonce = claims.get("nonce")
        if expected_nonce and (
            not isinstance(token_nonce, str) or not hmac.compare_digest(token_nonce, expected_nonce)
        ):
            raise UnauthorizedError("OIDC ID token nonce validation failed.")

        return dict(claims)

    @staticmethod
    def _select_jwk(jwks: dict[str, Any], *, kid: str | None) -> dict[str, Any] | None:
        keys = [k for k in jwks.get("keys", []) if isinstance(k, dict)]
        if kid:
            for item in keys:
                if item.get("kid") == kid and item.get("use", "sig") == "sig":
                    return item
            return None
        sig_keys = [k for k in keys if k.get("use", "sig") == "sig"]
        return sig_keys[0] if len(sig_keys) == 1 else None

    async def check_health(self, provider: ExternalIdentityProvider) -> tuple[str, str | None]:
        """Probe OIDC discovery and JWKS endpoints and record health status."""
        try:
            discovery = await self.discover_provider_metadata(provider, force_refresh=True)
            await self.fetch_jwks(str(discovery["jwks_uri"]), force_refresh=True)
            provider.health_status = "healthy"
            provider.last_error = None
        except Exception as exc:
            provider.health_status = "unhealthy"
            provider.last_error = str(exc)[:500]
        provider.last_checked_at = datetime.now(UTC)
        await self.session.flush()
        return provider.health_status, provider.last_error
