"""Alert evaluation pass executed only by the lease-holding collector process."""

from __future__ import annotations

from sqlalchemy.orm import Session

from orapulse.core.config import Settings
from orapulse.services.alerts import AlertCycleResult, evaluate_alerts


def evaluate_once(session: Session, settings: Settings) -> AlertCycleResult:
    """Evaluate fixed rules against persisted state; the caller owns commit or rollback."""

    return evaluate_alerts(session, settings)
