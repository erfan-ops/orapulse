"""One scheduled read-only target collection with durable group-level outcomes."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Protocol

import structlog
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from orapulse.core.config import Settings
from orapulse.models.collection import (
    CollectionRun,
    DatabaseIdentity,
    MetricSample,
    SessionSample,
    TablespaceSample,
    TopSqlSample,
)
from orapulse.models.target import MonitoredTarget
from orapulse.oracle.capabilities import CapabilityResult
from orapulse.oracle.collector import (
    CollectedPart,
    OracleMetricCollector,
    TargetCollection,
    apply_counter_baselines,
)
from orapulse.oracle.connections import (
    AuthenticationMode,
    TargetConnection,
)
from orapulse.oracle.errors import (
    CapabilityStatus,
    CollectionErrorCategory,
    classify_oracle_error,
)
from orapulse.oracle.metrics import MetricGroup, MetricValue, safe_text
from orapulse.worker.repository import persist_collection, utc_naive

log = structlog.get_logger(__name__)


class TargetAdapter(Protocol):
    """Injectable production/fake target boundary."""

    def collect_read_only(
        self,
        target: TargetConnection,
        collector: OracleMetricCollector,
        *,
        row_limit: int,
        sql_row_limit: int,
        group: MetricGroup,
        target_id: str,
        now: datetime,
        include_sql_text: bool = False,
    ) -> TargetCollection: ...


def collection_intervals(settings: Settings) -> dict[MetricGroup, int]:
    """Return configured intervals keyed by fixed collector group."""

    configured = settings.collector_intervals
    return {group: configured[group.value] for group in MetricGroup}


def _target_connection(target: MonitoredTarget) -> TargetConnection:
    return TargetConnection(
        target_id=target.id,
        host=target.host,
        port=target.port,
        service_name=target.service_name,
        username=target.username,
        encrypted_password=target.encrypted_password,
        authentication_mode=AuthenticationMode(target.authentication_mode),
    )


def _counter_baselines(
    session: Session, target_id: str
) -> dict[tuple[str, str | None], tuple[Decimal, datetime, str | None]]:
    rows = session.scalars(
        select(MetricSample)
        .where(
            MetricSample.target_id == target_id,
            MetricSample.metric_kind == "counter",
            MetricSample.instance_fingerprint.is_not(None),
        )
        .order_by(MetricSample.sampled_at.desc(), MetricSample.id.desc())
        .limit(2000)
    ).all()
    baselines: dict[tuple[str, str | None], tuple[Decimal, datetime, str | None]] = {}
    for metric in rows:
        if metric.raw_value is None:
            continue
        key = (metric.metric_key, metric.dimension)
        if key not in baselines:
            baselines[key] = (
                Decimal(metric.raw_value),
                metric.sampled_at,
                metric.instance_fingerprint,
            )
    return baselines


def _optional_integer(value: object) -> int | None:
    """Convert an exact finite integer from a result row; malformed values stay unavailable."""

    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    if not number.is_finite() or number != number.to_integral_value():
        return None
    return int(number)


def _persist_session_rows(
    session: Session,
    target_id: str,
    run_id: str,
    rows: tuple[Mapping[str, object], ...],
    sampled_at: datetime,
) -> int:
    inserted = 0
    for row in rows[:200]:
        sid = _optional_integer(row.get("sid"))
        if sid is None or sid < 0:
            continue
        blocker = _optional_integer(row.get("blocking_session"))
        wait = _optional_integer(row.get("seconds_in_wait"))
        session.add(
            SessionSample(
                target_id=target_id,
                run_id=run_id,
                sid=sid,
                username=safe_text(row.get("username"), 128),
                status=safe_text(row.get("status"), 16),
                program=safe_text(row.get("program"), 128),
                machine=safe_text(row.get("machine"), 253),
                sql_id=safe_text(row.get("sql_id"), 13),
                event=safe_text(row.get("event"), 128),
                wait_class=safe_text(row.get("wait_class"), 64),
                blocking_session=blocker,
                seconds_in_wait=max(0, wait) if wait is not None else None,
                sampled_at=sampled_at,
            )
        )
        inserted += 1
    return inserted


def _persist_tablespace_rows(
    session: Session,
    target_id: str,
    run_id: str,
    tablespace_rows: tuple[Mapping[str, object], ...],
    temporary_rows: tuple[Mapping[str, object], ...],
    sampled_at: datetime,
) -> int:
    temporary: dict[str, Decimal] = {}
    for row in temporary_rows[:200]:
        name = safe_text(row.get("tablespace_name"), 128)
        try:
            amount = Decimal(str(row["used_bytes"]))
        except (KeyError, ValueError, TypeError, ArithmeticError):
            continue
        if name and amount.is_finite() and amount >= 0:
            temporary[name] = amount
    inserted = 0
    for row in tablespace_rows[:200]:
        name = safe_text(row.get("tablespace_name"), 128)
        try:
            used = Decimal(str(row["used_bytes"]))
            capacity = Decimal(str(row["capacity_bytes"]))
        except (KeyError, ValueError, TypeError, ArithmeticError):
            continue
        if not name or not used.is_finite() or not capacity.is_finite() or used < 0 or capacity < 0:
            continue
        session.add(
            TablespaceSample(
                target_id=target_id,
                run_id=run_id,
                tablespace_name=name,
                used_bytes=used,
                capacity_bytes=capacity,
                temp_used_bytes=temporary.get(name),
                sampled_at=sampled_at,
            )
        )
        inserted += 1
    return inserted


def _persist_top_sql_rows(
    session: Session,
    target_id: str,
    run_id: str,
    rows: tuple[Mapping[str, object], ...],
    sampled_at: datetime,
    *,
    capture_sql_text: bool,
    sql_text_max_chars: int,
) -> int:
    inserted = 0
    for row in rows[:100]:
        sql_id = safe_text(row.get("sql_id"), 13)
        if sql_id is None:
            continue
        try:
            elapsed = Decimal(str(row["elapsed_time"]))
            cpu = Decimal(str(row["cpu_time"]))
            gets = Decimal(str(row["buffer_gets"]))
            executions = Decimal(str(row["executions"]))
        except (KeyError, ValueError, TypeError, ArithmeticError):
            continue
        values = (elapsed, cpu, gets, executions)
        if not all(value.is_finite() and value >= 0 for value in values):
            continue
        session.add(
            TopSqlSample(
                target_id=target_id,
                run_id=run_id,
                sql_id=sql_id,
                plan_hash_value=_optional_integer(row.get("plan_hash_value")),
                sql_text=(
                    safe_text(row.get("sql_text"), sql_text_max_chars) if capture_sql_text else None
                ),
                elapsed_time_us=elapsed,
                cpu_time_us=cpu,
                buffer_gets=gets,
                executions=executions,
                sampled_at=sampled_at,
            )
        )
        inserted += 1
    return inserted


def _counter_predecessor(
    session: Session, target_id: str, group: MetricGroup
) -> tuple[datetime, str, MetricGroup] | None:
    previous_run = session.scalar(
        select(CollectionRun)
        .where(
            CollectionRun.target_id == target_id,
            CollectionRun.group_name == group.value,
            CollectionRun.status.in_(("success", "partial")),
        )
        .order_by(CollectionRun.finished_at.desc(), CollectionRun.id.desc())
        .limit(1)
    )
    if previous_run is None:
        return None
    fingerprints = session.scalars(
        select(MetricSample.instance_fingerprint)
        .where(
            MetricSample.run_id == previous_run.id,
            MetricSample.metric_kind == "counter",
            MetricSample.instance_fingerprint.is_not(None),
        )
        .distinct()
        .limit(2)
    ).all()
    if len(fingerprints) != 1 or fingerprints[0] is None:
        return None
    return previous_run.finished_at, fingerprints[0], group


def _derive_host_cpu_percent(
    values: tuple[MetricValue, ...], group: MetricGroup
) -> tuple[MetricValue, ...]:
    if group is not MetricGroup.WORKLOAD:
        return values
    by_key = {metric.key: metric for metric in values}
    busy = by_key.get("host.cpu_busy_time_cs")
    idle = by_key.get("host.cpu_idle_time_cs")
    if (
        busy is None
        or idle is None
        or busy.value is None
        or idle.value is None
        or busy.quality != "valid"
        or idle.quality != "valid"
    ):
        return values
    total = busy.value + idle.value
    if total <= 0:
        return values
    cpu = MetricValue(
        "host.cpu_percent",
        (busy.value * Decimal(100)) / total,
        None,
        "gauge",
        "percent",
        "percent",
        "V$OSSTAT",
        quality="valid",
    )
    return (*values, cpu)


def collect_target_group(
    session: Session,
    target: MonitoredTarget,
    group: MetricGroup,
    settings: Settings,
    adapter: TargetAdapter,
    *,
    now: datetime | None = None,
    collector: OracleMetricCollector | None = None,
) -> CollectionRun:
    """Collect a target/group and commit only that group's success or safe failure."""

    start = utc_naive(now)
    target_connection = _target_connection(target)
    try:
        raw_result = adapter.collect_read_only(
            target_connection,
            collector or OracleMetricCollector(),
            row_limit=settings.collector_max_rows,
            sql_row_limit=settings.collector_sql_max_rows,
            group=group,
            target_id=target.id,
            now=start.replace(tzinfo=UTC),
            include_sql_text=settings.collector_sql_text_enabled,
        )
        if not isinstance(raw_result, TargetCollection):
            raise TypeError("Collector adapter returned an invalid result")
        if raw_result.target_id not in {"", target.id}:
            raise ValueError("Collector result target did not match requested target")
        if raw_result.group is not group:
            raise ValueError("Collector result group did not match requested group")
        baselines = _counter_baselines(session, target.id)
        fingerprint = raw_result.identity.fingerprint if raw_result.identity else None
        if fingerprint is None:
            previous_identity = session.get(DatabaseIdentity, target.id)
            fingerprint = (
                previous_identity.instance_fingerprint if previous_identity is not None else None
            )
        persisted_predecessor = _counter_predecessor(session, target.id, group)
        values, _ = apply_counter_baselines(
            raw_result.values,
            baselines,
            raw_result.finished_at,
            fingerprint,
            predecessor=persisted_predecessor,
        )
        values = _derive_host_cpu_percent(values, group)
        enriched_parts: list[CollectedPart] = []
        offset = 0
        for part in raw_result.parts:
            enriched_parts.append(
                CollectedPart(
                    part.capability,
                    tuple(values[offset : offset + len(part.values)]),
                    part.duration_ms,
                    part.rows,
                )
            )
            offset += len(part.values)
        cpu_percent = next((value for value in values if value.key == "host.cpu_percent"), None)
        if cpu_percent is not None:
            host_part_index = next(
                (
                    index
                    for index, part in enumerate(enriched_parts)
                    if part.capability.key == "workload.host_cpu"
                ),
                None,
            )
            if host_part_index is None:
                enriched_parts.append(
                    CollectedPart(
                        CapabilityResult("workload.host_cpu", CapabilityStatus.AVAILABLE, None),
                        (cpu_percent,),
                        0,
                    )
                )
            else:
                host_part = enriched_parts[host_part_index]
                enriched_parts[host_part_index] = CollectedPart(
                    host_part.capability,
                    (*host_part.values, cpu_percent),
                    host_part.duration_ms,
                    host_part.rows,
                )
        result = TargetCollection(
            target.id,
            raw_result.group,
            raw_result.started_at,
            raw_result.finished_at,
            raw_result.identity,
            tuple(enriched_parts),
            raw_result.success,
            raw_result.error_category,
        )
        run = persist_collection(
            session,
            result,
            instance_fingerprint=fingerprint,
            interval_seconds=collection_intervals(settings)[group],
            backoff_base_seconds=settings.collector_failure_backoff_base_seconds,
            backoff_max_seconds=settings.collector_failure_backoff_max_seconds,
        )
        sampled_at = utc_naive(result.finished_at)
        if group is MetricGroup.SESSIONS:
            diagnostic_rows = next(
                (
                    part.rows
                    for part in result.parts
                    if part.capability.key.endswith(".diagnostics")
                ),
                (),
            )
            run.metrics_count += _persist_session_rows(
                session, target.id, run.id, diagnostic_rows, sampled_at
            )
        elif group is MetricGroup.STORAGE:
            by_part = {part.capability.key.rsplit(".", 1)[-1]: part.rows for part in result.parts}
            run.metrics_count += _persist_tablespace_rows(
                session,
                target.id,
                run.id,
                by_part.get("tablespaces", ()),
                by_part.get("temporary", ()),
                sampled_at,
            )
        elif group is MetricGroup.TOP_SQL:
            sql_rows = next(
                (part.rows for part in result.parts if part.capability.key.endswith(".top_sql")),
                (),
            )
            run.metrics_count += _persist_top_sql_rows(
                session,
                target.id,
                run.id,
                sql_rows,
                sampled_at,
                capture_sql_text=settings.collector_sql_text_enabled,
                sql_text_max_chars=settings.collector_sql_text_max_chars,
            )
        session.commit()
        return run
    except Exception as error:
        session.rollback()
        if isinstance(error, SQLAlchemyError):
            _, category = classify_oracle_error(error)
        elif isinstance(error, TimeoutError):
            category = CollectionErrorCategory.CAPACITY
        elif isinstance(error, (TypeError, ValueError, KeyError, ArithmeticError)):
            category = CollectionErrorCategory.INVALID_RESULT
        else:
            category = CollectionErrorCategory.INTERNAL
        finished = utc_naive()
        failure = TargetCollection(
            target.id,
            group,
            start,
            finished,
            None,
            (),
            False,
            category.value,
        )
        run = persist_collection(
            session,
            failure,
            instance_fingerprint=None,
            interval_seconds=collection_intervals(settings)[group],
            backoff_base_seconds=settings.collector_failure_backoff_base_seconds,
            backoff_max_seconds=settings.collector_failure_backoff_max_seconds,
        )
        session.commit()
        log.warning(
            "Oracle metric group collection failed",
            target_id=target.id,
            group=group.value,
            error_type=type(error).__name__,
        )
        return run
