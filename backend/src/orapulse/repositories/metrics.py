"""Indexed, bounded repositories for collection history and retention."""

from __future__ import annotations

from datetime import datetime
from typing import Any, cast

from sqlalchemy import delete, exists, select
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from orapulse.models.collection import (
    CollectionRun,
    MetricSample,
    SessionSample,
    TablespaceSample,
    TopSqlSample,
)


class HistoryQueryLimitError(ValueError):
    """Requested history limits exceed repository hard bounds."""


class MetricHistoryRepository:
    """Read metric samples and delete expired rows in bounded ordered batches."""

    MAX_PAGE_SIZE = 2_001
    MAX_DELETE_BATCH = 5_000

    def __init__(self, session: Session) -> None:
        self._session = session

    def fetch_page(
        self,
        target_id: str,
        metric_keys: tuple[str, ...],
        start: datetime,
        end: datetime,
        *,
        limit: int,
        before: datetime | None = None,
        before_id: str | None = None,
    ) -> list[MetricSample]:
        """Return one reverse-time page over the exact requested keys and window."""

        if not 1 <= limit <= self.MAX_PAGE_SIZE:
            raise HistoryQueryLimitError("History page size is outside supported bounds")
        if (before is None) != (before_id is None):
            raise ValueError("History cursor timestamp and sample ID must be provided together")
        if not metric_keys:
            return []

        statement = select(MetricSample).where(
            MetricSample.target_id == target_id,
            MetricSample.metric_key.in_(metric_keys),
            MetricSample.sampled_at >= start,
            MetricSample.sampled_at <= end,
        )
        if before is not None:
            if before_id is None:
                statement = statement.where(MetricSample.sampled_at < before)
            else:
                statement = statement.where(
                    (MetricSample.sampled_at < before)
                    | ((MetricSample.sampled_at == before) & (MetricSample.id < before_id))
                )
        statement = statement.order_by(MetricSample.sampled_at.desc(), MetricSample.id.desc())
        return list(self._session.scalars(statement.limit(limit)).all())

    def delete_expired_rows(
        self,
        model: Any,
        cutoff: datetime,
        *,
        limit: int,
        timestamp_attribute: str,
        require_empty_run: bool = False,
    ) -> int:
        """Delete oldest expired records, using only fixed internal model attributes."""

        if not 0 <= limit <= self.MAX_DELETE_BATCH:
            raise HistoryQueryLimitError("Retention batch size is outside supported bounds")
        if limit == 0:
            return 0
        timestamp_column = getattr(model, timestamp_attribute)
        id_column = model.id
        select_ids = select(id_column).where(timestamp_column < cutoff)
        if require_empty_run:
            child_tables = (MetricSample, SessionSample, TablespaceSample, TopSqlSample)
            for child in child_tables:
                select_ids = select_ids.where(~exists(select(1).where(child.run_id == id_column)))
        select_ids = select_ids.order_by(timestamp_column, id_column).limit(limit)
        result = self._session.execute(
            delete(model)
            .where(id_column.in_(select_ids))
            .execution_options(synchronize_session=False)
        )
        return int(cast(CursorResult[Any], result).rowcount or 0)

    def delete_unreferenced_expired_runs(self, cutoff: datetime, *, limit: int) -> int:
        """Delete old runs only once all child sample tables have been purged."""

        return self.delete_expired_rows(
            CollectionRun,
            cutoff,
            limit=limit,
            timestamp_attribute="finished_at",
            require_empty_run=True,
        )

    def delete_expired_metric_batch(self, cutoff: datetime, *, limit: int) -> int:
        """Compatibility convenience for a single metric-sample cleanup batch."""

        return self.delete_expired_rows(
            MetricSample,
            cutoff,
            limit=limit,
            timestamp_attribute="sampled_at",
        )
