"""Test-only configuration defaults before application modules load."""

import os

# Test configuration must not load a developer's local .env file.
os.environ.setdefault("ORAPULSE_ENVIRONMENT", "development")
os.environ.setdefault("ORAPULSE_DATABASE_URL", "")
os.environ.setdefault("ORAPULSE_TARGET_ENCRYPTION_KEY", "")
os.environ.setdefault("ORAPULSE_BOOTSTRAP_ADMIN_USERNAME", "")
os.environ.setdefault("ORAPULSE_BOOTSTRAP_ADMIN_PASSWORD", "")
os.environ.setdefault("ORAPULSE_SESSION_COOKIE_SECURE", "false")
