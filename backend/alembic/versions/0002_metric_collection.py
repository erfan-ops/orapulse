"""Initial collection state, scalar metrics, and latest capabilities.

Revision ID: 0002_metric_collection
Revises: 0001_security_registry
Create Date: 2026-11-01
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_metric_collection"
down_revision = "0001_security_registry"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "op_collector_lease",
        sa.Column("lease_name", sa.String(length=32), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=True),
        sa.Column("lease_until", sa.TIMESTAMP(timezone=False), nullable=True),
        sa.PrimaryKeyConstraint("lease_name", name="pk_op_collector_lease"),
    )
    op.create_table(
        "op_collection_runs",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("target_id", sa.String(length=32), nullable=False),
        sa.Column("group_name", sa.String(length=32), nullable=False),
        sa.Column("started_at", sa.TIMESTAMP(timezone=False), nullable=False),
        sa.Column("finished_at", sa.TIMESTAMP(timezone=False), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("error_category", sa.String(length=64), nullable=True),
        sa.Column("metrics_count", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            '"GROUP_NAME" IN '
            "('identity', 'sessions', 'workload', 'waits', 'memory', 'storage', 'top_sql')",
            name="ck_op_collection_runs_group",
        ),
        sa.CheckConstraint(
            "\"STATUS\" IN ('success', 'partial', 'failed')",
            name="ck_op_collection_runs_status",
        ),
        sa.ForeignKeyConstraint(
            ["target_id"], ["op_targets.id"], ondelete="CASCADE", name="fk_op_runs_target"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_op_collection_runs"),
    )
    op.create_index(
        "ix_op_collection_runs_target_group_time",
        "op_collection_runs",
        ["target_id", "group_name", "started_at"],
    )
    op.create_table(
        "op_collection_schedules",
        sa.Column("target_id", sa.String(length=32), nullable=False),
        sa.Column("group_name", sa.String(length=32), nullable=False),
        sa.Column("last_success_at", sa.TIMESTAMP(timezone=False), nullable=True),
        sa.Column("consecutive_failures", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", sa.TIMESTAMP(timezone=False), nullable=False),
        sa.CheckConstraint(
            '"GROUP_NAME" IN '
            "('identity', 'sessions', 'workload', 'waits', 'memory', 'storage', 'top_sql')",
            name="ck_op_collection_schedules_group",
        ),
        sa.CheckConstraint(
            '"CONSECUTIVE_FAILURES" >= 0', name="ck_op_collection_schedules_failures"
        ),
        sa.ForeignKeyConstraint(
            ["target_id"], ["op_targets.id"], ondelete="CASCADE", name="fk_op_schedules_target"
        ),
        sa.PrimaryKeyConstraint("target_id", "group_name", name="pk_op_collection_schedules"),
    )
    op.create_index(
        "ix_op_collection_schedules_next_attempt",
        "op_collection_schedules",
        ["next_attempt_at"],
    )
    op.create_table(
        "op_metric_samples",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("target_id", sa.String(length=32), nullable=False),
        sa.Column("run_id", sa.String(length=32), nullable=False),
        sa.Column("metric_key", sa.String(length=128), nullable=False),
        sa.Column("dimension", sa.String(length=128), nullable=True),
        sa.Column("metric_kind", sa.String(length=16), nullable=False),
        sa.Column("value", sa.Numeric(precision=38, scale=6), nullable=True),
        sa.Column("raw_value", sa.Numeric(precision=38, scale=0), nullable=True),
        sa.Column("unit", sa.String(length=32), nullable=False),
        sa.Column("raw_unit", sa.String(length=32), nullable=False),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("quality", sa.String(length=32), nullable=False),
        sa.Column("instance_fingerprint", sa.String(length=64), nullable=True),
        sa.Column("sampled_at", sa.TIMESTAMP(timezone=False), nullable=False),
        sa.CheckConstraint(
            "\"METRIC_KIND\" IN ('gauge', 'counter')",
            name="ck_op_metric_samples_kind",
        ),
        sa.ForeignKeyConstraint(
            ["target_id"], ["op_targets.id"], ondelete="CASCADE", name="fk_op_metrics_target"
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["op_collection_runs.id"], ondelete="CASCADE", name="fk_op_metrics_run"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_op_metric_samples"),
    )
    op.create_index(
        "ix_op_metric_samples_target_metric_dimension_time",
        "op_metric_samples",
        ["target_id", "metric_key", "dimension", "sampled_at"],
    )
    op.create_index("ix_op_metric_samples_run", "op_metric_samples", ["run_id"])
    op.create_table(
        "op_session_samples",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("target_id", sa.String(length=32), nullable=False),
        sa.Column("run_id", sa.String(length=32), nullable=False),
        sa.Column("sid", sa.Integer(), nullable=False),
        sa.Column("username", sa.String(length=128), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=True),
        sa.Column("program", sa.String(length=128), nullable=True),
        sa.Column("machine", sa.String(length=253), nullable=True),
        sa.Column("sql_id", sa.String(length=13), nullable=True),
        sa.Column("event", sa.String(length=128), nullable=True),
        sa.Column("wait_class", sa.String(length=64), nullable=True),
        sa.Column("blocking_session", sa.Integer(), nullable=True),
        sa.Column("seconds_in_wait", sa.Integer(), nullable=True),
        sa.Column("sampled_at", sa.TIMESTAMP(timezone=False), nullable=False),
        sa.ForeignKeyConstraint(
            ["target_id"],
            ["op_targets.id"],
            ondelete="CASCADE",
            name="fk_op_session_samples_target",
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["op_collection_runs.id"],
            ondelete="CASCADE",
            name="fk_op_session_samples_run",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_op_session_samples"),
    )
    op.create_index(
        "ix_op_session_samples_target_time", "op_session_samples", ["target_id", "sampled_at"]
    )
    op.create_index(
        "ix_op_session_samples_blocker",
        "op_session_samples",
        ["target_id", "blocking_session", "sampled_at"],
    )
    op.create_table(
        "op_tablespace_samples",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("target_id", sa.String(length=32), nullable=False),
        sa.Column("run_id", sa.String(length=32), nullable=False),
        sa.Column("tablespace_name", sa.String(length=128), nullable=False),
        sa.Column("used_bytes", sa.Numeric(precision=38, scale=0), nullable=False),
        sa.Column("capacity_bytes", sa.Numeric(precision=38, scale=0), nullable=False),
        sa.Column("temp_used_bytes", sa.Numeric(precision=38, scale=0), nullable=True),
        sa.Column("sampled_at", sa.TIMESTAMP(timezone=False), nullable=False),
        sa.ForeignKeyConstraint(
            ["target_id"], ["op_targets.id"], ondelete="CASCADE", name="fk_op_tablespace_target"
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["op_collection_runs.id"], ondelete="CASCADE", name="fk_op_tablespace_run"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_op_tablespace_samples"),
    )
    op.create_index(
        "ix_op_tablespace_samples_target_time", "op_tablespace_samples", ["target_id", "sampled_at"]
    )
    op.create_table(
        "op_top_sql_samples",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("target_id", sa.String(length=32), nullable=False),
        sa.Column("run_id", sa.String(length=32), nullable=False),
        sa.Column("sql_id", sa.String(length=13), nullable=False),
        sa.Column("elapsed_time_us", sa.Numeric(precision=38, scale=0), nullable=True),
        sa.Column("cpu_time_us", sa.Numeric(precision=38, scale=0), nullable=True),
        sa.Column("buffer_gets", sa.Numeric(precision=38, scale=0), nullable=True),
        sa.Column("executions", sa.Numeric(precision=38, scale=0), nullable=True),
        sa.Column("sampled_at", sa.TIMESTAMP(timezone=False), nullable=False),
        sa.ForeignKeyConstraint(
            ["target_id"], ["op_targets.id"], ondelete="CASCADE", name="fk_op_top_sql_target"
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["op_collection_runs.id"], ondelete="CASCADE", name="fk_op_top_sql_run"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_op_top_sql_samples"),
    )
    op.create_index(
        "ix_op_top_sql_samples_target_time", "op_top_sql_samples", ["target_id", "sampled_at"]
    )
    op.create_table(
        "op_target_capabilities",
        sa.Column("target_id", sa.String(length=32), nullable=False),
        sa.Column("capability_key", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("error_category", sa.String(length=64), nullable=True),
        sa.Column("checked_at", sa.TIMESTAMP(timezone=False), nullable=False),
        sa.CheckConstraint(
            '"STATUS" IN '
            "('available', 'insufficient_privileges', 'unsupported_version', "
            "'view_unavailable', 'connection_failed', 'unavailable')",
            name="ck_op_target_capabilities_status",
        ),
        sa.ForeignKeyConstraint(
            ["target_id"], ["op_targets.id"], ondelete="CASCADE", name="fk_op_capability_target"
        ),
        sa.PrimaryKeyConstraint("target_id", "capability_key", name="pk_op_target_capabilities"),
    )
    op.create_table(
        "op_database_identities",
        sa.Column("target_id", sa.String(length=32), nullable=False),
        sa.Column("dbid", sa.String(length=32), nullable=True),
        sa.Column("database_name", sa.String(length=128), nullable=True),
        sa.Column("database_role", sa.String(length=32), nullable=True),
        sa.Column("open_mode", sa.String(length=32), nullable=True),
        sa.Column("oracle_version", sa.String(length=32), nullable=True),
        sa.Column("startup_time_reported", sa.String(length=32), nullable=True),
        sa.Column("instance_name", sa.String(length=128), nullable=True),
        sa.Column("instance_number", sa.Integer(), nullable=True),
        sa.Column("host_name", sa.String(length=253), nullable=True),
        sa.Column("instance_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("host_cpu_percent", sa.Numeric(precision=9, scale=4), nullable=True),
        sa.Column("host_cpu_source", sa.String(length=64), nullable=True),
        sa.Column("last_seen_at", sa.TIMESTAMP(timezone=False), nullable=False),
        sa.ForeignKeyConstraint(
            ["target_id"], ["op_targets.id"], ondelete="CASCADE", name="fk_op_identity_target"
        ),
        sa.PrimaryKeyConstraint("target_id", name="pk_op_database_identities"),
    )


def downgrade() -> None:
    op.drop_table("op_database_identities")
    op.drop_table("op_target_capabilities")

    op.drop_index("ix_op_top_sql_samples_target_time", table_name="op_top_sql_samples")
    op.drop_table("op_top_sql_samples")
    op.drop_index("ix_op_tablespace_samples_target_time", table_name="op_tablespace_samples")
    op.drop_table("op_tablespace_samples")
    op.drop_index("ix_op_session_samples_blocker", table_name="op_session_samples")
    op.drop_index("ix_op_session_samples_target_time", table_name="op_session_samples")
    op.drop_table("op_session_samples")

    op.drop_index("ix_op_metric_samples_run", table_name="op_metric_samples")
    op.drop_index(
        "ix_op_metric_samples_target_metric_dimension_time", table_name="op_metric_samples"
    )
    op.drop_table("op_metric_samples")

    op.drop_index("ix_op_collection_runs_target_group_time", table_name="op_collection_runs")
    op.drop_table("op_collection_runs")
    op.drop_index("ix_op_collection_schedules_next_attempt", table_name="op_collection_schedules")
    op.drop_table("op_collection_schedules")
    op.drop_table("op_collector_lease")
