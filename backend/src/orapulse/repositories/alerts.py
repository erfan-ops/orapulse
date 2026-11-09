"""Bounded central-store reads and writes for alert state and rule overrides."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, cast

from sqlalchemy import case, delete, func, select
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from orapulse.models.alerts import Alert, AlertEvent, TargetAlertRule
from orapulse.models.collection import (
    CollectionRun,
    CollectionSchedule,
    MetricSample,
    SessionSample,
    TablespaceSample,
)
from orapulse.models.target import ENABLED_TARGET, MonitoredTarget
from orapulse.models.user import User
from orapulse.oracle.metrics import MetricGroup

ALERT_SAMPLE_METRIC_KEYS = ("host.cpu_percent", "sessions.utilization", "sessions.limit")


@dataclass(frozen=True, slots=True)
class FleetAlertState:
    """Bounded per-target inputs for one evaluation cycle across the enabled fleet."""

    latest_runs_by_group: dict[tuple[str, str], CollectionRun]
    schedules_by_target: dict[str, tuple[CollectionSchedule, ...]]
    tablespace_samples: dict[str, tuple[TablespaceSample, ...]]
    session_samples: dict[str, tuple[SessionSample, ...]]
    metric_samples: dict[str, tuple[MetricSample, ...]]
    alerts_by_target: dict[str, tuple[Alert, ...]]
    overrides_by_target: dict[str, tuple[TargetAlertRule, ...]]


@dataclass(frozen=True, slots=True)
class AlertPage:
    """One ordered alert page plus its display metadata."""

    rows: tuple[tuple[Alert, str], ...]
    total: int


class AlertQueryLimitError(ValueError):
    """Requested alert or event limits exceed repository hard bounds."""


class AlertRepository:
    """Persist deduplicated alert rows and append-only transition events."""

    MAX_PAGE_SIZE = 201
    MAX_EVENT_ROWS = 200
    MAX_DELETE_BATCH = 5_000
    MAX_FLEET_TARGETS = 64
    MAX_OFFSET = 100_000

    def __init__(self, session: Session) -> None:
        self._session = session

    # -- evaluation inputs -------------------------------------------------

    def load_fleet_state(self, target_ids: tuple[str, ...]) -> FleetAlertState:
        """Load latest runs, source samples, current alerts, and overrides once per cycle."""

        if len(target_ids) > self.MAX_FLEET_TARGETS:
            raise AlertQueryLimitError("Alert evaluation target set exceeds supported bounds")
        if not target_ids:
            return FleetAlertState({}, {}, {}, {}, {}, {}, {})

        # One indexed lookup per target/group avoids scanning retained run history every cycle.
        latest_runs_by_group: dict[tuple[str, str], CollectionRun] = {}
        for target_id in target_ids:
            for group in MetricGroup:
                run = self._session.scalar(
                    select(CollectionRun)
                    .where(
                        CollectionRun.target_id == target_id,
                        CollectionRun.group_name == group.value,
                    )
                    .order_by(CollectionRun.finished_at.desc(), CollectionRun.id.desc())
                    .limit(1)
                )
                if run is not None:
                    latest_runs_by_group[(target_id, group.value)] = run

        schedule_rows = self._session.scalars(
            select(CollectionSchedule).where(CollectionSchedule.target_id.in_(target_ids))
        ).all()
        schedules_by_target: dict[str, list[CollectionSchedule]] = {}
        for schedule in schedule_rows:
            schedules_by_target.setdefault(schedule.target_id, []).append(schedule)

        storage_run_ids = tuple(
            run.id
            for (_, group), run in latest_runs_by_group.items()
            if group == "storage" and run.status in {"success", "partial"}
        )
        tablespace_samples: dict[str, list[TablespaceSample]] = {}
        sessions_run_ids = tuple(
            run.id
            for (_, group), run in latest_runs_by_group.items()
            if group == "sessions" and run.status in {"success", "partial"}
        )
        if storage_run_ids:
            for sample in self._session.scalars(
                select(TablespaceSample)
                .where(TablespaceSample.run_id.in_(storage_run_ids))
                .order_by(TablespaceSample.target_id, TablespaceSample.tablespace_name)
            ).all():
                tablespace_samples.setdefault(sample.target_id, []).append(sample)
        session_samples: dict[str, list[SessionSample]] = {}
        if sessions_run_ids:
            for sample in self._session.scalars(
                select(SessionSample)
                .where(
                    SessionSample.run_id.in_(sessions_run_ids),
                    SessionSample.blocking_session.is_not(None),
                )
                .order_by(SessionSample.target_id, SessionSample.sid)
            ).all():
                session_samples.setdefault(sample.target_id, []).append(sample)

        metric_run_ids = tuple(
            run.id
            for (_, group), run in latest_runs_by_group.items()
            if group in {"sessions", "workload"} and run.status in {"success", "partial"}
        )
        metric_samples: dict[str, list[MetricSample]] = {}
        if metric_run_ids:
            for sample in self._session.scalars(
                select(MetricSample)
                .where(
                    MetricSample.run_id.in_(metric_run_ids),
                    MetricSample.metric_key.in_(ALERT_SAMPLE_METRIC_KEYS),
                )
                .order_by(MetricSample.target_id, MetricSample.metric_key)
            ).all():
                metric_samples.setdefault(sample.target_id, []).append(sample)

        alerts_by_target: dict[str, list[Alert]] = {}
        for alert in self._session.scalars(
            select(Alert).where(Alert.target_id.in_(target_ids))
        ).all():
            alerts_by_target.setdefault(alert.target_id, []).append(alert)

        overrides_by_target: dict[str, list[TargetAlertRule]] = {}
        for override in self._session.scalars(
            select(TargetAlertRule).where(TargetAlertRule.target_id.in_(target_ids))
        ).all():
            overrides_by_target.setdefault(override.target_id, []).append(override)

        return FleetAlertState(
            latest_runs_by_group=latest_runs_by_group,
            schedules_by_target={
                target_id: tuple(rows) for target_id, rows in schedules_by_target.items()
            },
            tablespace_samples={
                target_id: tuple(rows) for target_id, rows in tablespace_samples.items()
            },
            session_samples={target_id: tuple(rows) for target_id, rows in session_samples.items()},
            metric_samples={target_id: tuple(rows) for target_id, rows in metric_samples.items()},
            alerts_by_target={
                target_id: tuple(rows) for target_id, rows in alerts_by_target.items()
            },
            overrides_by_target={
                target_id: tuple(rows) for target_id, rows in overrides_by_target.items()
            },
        )

    def enabled_target_ids(self) -> tuple[str, ...]:
        """Return the bounded collector cohort in stable order."""

        return tuple(
            self._session.scalars(
                select(MonitoredTarget.id)
                .where(ENABLED_TARGET)
                .order_by(MonitoredTarget.id)
                .limit(self.MAX_FLEET_TARGETS)
            ).all()
        )

    # -- lifecycle writes --------------------------------------------------

    def add(self, alert: Alert) -> None:
        self._session.add(alert)
        self._session.flush()

    def add_event(self, event: AlertEvent) -> None:
        self._session.add(event)
        self._session.flush()

    # -- API reads ---------------------------------------------------------

    def list_alerts(
        self,
        *,
        status: str | None,
        severity: str | None,
        target_id: str | None,
        rule_key: str | None,
        limit: int,
        offset: int,
    ) -> AlertPage:
        """Return a filtered, newest-first page with target display metadata."""

        if not 1 <= limit <= self.MAX_PAGE_SIZE:
            raise AlertQueryLimitError("Alert page size is outside supported bounds")
        if offset < 0:
            raise AlertQueryLimitError("Alert page offset must not be negative")
        if offset > self.MAX_OFFSET:
            raise AlertQueryLimitError("Alert page offset is outside supported bounds")

        conditions: list[Any] = []
        if status is not None:
            conditions.append(Alert.status == status)
        if severity is not None:
            conditions.append(Alert.severity == severity)
        if target_id is not None:
            conditions.append(Alert.target_id == target_id)
        if rule_key is not None:
            conditions.append(Alert.rule_key == rule_key)

        total = int(self._session.scalar(select(func.count(Alert.id)).where(*conditions)) or 0)
        rows = self._session.execute(
            select(Alert, MonitoredTarget.display_name)
            .join(MonitoredTarget, MonitoredTarget.id == Alert.target_id)
            .where(*conditions)
            .order_by(Alert.last_occurred_at.desc(), Alert.id.desc())
            .offset(offset)
            .limit(limit)
        ).all()
        return AlertPage(
            rows=tuple((alert, display_name) for alert, display_name in rows),
            total=total,
        )

    def get(self, alert_id: str) -> Alert | None:
        return self._session.get(Alert, alert_id)

    def get_for_target(self, alert_id: str, target_id: str) -> Alert | None:
        return self._session.scalar(
            select(Alert).where(Alert.id == alert_id, Alert.target_id == target_id)
        )

    def events(self, alert_id: str, *, limit: int = 100) -> tuple[AlertEvent, ...]:
        if not 1 <= limit <= self.MAX_EVENT_ROWS:
            raise AlertQueryLimitError("Alert event page size is outside supported bounds")
        return tuple(
            self._session.scalars(
                select(AlertEvent)
                .where(AlertEvent.alert_id == alert_id)
                .order_by(AlertEvent.occurred_at.desc(), AlertEvent.id.desc())
                .limit(limit)
            ).all()
        )

    def summarize(self) -> dict[str, int]:
        """Return active counts per severity and total resolved rows."""

        active_rows = self._session.execute(
            select(Alert.severity, func.count(Alert.id))
            .where(Alert.status == "active")
            .group_by(Alert.severity)
        ).all()
        counts = {"critical": 0, "warning": 0, "resolved": 0}
        for severity, count in active_rows:
            counts[severity] = int(count)
        counts["resolved"] = int(
            self._session.scalar(select(func.count(Alert.id)).where(Alert.status == "resolved"))
            or 0
        )
        return counts

    def active_counts_by_target(self) -> dict[str, int]:
        rows = self._session.execute(
            select(Alert.target_id, func.count(Alert.id))
            .where(Alert.status == "active")
            .group_by(Alert.target_id)
        ).all()
        return {target_id: int(count) for target_id, count in rows}

    def active_counts_by_target_named(
        self,
    ) -> list[tuple[str, str, int, int]]:
        """Return display names and active counts for targets with alert history."""

        rows = self._session.execute(
            select(
                MonitoredTarget.id,
                MonitoredTarget.display_name,
                func.coalesce(func.sum(case((Alert.severity == "warning", 1), else_=0)), 0),
                func.coalesce(func.sum(case((Alert.severity == "critical", 1), else_=0)), 0),
            )
            .join(Alert, Alert.target_id == MonitoredTarget.id)
            .where(Alert.status == "active")
            .group_by(MonitoredTarget.id, MonitoredTarget.display_name)
            .order_by(MonitoredTarget.display_name)
        ).all()
        return [
            (str(target_id), str(display_name), int(warning), int(critical))
            for target_id, display_name, warning, critical in rows
        ]

    def active_counts_by_rule(self) -> dict[str, int]:
        rows = self._session.execute(
            select(Alert.rule_key, func.count(Alert.id))
            .where(Alert.status == "active")
            .group_by(Alert.rule_key)
        ).all()
        return {rule_key: int(count) for rule_key, count in rows}

    def usernames(self, user_ids: tuple[str, ...]) -> dict[str, str]:
        """Resolve acknowledgement actor identifiers in one bounded lookup."""

        identifiers = tuple(user_id for user_id in user_ids if user_id)
        if not identifiers:
            return {}
        rows = self._session.execute(
            select(User.id, User.username).where(User.id.in_(identifiers))
        ).all()
        return {user_id: username for user_id, username in rows}

    # -- rule overrides ----------------------------------------------------

    def overrides_for_target(self, target_id: str) -> tuple[TargetAlertRule, ...]:
        return tuple(
            self._session.scalars(
                select(TargetAlertRule)
                .where(TargetAlertRule.target_id == target_id)
                .order_by(TargetAlertRule.rule_key)
            ).all()
        )

    def get_override(self, target_id: str, rule_key: str) -> TargetAlertRule | None:
        return self._session.get(TargetAlertRule, (target_id, rule_key))

    # -- retention ---------------------------------------------------------

    def delete_expired_events(self, cutoff: datetime, *, limit: int) -> int:
        return self._delete_batch(AlertEvent, AlertEvent.occurred_at, cutoff, limit=limit)

    def delete_resolved_alerts(self, cutoff: datetime, *, limit: int) -> int:
        """Delete resolved alerts whose authored history has also expired."""

        if not 0 <= limit <= self.MAX_DELETE_BATCH:
            raise AlertQueryLimitError("Retention batch size is outside supported bounds")
        if limit == 0:
            return 0
        select_ids = (
            select(Alert.id)
            .where(Alert.status == "resolved", Alert.resolved_at < cutoff)
            .order_by(Alert.resolved_at, Alert.id)
            .limit(limit)
        )
        result = self._session.execute(
            delete(Alert)
            .where(Alert.id.in_(select_ids))
            .execution_options(synchronize_session=False)
        )
        return int(cast(CursorResult[Any], result).rowcount or 0)

    def _delete_batch(
        self, model: Any, timestamp_column: Any, cutoff: datetime, *, limit: int
    ) -> int:
        if not 0 <= limit <= self.MAX_DELETE_BATCH:
            raise AlertQueryLimitError("Retention batch size is outside supported bounds")
        if limit == 0:
            return 0
        select_ids = (
            select(model.id)
            .where(timestamp_column < cutoff)
            .order_by(timestamp_column, model.id)
            .limit(limit)
        )
        result = self._session.execute(
            delete(model)
            .where(model.id.in_(select_ids))
            .execution_options(synchronize_session=False)
        )
        return int(cast(CursorResult[Any], result).rowcount or 0)
