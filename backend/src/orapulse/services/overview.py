"""Read and safely classify persisted collection state for the fleet overview."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from orapulse.core.time import utc_iso, utc_naive
from orapulse.models.collection import CollectionRun
from orapulse.oracle.errors import CollectionErrorCategory
from orapulse.repositories.overview import (
    OVERVIEW_GROUP_ORDER,
    OverviewData,
    OverviewRepository,
)
from orapulse.schemas.overview import (
    OverviewCollectionFailure,
    OverviewCollectionGroup,
    OverviewMetric,
    OverviewResponse,
    OverviewTarget,
    OverviewTargetStatus,
)

OverviewStatus = OverviewTargetStatus
_CONNECTIVITY_FAILURES = frozenset(
    {
        CollectionErrorCategory.NETWORK.value,
        CollectionErrorCategory.CONNECTION_LOST.value,
        CollectionErrorCategory.CONNECTION_FAILED.value,
    }
)
_SAFE_ERROR_CATEGORIES = frozenset(
    {
        "authentication",
        "insufficient_privileges",
        "view_unavailable",
        "unsupported_version",
        "query_timeout",
        "network",
        "connection_lost",
        "capacity",
        "central_database",
        "connection_failed",
        "invalid_result",
        "internal",
    }
)


@dataclass(frozen=True, slots=True)
class OverviewResult:
    """A response and per-target status counts from one persisted snapshot."""

    response: OverviewResponse
    statuses: dict[str, OverviewStatus]


def _stale_after(interval_seconds: int, jitter_seconds: float) -> timedelta:
    """Allow two missed cycles plus configured scheduler jitter and a small margin."""

    return timedelta(seconds=2 * interval_seconds + math.ceil(jitter_seconds) + 5)


def _is_connectivity_failure(latest_run: CollectionRun | None) -> bool:
    return (
        latest_run is not None
        and latest_run.status == "failed"
        and latest_run.error_category in _CONNECTIVITY_FAILURES
    )


def _group_status(
    *,
    last_success_at: datetime | None,
    latest_run: CollectionRun | None,
    interval_seconds: int | None,
    now: datetime,
    jitter_seconds: float,
) -> OverviewStatus:
    """Classify one collection group from its own schedule and latest run."""

    if last_success_at is None and latest_run is None:
        return "unavailable"

    if interval_seconds is None:
        failure_is_current = latest_run is not None
        success_is_stale = False
    else:
        stale_after = _stale_after(interval_seconds, jitter_seconds)
        failure_is_current = (
            latest_run is not None and utc_naive(latest_run.finished_at) >= now - stale_after
        )
        success_is_stale = (
            last_success_at is not None and utc_naive(last_success_at) < now - stale_after
        )

    if last_success_at is None:
        if latest_run is None:
            return "unavailable"
        if failure_is_current and _is_connectivity_failure(latest_run):
            return "unreachable"
        return "no_recent_success"

    if success_is_stale and failure_is_current and _is_connectivity_failure(latest_run):
        return "unreachable"
    if success_is_stale:
        return "stale"
    if (
        latest_run is not None
        and latest_run.status in {"failed", "partial"}
        and utc_naive(latest_run.finished_at) > utc_naive(last_success_at)
    ):
        return "degraded"
    return "healthy"


def _target_status(group_statuses: Sequence[OverviewStatus]) -> OverviewStatus:
    """Aggregate group outcomes without letting a healthy group hide a failing one."""

    if not group_statuses:
        return "unavailable"
    observed = set(group_statuses)
    if "healthy" in observed:
        return "healthy" if observed == {"healthy"} else "degraded"
    if "degraded" in observed:
        return "degraded"
    for candidate in ("unreachable", "stale", "no_recent_success"):
        if candidate in observed:
            return candidate  # type: ignore[return-value]
    return "unavailable"


def _order_groups(names: set[str]) -> list[str]:
    known = {name: index for index, name in enumerate(OVERVIEW_GROUP_ORDER)}
    return sorted(names, key=lambda name: (known.get(name, len(known)), name))


def _group_rows(
    target_id: str,
    *,
    data: OverviewData,
    intervals: Mapping[str, int],
    now: datetime,
    jitter_seconds: float,
) -> list[OverviewCollectionGroup]:
    schedules = {schedule.group_name: schedule for schedule in data.schedules.get(target_id, ())}
    runs = {
        group: run
        for (run_target_id, group), run in data.latest_runs_by_group.items()
        if run_target_id == target_id
    }
    rows: list[OverviewCollectionGroup] = []
    for group in _order_groups(set(schedules) | set(runs)):
        schedule = schedules.get(group)
        latest_run = runs.get(group)
        interval = intervals.get(group)
        last_success = schedule.last_success_at if schedule is not None else None
        rows.append(
            OverviewCollectionGroup(
                group=group,
                status=_group_status(
                    last_success_at=last_success,
                    latest_run=latest_run,
                    interval_seconds=interval,
                    now=now,
                    jitter_seconds=jitter_seconds,
                ),
                latest_run_status=(
                    latest_run.status
                    if latest_run is not None
                    and latest_run.status in {"success", "partial", "failed"}
                    else None
                ),
                latest_run_error_category=(
                    latest_run.error_category
                    if latest_run is not None
                    and latest_run.error_category in _SAFE_ERROR_CATEGORIES
                    else None
                ),
                latest_run_at=(utc_iso(latest_run.finished_at) if latest_run is not None else None),
                interval_seconds=interval,
                last_success_at=utc_iso(last_success) if last_success is not None else None,
                next_attempt_at=(
                    utc_iso(schedule.next_attempt_at) if schedule is not None else None
                ),
                consecutive_failures=(schedule.consecutive_failures if schedule is not None else 0),
            )
        )
    return rows


def _overview_data_to_response(
    data: OverviewData,
    *,
    now: datetime,
    intervals: Mapping[str, int],
    jitter_seconds: float,
) -> OverviewResult:
    statuses: dict[str, OverviewStatus] = {}
    targets: list[OverviewTarget] = []
    for target in data.targets:
        identity = data.identities.get(target.id)
        groups = _group_rows(
            target.id,
            data=data,
            intervals=intervals,
            now=now,
            jitter_seconds=jitter_seconds,
        )
        status = _target_status([group.status for group in groups])
        statuses[target.id] = status
        last_success = max(
            (
                schedule.last_success_at
                for schedule in data.schedules.get(target.id, ())
                if schedule.last_success_at is not None
            ),
            default=None,
        )
        last_sample = data.last_sample_at.get(target.id)
        targets.append(
            OverviewTarget(
                id=target.id,
                display_name=target.display_name,
                enabled=target.enabled,
                status=status,
                collection_groups=groups,
                database_name=identity.database_name if identity is not None else None,
                database_role=identity.database_role if identity is not None else None,
                open_mode=identity.open_mode if identity is not None else None,
                oracle_version=identity.oracle_version if identity is not None else None,
                instance_name=identity.instance_name if identity is not None else None,
                last_identity_at=utc_iso(identity.last_seen_at) if identity is not None else None,
                last_sample_at=utc_iso(last_sample) if last_sample is not None else None,
                last_success_at=utc_iso(last_success) if last_success is not None else None,
                metrics=[
                    OverviewMetric(
                        key=sample.metric_key,
                        value=str(sample.value) if sample.value is not None else None,
                        unit=sample.unit,
                        sampled_at=utc_iso(sample.sampled_at),
                        quality=sample.quality,
                    )
                    for sample in data.latest_metrics.get(target.id, ())
                ],
            )
        )
    failures = [
        OverviewCollectionFailure(
            database_id=run.target_id,
            display_name=display_name,
            group=run.group_name,
            failed_at=utc_iso(run.finished_at),
            error_category=(
                run.error_category if run.error_category in _SAFE_ERROR_CATEGORIES else None
            ),
        )
        for run, display_name in data.recent_failures
    ]
    return OverviewResult(
        response=OverviewResponse(
            generated_at=utc_iso(now),
            registered_targets=data.registered_targets,
            enabled_targets=data.enabled_targets,
            included_targets=len(targets),
            has_more_targets=data.has_more_targets,
            healthy=sum(status == "healthy" for status in statuses.values()),
            degraded=sum(status == "degraded" for status in statuses.values()),
            unreachable=sum(status == "unreachable" for status in statuses.values()),
            no_recent_success=sum(status == "no_recent_success" for status in statuses.values()),
            stale=sum(status == "stale" for status in statuses.values()),
            unavailable=sum(status == "unavailable" for status in statuses.values()),
            targets=targets,
            recent_failures=failures,
            has_more_failures=data.has_more_failures,
        ),
        statuses=statuses,
    )


def read_overview(
    session: Session,
    *,
    intervals: Mapping[str, int],
    now: datetime | None = None,
    jitter_seconds: float = 0.0,
) -> OverviewResult:
    """Build a bounded overview from persisted central-store state only."""

    if jitter_seconds < 0:
        raise ValueError("Collector jitter must not be negative")
    if any(interval < 1 for interval in intervals.values()):
        raise ValueError("Collector intervals must be positive")
    instant = now or datetime.now(UTC)
    if instant.tzinfo is None or instant.utcoffset() is None:
        raise ValueError("Overview clock must be timezone-aware")
    return _overview_data_to_response(
        OverviewRepository(session).fetch(),
        now=utc_naive(instant.astimezone(UTC)),
        intervals=intervals,
        jitter_seconds=jitter_seconds,
    )
