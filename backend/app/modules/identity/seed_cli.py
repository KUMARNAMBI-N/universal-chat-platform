"""CLI to seed RBAC permissions, system roles, module definitions, and optional bootstrap admin."""

import asyncio
import os

from app.core.config import get_settings
from app.infrastructure.database import dispose_db_engine, get_session_factory, init_db_engine
from app.modules.identity.seeder import (
    ensure_bootstrap_super_admin,
    seed_permissions_and_internal_roles,
)
from app.modules.tenants import models as _tenants_models  # noqa: F401


async def run_seed() -> None:
    settings = get_settings()
    init_db_engine(settings)
    try:
        factory = get_session_factory()
        async with factory() as session, session.begin():
            await seed_permissions_and_internal_roles(session)
            admin_email = os.getenv("BOOTSTRAP_ADMIN_EMAIL", "").strip()
            admin_password = os.getenv("BOOTSTRAP_ADMIN_PASSWORD", "").strip()
            if admin_email and admin_password:
                await ensure_bootstrap_super_admin(
                    session,
                    email=admin_email,
                    password=admin_password,
                    full_name=os.getenv("BOOTSTRAP_ADMIN_NAME", "Platform Super Admin"),
                )
                print(f"Seeded RBAC + bootstrap super admin ({admin_email}).")
            else:
                print("Seeded RBAC permissions, system roles, and module definitions.")
    finally:
        await dispose_db_engine()


if __name__ == "__main__":
    asyncio.run(run_seed())
