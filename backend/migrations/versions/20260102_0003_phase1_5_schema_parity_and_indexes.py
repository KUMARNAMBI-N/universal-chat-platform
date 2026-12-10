"""Phase 1.5: add missing lookup/FK indexes and remove duplicate index for zero ORM schema drift.

Revision ID: 20260102_0003
Revises: 20260102_0002
Create Date: 2026-01-02 12:00:00+00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "20260102_0003"
down_revision: str | None = "20260102_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Drop redundant duplicate unique index on core.tenants(slug) (uq_tenants_slug already exists)
    op.drop_index("ix_core_tenants_slug", table_name="tenants", schema="core")

    # 2. Align core.user_sessions family index name and add missing tenant_id index
    op.drop_index("ix_core_user_sessions_family_id", table_name="user_sessions", schema="core")
    op.create_index(
        "ix_core_user_sessions_token_family_id",
        "user_sessions",
        ["token_family_id"],
        schema="core",
    )
    op.create_index(
        "ix_core_user_sessions_tenant_id",
        "user_sessions",
        ["tenant_id"],
        schema="core",
    )

    # 3. Add missing FK and query indexes declared in ORM models
    op.create_index("ix_core_audit_logs_tenant_id", "audit_logs", ["tenant_id"], schema="core")
    op.create_index("ix_core_audit_logs_actor_id", "audit_logs", ["actor_id"], schema="core")
    op.create_index("ix_core_audit_logs_action", "audit_logs", ["action"], schema="core")
    op.create_index("ix_core_audit_logs_created_at", "audit_logs", ["created_at"], schema="core")

    op.create_index(
        "ix_core_outbox_events_tenant_id", "outbox_events", ["tenant_id"], schema="core"
    )
    op.create_index(
        "ix_core_outbox_events_event_name", "outbox_events", ["event_name"], schema="core"
    )
    op.create_index("ix_core_outbox_events_status", "outbox_events", ["status"], schema="core")

    op.create_index(
        "ix_core_permissions_module_code", "permissions", ["module_code"], schema="core"
    )
    op.create_index("ix_core_roles_tenant_id", "roles", ["tenant_id"], schema="core")

    op.create_index(
        "ix_core_tenant_modules_tenant_id", "tenant_modules", ["tenant_id"], schema="core"
    )
    op.create_index(
        "ix_core_tenant_modules_module_id", "tenant_modules", ["module_id"], schema="core"
    )

    op.create_index("ix_core_user_roles_user_id", "user_roles", ["user_id"], schema="core")
    op.create_index("ix_core_user_roles_role_id", "user_roles", ["role_id"], schema="core")
    op.create_index("ix_core_user_roles_tenant_id", "user_roles", ["tenant_id"], schema="core")


def downgrade() -> None:
    op.drop_index("ix_core_user_roles_tenant_id", table_name="user_roles", schema="core")
    op.drop_index("ix_core_user_roles_role_id", table_name="user_roles", schema="core")
    op.drop_index("ix_core_user_roles_user_id", table_name="user_roles", schema="core")

    op.drop_index("ix_core_tenant_modules_module_id", table_name="tenant_modules", schema="core")
    op.drop_index("ix_core_tenant_modules_tenant_id", table_name="tenant_modules", schema="core")

    op.drop_index("ix_core_roles_tenant_id", table_name="roles", schema="core")
    op.drop_index("ix_core_permissions_module_code", table_name="permissions", schema="core")

    op.drop_index("ix_core_outbox_events_status", table_name="outbox_events", schema="core")
    op.drop_index("ix_core_outbox_events_event_name", table_name="outbox_events", schema="core")
    op.drop_index("ix_core_outbox_events_tenant_id", table_name="outbox_events", schema="core")

    op.drop_index("ix_core_audit_logs_created_at", table_name="audit_logs", schema="core")
    op.drop_index("ix_core_audit_logs_action", table_name="audit_logs", schema="core")
    op.drop_index("ix_core_audit_logs_actor_id", table_name="audit_logs", schema="core")
    op.drop_index("ix_core_audit_logs_tenant_id", table_name="audit_logs", schema="core")

    op.drop_index("ix_core_user_sessions_tenant_id", table_name="user_sessions", schema="core")
    op.drop_index(
        "ix_core_user_sessions_token_family_id", table_name="user_sessions", schema="core"
    )
    op.create_index(
        "ix_core_user_sessions_family_id",
        "user_sessions",
        ["token_family_id"],
        schema="core",
    )

    op.create_index("ix_core_tenants_slug", "tenants", ["slug"], unique=True, schema="core")
