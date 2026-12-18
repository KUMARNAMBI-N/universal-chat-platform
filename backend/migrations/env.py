import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from app.core.config import get_settings

# Import all ORM models so Alembic autogenerate discovers their metadata
from app.modules.audit.models import AuditLog, OutboxEvent  # noqa: F401
from app.modules.catalogue import (  # noqa: F401
    models as catalogue_models,
    models_pricing as catalogue_pricing_models,
)
from app.modules.clients import (  # noqa: F401
    models as client_core_models,
    models_intelligence as client_intelligence_models,
    models_operations as client_operations_models,
)
from app.modules.crm import (  # noqa: F401
    models as crm_core_models,
    models_growth as crm_growth_models,
    models_revenue as crm_revenue_models,
)
from app.modules.hr import (  # noqa: F401
    models as hr_core_models,
    models_talent as hr_talent_models,
    models_workforce as hr_workforce_models,
)
from app.modules.identity.models import (  # noqa: F401
    APIKey,
    EmailVerificationToken,
    ExternalIdentity,
    ExternalIdentityProvider,
    PasswordHistory,
    PasswordlessLoginToken,
    PasswordResetToken,
    Permission,
    Role,
    RolePermission,
    SecurityEvent,
    SecurityPolicy,
    ServiceAccount,
    SSOAuthTransaction,
    SSODomainMapping,
    SSOReplayCache,
    SSORoleMapping,
    User,
    UserMFAMethod,
    UserMFARecoveryCode,
    UserRole,
    UserSession,
)
from app.modules.module_registry.models import ModuleDefinition, TenantModule  # noqa: F401
from app.modules.notifications.models import DeliveryAttempt, NotificationProvider  # noqa: F401
from app.modules.organization.models import (  # noqa: F401
    Branch,
    Company,
    Department,
    Designation,
    OrganizationHistory,
    OrganizationSettings,
    OrganizationSettingsHistory,
    Team,
    TeamMembership,
)
from app.modules.tenants.models import (  # noqa: F401
    Tenant,
    TenantDomain,
    TenantInvitation,
    TenantMembership,
)
from app.modules.tenant_provisioning import models as tenant_provisioning_models  # noqa: F401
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
