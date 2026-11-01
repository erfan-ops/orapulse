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
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Load immutable process configuration once; tests can construct Settings directly."""

    return Settings()
