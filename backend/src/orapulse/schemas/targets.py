"""Secret-safe target registry request and response contracts."""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

from orapulse.oracle.connections import AuthenticationMode


class TargetCreate(BaseModel):
    """Administrator target registration request; secret omitted from repr."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    display_name: str = Field(min_length=1, max_length=128)
    host: str = Field(min_length=1, max_length=253)
    port: int = Field(default=1521, ge=1, le=65535)
    service_name: str = Field(min_length=1, max_length=128)
    username: str = Field(min_length=1, max_length=128)
    password: SecretStr = Field(repr=False)
    authentication_mode: AuthenticationMode = AuthenticationMode.PASSWORD
    enabled: bool = True

    @field_validator("service_name")
    @classmethod
    def service_name_syntax(cls, value: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", value):
            raise ValueError("Service name contains unsupported characters")
        return value

    @model_validator(mode="after")
    def require_explicit_sysdba(self) -> TargetCreate:
        if (
            self.username.casefold() == "sys"
            and self.authentication_mode is not AuthenticationMode.SYSDBA
        ):
            raise ValueError("SYS targets require explicit SYSDBA authentication")
        if (
            self.authentication_mode is AuthenticationMode.SYSDBA
            and self.username.casefold() != "sys"
        ):
            raise ValueError("SYSDBA authentication requires the SYS username")
        return self


class TargetUpdate(BaseModel):
    """Metadata update: omitted password deliberately preserves its ciphertext."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    display_name: str = Field(min_length=1, max_length=128)
    host: str = Field(min_length=1, max_length=253)
    port: int = Field(default=1521, ge=1, le=65535)
    service_name: str = Field(min_length=1, max_length=128)
    username: str = Field(min_length=1, max_length=128)
    password: SecretStr | None = Field(default=None, repr=False)
    authentication_mode: AuthenticationMode = AuthenticationMode.PASSWORD
    enabled: bool = True

    @model_validator(mode="after")
    def require_explicit_sysdba(self) -> TargetUpdate:
        if (
            self.username.casefold() == "sys"
            and self.authentication_mode is not AuthenticationMode.SYSDBA
        ):
            raise ValueError("SYS targets require explicit SYSDBA authentication")
        if (
            self.authentication_mode is AuthenticationMode.SYSDBA
            and self.username.casefold() != "sys"
        ):
            raise ValueError("SYSDBA authentication requires the SYS username")
        return self


class TargetResponse(BaseModel):
    """Public target metadata; never includes passwords or ciphertext."""

    model_config = ConfigDict(extra="forbid")

    id: str
    display_name: str
    host: str
    port: int
    service_name: str
    username: str
    authentication_mode: AuthenticationMode
    enabled: bool
    has_credentials: bool


class TargetConnectionTestResponse(BaseModel):
    """Safe connection-test result with categorical error, not Oracle details."""

    model_config = ConfigDict(extra="forbid")

    success: bool
    latency_ms: float | None = None
    database_name: str | None = None
    service_name: str | None = None
    instance_name: str | None = None
    error_category: str | None = None
