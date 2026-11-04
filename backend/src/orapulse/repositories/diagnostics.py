"""Bounded central-store reads for session, storage, and SQL diagnostics."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, cast

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from orapulse.models.collection import (
    SessionSample,
    TablespaceSample,
    TargetCapability,
    TopSqlSample,
)
from orapulse.schemas.diagnostics import (
    MAX_DIAGNOSTIC_ROWS,
    MAX_TABLESPACE_HISTORY_POINTS,
    TopSqlSort,
)


@dataclass(frozen=True, slots=True)
class SnapshotRows[T]:
    """One bounded page anchored to an immutable persisted collection run."""

    sampled_at: datetime | None
    run_id: str | None
    rows: tuple[T, ...]
    offset: int
    next_offset: int | None
    row_count: int
    has_more: bool


class SnapshotNotFoundError(LookupError):
    """The supplied target/run cursor does not identify a retained snapshot."""


def _session_ordering() -> tuple[Any, ...]:
    """Prioritize blocked sessions using Oracle-compatible scalar expressions."""

    return (
        case((SessionSample.blocking_session.is_not(None), 0), else_=1),
        SessionSample.seconds_in_wait.desc().nulls_last(),
        SessionSample.sid,
        SessionSample.id,
    )


def _latest_snapshot[ModelT: (SessionSample, TablespaceSample, TopSqlSample)](
    session: Session,
    model: type[ModelT],
    target_id: str,
    *,
    limit: int,
    offset: int,
    snapshot_at: datetime | None,
    snapshot_run_id: str | None,
    snapshot_count: int | None,
    ordering: tuple[Any, ...],
) -> SnapshotRows[ModelT]:
    sampled_at_column = cast(Any, model).sampled_at
    target_id_column = cast(Any, model).target_id
    run_id_column = cast(Any, model).run_id
    if (snapshot_at is None) != (snapshot_run_id is None):
        raise ValueError("Snapshot continuation requires both sampled_at and run_id")
    if (offset > 0 and snapshot_run_id is None) or (offset == 0 and snapshot_run_id is not None):
        raise ValueError("Snapshot cursor does not match the requested page offset")
    if (offset > 0 and snapshot_count is None) or (offset == 0 and snapshot_count is not None):
        raise ValueError("Snapshot continuation requires the original snapshot_count")
    if snapshot_count is not None and offset >= snapshot_count:
        raise ValueError("Snapshot offset is outside the original snapshot row count")

    if snapshot_run_id is None:
        latest = session.execute(
            select(sampled_at_column, run_id_column)
            .where(target_id_column == target_id)
            .order_by(sampled_at_column.desc(), run_id_column.desc())
            .limit(1)
        ).first()
        if latest is None:
            return SnapshotRows(None, None, (), offset, None, 0, False)
        sampled_at, run_id = latest
    else:
        run_filter = (target_id_column == target_id) & (run_id_column == snapshot_run_id)
        first_sampled_at, last_sampled_at = session.execute(
            select(func.min(sampled_at_column), func.max(sampled_at_column)).where(run_filter)
        ).one()
        if (
            first_sampled_at is None
            or first_sampled_at != last_sampled_at
            or last_sampled_at != snapshot_at
        ):
            raise SnapshotNotFoundError("Diagnostic snapshot not found or expired")
        sampled_at = last_sampled_at
        run_id = snapshot_run_id

    snapshot_filter = (target_id_column == target_id) & (run_id_column == run_id)
    row_count = int(
        session.scalar(select(func.count()).select_from(model).where(snapshot_filter)) or 0
    )
    if snapshot_count is not None and row_count != snapshot_count:
        raise SnapshotNotFoundError("Diagnostic snapshot changed or expired")
    rows = list(
        session.scalars(
            select(model).where(snapshot_filter).order_by(*ordering).offset(offset).limit(limit)
        ).all()
    )
    has_more = offset + len(rows) < row_count
    return SnapshotRows(
        sampled_at,
        run_id,
        tuple(rows),
        offset,
        offset + len(rows) if has_more else None,
        row_count,
        has_more,
    )


class DiagnosticRepository:
    """Read current persisted diagnostic snapshots without connecting to Oracle."""

    MAX_SNAPSHOT_ROWS = MAX_DIAGNOSTIC_ROWS
    MAX_OFFSET = 10_000

    def __init__(self, session: Session) -> None:
        self._session = session

    def latest_sessions(
        self,
        target_id: str,
        *,
        limit: int,
        offset: int = 0,
        sampled_at: datetime | None = None,
        run_id: str | None = None,
        snapshot_count: int | None = None,
    ) -> SnapshotRows[SessionSample]:
        if not 1 <= limit <= self.MAX_SNAPSHOT_ROWS or not 0 <= offset <= self.MAX_OFFSET:
            raise ValueError("Session page is outside supported bounds")
        return _latest_snapshot(
            self._session,
            SessionSample,
            target_id,
            limit=limit,
            offset=offset,
            snapshot_at=sampled_at,
            snapshot_run_id=run_id,
            snapshot_count=snapshot_count,
            ordering=_session_ordering(),
        )

    def session_rows_for_snapshot(self, target_id: str, run_id: str) -> tuple[SessionSample, ...]:
        """Return the complete bounded session snapshot used to resolve blocker chains."""

        return tuple(
            self._session.scalars(
                select(SessionSample)
                .where(
                    SessionSample.target_id == target_id,
                    SessionSample.run_id == run_id,
                )
                .order_by(SessionSample.sid, SessionSample.id)
                .limit(self.MAX_SNAPSHOT_ROWS)
            ).all()
        )

    def capability_state(
        self, target_id: str, capability_key: str
    ) -> tuple[str, str | None] | None:
        """Read the latest safe capability status for one fixed collector query."""

        row = self._session.execute(
            select(TargetCapability.status, TargetCapability.error_category).where(
                TargetCapability.target_id == target_id,
                TargetCapability.capability_key == capability_key,
            )
        ).one_or_none()
        return (row.status, row.error_category) if row is not None else None

    def latest_tablespaces(
        self,
        target_id: str,
        *,
        limit: int,
        offset: int = 0,
        sampled_at: datetime | None = None,
        run_id: str | None = None,
        snapshot_count: int | None = None,
    ) -> SnapshotRows[TablespaceSample]:
        if not 1 <= limit <= self.MAX_SNAPSHOT_ROWS or not 0 <= offset <= self.MAX_OFFSET:
            raise ValueError("Tablespace page is outside supported bounds")
        return _latest_snapshot(
            self._session,
            TablespaceSample,
            target_id,
            limit=limit,
            offset=offset,
            snapshot_at=sampled_at,
            snapshot_run_id=run_id,
            snapshot_count=snapshot_count,
            ordering=(TablespaceSample.tablespace_name, TablespaceSample.id),
        )

    def latest_top_sql(
        self,
        target_id: str,
        *,
        sort_by: TopSqlSort,
        limit: int,
        offset: int = 0,
        sampled_at: datetime | None = None,
        run_id: str | None = None,
        snapshot_count: int | None = None,
    ) -> SnapshotRows[TopSqlSample]:
        if not 1 <= limit <= self.MAX_SNAPSHOT_ROWS or not 0 <= offset <= self.MAX_OFFSET:
            raise ValueError("Top-SQL page is outside supported bounds")
        sort_column = {
            "elapsed_time_us": TopSqlSample.elapsed_time_us,
            "cpu_time_us": TopSqlSample.cpu_time_us,
            "buffer_gets": TopSqlSample.buffer_gets,
            "executions": TopSqlSample.executions,
        }[sort_by]
        return _latest_snapshot(
            self._session,
            TopSqlSample,
            target_id,
            limit=limit,
            offset=offset,
            snapshot_at=sampled_at,
            snapshot_run_id=run_id,
            snapshot_count=snapshot_count,
            ordering=(sort_column.desc().nulls_last(), TopSqlSample.sql_id, TopSqlSample.id),
        )

    def tablespace_history(
        self,
        target_id: str,
        tablespace_name: str,
        start: datetime,
        end: datetime,
        *,
        limit: int = 500,
        after: datetime | None = None,
        after_id: str | None = None,
    ) -> tuple[list[TablespaceSample], int, bool]:
        if not 1 <= limit <= MAX_TABLESPACE_HISTORY_POINTS:
            raise ValueError("Tablespace history page is outside supported bounds")
        if (after is None) != (after_id is None):
            raise ValueError("History cursor timestamp and sample ID must be provided together")
        if after is not None and not start <= after <= end:
            raise ValueError("History cursor must be within the requested time window")

        filters = [
            TablespaceSample.target_id == target_id,
            TablespaceSample.tablespace_name == tablespace_name,
            TablespaceSample.sampled_at >= start,
            TablespaceSample.sampled_at <= end,
        ]
        row_count = int(
            self._session.scalar(select(func.count()).select_from(TablespaceSample).where(*filters))
            or 0
        )
        statement = select(TablespaceSample).where(*filters)
        if after is not None and after_id is not None:
            statement = statement.where(
                (TablespaceSample.sampled_at > after)
                | ((TablespaceSample.sampled_at == after) & (TablespaceSample.id > after_id))
            )
        rows = list(
            self._session.scalars(
                statement.order_by(TablespaceSample.sampled_at, TablespaceSample.id).limit(
                    limit + 1
                )
            ).all()
        )
        has_more = len(rows) > limit
        return rows[:limit], row_count, has_more


def decimal_percent(used: Decimal, capacity: Decimal) -> float | None:
    """Return a finite utilization percent only for a positive capacity."""

    if not used.is_finite() or not capacity.is_finite() or used < 0 or capacity <= 0:
        return None
    value = (used * Decimal(100)) / capacity
    return float(value) if value.is_finite() else None
