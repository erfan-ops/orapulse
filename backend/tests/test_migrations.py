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
    collection_tables = (
        "op_collector_lease",
        "op_collection_runs",
        "op_collection_schedules",
        "op_metric_samples",
        "op_session_samples",
        "op_tablespace_samples",
        "op_top_sql_samples",
        "op_target_capabilities",
        "op_database_identities",
    )
    for table in collection_tables:
        assert f"CREATE TABLE {table}" in sql
    alert_tables = ("op_target_alert_rules", "op_alerts", "op_alert_events")
    for table in alert_tables:
        assert f"CREATE TABLE {table}" in sql
    assert "active INTEGER NOT NULL" in sql
    assert "enabled INTEGER NOT NULL" in sql
    assert "BOOLEAN" not in sql
    assert "VARCHAR2(32 CHAR)" in sql
    assert "TIMESTAMP NOT NULL" in sql
    assert "TIMESTAMP WITH TIME ZONE" not in sql
    assert "CREATE INDEX ix_op_metric_samples_target_metric_dimension_time" in sql
    assert "CREATE INDEX ix_op_collection_runs_target_group_time" in sql
    assert "CREATE INDEX ix_op_session_samples_blocker" in sql
    assert "CREATE INDEX ix_op_metric_samples_target_metric_time" in sql
    assert sql.count("CREATE INDEX ix_op_metric_samples_run") == 1
    assert "CREATE INDEX ix_op_metric_samples_retention_time" in sql
    assert "CREATE INDEX ix_op_session_samples_retention_time" in sql
    assert "CREATE INDEX ix_op_session_samples_run" in sql
    assert "CREATE INDEX ix_op_tablespace_samples_retention_time" in sql
    assert "CREATE INDEX ix_op_tablespace_samples_run" in sql
    assert "CREATE INDEX ix_op_top_sql_samples_retention_time" in sql
    assert "CREATE INDEX ix_op_top_sql_samples_run" in sql
    assert "CREATE INDEX ix_op_collection_runs_finished_at" in sql
    assert "UPDATE op_alembic_version SET version_num='0002_metric_collection'" in sql
    assert "UPDATE op_alembic_version SET version_num='0003_history_retention'" in sql
    assert "UPDATE op_alembic_version SET version_num='0004_alerts'" in sql
    assert "UPDATE op_alembic_version SET version_num='0005_top_sql_details'" in sql
    assert "ALTER TABLE op_top_sql_samples ADD plan_hash_value NUMERIC(38, 0)" in sql
    assert "ALTER TABLE op_top_sql_samples ADD sql_text VARCHAR2(1000 CHAR)" in sql
    assert "CREATE INDEX ix_op_alerts_target_status_time" in sql
    assert "CREATE INDEX ix_op_alert_events_occurred_at" in sql
    assert "op_alembic_version (version_num)" in sql
