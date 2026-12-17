"""Unified Enterprise SSO engine: domain discovery, JIT provisioning, role mapping & safety."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
)
from app.core.security import (
    PrincipalScope,
    create_mfa_challenge_token,
    generate_opaque_token,
    hash_password,
)
from app.core.tenant_context import apply_tenant_rls_context
from app.modules.audit.service import record_audit_event
from app.modules.identity.iam_service import SecurityPolicyService
from app.modules.identity.models import (
    ExternalIdentity,
    ExternalIdentityProvider,
    Role,
    SSODomainMapping,
    SSORoleMapping,
    User,
    UserRole,
)
from app.modules.identity.schemas import AuthTokenResponse
from app.modules.identity.security_events import record_security_event
from app.modules.identity.service import PRIVILEGED_ROLE_CODES, AuthService, RBACService
from app.modules.tenants.models import Tenant, TenantMembership


class UnifiedSSOService:
    """Shared authentication, provisioning & role-mapping layer for OIDC & SAML."""

    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings
        self.auth = AuthService(session, settings)
        self.rbac = RBACService(session)

    async def discover_provider_by_email(
        self, email: str
    ) -> tuple[ExternalIdentityProvider | None, SSODomainMapping | None]:
        """Resolve verified active SSO provider from an email address domain."""
        _, _, domain = email.strip().lower().partition("@")
        if not domain:
            return None, None
        mapping = (
            await self.session.execute(
                select(SSODomainMapping).where(
                    SSODomainMapping.domain == domain,
                    SSODomainMapping.is_active.is_(True),
                    SSODomainMapping.is_verified.is_(True),
                )
            )
        ).scalar_one_or_none()
        if mapping is None:
            return None, None
        provider = await self.session.get(ExternalIdentityProvider, mapping.provider_id)
        if provider is None or not provider.is_active:
            return None, None
        return provider, mapping

    async def add_domain_mapping(
        self,
        *,
        provider_id: UUID,
        domain: str,
        tenant_id: UUID | None,
        actor_id: UUID,
        is_verified: bool = True,
    ) -> SSODomainMapping:
        provider = await self._require_provider(provider_id, tenant_id=tenant_id)
        clean_domain = domain.strip().lower()
        mapping = SSODomainMapping(
            provider_id=provider.id,
            tenant_id=provider.tenant_id,
            domain=clean_domain,
            is_verified=is_verified,
            is_active=True,
        )
        try:
            async with self.session.begin_nested():
                self.session.add(mapping)
                await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError(
                f"Domain '{clean_domain}' is already mapped to an SSO provider."
            ) from exc
        await self.session.refresh(mapping)
        await record_security_event(
            self.session,
            event_type="sso.domain.mapped",
            severity="warning",
            result="success",
            actor_id=actor_id,
            tenant_id=provider.tenant_id,
            details={"provider_id": str(provider.id), "domain": clean_domain},
        )
        return mapping

    async def list_domain_mappings(
        self, *, provider_id: UUID, tenant_id: UUID | None
    ) -> list[SSODomainMapping]:
        provider = await self._require_provider(provider_id, tenant_id=tenant_id)
        rows = (
            (
                await self.session.execute(
                    select(SSODomainMapping)
                    .where(SSODomainMapping.provider_id == provider.id)
                    .order_by(SSODomainMapping.domain)
                )
            )
            .scalars()
            .all()
        )
        return list(rows)

    async def add_role_mapping(
        self,
        *,
        provider_id: UUID,
        external_attribute_name: str,
        external_attribute_value: str,
        role_id: UUID,
        tenant_id: UUID | None,
        actor_id: UUID,
    ) -> SSORoleMapping:
        provider = await self._require_provider(provider_id, tenant_id=tenant_id)
        role = await self.session.get(Role, role_id)
        if role is None:
            raise NotFoundError("Target role not found.")
        if provider.tenant_id is not None:
            if role.scope != "tenant" or role.tenant_id != provider.tenant_id:
                raise ForbiddenError(
                    "Tenant SSO role mappings may only target roles owned by the same tenant."
                )
        elif role.code == "platform_super_admin":
            raise ForbiddenError("External SSO claims cannot auto-map to 'platform_super_admin'.")

        mapping = SSORoleMapping(
            provider_id=provider.id,
            tenant_id=provider.tenant_id,
            external_attribute_name=external_attribute_name.strip(),
            external_attribute_value=external_attribute_value.strip(),
            role_id=role.id,
        )
        try:
            async with self.session.begin_nested():
                self.session.add(mapping)
                await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError(
                "An SSO mapping for this external attribute value already exists."
            ) from exc
        await self.session.refresh(mapping)
        await record_security_event(
            self.session,
            event_type="sso.role_mapping.created",
            severity="warning",
            result="success",
            actor_id=actor_id,
            tenant_id=provider.tenant_id,
            details={"provider_id": str(provider.id), "role_id": str(role.id)},
        )
        return mapping

    async def list_role_mappings(
        self, *, provider_id: UUID, tenant_id: UUID | None
    ) -> list[SSORoleMapping]:
        provider = await self._require_provider(provider_id, tenant_id=tenant_id)
        rows = (
            (
                await self.session.execute(
                    select(SSORoleMapping).where(SSORoleMapping.provider_id == provider.id)
                )
            )
            .scalars()
            .all()
        )
        return list(rows)

    async def complete_sso_authentication(
        self,
        *,
        provider: ExternalIdentityProvider,
        external_subject: str,
        email: str | None,
        email_verified: bool,
        full_name: str | None,
        attributes: dict[str, list[str]],
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> AuthTokenResponse:
        """Complete OIDC or SAML SSO login after cryptographic validation has succeeded."""
        if not provider.is_active:
            raise ForbiddenError("Identity provider is disabled.")

        scope: PrincipalScope = "tenant" if provider.tenant_id is not None else "internal"
        if provider.tenant_id is not None:
            tenant = await self.session.get(Tenant, provider.tenant_id)
            if tenant is None or tenant.deleted_at is not None or tenant.status != "active":
                raise ForbiddenError("Tenant is suspended or unavailable.")
            await apply_tenant_rls_context(
                self.session, tenant_id=provider.tenant_id, scope="tenant"
            )

        normalized_email = email.strip().lower() if email else None
        if provider.allowed_domains:
            if not normalized_email or "@" not in normalized_email:
                raise ForbiddenError("Provider requires a verified email within allowed domains.")
            _, _, domain = normalized_email.partition("@")
            allowed = {d.strip().lower() for d in provider.allowed_domains}
            if domain not in allowed:
                raise ForbiddenError("Email domain is not permitted for this SSO provider.")

        # 1. Existing external link lookup
        link = (
            await self.session.execute(
                select(ExternalIdentity).where(
                    ExternalIdentity.provider_id == provider.id,
                    ExternalIdentity.external_subject == external_subject,
                    ExternalIdentity.unlinked_at.is_(None),
                )
            )
        ).scalar_one_or_none()

        user: User | None = None
        if link is not None:
            user = await self.session.get(User, link.user_id)
            if user is None:
                raise ForbiddenError("Linked user record no longer exists.")
            # Protect against scope mismatch across tenant vs internal planes
            if scope == "internal" and user.account_type != "internal":
                raise ForbiddenError("External identity is not authorized for internal ERP login.")
        else:
            # 2. Match existing user via verified email OR JIT provision
            if normalized_email is not None:
                existing_user = (
                    await self.session.execute(
                        select(User).where(
                            User.email == normalized_email, User.deleted_at.is_(None)
                        )
                    )
                ).scalar_one_or_none()
            else:
                existing_user = None

            if existing_user is not None:
                if not provider.auto_link_verified_email or not email_verified:
                    raise ForbiddenError(
                        "Automatic linking requires a verified email and auto-link policy enabled."
                    )
                if scope == "internal" and existing_user.account_type != "internal":
                    raise ForbiddenError(
                        "Tenant user cannot auto-link to an internal SSO provider."
                    )
                user = existing_user
                self.session.add(
                    ExternalIdentity(
                        provider_id=provider.id,
                        user_id=user.id,
                        tenant_id=provider.tenant_id,
                        external_subject=external_subject,
                        external_email=normalized_email,
                    )
                )
                await self.session.flush()
            elif provider.provisioning_mode == "jit_create":
                if normalized_email is None:
                    raise ForbiddenError("JIT provisioning requires an email address from IdP.")
                display_name = (full_name or normalized_email.split("@")[0]).strip()[:160]
                user = User(
                    email=normalized_email,
                    full_name=display_name,
                    password_hash=hash_password(generate_opaque_token(32)),
                    has_usable_password=False,
                    account_type=scope,
                    status="active",
                    is_active=True,
                    email_verified=email_verified,
                    email_verified_at=datetime.now(UTC) if email_verified else None,
                )
                self.session.add(user)
                await self.session.flush()

                self.session.add(
                    ExternalIdentity(
                        provider_id=provider.id,
                        user_id=user.id,
                        tenant_id=provider.tenant_id,
                        external_subject=external_subject,
                        external_email=normalized_email,
                    )
                )
                if provider.tenant_id is not None:
                    self.session.add(
                        TenantMembership(
                            tenant_id=provider.tenant_id,
                            user_id=user.id,
                            status="active",
                        )
                    )
                    # Assign explicit default_role_id or fallback tenant_member
                    default_role: Role | None = None
                    if provider.default_role_id is not None:
                        cand = await self.session.get(Role, provider.default_role_id)
                        if (
                            cand is not None
                            and cand.scope == "tenant"
                            and cand.tenant_id == provider.tenant_id
                        ):
                            default_role = cand
                    if default_role is None:
                        default_role = (
                            await self.session.execute(
                                select(Role).where(
                                    Role.tenant_id == provider.tenant_id,
                                    Role.code == "tenant_member",
                                )
                            )
                        ).scalar_one_or_none()
                    if default_role is not None:
                        self.session.add(
                            UserRole(
                                user_id=user.id,
                                role_id=default_role.id,
                                tenant_id=provider.tenant_id,
                            )
                        )
                await self.session.flush()
            else:
                await record_security_event(
                    self.session,
                    event_type="auth.sso.unprovisioned_user",
                    severity="warning",
                    result="blocked",
                    tenant_id=provider.tenant_id,
                    ip_address=ip_address,
                    details={"provider_id": str(provider.id), "protocol": provider.protocol},
                )
                raise ForbiddenError(
                    "User account does not exist and JIT provisioning is disabled."
                )

        if user.deleted_at is not None or not user.is_active or user.status != "active":
            raise ForbiddenError("Account is suspended, deactivated, or archived.")

        if provider.tenant_id is not None:
            await self.auth._verify_tenant_access(user=user, tenant_id=provider.tenant_id)

        # 3. Apply explicit admin-configured SSO Role Mappings (never trust raw claim strings!)
        await self._apply_explicit_role_mappings(
            provider=provider, user=user, attributes=attributes
        )

        # 4. Evaluate MFA policy
        now = datetime.now(UTC)
        policy = await SecurityPolicyService(self.session).get_effective_policy(
            tenant_id=provider.tenant_id
        )
        if policy.mfa_required_for_privileged_roles and not user.mfa_enabled:
            roles, _ = await self.rbac.get_user_roles_and_permissions(
                user_id=user.id, scope=scope, tenant_id=provider.tenant_id
            )
            if set(roles) & PRIVILEGED_ROLE_CODES:
                raise ForbiddenError(
                    "Multi-factor authentication enrollment is required for privileged accounts."
                )
        if user.mfa_enabled:
            challenge_token = create_mfa_challenge_token(
                subject=user.id,
                scope=scope,
                tenant_id=provider.tenant_id,
                settings=self.settings,
            )
            return AuthTokenResponse(mfa_required=True, mfa_challenge_token=challenge_token)

        user.last_login_at = now
        await self.session.flush()

        tokens = await self.auth._issue_session_tokens(
            user=user,
            scope=scope,
            tenant_id=provider.tenant_id,
            token_family_id=uuid4(),
            parent_session_id=None,
            user_agent=user_agent,
            ip_address=ip_address,
            max_concurrent_sessions=policy.max_concurrent_sessions,
        )

        await record_security_event(
            self.session,
            event_type=f"auth.sso.{provider.protocol}.succeeded",
            severity="info",
            result="success",
            actor_id=user.id,
            target_user_id=user.id,
            tenant_id=provider.tenant_id,
            ip_address=ip_address,
            user_agent=user_agent,
            details={"provider_id": str(provider.id), "protocol": provider.protocol},
        )
        await record_audit_event(
            self.session,
            action=f"auth.sso.{provider.protocol}.succeeded",
            resource_type="user",
            resource_id=str(user.id),
            actor_id=user.id,
            tenant_id=provider.tenant_id,
            ip_address=ip_address,
            metadata={"provider_id": str(provider.id)},
        )
        return tokens

    async def _apply_explicit_role_mappings(
        self,
        *,
        provider: ExternalIdentityProvider,
        user: User,
        attributes: dict[str, list[str]],
    ) -> None:
        mappings = (
            (
                await self.session.execute(
                    select(SSORoleMapping).where(SSORoleMapping.provider_id == provider.id)
                )
            )
            .scalars()
            .all()
        )
        if not mappings:
            return

        for mapping in mappings:
            values = attributes.get(mapping.external_attribute_name, [])
            if mapping.external_attribute_value not in values:
                continue
            role = await self.session.get(Role, mapping.role_id)
            if role is None:
                continue
            # Double defense: never assign platform_super_admin or internal roles to tenant users
            if role.code == "platform_super_admin":
                continue
            if role.scope == "internal" and user.account_type != "internal":
                continue
            if provider.tenant_id is not None and (
                role.scope != "tenant" or role.tenant_id != provider.tenant_id
            ):
                continue

            stmt = select(UserRole).where(UserRole.user_id == user.id, UserRole.role_id == role.id)
            if provider.tenant_id is None:
                stmt = stmt.where(UserRole.tenant_id.is_(None))
            else:
                stmt = stmt.where(UserRole.tenant_id == provider.tenant_id)
            if (await self.session.execute(stmt)).scalar_one_or_none() is None:
                self.session.add(
                    UserRole(user_id=user.id, role_id=role.id, tenant_id=provider.tenant_id)
                )
        await self.session.flush()

    async def _require_provider(
        self, provider_id: UUID, *, tenant_id: UUID | None
    ) -> ExternalIdentityProvider:
        provider = await self.session.get(ExternalIdentityProvider, provider_id)
        if provider is None or provider.tenant_id != tenant_id:
            raise NotFoundError("Identity provider not found.")
        return provider


def extract_mapped_attributes(
    claims: dict[str, Any], attribute_mapping: dict[str, str] | None = None
) -> tuple[str | None, bool, str | None, dict[str, list[str]]]:
    """Normalize OIDC/SAML claims & multi-valued attributes into (email, verified, name, attrs)."""
    mapping = attribute_mapping or {}
    email_key = mapping.get("email", "email")
    name_key = mapping.get("full_name", "name")
    email_val = claims.get(email_key)
    email = (
        str(email_val[0] if isinstance(email_val, list) and email_val else email_val)
        if email_val
        else None
    )

    verified_raw = claims.get("email_verified")
    email_verified = bool(verified_raw) if verified_raw is not None else False

    name_val = claims.get(name_key)
    full_name = (
        str(name_val[0] if isinstance(name_val, list) and name_val else name_val)
        if name_val
        else None
    )

    normalized_attrs: dict[str, list[str]] = {}
    for k, v in claims.items():
        if isinstance(v, list):
            normalized_attrs[str(k)] = [str(item) for item in v]
        elif v is not None:
            normalized_attrs[str(k)] = [str(v)]
    return email, email_verified, full_name, normalized_attrs
