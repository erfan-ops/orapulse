"""SQLite-backed integration tests for auth, CSRF and the target registry."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select

from orapulse.api.auth import CSRF_COOKIE_NAME, SESSION_COOKIE_NAME
from orapulse.core.config import Settings
from orapulse.core.passwords import hash_password, verify_password
from orapulse.core.secrets import decrypt_secret
from orapulse.db.session import SessionFactory
from orapulse.main import create_app
from orapulse.models import AuthSession, MonitoredTarget, User, UserRole
from orapulse.oracle.connections import TargetConnection, TargetConnectionManager

_ADMIN_PASSWORD = "test-only-admin-password-2026"
_TARGET_PASSWORD = "test-only-target-password-2026"
_UPDATED_TARGET_PASSWORD = "test-only-replacement-password-2026"


@dataclass(frozen=True, slots=True)
class ApiHarness:
    """An isolated API client and SQLite persistence layer; never connects to Oracle."""

    app: FastAPI
    client: TestClient
    engine: Engine
    sessions: SessionFactory
    settings: Settings


def _harness(
    monkeypatch: pytest.MonkeyPatch,
    api_test_db: tuple[Engine, SessionFactory],
    settings: Settings,
) -> ApiHarness:
    import orapulse.main as main_module

    engine, sessions = api_test_db
    monkeypatch.setattr(main_module, "create_central_engine", lambda _settings: engine)
    app = create_app(settings)
    return ApiHarness(app, TestClient(app), engine, sessions, settings)


@pytest.fixture
def bootstrapped_harness(
    monkeypatch: pytest.MonkeyPatch,
    api_test_db: tuple[Engine, SessionFactory],
    api_settings: Settings,
) -> ApiHarness:
    from cryptography.fernet import Fernet
    from pydantic import SecretStr

    settings = api_settings.model_copy(
        update={
            "target_encryption_key": Fernet.generate_key().decode("ascii"),
            "bootstrap_admin_username": "admin",
            "bootstrap_admin_password": SecretStr(_ADMIN_PASSWORD),
        }
    )
    return _harness(monkeypatch, api_test_db, settings)


@pytest.fixture
def running_admin_api(bootstrapped_harness: ApiHarness) -> Iterator[ApiHarness]:
    with bootstrapped_harness.client:
        yield bootstrapped_harness


def _login(
    harness: ApiHarness,
    *,
    username: str = "admin",
    password: str = _ADMIN_PASSWORD,
) -> tuple[str, str]:
    response = harness.client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["username"] == username
    assert "csrf_token" in body
    csrf_token = body["csrf_token"]
    session_token = harness.client.cookies.get(SESSION_COOKIE_NAME)
    assert session_token is not None
    assert harness.client.cookies.get(CSRF_COOKIE_NAME) == csrf_token
    return csrf_token, session_token


def _write_headers(csrf_token: str) -> dict[str, str]:
    return {"Origin": "http://testserver", "X-CSRF-Token": csrf_token}


def _add_viewer(harness: ApiHarness) -> None:
    with harness.sessions() as session:
        session.add(
            User(
                username="viewer",
                password_hash=hash_password("a-placeholder-password-for-viewer-test"),
                role=UserRole.VIEWER.value,
                active=True,
            )
        )
        session.commit()


def test_production_boots_with_no_credentials_after_admin_exists(
    monkeypatch: pytest.MonkeyPatch,
    api_test_db: tuple[Engine, SessionFactory],
    api_settings: Settings,
) -> None:
    from cryptography.fernet import Fernet

    production_key = Fernet.generate_key().decode("ascii")
    settings = Settings.model_validate(
        {
            "environment": "production",
            "database_url": (
                "oracle+oracledb://offline:offline-only@central.example.invalid:1521/"
                "?service_name=orapulse_test"
            ),
            "target_encryption_key": production_key,
            "session_cookie_secure": True,
            "cors_origins": ["https://orapulse.example.invalid"],
        }
    )
    harness = _harness(monkeypatch, api_test_db, settings)
    with harness.sessions() as session:
        session.add(
            User(
                username="existing-admin",
                password_hash=hash_password("existing-admin-password"),
                role=UserRole.ADMIN.value,
                active=True,
            )
        )
        session.commit()

    monkeypatch.setattr("orapulse.main.create_central_engine", lambda _settings: api_test_db[0])
    with harness.client:
        assert harness.client.get("/health/live").status_code == 200
        assert (
            harness.client.post(
                "/api/v1/auth/login",
                json={"username": "existing-admin", "password": "existing-admin-password"},
            ).status_code
            == 200
        )


def test_bootstrap_credentials_are_required_only_for_an_empty_user_table(
    monkeypatch: pytest.MonkeyPatch,
    api_test_db: tuple[Engine, SessionFactory],
    api_settings: Settings,
) -> None:
    import orapulse.main as main_module

    closed: list[bool] = []
    disposed: list[bool] = []

    class ManagerCloseSpy:
        def __init__(self, _settings: Settings) -> None:
            pass

        def close(self) -> None:
            closed.append(True)

    engine = api_test_db[0]
    original_dispose = engine.dispose

    def dispose_spy(*, close: bool = False) -> None:
        disposed.append(True)
        original_dispose(close=close)

    monkeypatch.setattr(engine, "dispose", dispose_spy)
    monkeypatch.setattr(main_module, "TargetConnectionManager", ManagerCloseSpy)
    harness = _harness(monkeypatch, api_test_db, api_settings)
    with (
        pytest.raises(RuntimeError, match="required while the user table is empty"),
        harness.client,
    ):
        pass

    assert closed == [True]
    assert disposed == [True]
    with harness.sessions() as session:
        assert session.scalar(select(User.id)) is None


def test_bootstrap_admin_is_hashed_and_created_once(running_admin_api: ApiHarness) -> None:
    with running_admin_api.sessions() as session:
        admin = session.scalar(select(User).where(User.username == "admin"))
        assert admin is not None
        original_hash = admin.password_hash
        assert admin.role == UserRole.ADMIN.value
        assert verify_password(_ADMIN_PASSWORD, original_hash)

    with running_admin_api.sessions() as session:
        from orapulse.api.auth import bootstrap_admin

        bootstrap_admin(session, running_admin_api.settings)
        session.commit()
        admin = session.scalar(select(User).where(User.username == "admin"))
        assert admin is not None
        assert admin.password_hash == original_hash
        assert session.scalar(select(User.id)) == admin.id


def test_login_me_and_logout_use_revocable_cookie_session(running_admin_api: ApiHarness) -> None:
    login_response = running_admin_api.client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": _ADMIN_PASSWORD},
    )
    assert login_response.status_code == 200
    csrf_token = login_response.json()["csrf_token"]
    session_token = running_admin_api.client.cookies.get(SESSION_COOKIE_NAME)
    assert session_token is not None
    response = running_admin_api.client.get("/api/v1/auth/me")

    assert response.status_code == 200
    assert response.json() == {
        "authenticated": True,
        "username": "admin",
        "role": "admin",
        "csrf_token": csrf_token,
    }
    assert session_token not in response.text

    login_cookies = login_response.headers.get_list("set-cookie")
    assert any(
        SESSION_COOKIE_NAME in cookie
        and "httponly" in cookie.casefold()
        and "samesite=strict" in cookie.casefold()
        for cookie in login_cookies
    )
    assert any(
        CSRF_COOKIE_NAME in cookie
        and "httponly" not in cookie.casefold()
        and "samesite=strict" in cookie.casefold()
        for cookie in login_cookies
    )

    with running_admin_api.sessions() as session:
        auth_session = session.scalar(select(AuthSession))
        assert auth_session is not None
        assert auth_session.token_hash == sha256(session_token.encode("utf-8")).hexdigest()
        assert session_token not in auth_session.token_hash

    running_admin_api.client.cookies.delete(CSRF_COOKIE_NAME)
    response = running_admin_api.client.get("/api/v1/auth/me")
    assert response.status_code == 200
    recovered_csrf = response.json()["csrf_token"]
    assert recovered_csrf and recovered_csrf != csrf_token
    assert session_token not in response.text
    recovery_cookies = response.headers.get_list("set-cookie")
    assert any(
        CSRF_COOKIE_NAME in cookie
        and "httponly" not in cookie.casefold()
        and "samesite=strict" in cookie.casefold()
        for cookie in recovery_cookies
    )
    with running_admin_api.sessions() as session:
        auth_session = session.scalar(select(AuthSession))
        assert auth_session is not None
        assert auth_session.csrf_hash == sha256(recovered_csrf.encode("utf-8")).hexdigest()

    response = running_admin_api.client.post(
        "/api/v1/auth/logout", headers=_write_headers(recovered_csrf)
    )
    assert response.status_code == 204
    assert running_admin_api.client.get("/api/v1/auth/me").status_code == 401
    with running_admin_api.sessions() as session:
        assert session.scalar(select(AuthSession.id)) is None


def test_login_rejects_invalid_credentials_without_creating_a_session(
    running_admin_api: ApiHarness,
) -> None:
    response = running_admin_api.client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "incorrect-test-password"},
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid username or password"}
    assert "incorrect-test-password" not in response.text
    with running_admin_api.sessions() as session:
        assert session.scalar(select(AuthSession.id)) is None


def test_csrf_rejects_missing_untrusted_and_mismatched_proofs(
    running_admin_api: ApiHarness,
) -> None:
    csrf_token, _ = _login(running_admin_api)

    missing_origin = running_admin_api.client.post(
        "/api/v1/auth/logout", headers={"X-CSRF-Token": csrf_token}
    )
    untrusted_origin = running_admin_api.client.post(
        "/api/v1/auth/logout",
        headers={"Origin": "https://attacker.example.invalid", "X-CSRF-Token": csrf_token},
    )
    mismatched_token = running_admin_api.client.post(
        "/api/v1/auth/logout", headers=_write_headers("not-the-session-csrf-token")
    )

    assert missing_origin.status_code == 403
    assert untrusted_origin.status_code == 403
    assert mismatched_token.status_code == 403
    assert running_admin_api.client.get("/api/v1/auth/me").status_code == 200


def test_inactive_and_expired_sessions_are_rejected(running_admin_api: ApiHarness) -> None:
    _login(running_admin_api)
    with running_admin_api.sessions() as session:
        admin = session.scalar(select(User).where(User.username == "admin"))
        auth_session = session.scalar(select(AuthSession))
        assert admin is not None and auth_session is not None
        admin.active = False
        auth_session.expires_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=1)
        session.commit()

    assert running_admin_api.client.get("/api/v1/auth/me").status_code == 401


def test_viewer_cannot_access_admin_target_registry(
    running_admin_api: ApiHarness,
) -> None:
    _add_viewer(running_admin_api)
    csrf_token, _ = _login(
        running_admin_api,
        username="viewer",
        password="a-placeholder-password-for-viewer-test",
    )

    assert running_admin_api.client.get("/api/v1/databases").status_code == 403
    response = running_admin_api.client.post(
        "/api/v1/databases",
        headers=_write_headers(csrf_token),
        json={
            "display_name": "Not allowed",
            "host": "db.example.invalid",
            "service_name": "testpdb",
            "username": "monitor",
            "password": _TARGET_PASSWORD,
        },
    )
    assert response.status_code == 403
    with running_admin_api.sessions() as session:
        assert session.scalar(select(MonitoredTarget.id)) is None


def test_admin_target_lifecycle_keeps_credentials_ciphertext_only(
    running_admin_api: ApiHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert running_admin_api.settings.target_encryption_key is not None
    csrf_token, _ = _login(running_admin_api)
    headers = _write_headers(csrf_token)
    payload = {
        "display_name": "Development",
        "host": "db.example.invalid",
        "service_name": "devpdb",
        "username": "monitor",
        "password": _TARGET_PASSWORD,
    }
    created = running_admin_api.client.post("/api/v1/databases", json=payload, headers=headers)

    assert created.status_code == 201
    duplicate = running_admin_api.client.post("/api/v1/databases", json=payload, headers=headers)
    assert duplicate.status_code == 409
    assert _TARGET_PASSWORD not in duplicate.text

    created_body = created.json()
    target_id = created_body["id"]
    assert created_body["has_credentials"] is True
    assert _TARGET_PASSWORD not in created.text
    assert "encrypted_password" not in created_body
    with running_admin_api.sessions() as session:
        target = session.get(MonitoredTarget, target_id)
        assert target is not None
        encrypted_password = target.encrypted_password
        assert encrypted_password != _TARGET_PASSWORD
        assert (
            decrypt_secret(
                encrypted_password, running_admin_api.settings.target_encryption_key
            ).get_secret_value()
            == _TARGET_PASSWORD
        )

    updated = running_admin_api.client.patch(
        f"/api/v1/databases/{target_id}",
        headers=headers,
        json={
            "display_name": "Development Updated",
            "host": "db2.example.invalid",
            "service_name": "devpdb",
            "username": "monitor",
        },
    )
    assert updated.status_code == 200
    assert updated.json()["display_name"] == "Development Updated"
    assert updated.json()["has_credentials"] is True
    with running_admin_api.sessions() as session:
        target = session.get(MonitoredTarget, target_id)
        assert target is not None
        encrypted_password = target.encrypted_password
        assert encrypted_password != _TARGET_PASSWORD
        assert (
            decrypt_secret(
                encrypted_password, running_admin_api.settings.target_encryption_key
            ).get_secret_value()
            == _TARGET_PASSWORD
        )

    replaced = running_admin_api.client.patch(
        f"/api/v1/databases/{target_id}",
        headers=headers,
        json={
            "display_name": "Development Updated",
            "host": "db2.example.invalid",
            "service_name": "devpdb",
            "username": "monitor",
            "password": _UPDATED_TARGET_PASSWORD,
        },
    )
    assert replaced.status_code == 200
    assert _UPDATED_TARGET_PASSWORD not in replaced.text
    with running_admin_api.sessions() as session:
        target = session.get(MonitoredTarget, target_id)
        assert target is not None
        replacement_ciphertext = target.encrypted_password
        assert replacement_ciphertext != encrypted_password
        assert (
            decrypt_secret(
                replacement_ciphertext, running_admin_api.settings.target_encryption_key
            ).get_secret_value()
            == _UPDATED_TARGET_PASSWORD
        )

    manager = cast(TargetConnectionManager, running_admin_api.app.state.target_manager)
    connection_test_targets: list[TargetConnection] = []

    def fake_connection_test(target: TargetConnection) -> dict[str, object]:
        connection_test_targets.append(target)
        return {
            "success": True,
            "latency_ms": 3.5,
            "database_name": "TESTDB",
            "service_name": "devpdb",
            "instance_name": "TESTDB1",
            "error_category": None,
        }

    monkeypatch.setattr(manager, "test_connection", fake_connection_test)
    rejected_test = running_admin_api.client.post(f"/api/v1/databases/{target_id}/test")
    assert rejected_test.status_code == 403
    assert connection_test_targets == []

    tested = running_admin_api.client.post(
        f"/api/v1/databases/{target_id}/test", headers=_write_headers(csrf_token)
    )
    assert tested.status_code == 200
    assert tested.json()["success"] is True
    assert connection_test_targets[0].encrypted_password == replacement_ciphertext
    assert "encrypted_password" not in tested.json()

    disposed: list[str] = []
    monkeypatch.setattr(manager, "dispose_target", disposed.append)
    deleted = running_admin_api.client.delete(f"/api/v1/databases/{target_id}", headers=headers)
    assert deleted.status_code == 204
    assert disposed == [target_id]
    with running_admin_api.sessions() as session:
        assert session.get(MonitoredTarget, target_id) is None
    assert (
        running_admin_api.client.post(
            f"/api/v1/databases/{target_id}/test", headers=_write_headers(csrf_token)
        ).status_code
        == 404
    )
    assert (
        running_admin_api.client.patch(
            f"/api/v1/databases/{target_id}",
            headers=_write_headers(csrf_token),
            json={
                "display_name": "Missing target",
                "host": "db.example.invalid",
                "service_name": "devpdb",
                "username": "monitor",
            },
        ).status_code
        == 404
    )
    assert (
        running_admin_api.client.delete(
            f"/api/v1/databases/{target_id}", headers=_write_headers(csrf_token)
        ).status_code
        == 404
    )


def test_sysdb_target_registration_is_rejected_without_local_opt_in(
    running_admin_api: ApiHarness,
) -> None:
    csrf_token, _ = _login(running_admin_api)
    response = running_admin_api.client.post(
        "/api/v1/databases",
        headers=_write_headers(csrf_token),
        json={
            "display_name": "SYS test target",
            "host": "db.example.invalid",
            "service_name": "testpdb",
            "username": "SYS",
            "password": _TARGET_PASSWORD,
            "authentication_mode": "sysdba",
        },
    )

    assert response.status_code == 422
    assert "development-only SYS configuration" in response.json()["detail"]
    assert _TARGET_PASSWORD not in response.text
    with running_admin_api.sessions() as session:
        assert session.scalar(select(MonitoredTarget.id)) is None


def test_request_validation_does_not_echo_submitted_target_password(
    running_admin_api: ApiHarness,
) -> None:
    csrf_token, _ = _login(running_admin_api)
    submitted_password = "test-only-password-that-must-not-echo"
    response = running_admin_api.client.post(
        "/api/v1/databases",
        headers=_write_headers(csrf_token),
        json={
            "display_name": "Malformed target",
            "host": "db.example.invalid",
            "port": "invalid-port",
            "service_name": "testpdb",
            "username": "monitor",
            "password": submitted_password,
        },
    )

    assert response.status_code == 422
    assert submitted_password not in response.text
    assert "input" not in response.json()["detail"][0]
