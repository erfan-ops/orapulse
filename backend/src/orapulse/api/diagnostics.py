"""Authenticated read-only endpoints for persisted diagnostic and storage samples."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from orapulse.api.auth import require_admin
from orapulse.api.dependencies import get_db, get_settings
from orapulse.core.config import Settings
from orapulse.models.session import AuthSession
from orapulse.models.target import MonitoredTarget
from orapulse.models.user import User
from orapulse.repositories.diagnostics import SnapshotNotFoundError
from orapulse.schemas.diagnostics import (
    DiagnosticSnapshotQuery,
    SessionSnapshotResponse,
    TablespaceHistoryQuery,
    TablespaceHistoryResponse,
    TablespaceSnapshotResponse,
    TopSqlSnapshotQuery,
    TopSqlSnapshotResponse,
)
from orapulse.services.diagnostics import (
    read_session_snapshot,
    read_tablespace_history,
    read_tablespace_snapshot,
    read_top_sql_snapshot,
)

router = APIRouter(prefix="/api/v1/databases", tags=["persisted diagnostics"])
_Admin = Annotated[tuple[User, AuthSession], Depends(require_admin)]
_DbSession = Annotated[Session, Depends(get_db)]
_Settings = Annotated[Settings, Depends(get_settings)]


def _require_registered_target(session: Session, database_id: str) -> None:
    exists = session.scalar(select(MonitoredTarget.id).where(MonitoredTarget.id == database_id))
    if exists is None:
        raise HTTPException(status_code=404, detail="Database not found")


def _snapshot_error(error: ValueError) -> HTTPException:
    return HTTPException(status_code=422, detail=str(error))


@router.get("/{database_id}/sessions", response_model=SessionSnapshotResponse)
def sessions_snapshot(
    database_id: str,
    authenticated: _Admin,
    session: _DbSession,
    settings: _Settings,
    query: Annotated[DiagnosticSnapshotQuery, Query()],
) -> SessionSnapshotResponse:
    """Return one persisted, bounded SQL-text-free session page."""

    del authenticated
    _require_registered_target(session, database_id)
    try:
        return read_session_snapshot(
            session,
            database_id,
            expected_interval_seconds=settings.collector_sessions_interval_seconds,
            limit=query.limit,
            offset=query.offset,
            sampled_at=query.sampled_at,
            run_id=query.run_id,
            snapshot_count=query.snapshot_count,
        )
    except SnapshotNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from None
    except ValueError as error:
        raise _snapshot_error(error) from None


@router.get("/{database_id}/tablespaces", response_model=TablespaceSnapshotResponse)
def tablespace_snapshot(
    database_id: str,
    authenticated: _Admin,
    session: _DbSession,
    query: Annotated[DiagnosticSnapshotQuery, Query()],
) -> TablespaceSnapshotResponse:
    """Return one persisted, bounded tablespace capacity page."""

    del authenticated
    _require_registered_target(session, database_id)
    try:
        return read_tablespace_snapshot(
            session,
            database_id,
            limit=query.limit,
            offset=query.offset,
            sampled_at=query.sampled_at,
            run_id=query.run_id,
            snapshot_count=query.snapshot_count,
        )
    except SnapshotNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from None
    except ValueError as error:
        raise _snapshot_error(error) from None


@router.get("/{database_id}/tablespaces/history", response_model=TablespaceHistoryResponse)
def tablespace_history(
    database_id: str,
    authenticated: _Admin,
    session: _DbSession,
    query: Annotated[TablespaceHistoryQuery, Query()],
) -> TablespaceHistoryResponse:
    """Return one bounded cursor-paginated history for a selected tablespace."""

    del authenticated
    _require_registered_target(session, database_id)
    try:
        return read_tablespace_history(session, database_id, query)
    except ValueError as error:
        raise _snapshot_error(error) from None


@router.get("/{database_id}/top-sql", response_model=TopSqlSnapshotResponse)
def top_sql_snapshot(
    database_id: str,
    authenticated: _Admin,
    session: _DbSession,
    query: Annotated[TopSqlSnapshotQuery, Query()],
) -> TopSqlSnapshotResponse:
    """Rank rows from one persisted shared-pool sample; text stays bounded and opt-in."""

    del authenticated
    _require_registered_target(session, database_id)
    try:
        return read_top_sql_snapshot(
            session,
            database_id,
            sort_by=query.sort_by,
            limit=query.limit,
            offset=query.offset,
            sampled_at=query.sampled_at,
            run_id=query.run_id,
            snapshot_count=query.snapshot_count,
        )
    except SnapshotNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from None
    except ValueError as error:
        raise _snapshot_error(error) from None


__all__ = [
    "router",
    "sessions_snapshot",
    "tablespace_history",
    "tablespace_snapshot",
    "top_sql_snapshot",
]
