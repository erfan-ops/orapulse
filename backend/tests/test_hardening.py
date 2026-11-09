"""Release-hardening tests: request limits, login throttling, and bounded engines."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, select
from starlette.requests import Request

import orapulse.api.auth as auth_module
import orapulse.db.session as session_module
from orapulse.core.config import Settings
from orapulse.core.rate_limit import LoginThrottle
from orapulse.db.session import SessionFactory, create_central_engine
from orapulse.main import _body_size_error, create_app
from orapulse.models import AuthSession, MonitoredTarget, User

_ADMIN_PASSWORD = "test-only-hardening-password-2026"


class _Clock:
    def __init__(self) -> None:
        self.now = 1_000.0

    def __call__(self) -> float:
        return self.now


def test_login_throttle_blocks_then_expires_and_clears() -> None:
    clock = _Clock()
    throttle = LoginThrottle(max_failures=2, window_seconds=60, clock=clock)

    assert throttle.retry_after("127.0.0.1", "admin") is None
    throttle.record_failure("127.0.0.1", "admin")
    assert throttle.retry_after("127.0.0.1", "admin") is None
    throttle.record_failure("127.0.0.1", "admin")
    assert throttle.retry_after("127.0.0.1", "admin") == 60

    clock.now += 59
    assert throttle.retry_after("127.0.0.1", "admin") == 1
    clock.now += 1
    assert throttle.retry_after("127.0.0.1", "admin") is None

    throttle.record_failure("127.0.0.1", "admin")
    throttle.record_success("127.0.0.1", "admin")
    assert throttle.retry_after("127.0.0.1", "admin") is None
    # Usernames are isolated per client, so one account cannot lock out another.
    throttle.record_failure("127.0.0.1", "admin")
    throttle.record_failure("127.0.0.1", "admin")
    assert throttle.retry_after("127.0.0.1", "admin") is not None
    assert throttle.retry_after("127.0.0.1", "viewer") is None
    assert throttle.retry_after("10.0.0.9", "admin") is None


def test_login_throttle_bounds_tracked_entries() -> None:
    clock = _Clock()
    throttle = LoginThrottle(max_failures=1, window_seconds=60, max_entries=2, clock=clock)

    for index in range(5):
        throttle.record_failure(f"10.0.0.{index}", "admin")

    assert len(throttle._entries) == 2


def test_request_body_limits_reject_oversized_and_chunked_bodies() -> None:
    oversized = Request(
        {
            "type": "http",
            "method": "POST",
            "headers": [(b"content-length", b"2048")],
        }
    )
    response = _body_size_error(oversized, 1024)
    assert response is not None
    assert response.status_code == 413

    chunked = Request(
        {
            "type": "http",
            "method": "POST",
            "headers": [(b"transfer-encoding", b"chunked")],
        }
    )
    response = _body_size_error(chunked, 1024)
    assert response is not None
    assert response.status_code == 411

    malformed = Request(
        {
            "type": "http",
            "method": "PATCH",
            "headers": [(b"content-length", b"not-a-number")],
        }
    )
    response = _body_size_error(malformed, 1024)
    assert response is not None
    assert response.status_code == 400

    ambiguous = Request(
        {
            "type": "http",
            "method": "POST",
            "headers": [(b"content-length", b"10"), (b"content-length", b"20")],
        }
    )
    response = _body_size_error(ambiguous, 1024)
    assert response is not None
    assert response.status_code == 400

    read = Request(
        {
            "type": "http",
            "method": "GET",
            "headers": [(b"content-length", b"999999")],
        }
    )
    assert _body_size_error(read, 1024) is None


def _hardening_settings(api_settings: Settings, **updates: object) -> Settings:
    values: dict[str, object] = {
        "target_encryption_key": Fernet.generate_key().decode("ascii"),
        "bootstrap_admin_username": "admin",
        "bootstrap_admin_password": SecretStr(_ADMIN_PASSWORD),
        "login_max_failures": 2,
        "max_request_body_bytes": 1_024,
    }
    values.update(updates)
    return api_settings.model_copy(update=values)


def _app(
    monkeypatch: pytest.MonkeyPatch,
    api_test_db: tuple[Engine, SessionFactory],
    settings: Settings,
) -> tuple[FastAPI, SessionFactory]:
    import orapulse.main as main_module

    engine, sessions = api_test_db
    monkeypatch.setattr(main_module, "create_central_engine", lambda _settings: engine)
    return create_app(settings), sessions


@pytest.fixture
def hardening_api(
    monkeypatch: pytest.MonkeyPatch,
    api_test_db: tuple[Engine, SessionFactory],
    api_settings: Settings,
) -> Iterator[tuple[TestClient, SessionFactory]]:
    app, sessions = _app(monkeypatch, api_test_db, _hardening_settings(api_settings))
    with TestClient(app) as client:
        yield client, sessions


def test_security_headers_and_oversized_body_are_rejected(
    hardening_api: tuple[TestClient, SessionFactory],
) -> None:
    client, _ = hardening_api
    response = client.get("/health/live")

    assert response.status_code == 200
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["X-Request-ID"]

    oversized = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "x" * 2_000},
    )
    assert oversized.status_code == 413
    assert oversized.headers["X-Request-ID"]


def test_login_throttle_returns_retry_after(
    hardening_api: tuple[TestClient, SessionFactory],
) -> None:
    client, _ = hardening_api
    for _ in range(2):
        assert (
            client.post(
                "/api/v1/auth/login",
                json={"username": "admin", "password": "incorrect-password"},
            ).status_code
            == 401
        )

    blocked = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": _ADMIN_PASSWORD},
    )
    assert blocked.status_code == 429
    assert blocked.json()["detail"] == "Too many failed sign-in attempts. Try again later."
    assert int(blocked.headers["Retry-After"]) >= 1
    assert _ADMIN_PASSWORD not in blocked.text


def test_successful_login_clears_throttle_and_prunes_expired_sessions(
    hardening_api: tuple[TestClient, SessionFactory],
) -> None:
    client, sessions = hardening_api
    with sessions() as database:
        admin = database.scalar(select(User).where(User.username == "admin"))
        assert admin is not None
        admin_id = admin.id
        now = datetime.now(UTC).replace(tzinfo=None)
        database.add(
            AuthSession(
                user_id=admin_id,
                token_hash="a" * 64,
                csrf_hash="b" * 64,
                created_at=now - timedelta(days=2),
                expires_at=now - timedelta(days=1),
            )
        )
        database.commit()

    assert (
        client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "incorrect-password"},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": _ADMIN_PASSWORD},
        ).status_code
        == 200
    )

    with sessions() as database:
        remaining = database.scalars(
            select(AuthSession).where(AuthSession.user_id == admin_id)
        ).all()
    assert all(session.expires_at > datetime.now(UTC).replace(tzinfo=None) for session in remaining)
    assert all(session.token_hash != "a" * 64 for session in remaining)


def test_successful_login_rehashes_an_outdated_password(
    monkeypatch: pytest.MonkeyPatch,
    api_test_db: tuple[Engine, SessionFactory],
    api_settings: Settings,
) -> None:
    app, sessions = _app(monkeypatch, api_test_db, _hardening_settings(api_settings))
    monkeypatch.setattr(auth_module, "password_needs_rehash", lambda _hash: True)
    with TestClient(app) as client:
        assert (
            client.post(
                "/api/v1/auth/login",
                json={"username": "admin", "password": _ADMIN_PASSWORD},
            ).status_code
            == 200
        )
    with sessions() as database:
        admin = database.scalar(select(User).where(User.username == "admin"))
        assert admin is not None
        assert auth_module.verify_password(_ADMIN_PASSWORD, admin.password_hash)


def test_central_engine_configures_finite_timeouts_and_pool_bounds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    def fake_create_engine(url: str, **kwargs: object) -> object:
        captured["url"] = url
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(session_module, "create_engine", fake_create_engine)
    monkeypatch.setattr(session_module.event, "listens_for", lambda *_args, **_kwargs: lambda f: f)
    settings = Settings.model_validate(
        {
            "database_url": (
                "oracle+oracledb://orapulse:placeholder@central.example.invalid:1521/"
                "?service_name=orapulse"
            ),
            "collector_concurrency": 16,
        }
    )

    create_central_engine(settings)

    assert captured["connect_args"] == {
        "tcp_connect_timeout": settings.database_connect_timeout_seconds
    }
    assert captured["pool_timeout"] == 15
    assert captured["pool_size"] == 16
    assert captured["pool_recycle"] == 1800


def test_startup_fails_closed_when_targets_exist_without_encryption_key(
    monkeypatch: pytest.MonkeyPatch,
    api_test_db: tuple[Engine, SessionFactory],
    api_settings: Settings,
) -> None:
    import orapulse.main as main_module

    engine, sessions = api_test_db
    now = datetime.now(UTC).replace(tzinfo=None)
    with sessions() as database:
        database.add(
            MonitoredTarget(
                id="target-without-key",
                display_name="Existing target",
                host="127.0.0.1",
                port=1521,
                service_name="orclpdb",
                username="monitor",
                encrypted_password="ciphertext-placeholder",
                authentication_mode="password",
                enabled=True,
                created_at=now,
                updated_at=now,
            )
        )
        database.commit()
    monkeypatch.setattr(main_module, "create_central_engine", lambda _settings: engine)
    settings = api_settings.model_copy(
        update={
            "target_encryption_key": None,
            "bootstrap_admin_username": "admin",
            "bootstrap_admin_password": SecretStr(_ADMIN_PASSWORD),
        }
    )

    with (
        pytest.raises(RuntimeError, match="TARGET_ENCRYPTION_KEY"),
        TestClient(create_app(settings)),
    ):
        pass


def test_env_examples_document_every_setting() -> None:
    backend_root = Path(__file__).resolve().parents[1]
    repository_root = backend_root.parent
    expected = {f"ORAPULSE_{name.upper()}" for name in Settings.model_fields}

    for example in (backend_root / ".env.example", repository_root / ".env.example"):
        contents = example.read_text(encoding="utf-8")
        documented: set[str] = set()
        for line in contents.splitlines():
            candidate = line.strip().lstrip("#").strip()
            if candidate.startswith("ORAPULSE_") and "=" in candidate:
                documented.add(candidate.split("=", 1)[0].strip())
        assert expected <= documented, f"{example} is missing {sorted(expected - documented)}"


def test_connection_manager_error_message_matches_supported_bound() -> None:
    from orapulse.oracle.connections import TargetConnectionManager

    settings = Settings.model_validate({})
    with pytest.raises(ValueError, match="between 1 and 16"):
        TargetConnectionManager(settings, max_global_connections=17)
