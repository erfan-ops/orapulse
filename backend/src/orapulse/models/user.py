"""Application user persistence models and authorization roles."""

from __future__ import annotations

from enum import StrEnum
from uuid import uuid4

from sqlalchemy import Boolean, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from orapulse.db.base import Base


class UserRole(StrEnum):
    """Roles for authenticated dashboard users."""

    ADMIN = "admin"
    VIEWER = "viewer"


class User(Base):
    """Local OraPulse account; only password hashes are persisted."""

    __tablename__ = "op_users"

    id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False), primary_key=True, default=lambda: str(uuid4())
    )
    username: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(String(512), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
