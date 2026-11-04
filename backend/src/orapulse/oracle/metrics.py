"""Fixed, read-only Oracle metric query contracts and normalization."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum

from sqlalchemy import text
from sqlalchemy.sql.elements import TextClause


class MetricGroup(StrEnum):
    """Supported scheduler group identifiers and database constraint values."""

    IDENTITY = "identity"
    SESSIONS = "sessions"
    WORKLOAD = "workload"
    WAITS = "waits"
    MEMORY = "memory"
    STORAGE = "storage"
    TOP_SQL = "top_sql"


@dataclass(frozen=True, slots=True)
class MetricDefinition:
    """Metric source, kind, raw/derived unit, cadence group, and capability."""

    key: str
    group: MetricGroup
    kind: str
    unit: str
    raw_unit: str
    source: str
    capability: str


METRIC_CATALOG: tuple[MetricDefinition, ...] = (
    MetricDefinition(
        "sessions.total",
        MetricGroup.SESSIONS,
        "gauge",
        "sessions",
        "sessions",
        "V$SESSION",
        "sessions.summary",
    ),
    MetricDefinition(
        "sessions.active",
        MetricGroup.SESSIONS,
        "gauge",
        "sessions",
        "sessions",
        "V$SESSION",
        "sessions.summary",
    ),
    MetricDefinition(
        "sessions.inactive",
        MetricGroup.SESSIONS,
        "gauge",
        "sessions",
        "sessions",
        "V$SESSION",
        "sessions.summary",
    ),
    MetricDefinition(
        "sessions.other",
        MetricGroup.SESSIONS,
        "gauge",
        "sessions",
        "sessions",
        "V$SESSION",
        "sessions.summary",
    ),
    MetricDefinition(
        "sessions.utilization",
        MetricGroup.SESSIONS,
        "gauge",
        "sessions",
        "sessions",
        "V$RESOURCE_LIMIT",
        "sessions.resource_limits",
    ),
    MetricDefinition(
        "sessions.limit",
        MetricGroup.SESSIONS,
        "gauge",
        "sessions",
        "sessions",
        "V$RESOURCE_LIMIT",
        "sessions.resource_limits",
    ),
    MetricDefinition(
        "workload.logical_reads",
        MetricGroup.WORKLOAD,
        "counter",
        "count_per_second",
        "count",
        "V$SYSSTAT",
        "workload.counters",
    ),
    MetricDefinition(
        "workload.physical_reads",
        MetricGroup.WORKLOAD,
        "counter",
        "count_per_second",
        "count",
        "V$SYSSTAT",
        "workload.counters",
    ),
    MetricDefinition(
        "workload.redo_bytes",
        MetricGroup.WORKLOAD,
        "counter",
        "bytes_per_second",
        "bytes",
        "V$SYSSTAT",
        "workload.counters",
    ),
    MetricDefinition(
        "workload.user_commits",
        MetricGroup.WORKLOAD,
        "counter",
        "count_per_second",
        "count",
        "V$SYSSTAT",
        "workload.counters",
    ),
    MetricDefinition(
        "workload.user_rollbacks",
        MetricGroup.WORKLOAD,
        "counter",
        "count_per_second",
        "count",
        "V$SYSSTAT",
        "workload.counters",
    ),
    MetricDefinition(
        "host.cpu_busy_time_cs",
        MetricGroup.WORKLOAD,
        "counter",
        "centiseconds_per_second",
        "centiseconds",
        "V$OSSTAT",
        "workload.host_cpu",
    ),
    MetricDefinition(
        "host.cpu_idle_time_cs",
        MetricGroup.WORKLOAD,
        "counter",
        "centiseconds_per_second",
        "centiseconds",
        "V$OSSTAT",
        "workload.host_cpu",
    ),
    MetricDefinition(
        "host.cpu_percent",
        MetricGroup.WORKLOAD,
        "gauge",
        "percent",
        "percent",
        "V$OSSTAT",
        "workload.host_cpu",
    ),
    MetricDefinition(
        "waits.time_waited",
        MetricGroup.WAITS,
        "counter",
        "centiseconds_per_second",
        "centiseconds",
        "V$SYSTEM_WAIT_CLASS",
        "waits.classes",
    ),
    MetricDefinition(
        "waits.total_waits",
        MetricGroup.WAITS,
        "counter",
        "count_per_second",
        "count",
        "V$SYSTEM_WAIT_CLASS",
        "waits.classes",
    ),
    MetricDefinition(
        "memory.sga_bytes", MetricGroup.MEMORY, "gauge", "bytes", "bytes", "V$SGA", "memory.memory"
    ),
    MetricDefinition(
        "memory.pga_allocated_bytes",
        MetricGroup.MEMORY,
        "gauge",
        "bytes",
        "bytes",
        "V$PGASTAT",
        "memory.memory",
    ),
    MetricDefinition(
        "memory.pga_inuse_bytes",
        MetricGroup.MEMORY,
        "gauge",
        "bytes",
        "bytes",
        "V$PGASTAT",
        "memory.memory",
    ),
    MetricDefinition(
        "storage.tablespace_used_bytes",
        MetricGroup.STORAGE,
        "gauge",
        "bytes",
        "bytes",
        "DBA_TABLESPACE_USAGE_METRICS",
        "storage.tablespaces",
    ),
    MetricDefinition(
        "storage.tablespace_capacity_bytes",
        MetricGroup.STORAGE,
        "gauge",
        "bytes",
        "bytes",
        "DBA_TABLESPACE_USAGE_METRICS",
        "storage.tablespaces",
    ),
    MetricDefinition(
        "storage.temp_used_bytes",
        MetricGroup.STORAGE,
        "gauge",
        "bytes",
        "bytes",
        "V$TEMP_SPACE_HEADER",
        "storage.temporary",
    ),
    MetricDefinition(
        "top_sql.elapsed_time_us",
        MetricGroup.TOP_SQL,
        "counter",
        "microseconds_per_second",
        "microseconds",
        "V$SQLSTATS",
        "top_sql.top_sql",
    ),
    MetricDefinition(
        "top_sql.cpu_time_us",
        MetricGroup.TOP_SQL,
        "counter",
        "microseconds_per_second",
        "microseconds",
        "V$SQLSTATS",
        "top_sql.top_sql",
    ),
    MetricDefinition(
        "top_sql.buffer_gets",
        MetricGroup.TOP_SQL,
        "counter",
        "count_per_second",
        "count",
        "V$SQLSTATS",
        "top_sql.top_sql",
    ),
    MetricDefinition(
        "top_sql.executions",
        MetricGroup.TOP_SQL,
        "counter",
        "count_per_second",
        "count",
        "V$SQLSTATS",
        "top_sql.top_sql",
    ),
)

DEFINITIONS_BY_GROUP: dict[MetricGroup, tuple[MetricDefinition, ...]] = {
    group: tuple(item for item in METRIC_CATALOG if item.group is group) for group in MetricGroup
}


@dataclass(frozen=True, slots=True)
class MetricQuery:
    """One fixed query within a group; SQL is never user-provided."""

    part: str
    statement: TextClause
    bounded: bool = False


# Oracle identifiers below are fixed compile-time constants.
GROUP_QUERY_PARTS: dict[MetricGroup, tuple[MetricQuery, ...]] = {
    MetricGroup.IDENTITY: (
        MetricQuery(
            "identity",
            text(
                "SELECT d.dbid, d.name AS database_name, d.database_role, d.open_mode, "
                "(SELECT MAX(banner) FROM v$version "
                "WHERE banner LIKE 'Oracle%') AS oracle_version, "
                "i.startup_time, i.instance_name, i.instance_number, i.host_name "
                "FROM v$database d CROSS JOIN v$instance i"
            ),
        ),
    ),
    MetricGroup.SESSIONS: (
        MetricQuery(
            "summary",
            text(
                "SELECT CASE WHEN status = 'ACTIVE' THEN 'active' "
                "WHEN status = 'INACTIVE' THEN 'inactive' "
                "ELSE 'other' END AS state, COUNT(*) AS value "
                "FROM v$session WHERE type = 'USER' GROUP BY "
                "CASE WHEN status = 'ACTIVE' THEN 'active' "
                "WHEN status = 'INACTIVE' THEN 'inactive' ELSE 'other' END"
            ),
        ),
        MetricQuery(
            "diagnostics",
            text(
                "SELECT sid, username, status, program, machine, sql_id, event, wait_class, "
                "blocking_session, seconds_in_wait FROM v$session "
                "WHERE type = 'USER' AND (status = 'ACTIVE' OR blocking_session IS NOT NULL) "
                "ORDER BY CASE WHEN blocking_session IS NOT NULL THEN 0 ELSE 1 END, "
                "seconds_in_wait DESC FETCH FIRST :row_limit ROWS ONLY"
            ),
            bounded=True,
        ),
        MetricQuery(
            "resource_limits",
            text(
                "SELECT resource_name, current_utilization, limit_value "
                "FROM v$resource_limit WHERE resource_name IN ('sessions', 'processes')"
            ),
        ),
    ),
    MetricGroup.WORKLOAD: (
        MetricQuery(
            "counters",
            text(
                "SELECT name, value FROM v$sysstat WHERE name IN "
                "('session logical reads', 'physical reads', 'redo size', "
                "'user commits', 'user rollbacks')"
            ),
        ),
        MetricQuery(
            "host_cpu",
            text(
                "SELECT stat_name AS name, value FROM v$osstat "
                "WHERE stat_name IN ('BUSY_TIME', 'IDLE_TIME')"
            ),
        ),
    ),
    MetricGroup.WAITS: (
        MetricQuery(
            "classes",
            text(
                "SELECT wait_class, SUM(time_waited) AS time_waited, "
                "SUM(total_waits) AS total_waits "
                "FROM v$system_wait_class WHERE wait_class <> 'Idle' GROUP BY wait_class "
                "ORDER BY time_waited DESC FETCH FIRST 20 ROWS ONLY"
            ),
        ),
    ),
    MetricGroup.MEMORY: (
        MetricQuery(
            "memory",
            text(
                "SELECT 'sga_bytes' AS name, SUM(value) AS value FROM v$sga "
                "UNION ALL SELECT name, value FROM v$pgastat "
                "WHERE name IN ('total PGA allocated', 'total PGA inuse')"
            ),
        ),
    ),
    MetricGroup.STORAGE: (
        MetricQuery(
            "tablespaces",
            text(
                "SELECT m.tablespace_name, m.used_space * t.block_size AS used_bytes, "
                "m.tablespace_size * t.block_size AS capacity_bytes "
                "FROM dba_tablespace_usage_metrics m JOIN dba_tablespaces t "
                "ON t.tablespace_name = m.tablespace_name "
                "ORDER BY m.tablespace_name FETCH FIRST :row_limit ROWS ONLY"
            ),
            bounded=True,
        ),
        MetricQuery(
            "temporary",
            text(
                "SELECT tablespace_name, SUM(bytes_used) AS used_bytes "
                "FROM v$temp_space_header GROUP BY tablespace_name "
                "ORDER BY tablespace_name FETCH FIRST :row_limit ROWS ONLY"
            ),
            bounded=True,
        ),
    ),
    MetricGroup.TOP_SQL: (
        MetricQuery(
            "top_sql",
            text(
                "SELECT sql_id, plan_hash_value, elapsed_time, cpu_time, buffer_gets, executions "
                "FROM v$sqlstats WHERE executions > 0 "
                "ORDER BY elapsed_time DESC FETCH FIRST :row_limit ROWS ONLY"
            ),
            bounded=True,
        ),
    ),
}

# Optional SQL-text variant of the fixed top-SQL statement. It is executed only when
# ORAPULSE_COLLECTOR_SQL_TEXT_ENABLED is true. SUBSTR truncates the CLOB on the target so the
# collector never transfers more than 1000 characters; persistence applies a tighter bound.
TOP_SQL_TEXT_QUERY = MetricQuery(
    "top_sql",
    text(
        "SELECT sql_id, plan_hash_value, elapsed_time, cpu_time, buffer_gets, executions, "
        "SUBSTR(sql_text, 1, 1000) AS sql_text "
        "FROM v$sqlstats WHERE executions > 0 "
        "ORDER BY elapsed_time DESC FETCH FIRST :row_limit ROWS ONLY"
    ),
    bounded=True,
)
GROUP_QUERIES = {group: parts[0].statement for group, parts in GROUP_QUERY_PARTS.items()}
CAPABILITY_QUERIES = {group.value: parts[0].statement for group, parts in GROUP_QUERY_PARTS.items()}

_COUNTER_NAMES = {
    "session logical reads": "workload.logical_reads",
    "physical reads": "workload.physical_reads",
    "redo size": "workload.redo_bytes",
    "user commits": "workload.user_commits",
    "user rollbacks": "workload.user_rollbacks",
}
_MEMORY_NAMES = {
    "sga_bytes": ("memory.sga_bytes", "V$SGA"),
    "total pga allocated": ("memory.pga_allocated_bytes", "V$PGASTAT"),
    "total pga inuse": ("memory.pga_inuse_bytes", "V$PGASTAT"),
}
_OSSTAT_NAMES = {
    "busy_time": "host.cpu_busy_time_cs",
    "idle_time": "host.cpu_idle_time_cs",
}
_RESOURCE_LIMIT_NAMES = frozenset({"sessions", "processes"})


@dataclass(frozen=True, slots=True)
class MetricValue:
    """Normalized observation, keeping raw counter units distinct from derived rates."""

    key: str
    value: Decimal | None
    raw_value: Decimal | None
    kind: str
    unit: str
    raw_unit: str
    source: str
    dimension: str | None = None
    quality: str = "observed"


@dataclass(frozen=True, slots=True)
class IdentitySnapshot:
    """Safe single-instance identity fields plus a change-detecting fingerprint."""

    dbid: str | None
    database_name: str | None
    database_role: str | None
    open_mode: str | None
    oracle_version: str | None
    startup_time_reported: str | None
    instance_name: str | None
    instance_number: int | None
    host_name: str | None
    fingerprint: str


def safe_text(value: object, limit: int = 253) -> str | None:
    if value is None:
        return None
    cleaned = "".join(character for character in str(value) if character.isprintable()).strip()
    return cleaned[:limit] or None


def _decimal(value: object) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    if not number.is_finite() or abs(number) > Decimal("1e30"):
        return None
    return number


def _optional_integer(value: object) -> int | None:
    """Return an exact finite integer; malformed Oracle values stay unavailable."""

    number = _decimal(value)
    if number is None or number != number.to_integral_value():
        return None
    return int(number)


def identity_from_row(row: Mapping[str, object]) -> IdentitySnapshot:
    """Convert a result row to safe bounded identity fields and fingerprint."""

    values = {
        "dbid": safe_text(row["dbid"], 32),
        "database_name": safe_text(row["database_name"], 128),
        "database_role": safe_text(row["database_role"], 32),
        "open_mode": safe_text(row["open_mode"], 32),
        "oracle_version": safe_text(row["oracle_version"], 32),
        "startup_time_reported": safe_text(row["startup_time"], 32),
        "instance_name": safe_text(row["instance_name"], 128),
        "instance_number": _optional_integer(row["instance_number"]),
        "host_name": safe_text(row["host_name"], 253),
    }
    identity_parts = (
        values["dbid"],
        values["database_name"],
        values["instance_name"],
        str(values["instance_number"]),
        values["startup_time_reported"],
    )
    fingerprint = hashlib.sha256(
        "|".join(part or "" for part in identity_parts).encode()
    ).hexdigest()
    return IdentitySnapshot(**values, fingerprint=fingerprint)


def normalize_resource_limits(
    rows: Sequence[Mapping[str, object]],
    *,
    max_rows: int = 200,
) -> list[MetricValue]:
    """Normalize V$RESOURCE_LIMIT rows; LIMIT_VALUE is text and may read ``UNLIMITED``."""

    if not 1 <= max_rows <= 200:
        raise ValueError("Collector row limit must be between 1 and 200")
    values: list[MetricValue] = []
    for row in rows[:max_rows]:
        resource = safe_text(row["resource_name"], 32)
        if resource is None or resource.casefold() not in _RESOURCE_LIMIT_NAMES:
            continue
        dimension = resource.casefold()
        current = _decimal(row["current_utilization"])
        if current is not None and current >= 0:
            values.append(
                MetricValue(
                    "sessions.utilization",
                    current,
                    current,
                    "gauge",
                    "sessions",
                    "sessions",
                    "V$RESOURCE_LIMIT",
                    dimension,
                )
            )
        limit = _decimal(row["limit_value"])
        if limit is not None and limit > 0:
            values.append(
                MetricValue(
                    "sessions.limit",
                    limit,
                    limit,
                    "gauge",
                    "sessions",
                    "sessions",
                    "V$RESOURCE_LIMIT",
                    dimension,
                )
            )
    return values


def normalize_rows(
    group: MetricGroup,
    rows: Sequence[Mapping[str, object]],
    *,
    max_rows: int = 200,
) -> list[MetricValue]:
    """Normalize fixed query results; missing data remains absent, not fabricated zeroes."""

    if not 1 <= max_rows <= 200:
        raise ValueError("Collector row limit must be between 1 and 200")
    values: list[MetricValue] = []
    if group is MetricGroup.SESSIONS:
        counts: dict[str, Decimal] = {
            "active": Decimal(0),
            "inactive": Decimal(0),
            "other": Decimal(0),
        }
        for row in rows[:max_rows]:
            state = safe_text(row["state"], 16)
            number = _decimal(row["value"])
            if state not in counts or number is None or number < 0:
                continue
            counts[state] += number
        values.extend(
            MetricValue(
                f"sessions.{state}", count, count, "gauge", "sessions", "sessions", "V$SESSION"
            )
            for state, count in counts.items()
        )
        total = sum(counts.values(), start=Decimal(0))
        values.insert(
            0,
            MetricValue(
                "sessions.total", total, total, "gauge", "sessions", "sessions", "V$SESSION"
            ),
        )
    elif group is MetricGroup.WORKLOAD:
        definitions = {item.key: item for item in DEFINITIONS_BY_GROUP[MetricGroup.WORKLOAD]}
        for row in rows[:max_rows]:
            name = safe_text(row["name"], 64)
            value = _decimal(row["value"])
            name_key = name.casefold() if name else ""
            key = _COUNTER_NAMES.get(name_key) or _OSSTAT_NAMES.get(name_key)
            if key is not None:
                if value is None or value < 0:
                    continue
                definition = definitions[key]
                values.append(
                    MetricValue(
                        key,
                        None,
                        value,
                        "counter",
                        definition.unit,
                        definition.raw_unit,
                        definition.source,
                    )
                )
                continue
    elif group is MetricGroup.WAITS:
        for row in rows[:max_rows]:
            dimension = safe_text(row["wait_class"], 128)
            if dimension is None or dimension.casefold() == "idle":
                continue
            for column, key in (
                ("time_waited", "waits.time_waited"),
                ("total_waits", "waits.total_waits"),
            ):
                value = _decimal(row[column])
                if value is None or value < 0:
                    continue
                definition = next(item for item in METRIC_CATALOG if item.key == key)
                values.append(
                    MetricValue(
                        key,
                        None,
                        value,
                        "counter",
                        definition.unit,
                        definition.raw_unit,
                        definition.source,
                        dimension,
                    )
                )
    elif group is MetricGroup.MEMORY:
        definitions = {item.key: item for item in DEFINITIONS_BY_GROUP[MetricGroup.MEMORY]}
        for row in rows[:max_rows]:
            name = safe_text(row["name"], 64)
            mapping = _MEMORY_NAMES.get(name.casefold() if name else "")
            value = _decimal(row["value"])
            if mapping is None or value is None or value < 0:
                continue
            key, source = mapping
            definition = definitions[key]
            values.append(
                MetricValue(
                    key, value, value, "gauge", definition.unit, definition.raw_unit, source
                )
            )
    elif group is MetricGroup.STORAGE:
        for row in rows[:max_rows]:
            dimension = safe_text(row["tablespace_name"], 128)
            used = _decimal(row["used_bytes"])
            capacity = _decimal(row["capacity_bytes"])
            if dimension is None:
                continue
            for key, value in (
                ("storage.tablespace_used_bytes", used),
                ("storage.tablespace_capacity_bytes", capacity),
            ):
                if value is None or value < 0:
                    continue
                definition = next(item for item in METRIC_CATALOG if item.key == key)
                values.append(
                    MetricValue(
                        key,
                        value,
                        value,
                        "gauge",
                        definition.unit,
                        definition.raw_unit,
                        definition.source,
                        dimension,
                    )
                )
    elif group is MetricGroup.TOP_SQL:
        for row in rows[:max_rows]:
            sql_id = safe_text(row["sql_id"], 13)
            if sql_id is None or not re.fullmatch(r"[A-Za-z0-9_$]{1,13}", sql_id):
                continue
            for column, key in (
                ("elapsed_time", "top_sql.elapsed_time_us"),
                ("cpu_time", "top_sql.cpu_time_us"),
                ("buffer_gets", "top_sql.buffer_gets"),
                ("executions", "top_sql.executions"),
            ):
                value = _decimal(row[column])
                if value is None or value < 0:
                    continue
                definition = next(item for item in METRIC_CATALOG if item.key == key)
                values.append(
                    MetricValue(
                        key,
                        None,
                        value,
                        "counter",
                        definition.unit,
                        definition.raw_unit,
                        definition.source,
                        sql_id,
                    )
                )
    return values
