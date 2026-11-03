"""Offline tests for the authenticated, persisted fleet overview."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.dialects import oracle

from orapulse.core.config import Settings
from orapulse.core.time import utc_iso, utc_naive
from orapulse.db.session import SessionFactory
from orapulse.models.collection import (
    CollectionRun,
    CollectionSchedule,
    DatabaseIdentity,
    MetricSample,
)
from orapulse.models.target import ENABLED_TARGET, MonitoredTarget
from orapulse.services.overview import _group_status, _target_status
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


def _failed_run(
    *,
    finished_at: datetime,
    error_category: str = "network",
    status: str = "failed",
) -> CollectionRun:
    return CollectionRun(
        target_id="target",
        group_name="sessions",
        started_at=utc_naive(finished_at - timedelta(seconds=1)),
        finished_at=utc_naive(finished_at),
        duration_ms=1_000,
        status=status,
        error_category=error_category,
        metrics_count=0,
    )


def test_group_status_uses_groups_own_cadence_and_failure_state() -> None:
    now = datetime(2026, 10, 20, 12, 0, tzinfo=UTC)
    slow_success = utc_naive(now - timedelta(seconds=40))

    assert (
        _group_status(
            last_success_at=slow_success,
            latest_run=None,
            interval_seconds=15,
            now=utc_naive(now),
            jitter_seconds=3,
        )
        == "stale"
    )
    assert (
        _group_status(
            last_success_at=slow_success,
            latest_run=None,
            interval_seconds=300,
            now=utc_naive(now),
            jitter_seconds=3,
        )
        == "healthy"
    )
    assert (
        _group_status(
            last_success_at=None,
            latest_run=_failed_run(finished_at=now - timedelta(seconds=2)),
            interval_seconds=15,
            now=utc_naive(now),
            jitter_seconds=3,
        )
        == "unreachable"
    )
    assert (
        _group_status(
            last_success_at=None,
            latest_run=_failed_run(
                finished_at=now - timedelta(seconds=2), error_category="internal"
            ),
            interval_seconds=15,
            now=utc_naive(now),
            jitter_seconds=3,
        )
        == "no_recent_success"
    )
    assert (
        _group_status(
            last_success_at=utc_naive(now - timedelta(seconds=20)),
            latest_run=_failed_run(finished_at=now - timedelta(seconds=5)),
            interval_seconds=20,
            now=utc_naive(now),
            jitter_seconds=3,
        )
        == "degraded"
    )
    assert (
        _group_status(
            last_success_at=None,
            latest_run=None,
            interval_seconds=15,
            now=utc_naive(now),
            jitter_seconds=3,
        )
        == "unavailable"
    )


def test_enabled_target_filter_compiles_for_oracle_without_is_operator() -> None:
    # Oracle 19c rejects ``IS 1`` with ORA-00908; SQLite tests cannot catch that, so
    # compile the shared predicate with the real dialect.
    compiled = str(
        select(MonitoredTarget.id).where(ENABLED_TARGET).compile(dialect=oracle.dialect())
    )
    assert "op_targets.enabled = :enabled_1" in compiled
    assert "IS :enabled_1" not in compiled


def test_target_status_does_not_let_a_healthy_group_hide_a_failing_group() -> None:
    assert _target_status(["healthy", "healthy"]) == "healthy"
    assert _target_status(["healthy", "unreachable"]) == "degraded"
    assert _target_status(["healthy", "stale"]) == "degraded"
    assert _target_status(["degraded", "unavailable"]) == "degraded"
    assert _target_status(["unreachable", "stale"]) == "unreachable"
    assert _target_status(["stale", "no_recent_success"]) == "stale"
    assert _target_status(["no_recent_success", "unavailable"]) == "no_recent_success"
    assert _target_status([]) == "unavailable"


def test_admin_overview_returns_only_persisted_bounded_safe_data(
    overview_admin_api: ApiHarness,
) -> None:
    harness = overview_admin_api
    assert harness.client.get("/api/v1/overview").status_code == 401
    _login(harness)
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

        result = read_overview(
            session,
            now=fixed_now,
            intervals=harness.settings.collector_intervals,
            jitter_seconds=harness.settings.collector_jitter_seconds,
        )
        # A fresh workload success must not be hidden by an unreachable sessions group.
        assert result.statuses["overview-primary"] == "degraded"
        assert result.response.degraded == 1
        assert result.response.healthy == 0
        assert result.response.unavailable == 0  # disabled targets are not included
        assert result.response.registered_targets == 2
        assert result.response.enabled_targets == 1
        assert result.response.included_targets == 1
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
        assert primary_data.last_success_at == utc_iso(
            utc_naive(observed_at - timedelta(seconds=20))
        )
        groups = {group.group: group for group in primary_data.collection_groups}
        assert groups["workload"].status == "healthy"
        assert groups["workload"].interval_seconds == 20
        assert groups["sessions"].status == "unreachable"
        assert groups["sessions"].latest_run_status == "failed"
        assert groups["sessions"].latest_run_error_category == "network"
        assert groups["sessions"].interval_seconds == 15
        metric_by_key = {metric.key: metric for metric in primary_data.metrics}
        assert metric_by_key["host.cpu_percent"].value == "12.500000"
        assert metric_by_key["workload.logical_reads"].value is None
        assert metric_by_key["workload.logical_reads"].quality == "baseline"
        assert "memory.pga_inuse_bytes" not in metric_by_key

    response = harness.client.get("/api/v1/overview")
    assert response.status_code == 200
    body = response.json()
    assert body["registered_targets"] == 2
    assert body["enabled_targets"] == 1
    assert body["included_targets"] == 1
    assert body["has_more_targets"] is False
    assert "stale_after_seconds" not in body
    assert body["generated_at"].endswith("Z")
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


def test_overview_caps_failure_history_and_reports_group_outcomes(
    overview_admin_api: ApiHarness,
) -> None:
    harness = overview_admin_api
    csrf = _login(harness)
    with harness.sessions() as session:
        target = _target("overview-failures")
        session.add(target)
        session.commit()
    observed_at = datetime.now(UTC).replace(microsecond=0)
    for index in range(12):
        _add_run(
            harness.sessions,
            "overview-failures",
            status="failed",
            group="sessions",
            finished_at=observed_at - timedelta(seconds=12 - index),
            error_category="network",
        )

    response = harness.client.get("/api/v1/overview")
    assert response.status_code == 200
    body = response.json()
    assert len(body["recent_failures"]) == 10
    assert body["has_more_failures"] is True
    assert body["recent_failures"][0]["error_category"] == "network"
    groups = response.json()["targets"][0]["collection_groups"]
    assert [group["group"] for group in groups] == ["sessions"]
    assert groups[0]["status"] == "unreachable"
    assert (
        harness.client.post(
            "/api/v1/overview", headers={"Origin": "http://testserver", "X-CSRF-Token": csrf}
        ).status_code
        == 405
    )


def test_overview_counts_registered_enabled_and_bounded_cohort(
    overview_admin_api: ApiHarness,
) -> None:
    harness = overview_admin_api
    _login(harness)
    with harness.sessions() as session:
        for index in range(65):
            session.add(_target(f"cohort-{index:03d}"))
        disabled = _target("cohort-disabled")
        disabled.enabled = False
        session.add(disabled)
        session.commit()

    response = harness.client.get("/api/v1/overview")
    assert response.status_code == 200
    body = response.json()
    assert body["registered_targets"] == 66
    assert body["enabled_targets"] == 65
    assert body["included_targets"] == 64
    assert body["has_more_targets"] is True
    assert len(body["targets"]) == 64
    assert (
        body["healthy"]
        + body["degraded"]
        + body["unreachable"]
        + body["no_recent_success"]
        + body["stale"]
        + body["unavailable"]
        == body["included_targets"]
    )
    assert body["unavailable"] == 64
