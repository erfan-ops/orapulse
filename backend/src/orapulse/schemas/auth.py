"""Explicit, secret-safe request and response contracts for authentication."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from orapulse.models.user import UserRole


class LoginRequest(BaseModel):
    """Username/password login; the password is masked in representations."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    username: str = Field(min_length=1, max_length=128)
    password: SecretStr = Field(repr=False)


class AuthenticatedUser(BaseModel):
    """Safe authenticated-user DTO with an optional CSRF token for browser memory."""

    model_config = ConfigDict(extra="forbid")

    authenticated: bool = True
    username: str
    role: UserRole
    csrf_token: str | None = None
