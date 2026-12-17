import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_dev_defaults_allowed_in_development_and_test() -> None:
    dev = Settings(app_env="development")
    assert dev.app_env == "development"
    test_cfg = Settings(app_env="test")
    assert test_cfg.app_env == "test"


@pytest.mark.parametrize("env_name", ["staging", "production"])
def test_rejects_default_jwt_secret_in_staging_and_production(
    env_name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    with pytest.raises(ValidationError) as exc_info:
        Settings(
            app_env=env_name,  # type: ignore[arg-type]
            encryption_master_key="e" * 48,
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


def test_rejects_default_encryption_master_key_in_production() -> None:
    with pytest.raises(ValidationError) as exc_info:
        Settings(
            app_env="production",
            jwt_secret_key="a" * 48,
            database_url="postgresql+asyncpg://app:StrongDbPass99!@db.internal:5432/ubp",
            database_migration_url="postgresql+asyncpg://mig:StrongMigPass99!@db.internal:5432/ubp",
            s3_secret_access_key="StrongS3SecretValue99!",
        )
    msg = str(exc_info.value)
    assert "ENCRYPTION_MASTER_KEY" in msg
    assert "dev-only-encryption-master-key" not in msg


def test_accepts_strong_production_configuration() -> None:
    prod = Settings(
        app_env="production",
        jwt_secret_key="p" * 64,
        encryption_master_key="e" * 64,
        database_url="postgresql+asyncpg://app:StrongDbPass99!@db.internal:5432/ubp",
        database_migration_url="postgresql+asyncpg://mig:StrongMigPass99!@db.internal:5432/ubp",
        s3_secret_access_key="StrongS3SecretValue99!",
        smtp_starttls=True,
        sso_public_base_url="https://api.ubp-corp.com/api/v1",
    )
    assert prod.app_env == "production"


def test_rejects_insecure_sso_or_sandbox_sms_in_production() -> None:
    base_kw: dict[str, object] = {
        "app_env": "production",
        "jwt_secret_key": "p" * 64,
        "encryption_master_key": "e" * 64,
        "database_url": "postgresql+asyncpg://app:StrongDbPass99!@db.internal:5432/ubp",
        "database_migration_url": "postgresql+asyncpg://mig:StrongMigPass99!@db.internal:5432/ubp",
        "s3_secret_access_key": "StrongS3SecretValue99!",
        "smtp_starttls": True,
        "sso_public_base_url": "https://api.ubp-corp.com/api/v1",
    }
    with pytest.raises(ValidationError):
        Settings(**{**base_kw, "sso_allow_insecure_test_urls": True})  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        Settings(**{**base_kw, "sms_provider_mode": "sandbox"})  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        Settings(
            **{
                **base_kw,
                "sms_provider_mode": "http",
                "sms_http_endpoint": "http://insecure.sms.local/send",
            }  # type: ignore[arg-type]
        )
    with pytest.raises(ValidationError):
        Settings(
            **{
                **base_kw,
                "email_provider_mode": "http",
                "email_http_endpoint": "http://insecure.email.local/send",
            }  # type: ignore[arg-type]
        )
    with pytest.raises(ValidationError):
        Settings(**{**base_kw, "smtp_starttls": False, "smtp_use_tls": False})  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        Settings(**{**base_kw, "sso_public_base_url": "http://insecure.ubp.local/api/v1"})  # type: ignore[arg-type]
