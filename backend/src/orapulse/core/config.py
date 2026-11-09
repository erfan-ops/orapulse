"""Validated application settings; secrets are masked in Pydantic representations."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from cryptography.fernet import Fernet
from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


class Settings(BaseSettings):
    """Deployment configuration shared by the API and standalone worker."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="ORAPULSE_",
        env_ignore_empty=True,
        extra="ignore",
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Keep dotenv configuration out of tests while preserving normal deployment precedence."""

        del cls
        if os.environ.get("ORAPULSE_TEST_ISOLATED") == "1":
            return init_settings, env_settings
        return init_settings, env_settings, dotenv_settings, file_secret_settings

    environment: Literal["development", "test", "production"] = "development"
    database_url: SecretStr | None = None
    target_encryption_key: SecretStr | None = None
    bootstrap_admin_username: str | None = None
    bootstrap_admin_password: SecretStr | None = None
    session_cookie_secure: bool = False
    session_ttl_seconds: int = Field(default=28800, ge=300, le=604800)
    allow_development_sysdba: bool = False
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)
    max_request_body_bytes: int = Field(default=65_536, ge=1_024, le=1_048_576)
    database_connect_timeout_seconds: float = Field(default=15.0, gt=0, le=60)
    database_call_timeout_ms: int = Field(default=30_000, ge=1_000, le=300_000)
    login_max_failures: int = Field(default=10, ge=1, le=100)
    login_failure_window_seconds: int = Field(default=900, ge=60, le=86_400)
    collector_identity_interval_seconds: int = Field(default=30, ge=5, le=3600)
    collector_sessions_interval_seconds: int = Field(default=15, ge=5, le=3600)
    collector_workload_interval_seconds: int = Field(default=20, ge=5, le=3600)
    collector_waits_interval_seconds: int = Field(default=45, ge=5, le=3600)
    collector_memory_interval_seconds: int = Field(default=60, ge=5, le=3600)
    collector_storage_interval_seconds: int = Field(default=300, ge=10, le=86_400)
    collector_top_sql_interval_seconds: int = Field(default=60, ge=10, le=3600)
    collector_jitter_seconds: float = Field(default=3.0, ge=0, le=60)
    collector_failure_backoff_base_seconds: int = Field(default=15, ge=1, le=900)
    collector_failure_backoff_max_seconds: int = Field(default=900, ge=1, le=3600)
    collector_concurrency: int = Field(default=12, ge=1, le=16)
    collector_lease_seconds: int = Field(default=60, ge=15, le=3600)
    collector_poll_interval_seconds: int = Field(default=1, ge=1, le=30)
    collector_max_rows: int = Field(default=100, ge=1, le=200)
    collector_sql_max_rows: int = Field(default=50, ge=1, le=100)
    collector_sql_text_enabled: bool = False
    collector_sql_text_max_chars: int = Field(default=1000, ge=50, le=1000)
    metrics_retention_days: int = Field(default=90, ge=7, le=3650)
    metrics_retention_batch_size: int = Field(default=1000, ge=1, le=5000)
    collector_alert_interval_seconds: int = Field(default=30, ge=5, le=3600)
    alert_cooldown_seconds: int = Field(default=300, ge=0, le=86_400)
    alert_hysteresis_percent: float = Field(default=5.0, ge=0, le=20)
    alert_tablespace_warning_percent: float = Field(default=80.0, gt=0, le=100)
    alert_tablespace_critical_percent: float = Field(default=90.0, gt=0, le=100)
    alert_cpu_warning_percent: float = Field(default=75.0, gt=0, le=100)
    alert_cpu_critical_percent: float = Field(default=90.0, gt=0, le=100)
    alert_session_warning_percent: float = Field(default=80.0, gt=0, le=100)
    alert_session_critical_percent: float = Field(default=90.0, gt=0, le=100)
    alert_blocking_seconds: int = Field(default=300, ge=0, le=86_400)
    alerts_retention_days: int = Field(default=180, ge=7, le=3650)

    @property
    def collector_intervals(self) -> dict[str, int]:
        """Return the configured cadence in seconds keyed by collector group name."""

        return {
            "identity": self.collector_identity_interval_seconds,
            "sessions": self.collector_sessions_interval_seconds,
            "workload": self.collector_workload_interval_seconds,
            "waits": self.collector_waits_interval_seconds,
            "memory": self.collector_memory_interval_seconds,
            "storage": self.collector_storage_interval_seconds,
            "top_sql": self.collector_top_sql_interval_seconds,
        }

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None

        try:
            parsed = make_url(value.get_secret_value())
        except ArgumentError:
            raise ValueError(
                "ORAPULSE_DATABASE_URL must be a valid Oracle SQLAlchemy URL"
            ) from None

        if (
            parsed.drivername != "oracle+oracledb"
            or not parsed.host
            or not parsed.username
            or not parsed.password
            or (parsed.query.get("service_name") is None and parsed.database is None)
        ):
            raise ValueError(
                "ORAPULSE_DATABASE_URL must be an Oracle SQLAlchemy URL "
                "with username, non-empty password, host, and service or SID"
            )
        if parsed.username.casefold() == "sys":
            raise ValueError("ORAPULSE_DATABASE_URL must use the application schema, never SYS")
        return value

    @field_validator("target_encryption_key")
    @classmethod
    def validate_target_encryption_key(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        try:
            Fernet(value.get_secret_value().encode("ascii"))
        except (ValueError, UnicodeEncodeError):
            raise ValueError("ORAPULSE_TARGET_ENCRYPTION_KEY must be a valid Fernet key") from None
        return value

    @field_validator("cors_origins")
    @classmethod
    def validate_cors_origins(cls, origins: list[str]) -> list[str]:
        for origin in origins:
            parsed = urlsplit(origin)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise ValueError("CORS origins must be absolute HTTP(S) origins")
            if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
                raise ValueError(
                    "CORS entries must be origins without paths, queries, or fragments"
                )
        return [origin.rstrip("/") for origin in origins]

    @model_validator(mode="after")
    def validate_security_configuration(self) -> Settings:
        if self.environment == "production":
            if self.database_url is None:
                raise ValueError("ORAPULSE_DATABASE_URL is required in production")
            if self.target_encryption_key is None:
                raise ValueError("ORAPULSE_TARGET_ENCRYPTION_KEY is required in production")
            if not self.session_cookie_secure:
                raise ValueError("ORAPULSE_SESSION_COOKIE_SECURE must be enabled in production")

        if (self.bootstrap_admin_username is None) != (self.bootstrap_admin_password is None):
            raise ValueError(
                "Bootstrap administrator username and password must be configured together"
            )
        if self.bootstrap_admin_username is not None:
            normalized_username = self.bootstrap_admin_username.strip()
            if not normalized_username or len(normalized_username) > 128:
                raise ValueError(
                    "Bootstrap administrator username length must be between 1 and 128"
                )
            self.bootstrap_admin_username = normalized_username
            if self.bootstrap_admin_password is None:
                raise ValueError("Bootstrap administrator password is required")
            password = self.bootstrap_admin_password.get_secret_value()
            if len(password) < 12 or len(password) > 1024:
                raise ValueError(
                    "Bootstrap administrator password length must be between 12 and 1024"
                )

        if self.environment == "production" and self.allow_development_sysdba:
            raise ValueError("Development SYSDBA targets cannot be enabled in production")

        for warning, critical, name in (
            (
                self.alert_tablespace_warning_percent,
                self.alert_tablespace_critical_percent,
                "tablespace",
            ),
            (self.alert_cpu_warning_percent, self.alert_cpu_critical_percent, "CPU"),
            (
                self.alert_session_warning_percent,
                self.alert_session_critical_percent,
                "session",
            ),
        ):
            if warning >= critical:
                raise ValueError(
                    f"Alert {name} warning threshold must be below its critical threshold"
                )
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Load immutable process configuration once; tests can construct Settings directly."""

    return Settings()
