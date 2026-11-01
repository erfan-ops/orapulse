"""Test-only configuration defaults before application modules load."""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from orapulse.core.config import Settings
from orapulse.db.base import Base
from orapulse.db.session import SessionFactory

# Test settings must not load a developer's local .env file or credentials.
os.environ["ORAPULSE_TEST_ISOLATED"] = "1"
os.environ.pop("ORAPULSE_ENVIRONMENT", None)
os.environ.pop("ORAPULSE_DATABASE_URL", None)
os.environ.pop("ORAPULSE_TARGET_ENCRYPTION_KEY", None)
os.environ.pop("ORAPULSE_BOOTSTRAP_ADMIN_USERNAME", None)
os.environ.pop("ORAPULSE_BOOTSTRAP_ADMIN_PASSWORD", None)
os.environ.pop("ORAPULSE_SESSION_COOKIE_SECURE", None)


@pytest.fixture
def api_settings() -> Settings:
    """Return isolated settings for API tests without loading any local secrets."""

    return Settings.model_validate(
        {
            "database_url": (
                "oracle+oracledb://offline:offline-only@central.example.invalid:1521/"
                "?service_name=orapulse_test"
            ),
            "session_cookie_secure": False,
            "cors_origins": ["http://testserver"],
        }
    )


@pytest.fixture
def api_test_db(tmp_path: Path) -> Iterator[tuple[Engine, SessionFactory]]:
    """Create an isolated SQLite schema; no Oracle dialect or connection is used."""

    engine = create_engine(
        f"sqlite:///{tmp_path / 'orapulse-api-tests.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    try:
        yield engine, sessionmaker(bind=engine, expire_on_commit=False, class_=Session)
    finally:
        engine.dispose()
