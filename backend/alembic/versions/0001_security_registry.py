"""Initial target registry and cookie-authentication tables.

Revision ID: 0001_security_registry
Revises:
Create Date: 2026-11-01
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001_security_registry"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "op_users",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("username", sa.String(length=128), nullable=False),
        sa.Column("password_hash", sa.String(length=512), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("active", sa.Integer(), nullable=False),
        sa.CheckConstraint('"ACTIVE" IN (0, 1)', name="ck_op_users_active_bool"),
        sa.PrimaryKeyConstraint("id", name="pk_op_users"),
        sa.UniqueConstraint("username", name="uq_op_users_username"),
    )
    op.create_table(
        "op_targets",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("display_name", sa.String(length=128), nullable=False),
        sa.Column("host", sa.String(length=253), nullable=False),
        sa.Column("port", sa.Integer(), nullable=False),
        sa.Column("service_name", sa.String(length=128), nullable=False),
        sa.Column("username", sa.String(length=128), nullable=False),
        sa.Column("encrypted_password", sa.String(length=1024), nullable=False),
        sa.Column("authentication_mode", sa.String(length=16), nullable=False),
        sa.Column("enabled", sa.Integer(), nullable=False),
        sa.CheckConstraint('"ENABLED" IN (0, 1)', name="ck_op_targets_enabled_bool"),
        sa.Column("created_at", sa.TIMESTAMP(timezone=False), nullable=False),
        sa.Column("updated_at", sa.TIMESTAMP(timezone=False), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_op_targets"),
        sa.UniqueConstraint("display_name", name="uq_op_targets_display_name"),
    )
    op.create_table(
        "op_sessions",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("user_id", sa.String(length=32), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("csrf_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.TIMESTAMP(timezone=False), nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(timezone=False), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["op_users.id"], ondelete="CASCADE", name="fk_op_sessions_user_id_op_users"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_op_sessions"),
        sa.UniqueConstraint("token_hash", name="uq_op_sessions_token_hash"),
    )
    op.create_index("ix_op_sessions_expires_at", "op_sessions", ["expires_at"])


def downgrade() -> None:
    op.drop_index("ix_op_sessions_expires_at", table_name="op_sessions")
    op.drop_table("op_sessions")
    op.drop_table("op_targets")
    op.drop_table("op_users")
