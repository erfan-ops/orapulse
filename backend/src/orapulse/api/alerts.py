"""Authenticated alert state, acknowledgement, and per-target rule configuration APIs."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from orapulse.api.auth import get_authenticated_session, require_admin_csrf
from orapulse.api.dependencies import get_db, get_settings
from orapulse.core.config import Settings
from orapulse.models.session import AuthSession
from orapulse.models.user import User
from orapulse.repositories.alerts import AlertQueryLimitError
from orapulse.schemas.alerts import (
    AlertCleanupResponse,
    AlertDetailResponse,
    AlertListResponse,
    AlertRuleCatalogResponse,
    AlertRuleUpdateRequest,
    AlertRuleUpdateResponse,
    AlertSummaryResponse,
    TargetAlertRulesResponse,
)
from orapulse.services.alerts import (
    acknowledge_alert,
    alert_detail,
    alert_summary,
    cleanup_expired_alerts,
    list_alerts,
    reset_rule_override,
    rule_catalog,
    target_rules,
    update_rule_override,
)

router = APIRouter(prefix="/api/v1", tags=["alerts"])
_Authenticated = Annotated[tuple[User, AuthSession], Depends(get_authenticated_session)]
_AdminWrite = Annotated[tuple[User, AuthSession], Depends(require_admin_csrf)]
_DbSession = Annotated[Session, Depends(get_db)]
_Settings = Annotated[Settings, Depends(get_settings)]


@router.get("/alerts", response_model=AlertListResponse)
def alert_list(
    authenticated: _Authenticated,
    session: _DbSession,
    alert_status: Annotated[str | None, Query(alias="status")] = None,
    severity: Annotated[str | None, Query()] = None,
    target_id: Annotated[str | None, Query()] = None,
    rule_key: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AlertListResponse:
    """Return a bounded newest-first alert page for signed-in users."""

    del authenticated
    try:
        return list_alerts(
            session,
            status=alert_status,
            severity=severity,
            target_id=target_id,
            rule_key=rule_key,
            limit=limit,
            offset=offset,
        )
    except (ValueError, AlertQueryLimitError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from None


@router.get("/alert-rules", response_model=AlertRuleCatalogResponse)
def alert_rule_catalog(authenticated: _Authenticated) -> AlertRuleCatalogResponse:
    """Return fixed rule metadata for alert filters and rule help text."""

    del authenticated
    return rule_catalog()


@router.get("/alerts/summary", response_model=AlertSummaryResponse)
def alert_summary_counts(
    authenticated: _Authenticated,
    session: _DbSession,
) -> AlertSummaryResponse:
    """Return active counts by severity and rule for navigation badges."""

    del authenticated
    return alert_summary(session)


@router.delete("/alerts/expired", response_model=AlertCleanupResponse)
def cleanup_alert_history(
    authenticated: _AdminWrite,
    session: _DbSession,
    settings: _Settings,
) -> AlertCleanupResponse:
    """Run one bounded, Admin-authorized alert-retention batch."""

    del authenticated
    try:
        deleted_events, deleted_alerts = cleanup_expired_alerts(session, settings)
        session.commit()
    except Exception:
        session.rollback()
        raise
    return AlertCleanupResponse(
        retention_days=settings.alerts_retention_days,
        deleted_events=deleted_events,
        deleted_alerts=deleted_alerts,
    )


@router.get("/alerts/{alert_id}", response_model=AlertDetailResponse)
def alert_by_id(
    alert_id: str,
    authenticated: _Authenticated,
    session: _DbSession,
) -> AlertDetailResponse:
    """Return one alert and its bounded transition history."""

    del authenticated
    detail = alert_detail(session, alert_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    return detail


@router.post("/alerts/{alert_id}/acknowledge", response_model=AlertDetailResponse)
def acknowledge(
    alert_id: str,
    authenticated: _AdminWrite,
    session: _DbSession,
) -> AlertDetailResponse:
    """Record one administrator acknowledgement; no remediation is performed."""

    try:
        alert = acknowledge_alert(session, alert_id, authenticated[0].id)
        session.commit()
    except ValueError as error:
        session.rollback()
        raise HTTPException(status_code=409, detail=str(error)) from None
    except Exception:
        session.rollback()
        raise
    if alert is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    detail = alert_detail(session, alert.id)
    if detail is None:  # pragma: no cover - the row was committed in this request
        raise HTTPException(status_code=404, detail="Alert not found")
    return detail


@router.get(
    "/databases/{target_id}/alert-rules",
    response_model=TargetAlertRulesResponse,
)
def database_alert_rules(
    target_id: str,
    authenticated: _Authenticated,
    session: _DbSession,
    settings: _Settings,
) -> TargetAlertRulesResponse:
    """Return fixed rule metadata with this target's effective thresholds."""

    del authenticated
    response = target_rules(session, settings, target_id)
    if response is None:
        raise HTTPException(status_code=404, detail="Target not found")
    return response


@router.patch(
    "/databases/{target_id}/alert-rules/{rule_key}",
    response_model=AlertRuleUpdateResponse,
)
def modify_database_alert_rule(
    target_id: str,
    rule_key: str,
    payload: AlertRuleUpdateRequest,
    authenticated: _AdminWrite,
    session: _DbSession,
    settings: _Settings,
) -> AlertRuleUpdateResponse:
    """Create or update one per-target threshold override after Admin CSRF proof."""

    del authenticated
    try:
        rule = update_rule_override(
            session,
            settings,
            target_id,
            rule_key,
            enabled=payload.enabled,
            warning_threshold=payload.warning_threshold,
            critical_threshold=payload.critical_threshold,
        )
        session.commit()
    except ValueError as error:
        session.rollback()
        raise HTTPException(status_code=422, detail=str(error)) from None
    except Exception:
        session.rollback()
        raise
    if rule is None:
        raise HTTPException(status_code=404, detail="Target not found")
    return AlertRuleUpdateResponse(rule=rule)


@router.delete(
    "/databases/{target_id}/alert-rules/{rule_key}",
    response_model=AlertRuleUpdateResponse,
)
def reset_database_alert_rule(
    target_id: str,
    rule_key: str,
    authenticated: _AdminWrite,
    session: _DbSession,
    settings: _Settings,
) -> AlertRuleUpdateResponse:
    """Remove one override so the target returns to fleet-wide defaults."""

    del authenticated
    try:
        rule = reset_rule_override(session, settings, target_id, rule_key)
        session.commit()
    except ValueError as error:
        session.rollback()
        raise HTTPException(status_code=422, detail=str(error)) from None
    except Exception:
        session.rollback()
        raise
    if rule is None:
        raise HTTPException(status_code=404, detail="Target not found")
    return AlertRuleUpdateResponse(rule=rule)


__all__ = ["router"]
