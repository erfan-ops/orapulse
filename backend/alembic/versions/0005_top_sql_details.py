"""Optional bounded SQL text and plan hash on persisted top-SQL samples.

Revision ID: 0005_top_sql_details
Revises: 0004_alerts
Create Date: 2026-11-04
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0005_top_sql_details"
down_revision = "0004_alerts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "op_top_sql_samples",
        sa.Column("plan_hash_value", sa.Numeric(precision=38, scale=0), nullable=True),
    )
    # SQL text is NULL unless the operator explicitly enables bounded text capture.
    op.add_column(
        "op_top_sql_samples",
        sa.Column("sql_text", sa.String(length=1000), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("op_top_sql_samples", "sql_text")
    op.drop_column("op_top_sql_samples", "plan_hash_value")
