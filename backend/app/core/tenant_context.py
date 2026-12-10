from contextvars import ContextVar
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

ExecutionScope = Literal["internal", "tenant", "public"]


@dataclass(frozen=True)
class TenantContext:
    """Immutable, server-verified execution context for the current request or job."""

    scope: ExecutionScope
    tenant_id: UUID | None = None
    actor_id: UUID | None = None


_tenant_context_var: ContextVar[TenantContext | None] = ContextVar(
    "tenant_context",
    default=None,
)


def set_tenant_context(ctx: TenantContext | None) -> None:
    _tenant_context_var.set(ctx)


def get_tenant_context() -> TenantContext | None:
    return _tenant_context_var.get()


async def apply_tenant_rls_context(
    session: AsyncSession,
    *,
    tenant_id: UUID | None,
    scope: ExecutionScope,
) -> None:
    """Bind transaction-local PostgreSQL RLS settings (auto-cleared on commit/rollback)."""
    tenant_value = str(tenant_id) if tenant_id is not None else ""
    await session.execute(
        text("SELECT set_config('app.current_tenant_id', :tenant_id, true)"),
        {"tenant_id": tenant_value},
    )
    await session.execute(
        text("SELECT set_config('app.current_scope', :scope, true)"),
        {"scope": scope},
    )
