"""Persisted alert lifecycle, bounded event history, and per-target rule overrides."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import (
    TIMESTAMP,
    CheckConstraint,
    ForeignKey,
    Index,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from orapulse.db.base import Base
from orapulse.db.types import OracleBoolean


class Alert(Base):
    """One deduplicated alert per target, fixed rule, and affected dimension."""

    __tablename__ = "op_alerts"
    __table_args__ = (
        UniqueConstraint("target_id", "fingerprint", name="uq_op_alerts_target_fingerprint"),
        CheckConstraint("\"STATUS\" IN ('active', 'resolved')", name="ck_op_alerts_status"),
        CheckConstraint("\"SEVERITY\" IN ('warning', 'critical')", name="ck_op_alerts_severity"),
        Index("ix_op_alerts_target_status_time", "target_id", "status", "last_occurred_at"),
        Index("ix_op_alerts_status_time", "status", "last_occurred_at"),
        Index("ix_op_alerts_resolved_at", "resolved_at"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid4().hex)
    target_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("op_targets.id", ondelete="CASCADE"), nullable=False
    )
    rule_key: Mapped[str] = mapped_column(String(32), nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(160), nullable=False)
    dimension: Mapped[str | None] = mapped_column(String(128), nullable=True)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    observed_value: Mapped[Decimal | None] = mapped_column(Numeric(38, 6), nullable=True)
    threshold_value: Mapped[Decimal | None] = mapped_column(Numeric(38, 6), nullable=True)
    detail_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    first_occurred_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=False), nullable=False)
    last_occurred_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=False), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=False), nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(
        TIMESTAMP(timezone=False), nullable=True
    )
    acknowledged_by: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("op_users.id", ondelete="SET NULL"), nullable=True
    )


class AlertEvent(Base):
    """Append-only, bounded transition history; no raw Oracle diagnostics or SQL text."""

    __tablename__ = "op_alert_events"
    __table_args__ = (
        CheckConstraint(
            "\"EVENT_TYPE\" IN ('opened', 'escalated', 'resolved', 'reopened', 'acknowledged')",
            name="ck_op_alert_events_type",
        ),
        CheckConstraint(
            "\"SEVERITY\" IN ('warning', 'critical')", name="ck_op_alert_events_severity"
        ),
        Index("ix_op_alert_events_target_time", "target_id", "occurred_at"),
        Index("ix_op_alert_events_alert_time", "alert_id", "occurred_at"),
        Index("ix_op_alert_events_occurred_at", "occurred_at"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid4().hex)
    alert_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("op_alerts.id", ondelete="CASCADE"), nullable=False
    )
    target_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("op_targets.id", ondelete="CASCADE"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(16), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=False), nullable=False)
    actor_user_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("op_users.id", ondelete="SET NULL"), nullable=True
    )
    observed_value: Mapped[Decimal | None] = mapped_column(Numeric(38, 6), nullable=True)
    threshold_value: Mapped[Decimal | None] = mapped_column(Numeric(38, 6), nullable=True)
    detail_code: Mapped[str | None] = mapped_column(String(64), nullable=True)


class TargetAlertRule(Base):
    """Optional per-target override of one fixed alert rule's thresholds or enablement."""

    __tablename__ = "op_target_alert_rules"
    __table_args__ = (
        CheckConstraint('"ENABLED" IN (0, 1)', name="ck_op_target_alert_rules_enabled_bool"),
    )

    target_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("op_targets.id", ondelete="CASCADE"), primary_key=True
    )
    rule_key: Mapped[str] = mapped_column(String(32), primary_key=True)
    enabled: Mapped[bool] = mapped_column(OracleBoolean(), nullable=False, default=True)
    warning_threshold: Mapped[Decimal | None] = mapped_column(Numeric(38, 6), nullable=True)
    critical_threshold: Mapped[Decimal | None] = mapped_column(Numeric(38, 6), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=False), nullable=False)
