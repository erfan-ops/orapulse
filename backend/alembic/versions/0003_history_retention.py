"""Indexes for bounded history and retention queries.

Revision ID: 0003_history_retention
Revises: 0002_metric_collection
Create Date: 2026-11-01
"""

from __future__ import annotations

from alembic import op

revision = "0003_history_retention"
down_revision = "0002_metric_collection"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_op_metric_samples_target_metric_time",
        "op_metric_samples",
        ["target_id", "metric_key", "sampled_at"],
    )
    op.create_index("ix_op_metric_samples_retention_time", "op_metric_samples", ["sampled_at"])
    op.create_index("ix_op_session_samples_retention_time", "op_session_samples", ["sampled_at"])
    op.create_index("ix_op_session_samples_run", "op_session_samples", ["run_id"])
    op.create_index(
        "ix_op_tablespace_samples_retention_time",
        "op_tablespace_samples",
        ["sampled_at"],
    )
    op.create_index("ix_op_tablespace_samples_run", "op_tablespace_samples", ["run_id"])
    op.create_index("ix_op_top_sql_samples_retention_time", "op_top_sql_samples", ["sampled_at"])
    op.create_index("ix_op_top_sql_samples_run", "op_top_sql_samples", ["run_id"])
    op.create_index("ix_op_collection_runs_finished_at", "op_collection_runs", ["finished_at"])


def downgrade() -> None:
    op.drop_index("ix_op_collection_runs_finished_at", table_name="op_collection_runs")
    op.drop_index("ix_op_top_sql_samples_run", table_name="op_top_sql_samples")
    op.drop_index("ix_op_top_sql_samples_retention_time", table_name="op_top_sql_samples")
    op.drop_index("ix_op_tablespace_samples_run", table_name="op_tablespace_samples")
    op.drop_index("ix_op_tablespace_samples_retention_time", table_name="op_tablespace_samples")
    op.drop_index("ix_op_session_samples_run", table_name="op_session_samples")
    op.drop_index("ix_op_session_samples_retention_time", table_name="op_session_samples")
    op.drop_index("ix_op_metric_samples_retention_time", table_name="op_metric_samples")
    op.drop_index("ix_op_metric_samples_target_metric_time", table_name="op_metric_samples")
