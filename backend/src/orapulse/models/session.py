"""Revocable server-side sessions and one-time CSRF nonce storage."""

from __future__ import annotations

from datetime import datetime
from uuid import uuid4

from sqlalchemy import TIMESTAMP, ForeignKey, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from orapulse.db.base import Base


class AuthSession(Base):
    """Session token digest and expiry; the cookie token is never persisted."""

    __tablename__ = "op_sessions"

    id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False), primary_key=True, default=lambda: str(uuid4())
    )
    user_id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False), ForeignKey("op_users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    csrf_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=False), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=False), nullable=False)
