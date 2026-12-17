"""Module 2: Identity, Authentication & Access Management complete schema and RLS.

Revision ID: 20260106_0009
Revises: 20260105_0008
Create Date: 2026-01-06 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260106_0009"
down_revision: str | None = "20260105_0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_DUAL_PLANE_RLS_TABLES: tuple[str, ...] = (
    "core.external_identity_providers",
    "core.service_accounts",
    "core.api_keys",
    "core.security_events",
    "core.security_policies",
)


def upgrade() -> None:
    # 1. Extend core.users (username, phone, avatar_url, suspended_at, deactivated_at)
    op.add_column("users", sa.Column("username", sa.String(80), nullable=True), schema="core")
    op.add_column("users", sa.Column("phone", sa.String(40), nullable=True), schema="core")
    op.add_column("users", sa.Column("avatar_url", sa.String(255), nullable=True), schema="core")
    op.add_column(
        "users", sa.Column("suspended_at", sa.DateTime(timezone=True), nullable=True), schema="core"
    )
    op.add_column(
        "users",
        sa.Column("deactivated_at", sa.DateTime(timezone=True), nullable=True),
        schema="core",
    )
    op.create_index(
        "uq_users_username",
        "users",
        ["username"],
        unique=True,
        schema="core",
        postgresql_where=sa.text("username IS NOT NULL"),
    )

    # 2. Extend core.user_sessions (device_name, last_seen_at)
    op.add_column(
        "user_sessions", sa.Column("device_name", sa.String(120), nullable=True), schema="core"
    )
    op.add_column(
        "user_sessions",
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        schema="core",
    )

    # 3. core.password_history
    op.create_table(
        "password_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        schema="core",
    )
    op.create_index(
        "ix_core_password_history_user_id", "password_history", ["user_id"], schema="core"
    )
    op.create_index(
        "ix_core_password_history_created_at", "password_history", ["created_at"], schema="core"
    )

    # 4. core.user_mfa_methods
    op.create_table(
        "user_mfa_methods",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("method_type", sa.String(24), nullable=False, server_default="totp"),
        sa.Column("label", sa.String(120), nullable=False, server_default="Authenticator App"),
        sa.Column("secret_encrypted", sa.Text(), nullable=False),
        sa.Column("is_verified", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("last_used_step", sa.BigInteger(), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("disabled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        schema="core",
    )
    op.create_index(
        "ix_core_user_mfa_methods_user_id", "user_mfa_methods", ["user_id"], schema="core"
    )
    op.create_index(
        "ix_core_user_mfa_methods_is_active", "user_mfa_methods", ["is_active"], schema="core"
    )

    # 5. core.user_mfa_recovery_codes
    op.create_table(
        "user_mfa_recovery_codes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("code_hash", sa.String(128), nullable=False, unique=True),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        schema="core",
    )
    op.create_index(
        "ix_core_user_mfa_recovery_codes_user_id",
        "user_mfa_recovery_codes",
        ["user_id"],
        schema="core",
    )

    # 6. core.passwordless_login_tokens
    op.create_table(
        "passwordless_login_tokens",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.tenants.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("token_hash", sa.String(128), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ip_address", sa.String(64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        schema="core",
    )
    op.create_index(
        "ix_core_passwordless_login_tokens_user_id",
        "passwordless_login_tokens",
        ["user_id"],
        schema="core",
    )
    op.create_index(
        "ix_core_passwordless_login_tokens_tenant_id",
        "passwordless_login_tokens",
        ["tenant_id"],
        schema="core",
    )

    # 7. core.external_identity_providers & core.external_identities
    op.create_table(
        "external_identity_providers",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.tenants.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("protocol", sa.String(24), nullable=False, server_default="oidc"),
        sa.Column("issuer_url", sa.String(255), nullable=False),
        sa.Column("client_id", sa.String(255), nullable=False),
        sa.Column("client_secret_encrypted", sa.Text(), nullable=True),
        sa.Column("scopes", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "auto_link_verified_email",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("metadata", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("tenant_id", "code", name="uq_ext_idp_tenant_code"),
        schema="core",
    )
    op.create_index(
        "ix_core_external_identity_providers_tenant_id",
        "external_identity_providers",
        ["tenant_id"],
        schema="core",
    )
    op.create_index(
        "ix_core_external_identity_providers_is_active",
        "external_identity_providers",
        ["is_active"],
        schema="core",
    )
    op.create_index(
        "uq_ext_idp_internal_code",
        "external_identity_providers",
        ["code"],
        unique=True,
        schema="core",
        postgresql_where=sa.text("tenant_id IS NULL"),
    )

    op.create_table(
        "external_identities",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "provider_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.external_identity_providers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.tenants.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("external_subject", sa.String(255), nullable=False),
        sa.Column("external_email", sa.String(255), nullable=True),
        sa.Column(
            "linked_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("unlinked_at", sa.DateTime(timezone=True), nullable=True),
        schema="core",
    )
    op.create_index(
        "ix_core_external_identities_provider_id",
        "external_identities",
        ["provider_id"],
        schema="core",
    )
    op.create_index(
        "ix_core_external_identities_user_id", "external_identities", ["user_id"], schema="core"
    )
    op.create_index(
        "ix_core_external_identities_tenant_id", "external_identities", ["tenant_id"], schema="core"
    )
    op.create_index(
        "uq_ext_identities_active_subject",
        "external_identities",
        ["provider_id", "external_subject"],
        unique=True,
        schema="core",
        postgresql_where=sa.text("unlinked_at IS NULL"),
    )

    # 8. core.service_accounts & core.api_keys
    op.create_table(
        "service_accounts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.tenants.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("scope", sa.String(16), nullable=False, server_default="internal"),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("description", sa.String(255), nullable=True),
        sa.Column("permission_codes", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("status", sa.String(24), nullable=False, server_default="active"),
        sa.Column(
            "created_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "(scope = 'internal' AND tenant_id IS NULL) OR (scope = 'tenant' AND tenant_id IS NOT NULL)",
            name="ck_service_accounts_valid_scope_tenant",
        ),
        schema="core",
    )
    op.create_index(
        "ix_core_service_accounts_tenant_id", "service_accounts", ["tenant_id"], schema="core"
    )
    op.create_index("ix_core_service_accounts_scope", "service_accounts", ["scope"], schema="core")
    op.create_index(
        "ix_core_service_accounts_status", "service_accounts", ["status"], schema="core"
    )

    op.create_table(
        "api_keys",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "service_account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.service_accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.tenants.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("key_prefix", sa.String(24), nullable=False),
        sa.Column("key_hash", sa.String(128), nullable=False, unique=True),
        sa.Column("permission_codes", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("rate_limit_per_minute", sa.Integer(), nullable=False, server_default="120"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revocation_reason", sa.String(120), nullable=True),
        sa.Column(
            "created_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        schema="core",
    )
    op.create_index(
        "ix_core_api_keys_service_account_id", "api_keys", ["service_account_id"], schema="core"
    )
    op.create_index("ix_core_api_keys_tenant_id", "api_keys", ["tenant_id"], schema="core")
    op.create_index("ix_core_api_keys_key_prefix", "api_keys", ["key_prefix"], schema="core")

    # 9. core.security_events
    op.create_table(
        "security_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.tenants.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "actor_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "target_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("event_type", sa.String(80), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False, server_default="info"),
        sa.Column("result", sa.String(24), nullable=False, server_default="success"),
        sa.Column("correlation_id", sa.String(64), nullable=True),
        sa.Column("ip_address", sa.String(64), nullable=True),
        sa.Column("user_agent", sa.String(255), nullable=True),
        sa.Column("details", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        schema="core",
    )
    op.create_index(
        "ix_core_security_events_tenant_id", "security_events", ["tenant_id"], schema="core"
    )
    op.create_index(
        "ix_core_security_events_actor_id", "security_events", ["actor_id"], schema="core"
    )
    op.create_index(
        "ix_core_security_events_target_user_id",
        "security_events",
        ["target_user_id"],
        schema="core",
    )
    op.create_index(
        "ix_core_security_events_event_type", "security_events", ["event_type"], schema="core"
    )
    op.create_index(
        "ix_core_security_events_severity", "security_events", ["severity"], schema="core"
    )
    op.create_index(
        "ix_core_security_events_correlation_id",
        "security_events",
        ["correlation_id"],
        schema="core",
    )
    op.create_index(
        "ix_core_security_events_created_at", "security_events", ["created_at"], schema="core"
    )

    # 10. core.security_policies
    op.create_table(
        "security_policies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("scope_type", sa.String(16), nullable=False, server_default="platform"),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.tenants.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("min_password_length", sa.Integer(), nullable=False, server_default="10"),
        sa.Column(
            "require_uppercase", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column(
            "require_lowercase", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column("require_digit", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("require_special", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("password_history_count", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("max_failed_login_attempts", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("lockout_duration_minutes", sa.Integer(), nullable=False, server_default="15"),
        sa.Column(
            "mfa_required_for_privileged_roles",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("max_concurrent_sessions", sa.Integer(), nullable=False, server_default="10"),
        sa.Column(
            "updated_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        schema="core",
    )
    op.create_index(
        "ix_core_security_policies_tenant_id", "security_policies", ["tenant_id"], schema="core"
    )
    op.create_index(
        "uq_security_policies_platform",
        "security_policies",
        ["scope_type"],
        unique=True,
        schema="core",
        postgresql_where=sa.text("tenant_id IS NULL"),
    )
    op.create_index(
        "uq_security_policies_tenant",
        "security_policies",
        ["tenant_id"],
        unique=True,
        schema="core",
        postgresql_where=sa.text("tenant_id IS NOT NULL"),
    )

    # 11. Enable & FORCE PostgreSQL Row-Level Security on dual-plane IAM/security tables
    for table in _DUAL_PLANE_RLS_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE POLICY dual_plane_tenant_isolation ON {table}
            USING (
                (tenant_id IS NULL AND COALESCE(current_setting('app.current_scope', true), '') <> 'tenant')
                OR (
                    tenant_id IS NOT NULL
                    AND (
                        current_setting('app.current_scope', true) = 'internal'
                        OR tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
                    )
                )
            )
            WITH CHECK (
                (tenant_id IS NULL AND COALESCE(current_setting('app.current_scope', true), '') <> 'tenant')
                OR (
                    tenant_id IS NOT NULL
                    AND (
                        current_setting('app.current_scope', true) = 'internal'
                        OR tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
                    )
                )
            )
            """
        )


def downgrade() -> None:
    for table in reversed(_DUAL_PLANE_RLS_TABLES):
        op.execute(f"DROP POLICY IF EXISTS dual_plane_tenant_isolation ON {table}")

    op.drop_table("security_policies", schema="core")
    op.drop_table("security_events", schema="core")
    op.drop_table("api_keys", schema="core")
    op.drop_table("service_accounts", schema="core")
    op.drop_table("external_identities", schema="core")
    op.drop_table("external_identity_providers", schema="core")
    op.drop_table("passwordless_login_tokens", schema="core")
    op.drop_table("user_mfa_recovery_codes", schema="core")
    op.drop_table("user_mfa_methods", schema="core")
    op.drop_table("password_history", schema="core")

    op.drop_column("user_sessions", "last_seen_at", schema="core")
    op.drop_column("user_sessions", "device_name", schema="core")

    op.drop_index("uq_users_username", table_name="users", schema="core")
    op.drop_column("users", "deactivated_at", schema="core")
    op.drop_column("users", "suspended_at", schema="core")
    op.drop_column("users", "avatar_url", schema="core")
    op.drop_column("users", "phone", schema="core")
    op.drop_column("users", "username", schema="core")
