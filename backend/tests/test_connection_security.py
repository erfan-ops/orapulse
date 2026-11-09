"""Unit coverage for secret encryption, Oracle target access and auth security."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from typing import cast

import oracledb
import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr, ValidationError
from sqlalchemy.dialects import oracle
from sqlalchemy.types import TIMESTAMP, Integer

from orapulse.api.auth import _sha256, _utc_naive
from orapulse.core.config import Settings
from orapulse.core.passwords import hash_password, password_needs_rehash, verify_password
from orapulse.core.secrets import (
    SecretConfigurationError,
    SecretDecryptionError,
    decrypt_secret,
    encrypt_secret,
)
from orapulse.db.types import OracleBoolean
from orapulse.models import AuthSession, MonitoredTarget, User
from orapulse.oracle.connections import (
    AuthenticationMode,
    TargetConnection,
    TargetConnectionManager,
    build_connect_args,
    build_oracle_url,
)
from orapulse.schemas.targets import TargetCreate, TargetUpdate
from orapulse.services.targets import TargetInput, safe_target_dto


@pytest.fixture
def encryption_key() -> SecretStr:
    return SecretStr(Fernet.generate_key().decode("ascii"))


def _target(
    encrypted_password: str = "encrypted-placeholder",
    username: str = "monitor",
    authentication_mode: AuthenticationMode = AuthenticationMode.PASSWORD,
) -> TargetConnection:
    return TargetConnection(
        target_id="target-1",
        host="127.0.0.1",
        port=1521,
        service_name="orclpdb",
        username=username,
        encrypted_password=encrypted_password,
        authentication_mode=authentication_mode,
    )


def test_encryption_round_trip_and_misconfiguration(encryption_key: SecretStr) -> None:
    ciphertext = encrypt_secret("password-+/@:#", encryption_key)

    assert "password" not in ciphertext
    assert decrypt_secret(ciphertext, encryption_key).get_secret_value() == "password-+/@:#"
    with pytest.raises(SecretDecryptionError, match="could not be decrypted"):
        decrypt_secret(ciphertext, Fernet.generate_key().decode("ascii"))
    with pytest.raises(SecretConfigurationError, match="not configured"):
        decrypt_secret(ciphertext, None)
    with pytest.raises(SecretConfigurationError, match="misconfigured"):
        encrypt_secret("secret", "not-a-fernet-key")


def test_settings_validate_url_sys_identity_and_encryption_key() -> None:
    with pytest.raises(ValidationError, match="never SYS"):
        Settings.model_validate(
            {
                "database_url": "oracle+oracledb://sys:password@db.example.invalid:1521/"
                "?service_name=orclpdb",
                "session_cookie_secure": False,
            }
        )
    with pytest.raises(ValidationError, match="valid Fernet key"):
        Settings.model_validate(
            {"target_encryption_key": "invalid-key", "session_cookie_secure": False}
        )
    settings = Settings.model_validate({})
    assert settings.session_cookie_secure is False


def test_production_settings_allow_bootstrap_credentials_to_be_removed(
    encryption_key: SecretStr,
) -> None:
    required = {
        "environment": "production",
        "database_url": "oracle+oracledb://orapulse:encoded%3Asecret@db.example.invalid:1521/"
        "?service_name=orclpdb",
        "target_encryption_key": encryption_key,
        "session_cookie_secure": True,
    }
    settings = Settings.model_validate(required)

    assert settings.environment == "production"
    assert settings.bootstrap_admin_username is None
    assert settings.bootstrap_admin_password is None
    with pytest.raises(ValidationError, match="TARGET_ENCRYPTION_KEY is required"):
        Settings.model_validate(
            {key: value for key, value in required.items() if key != "target_encryption_key"}
        )
    with pytest.raises(ValidationError, match="configured together"):
        Settings.model_validate({**required, "bootstrap_admin_username": "first-admin"})


def test_password_hash_is_argon2_and_verification_is_safe() -> None:
    hashed = hash_password("a-long-strong-password")

    assert hashed.startswith("$argon2id$")
    assert verify_password("a-long-strong-password", hashed)
    assert not verify_password("incorrect-password", hashed)
    assert not verify_password("x", "not-an-argon2-hash")
    assert password_needs_rehash("not-an-argon2-hash")
    with pytest.raises(ValueError, match="between 12 and 1024"):
        hash_password("short")


def test_oracle_url_escapes_credentials_and_never_exposes_ciphertext() -> None:
    target = _target()
    password = "slash/@:?# % unicode-ø"
    url = build_oracle_url(target, password)
    rendered = url.render_as_string(hide_password=False)
    hidden = url.render_as_string(hide_password=True)

    assert url.password == password
    assert password not in rendered
    assert "unicode" not in hidden
    assert password not in hidden
    assert target.encrypted_password not in rendered
    assert "service_name=orclpdb" in rendered


def test_sysdbs_mode_requires_explicit_sys_user_and_adds_driver_flag() -> None:
    sys_target = _target(username="SYS", authentication_mode=AuthenticationMode.SYSDBA)
    args = build_connect_args(sys_target, "safe-placeholder")

    assert args["mode"] == oracledb.AUTH_MODE_SYSDBA
    assert args["tcp_connect_timeout"] == 15.0
    assert args["events"] is False
    with pytest.raises(ValueError, match="explicit SYSDBA"):
        build_connect_args(_target(username="SYS"), "safe-placeholder")
    with pytest.raises(ValueError, match="only for the explicit SYS user"):
        build_connect_args(
            _target(authentication_mode=AuthenticationMode.SYSDBA), "safe-placeholder"
        )
    with pytest.raises(ValueError, match="timeout"):
        build_connect_args(_target(), "safe-placeholder", connect_timeout=45)


def test_connection_manager_refuses_sysdbs_outside_local_opt_in(
    encryption_key: SecretStr,
) -> None:
    password = encrypt_secret("no-live-network", encryption_key)
    target = _target(password, username="SYS", authentication_mode=AuthenticationMode.SYSDBA)
    manager = TargetConnectionManager(
        Settings.model_validate(
            {"target_encryption_key": encryption_key, "session_cookie_secure": False}
        )
    )

    with pytest.raises(ValueError, match="disabled"):
        manager._create_engine(target)
    manager.close()


def test_connection_manager_keeps_target_engines_bounded_and_disposes(
    encryption_key: SecretStr,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    password = encrypt_secret("unit-test-secret", encryption_key)
    target = _target(password)
    created: list[FakeEngine] = []

    class FakeEngine:
        def __init__(self) -> None:
            self.disposed = False

        def dispose(self) -> None:
            self.disposed = True

    def fake_create(target_arg: TargetConnection) -> FakeEngine:
        assert target_arg.target_id == target.target_id
        engine = FakeEngine()
        created.append(engine)
        return engine

    manager = TargetConnectionManager(
        Settings.model_validate(
            {"target_encryption_key": encryption_key, "session_cookie_secure": False}
        ),
        max_targets=1,
    )
    monkeypatch.setattr(manager, "_create_engine", fake_create)

    first = manager._target(target)
    assert manager._target(target) is first
    updated = replace(target, host="db.example.invalid")
    second = manager._target(updated)
    assert second is not first
    assert created[0].disposed
    with pytest.raises(RuntimeError, match="limit reached"):
        manager._target(replace(target, target_id="target-2"))
    manager.close()
    assert created[1].disposed
    with pytest.raises(RuntimeError, match="manager is closed"):
        manager._target(target)


def test_session_tables_use_plain_timestamp_columns_and_safe_dtos() -> None:
    expires_at_type = cast(TIMESTAMP, AuthSession.__table__.c.expires_at.type)
    session_created_type = cast(TIMESTAMP, AuthSession.__table__.c.created_at.type)
    target_created_type = cast(TIMESTAMP, MonitoredTarget.__table__.c.created_at.type)
    active_type = cast(OracleBoolean, User.__table__.c.active.type)
    enabled_type = cast(OracleBoolean, MonitoredTarget.__table__.c.enabled.type)
    assert active_type.process_bind_param(True, oracle.dialect()) == 1
    assert active_type.process_bind_param(False, oracle.dialect()) == 0
    assert active_type.process_result_value(1, oracle.dialect()) is True
    assert active_type.process_result_value(0, oracle.dialect()) is False
    assert enabled_type.process_bind_param(True, oracle.dialect()) == 1
    assert expires_at_type.timezone is False
    assert session_created_type.timezone is False
    assert target_created_type.timezone is False

    target = MonitoredTarget(
        id="target-id",
        display_name="Development",
        host="localhost",
        port=1521,
        service_name="orclpdb",
        username="monitor",
        encrypted_password="encrypted-do-not-return",
        authentication_mode=AuthenticationMode.PASSWORD.value,
        enabled=True,
        created_at=datetime.now(UTC).replace(tzinfo=None),
        updated_at=datetime.now(UTC).replace(tzinfo=None),
    )
    dto = safe_target_dto(target)
    assert dto["has_credentials"] is True
    assert "encrypted_password" not in dto
    assert "encrypted-do-not-return" not in repr(dto)


def test_utc_session_hash_is_deterministic_and_naive() -> None:
    aware = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)
    naive = _utc_naive(aware)

    assert naive.tzinfo is None
    assert _sha256("opaque-token") == _sha256("opaque-token")
    assert _sha256("opaque-token") != _sha256("other-token")


def test_admin_target_schemas_mask_password_and_require_sys_mode() -> None:
    create = TargetCreate(
        display_name="Development",
        host="db.example.invalid",
        service_name="devpdb",
        username="monitor",
        password=SecretStr("never-print-me"),
    )
    assert "never-print-me" not in repr(create)
    with pytest.raises(ValidationError, match="explicit SYSDBA"):
        TargetCreate(
            display_name="SYS target",
            host="db.example.invalid",
            service_name="devpdb",
            username="SYS",
            password=SecretStr("password-not-shown"),
        )
    update = TargetUpdate(
        display_name="Development",
        host="db.example.invalid",
        service_name="devpdb",
        username="monitor",
    )
    assert update.password is None


def test_settings_repr_and_sqlalchemy_oracle_ddl_are_safe() -> None:
    key = Fernet.generate_key().decode("ascii")
    settings = Settings.model_validate(
        {"target_encryption_key": key, "session_cookie_secure": False}
    )
    assert key not in repr(settings)

    expires_at_type = cast(TIMESTAMP, AuthSession.__table__.c.expires_at.type)
    compiled = str(expires_at_type.compile(dialect=oracle.dialect()))
    assert compiled == "TIMESTAMP"

    active_ddl = str(cast(Integer, User.__table__.c.active.type).compile(dialect=oracle.dialect()))
    enabled_ddl = str(
        cast(Integer, MonitoredTarget.__table__.c.enabled.type).compile(dialect=oracle.dialect())
    )
    assert active_ddl == enabled_ddl == "INTEGER"


def test_target_input_repr_does_not_include_credentials() -> None:
    value = TargetInput(
        display_name="test",
        host="db.example.invalid",
        port=1521,
        service_name="testpdb",
        username="monitor",
        authentication_mode=AuthenticationMode.PASSWORD,
        password="password-must-not-leak",
    )

    assert "password-must-not-leak" not in repr(value)
    assert "<provided>" in repr(value)
