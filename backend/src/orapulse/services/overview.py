"""Read and safely classify persisted collection state for the fleet overview."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from orapulse.core.time import utc_iso, utc_naive
from orapulse.oracle.errors import CollectionErrorCategory
from orapulse.repositories.overview import OverviewData, OverviewRepository
from orapulse.schemas.overview import (
    OverviewCollectionFailure,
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


def _freshness_status(
    *,
    enabled: bool,
    last_success_at: datetime | None,
    latest_run_status: str | None,
    latest_run_error_category: str | None,
    latest_run_finished_at: datetime | None,
    now: datetime,
    stale_after: timedelta,
) -> OverviewStatus:
    if not enabled:
        return "unavailable"
    cutoff = utc_naive(now) - stale_after
    success_is_stale = last_success_at is not None and utc_naive(last_success_at) < cutoff
    connectivity_failed_recently = (
        latest_run_status == "failed"
        and latest_run_error_category in _CONNECTIVITY_FAILURES
        and latest_run_finished_at is not None
        and utc_naive(latest_run_finished_at) >= cutoff
    )
    if connectivity_failed_recently and (last_success_at is None or success_is_stale):
        return "unreachable"
    if last_success_at is None:
        return "no_recent_success" if latest_run_status is not None else "unavailable"
    if success_is_stale:
        return "stale"
    if latest_run_status == "failed":
        return "degraded"
    if latest_run_status == "partial":
        return "degraded"
    return "healthy"


def _overview_data_to_response(
    data: OverviewData,
    *,
    now: datetime,
    stale_after_seconds: int = 180,
) -> OverviewResult:
    stale_after = timedelta(seconds=stale_after_seconds)
    statuses: dict[str, OverviewStatus] = {}
    targets: list[OverviewTarget] = []
    for target in data.targets:
        identity = data.identities.get(target.id)
        latest_run = data.latest_runs.get(target.id)
        last_success = data.last_success_at.get(target.id)
        last_sample = data.last_sample_at.get(target.id)
        status = _freshness_status(
            enabled=target.enabled,
            last_success_at=last_success,
            latest_run_status=latest_run.status if latest_run is not None else None,
            latest_run_error_category=(
                latest_run.error_category if latest_run is not None else None
            ),
            latest_run_finished_at=(latest_run.finished_at if latest_run is not None else None),
            now=now,
            stale_after=stale_after,
        )
        statuses[target.id] = status
        targets.append(
            OverviewTarget(
                id=target.id,
                display_name=target.display_name,
                enabled=target.enabled,
                status=status,
                database_name=identity.database_name if identity is not None else None,
                database_role=identity.database_role if identity is not None else None,
                open_mode=identity.open_mode if identity is not None else None,
                oracle_version=identity.oracle_version if identity is not None else None,
                instance_name=identity.instance_name if identity is not None else None,
                last_identity_at=utc_iso(identity.last_seen_at) if identity is not None else None,
                last_sample_at=utc_iso(last_sample) if last_sample is not None else None,
                last_success_at=utc_iso(last_success) if last_success is not None else None,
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
            stale_after_seconds=stale_after_seconds,
            total_targets=data.total_targets,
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
    now: datetime | None = None,
    stale_after_seconds: int = 180,
) -> OverviewResult:
    """Build a bounded overview from persisted central-store state only."""

    if stale_after_seconds < 1:
        raise ValueError("Overview freshness window must be positive")
    instant = now or datetime.now(UTC)
    if instant.tzinfo is None or instant.utcoffset() is None:
        raise ValueError("Overview clock must be timezone-aware")
    return _overview_data_to_response(
        OverviewRepository(session).fetch(),
        now=utc_naive(instant.astimezone(UTC)),
        stale_after_seconds=stale_after_seconds,
    )
