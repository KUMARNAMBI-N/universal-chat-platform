import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from app.core.config import get_settings

# Import all ORM models so Alembic autogenerate discovers their metadata
from app.modules.audit.models import AuditLog, OutboxEvent  # noqa: F401
from app.modules.crm.models import (  # noqa: F401
    Activity,
    Contact,
    Lead,
    LeadAssignmentHistory,
    LeadSource,
    Opportunity,
    OpportunityStageHistory,
    Prospect,
    SalesPipeline,
    SalesPipelineStage,
)
from app.modules.hr.models import (  # noqa: F401
    Employee,
    EmployeeAssignment,
    EmployeeDocument,
    EmployeeEmergencyContact,
    EmployeeHistory,
    EmployeeReportingRelationship,
)
from app.modules.identity.models import (  # noqa: F401
    EmailVerificationToken,
    PasswordResetToken,
    Permission,
    Role,
    RolePermission,
    User,
    UserRole,
    UserSession,
)
from app.modules.module_registry.models import ModuleDefinition, TenantModule  # noqa: F401
from app.modules.organization.models import (  # noqa: F401
    Company,
    Department,
    Designation,
    Team,
)
from app.modules.tenants.models import (  # noqa: F401
    Tenant,
    TenantDomain,
    TenantInvitation,
    TenantMembership,
)
from app.shared.base_model import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def get_migration_url() -> str:
    return get_settings().database_migration_url


def run_migrations_offline() -> None:
    context.configure(
        url=get_migration_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        include_schemas=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        include_schemas=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    configuration = config.get_section(config.config_ini_section) or {}
    configuration["sqlalchemy.url"] = get_migration_url()

    connectable = async_engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
