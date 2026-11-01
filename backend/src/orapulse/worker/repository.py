"""Central-store lease, target-discovery, scheduling, and result persistence."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from orapulse.models.collection import (
    CollectionRun,
    CollectionSchedule,
    CollectorLease,
    DatabaseIdentity,
    MetricSample,
    TargetCapability,
)
from orapulse.models.target import MonitoredTarget
from orapulse.oracle.collector import TargetCollection
from orapulse.oracle.metrics import METRIC_CATALOG, MetricGroup

LEASE_NAME = "main"


def utc_naive(value: datetime | None = None) -> datetime:
    """Convert a timestamp explicitly to UTC-naive for plain SQL TIMESTAMP storage."""

    instant = value or datetime.now(UTC)
    if instant.tzinfo is None:
        return instant
    return instant.astimezone(UTC).replace(tzinfo=None)


def ensure_lease_row(session: Session) -> None:
    """Create the singleton lease row once without rolling back caller state."""

    if session.get(CollectorLease, LEASE_NAME) is not None:
        return
    try:
        with session.begin_nested():
            session.add(CollectorLease(lease_name=LEASE_NAME, owner_id=None, lease_until=None))
            session.flush()
    except IntegrityError:
        # A concurrent collector may have inserted this singleton in the savepoint.
        if session.get(CollectorLease, LEASE_NAME) is None:
            raise


def acquire_collector_lease(
    session: Session,
    owner_id: str,
    *,
    now: datetime | None = None,
    lease_seconds: int = 60,
) -> bool:
    """Atomically take an expired or free row lease."""

    if not owner_id or len(owner_id) > 64:
        raise ValueError("Collector owner identifier is invalid")
    if not 15 <= lease_seconds <= 3600:
        raise ValueError("Collector lease must be between 15 and 3600 seconds")
    instant = utc_naive(now)
    ensure_lease_row(session)
    result = session.execute(
        update(CollectorLease)
        .where(
            CollectorLease.lease_name == LEASE_NAME,
            (CollectorLease.lease_until.is_(None)) | (CollectorLease.lease_until <= instant),
        )
        .values(owner_id=owner_id, lease_until=instant + timedelta(seconds=lease_seconds))
    )
    return cast(CursorResult[Any], result).rowcount == 1


def renew_collector_lease(
    session: Session,
    owner_id: str,
    *,
    now: datetime | None = None,
    lease_seconds: int = 60,
) -> bool:
    if not 15 <= lease_seconds <= 3600:
        raise ValueError("Collector lease must be between 15 and 3600 seconds")
    instant = utc_naive(now)
    result = session.execute(
        update(CollectorLease)
        .where(CollectorLease.lease_name == LEASE_NAME, CollectorLease.owner_id == owner_id)
        .values(lease_until=instant + timedelta(seconds=lease_seconds))
    )
    return cast(CursorResult[Any], result).rowcount == 1


def release_collector_lease(session: Session, owner_id: str) -> None:
    session.execute(
        update(CollectorLease)
        .where(CollectorLease.lease_name == LEASE_NAME, CollectorLease.owner_id == owner_id)
        .values(owner_id=None, lease_until=None)
    )


def active_targets(session: Session) -> list[MonitoredTarget]:
    """Return enabled registry records in stable order, capped at the product limit."""

    return list(
        session.scalars(
            select(MonitoredTarget)
            .where(MonitoredTarget.enabled.is_(True))
            .order_by(MonitoredTarget.id)
            .limit(64)
        ).all()
    )


def due_groups(
    session: Session,
    target_id: str,
    intervals: dict[MetricGroup, int],
    *,
    now: datetime | None = None,
) -> list[MetricGroup]:
    """Initialize schedule rows and return only groups whose next attempt is due."""

    instant = utc_naive(now)
    due: list[MetricGroup] = []
    for group, interval in intervals.items():
        if not 5 <= interval <= 86_400:
            raise ValueError("Collector interval is outside supported bounds")
        row = session.get(CollectionSchedule, (target_id, group.value))
        if row is None:
            row = CollectionSchedule(
                target_id=target_id,
                group_name=group.value,
                last_success_at=None,
                consecutive_failures=0,
                next_attempt_at=instant,
            )
            session.add(row)
            due.append(group)
        elif row.next_attempt_at <= instant:
            due.append(group)
    return due


def persist_collection(
    session: Session,
    result: TargetCollection,
    *,
    instance_fingerprint: str | None,
    interval_seconds: int,
    backoff_base_seconds: int = 15,
    backoff_max_seconds: int = 900,
) -> CollectionRun:
    """Persist one target/group result and capability rows in the caller's transaction."""

    if not 1 <= interval_seconds <= 86_400:
        raise ValueError("Collector interval is outside supported bounds")
    if not 1 <= backoff_base_seconds <= 900 or not 1 <= backoff_max_seconds <= 3600:
        raise ValueError("Collector backoff bounds are invalid")
    started = utc_naive(result.started_at)
    finished = utc_naive(result.finished_at)
    if finished < started:
        raise ValueError("Collection finish time precedes collection start")
    identity_fingerprint = result.identity.fingerprint if result.identity else instance_fingerprint
    run = CollectionRun(
        target_id=result.target_id,
        group_name=result.group.value,
        started_at=started,
        finished_at=finished,
        duration_ms=max(0, int((finished - started).total_seconds() * 1000)),
        status="failed" if not result.success else "partial" if result.partial else "success",
        error_category=result.error_category,
        metrics_count=len(result.values),
    )
    session.add(run)
    session.flush()
    for part in result.parts:
        capability = session.get(TargetCapability, (result.target_id, part.capability.key))
        if capability is None:
            session.add(
                TargetCapability(
                    target_id=result.target_id,
                    capability_key=part.capability.key,
                    status=part.capability.status.value,
                    error_category=part.capability.error_category,
                    checked_at=finished,
                )
            )
        else:
            capability.status = part.capability.status.value
            capability.error_category = part.capability.error_category
            capability.checked_at = finished

    if result.identity is not None:
        identity = session.get(DatabaseIdentity, result.target_id)
        if identity is None:
            identity = DatabaseIdentity(
                target_id=result.target_id,
                dbid=None,
                database_name=None,
                database_role=None,
                open_mode=None,
                oracle_version=None,
                startup_time_reported=None,
                instance_name=None,
                instance_number=None,
                host_name=None,
                instance_fingerprint=result.identity.fingerprint,
                last_seen_at=finished,
            )
            session.add(identity)
        for name in (
            "dbid",
            "database_name",
            "database_role",
            "open_mode",
            "oracle_version",
            "startup_time_reported",
            "instance_name",
            "instance_number",
            "host_name",
        ):
            setattr(identity, name, getattr(result.identity, name))
        identity.instance_fingerprint = result.identity.fingerprint
        identity.last_seen_at = finished
    elif instance_fingerprint is not None:
        identity = session.get(DatabaseIdentity, result.target_id)
        if identity is None:
            identity = DatabaseIdentity(
                target_id=result.target_id,
                dbid=None,
                database_name=None,
                database_role=None,
                open_mode=None,
                oracle_version=None,
                startup_time_reported=None,
                instance_name=None,
                instance_number=None,
                host_name=None,
                instance_fingerprint=instance_fingerprint,
                last_seen_at=finished,
            )
            session.add(identity)

    definitions = {item.key: item for item in METRIC_CATALOG}
    for metric in result.values:
        if metric.key not in definitions:
            continue
        session.add(
            MetricSample(
                target_id=result.target_id,
                run_id=run.id,
                metric_key=metric.key,
                dimension=metric.dimension,
                metric_kind=metric.kind,
                value=metric.value,
                raw_value=metric.raw_value,
                unit=metric.unit,
                raw_unit=metric.raw_unit,
                source=metric.source,
                quality=metric.quality,
                instance_fingerprint=identity_fingerprint,
                sampled_at=finished,
            )
        )

    schedule = session.get(CollectionSchedule, (result.target_id, result.group.value))
    if schedule is None:
        schedule = CollectionSchedule(
            target_id=result.target_id,
            group_name=result.group.value,
            last_success_at=None,
            consecutive_failures=0,
            next_attempt_at=finished,
        )
        session.add(schedule)
    if result.success:
        schedule.last_success_at = finished
        schedule.consecutive_failures = 0
        schedule.next_attempt_at = finished + timedelta(seconds=interval_seconds)
    else:
        schedule.consecutive_failures += 1
        schedule.next_attempt_at = finished + timedelta(
            seconds=min(
                backoff_max_seconds,
                backoff_base_seconds * (2 ** min(schedule.consecutive_failures - 1, 12)),
            )
        )
    return run
