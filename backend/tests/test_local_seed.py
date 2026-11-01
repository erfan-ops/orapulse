"""Tests for the explicit development-only, local target seed mechanism."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr
from sqlalchemy import select

from orapulse.core.config import Settings
from orapulse.core.passwords import hash_password
from orapulse.db.session import SessionFactory
from orapulse.local_seed import (
    LOCAL_SEED_FILE,
    LocalSeedError,
    import_local_targets,
    load_local_targets,
    run_local_seed,
)
from orapulse.models.target import MonitoredTarget
from orapulse.models.user import User, UserRole
from orapulse.schemas.targets import TargetCreate


def _settings(*, environment: str = "development") -> Settings:
    return Settings.model_validate(
        {
            "environment": environment,
            "target_encryption_key": Fernet.generate_key().decode("ascii"),
        }
    )


def _target(name: str, password: str = "synthetic-local-seed-password") -> dict[str, Any]:
    return {
        "display_name": name,
        "host": "db.example.invalid",
        "port": 1521,
        "service_name": "devpdb",
        "username": "monitor",
        "password": password,
    }


def _requests(name: str = "Development") -> list[TargetCreate]:
    return [TargetCreate.model_validate(_target(name))]


def test_local_seed_loads_only_the_ignored_default_path(tmp_path: Path) -> None:
    outside = tmp_path / "targets.json"
    outside.write_text(json.dumps([_target("Development")]), encoding="utf-8")

    with pytest.raises(LocalSeedError, match="ignored .secrets/targets.json"):
        load_local_targets(outside)
    assert LOCAL_SEED_FILE.as_posix().endswith("backend/.secrets/targets.json")


def test_local_seed_validates_and_redacts_password_from_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed_file = tmp_path / "targets.json"
    monkeypatch.setattr("orapulse.local_seed.LOCAL_SEED_FILE", seed_file)
    password = "synthetic-seed-secret-that-must-not-leak"
    seed_file.write_text(
        json.dumps([_target("Development", password) | {"unknown": "no"}]), encoding="utf-8"
    )
    if os.name != "nt":
        seed_file.chmod(0o600)

    with pytest.raises(LocalSeedError) as error:
        load_local_targets()
    assert password not in str(error.value)


def test_local_seed_rejects_symlink_and_duplicate_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed_file = tmp_path / "targets.json"
    monkeypatch.setattr("orapulse.local_seed.LOCAL_SEED_FILE", seed_file)
    seed_file.write_text(
        json.dumps([_target("Development"), _target("development")]), encoding="utf-8"
    )
    if os.name != "nt":
        seed_file.chmod(0o600)
    with pytest.raises(LocalSeedError, match="duplicate display names"):
        load_local_targets()

    actual_file = tmp_path / "actual.json"
    actual_file.write_text(json.dumps([_target("Development")]), encoding="utf-8")
    if os.name != "nt":
        actual_file.chmod(0o600)
    seed_file.unlink()
    try:
        seed_file.symlink_to(actual_file)
    except OSError:
        pytest.skip("Symlinks are not available for this test user")
    with pytest.raises(LocalSeedError, match="symbolic link"):
        load_local_targets()


def test_import_local_targets_encrypts_password_and_never_overwrites(
    api_test_db: tuple[Any, SessionFactory],
) -> None:
    _, sessions = api_test_db
    targets = _requests()
    settings = _settings()
    with sessions() as session:
        session.add(
            User(
                username="seed-admin",
                password_hash=hash_password("synthetic-seed-admin-password"),
                role=UserRole.ADMIN.value,
                active=True,
            )
        )
        session.commit()
        first_result = import_local_targets(session, targets, settings)
        session.commit()
        target = session.scalar(select(MonitoredTarget))
        assert target is not None
        original_ciphertext = target.encrypted_password
        assert original_ciphertext != "synthetic-local-seed-password"
        assert first_result == (1, 0)

        second_result = import_local_targets(session, _requests(), settings)
        session.commit()
        unchanged = session.scalar(
            select(MonitoredTarget).where(MonitoredTarget.display_name == "Development")
        )
        assert unchanged is not None
        assert unchanged.encrypted_password == original_ciphertext
        assert second_result == (0, 1)


def test_local_seed_fails_closed_without_explicit_confirmation() -> None:
    with pytest.raises(LocalSeedError, match="--confirm-local-development"):
        run_local_seed(confirmed=False)


def test_local_seed_refuses_production_settings(api_test_db: tuple[Any, SessionFactory]) -> None:
    _, sessions = api_test_db
    settings = Settings.model_validate(
        {
            "environment": "production",
            "database_url": (
                "oracle+oracledb://offline:offline-only@central.example.invalid:1521/"
                "?service_name=orapulse_test"
            ),
            "target_encryption_key": Fernet.generate_key().decode("ascii"),
            "session_cookie_secure": True,
            "cors_origins": ["https://orapulse.example.invalid"],
        }
    )
    with sessions() as session, pytest.raises(LocalSeedError, match="restricted to development"):
        import_local_targets(session, _requests(), settings)


def test_seed_password_is_secret() -> None:
    request = _requests()[0]
    assert isinstance(request.password, SecretStr)
    assert "synthetic-local-seed-password" not in repr(request)
