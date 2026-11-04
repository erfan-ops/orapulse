"""Bounded alert read models, filters, and rule-override requests."""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

AlertSeverity = Literal["warning", "critical"]
AlertStatus = Literal["active", "resolved"]
AlertEventType = Literal["opened", "escalated", "resolved", "reopened", "acknowledged"]


class AlertView(BaseModel):
    """One deduplicated alert with display metadata only; no raw target diagnostics."""

    model_config = ConfigDict(extra="forbid")

    id: str
    target_id: str
    target_name: str
    rule_key: str
    rule_title: str
    dimension: str | None
    severity: AlertSeverity
    status: AlertStatus
    observed_value: Decimal | None
    threshold_value: Decimal | None
    threshold_label: str | None
    detail_code: str | None
    first_occurred_at: str
    last_occurred_at: str
    resolved_at: str | None
    acknowledged_at: str | None
    acknowledged_by: str | None


class AlertEventView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    event_type: AlertEventType
    severity: AlertSeverity
    occurred_at: str
    actor: str | None
    observed_value: Decimal | None
    threshold_value: Decimal | None
    detail_code: str | None


class AlertListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AlertView]
    total: int
    limit: int
    offset: int


class AlertDetailResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    alert: AlertView
    events: list[AlertEventView]


class AlertTargetSummary(BaseModel):
    """Active alert counts for one registered target, usable as a safe filter option."""

    model_config = ConfigDict(extra="forbid")

    target_id: str
    display_name: str
    active_warning: int
    active_critical: int


class AlertSummaryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    active_critical: int
    active_warning: int
    active_total: int
    resolved_total: int
    active_by_rule: dict[str, int]
    targets: list[AlertTargetSummary] = Field(default_factory=list)


class AlertRuleCatalogItem(BaseModel):
    """Fixed rule metadata; target thresholds are returned by the per-target rule endpoint."""

    model_config = ConfigDict(extra="forbid")

    key: str
    title: str
    description: str
    unit: str | None
    supports_thresholds: bool
    supports_severity: bool


class AlertRuleCatalogResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rules: list[AlertRuleCatalogItem]


class AlertRuleView(BaseModel):
    """Fixed rule metadata with this target's effective and default thresholds."""

    model_config = ConfigDict(extra="forbid")

    key: str
    title: str
    description: str
    unit: str | None
    supports_thresholds: bool
    supports_severity: bool
    enabled: bool
    overridden: bool
    warning_threshold: Decimal | None
    critical_threshold: Decimal | None
    default_warning_threshold: Decimal | None
    default_critical_threshold: Decimal | None


class TargetAlertRulesResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_id: str
    rules: list[AlertRuleView]


class AlertRuleUpdateRequest(BaseModel):
    """Threshold columns stay nullable; the fixed rule catalog validates applicability."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool | None = None
    warning_threshold: Decimal | None = None
    critical_threshold: Decimal | None = None


class AlertRuleUpdateResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule: AlertRuleView


class AlertEvaluationResponse(BaseModel):
    """Result of one bounded evaluation cycle."""

    model_config = ConfigDict(extra="forbid")

    targets_evaluated: int
    alerts_opened: int
    alerts_escalated: int
    alerts_resolved: int
    alerts_reopened: int


class AlertCleanupResponse(BaseModel):
    """Counts removed by one explicitly requested, bounded alert-retention pass."""

    model_config = ConfigDict(extra="forbid")

    retention_days: int = Field(ge=7, le=3650)
    deleted_events: int = Field(ge=0)
    deleted_alerts: int = Field(ge=0)
