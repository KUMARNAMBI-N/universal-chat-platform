from functools import lru_cache
from typing import Literal, Self

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_INSECURE_JWT_DEFAULTS = frozenset(
    {
        "dev-only-change-before-production-minimum-32-bytes",
        "CHANGE_ME_GENERATE_A_STRONG_64_CHAR_RANDOM_SECRET_FOR_LOCAL_DEV",
        "secret",
        "changeme",
    }
)
_INSECURE_DB_MARKERS = (
    "ubp_dev_password",
    "ubp_app_dev_password",
    "CHANGE_ME_LOCAL_DB_PASSWORD",
    "CHANGE_ME_LOCAL_APP_PASSWORD",
)
_INSECURE_S3_DEFAULTS = frozenset(
    {
        "minioadmin_dev_secret",
        "CHANGE_ME_MINIO_SECRET",
        "minioadmin",
    }
)


class Settings(BaseSettings):
    """Centralized, strongly-typed application configuration."""

    model_config = SettingsConfigDict(
        env_file="../.env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        hide_input_in_errors=True,
    )

    # Application
    app_name: str = "Universal Business Solutions Platform"
    app_env: Literal["development", "staging", "production", "test"] = "development"
    app_debug: bool = False
    app_version: str = "0.1.0"
    api_v1_prefix: str = "/api/v1"
    log_level: str = "INFO"
    log_format: Literal["json", "console"] = "json"

    # Security & JWT
    jwt_secret_key: str = Field(
        default="dev-only-change-before-production-minimum-32-bytes",
        repr=False,
    )
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 15
    jwt_refresh_token_expire_days: int = 14
    cors_allowed_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://localhost:8080"]
    )

    # Database
    database_url: str = Field(
        default="postgresql+asyncpg://ubp_app:ubp_app_dev_password@localhost:5432/ubp_platform",
        repr=False,
    )
    database_migration_url: str = Field(
        default="postgresql+asyncpg://ubp_admin:ubp_dev_password@localhost:5432/ubp_platform",
        repr=False,
    )
    database_pool_size: int = 10
    database_max_overflow: int = 20

    # Redis & Celery
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/1"
    celery_result_backend: str = "redis://localhost:6379/2"

    # Authentication Rate Limiting & Proxy Trust
    auth_rate_limit_enabled: bool = True
    auth_rate_limit_fail_mode: Literal["fail_open", "fail_closed"] = "fail_open"
    trusted_proxy_cidrs: list[str] = Field(default_factory=list)
    auth_login_ip_limit: int = Field(default=20, ge=1)
    auth_login_email_limit: int = Field(default=10, ge=1)
    auth_login_window_seconds: int = Field(default=60, ge=1)
    auth_forgot_ip_limit: int = Field(default=10, ge=1)
    auth_forgot_email_limit: int = Field(default=5, ge=1)
    auth_forgot_window_seconds: int = Field(default=300, ge=1)
    auth_reset_ip_limit: int = Field(default=10, ge=1)
    auth_reset_token_limit: int = Field(default=5, ge=1)
    auth_reset_window_seconds: int = Field(default=300, ge=1)

    # S3-compatible object storage
    s3_endpoint_url: str = "http://localhost:9000"
    s3_access_key_id: str = "minioadmin"
    s3_secret_access_key: str = Field(default="minioadmin_dev_secret", repr=False)  # noqa: S105
    s3_bucket_name: str = "ubp-assets"
    s3_region: str = "us-east-1"

    # AI Provider defaults
    ai_default_provider: Literal["openai", "openrouter"] = "openai"
    openai_api_key: str = Field(default="", repr=False)
    openai_base_url: str = "https://api.openai.com/v1"
    openrouter_api_key: str = Field(default="", repr=False)
    openrouter_base_url: str = "https://openrouter.ai/api/v1"

    @field_validator("cors_allowed_origins", "trusted_proxy_cidrs", mode="before")
    @classmethod
    def parse_csv_list(cls, value: str | list[str]) -> list[str]:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @model_validator(mode="after")
    def validate_production_security(self) -> Self:
        if self.app_env in ("staging", "production"):
            if (
                not self.jwt_secret_key
                or self.jwt_secret_key in _INSECURE_JWT_DEFAULTS
                or len(self.jwt_secret_key) < 32
            ):
                raise ValueError(
                    "JWT_SECRET_KEY must be set to a strong non-default secret (>= 32 chars) "
                    "in staging and production environments."
                )
            for marker in _INSECURE_DB_MARKERS:
                if marker in self.database_url or marker in self.database_migration_url:
                    raise ValueError(
                        "Database URLs must not use default development passwords "
                        "in staging and production environments."
                    )
            if self.s3_secret_access_key in _INSECURE_S3_DEFAULTS:
                raise ValueError(
                    "S3_SECRET_ACCESS_KEY must not use a default development credential "
                    "in staging and production environments."
                )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
