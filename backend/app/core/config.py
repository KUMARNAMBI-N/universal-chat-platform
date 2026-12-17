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
_INSECURE_ENCRYPTION_DEFAULTS = frozenset(
    {
        "dev-only-encryption-master-key-change-in-production-32b",
        "CHANGE_ME_BASE64_32_BYTE_KEY_FOR_ENVELOPE_ENCRYPTION",
        "secret",
        "changeme",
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
    jwt_previous_secret_keys: list[str] = Field(default_factory=list, repr=False)
    jwt_key_id: str = "v1"
    jwt_issuer: str = "ubp-platform"
    jwt_audience: str = "ubp-api"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 15
    jwt_refresh_token_expire_days: int = 14
    encryption_master_key: str = Field(
        default="dev-only-encryption-master-key-change-in-production-32b",
        repr=False,
    )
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
    auth_mfa_ip_limit: int = Field(default=20, ge=1)
    auth_mfa_user_limit: int = Field(default=5, ge=1)
    auth_mfa_window_seconds: int = Field(default=300, ge=1)
    auth_verify_resend_ip_limit: int = Field(default=10, ge=1)
    auth_verify_resend_email_limit: int = Field(default=3, ge=1)
    auth_verify_resend_window_seconds: int = Field(default=300, ge=1)

    # Email & SMTP Delivery
    email_provider_mode: Literal["smtp", "http", "disabled"] = "smtp"
    smtp_host: str = "localhost"
    smtp_port: int = Field(default=1025, ge=1, le=65535)
    smtp_username: str = ""
    smtp_password: str = Field(default="", repr=False)
    smtp_use_tls: bool = False
    smtp_starttls: bool = False
    smtp_timeout_seconds: float = Field(default=10.0, gt=0.0, le=60.0)
    smtp_from_email: str = "no-reply@ubp-platform.local"
    smtp_from_name: str = "Universal Business Platform"
    email_http_endpoint: str = ""
    email_http_api_key: str = Field(default="", repr=False)

    # SMS Delivery
    sms_provider_mode: Literal["http", "sandbox", "disabled"] = "disabled"
    sms_http_endpoint: str = ""
    sms_http_api_key: str = Field(default="", repr=False)
    sms_sender_id: str = "UBP-AUTH"
    sms_timeout_seconds: float = Field(default=10.0, gt=0.0, le=60.0)

    # Outbox & Delivery Retries
    outbox_max_retries: int = Field(default=5, ge=1, le=20)
    outbox_base_backoff_seconds: int = Field(default=30, ge=1, le=3600)
    outbox_claim_ttl_seconds: int = Field(default=300, ge=10, le=3600)
    outbox_batch_size: int = Field(default=25, ge=1, le=200)
    delivery_rate_limit_per_minute: int = Field(default=60, ge=1, le=10000)

    # SSO (OIDC & SAML 2.0)
    sso_public_base_url: str = "http://localhost:8000/api/v1"
    sso_allow_insecure_test_urls: bool = False
    sso_clock_skew_seconds: int = Field(default=120, ge=0, le=600)
    oidc_http_timeout_seconds: float = Field(default=10.0, gt=0.0, le=60.0)
    jwks_cache_ttl_seconds: int = Field(default=3600, ge=60, le=86400)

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

    @field_validator(
        "cors_allowed_origins",
        "trusted_proxy_cidrs",
        "jwt_previous_secret_keys",
        mode="before",
    )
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
            if (
                not self.encryption_master_key
                or self.encryption_master_key in _INSECURE_ENCRYPTION_DEFAULTS
                or len(self.encryption_master_key) < 32
            ):
                raise ValueError(
                    "ENCRYPTION_MASTER_KEY must be a strong non-default secret (>= 32 chars) "
                    "in staging and production environments."
                )
            if self.sso_allow_insecure_test_urls:
                raise ValueError(
                    "SSO_ALLOW_INSECURE_TEST_URLS must remain false in staging and production."
                )
            if self.sms_provider_mode == "sandbox":
                raise ValueError(
                    "SMS_PROVIDER_MODE='sandbox' is prohibited in staging and production."
                )
            if self.sms_provider_mode == "http" and not self.sms_http_endpoint.startswith(
                "https://"
            ):
                raise ValueError(
                    "SMS_HTTP_ENDPOINT must use HTTPS in staging and production environments."
                )
            if self.email_provider_mode == "http" and not self.email_http_endpoint.startswith(
                "https://"
            ):
                raise ValueError(
                    "EMAIL_HTTP_ENDPOINT must use HTTPS in staging and production environments."
                )
            if self.email_provider_mode == "smtp" and not (self.smtp_use_tls or self.smtp_starttls):
                raise ValueError(
                    "SMTP_USE_TLS or SMTP_STARTTLS must be enabled in staging and production."
                )
            if not self.sso_public_base_url.startswith("https://"):
                raise ValueError(
                    "SSO_PUBLIC_BASE_URL must use HTTPS in staging and production environments."
                )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
