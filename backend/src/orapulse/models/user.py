"""Application user persistence models and authorization roles."""

from __future__ import annotations

from enum import StrEnum
from uuid import uuid4

from sqlalchemy import CheckConstraint, String
from sqlalchemy.orm import Mapped, mapped_column

from orapulse.db.base import Base
from orapulse.db.types import OracleBoolean


class UserRole(StrEnum):
    """Roles for authenticated dashboard users."""

    ADMIN = "admin"
    VIEWER = "viewer"


class User(Base):
    """Local OraPulse account; only password hashes are persisted."""

    __tablename__ = "op_users"
    __table_args__ = (CheckConstraint('"ACTIVE" IN (0, 1)', name="ck_op_users_active_bool"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid4().hex)
    username: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(String(512), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    active: Mapped[bool] = mapped_column(OracleBoolean(), nullable=False, default=True)
