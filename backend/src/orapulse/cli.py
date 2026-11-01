"""Console entrypoints for the separate API and collector processes."""

from __future__ import annotations

import sys

import uvicorn

from orapulse.core.config import get_settings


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
    """Fail closed until the independently scheduled collector is implemented."""

    print(
        "OraPulse collector is not implemented yet; no database connection was opened.",
        file=sys.stderr,
    )
    raise SystemExit(2)
