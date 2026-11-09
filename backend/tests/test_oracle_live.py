"""Opt-in, read-only Oracle connectivity test; skipped without explicit local configuration."""

from __future__ import annotations

import os

import oracledb
import pytest

_DSN = os.environ.get("ORAPULSE_LIVE_ORACLE_DSN")
_USER = os.environ.get("ORAPULSE_LIVE_ORACLE_USER")
_PASSWORD = os.environ.get("ORAPULSE_LIVE_ORACLE_PASSWORD")
_MODE = os.environ.get("ORAPULSE_LIVE_ORACLE_MODE", "password").casefold()

pytestmark = pytest.mark.skipif(
    not (_DSN and _USER and _PASSWORD),
    reason=(
        "Live Oracle integration test is opt-in: set ORAPULSE_LIVE_ORACLE_DSN, "
        "ORAPULSE_LIVE_ORACLE_USER, and ORAPULSE_LIVE_ORACLE_PASSWORD to enable it."
    ),
)


def test_live_read_only_identity_query() -> None:
    """Connect read-only and run the fixed identity statement; never writes to the target."""

    assert _DSN is not None and _USER is not None and _PASSWORD is not None
    connect_args: dict[str, object] = {
        "user": _USER,
        "password": _PASSWORD,
        "dsn": _DSN,
        "tcp_connect_timeout": 15,
    }
    if _MODE == "sysdba":
        connect_args["mode"] = oracledb.AUTH_MODE_SYSDBA
    elif _MODE != "password":
        pytest.fail("ORAPULSE_LIVE_ORACLE_MODE must be 'password' or 'sysdba'")

    with oracledb.connect(**connect_args) as connection:
        connection.call_timeout = 30_000
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION READ ONLY")
            cursor.execute(
                "SELECT SYS_CONTEXT('USERENV', 'DB_NAME'), "
                "SYS_CONTEXT('USERENV', 'INSTANCE_NAME') FROM dual"
            )
            row = cursor.fetchone()

    assert row is not None
    assert row[0]
