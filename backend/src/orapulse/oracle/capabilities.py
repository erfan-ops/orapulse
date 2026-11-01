"""Read-only capability probes derived solely from fixed collector query contracts."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError

from orapulse.models.collection import TargetCapability
from orapulse.oracle.errors import CapabilityStatus, classify_oracle_error
from orapulse.oracle.metrics import GROUP_QUERY_PARTS, MetricGroup


@dataclass(frozen=True, slots=True)
class CapabilityResult:
    """Safe per-capability outcome without raw Oracle exception text."""

    key: str
    status: CapabilityStatus
    error_category: str | None
    identity_row: Any | None = None


def probe_capabilities(connection: Connection) -> dict[str, CapabilityResult]:
    """Probe each fixed collector query independently, so one grant gap stays local."""

    results: dict[str, CapabilityResult] = {}
    for group, query_parts in GROUP_QUERY_PARTS.items():
        for query in query_parts:
            key = f"{group.value}.{query.part}"
            try:
                result = connection.execute(
                    query.statement,
                    {"row_limit": 1} if query.bounded else {},
                )
                row = result.first() if group is MetricGroup.IDENTITY else None
                results[key] = CapabilityResult(key, CapabilityStatus.AVAILABLE, None, row)
            except SQLAlchemyError as error:
                status, category = classify_oracle_error(error)
                results[key] = CapabilityResult(key, status, category.value)
    return results


def update_capability_rows(
    session: Any,
    target_id: str,
    results: dict[str, CapabilityResult],
    *,
    checked_at: datetime | None = None,
) -> None:
    """Update allow-listed latest states using UTC-naive persistence timestamps."""

    timestamp = checked_at or datetime.now(UTC).replace(tzinfo=None)
    if timestamp.tzinfo is not None:
        timestamp = timestamp.astimezone(UTC).replace(tzinfo=None)
    for key, result in results.items():
        row = session.get(TargetCapability, (target_id, key))
        if row is None:
            row = TargetCapability(
                target_id=target_id,
                capability_key=key,
                status=result.status.value,
                error_category=result.error_category,
                checked_at=timestamp,
            )
            session.add(row)
        else:
            row.status = result.status.value
            row.error_category = result.error_category
            row.checked_at = timestamp


def health_query() -> Any:
    """Expose only the fixed system-level readiness statement for regression tests."""

    return text("SELECT 1 FROM dual")
