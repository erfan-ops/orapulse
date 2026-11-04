"""Build safe response DTOs from bounded persisted diagnostic samples."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from orapulse.core.time import utc_iso
from orapulse.models.collection import SessionSample, TablespaceSample, TopSqlSample
from orapulse.repositories.diagnostics import DiagnosticRepository, SnapshotRows, decimal_percent
from orapulse.schemas.diagnostics import (
    SessionBlockingPair,
    SessionDiagnostic,
    SessionSnapshotResponse,
    TablespaceHistoryQuery,
    TablespaceHistoryResponse,
    TablespaceObservation,
    TablespaceSnapshotResponse,
    TopSqlObservation,
    TopSqlSnapshotResponse,
    TopSqlSort,
    encode_top_sql_sort_token,
)


def _decimal_string(value: Decimal | None) -> str | None:
    return str(value) if value is not None and value.is_finite() else None


def _tablespace_observation(row: TablespaceSample) -> TablespaceObservation:
    return TablespaceObservation(
        tablespace_name=row.tablespace_name,
        used_bytes=str(row.used_bytes),
        capacity_bytes=str(row.capacity_bytes),
        temp_used_bytes=_decimal_string(row.temp_used_bytes),
        used_percent=decimal_percent(row.used_bytes, row.capacity_bytes),
        sampled_at=utc_iso(row.sampled_at),
    )


def _session_observation(row: SessionSample) -> SessionDiagnostic:
    return SessionDiagnostic(
        sid=row.sid,
        username=row.username,
        status=row.status,
        program=row.program,
        machine=row.machine,
        sql_id=row.sql_id,
        event=row.event,
        wait_class=row.wait_class,
        blocking_session=row.blocking_session,
        seconds_in_wait=row.seconds_in_wait,
        sampled_at=utc_iso(row.sampled_at),
    )


def _snapshot_timestamp(value: datetime | None) -> str | None:
    return utc_iso(value) if value is not None else None


def _root_blocker(rows_by_sid: dict[int, SessionSample], waiter_sid: int) -> int:
    """Follow blocker references within the bounded snapshot, stopping at cycles."""

    seen = {waiter_sid}
    current = rows_by_sid[waiter_sid]
    while current.blocking_session is not None and current.blocking_session not in seen:
        seen.add(current.blocking_session)
        blocker = rows_by_sid.get(current.blocking_session)
        if blocker is None:
            return current.blocking_session
        current = blocker
    return current.blocking_session if current.blocking_session is not None else current.sid


def _blocking_pairs(rows: tuple[SessionSample, ...]) -> list[SessionBlockingPair]:
    """Resolve waiter/blocker relationships only from rows in the same snapshot."""

    rows_by_sid = {row.sid: row for row in rows}
    pairs: list[SessionBlockingPair] = []
    for row in rows:
        if row.blocking_session is None:
            continue
        blocker = rows_by_sid.get(row.blocking_session)
        pairs.append(
            SessionBlockingPair(
                waiter_sid=row.sid,
                waiter_username=row.username,
                waiter_sql_id=row.sql_id,
                waiter_seconds_in_wait=row.seconds_in_wait,
                blocker_sid=row.blocking_session,
                blocker_username=blocker.username if blocker is not None else None,
                blocker_status=blocker.status if blocker is not None else None,
                blocker_program=blocker.program if blocker is not None else None,
                blocker_in_sample=blocker is not None,
                root_blocker_sid=_root_blocker(rows_by_sid, row.sid),
            )
        )
    return pairs


def read_session_snapshot(
    session: Session,
    target_id: str,
    *,
    expected_interval_seconds: int,
    limit: int,
    offset: int = 0,
    sampled_at: datetime | None = None,
    run_id: str | None = None,
    snapshot_count: int | None = None,
) -> SessionSnapshotResponse:
    repository = DiagnosticRepository(session)
    result: SnapshotRows[SessionSample] = repository.latest_sessions(
        target_id,
        limit=limit,
        offset=offset,
        sampled_at=sampled_at,
        run_id=run_id,
        snapshot_count=snapshot_count,
    )
    snapshot_rows = (
        repository.session_rows_for_snapshot(target_id, result.run_id)
        if result.run_id is not None
        else ()
    )
    capability = repository.capability_state(target_id, "sessions.diagnostics")
    return SessionSnapshotResponse(
        database_id=target_id,
        sampled_at=_snapshot_timestamp(result.sampled_at),
        run_id=result.run_id,
        snapshot_count=result.row_count if result.run_id is not None else None,
        expected_interval_seconds=expected_interval_seconds,
        rows=[_session_observation(row) for row in result.rows],
        blocking_pairs=_blocking_pairs(snapshot_rows),
        capability_status=capability[0] if capability is not None else None,
        capability_error=capability[1] if capability is not None else None,
        offset=result.offset,
        next_offset=result.next_offset,
        has_more=result.has_more,
        row_count=result.row_count,
    )


def read_tablespace_snapshot(
    session: Session,
    target_id: str,
    *,
    limit: int,
    offset: int = 0,
    sampled_at: datetime | None = None,
    run_id: str | None = None,
    snapshot_count: int | None = None,
) -> TablespaceSnapshotResponse:
    result: SnapshotRows[TablespaceSample] = DiagnosticRepository(session).latest_tablespaces(
        target_id,
        limit=limit,
        offset=offset,
        sampled_at=sampled_at,
        run_id=run_id,
        snapshot_count=snapshot_count,
    )
    return TablespaceSnapshotResponse(
        database_id=target_id,
        sampled_at=_snapshot_timestamp(result.sampled_at),
        run_id=result.run_id,
        snapshot_count=result.row_count if result.run_id is not None else None,
        tablespaces=[_tablespace_observation(row) for row in result.rows],
        offset=result.offset,
        next_offset=result.next_offset,
        has_more=result.has_more,
        row_count=result.row_count,
    )


def read_tablespace_history(
    session: Session,
    target_id: str,
    query: TablespaceHistoryQuery,
) -> TablespaceHistoryResponse:
    rows, row_count, has_more = DiagnosticRepository(session).tablespace_history(
        target_id,
        query.tablespace_name,
        query.start,
        query.end,
        limit=query.limit,
        after=query.after,
        after_id=query.after_id,
    )
    last_row = rows[-1] if rows else None
    return TablespaceHistoryResponse(
        database_id=target_id,
        tablespace_name=query.tablespace_name,
        start=utc_iso(query.start),
        end=utc_iso(query.end),
        points=[_tablespace_observation(row) for row in rows],
        next_after=utc_iso(last_row.sampled_at) if has_more and last_row is not None else None,
        next_after_id=last_row.id if has_more and last_row is not None else None,
        row_count=row_count,
        has_more=has_more,
    )


def read_top_sql_snapshot(
    session: Session,
    target_id: str,
    *,
    sort_by: TopSqlSort,
    limit: int,
    offset: int = 0,
    sampled_at: datetime | None = None,
    run_id: str | None = None,
    snapshot_count: int | None = None,
) -> TopSqlSnapshotResponse:
    repository = DiagnosticRepository(session)
    result: SnapshotRows[TopSqlSample] = repository.latest_top_sql(
        target_id,
        sort_by=sort_by,
        limit=limit,
        offset=offset,
        sampled_at=sampled_at,
        run_id=run_id,
        snapshot_count=snapshot_count,
    )
    capability = repository.capability_state(target_id, "top_sql.top_sql")
    next_sort_token = (
        encode_top_sql_sort_token(
            sort_by=sort_by,
            sampled_at=result.sampled_at,
            run_id=result.run_id,
            snapshot_count=result.row_count,
        )
        if result.has_more
        and result.sampled_at is not None
        and result.run_id is not None
        and result.row_count is not None
        else None
    )
    return TopSqlSnapshotResponse(
        database_id=target_id,
        sampled_at=_snapshot_timestamp(result.sampled_at),
        run_id=result.run_id,
        snapshot_count=result.row_count if result.run_id is not None else None,
        sort_by=sort_by,
        ranking_note=(
            "Ranked within the bounded SQL set captured by the collector; "
            "this is not a global ranking for alternate sort fields."
        ),
        capability_status=capability[0] if capability is not None else None,
        capability_error=capability[1] if capability is not None else None,
        rows=[
            TopSqlObservation(
                sql_id=row.sql_id,
                plan_hash_value=_decimal_string(row.plan_hash_value),
                elapsed_time_us=_decimal_string(row.elapsed_time_us),
                cpu_time_us=_decimal_string(row.cpu_time_us),
                buffer_gets=_decimal_string(row.buffer_gets),
                executions=_decimal_string(row.executions),
                sql_text=row.sql_text,
                sampled_at=utc_iso(row.sampled_at),
            )
            for row in result.rows
        ],
        offset=result.offset,
        next_offset=result.next_offset,
        next_sort_token=next_sort_token,
        has_more=result.has_more,
        row_count=result.row_count,
    )
