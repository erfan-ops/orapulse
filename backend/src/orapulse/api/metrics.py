"""Authenticated, read-only metric-history endpoint."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from orapulse.api.auth import get_authenticated_session, require_admin_csrf
from orapulse.api.dependencies import get_db, get_settings
from orapulse.core.config import Settings
from orapulse.models.session import AuthSession
from orapulse.models.target import MonitoredTarget
from orapulse.models.user import User
from orapulse.schemas.metrics import (
    MAX_HISTORY_METRICS,
    MAX_HISTORY_PAGE_SIZE,
    MAX_HISTORY_WINDOW_DAYS,
    MetricHistoryCleanupResponse,
    MetricHistoryQuery,
    MetricHistoryResponse,
)
from orapulse.services.metrics import (
    HistoryDownsamplingPaginationError,
    cleanup_expired_storage,
    read_metric_history,
)

router = APIRouter(prefix="/api/v1/databases", tags=["metric history"])
_Authenticated = Annotated[tuple[User, AuthSession], Depends(get_authenticated_session)]
_AdminWrite = Annotated[tuple[User, AuthSession], Depends(require_admin_csrf)]
_DbSession = Annotated[Session, Depends(get_db)]
_Settings = Annotated[Settings, Depends(get_settings)]


@router.get("/{database_id}/metrics", response_model=MetricHistoryResponse)
def metric_history(
    database_id: str,
    authenticated: _Authenticated,
    session: _DbSession,
    settings: _Settings,
    keys: Annotated[list[str], Query(min_length=1, max_length=MAX_HISTORY_METRICS)],
    start: Annotated[str, Query(alias="from")],
    end: Annotated[str, Query(alias="to")],
    interval_seconds: Annotated[int, Query(ge=0, le=86_400, alias="interval")] = 0,
    limit: Annotated[int, Query(ge=1, le=MAX_HISTORY_PAGE_SIZE)] = 2_000,
    before: Annotated[str | None, Query()] = None,
    before_id: Annotated[
        str | None, Query(pattern=r"^[0-9a-f]{32}$", min_length=32, max_length=32)
    ] = None,
) -> MetricHistoryResponse:
    """Return one authenticated, bounded page of persisted metric observations."""

    del authenticated
    try:
        query = MetricHistoryQuery.model_validate(
            {
                "keys": keys,
                "from": start,
                "to": end,
                "interval": interval_seconds,
                "limit": limit,
                "before": before,
                "before_id": before_id,
            }
        )
    except ValidationError as error:
        issues = [
            {
                "loc": issue.get("loc", ()),
                "msg": issue.get("msg", "Invalid query"),
                "type": issue.get("type", "value_error"),
            }
            for issue in error.errors()
        ]
        raise HTTPException(status_code=422, detail=issues) from None

    target_exists = session.scalar(
        select(MonitoredTarget.id).where(MonitoredTarget.id == database_id)
    )
    if target_exists is None:
        raise HTTPException(status_code=404, detail="Database not found")
    try:
        return read_metric_history(
            session,
            database_id,
            query,
            intervals=settings.collector_intervals,
        ).response
    except HistoryDownsamplingPaginationError:
        raise HTTPException(
            status_code=422,
            detail=(
                "Interval downsampling requires the full result to fit one page; "
                "narrow the time range or use interval=0 for cursor pagination"
            ),
        ) from None


@router.delete("/metrics/expired", response_model=MetricHistoryCleanupResponse)
def cleanup_metric_history(
    authenticated: _AdminWrite,
    session: _DbSession,
    settings: _Settings,
) -> MetricHistoryCleanupResponse:
    """Run one bounded, Admin-authorized retention cleanup batch."""

    del authenticated
    try:
        deleted = cleanup_expired_storage(session, settings)
        session.commit()
    except Exception:
        session.rollback()
        raise
    return MetricHistoryCleanupResponse(
        retention_days=settings.metrics_retention_days,
        deleted_metric_samples=deleted["metric_samples"],
        deleted_session_samples=deleted["session_samples"],
        deleted_tablespace_samples=deleted["tablespace_samples"],
        deleted_top_sql_samples=deleted["top_sql_samples"],
        deleted_collection_runs=deleted["collection_runs"],
    )


__all__ = ["MAX_HISTORY_WINDOW_DAYS", "cleanup_metric_history", "metric_history", "router"]
