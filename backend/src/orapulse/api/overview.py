"""Administrator-only API for the persisted database fleet overview."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from orapulse.api.auth import require_admin
from orapulse.api.dependencies import get_db
from orapulse.models.session import AuthSession
from orapulse.models.user import User
from orapulse.schemas.overview import OverviewResponse
from orapulse.services.overview import read_overview

router = APIRouter(prefix="/api/v1/overview", tags=["overview"])
_Admin = Annotated[tuple[User, AuthSession], Depends(require_admin)]
_DbSession = Annotated[Session, Depends(get_db)]


@router.get("", response_model=OverviewResponse)
def fleet_overview(
    authenticated: _Admin,
    session: _DbSession,
) -> OverviewResponse:
    """Return a bounded target/collection snapshot without contacting Oracle targets."""

    del authenticated
    return read_overview(session, now=datetime.now(UTC)).response


__all__ = ["fleet_overview", "router"]
