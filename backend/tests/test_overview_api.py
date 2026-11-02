"""Offline tests for the authenticated, persisted fleet overview."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from orapulse.core.config import Settings
from orapulse.core.time import utc_iso, utc_naive
from orapulse.db.session import SessionFactory
from orapulse.models.collection import (
    CollectionRun,
    CollectionSchedule,
    DatabaseIdentity,
    MetricSample,
)
from orapulse.models.target import MonitoredTarget
from orapulse.services.overview import _freshness_status
from tests.test_metric_history import (
    BASE,
    ApiHarness,
    _add_viewer,
    _harness,
    _login,
    _target,
)


@pytest.fixture
def overview_admin_api(
    monkeypatch: pytest.MonkeyPatch,
    api_test_db: tuple[Engine, SessionFactory],
    api_settings: Settings,
) -> Iterator[ApiHarness]:
    harness = _harness(monkeypatch, api_test_db, api_settings)
    with harness.client:
        yield harness


def _add_run(
    sessions: Any,
    target_id: str,
    *,
    status: str,
    group: str = "workload",
    finished_at: datetime = BASE + timedelta(seconds=10),
    error_category: str | None = None,
) -> CollectionRun:
    with sessions() as session:
        row = CollectionRun(
            target_id=target_id,
            group_name=group,
            started_at=utc_naive(finished_at - timedelta(seconds=1)),
            finished_at=utc_naive(finished_at),
            duration_ms=1_000,
            status=status,
            error_category=error_category,
            metrics_count=1,
        )
        session.add(row)
        session.commit()
        session.refresh(row)
        return row


def test_freshness_classifies_persisted_collection_states_conservatively() -> None:
    now = datetime(2026, 10, 20, 12, 0, tzinfo=UTC)
    stale_after = timedelta(seconds=180)
    assert (
        _freshness_status(
            enabled=False,
            last_success_at=utc_naive(now),
            latest_run_status="success",
            latest_run_error_category=None,
            latest_run_finished_at=utc_naive(now),
            now=now,
            stale_after=stale_after,
        )
        == "unavailable"
    )
    assert (
        _freshness_status(
            enabled=True,
            last_success_at=None,
            latest_run_status=None,
            latest_run_error_category=None,
            latest_run_finished_at=None,
            now=now,
            stale_after=stale_after,
        )
        == "unavailable"
    )
    assert (
        _freshness_status(
            enabled=True,
            last_success_at=utc_naive(now),
            latest_run_status="failed",
            latest_run_error_category="internal",
            latest_run_finished_at=utc_naive(now - timedelta(seconds=181)),
            now=now,
            stale_after=stale_after,
        )
        == "degraded"
    )
    assert (
        _freshness_status(
            enabled=True,
            last_success_at=None,
            latest_run_status="failed",
            latest_run_error_category="network",
            latest_run_finished_at=utc_naive(now),
            now=now,
            stale_after=stale_after,
        )
        == "unreachable"
    )
    assert (
        _freshness_status(
            enabled=True,
            last_success_at=None,
            latest_run_status="failed",
            latest_run_error_category="internal",
            latest_run_finished_at=utc_naive(now),
            now=now,
            stale_after=stale_after,
        )
        == "no_recent_success"
    )
    assert (
        _freshness_status(
            enabled=True,
            last_success_at=utc_naive(now - timedelta(seconds=181)),
            latest_run_status="failed",
            latest_run_error_category="network",
            latest_run_finished_at=utc_naive(now),
            now=now,
            stale_after=stale_after,
        )
        == "unreachable"
    )
    assert (
        _freshness_status(
            enabled=True,
            last_success_at=utc_naive(now - timedelta(seconds=181)),
            latest_run_status="success",
            latest_run_error_category=None,
            latest_run_finished_at=utc_naive(now),
            now=now,
            stale_after=stale_after,
        )
        == "stale"
    )
    assert (
        _freshness_status(
            enabled=True,
            last_success_at=utc_naive(now),
            latest_run_status="partial",
            latest_run_error_category=None,
            latest_run_finished_at=utc_naive(now),
            now=now,
            stale_after=stale_after,
        )
        == "degraded"
    )
    assert (
        _freshness_status(
            enabled=True,
            last_success_at=utc_naive(now),
            latest_run_status="success",
            latest_run_error_category=None,
            latest_run_finished_at=utc_naive(now),
            now=now,
            stale_after=stale_after,
        )
        == "healthy"
    )


def test_admin_overview_returns_only_persisted_bounded_safe_data(
    overview_admin_api: ApiHarness,
) -> None:
    harness = overview_admin_api
    assert harness.client.get("/api/v1/overview").status_code == 401
    admin_csrf = _login(harness)
    _add_viewer(harness)
    viewer_client = TestClient(harness.app)
    viewer_csrf = _login(
        ApiHarness(harness.app, viewer_client, harness.engine, harness.sessions, harness.settings),
        username="viewer",
        password="a-placeholder-password-for-viewer-test",
    )

    observed_at = datetime.now(UTC).replace(microsecond=0)
    with harness.sessions() as session:
        primary = _target("overview-primary")
        disabled = MonitoredTarget(
            id="overview-disabled",
            display_name="Disabled target",
            host="disabled.example.invalid",
            port=1521,
            service_name="service",
            username="monitor",
            encrypted_password="never-return-this-ciphertext",
            authentication_mode="password",
            enabled=False,
            created_at=utc_naive(BASE),
            updated_at=utc_naive(BASE),
        )
        session.add_all((primary, disabled))
        session.flush()
        session.add(
            DatabaseIdentity(
                target_id=primary.id,
                dbid="12345",
                database_name="APPDB",
                database_role="PRIMARY",
                open_mode="READ WRITE",
                oracle_version="19c",
                startup_time_reported=None,
                instance_name="APP1",
                instance_number=1,
                host_name="db.internal.invalid",
                instance_fingerprint="f" * 64,
                last_seen_at=utc_naive(observed_at - timedelta(seconds=25)),
            )
        )
        session.add(
            CollectionSchedule(
                target_id=primary.id,
                group_name="workload",
                last_success_at=utc_naive(observed_at - timedelta(seconds=20)),
                consecutive_failures=0,
                next_attempt_at=utc_naive(observed_at + timedelta(seconds=40)),
            )
        )
        good_run = CollectionRun(
            target_id=primary.id,
            group_name="workload",
            started_at=utc_naive(observed_at - timedelta(seconds=30)),
            finished_at=utc_naive(observed_at - timedelta(seconds=20)),
            duration_ms=1_000,
            status="success",
            error_category=None,
            metrics_count=1,
        )
        failed_run = CollectionRun(
            target_id=primary.id,
            group_name="sessions",
            started_at=utc_naive(observed_at - timedelta(seconds=10)),
            finished_at=utc_naive(observed_at - timedelta(seconds=9)),
            duration_ms=100,
            status="failed",
            error_category="network",
            metrics_count=0,
        )
        session.add_all((good_run, failed_run))
        session.flush()
        session.add_all(
            [
                MetricSample(
                    target_id=primary.id,
                    run_id=good_run.id,
                    metric_key="host.cpu_percent",
                    dimension=None,
                    metric_kind="gauge",
                    value=Decimal("12.5"),
                    raw_value=None,
                    unit="percent",
                    raw_unit="percent",
                    source="V$OSSTAT",
                    quality="valid",
                    instance_fingerprint="f" * 64,
                    sampled_at=utc_naive(observed_at - timedelta(seconds=20)),
                ),
                MetricSample(
                    target_id=primary.id,
                    run_id=good_run.id,
                    metric_key="memory.sga_bytes",
                    dimension=None,
                    metric_kind="gauge",
                    value=Decimal("1073741824"),
                    raw_value=Decimal("1073741824"),
                    unit="bytes",
                    raw_unit="bytes",
                    source="V$SGA",
                    quality="observed",
                    instance_fingerprint="f" * 64,
                    sampled_at=utc_naive(observed_at - timedelta(seconds=20)),
                ),
                MetricSample(
                    target_id=primary.id,
                    run_id=good_run.id,
                    metric_key="workload.logical_reads",
                    dimension=None,
                    metric_kind="counter",
                    value=None,
                    raw_value=Decimal("900"),
                    unit="count_per_second",
                    raw_unit="count",
                    source="V$SYSSTAT",
                    quality="baseline",
                    instance_fingerprint="f" * 64,
                    sampled_at=utc_naive(observed_at - timedelta(seconds=20)),
                ),
                MetricSample(
                    target_id=primary.id,
                    run_id=good_run.id,
                    metric_key="memory.pga_inuse_bytes",
                    dimension=None,
                    metric_kind="gauge",
                    value=Decimal("999"),
                    raw_value=Decimal("999"),
                    unit="bytes",
                    raw_unit="bytes",
                    source="V$PGASTAT",
                    quality="observed",
                    instance_fingerprint="f" * 64,
                    sampled_at=utc_naive(observed_at - timedelta(seconds=20)),
                ),
            ]
        )
        session.commit()

    fixed_now = observed_at
    with harness.sessions() as session:
        from orapulse.services.overview import read_overview

        result = read_overview(session, now=fixed_now)
        assert result.response.healthy == 0
        assert result.response.unreachable == 0  # an old success survives one failed group
        assert result.response.degraded == 1
        assert result.response.unavailable == 1  # disabled targets are not healthy
        assert result.response.recent_failures[0].error_category == "network"
        assert "ORA-" not in repr(result.response)
        assert "ciphertext" not in repr(result.response)
        primary_data = next(
            item for item in result.response.targets if item.id == "overview-primary"
        )
        assert primary_data.database_name == "APPDB"
        assert primary_data.last_identity_at == utc_iso(
            utc_naive(observed_at - timedelta(seconds=25))
        )
        assert primary_data.last_sample_at == utc_iso(
            utc_naive(observed_at - timedelta(seconds=20))
        )
        assert result.response.targets[0].status in {
            "healthy",
            "degraded",
            "unreachable",
            "no_recent_success",
            "stale",
            "unavailable",
        }
        metric_by_key = {metric.key: metric for metric in primary_data.metrics}
        assert metric_by_key["host.cpu_percent"].value == "12.500000"
        assert metric_by_key["workload.logical_reads"].value is None
        assert "memory.pga_inuse_bytes" not in metric_by_key

    response = harness.client.get("/api/v1/overview")
    assert response.status_code == 200
    body = response.json()
    assert body["total_targets"] == 2
    assert body["stale_after_seconds"] == 180
    assert body["generated_at"].endswith("Z")
    assert body["unreachable"] == 0
    assert body["degraded"] == 1
    assert len(body["recent_failures"]) == 1
    assert "never-return-this-ciphertext" not in response.text
    assert "encrypted_password" not in response.text

    forbidden = viewer_client.get("/api/v1/overview")
    assert forbidden.status_code == 403
    assert (
        viewer_client.delete(
            "/api/v1/overview", headers={"Origin": "http://testserver", "X-CSRF-Token": viewer_csrf}
        ).status_code
        == 405
    )
    assert admin_csrf


def test_overview_caps_failure_history_and_does_not_return_private_error_text(
    overview_admin_api: ApiHarness,
) -> None:
    harness = overview_admin_api
    csrf = _login(harness)
    with harness.sessions() as session:
        target = _target("overview-failures")
        session.add(target)
        session.commit()
    for index in range(12):
        _add_run(
            harness.sessions,
            "overview-failures",
            status="failed",
            group="sessions",
            finished_at=BASE + timedelta(seconds=index + 1),
            error_category="network",
        )

    response = harness.client.get("/api/v1/overview")
    assert response.status_code == 200
    body = response.json()
    assert len(body["recent_failures"]) == 10
    assert body["has_more_failures"] is True
    assert body["recent_failures"][0]["error_category"] == "network"
    assert (
        harness.client.post(
            "/api/v1/overview", headers={"Origin": "http://testserver", "X-CSRF-Token": csrf}
        ).status_code
        == 405
    )
