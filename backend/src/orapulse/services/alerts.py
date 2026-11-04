"""Fixed alert rule catalog, threshold resolution, and persisted alert lifecycle.

Evaluation reads only persisted central-store state owned by the collector lease holder.
No rule queries a monitored database and no rule mutates one.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import cast

from sqlalchemy.orm import Session

from orapulse.core.config import Settings
from orapulse.core.freshness import stale_after
from orapulse.core.time import utc_iso, utc_naive
from orapulse.models.alerts import Alert, AlertEvent, TargetAlertRule
from orapulse.models.collection import CollectionRun, CollectionSchedule
from orapulse.models.target import MonitoredTarget
from orapulse.oracle.errors import CollectionErrorCategory
from orapulse.repositories.alerts import AlertRepository, FleetAlertState
from orapulse.schemas.alerts import (
    AlertDetailResponse,
    AlertEvaluationResponse,
    AlertEventType,
    AlertEventView,
    AlertListResponse,
    AlertRuleCatalogItem,
    AlertRuleCatalogResponse,
    AlertRuleView,
    AlertSeverity,
    AlertStatus,
    AlertSummaryResponse,
    AlertTargetSummary,
    AlertView,
    TargetAlertRulesResponse,
)


class AlertRuleKey(StrEnum):
    """Fixed rule identifiers; adding a rule requires a code change, never runtime input."""

    TARGET_UNREACHABLE = "target_unreachable"
    COLLECTION_STALE = "collection_stale"
    TABLESPACE_USAGE = "tablespace_usage"
    SESSION_UTILIZATION = "session_utilization"
    HOST_CPU = "host_cpu"
    BLOCKING_SESSION = "blocking_session"


ALERT_RULE_ORDER: tuple[AlertRuleKey, ...] = (
    AlertRuleKey.TARGET_UNREACHABLE,
    AlertRuleKey.COLLECTION_STALE,
    AlertRuleKey.TABLESPACE_USAGE,
    AlertRuleKey.SESSION_UTILIZATION,
    AlertRuleKey.HOST_CPU,
    AlertRuleKey.BLOCKING_SESSION,
)

_CONNECTIVITY_FAILURES = frozenset(
    {
        CollectionErrorCategory.NETWORK.value,
        CollectionErrorCategory.CONNECTION_LOST.value,
        CollectionErrorCategory.CONNECTION_FAILED.value,
    }
)


@dataclass(frozen=True, slots=True)
class AlertRuleDefinition:
    """Immutable metadata for one fixed rule."""

    key: AlertRuleKey
    title: str
    description: str
    unit: str | None
    supports_thresholds: bool
    supports_severity: bool


_RULE_DEFINITIONS: dict[AlertRuleKey, AlertRuleDefinition] = {
    AlertRuleKey.TARGET_UNREACHABLE: AlertRuleDefinition(
        AlertRuleKey.TARGET_UNREACHABLE,
        "Target unreachable",
        "No collection group has succeeded since the target last reported a connection failure.",
        None,
        False,
        False,
    ),
    AlertRuleKey.COLLECTION_STALE: AlertRuleDefinition(
        AlertRuleKey.COLLECTION_STALE,
        "Collection stale",
        "A metric group has not completed successfully within its own freshness window.",
        "seconds",
        False,
        False,
    ),
    AlertRuleKey.TABLESPACE_USAGE: AlertRuleDefinition(
        AlertRuleKey.TABLESPACE_USAGE,
        "Tablespace usage",
        "Allocated tablespace usage has crossed the configured capacity percentage.",
        "percent",
        True,
        True,
    ),
    AlertRuleKey.SESSION_UTILIZATION: AlertRuleDefinition(
        AlertRuleKey.SESSION_UTILIZATION,
        "Session utilization",
        "Sessions or processes are close to the database limit reported by V$RESOURCE_LIMIT.",
        "percent",
        True,
        True,
    ),
    AlertRuleKey.HOST_CPU: AlertRuleDefinition(
        AlertRuleKey.HOST_CPU,
        "Host CPU",
        "Host CPU utilization reported by the target has crossed its percentage threshold.",
        "percent",
        True,
        True,
    ),
    AlertRuleKey.BLOCKING_SESSION: AlertRuleDefinition(
        AlertRuleKey.BLOCKING_SESSION,
        "Blocking session",
        "A sampled session has been blocked by another session for longer than the threshold.",
        "seconds",
        True,
        False,
    ),
}


@dataclass(frozen=True, slots=True)
class AlertThresholds:
    warning: Decimal | None = None
    critical: Decimal | None = None


@dataclass(frozen=True, slots=True)
class EffectiveRule:
    definition: AlertRuleDefinition
    enabled: bool
    thresholds: AlertThresholds
    overridden: bool


@dataclass(frozen=True, slots=True)
class AlertCondition:
    """One present observation that may open, keep, escalate, or resolve an alert."""

    rule: AlertRuleKey
    dimension: str | None
    observed_value: Decimal | None
    detail_code: str | None = None
    severity_floor: str | None = None

    @property
    def fingerprint(self) -> str:
        dimension = self.dimension[:128] if self.dimension else "-"
        return f"{self.rule.value}:{dimension}"[:160]


@dataclass(frozen=True, slots=True)
class RuleEvaluation:
    rule: AlertRuleKey
    evaluated: bool
    conditions: tuple[AlertCondition, ...] = ()


@dataclass(slots=True)
class AlertCycleResult:
    targets_evaluated: int = 0
    alerts_opened: int = 0
    alerts_escalated: int = 0
    alerts_resolved: int = 0
    alerts_reopened: int = 0

    def as_response(self) -> AlertEvaluationResponse:
        return AlertEvaluationResponse(
            targets_evaluated=self.targets_evaluated,
            alerts_opened=self.alerts_opened,
            alerts_escalated=self.alerts_escalated,
            alerts_resolved=self.alerts_resolved,
            alerts_reopened=self.alerts_reopened,
        )


def rule_definitions() -> Mapping[AlertRuleKey, AlertRuleDefinition]:
    return _RULE_DEFINITIONS


def _known_rule(value: str) -> AlertRuleKey | None:
    try:
        return AlertRuleKey(value)
    except ValueError:
        return None


def default_thresholds(settings: Settings) -> dict[AlertRuleKey, AlertThresholds]:
    """Return fleet-wide defaults; per-target overrides replace individual columns."""

    return {
        AlertRuleKey.TARGET_UNREACHABLE: AlertThresholds(),
        AlertRuleKey.COLLECTION_STALE: AlertThresholds(),
        AlertRuleKey.TABLESPACE_USAGE: AlertThresholds(
            Decimal(str(settings.alert_tablespace_warning_percent)),
            Decimal(str(settings.alert_tablespace_critical_percent)),
        ),
        AlertRuleKey.SESSION_UTILIZATION: AlertThresholds(
            Decimal(str(settings.alert_session_warning_percent)),
            Decimal(str(settings.alert_session_critical_percent)),
        ),
        AlertRuleKey.HOST_CPU: AlertThresholds(
            Decimal(str(settings.alert_cpu_warning_percent)),
            Decimal(str(settings.alert_cpu_critical_percent)),
        ),
        AlertRuleKey.BLOCKING_SESSION: AlertThresholds(
            Decimal(settings.alert_blocking_seconds), None
        ),
    }


def effective_rules(
    settings: Settings, overrides: Sequence[TargetAlertRule] = ()
) -> dict[AlertRuleKey, EffectiveRule]:
    """Merge defaults with at most one override row per fixed rule."""

    defaults = default_thresholds(settings)
    by_key = {override.rule_key: override for override in overrides}
    resolved: dict[AlertRuleKey, EffectiveRule] = {}
    for key in ALERT_RULE_ORDER:
        definition = _RULE_DEFINITIONS[key]
        override = by_key.get(key.value)
        base = defaults[key]
        thresholds = AlertThresholds(
            warning=(
                override.warning_threshold
                if override is not None and override.warning_threshold is not None
                else base.warning
            ),
            critical=(
                override.critical_threshold
                if override is not None and override.critical_threshold is not None
                else base.critical
            ),
        )
        resolved[key] = EffectiveRule(
            definition=definition,
            enabled=override.enabled if override is not None else True,
            thresholds=thresholds,
            overridden=override is not None,
        )
    return resolved


# -- evaluation ------------------------------------------------------------


def evaluate_alerts(
    session: Session, settings: Settings, *, now: datetime | None = None
) -> AlertCycleResult:
    """Evaluate every enabled target against persisted state and persist transitions."""

    instant = utc_naive(now or datetime.now(UTC))
    repository = AlertRepository(session)
    target_ids = repository.enabled_target_ids()
    state = repository.load_fleet_state(target_ids)
    result = AlertCycleResult()
    for target_id in target_ids:
        _evaluate_target(repository, state, target_id, settings, instant, result)
    return result


def _evaluate_target(
    repository: AlertRepository,
    state: FleetAlertState,
    target_id: str,
    settings: Settings,
    now: datetime,
    cycle: AlertCycleResult,
) -> None:
    cycle.targets_evaluated += 1
    overrides = state.overrides_by_target.get(target_id, ())
    rules = effective_rules(settings, overrides)
    existing = state.alerts_by_target.get(target_id, ())

    runs = {
        group: run
        for (run_target_id, group), run in state.latest_runs_by_group.items()
        if run_target_id == target_id
    }
    unreachable = _unreachable_condition(runs)
    evaluations = [
        _evaluate_unreachable(unreachable),
        _evaluate_stale(
            target_id,
            state,
            settings,
            now,
            unreachable=unreachable is not None,
        ),
        _evaluate_tablespace(runs, state, settings, target_id, now),
        _evaluate_session_utilization(runs, state, settings, target_id, now),
        _evaluate_host_cpu(runs, state, settings, target_id, now),
        _evaluate_blocking(runs, state, settings, target_id, now),
    ]

    enabled_keys = {key for key, rule in rules.items() if rule.enabled}
    for evaluation in evaluations:
        if evaluation.rule not in enabled_keys:
            continue
        _apply_rule(
            repository,
            target_id,
            evaluation,
            rules[evaluation.rule],
            existing,
            now,
            settings,
            cycle,
        )

    # A rule disabled per target must not leave its old alerts active indefinitely.
    enabled_values = {key.value for key in enabled_keys}
    for alert in existing:
        if alert.status == "active" and alert.rule_key not in enabled_values:
            _resolve(repository, alert, now, cycle)


def _unreachable_condition(runs: Mapping[str, CollectionRun]) -> AlertCondition | None:
    successes = [run for run in runs.values() if run.status in {"success", "partial"}]
    latest_success = max((run.finished_at for run in successes), default=None)
    failures = [
        run
        for run in runs.values()
        if run.status == "failed" and run.error_category in _CONNECTIVITY_FAILURES
    ]
    if not failures:
        return None
    latest_failure = max(failures, key=lambda run: run.finished_at)
    if latest_success is not None and latest_success >= latest_failure.finished_at:
        return None
    return AlertCondition(
        AlertRuleKey.TARGET_UNREACHABLE,
        None,
        None,
        latest_failure.error_category,
        "critical",
    )


def _evaluate_unreachable(condition: AlertCondition | None) -> RuleEvaluation:
    return RuleEvaluation(
        AlertRuleKey.TARGET_UNREACHABLE,
        True,
        (condition,) if condition is not None else (),
    )


def _evaluate_stale(
    target_id: str,
    state: FleetAlertState,
    settings: Settings,
    now: datetime,
    *,
    unreachable: bool,
) -> RuleEvaluation:
    """Report each group that has missed its own freshness window.

    A target with no successful run yet is not stale; it has no authored cadence reference.
    """

    if unreachable:
        return RuleEvaluation(AlertRuleKey.COLLECTION_STALE, True, ())
    schedules: dict[str, CollectionSchedule] = {
        schedule.group_name: schedule for schedule in state.schedules_by_target.get(target_id, ())
    }
    latest_runs = {
        group: run
        for (run_target_id, group), run in state.latest_runs_by_group.items()
        if run_target_id == target_id
    }
    conditions: list[AlertCondition] = []
    for group, interval in settings.collector_intervals.items():
        schedule = schedules.get(group)
        run = latest_runs.get(group)
        reference = schedule.last_success_at if schedule is not None else None
        detail = "last_success_too_old"
        if reference is None:
            if run is None:
                continue
            reference = run.finished_at
            detail = "no_success"
        age = now - utc_naive(reference)
        limit = stale_after(interval, settings.collector_jitter_seconds)
        if age > limit:
            conditions.append(
                AlertCondition(
                    AlertRuleKey.COLLECTION_STALE,
                    group,
                    Decimal(max(0, int(age.total_seconds()))),
                    detail,
                )
            )
    return RuleEvaluation(AlertRuleKey.COLLECTION_STALE, True, tuple(conditions))


def _fresh_run(run: CollectionRun | None, group: str, settings: Settings, now: datetime) -> bool:
    if run is None:
        return False
    limit = stale_after(settings.collector_intervals[group], settings.collector_jitter_seconds)
    return utc_naive(run.finished_at) >= now - limit


def _percent(used: Decimal | None, capacity: Decimal | None) -> Decimal | None:
    if used is None or capacity is None or capacity <= 0:
        return None
    return (used * 100 / capacity).quantize(Decimal("0.000001"))


def _evaluate_tablespace(
    runs: Mapping[str, CollectionRun],
    state: FleetAlertState,
    settings: Settings,
    target_id: str,
    now: datetime,
) -> RuleEvaluation:
    if not _fresh_run(runs.get("storage"), "storage", settings, now):
        return RuleEvaluation(AlertRuleKey.TABLESPACE_USAGE, False)
    conditions: list[AlertCondition] = []
    for sample in state.tablespace_samples.get(target_id, ()):
        percent = _percent(sample.used_bytes, sample.capacity_bytes)
        if percent is None:
            continue
        conditions.append(
            AlertCondition(AlertRuleKey.TABLESPACE_USAGE, sample.tablespace_name, percent)
        )
    return RuleEvaluation(AlertRuleKey.TABLESPACE_USAGE, True, tuple(conditions))


def _evaluate_session_utilization(
    runs: Mapping[str, CollectionRun],
    state: FleetAlertState,
    settings: Settings,
    target_id: str,
    now: datetime,
) -> RuleEvaluation:
    if not _fresh_run(runs.get("sessions"), "sessions", settings, now):
        return RuleEvaluation(AlertRuleKey.SESSION_UTILIZATION, False)
    utilization: dict[str, Decimal] = {}
    limits: dict[str, Decimal] = {}
    for sample in state.metric_samples.get(target_id, ()):
        if sample.dimension is None or sample.value is None:
            continue
        if sample.metric_key == "sessions.utilization":
            utilization[sample.dimension] = sample.value
        elif sample.metric_key == "sessions.limit":
            limits[sample.dimension] = sample.value
    conditions: list[AlertCondition] = []
    for dimension, limit in limits.items():
        current = utilization.get(dimension)
        if current is None:
            continue
        percent = _percent(current, limit)
        if percent is not None:
            conditions.append(AlertCondition(AlertRuleKey.SESSION_UTILIZATION, dimension, percent))
    return RuleEvaluation(AlertRuleKey.SESSION_UTILIZATION, True, tuple(conditions))


def _evaluate_host_cpu(
    runs: Mapping[str, CollectionRun],
    state: FleetAlertState,
    settings: Settings,
    target_id: str,
    now: datetime,
) -> RuleEvaluation:
    if not _fresh_run(runs.get("workload"), "workload", settings, now):
        return RuleEvaluation(AlertRuleKey.HOST_CPU, False)
    samples = [
        sample
        for sample in state.metric_samples.get(target_id, ())
        if sample.metric_key == "host.cpu_percent" and sample.value is not None
    ]
    if not samples:
        return RuleEvaluation(AlertRuleKey.HOST_CPU, True, ())
    latest = max(samples, key=lambda sample: sample.sampled_at)
    return RuleEvaluation(
        AlertRuleKey.HOST_CPU,
        True,
        (AlertCondition(AlertRuleKey.HOST_CPU, None, latest.value),),
    )


def _evaluate_blocking(
    runs: Mapping[str, CollectionRun],
    state: FleetAlertState,
    settings: Settings,
    target_id: str,
    now: datetime,
) -> RuleEvaluation:
    if not _fresh_run(runs.get("sessions"), "sessions", settings, now):
        return RuleEvaluation(AlertRuleKey.BLOCKING_SESSION, False)
    conditions: list[AlertCondition] = []
    for sample in state.session_samples.get(target_id, ()):
        if sample.blocking_session is None:
            continue
        waited = sample.seconds_in_wait or 0
        conditions.append(
            AlertCondition(
                AlertRuleKey.BLOCKING_SESSION,
                f"sid {sample.sid} blocked by {sample.blocking_session}",
                Decimal(waited),
                "blocked_session",
            )
        )
    return RuleEvaluation(AlertRuleKey.BLOCKING_SESSION, True, tuple(conditions))


# -- lifecycle -------------------------------------------------------------


def _hysteresis(rule: EffectiveRule, settings: Settings) -> Decimal:
    """Interpret the configured percentage as points for percent rules and seconds otherwise."""

    percent = Decimal(str(settings.alert_hysteresis_percent))
    if (
        rule.definition.unit == "seconds"
        and rule.thresholds.warning is not None
        and rule.thresholds.warning > 0
    ):
        return (rule.thresholds.warning * percent / 100).quantize(Decimal("0.000001"))
    return percent


def _condition_present(
    thresholds: AlertThresholds,
    condition: AlertCondition,
    alert: Alert | None,
    hysteresis: Decimal,
) -> bool:
    """Threshold rules open at the warning level and clear only below warning minus hysteresis."""

    if thresholds.warning is None:
        return True
    observed = condition.observed_value
    if observed is None:
        return False
    opening = thresholds.warning
    if alert is not None and alert.status == "active":
        return observed >= opening - hysteresis
    return observed >= opening


def _severity_and_threshold(
    thresholds: AlertThresholds,
    condition: AlertCondition,
    current_severity: str | None,
    hysteresis: Decimal,
) -> tuple[str, Decimal | None]:
    if condition.severity_floor == "critical":
        return "critical", None
    observed = condition.observed_value
    warning = thresholds.warning
    critical = thresholds.critical
    if warning is None or observed is None:
        return current_severity or "warning", None
    if critical is not None and observed >= critical:
        return "critical", critical
    if (
        current_severity == "critical"
        and critical is not None
        and observed >= critical - hysteresis
    ):
        return "critical", critical
    return "warning", warning


def _apply_rule(
    repository: AlertRepository,
    target_id: str,
    evaluation: RuleEvaluation,
    rule: EffectiveRule,
    alerts: Sequence[Alert],
    now: datetime,
    settings: Settings,
    cycle: AlertCycleResult,
) -> None:
    if not evaluation.evaluated:
        return
    hysteresis = _hysteresis(rule, settings)
    cooldown = timedelta(seconds=settings.alert_cooldown_seconds)
    existing_active = {
        alert.fingerprint: alert
        for alert in alerts
        if alert.rule_key == evaluation.rule.value and alert.status == "active"
    }
    existing_resolved = {
        alert.fingerprint: alert
        for alert in alerts
        if alert.rule_key == evaluation.rule.value and alert.status == "resolved"
    }

    present: dict[str, tuple[AlertCondition, str, Decimal | None]] = {}
    for condition in evaluation.conditions:
        alert = existing_active.get(condition.fingerprint)
        if not _condition_present(rule.thresholds, condition, alert, hysteresis):
            continue
        severity, threshold = _severity_and_threshold(
            rule.thresholds,
            condition,
            alert.severity if alert is not None else None,
            hysteresis,
        )
        present[condition.fingerprint] = (condition, severity, threshold)

    for fingerprint, alert in existing_active.items():
        if fingerprint not in present:
            _resolve(repository, alert, now, cycle)

    for fingerprint, (condition, severity, threshold) in present.items():
        active = existing_active.get(fingerprint)
        if active is None:
            previous = existing_resolved.get(fingerprint)
            if previous is not None:
                if previous.resolved_at is not None and now - previous.resolved_at < cooldown:
                    continue
                _reopen(repository, previous, condition, severity, threshold, now, cycle)
                continue
            _open(repository, target_id, condition, severity, threshold, now, cycle)
            continue
        escalated = severity == "critical" and active.severity == "warning"
        active.last_occurred_at = now
        active.observed_value = condition.observed_value
        active.threshold_value = threshold
        active.detail_code = condition.detail_code
        # De-escalation follows the same threshold/hysteresis decision without a new event.
        active.severity = severity
        if escalated:
            cycle.alerts_escalated += 1
            repository.add_event(_event(active, "escalated", "critical", now, condition, threshold))


def _open(
    repository: AlertRepository,
    target_id: str,
    condition: AlertCondition,
    severity: str,
    threshold: Decimal | None,
    now: datetime,
    cycle: AlertCycleResult,
) -> None:
    alert = Alert(
        target_id=target_id,
        rule_key=condition.rule.value,
        fingerprint=condition.fingerprint,
        dimension=condition.dimension,
        severity=severity,
        status="active",
        observed_value=condition.observed_value,
        threshold_value=threshold,
        detail_code=condition.detail_code,
        first_occurred_at=now,
        last_occurred_at=now,
    )
    repository.add(alert)
    repository.add_event(_event(alert, "opened", severity, now, condition, threshold))
    cycle.alerts_opened += 1


def _reopen(
    repository: AlertRepository,
    alert: Alert,
    condition: AlertCondition,
    severity: str,
    threshold: Decimal | None,
    now: datetime,
    cycle: AlertCycleResult,
) -> None:
    alert.status = "active"
    alert.severity = severity
    alert.observed_value = condition.observed_value
    alert.threshold_value = threshold
    alert.detail_code = condition.detail_code
    alert.first_occurred_at = now
    alert.last_occurred_at = now
    alert.resolved_at = None
    alert.acknowledged_at = None
    alert.acknowledged_by = None
    repository.add_event(_event(alert, "reopened", severity, now, condition, threshold))
    cycle.alerts_reopened += 1


def _resolve(
    repository: AlertRepository, alert: Alert, now: datetime, cycle: AlertCycleResult
) -> None:
    alert.status = "resolved"
    alert.resolved_at = now
    alert.acknowledged_at = None
    alert.acknowledged_by = None
    repository.add_event(
        AlertEvent(
            alert_id=alert.id,
            target_id=alert.target_id,
            event_type="resolved",
            severity=alert.severity,
            occurred_at=now,
            observed_value=alert.observed_value,
            threshold_value=alert.threshold_value,
            detail_code=alert.detail_code,
        )
    )
    cycle.alerts_resolved += 1


def _event(
    alert: Alert,
    event_type: str,
    severity: str,
    now: datetime,
    condition: AlertCondition,
    threshold: Decimal | None,
) -> AlertEvent:
    return AlertEvent(
        alert_id=alert.id,
        target_id=alert.target_id,
        event_type=event_type,
        severity=severity,
        occurred_at=now,
        observed_value=condition.observed_value,
        threshold_value=threshold,
        detail_code=condition.detail_code,
    )


# -- acknowledgement -------------------------------------------------------


def acknowledge_alert(
    session: Session, alert_id: str, user_id: str, *, now: datetime | None = None
) -> Alert | None:
    """Acknowledge one active alert; repeated acknowledgement is idempotent."""

    repository = AlertRepository(session)
    alert = repository.get(alert_id)
    if alert is None:
        return None
    if alert.status != "active":
        raise ValueError("Only active alerts can be acknowledged")
    if alert.acknowledged_at is not None:
        return alert
    instant = utc_naive(now or datetime.now(UTC))
    alert.acknowledged_at = instant
    alert.acknowledged_by = user_id
    repository.add_event(
        AlertEvent(
            alert_id=alert.id,
            target_id=alert.target_id,
            event_type="acknowledged",
            severity=alert.severity,
            occurred_at=instant,
            actor_user_id=user_id,
            observed_value=alert.observed_value,
            threshold_value=alert.threshold_value,
            detail_code=alert.detail_code,
        )
    )
    return alert


# -- read models -----------------------------------------------------------


def _threshold_label(rule_key: str, value: Decimal | None) -> str | None:
    if value is None:
        return None
    key = _known_rule(rule_key)
    definition = _RULE_DEFINITIONS.get(key) if key is not None else None
    if definition is None:
        return None
    if definition.unit == "percent":
        return f"{_plain(value)}%"
    if definition.unit == "seconds":
        return f"{_plain(value)} s"
    return _plain(value)


def _plain(value: Decimal) -> str:
    normalized = value.normalize()
    return format(normalized, "f")


def _alert_view(alert: Alert, target_name: str, actor: str | None) -> AlertView:
    key = _known_rule(alert.rule_key)
    definition = _RULE_DEFINITIONS.get(key) if key is not None else None
    return AlertView(
        id=alert.id,
        target_id=alert.target_id,
        target_name=target_name,
        rule_key=alert.rule_key,
        rule_title=definition.title if definition else alert.rule_key,
        dimension=alert.dimension,
        severity=cast(AlertSeverity, alert.severity),
        status=cast(AlertStatus, alert.status),
        observed_value=alert.observed_value,
        threshold_value=alert.threshold_value,
        threshold_label=_threshold_label(alert.rule_key, alert.threshold_value),
        detail_code=alert.detail_code,
        first_occurred_at=utc_iso(alert.first_occurred_at),
        last_occurred_at=utc_iso(alert.last_occurred_at),
        resolved_at=utc_iso(alert.resolved_at) if alert.resolved_at else None,
        acknowledged_at=utc_iso(alert.acknowledged_at) if alert.acknowledged_at else None,
        acknowledged_by=actor,
    )


def list_alerts(
    session: Session,
    *,
    status: str | None,
    severity: str | None,
    target_id: str | None,
    rule_key: str | None,
    limit: int,
    offset: int,
) -> AlertListResponse:
    """Return one filtered page with display names and acknowledgement actors."""

    if status is not None and status not in {"active", "resolved"}:
        raise ValueError("Alert status filter is invalid")
    if severity is not None and severity not in {"warning", "critical"}:
        raise ValueError("Alert severity filter is invalid")
    if rule_key is not None and _known_rule(rule_key) is None:
        raise ValueError("Alert rule filter is invalid")
    repository = AlertRepository(session)
    page = repository.list_alerts(
        status=status,
        severity=severity,
        target_id=target_id,
        rule_key=rule_key,
        limit=limit,
        offset=offset,
    )
    actors = repository.usernames(
        tuple(alert.acknowledged_by for alert, _name in page.rows if alert.acknowledged_by)
    )
    return AlertListResponse(
        items=[
            _alert_view(
                alert,
                display_name,
                actors.get(alert.acknowledged_by or ""),
            )
            for alert, display_name in page.rows
        ],
        total=page.total,
        limit=limit,
        offset=offset,
    )


def alert_detail(session: Session, alert_id: str) -> AlertDetailResponse | None:
    repository = AlertRepository(session)
    alert = repository.get(alert_id)
    if alert is None:
        return None
    target = session.get(MonitoredTarget, alert.target_id)
    events = repository.events(alert_id)
    actors = repository.usernames(
        tuple(user_id for user_id in [alert.acknowledged_by] if user_id is not None)
        + tuple(event.actor_user_id for event in events if event.actor_user_id)
    )
    return AlertDetailResponse(
        alert=_alert_view(
            alert,
            target.display_name if target is not None else alert.target_id,
            actors.get(alert.acknowledged_by or ""),
        ),
        events=[
            AlertEventView(
                id=event.id,
                event_type=cast(AlertEventType, event.event_type),
                severity=cast(AlertSeverity, event.severity),
                occurred_at=utc_iso(event.occurred_at),
                actor=actors.get(event.actor_user_id or ""),
                observed_value=event.observed_value,
                threshold_value=event.threshold_value,
                detail_code=event.detail_code,
            )
            for event in events
        ],
    )


def alert_summary(session: Session) -> AlertSummaryResponse:
    repository = AlertRepository(session)
    counts = repository.summarize()
    by_rule = repository.active_counts_by_rule()
    targets = repository.active_counts_by_target_named()
    return AlertSummaryResponse(
        active_critical=counts["critical"],
        active_warning=counts["warning"],
        active_total=counts["critical"] + counts["warning"],
        resolved_total=counts["resolved"],
        active_by_rule=by_rule,
        targets=[
            AlertTargetSummary(
                target_id=target_id,
                display_name=display_name,
                active_warning=warning,
                active_critical=critical,
            )
            for target_id, display_name, warning, critical in targets
        ],
    )


def rule_catalog() -> AlertRuleCatalogResponse:
    """Return fixed rule metadata for filters and help text; no target state is included."""

    return AlertRuleCatalogResponse(
        rules=[
            AlertRuleCatalogItem(
                key=definition.key.value,
                title=definition.title,
                description=definition.description,
                unit=definition.unit,
                supports_thresholds=definition.supports_thresholds,
                supports_severity=definition.supports_severity,
            )
            for definition in _RULE_DEFINITIONS.values()
        ]
    )


# -- rule configuration ----------------------------------------------------


def target_rules(
    session: Session, settings: Settings, target_id: str
) -> TargetAlertRulesResponse | None:
    if session.get(MonitoredTarget, target_id) is None:
        return None
    repository = AlertRepository(session)
    rules = effective_rules(settings, repository.overrides_for_target(target_id))
    defaults = default_thresholds(settings)
    return TargetAlertRulesResponse(
        target_id=target_id,
        rules=[_rule_view(rules[key], defaults[key]) for key in ALERT_RULE_ORDER],
    )


def _rule_view(effective: EffectiveRule, defaults: AlertThresholds) -> AlertRuleView:
    definition = effective.definition
    return AlertRuleView(
        key=definition.key.value,
        title=definition.title,
        description=definition.description,
        unit=definition.unit,
        supports_thresholds=definition.supports_thresholds,
        supports_severity=definition.supports_severity,
        enabled=effective.enabled,
        overridden=effective.overridden,
        warning_threshold=effective.thresholds.warning,
        critical_threshold=effective.thresholds.critical,
        default_warning_threshold=defaults.warning,
        default_critical_threshold=defaults.critical,
    )


def update_rule_override(
    session: Session,
    settings: Settings,
    target_id: str,
    rule_key: str,
    *,
    enabled: bool | None,
    warning_threshold: Decimal | None,
    critical_threshold: Decimal | None,
) -> AlertRuleView | None:
    """Create or update one target-specific override after fixed-rule validation."""

    if target_id and session.get(MonitoredTarget, target_id) is None:
        return None
    key = _known_rule(rule_key)
    if key is None:
        raise ValueError("Unknown alert rule")
    definition = _RULE_DEFINITIONS[key]
    if (warning_threshold is not None or critical_threshold is not None) and not (
        definition.supports_thresholds
    ):
        raise ValueError("This alert rule does not accept thresholds")
    if enabled is None and warning_threshold is None and critical_threshold is None:
        raise ValueError("No alert rule changes were requested")

    repository = AlertRepository(session)
    existing = repository.get_override(target_id, rule_key)
    defaults = default_thresholds(settings)[key]
    effective_warning = (
        warning_threshold
        if warning_threshold is not None
        else (existing.warning_threshold if existing is not None else None)
    )
    if effective_warning is None:
        effective_warning = defaults.warning
    effective_critical = (
        critical_threshold
        if critical_threshold is not None
        else (existing.critical_threshold if existing is not None else None)
    )
    if effective_critical is None:
        effective_critical = defaults.critical
    _validate_thresholds(definition, effective_warning, effective_critical)

    now = utc_naive(datetime.now(UTC))
    if existing is None:
        existing = TargetAlertRule(
            target_id=target_id,
            rule_key=rule_key,
            enabled=True if enabled is None else enabled,
            warning_threshold=None,
            critical_threshold=None,
            updated_at=now,
        )
        session.add(existing)
    if enabled is not None:
        existing.enabled = enabled
    if warning_threshold is not None:
        existing.warning_threshold = warning_threshold
    if critical_threshold is not None:
        existing.critical_threshold = critical_threshold
    existing.updated_at = now
    session.flush()
    return _rule_view(effective_rules(settings, (existing,))[key], defaults)


def reset_rule_override(
    session: Session, settings: Settings, target_id: str, rule_key: str
) -> AlertRuleView | None:
    """Delete one override so the target follows fleet-wide defaults again."""

    if session.get(MonitoredTarget, target_id) is None:
        return None
    key = _known_rule(rule_key)
    if key is None:
        raise ValueError("Unknown alert rule")
    repository = AlertRepository(session)
    existing = repository.get_override(target_id, rule_key)
    if existing is not None:
        session.delete(existing)
        session.flush()
    defaults = default_thresholds(settings)[key]
    return _rule_view(effective_rules(settings, ())[key], defaults)


def _validate_thresholds(
    definition: AlertRuleDefinition,
    warning: Decimal | None,
    critical: Decimal | None,
) -> None:
    for label, value in (("warning", warning), ("critical", critical)):
        if value is None:
            continue
        if definition.unit == "percent" and not (0 < value <= 100):
            raise ValueError(f"The {label} percentage must be greater than 0 and at most 100")
        if definition.unit == "seconds" and not (0 <= value <= 86_400):
            raise ValueError(f"The {label} wait must be between 0 and 86400 seconds")
    if warning is not None and critical is not None and warning >= critical:
        raise ValueError("The warning threshold must be below the critical threshold")


# -- retention -------------------------------------------------------------


def cleanup_expired_alerts(
    session: Session, settings: Settings, *, now: datetime | None = None
) -> tuple[int, int]:
    """Delete bounded expired history, then resolved alerts whose time has also expired."""

    cutoff = utc_naive((now or datetime.now(UTC)) - timedelta(days=settings.alerts_retention_days))
    repository = AlertRepository(session)
    batch = settings.metrics_retention_batch_size
    events = repository.delete_expired_events(cutoff, limit=batch)
    alerts = repository.delete_resolved_alerts(cutoff, limit=batch)
    return events, alerts
