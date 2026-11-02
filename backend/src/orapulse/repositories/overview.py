"""Bounded central-store reads for the administrator fleet overview."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from orapulse.models.collection import (
    CollectionRun,
    CollectionSchedule,
    DatabaseIdentity,
    MetricSample,
)
from orapulse.models.target import MonitoredTarget

OVERVIEW_METRIC_KEYS = (
    "host.cpu_percent",
    "sessions.active",
    "workload.logical_reads",
    "memory.sga_bytes",
)


@dataclass(frozen=True, slots=True)
class OverviewData:
    """A bounded snapshot of the collector's eligible target cohort and persisted state."""

    total_targets: int
    enabled_targets: int
    targets: tuple[MonitoredTarget, ...]
    has_more_targets: bool
    identities: dict[str, DatabaseIdentity]
    latest_metrics: dict[str, tuple[MetricSample, ...]]
    last_sample_at: dict[str, datetime]
    latest_runs: dict[str, CollectionRun]
    schedules: dict[str, tuple[CollectionSchedule, ...]]
    last_success_at: dict[str, datetime]
    recent_failures: tuple[tuple[CollectionRun, str], ...]
    has_more_failures: bool


class OverviewRepository:
    """Read a bounded target summary without querying monitored databases."""

    MAX_TARGETS = 64
    COLLECTOR_TARGET_CAP = 64
    MAX_RECENT_FAILURES = 10

    def __init__(self, session: Session) -> None:
        self._session = session

    def fetch(self) -> OverviewData:
        """Load target cards, latest values, collection state, and recent failures."""

        registered_target_count = int(
            self._session.scalar(select(func.count(MonitoredTarget.id))) or 0
        )
        enabled_target_count = int(
            self._session.scalar(
                select(func.count(MonitoredTarget.id)).where(MonitoredTarget.enabled.is_(True))
            )
            or 0
        )
        collector_target_ids = tuple(
            self._session.scalars(
                select(MonitoredTarget.id)
                .where(MonitoredTarget.enabled.is_(True))
                .order_by(MonitoredTarget.id)
                .limit(self.COLLECTOR_TARGET_CAP)
            ).all()
        )
        target_rows = list(
            self._session.scalars(
                select(MonitoredTarget)
                .where(MonitoredTarget.enabled.is_(True), MonitoredTarget.id.in_(collector_target_ids))
                .order_by(MonitoredTarget.display_name, MonitoredTarget.id)
            ).all()
        )
        targets = tuple(target_rows)
        has_more_targets = enabled_target_count > len(targets)
        target_ids = tuple(target.id for target in targets)
        if not target_ids:
            return OverviewData(
                total_targets=registered_target_count,
                enabled_targets=enabled_target_count,
                targets=(),
                has_more_targets=False,
                identities={},
                latest_metrics={},
                last_sample_at={},
                latest_runs={},
                schedules={},
                last_success_at={},

                recent_failures=(),
                has_more_failures=False,
            )

        identities = {
            identity.target_id: identity
            for identity in self._session.scalars(
                select(DatabaseIdentity).where(DatabaseIdentity.target_id.in_(target_ids))
            ).all()
        }

        ranked_metrics = (
            select(
                MetricSample.id.label("sample_id"),
                MetricSample.target_id.label("target_id"),
                MetricSample.metric_key.label("metric_key"),
                func.row_number()
                .over(
                    partition_by=(MetricSample.target_id, MetricSample.metric_key),
                    order_by=(MetricSample.sampled_at.desc(), MetricSample.id.desc()),
                )
                .label("row_number"),
            )
            .where(
                MetricSample.target_id.in_(target_ids),
                MetricSample.metric_key.in_(OVERVIEW_METRIC_KEYS),
            )
            .subquery()
        )
        latest_metric_rows = self._session.scalars(
            select(MetricSample)
            .join(ranked_metrics, MetricSample.id == ranked_metrics.c.sample_id)
            .where(ranked_metrics.c.row_number == 1)
            .order_by(MetricSample.target_id, MetricSample.metric_key)
        ).all()
        metrics_by_target: dict[str, list[MetricSample]] = {}
        for sample in latest_metric_rows:
            metrics_by_target.setdefault(sample.target_id, []).append(sample)

        last_sample_rows = self._session.execute(
            select(MetricSample.target_id, func.max(MetricSample.sampled_at))
            .where(MetricSample.target_id.in_(target_ids))
            .group_by(MetricSample.target_id)
        ).all()
        last_sample_at = {
            target_id: sampled_at
            for target_id, sampled_at in last_sample_rows
            if sampled_at is not None
        }

        ranked_runs = (
            select(
                CollectionRun.id.label("run_id"),
                CollectionRun.target_id.label("target_id"),
                func.row_number()
                .over(
                    partition_by=CollectionRun.target_id,
                    order_by=(CollectionRun.finished_at.desc(), CollectionRun.id.desc()),
                )
                .label("row_number"),
            )
            .where(CollectionRun.target_id.in_(target_ids))
            .subquery()
        )
        latest_all_runs = {
            run.target_id: run
            for run in self._session.scalars(
                select(CollectionRun)
                .join(ranked_runs, CollectionRun.id == ranked_runs.c.run_id)
                .where(ranked_runs.c.row_number == 1)
            ).all()
        }

        last_success_rows = self._session.execute(
            select(CollectionSchedule.target_id, func.max(CollectionSchedule.last_success_at))
            .where(
                CollectionSchedule.target_id.in_(target_ids),
                CollectionSchedule.last_success_at.is_not(None),
            )
            .group_by(CollectionSchedule.target_id)
        ).all()
        last_success_at = {
            target_id: finished_at
            for target_id, finished_at in last_success_rows
            if finished_at is not None
        }
        schedule_rows = self._session.scalars(
            select(CollectionSchedule)
            .where(CollectionSchedule.target_id.in_(target_ids))
            .order_by(CollectionSchedule.target_id, CollectionSchedule.group_name)
        ).all()
        schedules_by_target: dict[str, list[CollectionSchedule]] = {}
        for schedule in schedule_rows:
            schedules_by_target.setdefault(schedule.target_id, []).append(schedule)

        failure_rows = self._session.execute(
            select(CollectionRun, MonitoredTarget.display_name)
            .join(MonitoredTarget, MonitoredTarget.id == CollectionRun.target_id)
            .where(CollectionRun.status == "failed")
            .order_by(CollectionRun.finished_at.desc(), CollectionRun.id.desc())
            .limit(self.MAX_RECENT_FAILURES + 1)
        ).all()
        has_more_failures = len(failure_rows) > self.MAX_RECENT_FAILURES

        return OverviewData(
            total_targets=registered_target_count,
            enabled_targets=enabled_target_count,
            targets=targets,
            has_more_targets=has_more_targets,
            identities=identities,
            latest_metrics={
                target_id: tuple(samples) for target_id, samples in metrics_by_target.items()
            },
            last_sample_at=last_sample_at,
            latest_runs=latest_all_runs,
            schedules={target_id: tuple(rows) for target_id, rows in schedules_by_target.items()},
            last_success_at=last_success_at,
            recent_failures=tuple(
                (run, display_name)
                for run, display_name in failure_rows[: self.MAX_RECENT_FAILURES]
            ),
            has_more_failures=has_more_failures,
        )
