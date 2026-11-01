"""Target registry operations with encrypted credentials and safe public DTOs."""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from orapulse.core.config import Settings
from orapulse.core.secrets import encrypt_secret
from orapulse.models.target import MonitoredTarget
from orapulse.oracle.connections import AuthenticationMode, TargetConnection


@dataclass(frozen=True, slots=True)
class TargetInput:
    """Validated fields used by create/update handlers; no target password repr."""

    display_name: str
    host: str
    port: int
    service_name: str
    username: str
    authentication_mode: AuthenticationMode
    password: str | None = None
    enabled: bool = True

    def __repr__(self) -> str:
        return (
            "TargetInput(display_name=<redacted>, host=<redacted>, port=<redacted>, "
            "service_name=<redacted>, username=<redacted>, authentication_mode=<redacted>, "
            f"password={'<provided>' if self.password is not None else '<omitted>'})"
        )


class TargetNameConflict(ValueError):
    """Raised when a display name already belongs to another registered target."""


def safe_target_dto(target: MonitoredTarget) -> dict[str, object]:
    """Return only public-safe connection metadata and the credential-presence flag."""

    return {
        "id": target.id,
        "display_name": target.display_name,
        "host": target.host,
        "port": target.port,
        "service_name": target.service_name,
        "username": target.username,
        "authentication_mode": target.authentication_mode,
        "enabled": target.enabled,
        "has_credentials": bool(target.encrypted_password),
    }


def _normalise_input(data: TargetInput, settings: Settings) -> TargetInput:
    display_name = data.display_name.strip()
    if (
        not display_name
        or len(display_name) > 128
        or any(not char.isprintable() for char in display_name)
    ):
        raise ValueError("Target display name must contain between 1 and 128 printable characters")
    if not 1 <= data.port <= 65535:
        raise ValueError("Target port must be between 1 and 65535")
    if data.authentication_mode is AuthenticationMode.SYSDBA:
        if (
            settings.environment != "development"
            or not settings.allow_development_sysdba
            or data.username.casefold() != "sys"
        ):
            raise ValueError("SYSDBA targets require explicit development-only SYS configuration")
    elif data.username.casefold() == "sys":
        raise ValueError("SYS targets require explicit SYSDBA authentication")
    if not data.host or len(data.host) > 253 or any(char in data.host for char in "@/?#\\"):
        raise ValueError("Target host is invalid")
    try:
        ipaddress.ip_address(data.host)
    except ValueError:
        labels = data.host.rstrip(".").split(".")
        if not all(
            re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
            for label in labels
        ):
            raise ValueError("Target host is invalid") from None
    if data.password is not None and not data.password:
        raise ValueError("Target credential cannot be empty")
    if not data.username.strip() or len(data.username) > 128:
        raise ValueError("Target username must contain between 1 and 128 characters")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", data.service_name):
        raise ValueError("Target service name contains unsupported characters")
    return TargetInput(
        display_name=display_name,
        host=data.host,
        port=data.port,
        service_name=data.service_name,
        username=data.username.strip(),
        authentication_mode=data.authentication_mode,
        password=data.password,
        enabled=data.enabled,
    )


def _check_name(session: Session, display_name: str, excluding_id: str | None = None) -> None:
    existing = session.scalar(
        select(MonitoredTarget).where(MonitoredTarget.display_name == display_name)
    )
    if existing is not None and existing.id != excluding_id:
        raise TargetNameConflict("A target with this display name already exists")


def create_target(session: Session, data: TargetInput, settings: Settings) -> MonitoredTarget:
    """Create a target with encrypted credentials, committing no secret response."""

    validated = _normalise_input(data, settings)
    if validated.password is None:
        raise ValueError("Target password is required when creating a target")
    _check_name(session, validated.display_name)
    encrypted = encrypt_secret(validated.password, settings.target_encryption_key)
    now = datetime.now(UTC).replace(tzinfo=None)
    target = MonitoredTarget(
        display_name=validated.display_name,
        host=validated.host,
        port=validated.port,
        service_name=validated.service_name,
        username=validated.username,
        encrypted_password=encrypted,
        authentication_mode=validated.authentication_mode.value,
        enabled=validated.enabled,
        created_at=now,
        updated_at=now,
    )
    session.add(target)
    session.flush()
    return target


def update_target(
    session: Session,
    target: MonitoredTarget,
    data: TargetInput,
    settings: Settings,
) -> MonitoredTarget:
    """Update metadata while preserving the stored password when omitted."""

    validated = _normalise_input(data, settings)
    _check_name(session, validated.display_name, excluding_id=target.id)
    target.display_name = validated.display_name
    target.host = validated.host
    target.port = validated.port
    target.service_name = validated.service_name
    target.username = validated.username
    target.authentication_mode = validated.authentication_mode.value
    target.enabled = validated.enabled
    if validated.password is not None:
        target.encrypted_password = encrypt_secret(
            validated.password, settings.target_encryption_key
        )
    target.updated_at = datetime.now(UTC).replace(tzinfo=None)
    session.flush()
    return target


def to_connection(target: MonitoredTarget) -> TargetConnection:
    """Adapt a stored target to a ciphertext-only connection object."""

    return TargetConnection(
        target_id=target.id,
        host=target.host,
        port=target.port,
        service_name=target.service_name,
        username=target.username,
        encrypted_password=target.encrypted_password,
        authentication_mode=AuthenticationMode(target.authentication_mode),
    )
