"""Module 2 IAM Services: Security Policies, MFA, Service Accounts/API Keys, External IdP,
and Account/Session Administration.
"""

from datetime import UTC, datetime, timedelta
from typing import Protocol
from uuid import UUID

from sqlalchemy import desc, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import (
    AppError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
)
from app.core.security import (
    PrincipalScope,
    build_totp_provisioning_uri,
    decrypt_secret,
    encrypt_secret,
    generate_api_key,
    generate_recovery_codes,
    generate_totp_secret,
    hash_opaque_token,
    normalize_recovery_code,
    validate_password_policy,
    verify_password,
    verify_totp_code,
)
from app.modules.audit.service import record_audit_event
from app.modules.identity.models import (
    APIKey,
    ExternalIdentity,
    ExternalIdentityProvider,
    PasswordHistory,
    Permission,
    Role,
    SecurityEvent,
    SecurityPolicy,
    ServiceAccount,
    User,
    UserMFAMethod,
    UserMFARecoveryCode,
    UserSession,
)
from app.modules.identity.schemas import (
    APIKeyCreatedResponse,
    APIKeyCreateRequest,
    APIKeyResponse,
    ExternalIdentityLinkRequest,
    ExternalIdPCreateRequest,
    ExternalIdPUpdateRequest,
    MFAEnrollResponse,
    MFAVerifySetupResponse,
    SecurityPolicyResponse,
    SecurityPolicyUpdateRequest,
    ServiceAccountCreateRequest,
    UpdateUserRequest,
)
from app.modules.identity.security_events import (
    enqueue_security_outbox_event,
    record_security_event,
)


class OIDCClaimsVerifier(Protocol):
    """Protocol for verifying external OIDC ID tokens via provider JWKS.

    Live OIDC SSO token exchange requires a reachable external IdP JWKS endpoint;
    implementations must strictly validate signature, iss, aud, exp, and nonce.
    """

    async def verify_id_token(
        self, *, provider: ExternalIdentityProvider, id_token: str
    ) -> dict[str, object]: ...


# ------------------------------------------------------------------
# Security Policy Service
# ------------------------------------------------------------------


class SecurityPolicyService:
    """Manages platform-wide and tenant-scoped password, lockout, MFA, and session policies."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_effective_policy(
        self, *, tenant_id: UUID | None = None
    ) -> SecurityPolicyResponse:
        if tenant_id is not None:
            tenant_row = (
                await self.session.execute(
                    select(SecurityPolicy).where(SecurityPolicy.tenant_id == tenant_id)
                )
            ).scalar_one_or_none()
            if tenant_row is not None:
                return SecurityPolicyResponse.model_validate(tenant_row)

        platform_row = (
            await self.session.execute(
                select(SecurityPolicy).where(SecurityPolicy.tenant_id.is_(None))
            )
        ).scalar_one_or_none()
        if platform_row is not None:
            return SecurityPolicyResponse.model_validate(platform_row)

        return SecurityPolicyResponse(
            scope_type="tenant" if tenant_id else "platform",
            tenant_id=tenant_id,
            min_password_length=10,
            require_uppercase=True,
            require_lowercase=True,
            require_digit=True,
            require_special=False,
            password_history_count=5,
            max_failed_login_attempts=5,
            lockout_duration_minutes=15,
            mfa_required_for_privileged_roles=False,
            max_concurrent_sessions=10,
        )

    async def update_policy(
        self,
        data: SecurityPolicyUpdateRequest,
        *,
        actor_id: UUID,
        tenant_id: UUID | None = None,
    ) -> SecurityPolicy:
        stmt = (
            select(SecurityPolicy).where(SecurityPolicy.tenant_id == tenant_id)
            if tenant_id is not None
            else select(SecurityPolicy).where(SecurityPolicy.tenant_id.is_(None))
        )
        row = (await self.session.execute(stmt)).scalar_one_or_none()
        if row is None:
            row = SecurityPolicy(
                scope_type="tenant" if tenant_id else "platform",
                tenant_id=tenant_id,
                updated_by=actor_id,
                **data.model_dump(),
            )
            self.session.add(row)
        else:
            for field, value in data.model_dump().items():
                setattr(row, field, value)
            row.updated_by = actor_id
        await self.session.flush()
        await self.session.refresh(row)

        await record_security_event(
            self.session,
            event_type="security.policy.updated",
            severity="warning",
            result="success",
            actor_id=actor_id,
            tenant_id=tenant_id,
            details={"scope_type": row.scope_type},
        )
        await record_audit_event(
            self.session,
            action="security.policy.updated",
            resource_type="security_policy",
            resource_id=str(row.id),
            actor_id=actor_id,
            tenant_id=tenant_id,
            metadata={"scope_type": row.scope_type},
        )
        return row

    async def enforce_password_rules(
        self, *, user_id: UUID | None, plain_password: str, tenant_id: UUID | None = None
    ) -> None:
        policy = await self.get_effective_policy(tenant_id=tenant_id)
        validate_password_policy(
            plain_password,
            min_length=policy.min_password_length,
            require_uppercase=policy.require_uppercase,
            require_lowercase=policy.require_lowercase,
            require_digit=policy.require_digit,
            require_special=policy.require_special,
        )
        if user_id is not None and policy.password_history_count > 0:
            history_rows = (
                (
                    await self.session.execute(
                        select(PasswordHistory)
                        .where(PasswordHistory.user_id == user_id)
                        .order_by(desc(PasswordHistory.created_at))
                        .limit(policy.password_history_count)
                    )
                )
                .scalars()
                .all()
            )
            for item in history_rows:
                if verify_password(plain_password, item.password_hash):
                    raise AppError(
                        "PASSWORD_REUSED",
                        f"New password cannot reuse any of your last "
                        f"{policy.password_history_count} passwords.",
                    )


# ------------------------------------------------------------------
# MFA Service (TOTP + Single-Use Recovery Codes)
# ------------------------------------------------------------------


class MFAService:
    """RFC 6238 TOTP enrollment, replay-protected verification, and hashed recovery codes."""

    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings

    async def enroll_totp(self, *, user_id: UUID, label: str) -> MFAEnrollResponse:
        user = await self.session.get(User, user_id)
        if user is None or user.deleted_at is not None or not user.is_active:
            raise NotFoundError("User not found.")

        raw_secret = generate_totp_secret()
        method = UserMFAMethod(
            user_id=user.id,
            method_type="totp",
            label=label.strip(),
            secret_encrypted=encrypt_secret(raw_secret, self.settings),
            is_verified=False,
            is_active=False,
        )
        self.session.add(method)
        await self.session.flush()
        await self.session.refresh(method)

        uri = build_totp_provisioning_uri(
            secret=raw_secret,
            account_name=user.email,
            issuer=self.settings.app_name,
        )
        await record_security_event(
            self.session,
            event_type="mfa.totp.enrollment_started",
            severity="info",
            result="success",
            actor_id=user.id,
            target_user_id=user.id,
            details={"method_id": str(method.id)},
        )
        return MFAEnrollResponse(
            method_id=method.id,
            label=method.label,
            secret=raw_secret,
            provisioning_uri=uri,
        )

    async def verify_and_activate_totp(
        self,
        *,
        user_id: UUID,
        method_id: UUID,
        code: str,
        ip_address: str | None = None,
    ) -> MFAVerifySetupResponse:
        method = await self.session.get(UserMFAMethod, method_id)
        if method is None or method.user_id != user_id or method.disabled_at is not None:
            raise NotFoundError("MFA enrollment method not found.")

        secret = decrypt_secret(method.secret_encrypted, self.settings)
        matched_step = verify_totp_code(secret, code, last_used_step=method.last_used_step)
        if matched_step is None:
            await record_security_event(
                self.session,
                event_type="mfa.totp.verify_failed",
                severity="warning",
                result="failure",
                actor_id=user_id,
                target_user_id=user_id,
                ip_address=ip_address,
                details={"method_id": str(method.id)},
            )
            raise UnauthorizedError("Invalid TOTP verification code.")

        now = datetime.now(UTC)
        method.is_verified = True
        method.is_active = True
        method.last_used_step = matched_step
        method.verified_at = now

        user = await self.session.get(User, user_id)
        if user is not None:
            user.mfa_enabled = True

        recovery_codes = await self._replace_recovery_codes(user_id=user_id)
        await self.session.flush()

        await record_security_event(
            self.session,
            event_type="mfa.totp.activated",
            severity="info",
            result="success",
            actor_id=user_id,
            target_user_id=user_id,
            ip_address=ip_address,
            details={"method_id": str(method.id)},
        )
        await enqueue_security_outbox_event(
            self.session,
            event_name="identity.mfa.enabled",
            payload={"user_id": str(user_id), "method_type": "totp"},
        )
        return MFAVerifySetupResponse(mfa_enabled=True, recovery_codes=recovery_codes)

    async def verify_challenge_code(
        self, *, user_id: UUID, code: str, ip_address: str | None = None
    ) -> str:
        """Verify either an active TOTP code (with replay protection) or a single-use recovery code.

        Returns the method used ("totp" or "recovery_code").
        """
        methods = (
            (
                await self.session.execute(
                    select(UserMFAMethod).where(
                        UserMFAMethod.user_id == user_id,
                        UserMFAMethod.is_active.is_(True),
                        UserMFAMethod.is_verified.is_(True),
                        UserMFAMethod.disabled_at.is_(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        for method in methods:
            secret = decrypt_secret(method.secret_encrypted, self.settings)
            matched_step = verify_totp_code(secret, code, last_used_step=method.last_used_step)
            if matched_step is not None:
                method.last_used_step = matched_step
                await self.session.flush()
                return "totp"

        # Try single-use hashed recovery codes
        normalized = normalize_recovery_code(code)
        code_hash = hash_opaque_token(normalized)
        rc = (
            await self.session.execute(
                select(UserMFARecoveryCode).where(
                    UserMFARecoveryCode.user_id == user_id,
                    UserMFARecoveryCode.code_hash == code_hash,
                    UserMFARecoveryCode.used_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if rc is not None:
            rc.used_at = datetime.now(UTC)
            await self.session.flush()
            await record_security_event(
                self.session,
                event_type="mfa.recovery_code.used",
                severity="warning",
                result="success",
                actor_id=user_id,
                target_user_id=user_id,
                ip_address=ip_address,
            )
            return "recovery_code"

        await record_security_event(
            self.session,
            event_type="mfa.challenge.failed",
            severity="warning",
            result="failure",
            actor_id=user_id,
            target_user_id=user_id,
            ip_address=ip_address,
        )
        raise UnauthorizedError("Invalid MFA verification or recovery code.")

    async def disable_mfa(
        self,
        *,
        user_id: UUID,
        password: str,
        code: str,
        ip_address: str | None = None,
    ) -> None:
        user = await self.session.get(User, user_id)
        if user is None or not verify_password(password, user.password_hash):
            raise UnauthorizedError("Current password is incorrect.")
        await self.verify_challenge_code(user_id=user_id, code=code, ip_address=ip_address)
        await self._deactivate_all_mfa(user_id=user_id, actor_id=user_id, reason="user_disabled")

    async def admin_reset_mfa(
        self, *, target_user_id: UUID, actor_id: UUID, reason: str | None = None
    ) -> None:
        user = await self.session.get(User, target_user_id)
        if user is None or user.deleted_at is not None:
            raise NotFoundError("User not found.")
        await self._deactivate_all_mfa(
            user_id=target_user_id,
            actor_id=actor_id,
            reason=reason or "admin_reset",
        )
        # Revoke active sessions on admin MFA reset to force clean re-authentication
        await self.session.execute(
            update(UserSession)
            .where(UserSession.user_id == target_user_id, UserSession.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC), revocation_reason="mfa_admin_reset")
        )
        await self.session.flush()

    async def list_methods(self, *, user_id: UUID) -> list[UserMFAMethod]:
        rows = (
            (
                await self.session.execute(
                    select(UserMFAMethod)
                    .where(UserMFAMethod.user_id == user_id, UserMFAMethod.disabled_at.is_(None))
                    .order_by(UserMFAMethod.created_at)
                )
            )
            .scalars()
            .all()
        )
        return list(rows)

    async def regenerate_recovery_codes(
        self, *, user_id: UUID, password: str, code: str
    ) -> list[str]:
        user = await self.session.get(User, user_id)
        if user is None or not verify_password(password, user.password_hash):
            raise UnauthorizedError("Current password is incorrect.")
        await self.verify_challenge_code(user_id=user_id, code=code)
        codes = await self._replace_recovery_codes(user_id=user_id)
        await record_security_event(
            self.session,
            event_type="mfa.recovery_codes.regenerated",
            severity="warning",
            result="success",
            actor_id=user_id,
            target_user_id=user_id,
        )
        return codes

    async def _replace_recovery_codes(self, *, user_id: UUID) -> list[str]:
        existing = (
            (
                await self.session.execute(
                    select(UserMFARecoveryCode).where(UserMFARecoveryCode.user_id == user_id)
                )
            )
            .scalars()
            .all()
        )
        for row in existing:
            await self.session.delete(row)
        await self.session.flush()

        raw_codes = generate_recovery_codes(10)
        for raw in raw_codes:
            self.session.add(
                UserMFARecoveryCode(
                    user_id=user_id,
                    code_hash=hash_opaque_token(normalize_recovery_code(raw)),
                )
            )
        await self.session.flush()
        return raw_codes

    async def _deactivate_all_mfa(self, *, user_id: UUID, actor_id: UUID, reason: str) -> None:
        now = datetime.now(UTC)
        await self.session.execute(
            update(UserMFAMethod)
            .where(UserMFAMethod.user_id == user_id, UserMFAMethod.disabled_at.is_(None))
            .values(is_active=False, disabled_at=now)
        )
        existing_codes = (
            (
                await self.session.execute(
                    select(UserMFARecoveryCode).where(UserMFARecoveryCode.user_id == user_id)
                )
            )
            .scalars()
            .all()
        )
        for row in existing_codes:
            await self.session.delete(row)
        user = await self.session.get(User, user_id)
        if user is not None:
            user.mfa_enabled = False
        await self.session.flush()

        await record_security_event(
            self.session,
            event_type="mfa.disabled",
            severity="high",
            result="success",
            actor_id=actor_id,
            target_user_id=user_id,
            details={"reason": reason},
        )
        await enqueue_security_outbox_event(
            self.session,
            event_name="identity.mfa.disabled",
            payload={"user_id": str(user_id), "reason": reason},
        )


# ------------------------------------------------------------------
# Service Accounts & API Keys
# ------------------------------------------------------------------


class ServiceAccountService:
    """Manages internal and tenant-scoped machine-to-machine service accounts and API keys."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_service_account(
        self,
        data: ServiceAccountCreateRequest,
        *,
        scope: PrincipalScope,
        tenant_id: UUID | None,
        actor_id: UUID,
    ) -> ServiceAccount:
        valid_perms = await self._validate_scoped_permissions(data.permission_codes, scope=scope)
        sa = ServiceAccount(
            tenant_id=tenant_id if scope == "tenant" else None,
            scope=scope,
            name=data.name.strip(),
            description=data.description.strip() if data.description else None,
            permission_codes=valid_perms,
            status="active",
            created_by=actor_id,
        )
        self.session.add(sa)
        await self.session.flush()
        await self.session.refresh(sa)

        await record_security_event(
            self.session,
            event_type="security.service_account.created",
            severity="info",
            result="success",
            actor_id=actor_id,
            tenant_id=sa.tenant_id,
            details={"service_account_id": str(sa.id), "scope": scope},
        )
        return sa

    async def list_service_accounts(
        self, *, scope: PrincipalScope, tenant_id: UUID | None
    ) -> list[ServiceAccount]:
        stmt = select(ServiceAccount).where(ServiceAccount.scope == scope)
        if scope == "tenant":
            stmt = stmt.where(ServiceAccount.tenant_id == tenant_id)
        else:
            stmt = stmt.where(ServiceAccount.tenant_id.is_(None))
        return list(
            (await self.session.execute(stmt.order_by(desc(ServiceAccount.created_at))))
            .scalars()
            .all()
        )

    async def revoke_service_account(
        self,
        service_account_id: UUID,
        *,
        scope: PrincipalScope,
        tenant_id: UUID | None,
        actor_id: UUID,
    ) -> ServiceAccount:
        sa = await self._get_scoped_service_account(
            service_account_id, scope=scope, tenant_id=tenant_id
        )
        now = datetime.now(UTC)
        sa.status = "revoked"
        sa.revoked_at = now
        await self.session.execute(
            update(APIKey)
            .where(APIKey.service_account_id == sa.id, APIKey.revoked_at.is_(None))
            .values(revoked_at=now, revocation_reason="service_account_revoked")
        )
        await self.session.flush()
        await self.session.refresh(sa)

        await record_security_event(
            self.session,
            event_type="security.service_account.revoked",
            severity="high",
            result="success",
            actor_id=actor_id,
            tenant_id=sa.tenant_id,
            details={"service_account_id": str(sa.id)},
        )
        return sa

    async def create_api_key(
        self,
        service_account_id: UUID,
        data: APIKeyCreateRequest,
        *,
        scope: PrincipalScope,
        tenant_id: UUID | None,
        actor_id: UUID,
    ) -> APIKeyCreatedResponse:
        sa = await self._get_scoped_service_account(
            service_account_id, scope=scope, tenant_id=tenant_id
        )
        if sa.status != "active":
            raise ConflictError(
                "Cannot create API keys for an inactive or revoked service account."
            )

        requested_perms = (
            await self._validate_scoped_permissions(data.permission_codes, scope=scope)
            if data.permission_codes
            else list(sa.permission_codes)
        )
        if not set(requested_perms).issubset(set(sa.permission_codes)):
            raise ForbiddenError(
                "API key permissions must be a subset of its parent service account permissions."
            )

        raw_key, key_prefix, key_hash = generate_api_key(
            environment_tag="int" if scope == "internal" else "tnt"
        )
        expires_at = (
            datetime.now(UTC) + timedelta(days=data.expires_in_days)
            if data.expires_in_days is not None
            else None
        )
        api_key = APIKey(
            service_account_id=sa.id,
            tenant_id=sa.tenant_id,
            name=data.name.strip(),
            key_prefix=key_prefix,
            key_hash=key_hash,
            permission_codes=requested_perms,
            rate_limit_per_minute=data.rate_limit_per_minute,
            expires_at=expires_at,
            created_by=actor_id,
        )
        self.session.add(api_key)
        await self.session.flush()
        await self.session.refresh(api_key)

        await record_security_event(
            self.session,
            event_type="security.api_key.created",
            severity="info",
            result="success",
            actor_id=actor_id,
            tenant_id=sa.tenant_id,
            details={"api_key_id": str(api_key.id), "key_prefix": key_prefix},
        )
        return APIKeyCreatedResponse(
            api_key=APIKeyResponse.model_validate(api_key),
            plaintext_key=raw_key,
        )

    async def list_api_keys(
        self,
        service_account_id: UUID,
        *,
        scope: PrincipalScope,
        tenant_id: UUID | None,
    ) -> list[APIKey]:
        sa = await self._get_scoped_service_account(
            service_account_id, scope=scope, tenant_id=tenant_id
        )
        rows = (
            (
                await self.session.execute(
                    select(APIKey)
                    .where(APIKey.service_account_id == sa.id)
                    .order_by(desc(APIKey.created_at))
                )
            )
            .scalars()
            .all()
        )
        return list(rows)

    async def rotate_api_key(
        self,
        api_key_id: UUID,
        *,
        scope: PrincipalScope,
        tenant_id: UUID | None,
        actor_id: UUID,
        expires_in_days: int | None = 90,
    ) -> APIKeyCreatedResponse:
        old_key = await self._get_scoped_api_key(api_key_id, scope=scope, tenant_id=tenant_id)
        if old_key.revoked_at is not None:
            raise ConflictError("Cannot rotate an already revoked API key.")

        old_key.revoked_at = datetime.now(UTC)
        old_key.revocation_reason = "rotated"
        await self.session.flush()

        new_created = await self.create_api_key(
            old_key.service_account_id,
            APIKeyCreateRequest(
                name=f"{old_key.name} (rotated)",
                permission_codes=list(old_key.permission_codes),
                rate_limit_per_minute=old_key.rate_limit_per_minute,
                expires_in_days=expires_in_days,
            ),
            scope=scope,
            tenant_id=tenant_id,
            actor_id=actor_id,
        )
        await record_security_event(
            self.session,
            event_type="security.api_key.rotated",
            severity="warning",
            result="success",
            actor_id=actor_id,
            tenant_id=old_key.tenant_id,
            details={
                "old_api_key_id": str(old_key.id),
                "new_api_key_id": str(new_created.api_key.id),
            },
        )
        return new_created

    async def revoke_api_key(
        self,
        api_key_id: UUID,
        *,
        scope: PrincipalScope,
        tenant_id: UUID | None,
        actor_id: UUID,
        reason: str = "revoked",
    ) -> APIKey:
        key = await self._get_scoped_api_key(api_key_id, scope=scope, tenant_id=tenant_id)
        if key.revoked_at is None:
            key.revoked_at = datetime.now(UTC)
            key.revocation_reason = reason[:120]
            await self.session.flush()
            await self.session.refresh(key)
            await record_security_event(
                self.session,
                event_type="security.api_key.revoked",
                severity="warning",
                result="success",
                actor_id=actor_id,
                tenant_id=key.tenant_id,
                details={"api_key_id": str(key.id), "reason": reason},
            )
        return key

    async def _get_scoped_service_account(
        self, sa_id: UUID, *, scope: PrincipalScope, tenant_id: UUID | None
    ) -> ServiceAccount:
        sa = await self.session.get(ServiceAccount, sa_id)
        if sa is None or sa.scope != scope:
            raise NotFoundError("Service account not found.")
        if scope == "tenant" and sa.tenant_id != tenant_id:
            raise NotFoundError("Service account not found.")
        return sa

    async def _get_scoped_api_key(
        self, key_id: UUID, *, scope: PrincipalScope, tenant_id: UUID | None
    ) -> APIKey:
        key = await self.session.get(APIKey, key_id)
        if key is None:
            raise NotFoundError("API key not found.")
        if scope == "tenant" and key.tenant_id != tenant_id:
            raise NotFoundError("API key not found.")
        if scope == "internal" and key.tenant_id is not None:
            raise NotFoundError("API key not found.")
        return key

    async def _validate_scoped_permissions(
        self, permission_codes: list[str], *, scope: PrincipalScope
    ) -> list[str]:
        if not permission_codes:
            return []
        unique_codes = sorted(set(permission_codes))
        if scope == "tenant":
            illegal = [c for c in unique_codes if not c.startswith("tenant:")]
            if illegal:
                raise ForbiddenError(
                    "Tenant service accounts cannot be granted internal platform permissions."
                )
        rows = (
            (
                await self.session.execute(
                    select(Permission).where(Permission.code.in_(unique_codes))
                )
            )
            .scalars()
            .all()
        )
        found = {p.code for p in rows}
        missing = sorted(set(unique_codes) - found)
        if missing:
            raise AppError("UNKNOWN_PERMISSIONS", f"Unknown permission(s): {', '.join(missing)}")
        return unique_codes


# ------------------------------------------------------------------
# External Identity Providers (OIDC / SAML 2.0) & Linked Identities
# ------------------------------------------------------------------


class ExternalIdentityService:
    """Manages OIDC/SAML identity provider configurations & takeover-safe account linking."""

    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings

    async def create_provider(
        self,
        data: ExternalIdPCreateRequest,
        *,
        tenant_id: UUID | None,
        actor_id: UUID,
    ) -> ExternalIdentityProvider:
        from app.modules.identity.sso_security import (
            generate_sp_signing_keypair,
            validate_external_url,
            validate_x509_certificate,
        )

        if data.protocol == "oidc":
            validate_external_url(
                data.issuer_url, settings=self.settings, purpose="OIDC issuer_url"
            )
            if not data.client_id:
                raise AppError("INVALID_PROVIDER_CONFIG", "OIDC providers require client_id.")
        else:
            if data.sso_url:
                validate_external_url(data.sso_url, settings=self.settings, purpose="SAML sso_url")
            if data.slo_url:
                validate_external_url(data.slo_url, settings=self.settings, purpose="SAML slo_url")
            if data.metadata_url:
                validate_external_url(
                    data.metadata_url, settings=self.settings, purpose="SAML metadata_url"
                )

        if data.default_role_id is not None:
            role = await self.session.get(Role, data.default_role_id)
            if role is None or role.code == "platform_super_admin":
                raise AppError("INVALID_DEFAULT_ROLE", "Invalid or prohibited default SSO role.")
            if tenant_id is None and role.scope != "internal":
                raise AppError(
                    "INVALID_DEFAULT_ROLE", "Internal provider requires an internal role."
                )
            if tenant_id is not None and (role.scope != "tenant" or role.tenant_id != tenant_id):
                raise AppError(
                    "INVALID_DEFAULT_ROLE", "Default role does not belong to this tenant."
                )

        idp_certs: list[dict[str, object]] = []
        if data.idp_certificate_pem:
            norm_pem, fp, not_after = validate_x509_certificate(data.idp_certificate_pem)
            idp_certs.append(
                {
                    "fingerprint": fp,
                    "pem": norm_pem,
                    "is_primary": True,
                    "not_after": not_after.isoformat(),
                    "added_at": datetime.now(UTC).isoformat(),
                }
            )

        sp_priv_enc: str | None = None
        sp_cert_pem: str | None = None
        if data.protocol == "saml":
            priv_pem, cert_pem, _ = generate_sp_signing_keypair(
                common_name=f"ubp-sp-{data.code.strip().lower()}"
            )
            sp_priv_enc = encrypt_secret(priv_pem, self.settings)
            sp_cert_pem = cert_pem

        provider = ExternalIdentityProvider(
            tenant_id=tenant_id,
            code=data.code.strip().lower(),
            name=data.name.strip(),
            protocol=data.protocol,
            issuer_url=data.issuer_url.strip(),
            client_id=(data.client_id or data.sp_entity_id or data.code).strip(),
            client_secret_encrypted=(
                encrypt_secret(data.client_secret, self.settings) if data.client_secret else None
            ),
            scopes=data.scopes,
            is_active=True,
            auto_link_verified_email=data.auto_link_verified_email,
            provisioning_mode=data.provisioning_mode,
            allowed_domains=[d.strip().lower() for d in data.allowed_domains if d.strip()],
            default_role_id=data.default_role_id,
            sso_enforced=data.sso_enforced,
            allow_idp_initiated=data.allow_idp_initiated,
            require_signed_assertions=data.require_signed_assertions,
            sp_entity_id=data.sp_entity_id.strip() if data.sp_entity_id else None,
            sso_url=data.sso_url.strip() if data.sso_url else None,
            slo_url=data.slo_url.strip() if data.slo_url else None,
            metadata_url=data.metadata_url.strip() if data.metadata_url else None,
            sp_private_key_encrypted=sp_priv_enc,
            sp_certificate_pem=sp_cert_pem,
            idp_certificates=idp_certs,
            attribute_mapping=data.attribute_mapping,
        )
        try:
            async with self.session.begin_nested():
                self.session.add(provider)
                await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError(f"Identity provider '{provider.code}' already exists.") from exc

        await self.session.refresh(provider)
        await record_security_event(
            self.session,
            event_type="identity.idp.created",
            severity="warning",
            result="success",
            actor_id=actor_id,
            tenant_id=tenant_id,
            details={
                "provider_id": str(provider.id),
                "code": provider.code,
                "protocol": provider.protocol,
            },
        )
        return provider

    async def update_provider(
        self,
        provider_id: UUID,
        data: ExternalIdPUpdateRequest,
        *,
        tenant_id: UUID | None,
        actor_id: UUID,
    ) -> ExternalIdentityProvider:
        from app.modules.identity.sso_security import validate_external_url

        provider = await self._require_scoped_provider(provider_id, tenant_id=tenant_id)
        if data.name is not None:
            provider.name = data.name.strip()
        if data.issuer_url is not None:
            if provider.protocol == "oidc":
                validate_external_url(
                    data.issuer_url, settings=self.settings, purpose="OIDC issuer_url"
                )
            provider.issuer_url = data.issuer_url.strip()
        if data.client_id is not None:
            provider.client_id = data.client_id.strip()
        if data.client_secret is not None:
            provider.client_secret_encrypted = encrypt_secret(data.client_secret, self.settings)
        if data.scopes is not None:
            provider.scopes = data.scopes
        if data.auto_link_verified_email is not None:
            provider.auto_link_verified_email = data.auto_link_verified_email
        if data.provisioning_mode is not None:
            provider.provisioning_mode = data.provisioning_mode
        if data.allowed_domains is not None:
            provider.allowed_domains = [
                d.strip().lower() for d in data.allowed_domains if d.strip()
            ]
        if data.default_role_id is not None:
            role = await self.session.get(Role, data.default_role_id)
            if role is None or role.code == "platform_super_admin":
                raise AppError("INVALID_DEFAULT_ROLE", "Invalid or prohibited default SSO role.")
            if tenant_id is None and role.scope != "internal":
                raise AppError(
                    "INVALID_DEFAULT_ROLE", "Internal provider requires an internal role."
                )
            if tenant_id is not None and (role.scope != "tenant" or role.tenant_id != tenant_id):
                raise AppError(
                    "INVALID_DEFAULT_ROLE", "Default role does not belong to this tenant."
                )
            provider.default_role_id = data.default_role_id
        if data.sso_enforced is not None:
            provider.sso_enforced = data.sso_enforced
        if data.allow_idp_initiated is not None:
            provider.allow_idp_initiated = data.allow_idp_initiated
        if data.require_signed_assertions is not None:
            provider.require_signed_assertions = data.require_signed_assertions
        if data.sp_entity_id is not None:
            provider.sp_entity_id = data.sp_entity_id.strip()
        if data.sso_url is not None:
            validate_external_url(data.sso_url, settings=self.settings, purpose="SAML sso_url")
            provider.sso_url = data.sso_url.strip()
        if data.slo_url is not None:
            validate_external_url(data.slo_url, settings=self.settings, purpose="SAML slo_url")
            provider.slo_url = data.slo_url.strip()
        if data.metadata_url is not None:
            validate_external_url(
                data.metadata_url, settings=self.settings, purpose="SAML metadata_url"
            )
            provider.metadata_url = data.metadata_url.strip()
        if data.attribute_mapping is not None:
            provider.attribute_mapping = data.attribute_mapping

        await self.session.flush()
        await self.session.refresh(provider)
        await record_security_event(
            self.session,
            event_type="identity.idp.updated",
            severity="info",
            result="success",
            actor_id=actor_id,
            tenant_id=tenant_id,
            details={"provider_id": str(provider.id)},
        )
        return provider

    async def set_provider_active(
        self,
        provider_id: UUID,
        *,
        active: bool,
        tenant_id: UUID | None,
        actor_id: UUID,
    ) -> ExternalIdentityProvider:
        provider = await self._require_scoped_provider(provider_id, tenant_id=tenant_id)
        provider.is_active = active
        await self.session.flush()
        await self.session.refresh(provider)
        await record_security_event(
            self.session,
            event_type="identity.idp.enabled" if active else "identity.idp.disabled",
            severity="warning",
            result="success",
            actor_id=actor_id,
            tenant_id=tenant_id,
            details={"provider_id": str(provider.id)},
        )
        return provider

    async def _require_scoped_provider(
        self, provider_id: UUID, *, tenant_id: UUID | None
    ) -> ExternalIdentityProvider:
        provider = await self.session.get(ExternalIdentityProvider, provider_id)
        if provider is None or provider.tenant_id != tenant_id:
            raise NotFoundError("Identity provider not found.")
        return provider

    async def list_providers(self, *, tenant_id: UUID | None) -> list[ExternalIdentityProvider]:
        stmt = (
            select(ExternalIdentityProvider).where(ExternalIdentityProvider.tenant_id == tenant_id)
            if tenant_id is not None
            else select(ExternalIdentityProvider).where(
                ExternalIdentityProvider.tenant_id.is_(None)
            )
        )
        return list(
            (await self.session.execute(stmt.order_by(ExternalIdentityProvider.code)))
            .scalars()
            .all()
        )

    async def link_identity(
        self,
        data: ExternalIdentityLinkRequest,
        *,
        user_id: UUID,
        tenant_id: UUID | None,
    ) -> ExternalIdentity:
        """Link an external OIDC/SAML subject to an authenticated user.

        Requires password re-authentication to prevent session-hijack account takeover,
        and enforces unique active subject per provider.
        """
        user = await self.session.get(User, user_id)
        if (
            user is None
            or not user.has_usable_password
            or not verify_password(data.password, user.password_hash)
        ):
            raise UnauthorizedError("Password confirmation is required to link external identity.")

        provider = await self.session.get(ExternalIdentityProvider, data.provider_id)
        if provider is None or not provider.is_active:
            raise NotFoundError("Active external identity provider not found.")
        if provider.tenant_id != tenant_id:
            raise ForbiddenError("Identity provider does not belong to your active scope.")

        link = ExternalIdentity(
            provider_id=provider.id,
            user_id=user.id,
            tenant_id=tenant_id,
            external_subject=data.external_subject.strip(),
            external_email=data.external_email.strip().lower() if data.external_email else None,
        )
        try:
            async with self.session.begin_nested():
                self.session.add(link)
                await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError(
                "This external identity subject is already linked to an account."
            ) from exc

        await self.session.refresh(link)
        await record_security_event(
            self.session,
            event_type="identity.external.linked",
            severity="warning",
            result="success",
            actor_id=user.id,
            target_user_id=user.id,
            tenant_id=tenant_id,
            details={"provider_id": str(provider.id)},
        )
        return link

    async def unlink_identity(
        self, link_id: UUID, *, user_id: UUID, tenant_id: UUID | None
    ) -> ExternalIdentity:
        link = await self.session.get(ExternalIdentity, link_id)
        if link is None or link.user_id != user_id or link.unlinked_at is not None:
            raise NotFoundError("Active external identity link not found.")

        user = await self.session.get(User, user_id)
        active_links = int(
            (
                await self.session.execute(
                    select(func.count(ExternalIdentity.id)).where(
                        ExternalIdentity.user_id == user_id,
                        ExternalIdentity.unlinked_at.is_(None),
                    )
                )
            ).scalar_one()
        )
        if user is not None and not user.has_usable_password and active_links <= 1:
            raise ForbiddenError(
                "Cannot unlink your only sign-in method before setting a password."
            )

        link.unlinked_at = datetime.now(UTC)
        await self.session.flush()
        await self.session.refresh(link)

        await record_security_event(
            self.session,
            event_type="identity.external.unlinked",
            severity="warning",
            result="success",
            actor_id=user_id,
            target_user_id=user_id,
            tenant_id=tenant_id,
            details={"provider_id": str(link.provider_id)},
        )
        return link

    async def list_user_links(self, *, user_id: UUID) -> list[ExternalIdentity]:
        rows = (
            (
                await self.session.execute(
                    select(ExternalIdentity).where(
                        ExternalIdentity.user_id == user_id,
                        ExternalIdentity.unlinked_at.is_(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        return list(rows)


# ------------------------------------------------------------------
# Account & Security Event Administration
# ------------------------------------------------------------------


class AccountAdminService:
    """Administrative user lifecycle, session governance, and security event queries."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_users_paginated(
        self,
        *,
        page: int = 1,
        page_size: int = 25,
        account_type: str | None = None,
        status_filter: str | None = None,
        q: str | None = None,
    ) -> tuple[list[User], int]:
        base = select(User).where(User.deleted_at.is_(None))
        if account_type:
            base = base.where(User.account_type == account_type)
        if status_filter:
            base = base.where(User.status == status_filter)
        if q:
            pattern = f"%{q.strip()}%"
            base = base.where(
                User.email.ilike(pattern)
                | User.full_name.ilike(pattern)
                | User.username.ilike(pattern)
            )
        total = int(
            (
                await self.session.execute(select(func.count()).select_from(base.subquery()))
            ).scalar_one()
        )
        items = list(
            (
                await self.session.execute(
                    base.order_by(desc(User.created_at))
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            )
            .scalars()
            .all()
        )
        return items, total

    async def get_user(self, user_id: UUID) -> User:
        user = await self.session.get(User, user_id)
        if user is None or user.deleted_at is not None:
            raise NotFoundError("User not found.")
        return user

    async def update_user_profile(
        self, user_id: UUID, data: UpdateUserRequest, *, actor_id: UUID
    ) -> User:
        user = await self.get_user(user_id)
        updates = data.model_dump(exclude_unset=True)
        for field, value in updates.items():
            if isinstance(value, str):
                value = value.strip()
                if field == "username":
                    value = value.lower()
            setattr(user, field, value)
        try:
            async with self.session.begin_nested():
                await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("Username is already in use.") from exc
        await self.session.refresh(user)
        await record_audit_event(
            self.session,
            action="identity.user.updated",
            resource_type="user",
            resource_id=str(user.id),
            actor_id=actor_id,
            metadata={"updated_fields": sorted(updates.keys())},
        )
        return user

    async def deactivate_user(
        self, user_id: UUID, *, actor_id: UUID, reason: str | None = None
    ) -> User:
        if user_id == actor_id:
            raise ConflictError("You cannot deactivate your own account.")
        user = await self.get_user(user_id)
        now = datetime.now(UTC)
        user.is_active = False
        user.status = "deactivated"
        user.deactivated_at = now
        await self.session.execute(
            update(UserSession)
            .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
            .values(revoked_at=now, revocation_reason="account_deactivated")
        )
        await self.session.flush()
        await self.session.refresh(user)
        await record_security_event(
            self.session,
            event_type="identity.user.deactivated",
            severity="high",
            result="success",
            actor_id=actor_id,
            target_user_id=user.id,
            details={"reason": reason},
        )
        return user

    async def archive_user(
        self, user_id: UUID, *, actor_id: UUID, reason: str | None = None
    ) -> User:
        if user_id == actor_id:
            raise ConflictError("You cannot archive your own account.")
        user = await self.get_user(user_id)
        now = datetime.now(UTC)
        user.is_active = False
        user.status = "archived"
        user.deleted_at = now
        await self.session.execute(
            update(UserSession)
            .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
            .values(revoked_at=now, revocation_reason="account_archived")
        )
        await self.session.flush()
        await self.session.refresh(user)
        await record_security_event(
            self.session,
            event_type="identity.user.archived",
            severity="high",
            result="success",
            actor_id=actor_id,
            target_user_id=user.id,
            details={"reason": reason},
        )
        return user

    async def list_user_sessions(self, user_id: UUID) -> list[UserSession]:
        await self.get_user(user_id)
        now = datetime.now(UTC)
        rows = (
            (
                await self.session.execute(
                    select(UserSession)
                    .where(
                        UserSession.user_id == user_id,
                        UserSession.revoked_at.is_(None),
                        UserSession.rotated_at.is_(None),
                        UserSession.expires_at > now,
                    )
                    .order_by(desc(UserSession.created_at))
                )
            )
            .scalars()
            .all()
        )
        return list(rows)

    async def admin_revoke_session(
        self, *, user_id: UUID, session_id: UUID, actor_id: UUID
    ) -> None:
        user_session = await self.session.get(UserSession, session_id)
        if user_session is None or user_session.user_id != user_id:
            raise NotFoundError("Session not found.")
        if user_session.revoked_at is None:
            user_session.revoked_at = datetime.now(UTC)
            user_session.revocation_reason = "admin_revoked"
            await self.session.flush()
            await record_security_event(
                self.session,
                event_type="session.admin_revoked",
                severity="warning",
                result="success",
                actor_id=actor_id,
                target_user_id=user_id,
                details={"session_id": str(session_id)},
            )

    async def list_security_events(
        self,
        *,
        tenant_id: UUID | None = None,
        event_type: str | None = None,
        severity: str | None = None,
        target_user_id: UUID | None = None,
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[SecurityEvent], int]:
        base = select(SecurityEvent)
        if tenant_id is not None:
            base = base.where(SecurityEvent.tenant_id == tenant_id)
        if event_type:
            base = base.where(SecurityEvent.event_type == event_type)
        if severity:
            base = base.where(SecurityEvent.severity == severity)
        if target_user_id is not None:
            base = base.where(SecurityEvent.target_user_id == target_user_id)
        total = int(
            (
                await self.session.execute(select(func.count()).select_from(base.subquery()))
            ).scalar_one()
        )
        items = list(
            (
                await self.session.execute(
                    base.order_by(desc(SecurityEvent.created_at))
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            )
            .scalars()
            .all()
        )
        return items, total
