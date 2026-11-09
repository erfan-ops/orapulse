"""Offline alert rule lifecycle, deduplication, cooldown, and API boundary tests."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine

from orapulse.core.config import Settings
from orapulse.core.time import utc_naive
from orapulse.db.session import SessionFactory
from orapulse.models.alerts import Alert, AlertEvent
from orapulse.models.collection import (
    CollectionRun,
    CollectionSchedule,
    MetricSample,
    SessionSample,
    TablespaceSample,
)
from orapulse.services.alerts import (
    ALERT_RULE_ORDER,
    AlertRuleKey,
    acknowledge_alert,
    cleanup_expired_alerts,
    default_thresholds,
    evaluate_alerts,
    reset_rule_override,
    update_rule_override,
)
from tests.test_metric_history import (
    BASE,
    ApiHarness,
    _add_viewer,
    _harness,
    _login,
    _target,
    _write_headers,
)

_TABLESPACE = AlertRuleKey.TABLESPACE_USAGE.value
_UNREACHABLE = AlertRuleKey.TARGET_UNREACHABLE.value
_STALE = AlertRuleKey.COLLECTION_STALE.value
_BLOCKING = AlertRuleKey.BLOCKING_SESSION.value


def _settings(**overrides: Any) -> Settings:
    return Settings.model_validate(overrides)


def _add_target(sessions: SessionFactory, target_id: str = "target-1") -> None:
    with sessions() as session:
        session.add(_target(target_id))
        session.commit()


def _add_run(
    sessions: SessionFactory,
    target_id: str,
    group: str,
    *,
    status: str = "success",
    finished_at: datetime = BASE,
    error_category: str | None = None,
) -> str:
    with sessions() as session:
        run = CollectionRun(
            target_id=target_id,
            group_name=group,
            started_at=utc_naive(finished_at - timedelta(seconds=1)),
            finished_at=utc_naive(finished_at),
            duration_ms=1_000,
            status=status,
            error_category=error_category,
            metrics_count=1,
        )
        session.add(run)
        session.commit()
        return run.id


def _add_tablespace_sample(
    sessions: SessionFactory,
    target_id: str,
    run_id: str,
    *,
    name: str = "USERS",
    used: Decimal = Decimal(85),
    capacity: Decimal = Decimal(100),
) -> str:
    with sessions() as session:
        sample = TablespaceSample(
            target_id=target_id,
            run_id=run_id,
            tablespace_name=name,
            used_bytes=used,
            capacity_bytes=capacity,
            sampled_at=utc_naive(BASE),
        )
        session.add(sample)
        session.commit()
        return sample.id


def _set_tablespace_used(sessions: SessionFactory, sample_id: str, used: Decimal) -> None:
    with sessions() as session:
        sample = session.get(TablespaceSample, sample_id)
        assert sample is not None
        sample.used_bytes = used
        session.commit()


def _add_schedule(
    sessions: SessionFactory, target_id: str, group: str, last_success_at: datetime | None
) -> None:
    with sessions() as session:
        session.add(
            CollectionSchedule(
                target_id=target_id,
                group_name=group,
                last_success_at=utc_naive(last_success_at) if last_success_at else None,
                consecutive_failures=0,
                next_attempt_at=utc_naive(BASE),
            )
        )
        session.commit()


def _set_schedule_success(
    sessions: SessionFactory, target_id: str, group: str, last_success_at: datetime
) -> None:
    with sessions() as session:
        schedule = session.get(CollectionSchedule, (target_id, group))
        assert schedule is not None
        schedule.last_success_at = utc_naive(last_success_at)
        session.commit()


def _add_metric_sample(
    sessions: SessionFactory,
    target_id: str,
    run_id: str,
    key: str,
    value: Decimal,
    *,
    dimension: str | None = None,
) -> None:
    with sessions() as session:
        session.add(
            MetricSample(
                target_id=target_id,
                run_id=run_id,
                metric_key=key,
                dimension=dimension,
                metric_kind="gauge",
                value=value,
                raw_value=value,
                unit="percent",
                raw_unit="percent",
                source="offline-test",
                quality="valid",
                sampled_at=utc_naive(BASE),
            )
        )
        session.commit()


def _add_session_sample(
    sessions: SessionFactory,
    target_id: str,
    run_id: str,
    *,
    sid: int = 7,
    blocker: int = 42,
    seconds: int = 400,
) -> str:
    with sessions() as session:
        sample = SessionSample(
            target_id=target_id,
            run_id=run_id,
            sid=sid,
            username="app",
            status="ACTIVE",
            program="app@host",
            machine="apphost",
            sql_id="abc123",
            event="enq: TX - row lock contention",
            wait_class="Application",
            blocking_session=blocker,
            seconds_in_wait=seconds,
            sampled_at=utc_naive(BASE),
        )
        session.add(sample)
        session.commit()
        return sample.id


def _set_session_wait(sessions: SessionFactory, sample_id: str, seconds: int) -> None:
    with sessions() as session:
        sample = session.get(SessionSample, sample_id)
        assert sample is not None
        sample.seconds_in_wait = seconds
        session.commit()


def _delete_session_sample(sessions: SessionFactory, sample_id: str) -> None:
    with sessions() as session:
        sample = session.get(SessionSample, sample_id)
        assert sample is not None
        session.delete(sample)
        session.commit()


def _evaluate(sessions: SessionFactory, settings: Settings, now: datetime = BASE) -> Any:
    with sessions() as session:
        result = evaluate_alerts(session, settings, now=now)
        session.commit()
        return result


def _alerts(sessions: SessionFactory, target_id: str = "target-1") -> list[Alert]:
    with sessions() as session:
        return list(
            session.query(Alert).filter(Alert.target_id == target_id).order_by(Alert.rule_key).all()
        )


def _events(sessions: SessionFactory, alert_id: str) -> list[AlertEvent]:
    with sessions() as session:
        return list(
            session.query(AlertEvent)
            .filter(AlertEvent.alert_id == alert_id)
            .order_by(AlertEvent.occurred_at, AlertEvent.id)
            .all()
        )


def test_tablespace_lifecycle_dedups_escalates_and_resolves_with_hysteresis(
    api_test_db: tuple[Engine, SessionFactory],
) -> None:
    _, sessions = api_test_db
    settings = _settings()
    _add_target(sessions)
    run_id = _add_run(sessions, "target-1", "storage")
    sample_id = _add_tablespace_sample(sessions, "target-1", run_id, used=Decimal(85))

    first = _evaluate(sessions, settings)
    assert (first.alerts_opened, first.alerts_escalated, first.alerts_resolved) == (1, 0, 0)
    alerts = _alerts(sessions)
    assert len(alerts) == 1
    alert = alerts[0]
    assert (alert.rule_key, alert.severity, alert.status) == (_TABLESPACE, "warning", "active")
    assert alert.dimension == "USERS"
    assert alert.observed_value == Decimal("85.000000")
    assert alert.threshold_value == Decimal("80.000000")
    assert [event.event_type for event in _events(sessions, alert.id)] == ["opened"]

    repeated = _evaluate(sessions, settings)
    assert repeated.alerts_opened == 0
    assert len(_alerts(sessions)) == 1
    assert [event.event_type for event in _events(sessions, alert.id)] == ["opened"]

    _set_tablespace_used(sessions, sample_id, Decimal(87))
    unchanged = _evaluate(sessions, settings)
    assert unchanged.alerts_escalated == 0
    assert _alerts(sessions)[0].severity == "warning"

    _set_tablespace_used(sessions, sample_id, Decimal(91))
    escalated = _evaluate(sessions, settings)
    assert escalated.alerts_escalated == 1
    assert _alerts(sessions)[0].severity == "critical"
    assert sorted(event.event_type for event in _events(sessions, alert.id)) == [
        "escalated",
        "opened",
    ]

    # 86% is below critical but inside the five-point hysteresis band, so it stays critical.
    _set_tablespace_used(sessions, sample_id, Decimal(86))
    held = _evaluate(sessions, settings)
    assert held.alerts_resolved == 0
    assert _alerts(sessions)[0].severity == "critical"

    # 84% is below critical: severity de-escalates, but 75% (warning minus hysteresis) still holds.
    _set_tablespace_used(sessions, sample_id, Decimal(84))
    warning_again = _evaluate(sessions, settings)
    assert warning_again.alerts_resolved == 0
    assert _alerts(sessions)[0].severity == "warning"

    _set_tablespace_used(sessions, sample_id, Decimal(74))
    resolved = _evaluate(sessions, settings)
    assert resolved.alerts_resolved == 1
    resolved_alert = _alerts(sessions)[0]
    assert resolved_alert.status == "resolved"
    assert resolved_alert.resolved_at is not None
    assert sorted(event.event_type for event in _events(sessions, alert.id)) == [
        "escalated",
        "opened",
        "resolved",
    ]


def test_cooldown_delays_reopen_of_a_recently_resolved_alert(
    api_test_db: tuple[Engine, SessionFactory],
) -> None:
    _, sessions = api_test_db
    settings = _settings(alert_cooldown_seconds=300)
    _add_target(sessions)
    run_id = _add_run(sessions, "target-1", "storage")
    sample_id = _add_tablespace_sample(sessions, "target-1", run_id, used=Decimal(95))

    _evaluate(sessions, settings)
    alert = _alerts(sessions)[0]
    assert (alert.severity, alert.status) == ("critical", "active")

    _set_tablespace_used(sessions, sample_id, Decimal(60))
    resolved = _evaluate(sessions, settings)
    assert resolved.alerts_resolved == 1
    assert _alerts(sessions)[0].status == "resolved"

    _set_tablespace_used(sessions, sample_id, Decimal(95))
    within_cooldown = _evaluate(sessions, settings, BASE + timedelta(seconds=60))
    assert within_cooldown.alerts_reopened == 0
    assert _alerts(sessions)[0].status == "resolved"

    after_cooldown = _evaluate(sessions, settings, BASE + timedelta(seconds=301))
    assert after_cooldown.alerts_reopened == 1
    reopened = _alerts(sessions)[0]
    assert reopened.status == "active"
    assert reopened.first_occurred_at == utc_naive(BASE + timedelta(seconds=301))
    assert sorted(event.event_type for event in _events(sessions, reopened.id)) == [
        "opened",
        "reopened",
        "resolved",
    ]


def test_unreachable_alert_opens_once_and_resolves_after_recovery(
    api_test_db: tuple[Engine, SessionFactory],
) -> None:
    _, sessions = api_test_db
    settings = _settings()
    _add_target(sessions)
    _add_run(
        sessions,
        "target-1",
        "sessions",
        status="failed",
        error_category="network",
    )

    first = _evaluate(sessions, settings)
    assert first.alerts_opened == 1
    alerts = _alerts(sessions)
    assert len(alerts) == 1
    assert alerts[0].rule_key == _UNREACHABLE
    assert alerts[0].severity == "critical"
    assert alerts[0].detail_code == "network"

    repeated = _evaluate(sessions, settings)
    assert repeated.alerts_opened == 0
    assert len(_alerts(sessions)) == 1

    _add_run(
        sessions,
        "target-1",
        "workload",
        finished_at=BASE + timedelta(seconds=10),
    )
    recovered = _evaluate(sessions, settings, BASE + timedelta(seconds=20))
    assert recovered.alerts_resolved == 1
    assert _alerts(sessions)[0].status == "resolved"


def test_stale_alert_uses_each_groups_own_freshness_window(
    api_test_db: tuple[Engine, SessionFactory],
) -> None:
    _, sessions = api_test_db
    settings = _settings()
    _add_target(sessions)
    _add_run(sessions, "target-1", "sessions")
    _add_schedule(sessions, "target-1", "sessions", BASE)

    first = _evaluate(sessions, settings, BASE + timedelta(seconds=100))
    assert first.alerts_opened == 1
    alert = _alerts(sessions)[0]
    assert alert.rule_key == _STALE
    assert alert.dimension == "sessions"
    assert alert.severity == "warning"
    assert alert.detail_code == "last_success_too_old"
    # No other group has a schedule or a run, so no speculative stale alerts exist.
    assert len(_alerts(sessions)) == 1

    _set_schedule_success(sessions, "target-1", "sessions", BASE + timedelta(seconds=120))
    recovered = _evaluate(sessions, settings, BASE + timedelta(seconds=130))
    assert recovered.alerts_resolved == 1
    assert _alerts(sessions)[0].status == "resolved"


def test_blocking_alert_waits_for_duration_and_resolves_when_pair_disappears(
    api_test_db: tuple[Engine, SessionFactory],
) -> None:
    _, sessions = api_test_db
    settings = _settings()
    _add_target(sessions)
    run_id = _add_run(sessions, "target-1", "sessions")
    sample_id = _add_session_sample(sessions, "target-1", run_id, seconds=100)

    below = _evaluate(sessions, settings)
    assert below.alerts_opened == 0
    assert _alerts(sessions) == []

    _set_session_wait(sessions, sample_id, 400)
    opened = _evaluate(sessions, settings)
    assert opened.alerts_opened == 1
    alert = _alerts(sessions)[0]
    assert alert.rule_key == _BLOCKING
    assert alert.dimension == "sid 7 blocked by 42"
    assert alert.observed_value == Decimal("400.000000")
    assert alert.threshold_value == Decimal("300.000000")

    # A dip inside the hysteresis band keeps the existing alert open rather than flapping.
    _set_session_wait(sessions, sample_id, 290)
    held = _evaluate(sessions, settings)
    assert held.alerts_resolved == 0
    assert _alerts(sessions)[0].status == "active"

    _delete_session_sample(sessions, sample_id)
    resolved = _evaluate(sessions, settings)
    assert resolved.alerts_resolved == 1
    assert _alerts(sessions)[0].status == "resolved"


def test_session_utilization_and_host_cpu_thresholds(
    api_test_db: tuple[Engine, SessionFactory],
) -> None:
    _, sessions = api_test_db
    settings = _settings()
    _add_target(sessions)
    sessions_run = _add_run(sessions, "target-1", "sessions")
    workload_run = _add_run(sessions, "target-1", "workload")
    _add_metric_sample(
        sessions,
        "target-1",
        sessions_run,
        "sessions.utilization",
        Decimal(85),
        dimension="sessions",
    )
    _add_metric_sample(
        sessions, "target-1", sessions_run, "sessions.limit", Decimal(100), dimension="sessions"
    )
    _add_metric_sample(
        sessions,
        "target-1",
        sessions_run,
        "sessions.utilization",
        Decimal(95),
        dimension="processes",
    )
    _add_metric_sample(
        sessions, "target-1", sessions_run, "sessions.limit", Decimal(100), dimension="processes"
    )
    _add_metric_sample(sessions, "target-1", workload_run, "host.cpu_percent", Decimal(76))

    result = _evaluate(sessions, settings)
    assert result.alerts_opened == 3
    by_rule = {(alert.rule_key, alert.dimension): alert for alert in _alerts(sessions)}
    utilization = by_rule[(AlertRuleKey.SESSION_UTILIZATION.value, "sessions")]
    assert (utilization.severity, utilization.observed_value) == (
        "warning",
        Decimal("85.000000"),
    )
    processes = by_rule[(AlertRuleKey.SESSION_UTILIZATION.value, "processes")]
    assert processes.severity == "critical"
    host = by_rule[(AlertRuleKey.HOST_CPU.value, None)]
    assert (host.severity, host.observed_value) == ("warning", Decimal("76.000000"))


def test_per_target_override_disables_and_restores_a_rule(
    api_test_db: tuple[Engine, SessionFactory],
) -> None:
    _, sessions = api_test_db
    settings = _settings(alert_cooldown_seconds=0)
    _add_target(sessions)
    run_id = _add_run(sessions, "target-1", "storage")
    _add_tablespace_sample(sessions, "target-1", run_id, used=Decimal(65))

    with sessions() as session:
        rule = update_rule_override(
            session,
            settings,
            "target-1",
            _TABLESPACE,
            enabled=None,
            warning_threshold=Decimal(50),
            critical_threshold=Decimal(60),
        )
        session.commit()
    assert rule is not None
    assert rule.warning_threshold == Decimal(50)
    assert rule.critical_threshold == Decimal(60)
    assert rule.overridden is True

    _evaluate(sessions, settings)
    alert = _alerts(sessions)[0]
    assert (alert.severity, alert.threshold_value) == ("critical", Decimal("60.000000"))

    with sessions() as session:
        update_rule_override(
            session,
            settings,
            "target-1",
            _TABLESPACE,
            enabled=False,
            warning_threshold=None,
            critical_threshold=None,
        )
        session.commit()
    disabled = _evaluate(sessions, settings)
    assert disabled.alerts_resolved == 1
    assert _alerts(sessions)[0].status == "resolved"

    with sessions() as session:
        sample = session.query(TablespaceSample).one()
        sample.used_bytes = Decimal(99)
        session.commit()
    assert _evaluate(sessions, settings).alerts_opened == 0

    with sessions() as session:
        restored = reset_rule_override(session, settings, "target-1", _TABLESPACE)
        session.commit()
    assert restored is not None
    assert restored.overridden is False
    assert restored.enabled is True
    reapplied = _evaluate(sessions, settings)
    assert reapplied.alerts_opened + reapplied.alerts_reopened == 1
    assert _alerts(sessions)[0].status == "active"


def test_rule_override_validation_rejects_unsafe_configuration(
    api_test_db: tuple[Engine, SessionFactory],
) -> None:
    _, sessions = api_test_db
    settings = _settings()
    _add_target(sessions)

    with sessions() as session, pytest.raises(ValueError, match="Unknown alert rule"):
        update_rule_override(
            session,
            settings,
            "target-1",
            "arbitrary_sql",
            enabled=True,
            warning_threshold=None,
            critical_threshold=None,
        )
    with sessions() as session, pytest.raises(ValueError, match="does not accept thresholds"):
        update_rule_override(
            session,
            settings,
            "target-1",
            _UNREACHABLE,
            enabled=None,
            warning_threshold=Decimal(10),
            critical_threshold=None,
        )
    with sessions() as session, pytest.raises(ValueError, match="warning threshold"):
        update_rule_override(
            session,
            settings,
            "target-1",
            _TABLESPACE,
            enabled=None,
            warning_threshold=Decimal(95),
            critical_threshold=Decimal(90),
        )


def test_acknowledgement_requires_active_alert_and_is_idempotent(
    api_test_db: tuple[Engine, SessionFactory],
) -> None:
    _, sessions = api_test_db
    _add_target(sessions)
    with sessions() as session:
        session.add(
            Alert(
                target_id="target-1",
                rule_key=_TABLESPACE,
                fingerprint=f"{_TABLESPACE}:USERS",
                dimension="USERS",
                severity="warning",
                status="active",
                observed_value=Decimal(85),
                threshold_value=Decimal(80),
                first_occurred_at=utc_naive(BASE),
                last_occurred_at=utc_naive(BASE),
            )
        )
        session.commit()
        alert = session.query(Alert).one()
        alert_id = alert.id

    with sessions() as session:
        first = acknowledge_alert(session, alert_id, "user-1", now=BASE)
        session.commit()
    assert first is not None
    with sessions() as session:
        repeated = acknowledge_alert(session, alert_id, "user-2", now=BASE)
        session.commit()
    assert repeated is not None
    assert repeated.acknowledged_by == "user-1"
    assert [event.event_type for event in _events(sessions, alert_id)] == ["acknowledged"]

    with sessions() as session:
        row = session.get(Alert, alert_id)
        assert row is not None
        row.status = "resolved"
        row.resolved_at = utc_naive(BASE)
        session.commit()
    with sessions() as session, pytest.raises(ValueError, match="Only active alerts"):
        acknowledge_alert(session, alert_id, "user-1", now=BASE)


def test_alert_retention_deletes_expired_events_and_resolved_alerts(
    api_test_db: tuple[Engine, SessionFactory],
) -> None:
    _, sessions = api_test_db
    settings = _settings(alerts_retention_days=180)
    _add_target(sessions)
    old = utc_naive(BASE - timedelta(days=400))
    with sessions() as session:
        resolved = Alert(
            target_id="target-1",
            rule_key=_TABLESPACE,
            fingerprint=f"{_TABLESPACE}:OLD",
            dimension="OLD",
            severity="warning",
            status="resolved",
            first_occurred_at=old,
            last_occurred_at=old,
            resolved_at=old,
        )
        active = Alert(
            target_id="target-1",
            rule_key=_TABLESPACE,
            fingerprint=f"{_TABLESPACE}:ACTIVE",
            dimension="ACTIVE",
            severity="warning",
            status="active",
            first_occurred_at=old,
            last_occurred_at=old,
        )
        session.add_all([resolved, active])
        session.flush()
        session.add(
            AlertEvent(
                alert_id=resolved.id,
                target_id="target-1",
                event_type="opened",
                severity="warning",
                occurred_at=old,
            )
        )
        session.commit()

    with sessions() as session:
        deleted_events, deleted_alerts = cleanup_expired_alerts(session, settings)
        session.commit()
    assert (deleted_events, deleted_alerts) == (1, 1)
    remaining = _alerts(sessions)
    assert [alert.fingerprint for alert in remaining] == [f"{_TABLESPACE}:ACTIVE"]


def test_rule_catalog_covers_every_default_threshold() -> None:
    defaults = default_thresholds(_settings())
    assert set(defaults) == set(ALERT_RULE_ORDER)
    assert defaults[AlertRuleKey.TABLESPACE_USAGE].warning == Decimal("80.0")
    assert defaults[AlertRuleKey.HOST_CPU].critical == Decimal("90.0")
    assert defaults[AlertRuleKey.BLOCKING_SESSION].warning == Decimal("300")
    assert defaults[AlertRuleKey.TARGET_UNREACHABLE].warning is None


def test_alert_writes_compile_for_oracle_19c() -> None:
    from sqlalchemy import insert
    from sqlalchemy.dialects import oracle

    statement = insert(Alert).values(
        target_id="target-1",
        rule_key=_TABLESPACE,
        fingerprint=f"{_TABLESPACE}:USERS",
        dimension="USERS",
        severity="warning",
        status="active",
        observed_value=Decimal(85),
        threshold_value=Decimal(80),
        first_occurred_at=utc_naive(BASE),
        last_occurred_at=utc_naive(BASE),
    )
    compiled = str(statement.compile(dialect=oracle.dialect()))
    assert "INSERT INTO op_alerts" in compiled
    assert "RETURNING" not in compiled.upper()


@pytest.fixture
def alert_api(
    monkeypatch: pytest.MonkeyPatch,
    api_test_db: tuple[Engine, SessionFactory],
    api_settings: Settings,
) -> Iterator[ApiHarness]:
    harness = _harness(monkeypatch, api_test_db, api_settings)
    with harness.client:
        yield harness


def test_alert_api_views_acknowledgement_and_role_boundaries(alert_api: ApiHarness) -> None:
    admin_csrf = _login(alert_api)
    _add_viewer(alert_api)
    with alert_api.sessions() as session:
        target = _target("target-1")
        session.add(target)
        alert = Alert(
            target_id="target-1",
            rule_key=_TABLESPACE,
            fingerprint=f"{_TABLESPACE}:USERS",
            dimension="USERS",
            severity="warning",
            status="active",
            observed_value=Decimal(85),
            threshold_value=Decimal(80),
            first_occurred_at=utc_naive(BASE),
            last_occurred_at=utc_naive(BASE),
        )
        session.add(alert)
        session.flush()
        session.add(
            AlertEvent(
                alert_id=alert.id,
                target_id="target-1",
                event_type="opened",
                severity="warning",
                occurred_at=utc_naive(BASE),
            )
        )
        session.commit()
        alert_id = alert.id

    listing = alert_api.client.get("/api/v1/alerts", params={"status": "active"})
    assert listing.status_code == 200
    payload = listing.json()
    assert payload["total"] == 1
    assert payload["items"][0]["target_name"] == "History target-1"
    assert payload["items"][0]["rule_title"] == "Tablespace usage"
    assert payload["items"][0]["threshold_label"] == "80%"
    assert alert_api.client.get("/api/v1/alerts", params={"offset": 100_001}).status_code == 422

    summary = alert_api.client.get("/api/v1/alerts/summary")
    assert summary.status_code == 200
    assert summary.json()["active_warning"] == 1
    assert summary.json()["targets"] == [
        {
            "target_id": "target-1",
            "display_name": "History target-1",
            "active_warning": 1,
            "active_critical": 0,
        }
    ]

    catalog = alert_api.client.get("/api/v1/alert-rules")
    assert catalog.status_code == 200
    assert {item["key"] for item in catalog.json()["rules"]} == {
        key.value for key in ALERT_RULE_ORDER
    }
    assert all(item["title"] for item in catalog.json()["rules"])

    detail = alert_api.client.get(f"/api/v1/alerts/{alert_id}")
    assert detail.status_code == 200
    assert [event["event_type"] for event in detail.json()["events"]] == ["opened"]
    assert alert_api.client.get("/api/v1/alerts/unknown").status_code == 404

    # Acknowledgement is an Admin-only write and Viewer sessions cannot perform it.
    viewer_csrf = _login(alert_api, "viewer", "a-placeholder-password-for-viewer-test")
    denied = alert_api.client.post(
        f"/api/v1/alerts/{alert_id}/acknowledge",
        headers=_write_headers(viewer_csrf),
    )
    assert denied.status_code == 403

    admin_csrf = _login(alert_api)
    acknowledged = alert_api.client.post(
        f"/api/v1/alerts/{alert_id}/acknowledge",
        headers=_write_headers(admin_csrf),
    )
    assert acknowledged.status_code == 200
    assert acknowledged.json()["alert"]["acknowledged_by"] == "history-admin"
    event_types = [event["event_type"] for event in acknowledged.json()["events"]]
    assert sorted(event_types) == ["acknowledged", "opened"]

    repeated = alert_api.client.post(
        f"/api/v1/alerts/{alert_id}/acknowledge",
        headers=_write_headers(admin_csrf),
    )
    assert repeated.status_code == 200
    assert [event["event_type"] for event in repeated.json()["events"]].count("acknowledged") == 1


def test_alert_rule_api_patch_validation_and_reset(alert_api: ApiHarness) -> None:
    csrf = _login(alert_api)
    with alert_api.sessions() as session:
        session.add(_target("target-1"))
        session.commit()
    headers = _write_headers(csrf)
    path = f"/api/v1/databases/target-1/alert-rules/{_TABLESPACE}"

    initial = alert_api.client.get("/api/v1/databases/target-1/alert-rules")
    assert initial.status_code == 200
    assert len(initial.json()["rules"]) == len(ALERT_RULE_ORDER)
    assert initial.json()["rules"][0]["key"] in {key.value for key in ALERT_RULE_ORDER}

    patched = alert_api.client.patch(
        path,
        json={"warning_threshold": "50", "critical_threshold": "60"},
        headers=headers,
    )
    assert patched.status_code == 200
    rule = patched.json()["rule"]
    assert rule["overridden"] is True
    assert Decimal(rule["warning_threshold"]) == Decimal(50)
    assert Decimal(rule["critical_threshold"]) == Decimal(60)

    invalid = alert_api.client.patch(path, json={"warning_threshold": "70"}, headers=headers)
    assert invalid.status_code == 422

    reset = alert_api.client.delete(path, headers=headers)
    assert reset.status_code == 200
    assert reset.json()["rule"]["overridden"] is False
    assert Decimal(reset.json()["rule"]["warning_threshold"]) == Decimal("80.0")

    missing = alert_api.client.patch(
        "/api/v1/databases/unknown/alert-rules/" + _TABLESPACE,
        json={"enabled": False},
        headers=headers,
    )
    assert missing.status_code == 404
