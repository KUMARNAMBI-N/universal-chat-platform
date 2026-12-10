import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_dev_defaults_allowed_in_development_and_test() -> None:
    dev = Settings(app_env="development")
    assert dev.app_env == "development"
    test_cfg = Settings(app_env="test")
    assert test_cfg.app_env == "test"


@pytest.mark.parametrize("env_name", ["staging", "production"])
def test_rejects_default_jwt_secret_in_staging_and_production(env_name: str) -> None:
    with pytest.raises(ValidationError) as exc_info:
        Settings(
            app_env=env_name,  # type: ignore[arg-type]
            database_url="postgresql+asyncpg://app:StrongDbPass99!@db.internal:5432/ubp",
            database_migration_url="postgresql+asyncpg://mig:StrongMigPass99!@db.internal:5432/ubp",
            s3_secret_access_key="StrongS3SecretValue99!",
        )
    msg = str(exc_info.value)
    assert "JWT_SECRET_KEY" in msg
    assert "dev-only-change-before-production" not in msg


def test_rejects_short_jwt_secret_in_production() -> None:
    short_secret = "too-short-secret-123"
    with pytest.raises(ValidationError) as exc_info:
        Settings(
            app_env="production",
            jwt_secret_key=short_secret,
            database_url="postgresql+asyncpg://app:StrongDbPass99!@db.internal:5432/ubp",
            database_migration_url="postgresql+asyncpg://mig:StrongMigPass99!@db.internal:5432/ubp",
            s3_secret_access_key="StrongS3SecretValue99!",
        )
    assert short_secret not in str(exc_info.value)


def test_rejects_default_db_password_in_production() -> None:
    with pytest.raises(ValidationError) as exc_info:
        Settings(
            app_env="production",
            jwt_secret_key="a" * 48,
            database_url="postgresql+asyncpg://ubp_app:ubp_app_dev_password@db:5432/ubp",
            database_migration_url="postgresql+asyncpg://mig:StrongMigPass99!@db:5432/ubp",
            s3_secret_access_key="StrongS3SecretValue99!",
        )
    msg = str(exc_info.value)
    assert "Database URLs" in msg
    assert "ubp_app_dev_password" not in msg


def test_rejects_default_s3_secret_in_production() -> None:
    with pytest.raises(ValidationError) as exc_info:
        Settings(
            app_env="production",
            jwt_secret_key="a" * 48,
            database_url="postgresql+asyncpg://app:StrongDbPass99!@db:5432/ubp",
            database_migration_url="postgresql+asyncpg://mig:StrongMigPass99!@db:5432/ubp",
            s3_secret_access_key="minioadmin_dev_secret",
        )
    msg = str(exc_info.value)
    assert "S3_SECRET_ACCESS_KEY" in msg
    assert "minioadmin_dev_secret" not in msg


def test_accepts_strong_production_configuration() -> None:
    prod = Settings(
        app_env="production",
        jwt_secret_key="p" * 64,
        database_url="postgresql+asyncpg://app:StrongDbPass99!@db.internal:5432/ubp",
        database_migration_url="postgresql+asyncpg://mig:StrongMigPass99!@db.internal:5432/ubp",
        s3_secret_access_key="StrongS3SecretValue99!",
    )
    assert prod.app_env == "production"
