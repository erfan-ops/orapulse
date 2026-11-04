"""Bounded fixed-query adapter for one monitored Oracle database."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from time import monotonic
from typing import Any, Protocol

from sqlalchemy.exc import SQLAlchemyError

from orapulse.oracle.capabilities import CapabilityResult
from orapulse.oracle.errors import CapabilityStatus, classify_oracle_error
from orapulse.oracle.metrics import (
    DEFINITIONS_BY_GROUP,
    GROUP_QUERY_PARTS,
    TOP_SQL_TEXT_QUERY,
    IdentitySnapshot,
    MetricGroup,
    MetricValue,
    identity_from_row,
    normalize_resource_limits,
    normalize_rows,
)


class ReadOnlyOracleConnection(Protocol):
    """Subset of SQLAlchemy's read-only target connection used by the adapter."""

    def execute(self, statement: Any, parameters: dict[str, int] | None = None) -> Any: ...


@dataclass(frozen=True, slots=True)
class CollectedPart:
    """Per-query capability state, bounded raw projections, and normalized values."""

    capability: CapabilityResult
    values: tuple[MetricValue, ...]
    duration_ms: int
    rows: tuple[Mapping[str, object], ...] = ()


@dataclass(frozen=True, slots=True)
class TargetCollection:
    """One target/group collection result including partial capability degradation."""

    target_id: str
    group: MetricGroup
    started_at: datetime
    finished_at: datetime
    identity: IdentitySnapshot | None
    parts: tuple[CollectedPart, ...]
    success: bool
    error_category: str | None

    @property
    def values(self) -> tuple[MetricValue, ...]:
        return tuple(value for part in self.parts for value in part.values)

    @property
    def partial(self) -> bool:
        return any(part.capability.status is not CapabilityStatus.AVAILABLE for part in self.parts)


class OracleMetricCollector:
    """Execute only documented SELECT statements through a read-only connection."""

    def collect(
        self,
        connection: ReadOnlyOracleConnection,
        group: MetricGroup,
        *,
        target_id: str = "",
        row_limit: int,
        sql_row_limit: int,
        include_sql_text: bool = False,
        now: datetime | None = None,
    ) -> TargetCollection:
        if not 1 <= row_limit <= 200 or not 1 <= sql_row_limit <= 100:
            raise ValueError("Oracle collector row limit is outside supported bounds")
        started_at = now or datetime.now(UTC)
        if started_at.tzinfo is None:
            started_at = started_at.replace(tzinfo=UTC)
        started_at = started_at.astimezone(UTC)
        group_queries = GROUP_QUERY_PARTS[group]
        if include_sql_text and group is MetricGroup.TOP_SQL:
            group_queries = (TOP_SQL_TEXT_QUERY,)
        identity_query = GROUP_QUERY_PARTS[MetricGroup.IDENTITY][0]
        identity: IdentitySnapshot | None = None
        identity_started = monotonic()
        try:
            identity_row = connection.execute(identity_query.statement).mappings().one()
            identity = identity_from_row(identity_row)
            identity_status = CapabilityStatus.AVAILABLE
            identity_error = None
        except SQLAlchemyError as error:
            identity_status, category = classify_oracle_error(error)
            identity_error = category.value
        except (KeyError, TypeError, ValueError, ArithmeticError):
            identity_status = CapabilityStatus.UNAVAILABLE
            identity_error = "invalid_result"
        identity_duration = max(0, int((monotonic() - identity_started) * 1000))
        identity_part = CollectedPart(
            CapabilityResult("identity.identity", identity_status, identity_error),
            (),
            identity_duration,
        )
        if group is MetricGroup.IDENTITY:
            finished_at = datetime.now(UTC)
            return TargetCollection(
                target_id,
                group,
                started_at,
                finished_at,
                identity,
                (identity_part,),
                identity_status is CapabilityStatus.AVAILABLE,
                identity_error,
            )

        # Every query in a group is isolated. Successful components are retained even if
        # a separate optional view/privilege is absent.
        parts: list[CollectedPart] = [identity_part]
        for query in group_queries:
            query_started = monotonic()
            try:
                bounded_limit = sql_row_limit if group is MetricGroup.TOP_SQL else row_limit
                parameters: dict[str, int] = {"row_limit": bounded_limit} if query.bounded else {}
                result = connection.execute(query.statement, parameters)
                rows = list(result.mappings().fetchmany(bounded_limit + 1))
                if len(rows) > bounded_limit:
                    raise ValueError("Oracle collector result exceeded configured row bound")
                if query.part == "diagnostics":
                    normalized: list[MetricValue] = []
                elif query.part == "host_cpu":
                    normalized = normalize_rows(MetricGroup.WORKLOAD, rows, max_rows=row_limit)
                elif query.part == "temporary":
                    normalized = []
                    for row in rows:
                        tablespace = str(row["tablespace_name"])[:128]
                        raw = row["used_bytes"]
                        try:
                            amount = Decimal(str(raw))
                        except (ValueError, ArithmeticError):
                            continue
                        if tablespace and amount.is_finite() and amount >= 0:
                            normalized.append(
                                MetricValue(
                                    "storage.temp_used_bytes",
                                    amount,
                                    amount,
                                    "gauge",
                                    "bytes",
                                    "bytes",
                                    "V$TEMP_SPACE_HEADER",
                                    tablespace,
                                )
                            )
                elif query.part == "resource_limits":
                    normalized = normalize_resource_limits(rows, max_rows=row_limit)
                else:
                    normalized = normalize_rows(group, rows, max_rows=row_limit)
                status = CapabilityStatus.AVAILABLE
                category_value = None
            except SQLAlchemyError as error:
                rows = []
                status, category = classify_oracle_error(error)
                category_value = category.value
                normalized = []
            except ValueError as error:
                rows = []
                if str(error) == "Oracle collector result exceeded configured row bound":
                    status = CapabilityStatus.UNAVAILABLE
                    category_value = "invalid_result"
                    normalized = []
                else:
                    raise
            except (KeyError, TypeError, ArithmeticError):
                rows = []
                status = CapabilityStatus.UNAVAILABLE
                category_value = "invalid_result"
                normalized = []
            duration = max(0, int((monotonic() - query_started) * 1000))
            part = CollectedPart(
                CapabilityResult(f"{group.value}.{query.part}", status, category_value),
                tuple(normalized),
                duration,
                tuple(rows)
                if query.part in {"diagnostics", "tablespaces", "temporary", "top_sql"}
                else (),
            )
            parts.append(part)
        finished_at = datetime.now(UTC)
        success = any(
            part.capability.status is CapabilityStatus.AVAILABLE
            for part in parts
            if part.capability.key != "identity.identity"
        )
        first_error = next(
            (part.capability.error_category for part in parts if part.capability.error_category),
            None,
        )
        return TargetCollection(
            target_id, group, started_at, finished_at, identity, tuple(parts), success, first_error
        )


def apply_counter_baselines(
    values: tuple[MetricValue, ...],
    baselines: dict[tuple[str, str | None], tuple[Decimal, datetime, str | None]],
    sampled_at: datetime,
    instance_fingerprint: str | None,
    *,
    predecessor: tuple[datetime, str, MetricGroup] | None = None,
) -> tuple[
    tuple[MetricValue, ...], dict[tuple[str, str | None], tuple[Decimal, datetime, str | None]]
]:
    """Enrich counter values with valid rates while retaining raw snapshots and resets."""

    from orapulse.oracle.deltas import CounterSnapshot, derive_counter_rate

    metric_groups = {
        definition.key: group
        for group, definitions in DEFINITIONS_BY_GROUP.items()
        for definition in definitions
    }

    enriched: list[MetricValue] = []
    updated = dict(baselines)
    for metric in values:
        if metric.kind != "counter" or metric.raw_value is None:
            enriched.append(metric)
            continue
        dimension = metric.dimension
        key = (metric.key, dimension)
        previous_value = baselines.get(key)
        can_use_previous = predecessor is None or (
            previous_value is not None
            and previous_value[1] == predecessor[0]
            and previous_value[2] == predecessor[1]
            and metric_groups.get(metric.key) is predecessor[2]
        )
        previous = (
            CounterSnapshot(previous_value[0], previous_value[1], previous_value[2])
            if previous_value is not None and can_use_previous
            else None
        )
        delta = derive_counter_rate(metric.raw_value, sampled_at, instance_fingerprint, previous)
        if delta.next_baseline is not None:
            updated[key] = (
                delta.next_baseline.raw_value,
                delta.next_baseline.sampled_at,
                delta.next_baseline.instance_fingerprint,
            )
        enriched.append(
            MetricValue(
                metric.key,
                delta.rate,
                metric.raw_value,
                metric.kind,
                metric.unit,
                metric.raw_unit,
                metric.source,
                metric.dimension,
                delta.quality,
            )
        )
    return tuple(enriched), updated
