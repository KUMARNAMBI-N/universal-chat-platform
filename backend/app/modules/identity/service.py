from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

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
    create_access_token,
    generate_opaque_token,
    hash_opaque_token,
    hash_password,
    verify_password,
)
from app.core.tenant_context import apply_tenant_rls_context
from app.modules.audit.service import record_audit_event
from app.modules.identity.models import (
    EmailVerificationToken,
    PasswordResetToken,
    Permission,
    Role,
    RolePermission,
    User,
    UserRole,
    UserSession,
)
from app.modules.identity.schemas import (
    AuthTokenResponse,
    AuthUserSummary,
    CreateRoleRequest,
    CreateUserRequest,
    RoleResponse,
    UpdateRoleRequest,
)
from app.modules.tenants.models import Tenant, TenantMembership

MAX_FAILED_LOGIN_ATTEMPTS = 5
LOCKOUT_DURATION_MINUTES = 15
PASSWORD_RESET_TTL_MINUTES = 30
EMAIL_VERIFY_TTL_HOURS = 24


class RBACService:
    """Persistent RBAC service for roles, permissions, and user role assignments."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_user_roles_and_permissions(
        self,
        *,
        user_id: UUID,
        scope: PrincipalScope,
        tenant_id: UUID | None,
    ) -> tuple[list[str], list[str]]:
        stmt = (
            select(Role)
            .join(UserRole, UserRole.role_id == Role.id)
            .options(selectinload(Role.role_permissions).selectinload(RolePermission.permission))
            .where(UserRole.user_id == user_id, Role.scope == scope)
        )
        if scope == "internal":
            stmt = stmt.where(UserRole.tenant_id.is_(None))
        else:
            stmt = stmt.where(UserRole.tenant_id == tenant_id)

        roles = list((await self.session.execute(stmt)).scalars().unique().all())
        role_codes = sorted({r.code for r in roles})
        perm_codes = sorted(
            {rp.permission.code for r in roles for rp in r.role_permissions if rp.permission}
        )
        return role_codes, perm_codes

    async def list_permissions(self) -> list[Permission]:
        result = await self.session.execute(select(Permission).order_by(Permission.code))
        return list(result.scalars().all())

    async def list_roles(
        self,
        *,
        scope: str | None = None,
        tenant_id: UUID | None = None,
    ) -> list[RoleResponse]:
        stmt = select(Role).options(
            selectinload(Role.role_permissions).selectinload(RolePermission.permission)
        )
        if scope:
            stmt = stmt.where(Role.scope == scope)
        if tenant_id is not None:
            stmt = stmt.where(Role.tenant_id == tenant_id)
        elif scope == "internal":
            stmt = stmt.where(Role.tenant_id.is_(None))
        stmt = stmt.order_by(Role.scope, Role.code)
        roles = list((await self.session.execute(stmt)).scalars().unique().all())
        return [self._to_role_response(r) for r in roles]

    async def create_role(self, data: CreateRoleRequest, *, actor_id: UUID) -> RoleResponse:
        if data.scope == "internal" and data.tenant_id is not None:
            raise AppError("INVALID_ROLE_SCOPE", "Internal roles cannot specify a tenant_id.")
        if data.scope == "tenant" and data.tenant_id is None:
            raise AppError("INVALID_ROLE_SCOPE", "Tenant roles must specify a tenant_id.")

        dup_stmt = select(Role).where(Role.code == data.code)
        if data.tenant_id is None:
            dup_stmt = dup_stmt.where(Role.tenant_id.is_(None))
        else:
            dup_stmt = dup_stmt.where(Role.tenant_id == data.tenant_id)
        if (await self.session.execute(dup_stmt)).scalar_one_or_none() is not None:
            raise ConflictError(f"Role '{data.code}' already exists in this scope.")

        perms = await self._resolve_permissions(data.permission_codes)
        role = Role(
            tenant_id=data.tenant_id,
            code=data.code,
            name=data.name,
            description=data.description,
            scope=data.scope,
            is_system=False,
        )
        self.session.add(role)
        await self.session.flush()
        for perm in perms:
            self.session.add(RolePermission(role_id=role.id, permission_id=perm.id))
        await self.session.flush()

        await record_audit_event(
            self.session,
            action="rbac.role.created",
            resource_type="role",
            resource_id=str(role.id),
            actor_id=actor_id,
            tenant_id=role.tenant_id,
            metadata={"code": role.code, "permissions": [p.code for p in perms]},
        )
        return await self.get_role(role.id)

    async def get_role(self, role_id: UUID) -> RoleResponse:
        stmt = (
            select(Role)
            .options(selectinload(Role.role_permissions).selectinload(RolePermission.permission))
            .where(Role.id == role_id)
        )
        role = (await self.session.execute(stmt)).scalar_one_or_none()
        if role is None:
            raise NotFoundError("Role not found.")
        return self._to_role_response(role)

    async def update_role(
        self, role_id: UUID, data: UpdateRoleRequest, *, actor_id: UUID
    ) -> RoleResponse:
        role = await self.session.get(Role, role_id)
        if role is None:
            raise NotFoundError("Role not found.")

        if data.name is not None:
            role.name = data.name
        if data.description is not None:
            role.description = data.description

        if data.permission_codes is not None:
            perms = await self._resolve_permissions(data.permission_codes)
            existing_rps = (
                (
                    await self.session.execute(
                        select(RolePermission).where(RolePermission.role_id == role.id)
                    )
                )
                .scalars()
                .all()
            )
            for rp in existing_rps:
                await self.session.delete(rp)
            await self.session.flush()
            for perm in perms:
                self.session.add(RolePermission(role_id=role.id, permission_id=perm.id))
            await self.session.flush()

        await record_audit_event(
            self.session,
            action="rbac.role.updated",
            resource_type="role",
            resource_id=str(role.id),
            actor_id=actor_id,
            tenant_id=role.tenant_id,
            metadata={"code": role.code},
        )
        return await self.get_role(role.id)

    async def delete_role(self, role_id: UUID, *, actor_id: UUID) -> None:
        role = await self.session.get(Role, role_id)
        if role is None:
            raise NotFoundError("Role not found.")
        if role.is_system:
            raise ForbiddenError("System roles cannot be deleted.")
        await record_audit_event(
            self.session,
            action="rbac.role.deleted",
            resource_type="role",
            resource_id=str(role.id),
            actor_id=actor_id,
            tenant_id=role.tenant_id,
            metadata={"code": role.code},
        )
        await self.session.delete(role)
        await self.session.flush()

    async def list_users(self, *, offset: int = 0, limit: int = 50) -> list[User]:
        stmt = (
            select(User)
            .where(User.deleted_at.is_(None))
            .order_by(User.created_at.desc())
            .offset(offset)
            .limit(limit)
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def create_user(self, data: CreateUserRequest, *, actor_id: UUID) -> User:
        normalized_email = data.email.strip().lower()
        existing = (
            await self.session.execute(select(User).where(User.email == normalized_email))
        ).scalar_one_or_none()
        if existing is not None:
            raise ConflictError("A user with this email already exists.")

        user = User(
            email=normalized_email,
            full_name=data.full_name.strip(),
            password_hash=hash_password(data.password),
            account_type=data.account_type,
            status="active",
            is_active=True,
            email_verified=False,
        )
        self.session.add(user)
        await self.session.flush()

        for role_id in data.role_ids:
            role = await self.session.get(Role, role_id)
            if role is None:
                raise NotFoundError(f"Role {role_id} not found.")
            self.session.add(UserRole(user_id=user.id, role_id=role.id, tenant_id=role.tenant_id))
        await self.session.flush()

        await record_audit_event(
            self.session,
            action="identity.user.created",
            resource_type="user",
            resource_id=str(user.id),
            actor_id=actor_id,
            metadata={"email": user.email, "account_type": user.account_type},
        )
        return user

    async def set_user_status(self, *, user_id: UUID, active: bool, actor_id: UUID) -> User:
        user = await self.session.get(User, user_id)
        if user is None or user.deleted_at is not None:
            raise NotFoundError("User not found.")

        user.is_active = active
        user.status = "active" if active else "suspended"
        if active:
            user.failed_login_attempts = 0
            user.locked_until = None
        else:
            now = datetime.now(UTC)
            await self.session.execute(
                update(UserSession)
                .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
                .values(revoked_at=now, revocation_reason="account_suspended")
            )
        await self.session.flush()

        await record_audit_event(
            self.session,
            action="identity.user.activated" if active else "identity.user.suspended",
            resource_type="user",
            resource_id=str(user.id),
            actor_id=actor_id,
        )
        return user

    async def assign_role(
        self, *, user_id: UUID, role_id: UUID, tenant_id: UUID | None, actor_id: UUID
    ) -> None:
        user = await self.session.get(User, user_id)
        if user is None or user.deleted_at is not None:
            raise NotFoundError("User not found.")
        role = await self.session.get(Role, role_id)
        if role is None:
            raise NotFoundError("Role not found.")
        if role.scope == "internal" and tenant_id is not None:
            raise AppError("INVALID_ASSIGNMENT", "Internal role cannot be assigned to a tenant.")
        if role.scope == "tenant" and role.tenant_id != tenant_id:
            raise AppError("INVALID_ASSIGNMENT", "Role does not belong to the specified tenant.")

        stmt = select(UserRole).where(UserRole.user_id == user_id, UserRole.role_id == role_id)
        if tenant_id is None:
            stmt = stmt.where(UserRole.tenant_id.is_(None))
        else:
            stmt = stmt.where(UserRole.tenant_id == tenant_id)
        if (await self.session.execute(stmt)).scalar_one_or_none() is None:
            self.session.add(UserRole(user_id=user_id, role_id=role_id, tenant_id=tenant_id))
            await self.session.flush()

        await record_audit_event(
            self.session,
            action="rbac.user_role.assigned",
            resource_type="user",
            resource_id=str(user_id),
            actor_id=actor_id,
            tenant_id=tenant_id,
            metadata={"role_id": str(role_id), "role_code": role.code},
        )

    async def remove_role(
        self, *, user_id: UUID, role_id: UUID, tenant_id: UUID | None, actor_id: UUID
    ) -> None:
        stmt = select(UserRole).where(UserRole.user_id == user_id, UserRole.role_id == role_id)
        if tenant_id is None:
            stmt = stmt.where(UserRole.tenant_id.is_(None))
        else:
            stmt = stmt.where(UserRole.tenant_id == tenant_id)
        assignment = (await self.session.execute(stmt)).scalar_one_or_none()
        if assignment is None:
            raise NotFoundError("Role assignment not found.")
        await self.session.delete(assignment)
        await self.session.flush()

        await record_audit_event(
            self.session,
            action="rbac.user_role.removed",
            resource_type="user",
            resource_id=str(user_id),
            actor_id=actor_id,
            tenant_id=tenant_id,
            metadata={"role_id": str(role_id)},
        )

    async def _resolve_permissions(self, codes: list[str]) -> list[Permission]:
        if not codes:
            return []
        unique_codes = sorted(set(codes))
        perms = list(
            (
                await self.session.execute(
                    select(Permission).where(Permission.code.in_(unique_codes))
                )
            )
            .scalars()
            .all()
        )
        found = {p.code for p in perms}
        missing = sorted(set(unique_codes) - found)
        if missing:
            raise AppError("UNKNOWN_PERMISSIONS", f"Unknown permissions: {', '.join(missing)}")
        return perms

    @staticmethod
    def _to_role_response(role: Role) -> RoleResponse:
        return RoleResponse(
            id=role.id,
            tenant_id=role.tenant_id,
            code=role.code,
            name=role.name,
            description=role.description,
            scope=role.scope,
            is_system=role.is_system,
            permissions=sorted(
                {rp.permission.code for rp in role.role_permissions if rp.permission}
            ),
            created_at=role.created_at,
        )


class AuthService:
    """Authentication, refresh token rotation, reuse detection, and account lifecycle."""

    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings
        self.rbac = RBACService(session)

    async def login(
        self,
        *,
        email: str,
        password: str,
        tenant_id: UUID | None = None,
        user_agent: str | None = None,
        ip_address: str | None = None,
    ) -> AuthTokenResponse:
        normalized_email = email.strip().lower()
        user = (
            await self.session.execute(
                select(User).where(User.email == normalized_email, User.deleted_at.is_(None))
            )
        ).scalar_one_or_none()

        if user is None:
            raise UnauthorizedError("Invalid email or password.")

        now = datetime.now(UTC)
        if not user.is_active or user.status in ("suspended", "deactivated"):
            await record_audit_event(
                self.session,
                action="auth.login.blocked_inactive",
                resource_type="user",
                resource_id=str(user.id),
                actor_id=user.id,
                ip_address=ip_address,
            )
            raise ForbiddenError("Account is suspended or deactivated.")

        if user.locked_until is not None and user.locked_until > now:
            raise ForbiddenError("Account is temporarily locked due to failed login attempts.")

        if not verify_password(password, user.password_hash):
            user.failed_login_attempts += 1
            if user.failed_login_attempts >= MAX_FAILED_LOGIN_ATTEMPTS:
                user.locked_until = now + timedelta(minutes=LOCKOUT_DURATION_MINUTES)
            await self.session.flush()
            await record_audit_event(
                self.session,
                action="auth.login.failed",
                resource_type="user",
                resource_id=str(user.id),
                actor_id=user.id,
                ip_address=ip_address,
                metadata={"failed_attempts": user.failed_login_attempts},
            )
            raise UnauthorizedError("Invalid email or password.")

        # Determine scope & verify tenant membership if logging into a tenant
        scope: PrincipalScope = "internal" if user.account_type == "internal" else "tenant"
        resolved_tenant_id: UUID | None = None
        if tenant_id is not None:
            await self._verify_tenant_access(user=user, tenant_id=tenant_id)
            scope = "tenant"
            resolved_tenant_id = tenant_id
        elif scope == "tenant":
            raise ForbiddenError("Tenant identifier is required for tenant user login.")

        user.failed_login_attempts = 0
        user.locked_until = None
        user.last_login_at = now
        await self.session.flush()

        tokens = await self._issue_session_tokens(
            user=user,
            scope=scope,
            tenant_id=resolved_tenant_id,
            token_family_id=uuid4(),
            parent_session_id=None,
            user_agent=user_agent,
            ip_address=ip_address,
        )

        await record_audit_event(
            self.session,
            action="auth.login.succeeded",
            resource_type="user",
            resource_id=str(user.id),
            actor_id=user.id,
            tenant_id=resolved_tenant_id,
            ip_address=ip_address,
        )
        return tokens

    async def refresh(
        self,
        *,
        refresh_token: str,
        user_agent: str | None = None,
        ip_address: str | None = None,
    ) -> AuthTokenResponse:
        token_hash = hash_opaque_token(refresh_token)
        existing = (
            await self.session.execute(
                select(UserSession).where(UserSession.refresh_token_hash == token_hash)
            )
        ).scalar_one_or_none()

        if existing is None:
            raise UnauthorizedError("Invalid refresh token.")

        now = datetime.now(UTC)

        # Reuse detection: token was already rotated or revoked -> revoke entire family!
        if existing.rotated_at is not None or existing.revoked_at is not None:
            await self.session.execute(
                update(UserSession)
                .where(
                    UserSession.token_family_id == existing.token_family_id,
                    UserSession.revoked_at.is_(None),
                )
                .values(revoked_at=now, revocation_reason="token_reuse_detected")
            )
            await self.session.flush()
            await record_audit_event(
                self.session,
                action="auth.refresh_token.reuse_detected",
                resource_type="user_session",
                resource_id=str(existing.id),
                actor_id=existing.user_id,
                tenant_id=existing.tenant_id,
                ip_address=ip_address,
                metadata={"token_family_id": str(existing.token_family_id)},
            )
            raise UnauthorizedError("Refresh token reuse detected. Session family revoked.")

        if existing.expires_at <= now:
            existing.revoked_at = now
            existing.revocation_reason = "expired"
            await self.session.flush()
            raise UnauthorizedError("Refresh token has expired.")

        user = await self.session.get(User, existing.user_id)
        if (
            user is None
            or user.deleted_at is not None
            or not user.is_active
            or user.status != "active"
        ):
            existing.revoked_at = now
            existing.revocation_reason = "user_inactive"
            await self.session.flush()
            raise ForbiddenError("Account is inactive or suspended.")

        if existing.tenant_id is not None:
            await self._verify_tenant_access(user=user, tenant_id=existing.tenant_id)

        existing.rotated_at = now
        await self.session.flush()

        scope: PrincipalScope = "tenant" if existing.tenant_id is not None else "internal"
        return await self._issue_session_tokens(
            user=user,
            scope=scope,
            tenant_id=existing.tenant_id,
            token_family_id=existing.token_family_id,
            parent_session_id=existing.id,
            user_agent=user_agent or existing.user_agent,
            ip_address=ip_address or existing.ip_address,
        )

    async def logout(
        self,
        *,
        user_id: UUID,
        refresh_token: str | None = None,
        session_id: UUID | None = None,
        revoke_all: bool = False,
        ip_address: str | None = None,
    ) -> None:
        now = datetime.now(UTC)
        if revoke_all:
            await self.session.execute(
                update(UserSession)
                .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
                .values(revoked_at=now, revocation_reason="logout_all")
            )
        elif refresh_token:
            token_hash = hash_opaque_token(refresh_token)
            await self.session.execute(
                update(UserSession)
                .where(
                    UserSession.user_id == user_id,
                    UserSession.refresh_token_hash == token_hash,
                    UserSession.revoked_at.is_(None),
                )
                .values(revoked_at=now, revocation_reason="logout")
            )
        elif session_id is not None:
            await self.session.execute(
                update(UserSession)
                .where(
                    UserSession.user_id == user_id,
                    UserSession.id == session_id,
                    UserSession.revoked_at.is_(None),
                )
                .values(revoked_at=now, revocation_reason="logout")
            )
        await self.session.flush()
        await record_audit_event(
            self.session,
            action="auth.logout",
            resource_type="user",
            resource_id=str(user_id),
            actor_id=user_id,
            ip_address=ip_address,
            metadata={"revoke_all": revoke_all},
        )

    async def forgot_password(self, *, email: str, ip_address: str | None = None) -> str | None:
        normalized_email = email.strip().lower()
        user = (
            await self.session.execute(
                select(User).where(User.email == normalized_email, User.deleted_at.is_(None))
            )
        ).scalar_one_or_none()
        if user is None or not user.is_active:
            return None

        raw_token = generate_opaque_token(32)
        reset_entry = PasswordResetToken(
            user_id=user.id,
            token_hash=hash_opaque_token(raw_token),
            expires_at=datetime.now(UTC) + timedelta(minutes=PASSWORD_RESET_TTL_MINUTES),
        )
        self.session.add(reset_entry)
        await self.session.flush()

        await record_audit_event(
            self.session,
            action="auth.password_reset.requested",
            resource_type="user",
            resource_id=str(user.id),
            actor_id=user.id,
            ip_address=ip_address,
        )
        return raw_token

    async def reset_password(
        self, *, token: str, new_password: str, ip_address: str | None = None
    ) -> None:
        now = datetime.now(UTC)
        token_hash = hash_opaque_token(token)
        reset_entry = (
            await self.session.execute(
                select(PasswordResetToken).where(PasswordResetToken.token_hash == token_hash)
            )
        ).scalar_one_or_none()
        if reset_entry is None or reset_entry.used_at is not None or reset_entry.expires_at <= now:
            raise AppError("INVALID_RESET_TOKEN", "Password reset token is invalid or expired.")

        user = await self.session.get(User, reset_entry.user_id)
        if user is None or user.deleted_at is not None:
            raise NotFoundError("User not found.")

        user.password_hash = hash_password(new_password)
        user.password_changed_at = now
        user.failed_login_attempts = 0
        user.locked_until = None
        reset_entry.used_at = now

        # Revoke all active sessions after password reset
        await self.session.execute(
            update(UserSession)
            .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
            .values(revoked_at=now, revocation_reason="password_reset")
        )
        await self.session.flush()

        await record_audit_event(
            self.session,
            action="auth.password_reset.completed",
            resource_type="user",
            resource_id=str(user.id),
            actor_id=user.id,
            ip_address=ip_address,
        )

    async def create_email_verification_token(self, user: User) -> str:
        raw_token = generate_opaque_token(32)
        self.session.add(
            EmailVerificationToken(
                user_id=user.id,
                email=user.email,
                token_hash=hash_opaque_token(raw_token),
                expires_at=datetime.now(UTC) + timedelta(hours=EMAIL_VERIFY_TTL_HOURS),
            )
        )
        await self.session.flush()
        return raw_token

    async def verify_email(self, *, token: str) -> User:
        now = datetime.now(UTC)
        entry = (
            await self.session.execute(
                select(EmailVerificationToken).where(
                    EmailVerificationToken.token_hash == hash_opaque_token(token)
                )
            )
        ).scalar_one_or_none()
        if entry is None or entry.verified_at is not None or entry.expires_at <= now:
            raise AppError(
                "INVALID_VERIFICATION_TOKEN", "Verification token is invalid or expired."
            )

        user = await self.session.get(User, entry.user_id)
        if user is None:
            raise NotFoundError("User not found.")
        user.email_verified = True
        user.email_verified_at = now
        entry.verified_at = now
        await self.session.flush()
        return user

    async def list_active_sessions(self, *, user_id: UUID) -> list[UserSession]:
        now = datetime.now(UTC)
        stmt = (
            select(UserSession)
            .where(
                UserSession.user_id == user_id,
                UserSession.revoked_at.is_(None),
                UserSession.rotated_at.is_(None),
                UserSession.expires_at > now,
            )
            .order_by(UserSession.created_at.desc())
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def _verify_tenant_access(self, *, user: User, tenant_id: UUID) -> None:
        tenant = await self.session.get(Tenant, tenant_id)
        if tenant is None or tenant.deleted_at is not None or tenant.status != "active":
            raise ForbiddenError("Tenant is unavailable or suspended.")

        await apply_tenant_rls_context(self.session, tenant_id=tenant_id, scope="tenant")
        membership = (
            await self.session.execute(
                select(TenantMembership).where(
                    TenantMembership.tenant_id == tenant_id,
                    TenantMembership.user_id == user.id,
                    TenantMembership.status == "active",
                )
            )
        ).scalar_one_or_none()
        if membership is None:
            raise ForbiddenError("User does not have active membership in this tenant.")

    async def _issue_session_tokens(
        self,
        *,
        user: User,
        scope: PrincipalScope,
        tenant_id: UUID | None,
        token_family_id: UUID,
        parent_session_id: UUID | None,
        user_agent: str | None,
        ip_address: str | None,
    ) -> AuthTokenResponse:
        roles, permissions = await self.rbac.get_user_roles_and_permissions(
            user_id=user.id, scope=scope, tenant_id=tenant_id
        )
        raw_refresh = generate_opaque_token(48)
        now = datetime.now(UTC)
        session_row = UserSession(
            user_id=user.id,
            tenant_id=tenant_id,
            token_family_id=token_family_id,
            parent_session_id=parent_session_id,
            refresh_token_hash=hash_opaque_token(raw_refresh),
            user_agent=user_agent[:255] if user_agent else None,
            ip_address=ip_address,
            expires_at=now + timedelta(days=self.settings.jwt_refresh_token_expire_days),
        )
        self.session.add(session_row)
        await self.session.flush()

        access_token = create_access_token(
            subject=user.id,
            scope=scope,
            tenant_id=tenant_id,
            roles=roles,
            session_id=session_row.id,
            settings=self.settings,
        )
        return AuthTokenResponse(
            access_token=access_token,
            refresh_token=raw_refresh,
            expires_in=self.settings.jwt_access_token_expire_minutes * 60,
            user=AuthUserSummary(
                id=user.id,
                email=user.email,
                full_name=user.full_name,
                account_type=user.account_type,
                scope=scope,
                tenant_id=tenant_id,
                roles=roles,
                permissions=permissions,
            ),
        )
