"""Module 2 final hardening: delivery engine, transactional outbox retries, OIDC & SAML 2.0 SSO.

Revision ID: 20260106_0010
Revises: 20260106_0009
Create Date: 2026-01-06 16:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260106_0010"
down_revision: str | None = "20260106_0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NEW_DUAL_PLANE_RLS_TABLES: tuple[str, ...] = (
    "core.outbox_events",
    "core.notification_providers",
    "core.delivery_attempts",
    "core.sso_auth_transactions",
    "core.sso_domain_mappings",
    "core.sso_role_mappings",
)


def upgrade() -> None:
    # 1. Extend core.users with has_usable_password
    op.add_column(
        "users",
        sa.Column(
            "has_usable_password",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        schema="core",
    )

    # 2. Extend core.outbox_events for reliable claiming, backoff retries, idempotency, & DLQ
    op.add_column(
        "outbox_events",
        sa.Column("channel", sa.String(24), nullable=False, server_default="email"),
        schema="core",
    )
    op.add_column(
        "outbox_events",
        sa.Column("idempotency_key", sa.String(128), nullable=True),
        schema="core",
    )
    op.add_column(
        "outbox_events",
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        schema="core",
    )
    op.add_column(
        "outbox_events",
        sa.Column("max_retries", sa.Integer(), nullable=False, server_default="5"),
        schema="core",
    )
    op.add_column(
        "outbox_events",
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        schema="core",
    )
    op.add_column(
        "outbox_events",
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        schema="core",
    )
    op.add_column(
        "outbox_events",
        sa.Column("claimed_by", sa.String(120), nullable=True),
        schema="core",
    )
    op.add_column(
        "outbox_events",
        sa.Column("last_error", sa.String(500), nullable=True),
        schema="core",
    )
    op.add_column(
        "outbox_events",
        sa.Column("error_classification", sa.String(40), nullable=True),
        schema="core",
    )
    op.add_column(
        "outbox_events",
        sa.Column("provider_reference", sa.String(160), nullable=True),
        schema="core",
    )
    op.add_column(
        "outbox_events",
        sa.Column("dead_lettered_at", sa.DateTime(timezone=True), nullable=True),
        schema="core",
    )
    op.create_index("ix_core_outbox_events_channel", "outbox_events", ["channel"], schema="core")
    op.create_index(
        "ix_core_outbox_events_next_retry_at", "outbox_events", ["next_retry_at"], schema="core"
    )
    op.create_index(
        "uq_outbox_events_idempotency_key",
        "outbox_events",
        ["idempotency_key"],
        unique=True,
        schema="core",
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )

    # 3. core.notification_providers
    op.create_table(
        "notification_providers",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.tenants.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("channel", sa.String(16), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("provider_type", sa.String(32), nullable=False),
        sa.Column("config_public", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("config_encrypted", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("health_status", sa.String(24), nullable=False, server_default="unknown"),
        sa.Column("last_health_check_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_health_error", sa.String(500), nullable=True),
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
        sa.UniqueConstraint("tenant_id", "channel", "code", name="uq_notif_provider_tenant_code"),
        schema="core",
    )
    op.create_index(
        "ix_core_notification_providers_tenant_id",
        "notification_providers",
        ["tenant_id"],
        schema="core",
    )
    op.create_index(
        "ix_core_notification_providers_channel",
        "notification_providers",
        ["channel"],
        schema="core",
    )
    op.create_index(
        "ix_core_notification_providers_is_active",
        "notification_providers",
        ["is_active"],
        schema="core",
    )
    op.create_index(
        "uq_notif_provider_platform_code",
        "notification_providers",
        ["channel", "code"],
        unique=True,
        schema="core",
        postgresql_where=sa.text("tenant_id IS NULL"),
    )

    # 4. core.delivery_attempts
    op.create_table(
        "delivery_attempts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "outbox_event_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.outbox_events.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.tenants.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("channel", sa.String(16), nullable=False),
        sa.Column("provider_type", sa.String(32), nullable=False),
        sa.Column("recipient_masked", sa.String(160), nullable=False),
        sa.Column("template_code", sa.String(80), nullable=False),
        sa.Column("template_version", sa.String(16), nullable=False, server_default="v1"),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("error_classification", sa.String(40), nullable=True),
        sa.Column("error_message", sa.String(500), nullable=True),
        sa.Column("provider_reference", sa.String(160), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        schema="core",
    )
    op.create_index(
        "ix_core_delivery_attempts_outbox_event_id",
        "delivery_attempts",
        ["outbox_event_id"],
        schema="core",
    )
    op.create_index(
        "ix_core_delivery_attempts_tenant_id", "delivery_attempts", ["tenant_id"], schema="core"
    )
    op.create_index(
        "ix_core_delivery_attempts_channel", "delivery_attempts", ["channel"], schema="core"
    )
    op.create_index(
        "ix_core_delivery_attempts_status", "delivery_attempts", ["status"], schema="core"
    )
    op.create_index(
        "ix_core_delivery_attempts_created_at", "delivery_attempts", ["created_at"], schema="core"
    )

    # 5. Extend core.external_identity_providers for unified OIDC & SAML 2.0 + provisioning
    op.add_column(
        "external_identity_providers",
        sa.Column(
            "provisioning_mode", sa.String(32), nullable=False, server_default="existing_only"
        ),
        schema="core",
    )
    op.add_column(
        "external_identity_providers",
        sa.Column("allowed_domains", postgresql.JSONB(), nullable=False, server_default="[]"),
        schema="core",
    )
    op.add_column(
        "external_identity_providers",
        sa.Column(
            "default_role_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.roles.id", ondelete="SET NULL"),
            nullable=True,
        ),
        schema="core",
    )
    op.add_column(
        "external_identity_providers",
        sa.Column("sso_enforced", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        schema="core",
    )
    op.add_column(
        "external_identity_providers",
        sa.Column(
            "allow_idp_initiated", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        schema="core",
    )
    op.add_column(
        "external_identity_providers",
        sa.Column(
            "require_signed_assertions",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        schema="core",
    )
    op.add_column(
        "external_identity_providers",
        sa.Column("sp_entity_id", sa.String(255), nullable=True),
        schema="core",
    )
    op.add_column(
        "external_identity_providers",
        sa.Column("sso_url", sa.String(255), nullable=True),
        schema="core",
    )
    op.add_column(
        "external_identity_providers",
        sa.Column("slo_url", sa.String(255), nullable=True),
        schema="core",
    )
    op.add_column(
        "external_identity_providers",
        sa.Column("metadata_url", sa.String(255), nullable=True),
        schema="core",
    )
    op.add_column(
        "external_identity_providers",
        sa.Column("sp_private_key_encrypted", sa.Text(), nullable=True),
        schema="core",
    )
    op.add_column(
        "external_identity_providers",
        sa.Column("sp_certificate_pem", sa.Text(), nullable=True),
        schema="core",
    )
    op.add_column(
        "external_identity_providers",
        sa.Column("idp_certificates", postgresql.JSONB(), nullable=False, server_default="[]"),
        schema="core",
    )
    op.add_column(
        "external_identity_providers",
        sa.Column("attribute_mapping", postgresql.JSONB(), nullable=False, server_default="{}"),
        schema="core",
    )
    op.add_column(
        "external_identity_providers",
        sa.Column("health_status", sa.String(24), nullable=False, server_default="unknown"),
        schema="core",
    )
    op.add_column(
        "external_identity_providers",
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        schema="core",
    )
    op.add_column(
        "external_identity_providers",
        sa.Column("last_error", sa.String(500), nullable=True),
        schema="core",
    )

    # 6. core.sso_auth_transactions
    op.create_table(
        "sso_auth_transactions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "provider_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.external_identity_providers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.tenants.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("protocol", sa.String(24), nullable=False),
        sa.Column("flow_type", sa.String(24), nullable=False, server_default="sp_initiated"),
        sa.Column("state_hash", sa.String(128), nullable=False, unique=True),
        sa.Column("request_id", sa.String(160), nullable=True),
        sa.Column("nonce", sa.String(160), nullable=True),
        sa.Column("pkce_verifier_encrypted", sa.Text(), nullable=True),
        sa.Column("redirect_uri", sa.String(500), nullable=True),
        sa.Column("relay_state", sa.String(500), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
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
        "ix_core_sso_auth_transactions_provider_id",
        "sso_auth_transactions",
        ["provider_id"],
        schema="core",
    )
    op.create_index(
        "ix_core_sso_auth_transactions_tenant_id",
        "sso_auth_transactions",
        ["tenant_id"],
        schema="core",
    )
    op.create_index(
        "ix_core_sso_auth_transactions_request_id",
        "sso_auth_transactions",
        ["request_id"],
        schema="core",
    )

    # 7. core.sso_replay_cache
    op.create_table(
        "sso_replay_cache",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "provider_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.external_identity_providers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("assertion_id", sa.String(255), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("provider_id", "assertion_id", name="uq_sso_replay_provider_assertion"),
        schema="core",
    )
    op.create_index(
        "ix_core_sso_replay_cache_provider_id", "sso_replay_cache", ["provider_id"], schema="core"
    )
    op.create_index(
        "ix_core_sso_replay_cache_expires_at", "sso_replay_cache", ["expires_at"], schema="core"
    )

    # 8. core.sso_domain_mappings
    op.create_table(
        "sso_domain_mappings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "provider_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.external_identity_providers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.tenants.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("domain", sa.String(255), nullable=False, unique=True),
        sa.Column("is_verified", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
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
        "ix_core_sso_domain_mappings_provider_id",
        "sso_domain_mappings",
        ["provider_id"],
        schema="core",
    )
    op.create_index(
        "ix_core_sso_domain_mappings_tenant_id",
        "sso_domain_mappings",
        ["tenant_id"],
        schema="core",
    )

    # 9. core.sso_role_mappings
    op.create_table(
        "sso_role_mappings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "provider_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.external_identity_providers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.tenants.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("external_attribute_name", sa.String(120), nullable=False),
        sa.Column("external_attribute_value", sa.String(255), nullable=False),
        sa.Column(
            "role_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.roles.id", ondelete="CASCADE"),
            nullable=False,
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
        sa.UniqueConstraint(
            "provider_id",
            "external_attribute_name",
            "external_attribute_value",
            name="uq_sso_role_mapping_attr",
        ),
        schema="core",
    )
    op.create_index(
        "ix_core_sso_role_mappings_provider_id",
        "sso_role_mappings",
        ["provider_id"],
        schema="core",
    )
    op.create_index(
        "ix_core_sso_role_mappings_tenant_id", "sso_role_mappings", ["tenant_id"], schema="core"
    )
    op.create_index(
        "ix_core_sso_role_mappings_role_id", "sso_role_mappings", ["role_id"], schema="core"
    )

    # 10. Enable & FORCE PostgreSQL Row-Level Security on dual-plane delivery & SSO tables
    for table in _NEW_DUAL_PLANE_RLS_TABLES:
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
    for table in reversed(_NEW_DUAL_PLANE_RLS_TABLES):
        op.execute(f"DROP POLICY IF EXISTS dual_plane_tenant_isolation ON {table}")
        if table == "core.outbox_events":
            op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
            op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")

    op.drop_table("sso_role_mappings", schema="core")
    op.drop_table("sso_domain_mappings", schema="core")
    op.drop_table("sso_replay_cache", schema="core")
    op.drop_table("sso_auth_transactions", schema="core")

    for col in (
        "last_error",
        "last_checked_at",
        "health_status",
        "attribute_mapping",
        "idp_certificates",
        "sp_certificate_pem",
        "sp_private_key_encrypted",
        "metadata_url",
        "slo_url",
        "sso_url",
        "sp_entity_id",
        "require_signed_assertions",
        "allow_idp_initiated",
        "sso_enforced",
        "default_role_id",
        "allowed_domains",
        "provisioning_mode",
    ):
        op.drop_column("external_identity_providers", col, schema="core")

    op.drop_table("delivery_attempts", schema="core")
    op.drop_table("notification_providers", schema="core")

    op.drop_index("uq_outbox_events_idempotency_key", table_name="outbox_events", schema="core")
    op.drop_index("ix_core_outbox_events_next_retry_at", table_name="outbox_events", schema="core")
    op.drop_index("ix_core_outbox_events_channel", table_name="outbox_events", schema="core")
    for col in (
        "dead_lettered_at",
        "provider_reference",
        "error_classification",
        "last_error",
        "claimed_by",
        "claimed_at",
        "next_retry_at",
        "max_retries",
        "retry_count",
        "idempotency_key",
        "channel",
    ):
        op.drop_column("outbox_events", col, schema="core")

    op.drop_column("users", "has_usable_password", schema="core")
