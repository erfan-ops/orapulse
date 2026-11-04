"""Leased, bounded scheduler for the standalone Oracle metric collector."""

from __future__ import annotations

import random
from concurrent.futures import CancelledError, Future, ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Event
from time import monotonic
from uuid import uuid4

import structlog
from sqlalchemy.exc import SQLAlchemyError

from orapulse.core.config import Settings
from orapulse.db.session import SessionFactory
from orapulse.models.collection import CollectionRun
from orapulse.models.target import MonitoredTarget
from orapulse.oracle.connections import TargetConnectionManager
from orapulse.oracle.metrics import MetricGroup
from orapulse.worker.alerts import evaluate_once
from orapulse.worker.repository import (
    acquire_collector_lease,
    active_targets,
    due_groups,
    release_collector_lease,
    renew_collector_lease,
)
from orapulse.worker.service import TargetAdapter, collect_target_group, collection_intervals

log = structlog.get_logger(__name__)


class CollectorScheduler:
    """Run due target groups with a central lease and bounded per-target concurrency."""

    def __init__(
        self,
        settings: Settings,
        sessions: SessionFactory,
        target_manager: TargetConnectionManager,
        *,
        adapter: TargetAdapter | None = None,
        owner_id: str | None = None,
    ) -> None:
        self._settings = settings
        self._sessions = sessions
        self._target_manager = target_manager
        self._adapter = adapter or target_manager
        self._owner_id = owner_id or uuid4().hex
        if not 1 <= len(self._owner_id) <= 64:
            raise ValueError("Collector owner identifier length must be between 1 and 64")
        self._halt = Event()
        self._pending: dict[tuple[str, MetricGroup], Future[CollectionRun | None]] = {}
        self._active_targets: set[str] = set()
        self._local_failures: dict[tuple[str, MetricGroup], int] = {}
        self._local_not_before: dict[tuple[str, MetricGroup], float] = {}
        self._lease_wait_logged = False
        self._known_target_count: int | None = None
        self._first_success_logged = False
        self._next_alert_evaluation = 0.0

    def run(self, stop_event: Event) -> None:
        """Run until asked to stop, releasing the database lease after active work drains."""

        self._halt.clear()
        executor = ThreadPoolExecutor(
            max_workers=self._settings.collector_concurrency,
            thread_name_prefix="orapulse-collector",
        )
        owns_lease = False
        next_renewal = 0.0
        try:
            while not stop_event.is_set() and not self._halt.is_set():
                now_monotonic = monotonic()
                if not owns_lease:
                    try:
                        owns_lease = self._lease_action(acquire=True)
                    except SQLAlchemyError as error:
                        self._log_store_error("acquire", error)
                    if owns_lease:
                        self._lease_wait_logged = False
                        next_renewal = now_monotonic + self._settings.collector_lease_seconds / 3
                        log.info(
                            "Collector lease acquired; scheduled collection is active",
                            owner_id=self._owner_id,
                            concurrency=self._settings.collector_concurrency,
                            poll_interval_seconds=self._settings.collector_poll_interval_seconds,
                        )
                    else:
                        if not self._lease_wait_logged:
                            log.info(
                                "Collector lease is held elsewhere; waiting to become active",
                                owner_id=self._owner_id,
                            )
                            self._lease_wait_logged = True
                        stop_event.wait(self._settings.collector_poll_interval_seconds)
                        continue

                if now_monotonic >= next_renewal:
                    try:
                        owns_lease = self._lease_action(acquire=False)
                    except SQLAlchemyError as error:
                        self._log_store_error("renew", error)
                        owns_lease = False
                        self._halt.set()
                        break
                    if not owns_lease:
                        log.error("Collector lease ownership was lost")
                        self._halt.set()
                        break
                    next_renewal = now_monotonic + self._settings.collector_lease_seconds / 3

                self._harvest_completed()
                self._dispatch_due(executor, stop_event)
                self._maybe_evaluate_alerts()
                stop_event.wait(self._settings.collector_poll_interval_seconds)
        finally:
            self._halt.set()
            executor.shutdown(wait=True, cancel_futures=True)
            self._harvest_completed()
            if owns_lease:
                try:
                    self._lease_action(acquire=None)
                except SQLAlchemyError as error:
                    self._log_store_error("release", error)

    def _lease_action(self, *, acquire: bool | None) -> bool:
        with self._sessions() as session:
            if acquire is True:
                result = acquire_collector_lease(
                    session,
                    self._owner_id,
                    lease_seconds=self._settings.collector_lease_seconds,
                )
            elif acquire is False:
                result = renew_collector_lease(
                    session,
                    self._owner_id,
                    lease_seconds=self._settings.collector_lease_seconds,
                )
            else:
                release_collector_lease(session, self._owner_id)
                result = True
            session.commit()
            return result

    def _maybe_evaluate_alerts(self) -> None:
        """Run fixed alert rules on their own cadence from persisted central state."""

        instant = monotonic()
        if instant < self._next_alert_evaluation:
            return
        try:
            with self._sessions() as session:
                result = evaluate_once(session, self._settings)
                session.commit()
        except SQLAlchemyError as error:
            self._next_alert_evaluation = instant + self._settings.collector_alert_interval_seconds
            self._log_store_error("alert-evaluation", error)
            return
        self._next_alert_evaluation = instant + self._settings.collector_alert_interval_seconds
        if (
            result.alerts_opened
            or result.alerts_escalated
            or result.alerts_resolved
            or result.alerts_reopened
        ):
            log.info(
                "Alert evaluation persisted transitions",
                targets_evaluated=result.targets_evaluated,
                opened=result.alerts_opened,
                escalated=result.alerts_escalated,
                resolved=result.alerts_resolved,
                reopened=result.alerts_reopened,
            )

    def _dispatch_due(self, executor: ThreadPoolExecutor, stop_event: Event) -> None:
        available_slots = self._settings.collector_concurrency - len(self._pending)
        if available_slots <= 0:
            return
        instant = datetime.now(UTC)
        due: list[tuple[str, MetricGroup]] = []
        try:
            with self._sessions() as session:
                targets = active_targets(session)
                if len(targets) != self._known_target_count:
                    self._known_target_count = len(targets)
                    log.info(
                        "Collector target discovery changed",
                        enabled_targets=len(targets),
                    )
                intervals = collection_intervals(self._settings)
                for target in targets:
                    groups = due_groups(session, target.id, intervals, now=instant)
                    eligible = next(
                        (
                            group
                            for group in groups
                            if self._local_not_before.get((target.id, group), 0.0) <= monotonic()
                        ),
                        None,
                    )
                    if eligible is not None:
                        due.append((target.id, eligible))
                session.commit()
        except SQLAlchemyError as error:
            self._log_store_error("schedule", error)
            return

        submitted = 0
        for target_id, group in due:
            if submitted >= available_slots:
                break
            if target_id in self._active_targets:
                continue
            key = (target_id, group)
            jitter = random.uniform(0.0, self._settings.collector_jitter_seconds)
            future = executor.submit(
                self._collect_after_jitter,
                target_id,
                group,
                jitter,
                stop_event,
            )
            self._pending[key] = future
            self._active_targets.add(target_id)
            submitted += 1
            log.debug(
                "Collector group dispatched",
                target_id=target_id,
                group=group.value,
                jitter_seconds=round(jitter, 1),
            )

    def _collect_after_jitter(
        self,
        target_id: str,
        group: MetricGroup,
        jitter_seconds: float,
        stop_event: Event,
    ) -> CollectionRun | None:
        deadline = monotonic() + jitter_seconds
        while True:
            if stop_event.is_set() or self._halt.is_set():
                return None
            remaining = deadline - monotonic()
            if remaining <= 0:
                break
            stop_event.wait(min(remaining, 0.1))
        with self._sessions() as session:
            target = session.get(MonitoredTarget, target_id)
            if target is None or not target.enabled:
                return None
            return collect_target_group(
                session,
                target,
                group,
                self._settings,
                self._adapter,
            )

    def _harvest_completed(self) -> None:
        for key, future in tuple(self._pending.items()):
            if not future.done():
                continue
            self._pending.pop(key, None)
            target_id, group = key
            self._active_targets.discard(target_id)
            try:
                future.result()
            except CancelledError:
                continue
            except Exception as error:
                failures = min(self._local_failures.get(key, 0) + 1, 12)
                self._local_failures[key] = failures
                delay = min(
                    self._settings.collector_failure_backoff_max_seconds,
                    self._settings.collector_failure_backoff_base_seconds * (2 ** (failures - 1)),
                )
                self._local_not_before[key] = monotonic() + delay
                log.warning(
                    "Collector task failed outside its group boundary",
                    target_id=target_id,
                    group=group.value,
                    error_type=type(error).__name__,
                )
            else:
                self._local_failures.pop(key, None)
                self._local_not_before.pop(key, None)
                if not self._first_success_logged:
                    self._first_success_logged = True
                    log.info(
                        "First metric group collected",
                        target_id=target_id,
                        group=group.value,
                    )

    @staticmethod
    def _log_store_error(action: str, error: Exception) -> None:
        log.warning(
            "Collector central-store operation failed",
            action=action,
            error_type=type(error).__name__,
        )
