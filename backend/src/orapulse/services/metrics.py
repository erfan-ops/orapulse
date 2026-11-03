"""Bounded metric-history and retention services."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy.orm import Session

from orapulse.core.config import Settings
from orapulse.core.time import utc_iso, utc_naive
from orapulse.models.collection import (
    CollectionRun,
    MetricSample,
    SessionSample,
    TablespaceSample,
    TopSqlSample,
)
from orapulse.repositories.metrics import MetricHistoryRepository
from orapulse.schemas.metrics import (
    MAX_HISTORY_POINTS_PER_SERIES,
    METRIC_DEFINITIONS,
    MetricHistoryPoint,
    MetricHistoryQuery,
    MetricHistoryResponse,
    MetricHistorySeries,
)


class HistoryDownsamplingPaginationError(Exception):
    """Raised when downsampling would return only a partial range."""


@dataclass(frozen=True, slots=True)
class HistoryResult:
    """Serializable bounded response for one sample page."""

    response: MetricHistoryResponse


def _kind(value: str) -> Literal["gauge", "counter"]:
    if value not in {"gauge", "counter"}:
        raise ValueError("Stored metric kind is invalid")
    return value


def _point(sample: MetricSample) -> MetricHistoryPoint:
    return MetricHistoryPoint(
        sampled_at=utc_iso(sample.sampled_at),
        value=sample.value,
        raw_value=sample.raw_value,
        unit=sample.unit,
        raw_unit=sample.raw_unit,
        kind=_kind(sample.metric_kind),
        quality=sample.quality,
        dimension=sample.dimension,
    )


def _downsample(
    samples: list[MetricSample],
    *,
    bucket_seconds: int,
    start: datetime,
) -> list[MetricHistoryPoint]:
    """Keep every null gap and each bucket's non-null extrema within input bounds."""

    if bucket_seconds <= 0:
        return [
            _point(sample)
            for sample in sorted(samples, key=lambda item: (item.sampled_at, item.id))
        ]

    buckets: dict[int, list[MetricSample]] = {}
    for sample in samples:
        offset = int((sample.sampled_at - start).total_seconds())
        bucket = max(0, offset // bucket_seconds)
        buckets.setdefault(bucket, []).append(sample)

    selected_samples: list[MetricSample] = []
    for bucket_samples in buckets.values():
        ordered = sorted(bucket_samples, key=lambda item: (item.sampled_at, item.id))
        non_null = [sample for sample in ordered if sample.value is not None]
        selected: dict[str, MetricSample] = {
            sample.id: sample for sample in ordered if sample.value is None
        }
        if non_null:
            minimum = min(non_null, key=lambda sample: sample.value)
            maximum = max(non_null, key=lambda sample: sample.value)
            if minimum.id == maximum.id:
                latest_non_null = non_null[-1]
                selected[latest_non_null.id] = latest_non_null
            else:
                selected[minimum.id] = minimum
                selected[maximum.id] = maximum
        selected_samples.extend(selected.values())
    return [
        _point(sample)
        for sample in sorted(selected_samples, key=lambda item: (item.sampled_at, item.id))
    ]


def _grouped(
    samples: list[MetricSample],
) -> dict[str, dict[tuple[str, str | None, str], list[MetricSample]]]:
    groups: dict[str, dict[tuple[str, str | None, str], list[MetricSample]]] = {}
    for sample in samples:
        # Include dimension and unit in the group key: series never mix units.
        key = (sample.unit, sample.dimension, sample.metric_kind)
        groups.setdefault(sample.metric_key, {}).setdefault(key, []).append(sample)
    return groups


def read_metric_history(
    session: Session,
    target_id: str,
    query: MetricHistoryQuery,
    *,
    intervals: Mapping[str, int],
) -> HistoryResult:
    """Read one page, downsampling each bounded metric/dimension series."""

    repository = MetricHistoryRepository(session)
    fetched = repository.fetch_page(
        target_id,
        tuple(query.keys),
        query.start,
        query.end,
        limit=query.limit + 1,
        before=query.before,
        before_id=query.before_id,
    )
    has_more = len(fetched) > query.limit
    if query.interval_seconds > 0 and has_more:
        raise HistoryDownsamplingPaginationError
    page = fetched[: query.limit]
    next_before = _point(page[-1]).sampled_at if has_more and page else None
    next_before_id = page[-1].id if has_more and page else None
    grouped = _grouped(page)
    response_series: list[MetricHistorySeries] = []
    for metric_key in query.keys:
        definition = METRIC_DEFINITIONS[metric_key]
        expected_interval = intervals[definition.group.value]
        dimensions = grouped.get(metric_key, {})
        if not dimensions:
            response_series.append(
                MetricHistorySeries(
                    key=metric_key,
                    dimension=None,
                    unit=definition.unit,
                    kind=_kind(definition.kind),
                    expected_interval_seconds=expected_interval,
                    points=[],
                )
            )
        for (unit, _dimension, kind), samples in sorted(
            dimensions.items(), key=lambda item: (item[0][1] or "", item[0][0])
        ):
            points = _downsample(
                samples,
                bucket_seconds=query.interval_seconds,
                start=query.start,
            )
            response_series.append(
                MetricHistorySeries(
                    key=metric_key,
                    dimension=_dimension,
                    unit=unit or definition.unit,
                    kind=_kind(kind),
                    expected_interval_seconds=expected_interval,
                    points=points,
                )
            )
    response = MetricHistoryResponse(
        database_id=target_id,
        start=utc_iso(query.start),
        end=utc_iso(query.end),
        interval_seconds=query.interval_seconds,
        max_points_per_series=MAX_HISTORY_POINTS_PER_SERIES,
        next_before=next_before,
        next_before_id=next_before_id,
        has_more=has_more,
        series=response_series,
    )
    return HistoryResult(response=response)


def cleanup_expired_storage(
    session: Session,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> dict[str, int]:
    """Delete up to one configured batch from each history table and empty run."""

    if now is not None and (now.tzinfo is None or now.utcoffset() is None):
        raise ValueError("Cleanup clock must be timezone-aware")
    instant = now or datetime.now(UTC)
    cutoff = utc_naive(instant - timedelta(days=settings.metrics_retention_days))
    repository = MetricHistoryRepository(session)
    limit = settings.metrics_retention_batch_size
    deleted = {
        "metric_samples": repository.delete_expired_rows(
            MetricSample, cutoff, limit=limit, timestamp_attribute="sampled_at"
        ),
    }
    deleted["session_samples"] = repository.delete_expired_rows(
        SessionSample, cutoff, limit=limit, timestamp_attribute="sampled_at"
    )
    deleted["tablespace_samples"] = repository.delete_expired_rows(
        TablespaceSample, cutoff, limit=limit, timestamp_attribute="sampled_at"
    )
    deleted["top_sql_samples"] = repository.delete_expired_rows(
        TopSqlSample, cutoff, limit=limit, timestamp_attribute="sampled_at"
    )
    deleted["collection_runs"] = repository.delete_expired_rows(
        CollectionRun,
        cutoff,
        limit=limit,
        timestamp_attribute="finished_at",
        require_empty_run=True,
    )
    return deleted
