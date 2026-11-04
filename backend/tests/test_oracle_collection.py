"""Offline tests for fixed Oracle metric queries, capabilities, and counter math."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.sql.elements import TextClause

from orapulse.oracle.collector import OracleMetricCollector
from orapulse.oracle.deltas import CounterSnapshot, derive_counter_rate
from orapulse.oracle.errors import (
    CapabilityStatus,
    CollectionErrorCategory,
    classify_oracle_error,
)
from orapulse.oracle.metrics import GROUP_QUERY_PARTS, MetricGroup, normalize_rows

_NOW = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)


class _FakeMappings:
    def __init__(self, rows: list[Mapping[str, object]], fetch_sizes: list[int]) -> None:
        self._rows = rows
        self._fetch_sizes = fetch_sizes

    def one(self) -> Mapping[str, object]:
        if not self._rows:
            raise LookupError("The fake identity query returned no rows")
        return self._rows[0]

    def fetchmany(self, size: int) -> list[Mapping[str, object]]:
        self._fetch_sizes.append(size)
        return self._rows[:size]


class _FakeResult:
    def __init__(self, rows: list[Mapping[str, object]], fetch_sizes: list[int]) -> None:
        self._mappings = _FakeMappings(rows, fetch_sizes)

    def mappings(self) -> _FakeMappings:
        return self._mappings


class _FakeConnection:
    def __init__(self, responses: Sequence[Sequence[Mapping[str, object]] | Exception]) -> None:
        self._responses = list(responses)
        self.calls: list[tuple[TextClause, dict[str, int] | None]] = []
        self.fetch_sizes: list[int] = []

    def execute(
        self,
        statement: TextClause,
        parameters: dict[str, int] | None = None,
    ) -> _FakeResult:
        self.calls.append((statement, parameters))
        response = self._responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return _FakeResult(list(response), self.fetch_sizes)


def _identity_row() -> dict[str, object]:
    return {
        "dbid": 123456,
        "database_name": "ORAPULSE_TEST",
        "database_role": "PRIMARY",
        "open_mode": "READ WRITE",
        "oracle_version": "Oracle Database 19c",
        "startup_time": "2026-11-01 08:00:00",
        "instance_name": "orapulse1",
        "instance_number": 1,
        "host_name": "oracle-test-host",
    }


def _cpu_rows() -> list[dict[str, object]]:
    return [
        {"name": "BUSY_TIME", "value": 1200},
        {"name": "IDLE_TIME", "value": 4800},
    ]


def test_all_collector_sql_is_fixed_read_only_and_excludes_history_pack_views() -> None:
    queries = [query for parts in GROUP_QUERY_PARTS.values() for query in parts]
    statements = [query.statement.text.strip() for query in queries]

    assert statements
    assert all(statement.upper().startswith("SELECT ") for statement in statements)
    assert all(
        ":row_limit" in statement
        for query, statement in zip(queries, statements, strict=True)
        if query.bounded
    )
    assert all(
        forbidden not in statement.upper()
        for statement in statements
        for forbidden in ("DBA_HIST_", "V$ACTIVE_SESSION_HISTORY", "V$ASH", "AWR")
    )
    assert all(
        "SQL_TEXT" not in statement.upper() and "SQL_FULLTEXT" not in statement.upper()
        for statement in statements
    )


def test_collector_sql_orders_by_aliases_instead_of_repeating_aggregates() -> None:
    """Oracle 19c rejects a repeated group function in ORDER BY with ORA-00935."""

    statements = [query.statement.text for parts in GROUP_QUERY_PARTS.values() for query in parts]

    assert all("ORDER BY SUM(" not in statement.upper() for statement in statements)
    assert "ORDER BY time_waited DESC" in GROUP_QUERY_PARTS[MetricGroup.WAITS][0].statement.text


def test_workload_collection_maps_busy_and_idle_counters_without_trimming_suffix() -> None:
    logical_reads = {"name": "session logical reads", "value": 250}
    connection = _FakeConnection([[_identity_row()], [logical_reads], _cpu_rows()])

    result = OracleMetricCollector().collect(
        connection,
        MetricGroup.WORKLOAD,
        target_id="target-1",
        row_limit=10,
        sql_row_limit=5,
        now=_NOW,
    )

    assert result.success
    assert not result.partial
    assert result.identity is not None
    assert result.identity.database_name == "ORAPULSE_TEST"
    assert {metric.key: metric.raw_value for metric in result.values} == {
        "workload.logical_reads": Decimal(250),
        "host.cpu_busy_time_cs": Decimal(1200),
        "host.cpu_idle_time_cs": Decimal(4800),
    }
    assert [call[0] for call in connection.calls] == [
        query.statement
        for query in (
            GROUP_QUERY_PARTS[MetricGroup.IDENTITY][0],
            *GROUP_QUERY_PARTS[MetricGroup.WORKLOAD],
        )
    ]


def test_missing_workload_observations_remain_absent_not_zero() -> None:
    assert normalize_rows(MetricGroup.WORKLOAD, []) == []


def test_insufficient_privileges_degrade_only_the_affected_query() -> None:
    connection = _FakeConnection(
        [
            [_identity_row()],
            SQLAlchemyError("ORA-01031: insufficient privileges"),
            _cpu_rows(),
        ]
    )

    result = OracleMetricCollector().collect(
        connection,
        MetricGroup.WORKLOAD,
        target_id="target-1",
        row_limit=10,
        sql_row_limit=5,
        now=_NOW,
    )

    parts = {part.capability.key: part for part in result.parts}
    assert result.success
    assert result.partial
    assert parts["workload.counters"].capability.status is CapabilityStatus.INSUFFICIENT_PRIVILEGES
    assert parts["workload.counters"].capability.error_category == "insufficient_privileges"
    assert parts["workload.counters"].values == ()
    assert len(parts["workload.host_cpu"].values) == 2
    assert result.error_category == "insufficient_privileges"


def test_query_timeout_is_reported_as_a_safe_capability_category() -> None:
    connection = _FakeConnection(
        [
            [_identity_row()],
            SQLAlchemyError("ORA-01013: user requested cancel"),
            _cpu_rows(),
        ]
    )

    result = OracleMetricCollector().collect(
        connection,
        MetricGroup.WORKLOAD,
        target_id="target-1",
        row_limit=10,
        sql_row_limit=5,
        now=_NOW,
    )

    counters = next(part for part in result.parts if part.capability.key == "workload.counters")
    assert counters.capability.status is CapabilityStatus.UNAVAILABLE
    assert counters.capability.error_category == "query_timeout"
    assert "ORA-01013" not in repr(result)


@pytest.mark.parametrize(
    ("message", "expected_status", "expected_category"),
    [
        (
            "ORA-00942: table or view does not exist",
            CapabilityStatus.VIEW_UNAVAILABLE,
            CollectionErrorCategory.VIEW_UNAVAILABLE,
        ),
        (
            "ORA-00933: SQL command not properly ended",
            CapabilityStatus.UNSUPPORTED_VERSION,
            CollectionErrorCategory.UNSUPPORTED_VERSION,
        ),
        (
            "DPY-6005: connection failed",
            CapabilityStatus.CONNECTION_FAILED,
            CollectionErrorCategory.NETWORK,
        ),
    ],
)
def test_oracle_capability_errors_are_classified(
    message: str,
    expected_status: CapabilityStatus,
    expected_category: CollectionErrorCategory,
) -> None:
    assert classify_oracle_error(SQLAlchemyError(message)) == (expected_status, expected_category)


def test_session_query_overflow_is_discarded_and_reported() -> None:
    session_rows = [{"sid": index, "username": "monitor", "status": "ACTIVE"} for index in range(3)]
    connection = _FakeConnection(
        [
            [_identity_row()],
            [{"state": "active", "value": 3}],
            session_rows,
            [],
        ]
    )

    result = OracleMetricCollector().collect(
        connection,
        MetricGroup.SESSIONS,
        target_id="target-1",
        row_limit=2,
        sql_row_limit=1,
        now=_NOW,
    )

    diagnostics = next(
        part for part in result.parts if part.capability.key == "sessions.diagnostics"
    )
    assert diagnostics.capability.status is CapabilityStatus.UNAVAILABLE
    assert diagnostics.capability.error_category == "invalid_result"
    assert diagnostics.rows == ()
    session_call = next(call for call in connection.calls if "FETCH FIRST" in call[0].text)
    assert session_call[1] == {"row_limit": 2}
    assert connection.calls[-1][1] == {}
    assert connection.fetch_sizes == [3, 3, 3]


def test_top_sql_uses_its_separate_tighter_row_limit() -> None:
    rows = [{"sql_id": "abc123", "elapsed_time": 10}, {"sql_id": "def456", "elapsed_time": 9}]
    connection = _FakeConnection([[_identity_row()], rows])

    result = OracleMetricCollector().collect(
        connection,
        MetricGroup.TOP_SQL,
        target_id="target-1",
        row_limit=10,
        sql_row_limit=1,
        now=_NOW,
    )

    part = next(part for part in result.parts if part.capability.key == "top_sql.top_sql")
    assert connection.calls[-1][1] == {"row_limit": 1}
    assert connection.fetch_sizes == [2]
    assert part.capability.status is CapabilityStatus.UNAVAILABLE
    assert part.rows == ()


def test_top_sql_text_variant_is_opt_in_and_bounded() -> None:
    rows = [
        {
            "sql_id": "abc123",
            "plan_hash_value": 42,
            "elapsed_time": 10,
            "cpu_time": 5,
            "buffer_gets": 2,
            "executions": 1,
            "sql_text": "select 1 from dual",
        }
    ]
    connection = _FakeConnection([[_identity_row()], rows])

    result = OracleMetricCollector().collect(
        connection,
        MetricGroup.TOP_SQL,
        target_id="target-1",
        row_limit=10,
        sql_row_limit=5,
        include_sql_text=True,
        now=_NOW,
    )

    statement = connection.calls[-1][0].text
    assert "plan_hash_value" in statement
    assert "SUBSTR(sql_text, 1, 1000) AS sql_text" in statement
    part = next(part for part in result.parts if part.capability.key == "top_sql.top_sql")
    assert part.rows[0]["sql_text"] == "select 1 from dual"


def test_collector_rejects_out_of_bounds_row_limits_before_execution() -> None:
    connection = _FakeConnection([])

    with pytest.raises(ValueError, match="outside supported bounds"):
        OracleMetricCollector().collect(
            connection,
            MetricGroup.WORKLOAD,
            target_id="target-1",
            row_limit=201,
            sql_row_limit=5,
            now=_NOW,
        )

    assert connection.calls == []


def test_counter_rate_uses_elapsed_seconds_and_retains_raw_snapshot() -> None:
    previous_at = _NOW - timedelta(seconds=20)
    previous = CounterSnapshot(Decimal(100), previous_at, "instance-a")

    result = derive_counter_rate(Decimal(160), _NOW, "instance-a", previous)

    assert result.quality == "valid"
    assert result.raw_delta == Decimal(60)
    assert result.rate == Decimal(3)
    assert result.next_baseline == CounterSnapshot(
        Decimal(160), _NOW.replace(tzinfo=None), "instance-a"
    )


def test_counter_reset_and_instance_restart_reset_the_baseline_without_a_rate() -> None:
    previous = CounterSnapshot(Decimal(100), _NOW - timedelta(seconds=10), "instance-a")

    reset = derive_counter_rate(Decimal(20), _NOW, "instance-a", previous)
    restarted = derive_counter_rate(Decimal(20), _NOW, "instance-b", previous)

    assert reset.quality == "counter_reset"
    assert reset.rate is None
    assert reset.next_baseline == CounterSnapshot(
        Decimal(20), _NOW.replace(tzinfo=None), "instance-a"
    )
    assert restarted.quality == "instance_changed"
    assert restarted.rate is None
    assert restarted.next_baseline == CounterSnapshot(
        Decimal(20), _NOW.replace(tzinfo=None), "instance-b"
    )


def test_counter_invalid_values_or_intervals_never_create_a_rate() -> None:
    previous = CounterSnapshot(Decimal(100), _NOW - timedelta(seconds=10), "instance-a")

    missing = derive_counter_rate(None, _NOW, "instance-a", previous)
    negative = derive_counter_rate(Decimal(-1), _NOW, "instance-a", previous)
    no_identity = derive_counter_rate(Decimal(120), _NOW, None, previous)
    zero_interval = derive_counter_rate(Decimal(120), previous.sampled_at, "instance-a", previous)

    assert (missing.rate, missing.quality, missing.next_baseline) == (None, "unavailable", previous)
    assert (negative.rate, negative.quality) == (None, "unavailable")
    assert (no_identity.rate, no_identity.quality, no_identity.next_baseline) == (
        None,
        "instance_unavailable",
        previous,
    )
    assert (zero_interval.rate, zero_interval.quality, zero_interval.next_baseline) == (
        None,
        "invalid_interval",
        previous,
    )
