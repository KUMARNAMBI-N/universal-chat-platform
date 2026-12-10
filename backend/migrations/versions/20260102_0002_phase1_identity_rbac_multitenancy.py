"""Phase 1: auth sessions, reset/verification tokens, RBAC refinements, and tenant memberships/invitations with RLS.

Revision ID: 20260102_0002
Revises: 20260101_0001
Create Date: 2026-01-02 00:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260102_0002"
down_revision: str | None = "20260101_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Extend core.users with verification, status, and lockout tracking
    op.add_column(
        "users",
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        schema="core",
    )
    op.add_column(
        "users",
        sa.Column("email_verified", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        schema="core",
    )
    op.add_column(
        "users",
        sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True),
        schema="core",
    )
    op.add_column(
        "users",
        sa.Column("failed_login_attempts", sa.Integer(), nullable=False, server_default="0"),
        schema="core",
    )
    op.add_column(
        "users",
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        schema="core",
    )
    op.add_column(
        "users",
        sa.Column("password_changed_at", sa.DateTime(timezone=True), nullable=True),
        schema="core",
    )

    # 2. Extend core.roles with description + partial unique indexes for NULL tenant_id
    op.add_column(
        "roles",
        sa.Column("description", sa.String(255), nullable=True),
        schema="core",
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_roles_internal_code ON core.roles (code) WHERE tenant_id IS NULL"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_user_roles_internal_assignment "
        "ON core.user_roles (user_id, role_id) WHERE tenant_id IS NULL"
    )

    # 3. Persistent sessions for refresh token rotation & reuse detection
    op.create_table(
        "user_sessions",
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
        sa.Column("token_family_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("parent_session_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("refresh_token_hash", sa.String(128), nullable=False, unique=True),
        sa.Column("user_agent", sa.String(255), nullable=True),
        sa.Column("ip_address", sa.String(64), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("rotated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revocation_reason", sa.String(64), nullable=True),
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
    op.create_index("ix_core_user_sessions_user_id", "user_sessions", ["user_id"], schema="core")
    op.create_index(
        "ix_core_user_sessions_family_id", "user_sessions", ["token_family_id"], schema="core"
    )

    # 4. Password reset & email verification single-use tokens
    op.create_table(
        "password_reset_tokens",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(128), nullable=False, unique=True),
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
        "ix_core_password_reset_tokens_user_id", "password_reset_tokens", ["user_id"], schema="core"
    )

    op.create_table(
        "email_verification_tokens",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("token_hash", sa.String(128), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        schema="core",
    )
    op.create_index(
        "ix_core_email_verification_tokens_user_id",
        "email_verification_tokens",
        ["user_id"],
        schema="core",
    )

    # 5. Tenant memberships & invitations (Tenant-owned — FORCE RLS)
    op.create_table(
        "tenant_memberships",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column(
            "joined_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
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
        sa.UniqueConstraint("tenant_id", "user_id", name="uq_tenant_memberships_tenant_user"),
        schema="core",
    )
    op.create_index(
        "ix_core_tenant_memberships_tenant_id", "tenant_memberships", ["tenant_id"], schema="core"
    )
    op.create_index(
        "ix_core_tenant_memberships_user_id", "tenant_memberships", ["user_id"], schema="core"
    )

    op.create_table(
        "tenant_invitations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column(
            "role_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.roles.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(128), nullable=False, unique=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column(
            "invited_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("core.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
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
        "ix_core_tenant_invitations_tenant_id", "tenant_invitations", ["tenant_id"], schema="core"
    )
    op.create_index(
        "ix_core_tenant_invitations_email", "tenant_invitations", ["email"], schema="core"
    )

    # 6. Enable & FORCE PostgreSQL Row-Level Security on new tenant-owned tables
    for table in ("core.tenant_memberships", "core.tenant_invitations"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE POLICY tenant_isolation_policy ON {table}
            USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
            WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
            """
        )


def downgrade() -> None:
    for table in ("core.tenant_invitations", "core.tenant_memberships"):
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation_policy ON {table}")

    op.drop_table("tenant_invitations", schema="core")
    op.drop_table("tenant_memberships", schema="core")
    op.drop_table("email_verification_tokens", schema="core")
    op.drop_table("password_reset_tokens", schema="core")
    op.drop_table("user_sessions", schema="core")

    op.execute("DROP INDEX IF EXISTS core.uq_user_roles_internal_assignment")
    op.execute("DROP INDEX IF EXISTS core.uq_roles_internal_code")
    op.drop_column("roles", "description", schema="core")

    op.drop_column("users", "password_changed_at", schema="core")
    op.drop_column("users", "locked_until", schema="core")
    op.drop_column("users", "failed_login_attempts", schema="core")
    op.drop_column("users", "email_verified_at", schema="core")
    op.drop_column("users", "email_verified", schema="core")
    op.drop_column("users", "status", schema="core")
