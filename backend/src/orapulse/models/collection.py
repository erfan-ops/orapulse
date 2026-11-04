"""Collector leases, runs, sampled metrics, capabilities, and latest identity."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import (
    TIMESTAMP,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column

from orapulse.db.base import Base


class CollectorLease(Base):
    """Single central-database lease row that prevents duplicate collector owners."""

    __tablename__ = "op_collector_lease"

    lease_name: Mapped[str] = mapped_column(String(32), primary_key=True)
    owner_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_until: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=False), nullable=True)


class CollectionRun(Base):
    """One bounded collection attempt for a target and metric group."""

    __tablename__ = "op_collection_runs"
    __table_args__ = (
        CheckConstraint(
            '"GROUP_NAME" IN '
            "('identity', 'sessions', 'workload', 'waits', 'memory', 'storage', 'top_sql')",
            name="ck_op_collection_runs_group",
        ),
        CheckConstraint(
            "\"STATUS\" IN ('success', 'partial', 'failed')",
            name="ck_op_collection_runs_status",
        ),
        Index("ix_op_collection_runs_target_group_time", "target_id", "group_name", "started_at"),
        Index("ix_op_collection_runs_finished_at", "finished_at"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid4().hex)
    target_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("op_targets.id", ondelete="CASCADE"), nullable=False
    )
    group_name: Mapped[str] = mapped_column(String(32), nullable=False)
    started_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=False), nullable=False)
    finished_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=False), nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    error_category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    metrics_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class CollectionSchedule(Base):
    """Per-target, per-group scheduling and failure backoff state."""

    __tablename__ = "op_collection_schedules"
    __table_args__ = (
        CheckConstraint(
            '"GROUP_NAME" IN '
            "('identity', 'sessions', 'workload', 'waits', 'memory', 'storage', 'top_sql')",
            name="ck_op_collection_schedules_group",
        ),
        Index(
            "ix_op_collection_schedules_next_attempt",
            "next_attempt_at",
        ),
        CheckConstraint('"CONSECUTIVE_FAILURES" >= 0', name="ck_op_collection_schedules_failures"),
    )

    target_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("op_targets.id", ondelete="CASCADE"), primary_key=True
    )
    group_name: Mapped[str] = mapped_column(String(32), primary_key=True)
    last_success_at: Mapped[datetime | None] = mapped_column(
        TIMESTAMP(timezone=False), nullable=True
    )
    consecutive_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=False), nullable=False)


class MetricSample(Base):
    """A scalar gauge or counter snapshot; secrets and unbounded SQL text are excluded."""

    __tablename__ = "op_metric_samples"
    __table_args__ = (
        CheckConstraint(
            "\"METRIC_KIND\" IN ('gauge', 'counter')", name="ck_op_metric_samples_kind"
        ),
        Index(
            "ix_op_metric_samples_target_metric_dimension_time",
            "target_id",
            "metric_key",
            "dimension",
            "sampled_at",
        ),
        Index("ix_op_metric_samples_target_metric_time", "target_id", "metric_key", "sampled_at"),
        Index("ix_op_metric_samples_retention_time", "sampled_at"),
        Index("ix_op_metric_samples_run", "run_id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid4().hex)
    target_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("op_targets.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("op_collection_runs.id", ondelete="CASCADE"), nullable=False
    )
    metric_key: Mapped[str] = mapped_column(String(128), nullable=False)
    dimension: Mapped[str | None] = mapped_column(String(128), nullable=True)
    metric_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    value: Mapped[Decimal | None] = mapped_column(Numeric(38, 6), nullable=True)
    raw_value: Mapped[Decimal | None] = mapped_column(Numeric(38, 0), nullable=True)
    unit: Mapped[str] = mapped_column(String(32), nullable=False)
    raw_unit: Mapped[str] = mapped_column(String(32), nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    quality: Mapped[str] = mapped_column(String(32), nullable=False)
    instance_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sampled_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=False), nullable=False)


class SessionSample(Base):
    """Bounded SQL-text-free session and blocker diagnostic row."""

    __tablename__ = "op_session_samples"
    __table_args__ = (
        Index("ix_op_session_samples_target_time", "target_id", "sampled_at"),
        Index("ix_op_session_samples_blocker", "target_id", "blocking_session", "sampled_at"),
        Index("ix_op_session_samples_retention_time", "sampled_at"),
        Index("ix_op_session_samples_run", "run_id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid4().hex)
    target_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("op_targets.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("op_collection_runs.id", ondelete="CASCADE"), nullable=False
    )
    sid: Mapped[int] = mapped_column(Integer, nullable=False)
    username: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    program: Mapped[str | None] = mapped_column(String(128), nullable=True)
    machine: Mapped[str | None] = mapped_column(String(253), nullable=True)
    sql_id: Mapped[str | None] = mapped_column(String(13), nullable=True)
    event: Mapped[str | None] = mapped_column(String(128), nullable=True)
    wait_class: Mapped[str | None] = mapped_column(String(64), nullable=True)
    blocking_session: Mapped[int | None] = mapped_column(Integer, nullable=True)
    seconds_in_wait: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sampled_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=False), nullable=False)


class TablespaceSample(Base):
    """Bounded tablespace gauge and observed temporary-space usage."""

    __tablename__ = "op_tablespace_samples"
    __table_args__ = (
        Index("ix_op_tablespace_samples_target_time", "target_id", "sampled_at"),
        Index("ix_op_tablespace_samples_retention_time", "sampled_at"),
        Index("ix_op_tablespace_samples_run", "run_id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid4().hex)
    target_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("op_targets.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("op_collection_runs.id", ondelete="CASCADE"), nullable=False
    )
    tablespace_name: Mapped[str] = mapped_column(String(128), nullable=False)
    used_bytes: Mapped[Decimal] = mapped_column(Numeric(38, 0), nullable=False)
    capacity_bytes: Mapped[Decimal] = mapped_column(Numeric(38, 0), nullable=False)
    temp_used_bytes: Mapped[Decimal | None] = mapped_column(Numeric(38, 0), nullable=True)
    sampled_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=False), nullable=False)


class TopSqlSample(Base):
    """Bounded sampled shared-pool SQL counters keyed only by SQL ID."""

    __tablename__ = "op_top_sql_samples"
    __table_args__ = (
        Index("ix_op_top_sql_samples_target_time", "target_id", "sampled_at"),
        Index("ix_op_top_sql_samples_retention_time", "sampled_at"),
        Index("ix_op_top_sql_samples_run", "run_id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid4().hex)
    target_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("op_targets.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("op_collection_runs.id", ondelete="CASCADE"), nullable=False
    )
    sql_id: Mapped[str] = mapped_column(String(13), nullable=False)
    plan_hash_value: Mapped[Decimal | None] = mapped_column(Numeric(38, 0), nullable=True)
    # Optional bounded SQL text, stored only when ORAPULSE_COLLECTOR_SQL_TEXT_ENABLED is true.
    sql_text: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    elapsed_time_us: Mapped[Decimal | None] = mapped_column(Numeric(38, 0), nullable=True)
    cpu_time_us: Mapped[Decimal | None] = mapped_column(Numeric(38, 0), nullable=True)
    buffer_gets: Mapped[Decimal | None] = mapped_column(Numeric(38, 0), nullable=True)
    executions: Mapped[Decimal | None] = mapped_column(Numeric(38, 0), nullable=True)
    sampled_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=False), nullable=False)


class TargetCapability(Base):
    """Latest safe availability state for one fixed collector capability."""

    __tablename__ = "op_target_capabilities"
    __table_args__ = (
        CheckConstraint(
            '"STATUS" IN '
            "('available', 'insufficient_privileges', 'unsupported_version', "
            "'view_unavailable', 'connection_failed', 'unavailable')",
            name="ck_op_target_capabilities_status",
        ),
    )

    target_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("op_targets.id", ondelete="CASCADE"), primary_key=True
    )
    capability_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    error_category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    checked_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=False), nullable=False)


class DatabaseIdentity(Base):
    """Most recently observed Oracle identity, with source startup time kept opaque."""

    __tablename__ = "op_database_identities"

    target_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("op_targets.id", ondelete="CASCADE"), primary_key=True
    )
    dbid: Mapped[str | None] = mapped_column(String(32), nullable=True)
    database_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    database_role: Mapped[str | None] = mapped_column(String(32), nullable=True)
    open_mode: Mapped[str | None] = mapped_column(String(32), nullable=True)
    oracle_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    startup_time_reported: Mapped[str | None] = mapped_column(String(32), nullable=True)
    instance_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    instance_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    host_name: Mapped[str | None] = mapped_column(String(253), nullable=True)
    instance_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=False), nullable=False)
    host_cpu_percent: Mapped[Decimal | None] = mapped_column(Numeric(9, 4), nullable=True)
    host_cpu_source: Mapped[str | None] = mapped_column(String(64), nullable=True)
