"""Registered Oracle targets with no plaintext credential columns."""

from __future__ import annotations

from datetime import datetime
from uuid import uuid4

from sqlalchemy import TIMESTAMP, CheckConstraint, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from orapulse.db.base import Base
from orapulse.db.types import OracleBoolean


class MonitoredTarget(Base):
    """Target endpoint, authentication mode and authenticated credential ciphertext."""

    __tablename__ = "op_targets"
    __table_args__ = (CheckConstraint('"ENABLED" IN (0, 1)', name="ck_op_targets_enabled_bool"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid4().hex)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    host: Mapped[str] = mapped_column(String(253), nullable=False)
    port: Mapped[int] = mapped_column(Integer, nullable=False)
    service_name: Mapped[str] = mapped_column(String(128), nullable=False)
    username: Mapped[str] = mapped_column(String(128), nullable=False)
    encrypted_password: Mapped[str] = mapped_column(String(1024), nullable=False)
    authentication_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    enabled: Mapped[bool] = mapped_column(OracleBoolean(), nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=False), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=False), nullable=False)


# Oracle 19c rejects ``IS 1`` (ORA-00908), so enabled rows must use ``= 1``.
# Keep this shared so collector discovery and the overview filter agree and stay compilable.
ENABLED_TARGET = MonitoredTarget.enabled == True  # noqa: E712
