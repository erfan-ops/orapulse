"""Explicit one-shot import of local-only development Oracle target definitions."""

from __future__ import annotations

import argparse
import json
import logging
import os
import stat
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from orapulse.core.config import Settings, get_settings
from orapulse.db.session import create_central_engine
from orapulse.models.target import MonitoredTarget
from orapulse.models.user import User, UserRole
from orapulse.schemas.targets import TargetCreate
from orapulse.services.targets import TargetInput, TargetNameConflict, create_target

log = logging.getLogger(__name__)
LOCAL_SEED_FILE = Path(__file__).resolve().parents[2] / ".secrets" / "targets.json"
MAX_SEED_FILE_BYTES = 256 * 1024


class LocalSeedError(ValueError):
    """Safe operator-facing local seed error without submitted values."""


def load_local_targets(path: Path | None = None) -> list[TargetCreate]:
    """Parse and validate seed data without returning any submitted secret in errors."""

    path = LOCAL_SEED_FILE if path is None else path
    if path != LOCAL_SEED_FILE:
        raise LocalSeedError(
            "Local target seed path must use the ignored .secrets/targets.json file"
        )
    if path.is_symlink():
        raise LocalSeedError("The local target seed file must not be a symbolic link")
    try:
        with path.open("rb") as seed_handle:
            if os.name != "nt":
                file_stat = os.fstat(seed_handle.fileno())
                if stat.S_IMODE(file_stat.st_mode) & 0o077:
                    raise LocalSeedError(
                        "The local target seed file permissions must be owner-only"
                    )
            file_stat = os.fstat(seed_handle.fileno())
            if not stat.S_ISREG(file_stat.st_mode) or file_stat.st_size > MAX_SEED_FILE_BYTES:
                raise LocalSeedError("The local target seed file is not a small regular file")
            encoded_contents = seed_handle.read(MAX_SEED_FILE_BYTES + 1)
    except LocalSeedError:
        raise
    except OSError:
        raise LocalSeedError("The local target seed file is unavailable") from None
    if len(encoded_contents) > MAX_SEED_FILE_BYTES:
        raise LocalSeedError("The local target seed file exceeds the size limit")
    try:
        contents = encoded_contents.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise LocalSeedError("The local target seed file is not valid UTF-8 JSON") from None
    try:
        data = json.loads(contents)
    except json.JSONDecodeError:
        raise LocalSeedError("The local target seed file is not valid UTF-8 JSON") from None
    if not isinstance(data, list) or not data:
        raise LocalSeedError("The local target seed file must contain a non-empty JSON array")

    targets: list[TargetCreate] = []
    seen_names: set[str] = set()
    for item in data:
        if not isinstance(item, dict):
            raise LocalSeedError("Each local target seed entry must be a JSON object")
        try:
            target = TargetCreate.model_validate(item)
        except ValidationError:
            raise LocalSeedError("A local target seed entry has invalid fields") from None
        normalized_name = target.display_name.casefold()
        if normalized_name in seen_names:
            raise LocalSeedError("The local target seed contains duplicate display names")
        seen_names.add(normalized_name)
        targets.append(target)
    return targets


def import_local_targets(
    session: Session,
    targets: list[TargetCreate],
    settings: Settings,
) -> tuple[int, int]:
    """Insert missing target names atomically; existing names are never overwritten."""

    if settings.environment != "development":
        raise LocalSeedError("Local target seeding is restricted to development")
    if settings.target_encryption_key is None:
        raise LocalSeedError("A target encryption key is required before local seeding")
    admin_exists = session.scalar(
        select(User.id)
        .where(User.role == UserRole.ADMIN.value, User.active == True)  # noqa: E712
        .limit(1)
    )
    if admin_exists is None:
        raise LocalSeedError("Bootstrap an active OraPulse administrator before local seeding")

    existing_names = set(session.scalars(select(MonitoredTarget.display_name)).all())
    created = 0
    skipped = 0
    for target in targets:
        if target.display_name in existing_names:
            skipped += 1
            continue
        data = TargetInput(
            display_name=target.display_name,
            host=target.host,
            port=target.port,
            service_name=target.service_name,
            username=target.username,
            authentication_mode=target.authentication_mode,
            password=target.password.get_secret_value(),
            enabled=target.enabled,
        )
        try:
            create_target(session, data, settings)
        except (TargetNameConflict, ValueError):
            raise LocalSeedError(
                "A local target seed entry conflicts with registry policy"
            ) from None
        existing_names.add(target.display_name)
        created += 1
    return created, skipped


def run_local_seed(*, confirmed: bool) -> tuple[int, int]:
    """Load the ignored local file and write target definitions to central OraPulse storage."""

    if not confirmed:
        raise LocalSeedError("Pass --confirm-local-development to explicitly run this operation")
    settings = get_settings()
    if settings.environment != "development":
        raise LocalSeedError("Local target seeding is restricted to development")
    if settings.database_url is None:
        raise LocalSeedError("The central application database is not configured")
    targets = load_local_targets()
    engine = create_central_engine(settings)
    try:
        with Session(engine) as session, session.begin():
            result = import_local_targets(session, targets, settings)
        return result
    finally:
        engine.dispose()


def main() -> None:
    """Run the explicit local-only target bootstrap CLI."""

    parser = argparse.ArgumentParser(
        prog="orapulse-seed-targets",
        description="Import local development target definitions into the OraPulse registry.",
    )
    parser.add_argument(
        "--confirm-local-development",
        action="store_true",
        help=(
            "confirm development-only insertion of target definitions into central OraPulse storage"
        ),
    )
    args = parser.parse_args()
    try:
        created, skipped = run_local_seed(confirmed=args.confirm_local_development)
    except LocalSeedError as error:
        parser.exit(2, f"orapulse-seed-targets: {error}\n")
    except (SQLAlchemyError, OSError, RuntimeError, ValueError) as error:
        log.error(
            "Local target seed failed",
            extra={"error_type": type(error).__name__},
        )
        parser.exit(1, "orapulse-seed-targets: import failed; details are suppressed\n")
    except Exception as error:
        log.error(
            "Unexpected local target seed failure",
            extra={"error_type": type(error).__name__},
        )
        parser.exit(1, "orapulse-seed-targets: import failed; details are suppressed\n")
    parser.exit(
        0,
        f"Local target seed complete: {created} added, {skipped} already registered.\n",
    )


if __name__ == "__main__":
    main()
