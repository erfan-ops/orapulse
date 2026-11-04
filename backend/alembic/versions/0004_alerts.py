"""Alert state, bounded event history, and per-target rule overrides.

Revision ID: 0004_alerts
Revises: 0003_history_retention
Create Date: 2026-11-04
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004_alerts"
down_revision = "0003_history_retention"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "op_target_alert_rules",
        sa.Column("target_id", sa.String(length=32), nullable=False),
        sa.Column("rule_key", sa.String(length=32), nullable=False),
        sa.Column("enabled", sa.Integer(), nullable=False),
        sa.Column("warning_threshold", sa.Numeric(precision=38, scale=6), nullable=True),
        sa.Column("critical_threshold", sa.Numeric(precision=38, scale=6), nullable=True),
        sa.Column("updated_at", sa.TIMESTAMP(timezone=False), nullable=False),
        sa.CheckConstraint('"ENABLED" IN (0, 1)', name="ck_op_target_alert_rules_enabled_bool"),
        sa.ForeignKeyConstraint(
            ["target_id"],
            ["op_targets.id"],
            ondelete="CASCADE",
            name="fk_op_alert_rules_target",
        ),
        sa.PrimaryKeyConstraint("target_id", "rule_key", name="pk_op_target_alert_rules"),
    )
    op.create_table(
        "op_alerts",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("target_id", sa.String(length=32), nullable=False),
        sa.Column("rule_key", sa.String(length=32), nullable=False),
        sa.Column("fingerprint", sa.String(length=160), nullable=False),
        sa.Column("dimension", sa.String(length=128), nullable=True),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("observed_value", sa.Numeric(precision=38, scale=6), nullable=True),
        sa.Column("threshold_value", sa.Numeric(precision=38, scale=6), nullable=True),
        sa.Column("detail_code", sa.String(length=64), nullable=True),
        sa.Column("first_occurred_at", sa.TIMESTAMP(timezone=False), nullable=False),
        sa.Column("last_occurred_at", sa.TIMESTAMP(timezone=False), nullable=False),
        sa.Column("resolved_at", sa.TIMESTAMP(timezone=False), nullable=True),
        sa.Column("acknowledged_at", sa.TIMESTAMP(timezone=False), nullable=True),
        sa.Column("acknowledged_by", sa.String(length=32), nullable=True),
        sa.CheckConstraint("\"STATUS\" IN ('active', 'resolved')", name="ck_op_alerts_status"),
        sa.CheckConstraint("\"SEVERITY\" IN ('warning', 'critical')", name="ck_op_alerts_severity"),
        sa.ForeignKeyConstraint(
            ["target_id"], ["op_targets.id"], ondelete="CASCADE", name="fk_op_alerts_target"
        ),
        sa.ForeignKeyConstraint(
            ["acknowledged_by"],
            ["op_users.id"],
            ondelete="SET NULL",
            name="fk_op_alerts_acknowledged_by",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_op_alerts"),
        sa.UniqueConstraint("target_id", "fingerprint", name="uq_op_alerts_target_fingerprint"),
    )
    op.create_index(
        "ix_op_alerts_target_status_time",
        "op_alerts",
        ["target_id", "status", "last_occurred_at"],
    )
    op.create_index("ix_op_alerts_status_time", "op_alerts", ["status", "last_occurred_at"])
    op.create_index("ix_op_alerts_resolved_at", "op_alerts", ["resolved_at"])
    op.create_table(
        "op_alert_events",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("alert_id", sa.String(length=32), nullable=False),
        sa.Column("target_id", sa.String(length=32), nullable=False),
        sa.Column("event_type", sa.String(length=16), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("occurred_at", sa.TIMESTAMP(timezone=False), nullable=False),
        sa.Column("actor_user_id", sa.String(length=32), nullable=True),
        sa.Column("observed_value", sa.Numeric(precision=38, scale=6), nullable=True),
        sa.Column("threshold_value", sa.Numeric(precision=38, scale=6), nullable=True),
        sa.Column("detail_code", sa.String(length=64), nullable=True),
        sa.CheckConstraint(
            "\"EVENT_TYPE\" IN ('opened', 'escalated', 'resolved', 'reopened', 'acknowledged')",
            name="ck_op_alert_events_type",
        ),
        sa.CheckConstraint(
            "\"SEVERITY\" IN ('warning', 'critical')", name="ck_op_alert_events_severity"
        ),
        sa.ForeignKeyConstraint(
            ["alert_id"], ["op_alerts.id"], ondelete="CASCADE", name="fk_op_alert_events_alert"
        ),
        sa.ForeignKeyConstraint(
            ["target_id"], ["op_targets.id"], ondelete="CASCADE", name="fk_op_alert_events_target"
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["op_users.id"],
            ondelete="SET NULL",
            name="fk_op_alert_events_actor",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_op_alert_events"),
    )
    op.create_index(
        "ix_op_alert_events_target_time", "op_alert_events", ["target_id", "occurred_at"]
    )
    op.create_index("ix_op_alert_events_alert_time", "op_alert_events", ["alert_id", "occurred_at"])
    op.create_index("ix_op_alert_events_occurred_at", "op_alert_events", ["occurred_at"])


def downgrade() -> None:
    op.drop_index("ix_op_alert_events_occurred_at", table_name="op_alert_events")
    op.drop_index("ix_op_alert_events_alert_time", table_name="op_alert_events")
    op.drop_index("ix_op_alert_events_target_time", table_name="op_alert_events")
    op.drop_table("op_alert_events")
    op.drop_index("ix_op_alerts_resolved_at", table_name="op_alerts")
    op.drop_index("ix_op_alerts_status_time", table_name="op_alerts")
    op.drop_index("ix_op_alerts_target_status_time", table_name="op_alerts")
    op.drop_table("op_alerts")
    op.drop_table("op_target_alert_rules")
