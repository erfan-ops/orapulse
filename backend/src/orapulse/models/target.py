"""Registered Oracle targets with no plaintext credential columns."""

from __future__ import annotations

from datetime import datetime
from uuid import uuid4

from sqlalchemy import TIMESTAMP, Boolean, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from orapulse.db.base import Base


class MonitoredTarget(Base):
    """Target endpoint, authentication mode and authenticated credential ciphertext."""

    __tablename__ = "op_targets"

    id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False), primary_key=True, default=lambda: str(uuid4())
    )
    display_name: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    host: Mapped[str] = mapped_column(String(253), nullable=False)
    port: Mapped[int] = mapped_column(Integer, nullable=False)
    service_name: Mapped[str] = mapped_column(String(128), nullable=False)
    username: Mapped[str] = mapped_column(String(128), nullable=False)
    encrypted_password: Mapped[str] = mapped_column(String(1024), nullable=False)
    authentication_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=False), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=False), nullable=False)
