"""Offline repositories, typed APIs, paging, and retention tests."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from sqlalchemy import Engine, select

from orapulse.api.auth import CSRF_COOKIE_NAME, SESSION_COOKIE_NAME
from orapulse.core.config import Settings
from orapulse.core.passwords import hash_password
from orapulse.core.time import utc_iso, utc_naive
from orapulse.db.session import SessionFactory
from orapulse.main import create_app
from orapulse.models.collection import (
    CollectionRun,
    MetricSample,
    SessionSample,
    TablespaceSample,
    TopSqlSample,
)
from orapulse.models.target import MonitoredTarget
from orapulse.models.user import User, UserRole
from orapulse.repositories.metrics import HistoryQueryLimitError, MetricHistoryRepository
from orapulse.schemas.metrics import MetricHistoryQuery
from orapulse.services.metrics import cleanup_expired_storage, read_metric_history

BASE = datetime(2026, 10, 20, 12, 0, tzinfo=UTC)
_INTERVALS = {
    "identity": 30,
    "sessions": 15,
    "workload": 20,
    "waits": 45,
    "memory": 60,
    "storage": 300,
    "top_sql": 60,
}
_ADMIN_PASSWORD = "test-only-history-admin-password"
_VIEWER_PASSWORD = "a-placeholder-password-for-viewer-test"


@dataclass(frozen=True, slots=True)
class ApiHarness:
    """A local SQLite API harness; it never creates an Oracle connection."""

    app: FastAPI
    client: TestClient
    engine: Engine
    sessions: SessionFactory
    settings: Settings


def _harness(
    monkeypatch: pytest.MonkeyPatch,
    api_test_db: tuple[Engine, SessionFactory],
    api_settings: Settings,
) -> ApiHarness:
    import orapulse.main as main_module

    engine, sessions = api_test_db
    monkeypatch.setattr(main_module, "create_central_engine", lambda _settings: engine)
    settings = api_settings.model_copy(
        update={
            "target_encryption_key": None,
            "bootstrap_admin_username": "history-admin",
            "bootstrap_admin_password": SecretStr(_ADMIN_PASSWORD),
        }
    )
    app = create_app(settings)
    return ApiHarness(app, TestClient(app), engine, sessions, settings)


@pytest.fixture
def running_admin_api(
    monkeypatch: pytest.MonkeyPatch,
    api_test_db: tuple[Engine, SessionFactory],
    api_settings: Settings,
) -> Iterator[ApiHarness]:
    harness = _harness(monkeypatch, api_test_db, api_settings)
    with harness.client:
        yield harness


def _login(
    harness: ApiHarness, username: str = "history-admin", password: str = _ADMIN_PASSWORD
) -> str:
    response = harness.client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert response.status_code == 200
    csrf_token = response.json()["csrf_token"]
    assert harness.client.cookies.get(SESSION_COOKIE_NAME) is not None
    assert harness.client.cookies.get(CSRF_COOKIE_NAME) == csrf_token
    return csrf_token


def _write_headers(csrf_token: str) -> dict[str, str]:
    return {"Origin": "http://testserver", "X-CSRF-Token": csrf_token}


def _add_viewer(harness: ApiHarness) -> None:
    with harness.sessions() as session:
        session.add(
            User(
                username="viewer",
                password_hash=hash_password(_VIEWER_PASSWORD),
                role=UserRole.VIEWER.value,
                active=True,
            )
        )
        session.commit()


def _target(target_id: str) -> MonitoredTarget:
    naive = utc_naive(BASE)
    return MonitoredTarget(
        id=target_id,
        display_name=f"History {target_id}",
        host="history.example.invalid",
        port=1521,
        service_name="historypdb",
        username="monitor",
        encrypted_password="test-only-ciphertext",
        authentication_mode="password",
        enabled=True,
        created_at=naive,
        updated_at=naive,
    )


def _sample(
    target_id: str,
    run_id: str,
    key: str,
    sampled_at: datetime,
    value: Decimal | None,
    *,
    dimension: str | None = None,
    quality: str = "valid",
) -> MetricSample:
    return MetricSample(
        target_id=target_id,
        run_id=run_id,
        metric_key=key,
        dimension=dimension,
        metric_kind="gauge",
        value=value,
        raw_value=value,
        unit="percent" if key == "host.cpu_percent" else "sessions",
        raw_unit="percent" if key == "host.cpu_percent" else "sessions",
        source="offline-test",
        quality=quality,
        instance_fingerprint="a" * 64,
        sampled_at=utc_naive(sampled_at),
    )


def _query(**overrides: object) -> MetricHistoryQuery:
    return MetricHistoryQuery.model_validate(
        {
            "keys": ["host.cpu_percent"],
            "from": BASE,
            "to": BASE + timedelta(hours=1),
            "interval": 0,
            "limit": 100,
            **overrides,
        }
    )


def _insert_samples(
    sessions: Any,
    target_id: str,
    entries: list[tuple[str, datetime, Decimal | None, str | None, str]],
) -> None:
    with sessions() as session:
        session.add(_target(target_id))
        run = CollectionRun(
            target_id=target_id,
            group_name="workload",
            started_at=utc_naive(BASE),
            finished_at=utc_naive(BASE + timedelta(seconds=1)),
            duration_ms=1000,
            status="success",
            error_category=None,
            metrics_count=len(entries),
        )
        session.add(run)
        session.flush()
        for key, at, value, dimension, quality in entries:
            session.add(
                _sample(
                    target_id,
                    run.id,
                    key,
                    at,
                    value,
                    dimension=dimension,
                    quality=quality,
                )
            )
        session.commit()


def test_query_schema_validates_catalog_offsets_windows_and_page_bounds() -> None:
    query = _query(
        **{
            "from": "2026-10-20T13:00:00+01:00",
            "to": "2026-10-20T14:00:00+01:00",
        }
    )
    assert query.start == datetime(2026, 10, 20, 12, 0)
    assert query.end == datetime(2026, 10, 20, 13, 0)

    for invalid in (
        {"keys": ["made.up.metric"]},
        {"keys": ["host.cpu_percent", "host.cpu_percent"]},
        {"limit": 2_001},
        {"interval": 20, "before": BASE, "before_id": "a" * 32},
        {"interval": -1},
        {"interval": 20, "before": BASE, "before_id": "a" * 32},
        {"before": BASE},
        {"to": BASE + timedelta(days=31)},
        {"from": "2026-10-20T12:00:00", "to": BASE + timedelta(hours=1)},
        {"from": "1700000000", "to": BASE + timedelta(hours=1)},
        {"from": "0001-01-01T00:00:00+01:00", "to": BASE + timedelta(hours=1)},
    ):
        values: dict[str, object] = {
            "keys": ["host.cpu_percent"],
            "from": BASE,
            "to": BASE + timedelta(hours=1),
        }
        values.update(invalid)
        with pytest.raises(ValidationError):
            MetricHistoryQuery.model_validate(values)


def test_repository_filters_target_keys_and_time_and_uses_stable_cursor(
    api_test_db: tuple[Any, Any],
) -> None:
    _, sessions = api_test_db
    _insert_samples(
        sessions,
        "history-repo-a",
        [
            ("host.cpu_percent", BASE + timedelta(minutes=1), Decimal("10"), None, "valid"),
            ("host.cpu_percent", BASE + timedelta(minutes=2), Decimal("20"), None, "valid"),
            ("host.cpu_percent", BASE + timedelta(minutes=3), Decimal("30"), None, "valid"),
            ("sessions.active", BASE + timedelta(minutes=2), Decimal("2"), None, "observed"),
        ],
    )
    _insert_samples(
        sessions,
        "history-repo-b",
        [("host.cpu_percent", BASE + timedelta(minutes=2), Decimal("99"), None, "valid")],
    )

    with sessions() as session:
        repo = MetricHistoryRepository(session)
        first = repo.fetch_page(
            "history-repo-a",
            ("host.cpu_percent",),
            utc_naive(BASE),
            utc_naive(BASE + timedelta(hours=1)),
            limit=2,
        )
        assert [item.value for item in first] == [Decimal("30"), Decimal("20")]
        second = repo.fetch_page(
            "history-repo-a",
            ("host.cpu_percent",),
            utc_naive(BASE),
            utc_naive(BASE + timedelta(hours=1)),
            limit=2,
            before=first[-1].sampled_at,
            before_id=first[-1].id,
        )
        assert [item.value for item in second] == [Decimal("10")]
        assert (
            repo.fetch_page(
                "history-repo-a",
                ("host.cpu_percent",),
                utc_naive(BASE + timedelta(hours=1)),
                utc_naive(BASE + timedelta(hours=2)),
                limit=2,
            )
            == []
        )
        with pytest.raises(HistoryQueryLimitError):
            repo.fetch_page(
                "history-repo-a",
                ("host.cpu_percent",),
                utc_naive(BASE),
                utc_naive(BASE + timedelta(hours=1)),
                limit=2_002,
            )


def test_history_service_keeps_missing_values_gaps_and_peak_per_bucket(
    api_test_db: tuple[Any, Any],
) -> None:
    _, sessions = api_test_db
    _insert_samples(
        sessions,
        "history-service",
        [
            ("host.cpu_percent", BASE + timedelta(seconds=2), Decimal("5"), None, "valid"),
            ("host.cpu_percent", BASE + timedelta(seconds=10), Decimal("98"), None, "valid"),
            ("host.cpu_percent", BASE + timedelta(seconds=18), Decimal("12"), None, "valid"),
            ("host.cpu_percent", BASE + timedelta(seconds=25), None, None, "reset"),
            ("host.cpu_percent", BASE + timedelta(seconds=35), Decimal("45"), None, "valid"),
        ],
    )
    with sessions() as session:
        result = read_metric_history(
            session,
            "history-service",
            _query(interval=20),
            intervals=_INTERVALS,
        )
        response = result.response
        assert response.has_more is False
        assert response.series[0].unit == "percent"
        assert response.series[0].expected_interval_seconds == 20
        assert [point.value for point in response.series[0].points] == [
            Decimal("5"),
            Decimal("98"),
            None,
            Decimal("45"),
        ]
        assert response.series[0].points[2].quality == "reset"
        assert all(point.sampled_at.endswith("Z") for point in response.series[0].points)
        assert len(response.series[0].points) <= response.max_points_per_series


def test_history_pagination_cursor_and_dimensions_are_stable(api_test_db: tuple[Any, Any]) -> None:
    _, sessions = api_test_db
    _insert_samples(
        sessions,
        "history-pages",
        [
            ("host.cpu_percent", BASE + timedelta(minutes=1), Decimal("1"), None, "valid"),
            ("host.cpu_percent", BASE + timedelta(minutes=2), Decimal("2"), None, "valid"),
            ("host.cpu_percent", BASE + timedelta(minutes=3), Decimal("3"), None, "valid"),
            ("host.cpu_percent", BASE + timedelta(minutes=4), Decimal("4"), None, "valid"),
        ],
    )
    with sessions() as session:
        query = _query(limit=2)
        first = read_metric_history(session, "history-pages", query, intervals=_INTERVALS).response
        assert first.has_more is True
        assert first.next_before is not None
        assert first.next_before_id is not None
        second_query = _query(
            limit=2,
            before=datetime.fromisoformat(first.next_before.replace("Z", "+00:00")),
            before_id=first.next_before_id,
        )
        second = read_metric_history(
            session, "history-pages", second_query, intervals=_INTERVALS
        ).response
        assert second.has_more is False
        assert [point.value for point in first.series[0].points] == [Decimal("3"), Decimal("4")]
        assert [point.value for point in second.series[0].points] == [Decimal("1"), Decimal("2")]


def test_retention_cleanup_deletes_only_expired_bounded_metric_batch(
    api_test_db: tuple[Any, Any],
) -> None:
    _, sessions = api_test_db
    old_now = datetime(2027, 1, 25, tzinfo=UTC)
    _insert_samples(
        sessions,
        "history-retention",
        [
            ("host.cpu_percent", BASE + timedelta(minutes=i), Decimal(i), None, "valid")
            for i in range(6)
        ],
    )
    with sessions() as session:
        run = session.scalar(
            select(CollectionRun).where(CollectionRun.target_id == "history-retention")
        )
        assert run is not None
        session.add(
            SessionSample(
                target_id="history-retention",
                run_id=run.id,
                sid=10,
                username="test-user",
                status="ACTIVE",
                program="test",
                machine="test-host",
                sql_id=None,
                event=None,
                wait_class=None,
                blocking_session=None,
                seconds_in_wait=None,
                sampled_at=utc_naive(BASE),
            )
        )
        session.add(
            TablespaceSample(
                target_id="history-retention",
                run_id=run.id,
                tablespace_name="USERS",
                used_bytes=Decimal(10),
                capacity_bytes=Decimal(100),
                temp_used_bytes=None,
                sampled_at=utc_naive(BASE),
            )
        )
        session.add(
            TopSqlSample(
                target_id="history-retention",
                run_id=run.id,
                sql_id="a1b2c3d4",
                elapsed_time_us=Decimal(100),
                cpu_time_us=Decimal(50),
                buffer_gets=Decimal(1),
                executions=Decimal(1),
                sampled_at=utc_naive(BASE),
            )
        )
        session.commit()
    settings = Settings.model_validate(
        {
            "metrics_retention_days": 90,
            "metrics_retention_batch_size": 2,
        }
    )
    with sessions() as session:
        deleted = cleanup_expired_storage(session, settings, now=old_now)
        assert deleted == {
            "metric_samples": 2,
            "session_samples": 1,
            "tablespace_samples": 1,
            "top_sql_samples": 1,
            "collection_runs": 0,
        }
        session.commit()
    with sessions() as session:
        assert len(session.scalars(select(MetricSample)).all()) == 4
        assert len(session.scalars(select(SessionSample)).all()) == 0
        assert len(session.scalars(select(TablespaceSample)).all()) == 0
        assert len(session.scalars(select(TopSqlSample)).all()) == 0
        deleted = cleanup_expired_storage(session, settings, now=old_now)
        assert deleted["metric_samples"] == 2
        assert deleted["collection_runs"] == 0
        session.commit()
    with sessions() as session:
        assert len(session.scalars(select(MetricSample)).all()) == 2
        assert len(session.scalars(select(CollectionRun)).all()) == 1
        deleted = cleanup_expired_storage(session, settings, now=old_now)
        assert deleted["metric_samples"] == 2
        assert deleted["collection_runs"] == 1
        session.commit()
    with sessions() as session:
        assert len(session.scalars(select(MetricSample)).all()) == 0
        assert len(session.scalars(select(SessionSample)).all()) == 0
        assert len(session.scalars(select(TablespaceSample)).all()) == 0
        assert len(session.scalars(select(TopSqlSample)).all()) == 0
        assert len(session.scalars(select(CollectionRun)).all()) == 0


def test_history_api_requires_auth_and_viewer_can_read_but_not_clean(
    running_admin_api: ApiHarness,
) -> None:
    harness = running_admin_api
    assert (
        harness.client.get(
            f"/api/v1/databases/history-api/metrics?keys=host.cpu_percent"
            f"&from={utc_iso(BASE)}&to={utc_iso(BASE + timedelta(hours=1))}"
        ).status_code
        == 401
    )

    with harness.sessions() as session:
        session.add(_target("history-api"))
        run = CollectionRun(
            target_id="history-api",
            group_name="workload",
            started_at=utc_naive(BASE),
            finished_at=utc_naive(BASE + timedelta(seconds=1)),
            duration_ms=1000,
            status="success",
            error_category=None,
            metrics_count=1,
        )
        session.add(run)
        session.flush()
        session.add(
            _sample(
                "history-api",
                run.id,
                "host.cpu_percent",
                BASE + timedelta(minutes=1),
                Decimal("37.5"),
            )
        )
        session.commit()

    csrf_token = _login(harness)
    _add_viewer(harness)
    viewer_client = TestClient(harness.app)
    viewer_csrf_token = _login(
        ApiHarness(
            harness.app,
            viewer_client,
            harness.engine,
            harness.sessions,
            harness.settings,
        ),
        username="viewer",
        password=_VIEWER_PASSWORD,
    )
    history = viewer_client.get(
        f"/api/v1/databases/history-api/metrics?keys=host.cpu_percent"
        f"&from={utc_iso(BASE)}&to={utc_iso(BASE + timedelta(hours=1))}"
    )
    assert history.status_code == 200
    assert Decimal(history.json()["series"][0]["points"][0]["value"]) == Decimal("37.5")
    assert (
        viewer_client.delete(
            "/api/v1/databases/metrics/expired",
            headers=_write_headers(viewer_csrf_token),
        ).status_code
        == 403
    )

    assert harness.client.delete("/api/v1/databases/metrics/expired").status_code == 403
    assert harness.client.cookies.get(CSRF_COOKIE_NAME) == csrf_token
    cleaned = harness.client.delete(
        "/api/v1/databases/metrics/expired",
        headers=_write_headers(csrf_token),
    )
    assert cleaned.status_code == 200
    assert cleaned.json()["deleted_metric_samples"] == 0


def test_history_api_rejects_invalid_inputs_and_missing_target(
    running_admin_api: ApiHarness,
) -> None:
    harness = running_admin_api
    _login(harness)
    valid = "keys=host.cpu_percent&from=2026-10-20T12:00:00Z&to=2026-10-20T13:00:00Z"
    for suffix in (
        "keys=invalid.metric&from=2026-10-20T12:00:00Z&to=2026-10-20T13:00:00Z",
        "keys=host.cpu_percent&from=2026-10-20T12:00:00&to=2026-10-20T13:00:00Z",
        "keys=host.cpu_percent&from=1700000000&to=2026-10-20T13:00:00Z",
        "keys=host.cpu_percent&from=2026-10-20T12:00:00Z&to=2026-12-01T12:00:00Z",
        valid + "&limit=999999",
        valid + "&interval=30&before=2026-10-20T12:30:00Z&before_id=" + "a" * 32,
        valid + "&before=1700000000&before_id=" + "a" * 32,
    ):
        response = harness.client.get(f"/api/v1/databases/missing/metrics?{suffix}")
        assert response.status_code == 422
    missing = harness.client.get(f"/api/v1/databases/missing/metrics?{valid}")
    assert missing.status_code == 404

    _insert_samples(
        harness.sessions,
        "history-overflow",
        [
            ("host.cpu_percent", BASE + timedelta(minutes=1), Decimal("10"), None, "valid"),
            ("host.cpu_percent", BASE + timedelta(minutes=2), Decimal("20"), None, "valid"),
        ],
    )
    downsample_overflow = harness.client.get(
        "/api/v1/databases/history-overflow/metrics?"
        f"keys=host.cpu_percent&from={utc_iso(BASE)}"
        f"&to={utc_iso(BASE + timedelta(hours=1))}&interval=60&limit=1"
    )
    assert downsample_overflow.status_code == 422
    assert "fit one page" in downsample_overflow.json()["detail"]
