"""Administrator-only Oracle target registry endpoints."""

from __future__ import annotations

from typing import Annotated, cast

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from orapulse.api.auth import require_admin, require_admin_csrf
from orapulse.api.dependencies import get_db
from orapulse.core.config import Settings
from orapulse.models.session import AuthSession
from orapulse.models.target import MonitoredTarget
from orapulse.models.user import User
from orapulse.oracle.connections import TargetConnectionManager
from orapulse.schemas.targets import (
    TargetConnectionTestResponse,
    TargetCreate,
    TargetResponse,
    TargetUpdate,
)
from orapulse.services.targets import (
    TargetInput,
    TargetNameConflict,
    create_target,
    safe_target_dto,
    to_connection,
    update_target,
)

router = APIRouter(prefix="/api/v1/databases", tags=["database targets"])
_Admin = Annotated[tuple[User, AuthSession], Depends(require_admin)]
_AdminWrite = Annotated[tuple[User, AuthSession], Depends(require_admin_csrf)]
_DbSession = Annotated[Session, Depends(get_db)]


def _settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


def _as_input(payload: TargetCreate | TargetUpdate) -> TargetInput:
    return TargetInput(
        display_name=payload.display_name,
        host=payload.host,
        port=payload.port,
        service_name=payload.service_name,
        username=payload.username,
        authentication_mode=payload.authentication_mode,
        password=(payload.password.get_secret_value() if payload.password is not None else None),
        enabled=getattr(payload, "enabled", True),
    )


def _manager(request: Request) -> TargetConnectionManager:
    return cast(TargetConnectionManager, request.app.state.target_manager)


@router.get("", response_model=list[TargetResponse])
def list_targets(
    authenticated: _Admin,
    session: _DbSession,
) -> list[dict[str, object]]:
    """List safe target metadata; Viewer target-management policy is Admin-only."""

    del authenticated
    targets = session.scalars(select(MonitoredTarget).order_by(MonitoredTarget.display_name)).all()
    return [safe_target_dto(target) for target in targets]


@router.post("", response_model=TargetResponse, status_code=status.HTTP_201_CREATED)
def register_target(
    payload: TargetCreate,
    request: Request,
    authenticated: _AdminWrite,
    session: _DbSession,
) -> dict[str, object]:
    """Create target metadata and encrypt the one-time supplied password."""

    del authenticated
    try:
        target = create_target(session, _as_input(payload), _settings(request))
        session.commit()
    except TargetNameConflict as error:
        session.rollback()
        raise HTTPException(status_code=409, detail=str(error)) from None
    except ValueError as error:
        session.rollback()
        raise HTTPException(status_code=422, detail=str(error)) from None
    except IntegrityError:
        session.rollback()
        raise HTTPException(
            status_code=409, detail="Target registration conflicts with an existing record"
        ) from None
    return safe_target_dto(target)


@router.patch("/{target_id}", response_model=TargetResponse)
def modify_target(
    target_id: str,
    payload: TargetUpdate,
    request: Request,
    authenticated: _AdminWrite,
    session: _DbSession,
) -> dict[str, object]:
    """Update safe endpoint metadata, preserving credentials when omitted."""

    del authenticated
    target = session.get(MonitoredTarget, target_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Target not found")
    try:
        update_target(session, target, _as_input(payload), _settings(request))
        session.commit()
    except TargetNameConflict as error:
        session.rollback()
        raise HTTPException(status_code=409, detail=str(error)) from None
    except ValueError as error:
        session.rollback()
        raise HTTPException(status_code=422, detail=str(error)) from None
    except IntegrityError:
        session.rollback()
        raise HTTPException(
            status_code=409, detail="Target update conflicts with an existing record"
        ) from None
    return safe_target_dto(target)


@router.delete("/{target_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_target(
    target_id: str,
    request: Request,
    response: Response,
    authenticated: _AdminWrite,
    session: _DbSession,
) -> Response:
    """Remove target metadata and dispose its separate engine safely."""

    del authenticated
    target = session.get(MonitoredTarget, target_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Target not found")
    session.delete(target)
    session.commit()
    _manager(request).dispose_target(target_id)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.post("/{target_id}/test", response_model=TargetConnectionTestResponse)
def test_target_connection(
    target_id: str,
    request: Request,
    authenticated: _AdminWrite,
    session: _DbSession,
) -> dict[str, object]:
    """Execute only the manager's fixed read-only identity query after CSRF proof."""

    del authenticated
    target = session.get(MonitoredTarget, target_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Target not found")
    try:
        result = _manager(request).test_connection(to_connection(target))
    except (ValueError, RuntimeError):
        raise HTTPException(status_code=503, detail="Target connection is not configured") from None
    return result
