"""Configuration tests avoid loading machine-local environment files."""

import pytest
from pydantic import SecretStr, ValidationError

from orapulse.core.config import Settings


def _settings(**values: object) -> Settings:
    return Settings.model_validate(values)


def test_default_settings_do_not_claim_a_database_or_production() -> None:
    settings = _settings()

    assert settings.environment == "development"
    assert settings.database_url is None
    assert settings.cors_origins == ["http://localhost:5173", "http://127.0.0.1:5173"]


def test_database_url_is_validated_and_repr_is_secret_safe() -> None:
    value = "oracle+oracledb://sample-user:a-secret@db.example.invalid:1521/?service_name=sample"
    settings = _settings(database_url=value)

    assert isinstance(settings.database_url, SecretStr)
    assert "a-secret" not in repr(settings)

    with pytest.raises(ValidationError, match="Oracle SQLAlchemy URL"):
        _settings(
            database_url="oracle+oracledb://user:@db.example.invalid:1521/?service_name=sample"
        )

    with pytest.raises(ValidationError, match="Oracle SQLAlchemy URL"):
        _settings(database_url="postgresql://user:secret@host/db")


def test_production_requires_a_central_database_url() -> None:
    with pytest.raises(ValidationError, match="required in production"):
        _settings(environment="production")


def test_cors_entries_must_be_origins_only() -> None:
    with pytest.raises(ValidationError, match="without paths"):
        _settings(cors_origins=["https://example.invalid/application"])
