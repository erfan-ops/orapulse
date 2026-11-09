"""Console entrypoints for the separate API and collector processes."""

from __future__ import annotations

import signal
import sys
from threading import Event

import structlog
import uvicorn

from orapulse.core.config import get_settings

log = structlog.get_logger(__name__)


def run_api() -> None:
    """Start only the FastAPI server; never start a collector in web workers."""

    settings = get_settings()
    uvicorn.run(
        "orapulse.main:app",
        host=settings.api_host,
        port=settings.api_port,
        reload=settings.environment == "development",
    )


def run_collector() -> None:
    """Run the standalone collector, separate from the FastAPI process."""

    from orapulse.core.logging import configure_logging
    from orapulse.db.session import create_central_engine, create_session_factory
    from orapulse.oracle.connections import TargetConnectionManager
    from orapulse.worker.scheduler import CollectorScheduler

    settings = get_settings()
    if settings.database_url is None:
        print(
            "OraPulse collector requires ORAPULSE_DATABASE_URL for the central application schema.",
            file=sys.stderr,
        )
        raise SystemExit(2)
    if settings.target_encryption_key is None:
        print(
            "OraPulse collector requires ORAPULSE_TARGET_ENCRYPTION_KEY "
            "to decrypt registered targets.",
            file=sys.stderr,
        )
        raise SystemExit(2)

    configure_logging(settings.log_level)
    log.info(
        "OraPulse collector process started",
        environment=settings.environment,
        concurrency=settings.collector_concurrency,
        poll_interval_seconds=settings.collector_poll_interval_seconds,
        intervals=settings.collector_intervals,
    )
    stop_event = Event()

    def request_stop(signum: int, frame: object) -> None:
        del signum, frame
        stop_event.set()

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)
    # Windows service/console supervisors deliver CTRL_BREAK rather than SIGTERM.
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, request_stop)

    engine = create_central_engine(settings)
    manager = TargetConnectionManager(
        settings,
        max_global_connections=settings.collector_concurrency,
    )
    try:
        scheduler = CollectorScheduler(
            settings,
            create_session_factory(engine),
            manager,
        )
        scheduler.run(stop_event)
    except KeyboardInterrupt:
        stop_event.set()
    finally:
        manager.close()
        engine.dispose()
        log.info("OraPulse collector process stopped")
