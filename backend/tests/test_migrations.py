"""Offline DDL assertions for the supported Oracle 19c schema types."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def test_offline_migration_uses_oracle_19c_compatible_types() -> None:
    project_root = Path(__file__).resolve().parents[1]
    source_root = project_root / "src"
    child_environment = {
        key: value for key, value in os.environ.items() if not key.startswith("ORAPULSE_")
    }
    child_environment.update(
        {
            "ORAPULSE_TEST_ISOLATED": "1",
            "ORAPULSE_DATABASE_URL": (
                "oracle+oracledb://test:offline-only@example.invalid:1521/"
                "?service_name=offline_test"
            ),
            "PYTHONPATH": str(source_root),
        }
    )
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head", "--sql"],
        cwd=project_root,
        env=child_environment,
        capture_output=True,
        check=True,
        text=True,
    )
    sql = result.stdout
    assert "CREATE TABLE op_alembic_version" in sql
    assert "CREATE TABLE op_users" in sql
    assert "CREATE TABLE op_targets" in sql
    assert "CREATE TABLE op_sessions" in sql
    assert "active INTEGER NOT NULL" in sql
    assert "enabled INTEGER NOT NULL" in sql
    assert "BOOLEAN" not in sql
    assert "VARCHAR2(32 CHAR)" in sql
    assert "TIMESTAMP NOT NULL" in sql
    assert "op_alembic_version (version_num)" in sql
