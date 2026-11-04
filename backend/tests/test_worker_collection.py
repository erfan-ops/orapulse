"""Offline persistence, scheduling, lease, and isolation tests for the collector."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import Event
from typing import Any, cast

import pytest
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from orapulse.core.config import Settings
from orapulse.db.session import SessionFactory
from orapulse.models.collection import (
    CollectionRun,
    CollectionSchedule,
    DatabaseIdentity,
    MetricSample,
    SessionSample,
    TablespaceSample,
    TargetCapability,
    TopSqlSample,
)
from orapulse.models.target import MonitoredTarget
from orapulse.oracle.capabilities import CapabilityResult
from orapulse.oracle.collector import CollectedPart, TargetCollection
from orapulse.oracle.connections import (
    AuthenticationMode,
    TargetConnection,
    TargetConnectionManager,
)
from orapulse.oracle.errors import CapabilityStatus
from orapulse.oracle.metrics import IdentitySnapshot, MetricGroup, MetricValue
from orapulse.worker.repository import (
    acquire_collector_lease,
    due_groups,
    persist_collection,
    release_collector_lease,
    renew_collector_lease,
)
from orapulse.worker.scheduler import CollectorScheduler
from orapulse.worker.service import collect_target_group, collection_intervals

_NOW = datetime.now(UTC).replace(microsecond=0)


def _settings(**overrides: object) -> Settings:
    return Settings.model_validate(
        {
            "environment": "test",
            "collector_concurrency": 2,
            "collector_jitter_seconds": 0,
            "collector_failure_backoff_base_seconds": 5,
            "collector_failure_backoff_max_seconds": 12,
            **overrides,
        }
    )


def _target(target_id: str) -> MonitoredTarget:
    return MonitoredTarget(
        id=target_id,
        display_name=f"Database {target_id}",
        host="db.example.invalid",
        port=1521,
        service_name="orapulse_dev",
        username="monitor",
        encrypted_password="test-only-ciphertext-not-used-by-fake-adapter",
        authentication_mode=AuthenticationMode.PASSWORD.value,
        enabled=True,
        created_at=_NOW.replace(tzinfo=None),
        updated_at=_NOW.replace(tzinfo=None),
    )


def _identity(fingerprint: str = "a" * 64) -> IdentitySnapshot:
    return IdentitySnapshot(
        dbid="12345",
        database_name="ORAPULSE_TEST",
        database_role="PRIMARY",
        open_mode="READ WRITE",
        oracle_version="Oracle Database 19c",
        startup_time_reported="2026-11-01 08:00:00",
        instance_name="orapulse1",
        instance_number=1,
        host_name="oracle-test-host",
        fingerprint=fingerprint,
    )


def _part(
    group: MetricGroup,
    part_name: str,
    *,
    values: tuple[MetricValue, ...] = (),
    rows: tuple[Mapping[str, object], ...] = (),
    status: CapabilityStatus = CapabilityStatus.AVAILABLE,
    error_category: str | None = None,
) -> CollectedPart:
    return CollectedPart(
        CapabilityResult(f"{group.value}.{part_name}", status, error_category),
        values,
        1,
        rows,
    )


def _collection(
    target_id: str,
    group: MetricGroup,
    finished_at: datetime,
    parts: tuple[CollectedPart, ...],
    *,
    identity: IdentitySnapshot | None = None,
    success: bool = True,
    error_category: str | None = None,
) -> TargetCollection:
    return TargetCollection(
        target_id=target_id,
        group=group,
        started_at=finished_at - timedelta(seconds=1),
        finished_at=finished_at,
        identity=identity,
        parts=parts,
        success=success,
        error_category=error_category,
    )


class _FakeAdapter:
    """Return queued fake results without opening a target connection."""

    def __init__(
        self,
        responses: dict[tuple[str, MetricGroup], list[TargetCollection | Exception]],
    ) -> None:
        self._responses = {key: list(values) for key, values in responses.items()}

    def collect_read_only(
        self,
        target: TargetConnection,
        collector: object,
        *,
        row_limit: int,
        sql_row_limit: int,
        group: MetricGroup,
        target_id: str,
        now: datetime,
        include_sql_text: bool = False,
    ) -> TargetCollection:
        del collector, row_limit, sql_row_limit, now, include_sql_text
        assert target_id == target.target_id
        response = self._responses[(target.target_id, group)].pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class _RecordingExecutor:
    def __init__(self) -> None:
        self.submissions: list[tuple[Callable[..., object], tuple[object, ...]]] = []

    def submit(
        self,
        function: Callable[..., object],
        *args: object,
    ) -> Future[CollectionRun | None]:
        self.submissions.append((function, args))
        return Future()


def _counter(key: str, raw: int) -> MetricValue:
    unit = "centiseconds_per_second" if key.startswith("host.cpu_") else "count_per_second"
    raw_unit = "centiseconds" if key.startswith("host.cpu_") else "count"
    source = "V$OSSTAT" if key.startswith("host.cpu_") else "V$SYSSTAT"
    return MetricValue(key, None, Decimal(raw), "counter", unit, raw_unit, source)


def test_lease_is_exclusive_renewable_expirable_and_releasable(
    api_test_db: tuple[Any, SessionFactory],
) -> None:
    _, sessions = api_test_db
    at = datetime(2026, 11, 1, 12, 0)

    with sessions() as session:
        assert acquire_collector_lease(session, "collector-a", now=at, lease_seconds=15)
        session.commit()
    with sessions() as session:
        assert not acquire_collector_lease(
            session, "collector-b", now=at + timedelta(seconds=5), lease_seconds=15
        )
        assert not renew_collector_lease(
            session, "collector-b", now=at + timedelta(seconds=6), lease_seconds=15
        )
        assert renew_collector_lease(
            session, "collector-a", now=at + timedelta(seconds=6), lease_seconds=15
        )
        session.commit()
    with sessions() as session:
        assert acquire_collector_lease(
            session, "collector-b", now=at + timedelta(seconds=22), lease_seconds=15
        )
        release_collector_lease(session, "collector-b")
        session.commit()
    with sessions() as session:
        assert acquire_collector_lease(
            session, "collector-c", now=at + timedelta(seconds=23), lease_seconds=15
        )
        session.commit()


def test_due_groups_initialize_independent_schedules(
    api_test_db: tuple[Any, SessionFactory],
) -> None:
    _, sessions = api_test_db
    settings = _settings()
    target_id = "schedule-target"
    intervals = collection_intervals(settings)
    instant = _NOW
    with sessions() as session:
        session.add(_target(target_id))
        session.commit()
        assert due_groups(session, target_id, intervals, now=instant) == list(intervals)
        session.commit()
        for group, interval in intervals.items():
            schedule = session.get(CollectionSchedule, (target_id, group.value))
            assert schedule is not None
            schedule.next_attempt_at = instant.replace(tzinfo=None) + timedelta(seconds=interval)
        session.commit()
        assert due_groups(session, target_id, intervals, now=instant) == []
        workload = session.get(CollectionSchedule, (target_id, MetricGroup.WORKLOAD.value))
        assert workload is not None
        workload.next_attempt_at = instant.replace(tzinfo=None) - timedelta(seconds=1)
        session.commit()
        assert due_groups(session, target_id, intervals, now=instant) == [MetricGroup.WORKLOAD]


def test_persist_collection_caps_failure_backoff_and_resets_on_success(
    api_test_db: tuple[Any, SessionFactory],
) -> None:
    _, sessions = api_test_db
    target_id = "backoff-target"
    with sessions() as session:
        session.add(_target(target_id))
        session.commit()
        delays = (5, 10, 12, 12)
        for attempt, delay in enumerate(delays, start=1):
            finished = _NOW + timedelta(seconds=attempt * 20)
            failed = _collection(
                target_id,
                MetricGroup.WORKLOAD,
                finished,
                (),
                success=False,
                error_category="network",
            )
            run = persist_collection(
                session,
                failed,
                instance_fingerprint=None,
                interval_seconds=20,
                backoff_base_seconds=5,
                backoff_max_seconds=12,
            )
            session.commit()
            assert run.status == "failed"
            schedule = session.get(CollectionSchedule, (target_id, MetricGroup.WORKLOAD.value))
            assert schedule is not None
            assert schedule.consecutive_failures == attempt
            assert schedule.last_success_at is None
            assert schedule.next_attempt_at == finished.replace(tzinfo=None) + timedelta(
                seconds=delay
            )

        successful_at = _NOW + timedelta(seconds=120)
        success_part = _part(MetricGroup.WORKLOAD, "counters")
        successful = _collection(
            target_id,
            MetricGroup.WORKLOAD,
            successful_at,
            (success_part,),
            identity=_identity(),
        )
        success_run = persist_collection(
            session,
            successful,
            instance_fingerprint=_identity().fingerprint,
            interval_seconds=37,
        )
        session.commit()
        schedule = session.get(CollectionSchedule, (target_id, MetricGroup.WORKLOAD.value))

        assert success_run.status == "success"
        assert schedule is not None
        assert schedule.consecutive_failures == 0
        assert schedule.last_success_at == successful_at.replace(tzinfo=None)
        assert schedule.next_attempt_at == successful_at.replace(tzinfo=None) + timedelta(
            seconds=37
        )


def test_service_persists_metric_identity_capabilities_and_valid_counter_rates(
    api_test_db: tuple[Any, SessionFactory],
) -> None:
    _, sessions = api_test_db
    target_id = "counter-target"
    identity = _identity()
    first_at = _NOW + timedelta(seconds=5)
    second_at = first_at + timedelta(seconds=20)
    first_parts = (
        _part(
            MetricGroup.WORKLOAD,
            "counters",
            values=(_counter("workload.logical_reads", 100),),
        ),
        _part(
            MetricGroup.WORKLOAD,
            "host_cpu",
            values=(
                _counter("host.cpu_busy_time_cs", 1000),
                _counter("host.cpu_idle_time_cs", 9000),
            ),
        ),
    )
    second_parts = (
        _part(
            MetricGroup.WORKLOAD,
            "counters",
            values=(_counter("workload.logical_reads", 160),),
        ),
        _part(
            MetricGroup.WORKLOAD,
            "host_cpu",
            values=(
                _counter("host.cpu_busy_time_cs", 1100),
                _counter("host.cpu_idle_time_cs", 9300),
            ),
        ),
    )
    adapter = _FakeAdapter(
        {
            (target_id, MetricGroup.WORKLOAD): [
                _collection(
                    target_id, MetricGroup.WORKLOAD, first_at, first_parts, identity=identity
                ),
                _collection(
                    target_id, MetricGroup.WORKLOAD, second_at, second_parts, identity=identity
                ),
            ]
        }
    )

    with sessions() as session:
        target = _target(target_id)
        session.add(target)
        session.commit()
        first_run = collect_target_group(
            session, target, MetricGroup.WORKLOAD, _settings(), adapter, now=first_at
        )
        second_run = collect_target_group(
            session, target, MetricGroup.WORKLOAD, _settings(), adapter, now=second_at
        )

        samples = session.scalars(
            select(MetricSample)
            .where(MetricSample.target_id == target_id)
            .order_by(MetricSample.sampled_at, MetricSample.metric_key)
        ).all()
        by_run_and_key = {(sample.run_id, sample.metric_key): sample for sample in samples}
        identity_row = session.get(DatabaseIdentity, target_id)
        capability = session.get(TargetCapability, (target_id, "workload.counters"))
        schedule = session.get(CollectionSchedule, (target_id, MetricGroup.WORKLOAD.value))

        assert first_run.status == second_run.status == "success"
        assert first_run.metrics_count == 3
        assert second_run.metrics_count == 4
        assert identity_row is not None
        assert identity_row.instance_fingerprint == identity.fingerprint
        assert capability is not None and capability.status == CapabilityStatus.AVAILABLE.value
        assert schedule is not None and schedule.consecutive_failures == 0
        assert by_run_and_key[(first_run.id, "workload.logical_reads")].quality == "baseline"
        assert by_run_and_key[(second_run.id, "workload.logical_reads")].value == Decimal(3)
        assert by_run_and_key[(second_run.id, "host.cpu_busy_time_cs")].value == Decimal(5)
        assert by_run_and_key[(second_run.id, "host.cpu_idle_time_cs")].value == Decimal(15)
        assert by_run_and_key[(second_run.id, "host.cpu_percent")].value == Decimal(25)


def test_target_and_group_failures_are_isolated_and_safely_persisted(
    api_test_db: tuple[Any, SessionFactory],
) -> None:
    _, sessions = api_test_db
    failed_id = "failed-target"
    healthy_id = "healthy-target"
    healthy_at = _NOW + timedelta(seconds=10)
    healthy_metric = MetricValue(
        "memory.sga_bytes", Decimal(4096), Decimal(4096), "gauge", "bytes", "bytes", "V$SGA"
    )
    healthy_memory = _collection(
        failed_id,
        MetricGroup.MEMORY,
        healthy_at,
        (_part(MetricGroup.MEMORY, "memory", values=(healthy_metric,)),),
        identity=_identity(),
    )
    healthy_sessions = _collection(
        healthy_id,
        MetricGroup.SESSIONS,
        healthy_at,
        (_part(MetricGroup.SESSIONS, "summary"),),
        identity=_identity("b" * 64),
    )
    adapter = _FakeAdapter(
        {
            (failed_id, MetricGroup.SESSIONS): [SQLAlchemyError("ORA-12541: listener unavailable")],
            (failed_id, MetricGroup.MEMORY): [healthy_memory],
            (healthy_id, MetricGroup.SESSIONS): [healthy_sessions],
        }
    )

    with sessions() as session:
        failed_target = _target(failed_id)
        healthy_target = _target(healthy_id)
        session.add_all((failed_target, healthy_target))
        session.commit()
        failed_run = collect_target_group(
            session,
            failed_target,
            MetricGroup.SESSIONS,
            _settings(),
            adapter,
            now=_NOW,
        )
        healthy_run = collect_target_group(
            session,
            healthy_target,
            MetricGroup.SESSIONS,
            _settings(),
            adapter,
            now=_NOW,
        )
        recovered_group_run = collect_target_group(
            session,
            failed_target,
            MetricGroup.MEMORY,
            _settings(),
            adapter,
            now=healthy_at,
        )

        failed_schedule = session.get(CollectionSchedule, (failed_id, MetricGroup.SESSIONS.value))
        healthy_sample = session.scalar(
            select(MetricSample).where(
                MetricSample.target_id == healthy_id,
                MetricSample.metric_key == "sessions.total",
            )
        )
        recovery_sample = session.scalar(
            select(MetricSample).where(
                MetricSample.target_id == failed_id,
                MetricSample.metric_key == "memory.sga_bytes",
            )
        )

        assert failed_run.status == "failed"
        assert failed_run.error_category == "network"
        assert "ORA-12541" not in repr(failed_run)
        assert healthy_run.status == "success"
        assert recovered_group_run.status == "success"
        assert failed_schedule is not None and failed_schedule.consecutive_failures == 1
        assert healthy_sample is None  # The healthy sessions adapter returned no fabricated values.
        assert recovery_sample is not None and recovery_sample.value == Decimal(4096)


def test_diagnostic_rows_persist_in_bounded_sql_text_free_tables(
    api_test_db: tuple[Any, SessionFactory],
) -> None:
    _, sessions = api_test_db
    target_id = "diagnostic-target"
    sampled_at = _NOW + timedelta(seconds=5)
    session_rows = (
        {
            "sid": 51,
            "username": "APP_USER",
            "status": "ACTIVE",
            "program": "worker",
            "machine": "app-host",
            "sql_id": "a1b2c3",
            "event": "db file sequential read",
            "wait_class": "User I/O",
            "blocking_session": 42,
            "seconds_in_wait": 7,
        },
        {"sid": True, "username": "malformed", "status": "ACTIVE"},
        {"sid": -1, "username": "negative", "status": "ACTIVE"},
    )
    tablespace_rows = (
        {"tablespace_name": "USERS", "used_bytes": Decimal(100), "capacity_bytes": Decimal(500)},
    )
    temporary_rows = ({"tablespace_name": "USERS", "used_bytes": Decimal(25)},)
    top_sql_rows = (
        {
            "sql_id": "a1b2c3",
            "plan_hash_value": Decimal(123456789),
            "sql_text": "select *\nfrom dual where id = 1",
            "elapsed_time": Decimal(1000),
            "cpu_time": Decimal(500),
            "buffer_gets": Decimal(10),
            "executions": Decimal(2),
        },
    )
    results = {
        (target_id, MetricGroup.SESSIONS): _collection(
            target_id,
            MetricGroup.SESSIONS,
            sampled_at,
            (_part(MetricGroup.SESSIONS, "diagnostics", rows=session_rows),),
            identity=_identity(),
        ),
        (target_id, MetricGroup.STORAGE): _collection(
            target_id,
            MetricGroup.STORAGE,
            sampled_at,
            (
                _part(MetricGroup.STORAGE, "tablespaces", rows=tablespace_rows),
                _part(MetricGroup.STORAGE, "temporary", rows=temporary_rows),
            ),
            identity=_identity(),
        ),
        (target_id, MetricGroup.TOP_SQL): _collection(
            target_id,
            MetricGroup.TOP_SQL,
            sampled_at,
            (_part(MetricGroup.TOP_SQL, "top_sql", rows=top_sql_rows),),
            identity=_identity(),
        ),
    }
    adapter = _FakeAdapter({key: [value] for key, value in results.items()})

    with sessions() as session:
        target = _target(target_id)
        session.add(target)
        session.commit()
        for group in (MetricGroup.SESSIONS, MetricGroup.STORAGE, MetricGroup.TOP_SQL):
            run = collect_target_group(session, target, group, _settings(), adapter, now=sampled_at)
            assert run.status == "success"

        session_sample = session.scalar(
            select(SessionSample).where(SessionSample.target_id == target_id)
        )
        tablespace = session.scalar(
            select(TablespaceSample).where(TablespaceSample.target_id == target_id)
        )
        top_sql = session.scalar(select(TopSqlSample).where(TopSqlSample.target_id == target_id))

        assert session_sample is not None
        assert session_sample.sid == 51
        assert session_sample.blocking_session == 42
        assert session_sample.seconds_in_wait == 7
        assert not hasattr(session_sample, "sql_text")
        assert tablespace is not None
        assert tablespace.used_bytes == Decimal(100)
        assert tablespace.capacity_bytes == Decimal(500)
        assert tablespace.temp_used_bytes == Decimal(25)
        assert top_sql is not None
        assert top_sql.sql_id == "a1b2c3"
        assert top_sql.plan_hash_value == Decimal(123456789)
        # SQL text is stored only when the operator enables bounded text capture.
        assert top_sql.sql_text is None
        assert top_sql.elapsed_time_us == Decimal(1000)


def test_scheduler_dispatch_is_globally_bounded_and_limits_each_target_to_one_group(
    api_test_db: tuple[Any, SessionFactory],
) -> None:
    _, sessions = api_test_db
    settings = _settings(collector_concurrency=2)
    manager = TargetConnectionManager(settings)
    scheduler = CollectorScheduler(settings, sessions, manager, owner_id="test-owner")
    executor = _RecordingExecutor()
    stop_event = Event()
    target_ids = [f"scheduler-{index}" for index in range(5)]

    with sessions() as session:
        session.add_all(_target(target_id) for target_id in target_ids)
        session.commit()

    try:
        scheduler._dispatch_due(cast(ThreadPoolExecutor, executor), stop_event)  # noqa: SLF001
        submitted_ids = [str(args[0]) for _, args in executor.submissions]
        submitted_groups = [args[1] for _, args in executor.submissions]

        assert len(executor.submissions) == settings.collector_concurrency
        assert len(set(submitted_ids)) == settings.collector_concurrency
        assert len(set(submitted_groups)) == 1
        assert len(scheduler._active_targets) == settings.collector_concurrency  # noqa: SLF001
    finally:
        manager.close()


def test_scheduler_applies_capped_local_backoff_and_clears_after_recovery(
    api_test_db: tuple[Any, SessionFactory], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, sessions = api_test_db
    settings = _settings(
        collector_failure_backoff_base_seconds=5, collector_failure_backoff_max_seconds=12
    )
    manager = TargetConnectionManager(settings)
    scheduler = CollectorScheduler(settings, sessions, manager, owner_id="backoff-owner")
    clock = [100.0]
    monkeypatch.setattr("orapulse.worker.scheduler.monotonic", lambda: clock[0])
    key = ("backoff-target", MetricGroup.WORKLOAD)

    try:
        for failures, delay in enumerate((5, 10, 12, 12), start=1):
            future: Future[CollectionRun | None] = Future()
            future.set_exception(RuntimeError("synthetic adapter failure"))
            scheduler._pending[key] = future  # noqa: SLF001
            scheduler._active_targets.add(key[0])  # noqa: SLF001
            scheduler._harvest_completed()  # noqa: SLF001
            assert scheduler._local_failures[key] == failures  # noqa: SLF001
            assert scheduler._local_not_before[key] == clock[0] + delay  # noqa: SLF001

        recovered: Future[CollectionRun | None] = Future()
        recovered.set_result(None)
        scheduler._pending[key] = recovered  # noqa: SLF001
        scheduler._active_targets.add(key[0])  # noqa: SLF001
        scheduler._harvest_completed()  # noqa: SLF001
        assert key not in scheduler._local_failures  # noqa: SLF001
        assert key not in scheduler._local_not_before  # noqa: SLF001
    finally:
        manager.close()


def test_scheduler_releases_lease_after_a_clean_shutdown(
    api_test_db: tuple[Any, SessionFactory], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, sessions = api_test_db
    settings = _settings(collector_poll_interval_seconds=1)
    manager = TargetConnectionManager(settings)
    scheduler = CollectorScheduler(settings, sessions, manager, owner_id="shutdown-owner")
    lease_actions: list[bool | None] = []

    def lease_action(*, acquire: bool | None) -> bool:
        lease_actions.append(acquire)
        return True

    def stop_after_dispatch(executor: object, stop_event: Event) -> None:
        del executor
        stop_event.set()

    monkeypatch.setattr(scheduler, "_lease_action", lease_action)
    monkeypatch.setattr(scheduler, "_dispatch_due", stop_after_dispatch)
    try:
        scheduler.run(Event())
        assert lease_actions == [True, None]
    finally:
        manager.close()
