# OraPulse Oracle Metrics Query Reference

> **Status:** investigation and documentation only. This document was produced by reading the
> OraPulse source tree (branch `main`, commit `392e9b2`) and the Oracle Database 19c
> documentation. No application code was modified, no migration was applied, and no monitored
> Oracle target was contacted while writing it. Items that could not be confirmed from source or
> from Oracle documentation are marked explicitly.

---

## 1. Introduction

### 1.1 Purpose

OraPulse is a read-only Oracle fleet monitoring application. Everything it knows about a monitored
database is produced by a small, fixed set of SQL statements that the standalone collector process
executes against each registered target and persists into the central OraPulse schema. Those
statements are the boundary between OraPulse and the database being monitored: they decide which
diagnostic questions OraPulse can answer, how much load it adds to the target, and which Oracle
privileges and view availability it depends on.

This document is the authoritative reference for those statements. It answers, for every SQL
statement that reaches a monitored target:

- where it is defined and where it is executed;
- what it is called with, how often, and under which bounds;
- what each selected column means in Oracle 19c, in which unit, and whether the value is an
  instantaneous snapshot, a cumulative counter, or a rate;
- how OraPulse transforms the result, stores it, and exposes it through its API and frontend;
- how the numbers may legitimately be interpreted — and how they can mislead;
- what is *not* collected, and which monitoring questions therefore cannot be answered today.

Audience: engineers who are comfortable with SQL and general database monitoring but do not have
every Oracle performance view memorised.

### 1.2 Scope

In scope:

- every SQL statement executed by the collector or by the target-side connection manager against a
  **monitored Oracle database** (`backend/src/orapulse/oracle/*.py`);
- the queries OraPulse's own persistence layer runs against the **central OraPulse schema**, only to
  the extent needed to explain what is stored and how it is read back (they are not target queries);
- the scheduler cadence, row bounds, normalization rules, derived rates, storage tables, and the
  API/frontend features that consume the results.

Out of scope:

- Oracle features OraPulse does not use (AWR, ASH, `DBA_HIST_*`, SQL Monitor, Tuning/Diagnostics
  Pack). No statement in the repository references them; this was verified by searching the whole
  backend source tree for `V$`, `GV$`, `V_$`, `DBA_`, `ALL_`, `DBA_HIST`, `AWR`, and `ASH`
  identifiers.
- Application SQL executed *by* the monitored database's own workloads. OraPulse observes it but
  never reads or replays it.
- Anything OraPulse's frontend can derive in the browser from the persisted series (chart
  interpolation, gap markers) except where it affects interpretation.

### 1.3 Supported versions and stated assumptions

| Assumption | Detail |
|---|---|
| Target version | Oracle Database 19c is the stated target (`docs/README.md`, live run of 2026-11-03). The SQL requires Oracle 12c or later because it uses `FETCH FIRST n ROWS ONLY`. |
| Topology | Single-instance, non-RAC. OraPulse has no `GV$` queries, no `INST_ID` column selection, and no cross-instance aggregation. |
| Container model | CDB/PDB behaviour is **not** addressed by any query: no statement filters or projects `CON_ID`, and the identity query does not report `CDB$ROOT`/PDB containment. Behaviour when the target service resolves to a PDB is listed as unverified in section 7.3. |
| Privilege model | The target account is granted read access to the specific `V_$` and `DBA_` objects listed in `docs/oracle-privileges.md`. OraPulse never issues DDL, DML, grants, or `ALTER SESSION` against a target. |
| Drivers | SQLAlchemy 2.x over python-oracledb; connection creation is bounded (5 s TCP connect timeout, 10 s per-call timeout, `stmtcachesize=0`, `NullPool`). |
| History | Oracle-side history (AWR/ASH) is never read. All historical analysis in OraPulse is computed from OraPulse's own persisted samples, which begin the moment collection begins and are retained per `ORAPULSE_METRICS_RETENTION_DAYS` (default 90). |
| Time | Samples are stamped UTC-naive and stored in plain Oracle `TIMESTAMP` columns. |

---

## 2. Metrics Collection Architecture

### 2.1 Processes

OraPulse runs two independent entrypoints:

| Process | Entrypoint | Talks to monitored targets? |
|---|---|---|
| API | `orapulse-api` (FastAPI, synchronous SQLAlchemy) | No. It serves persisted state only. |
| Collector | `orapulse-collector` (standalone worker) | Yes — this is the only process that opens target connections. |

The API never starts a collector per web worker, and target credentials are only decrypted inside
the collector/connection-manager path. Target passwords are Fernet-encrypted at rest and never
returned by the API.

### 2.2 Connection establishment and read-only enforcement

1. `TargetConnection` (`oracle/connections.py`) carries host, port, service name, username, the
   encrypted password, and an `AuthenticationMode` (`password`, or `sysdba` which is restricted to
   the explicit `SYS` user and to `environment=development`).
2. `TargetConnectionManager._create_engine` builds a SQLAlchemy engine with `NullPool`,
   `pool_pre_ping=True`, `hide_parameters=True`, a 5 s TCP connect timeout, and a 10 s
   `call_timeout` set on the raw python-oracledb connection. `stmtcachesize=0` disables statement
   caching because each statement is executed at most a few times per minute.
3. On every SQLAlchemy `begin` event the manager executes `SET TRANSACTION READ ONLY` on a raw
   DBAPI cursor (AUX-001). Any attempt to write in that transaction fails with `ORA-01456`.
4. Capacity is bounded three ways: at most 64 registered target engines, 1 concurrent collection per
   target (`_MAX_PER_TARGET`), and 16 concurrent target connections per process (`_MAX_GLOBAL`).
   Acquiring a slot is bounded by the 5 s connect timeout; failure raises `TimeoutError` rather than
   queueing indefinitely.
5. A target whose configuration changes gets a new engine; the old engine is disposed only after its
   active lease count reaches zero.

### 2.3 Scheduling

The collector holds a single central lease (`op_collector_lease`, name `main`) so only one collector
process is active against the fleet at a time. It renews the lease every lease/3 seconds and polls
for due work every `ORAPULSE_COLLECTOR_POLL_INTERVAL_SECONDS` (default 1 s).

- Enabled targets are discovered in ID order, capped at 64 per cycle.
- `op_collection_schedules` holds `next_attempt_at` per `(target, group)`. A group is due when
  `next_attempt_at <= now`.
- At most one group per target is dispatched per poll (`_dispatch_due`), choosing the first eligible
  group in `MetricGroup` declaration order — `identity`, `sessions`, `workload`, `waits`, `memory`,
  `storage`, `top_sql` — so identity work is favoured.
- Dispatch adds a jitter of `uniform(0, ORAPULSE_COLLECTOR_JITTER_SECONDS)` (default 3 s) to spread
  fleet load.
- Failures push `next_attempt_at` out by
  `min(backoff_max, backoff_base * 2 ** min(failures - 1, 12))` — default 15 s doubling to 900 s.
- `ThreadPoolExecutor(max_workers=ORAPULSE_COLLECTOR_CONCURRENCY)` (default 12, max 16) executes
  groups; `_active_targets` prevents the same target from running twice concurrently even when
  several of its groups are due.
- Alerts are evaluated inside the lease-holding collector every
  `ORAPULSE_COLLECTOR_ALERT_INTERVAL_SECONDS` (default 30 s), using only persisted state.

Default cadence, from `core/config.py`:

| Group | Setting | Default | Allowed range |
|---|---|---|---|
| identity | `collector_identity_interval_seconds` | 30 s | 5–3600 |
| sessions | `collector_sessions_interval_seconds` | 15 s | 5–3600 |
| workload | `collector_workload_interval_seconds` | 20 s | 5–3600 |
| waits | `collector_waits_interval_seconds` | 45 s | 5–3600 |
| memory | `collector_memory_interval_seconds` | 60 s | 5–3600 |
| storage | `collector_storage_interval_seconds` | 300 s | 10–86400 |
| top_sql | `collector_top_sql_interval_seconds` | 60 s | 10–3600 |

Other collection bounds: `collector_max_rows` = 100 (1–200), `collector_sql_max_rows` = 50
(1–100), `collector_sql_text_enabled` = `false`, `collector_sql_text_max_chars` = 1000 (50–1000).

At the default cadence one target receives 752 group runs per hour and about 2,056 individual SQL
statements per hour (each non-identity group run is preceded by the identity statement), i.e.
roughly 0.6 statements per second per target. Section 7.5 discusses the resulting overhead.

### 2.4 Query execution and result bounds

All SQL is a compile-time constant in `GROUP_QUERY_PARTS`. There is no user-supplied SQL, no
`EXECUTE IMMEDIATE`, and no identifier interpolation.

`oracle/collector.py` executes, for one group:

1. The identity statement (METRIC-001) — always, for every group, so the sample can be tied to a
   database/instance/startup generation.
2. Each part of the group, in declaration order, each inside its own `try` so one unavailable view
   does not fail the group.
3. For a bounded part, parameters are `{"row_limit": limit}` where `limit` is
   `collector_sql_max_rows` for the `top_sql` group and `collector_max_rows` for all other groups.
   The part is bounded either by a `:row_limit` bind in a `FETCH FIRST` clause or by a fixed
   constant (the waits query uses `FETCH FIRST 20 ROWS ONLY`).
4. Rows are read with `fetchmany(limit + 1)`. If more than `limit` rows come back, the part is
   recorded as `invalid_result` and its rows are discarded. Note that for a *bounded* statement the
   bound passed to `fetchmany` is the same value bound into `FETCH FIRST`, so Oracle cannot return
   the extra row and the guard can never fire: bounded results are truncated silently by the bind.
   The guard is effective only for unbounded parts, whose result sets are small by construction
   (at most a handful of rows). See section 8.5.
5. Each part result is classified into a `CapabilityStatus` and, on failure, a safe
   `CollectionErrorCategory` (never the raw Oracle error text).
6. Rows are retained for the `diagnostics`, `tablespaces`, `temporary`, and `top_sql` parts so they
   can be persisted as detail snapshots; metric values are produced for the rest.
7. `success` is true when at least one non-identity part was available; `partial` is true when any
   part (including identity) was unavailable. A run can therefore be `partial` while still yielding
   usable samples.

### 2.5 Normalization and derived values

Normalization happens in `oracle/metrics.py`:

| Group | Normalization |
|---|---|
| identity | Bounded text fields + a SHA-256 fingerprint over `dbid\|database_name\|instance_name\|instance_number\|startup_time`. |
| sessions (`summary`) | Zero-initialise `active`/`inactive`/`other`, add returned counts, emit `sessions.total` first as the sum. |
| sessions (`diagnostics`) | Not normalized; rows are persisted as a snapshot. |
| sessions (`resource_limits`) | `resource_name` casefolded to `sessions`/`processes`; `current_utilization` stored as `sessions.utilization`; `limit_value` stored as `sessions.limit` when numeric and > 0 (`UNLIMITED` and non-numeric values are dropped). |
| workload (`counters`) | Fixed name→key map (`session logical reads`, `physical reads`, `redo size`, `user commits`, `user rollbacks`); values stored as raw counter values with the derived unit attached. |
| workload (`host_cpu`) | Normalized with the workload rules; `BUSY_TIME`/`IDLE_TIME` map to `host.cpu_busy_time_cs`/`host.cpu_idle_time_cs`. |
| waits | One dimension per `wait_class`; `Idle` is discarded; `SUM(time_waited)` and `SUM(total_waits)` become counters. |
| memory | Literal `sga_bytes` plus the two `V$PGASTAT` names map to `memory.sga_bytes`, `memory.pga_allocated_bytes`, `memory.pga_inuse_bytes`; all gauges in bytes. |
| storage (`tablespaces`) | One dimension per tablespace; used/capacity in bytes. |
| storage (`temporary`) | One dimension per tablespace; `storage.temp_used_bytes` in bytes; the collector builds these values directly (not via `normalize_rows`). |
| top_sql | `sql_id` must match `[A-Za-z0-9_$]{1,13}`; four counters per SQL ID, dimensioned by `SQL_ID`. |

Counters are persisted with `value = NULL` and `raw_value` set; the per-second rate is produced
later, after the run is committed:

- `derive_counter_rate` (`oracle/deltas.py`) compares the current raw value with the previous one
  for the same `(key, dimension)` and returns one of: `baseline` (no previous sample),
  `unavailable` (missing/negative/non-finite), `instance_unavailable` (no fingerprint),
  `instance_changed` (fingerprint differs), `counter_reset` (current < previous → the instance or
  the statement was re-created), `invalid_interval` (elapsed ≤ 0, previous baseline retained), or
  `valid`.
- Only `valid` yields a rate: **Rate = (Current − Previous) / ElapsedSeconds**.
- `host.cpu_percent` is computed only when *both* `host.cpu_busy_time_cs` and
  `host.cpu_idle_time_cs` rates are `valid` and their sum is > 0:
  **CPU% = busy_rate / (busy_rate + idle_rate) × 100**. The result is stored as a `gauge` with
  `quality = "valid"` and `raw_value = NULL`.
- A baseline is only accepted when the previous run is the immediately preceding run of the same
  group for the same target and carries exactly one instance fingerprint; a gap in the run history
  resets the series to `baseline` for one interval.

### 2.6 Persistence

All state lives in the central OraPulse schema (`models/collection.py`):

| Table | Contents |
|---|---|
| `op_collector_lease` | Single collector lease. |
| `op_collection_runs` | One row per (target, group, attempt): status `success`/`partial`/`failed`, timings, instance fingerprint, safe error category. |
| `op_collection_schedules` | `next_attempt_at` and failure count per (target, group). |
| `op_metric_samples` | Scalar metrics: `key`, `dimension`, `value` `Numeric(38,6)`, `raw_value` `Numeric(38,0)`, `unit`, `raw_unit`, `source`, `quality`, `instance_fingerprint`, `sampled_at`. Only keys present in `METRIC_CATALOG` are written. |
| `op_session_samples` | Up to 200 session rows per run (SID ≥ 0, wait seconds clamped ≥ 0). |
| `op_tablespace_samples` | Up to 200 tablespace rows per run; temporary usage is attached by tablespace name. |
| `op_top_sql_samples` | Up to 100 top-SQL rows per run, including plan hash and optional SQL text. |
| `op_target_capabilities` | Latest per-part capability status for each target. |
| `op_database_identities` | Latest identity snapshot, including the fingerprint. |
| `op_target_alert_rules`, alert/alert-event tables | Step 07 alert state (not target queries). |

A group run persists runs, capabilities, identity, samples and the next schedule in a single
transaction. If any step fails the transaction is rolled back and a failed run is recorded instead —
so a persistence bug discards the samples of a collection that Oracle answered successfully.

### 2.7 API and frontend consumption

- **Metric history** — `GET /api/v1/targets/{id}/metrics/history`: 30-day maximum window, at most 24
  keys per request, pages of ≤ 2,000 rows, cursor pagination on `(sampled_at, id)`, optional
  min/max bucket downsampling only when the whole result fits one page (otherwise `422`). Series are
  grouped by `(unit, dimension, kind)`; missing samples are gaps, never zeroes.
- **Overview** — `GET /api/v1/overview` (Admin): per-group freshness threshold
  `2 × interval + ceil(jitter) + 5 s`; metric tiles use `host.cpu_percent`, `sessions.active`,
  `workload.logical_reads`, `memory.sga_bytes`.
- **Diagnostics** — Admin-only, run-pinned reads of session, tablespace, tablespace-history and
  top-SQL snapshots. Blocking pairs and the root blocker are derived *within one snapshot only*.
- **Alerts** — six fixed collector-evaluated rules (`target_unreachable`, `collection_stale`,
  `tablespace_usage`, `session_utilization`, `host_cpu`, `blocking_session`) with cooldown,
  hysteresis, resolution and admin acknowledgement. Thresholds: tablespace 80/90 %, host CPU
  75/90 %, session utilization 80/90 %, blocking ≥ 300 s.
- **Frontend** — the database dashboard charts host CPU, session states, memory, the five workload
  counters, wait time, tablespace used/capacity, temp usage and top-SQL metrics; the operational
  insights panel shows the persisted session/tablespace/top-SQL snapshots. Freshness is computed
  from the configured interval, and unavailable states are rendered as unavailable.

---

## 3. Metrics Query Inventory

Twelve SQL statements reach a monitored target to collect metrics; two more are auxiliary target
statements (read-only transaction setup and the on-demand connection test); two further statements
exist in code but are not metric queries (capability probe replay, central readiness). They are
listed together below so that the inventory is exhaustive, and their identifiers are stable for
cross-referencing with section 4.

### 3.1 Metric collection statements

| ID | Metric Category | Query / Function | Source File | Purpose | Collection Frequency |
|---|---|---|---|---|---|
| METRIC-001 | Identity | `GROUP_QUERY_PARTS[MetricGroup.IDENTITY]` part `identity` — `V$DATABASE CROSS JOIN V$INSTANCE` | `backend/src/orapulse/oracle/metrics.py` | Establish database/instance identity, version, role, open mode, startup time; produce the fingerprint that validates counter baselines | Identity group every 30 s **and** as a preamble to every run of every other group |
| METRIC-002 | Sessions — summary | `GROUP_QUERY_PARTS[MetricGroup.SESSIONS]` part `summary` | `backend/src/orapulse/oracle/metrics.py` | Count user sessions by state (`active`/`inactive`/`other`) | Sessions group every 15 s |
| METRIC-003 | Sessions — diagnostics | Part `diagnostics` (bounded) | `backend/src/orapulse/oracle/metrics.py` | Snapshot of active and blocking user sessions for the diagnostics panel | Sessions group every 15 s |
| METRIC-004 | Sessions — resource limits | Part `resource_limits` | `backend/src/orapulse/oracle/metrics.py` | Current sessions/processes utilization and configured limits | Sessions group every 15 s |
| METRIC-005 | Workload — instance counters | `GROUP_QUERY_PARTS[MetricGroup.WORKLOAD]` part `counters` | `backend/src/orapulse/oracle/metrics.py` | Cumulative logical/physical reads, redo, commits, rollbacks | Workload group every 20 s |
| METRIC-006 | Workload — host CPU | Part `host_cpu` (`V$OSSTAT`) | `backend/src/orapulse/oracle/metrics.py` | Cumulative host CPU busy/idle ticks | Workload group every 20 s |
| METRIC-007 | Waits — wait classes | `GROUP_QUERY_PARTS[MetricGroup.WAITS]` part `classes` | `backend/src/orapulse/oracle/metrics.py` | Cumulative time waited and wait counts per non-idle wait class | Waits group every 45 s |
| METRIC-008 | Memory — SGA/PGA | `GROUP_QUERY_PARTS[MetricGroup.MEMORY]` part `memory` | `backend/src/orapulse/oracle/metrics.py` | Total SGA size and PGA allocated/in-use | Memory group every 60 s |
| METRIC-009 | Storage — tablespaces | `GROUP_QUERY_PARTS[MetricGroup.STORAGE]` part `tablespaces` (bounded) | `backend/src/orapulse/oracle/metrics.py` | Used and maximum-possible size per tablespace, in bytes | Storage group every 300 s |
| METRIC-010 | Storage — temporary space | Part `temporary` (bounded) | `backend/src/orapulse/oracle/metrics.py` | Temporary segment usage per temporary tablespace | Storage group every 300 s |
| METRIC-011 | SQL — top statements | `GROUP_QUERY_PARTS[MetricGroup.TOP_SQL]` part `top_sql` (bounded) | `backend/src/orapulse/oracle/metrics.py` | Cumulative elapsed/CPU/buffer/execution counters for the top SQL by elapsed time | Top-SQL group every 60 s |
| METRIC-012 | SQL — top statements with text | `TOP_SQL_TEXT_QUERY` (bounded) | `backend/src/orapulse/oracle/metrics.py` | Same as METRIC-011 plus the first 1,000 characters of SQL text | Top-SQL group every 60 s, **only** when `ORAPULSE_COLLECTOR_SQL_TEXT_ENABLED=true` |

### 3.2 Auxiliary target statements

| ID | Metric Category | Query / Function | Source File | Purpose | Collection Frequency |
|---|---|---|---|---|---|
| AUX-001 | Connection safety | `SET TRANSACTION READ ONLY` in the SQLAlchemy `begin` event (`set_read_only_transaction`) | `backend/src/orapulse/oracle/connections.py` | Force every target transaction to be read-only | Every target transaction |
| AUX-002 | Connectivity test | `TargetConnectionManager.test_connection` — `SYS_CONTEXT('USERENV', …) FROM dual` | `backend/src/orapulse/oracle/connections.py` | On-demand credential/connectivity check with safe identity output | Only on `POST /api/v1/targets/{target_id}/test` |
| AUX-003 | Capability probe | `oracle/capabilities.py` — `probe_capabilities`, `update_capability_rows`, `health_query` | `backend/src/orapulse/oracle/capabilities.py` | Replay each fixed statement with `row_limit = 1`; `SELECT 1 FROM dual` health check | **Never in production** — no call site exists in the backend |
| AUX-004 | API readiness | `SELECT 1 FROM dual` against the **central OraPulse schema** | `backend/src/orapulse/api/health.py` | Readiness probe; not a target query | Every readiness probe |

### 3.3 Metric catalog (26 keys)

`METRIC_CATALOG` is the fixed list of scalar keys the collector may persist. Anything not in this
table is never written to `op_metric_samples`, even if a query returned it.

| Key | Group | Kind | Unit (stored) | Raw unit | Source view | Dimensions |
|---|---|---|---|---|---|---|
| `sessions.total` | sessions | gauge | sessions | sessions | `V$SESSION` | — |
| `sessions.active` | sessions | gauge | sessions | sessions | `V$SESSION` | — |
| `sessions.inactive` | sessions | gauge | sessions | sessions | `V$SESSION` | — |
| `sessions.other` | sessions | gauge | sessions | sessions | `V$SESSION` | — |
| `sessions.utilization` | sessions | gauge | sessions | sessions | `V$RESOURCE_LIMIT` | `sessions`, `processes` |
| `sessions.limit` | sessions | gauge | sessions | sessions | `V$RESOURCE_LIMIT` | `sessions`, `processes` |
| `workload.logical_reads` | workload | counter | count_per_second | count | `V$SYSSTAT` | — |
| `workload.physical_reads` | workload | counter | count_per_second | count | `V$SYSSTAT` | — |
| `workload.redo_bytes` | workload | counter | bytes_per_second | bytes | `V$SYSSTAT` | — |
| `workload.user_commits` | workload | counter | count_per_second | count | `V$SYSSTAT` | — |
| `workload.user_rollbacks` | workload | counter | count_per_second | count | `V$SYSSTAT` | — |
| `host.cpu_busy_time_cs` | workload | counter | centiseconds_per_second | centiseconds | `V$OSSTAT` | — |
| `host.cpu_idle_time_cs` | workload | counter | centiseconds_per_second | centiseconds | `V$OSSTAT` | — |
| `host.cpu_percent` | workload | gauge | percent | percent | `V$OSSTAT` | — |
| `waits.time_waited` | waits | counter | centiseconds_per_second | centiseconds | `V$SYSTEM_WAIT_CLASS` | wait class |
| `waits.total_waits` | waits | counter | count_per_second | count | `V$SYSTEM_WAIT_CLASS` | wait class |
| `memory.sga_bytes` | memory | gauge | bytes | bytes | `V$SGA` | — |
| `memory.pga_allocated_bytes` | memory | gauge | bytes | bytes | `V$PGASTAT` | — |
| `memory.pga_inuse_bytes` | memory | gauge | bytes | bytes | `V$PGASTAT` | — |
| `storage.tablespace_used_bytes` | storage | gauge | bytes | bytes | `DBA_TABLESPACE_USAGE_METRICS` | tablespace name |
| `storage.tablespace_capacity_bytes` | storage | gauge | bytes | bytes | `DBA_TABLESPACE_USAGE_METRICS` | tablespace name |
| `storage.temp_used_bytes` | storage | gauge | bytes | bytes | `V$TEMP_SPACE_HEADER` | tablespace name |
| `top_sql.elapsed_time_us` | top_sql | counter | microseconds_per_second | microseconds | `V$SQLSTATS` | SQL_ID |
| `top_sql.cpu_time_us` | top_sql | counter | microseconds_per_second | microseconds | `V$SQLSTATS` | SQL_ID |
| `top_sql.buffer_gets` | top_sql | counter | count_per_second | count | `V$SQLSTATS` | SQL_ID |
| `top_sql.executions` | top_sql | counter | count_per_second | count | `V$SQLSTATS` | SQL_ID |

Note that `sessions.utilization` and `sessions.limit` are declared with unit `sessions` even for the
`processes` dimension; the dimension name, not the unit, distinguishes them.

---

## 4. Detailed Query Documentation

Each entry follows the same structure: **(A)** identification and execution context, **(B)** the
original SQL exactly as it appears in source, **(C)** a technical explanation of the statement,
**(D)** the Oracle data sources, **(E)** the collected data with units, **(F)** how OraPulse can
use the data, **(G)** historical analysis and calculations, **(H)** limitations and caveats.

The SQL is reproduced with the source's string concatenation resolved into normal formatting.
Whitespace is therefore not byte-identical to the source, but every identifier, alias, literal,
operator, clause and bind name is.

### METRIC-001 — Database and instance identity

**A. Identification and execution context**

| Attribute | Value |
|---|---|
| File / symbol | `backend/src/orapulse/oracle/metrics.py`, `GROUP_QUERY_PARTS[MetricGroup.IDENTITY][0]`, part `identity` |
| Executed by | `OracleMetricCollector.collect` (`oracle/collector.py:94`), as a preamble for **every** group, and as the only statement of the `identity` group |
| Binding | None. Not row-bounded; exactly one row is expected (`.mappings().one()`) |
| Cadence | Identity group every 30 s by default; plus one execution inside every other group run |
| Norm | `identity_from_row` → `IdentitySnapshot` + SHA-256 fingerprint |

**B. Original SQL**

```sql
SELECT d.dbid,
       d.name AS database_name,
       d.database_role,
       d.open_mode,
       (SELECT MAX(banner)
          FROM v$version
         WHERE banner LIKE 'Oracle%') AS oracle_version,
       i.startup_time,
       i.instance_name,
       i.instance_number,
       i.host_name
  FROM v$database d
 CROSS JOIN v$instance i
```

**C. Technical explanation**

- `V$DATABASE` contributes control-file facts about the database: `DBID` (the numeric database
  identifier used for duplicate-database detection), `NAME` (`DB_NAME`), `DATABASE_ROLE`, and
  `OPEN_MODE`.
- `V$INSTANCE` contributes the *current* instance's `STARTUP_TIME`, `INSTANCE_NAME`,
  `INSTANCE_NUMBER`, and `HOST_NAME`.
- The `CROSS JOIN` has no `ON` clause on purpose. Both views are logically single-row within an
  instance, so the Cartesian product is a one-row join that avoids writing a join predicate against
  views that have no natural key in common. It is the SQL equivalent of "combine these two facts".
- The scalar subquery against `V$VERSION` is the only place where the database release is taken
  from. `banner LIKE 'Oracle%'` selects the server banner (other `V$VERSION` rows begin with `TNS`,
  `NLSRTL`, `CORE`, or `Version`), and `MAX()` guarantees exactly one value even if a platform
  returns more than one matching banner. Without `MAX()`, a second matching row would make the whole
  identity statement fail with `ORA-01427` (single-row subquery returns more than one row).
- `DBID` is left unaliased, so the client row key is `dbid` — matching `identity_from_row`.
- The `STARTUP_TIME` value is the instance start timestamp. It is the only field that changes when
  the instance restarts without the database identity changing, which is why it participates in the
  fingerprint.
- `MAX(banner)` is a deterministic string comparison over banners; it is not selecting a "highest
  version".

**D. Oracle data sources**

| View | Type | Nature | Notes |
|---|---|---|---|
| `V$DATABASE` | Dynamic performance view (`V_$DATABASE`) | Current state, from the control file | Available from any instance; contains one row describing the database as seen by this instance. Multiple rows across instances are possible in RAC (see H). |
| `V$INSTANCE` | Dynamic performance view | Current instance only | Always describes the instance the session is connected to. `STARTUP_TIME` is a `DATE`. |
| `V$VERSION` | Dynamic performance view | Current state | Component version banners. In 19c the server banner row is `Oracle Database 19c Enterprise Edition Release 19.0.0.0.0 - Production`. |

None of these is cumulative or sampled; all are instantaneous.

**E. Collected data**

| Query column | Oracle type | Stored in | Meaning / interpretation |
|---|---|---|---|
| `DBID` | `NUMBER` | `IdentitySnapshot.dbid` as text, max 32 chars | Database identifier. Stable across restarts; changes only if the database is re-created. |
| `database_name` | `VARCHAR2` | `database_name`, max 128 chars | `DB_NAME` from the control file. Not the service name; one database may expose many services. |
| `database_role` | `VARCHAR2` | `database_role`, max 32 chars | `PRIMARY`, `PHYSICAL STANDBY`, `LOGICAL STANDBY`, or `SNAPSHOT STANDBY`. Only a `PRIMARY` database accepts writes. |
| `open_mode` | `VARCHAR2` | `open_mode`, max 32 chars | `READ WRITE`, `READ ONLY`, `READ ONLY WITH APPLY`, `MOUNTED`, `MOUNTED STANDBY`, `MIGRATE`. |
| `oracle_version` | `VARCHAR2` | `oracle_version`, max 32 chars — **truncated** | Full banner is longer than 32 characters, so the stored value is e.g. `Oracle Database 19c Enterprise E`. Do not parse the patch level from it. |
| `startup_time` | `DATE` | `startup_time_reported` as text, max 32 chars | Instance start time. Stringified before hashing. |
| `instance_name` | `VARCHAR2` | `instance_name`, max 128 chars | `INSTANCE_NAME`, e.g. `ORCL`. |
| `instance_number` | `NUMBER` | `instance_number` as integer | Instance number within the database. Meaningless without RAC context; useful as a fingerprint component. |
| `host_name` | `VARCHAR2` | `host_name`, max 253 chars | Host of the instance; not proof of physical location under virtualisation. |
| `fingerprint` (derived) | — | SHA-256 hex, 64 chars | `sha256(dbid\|database_name\|instance_name\|instance_number\|startup_time)`. |

**F. How OraPulse uses the data**

- Populates the target header ("Oracle Database 19c …", role, open mode) once identity is
  persisted in `op_database_identities`.
- Distinguishes a stopped/restarted instance from a reachable one: if a run fails entirely, the
  collector records a failed run and alerts `target_unreachable` after the configured cadence;
  identity success alone proves the listener, service, credentials and `V_$` grants all work.
- Supplies the fingerprint used to decide whether two counter samples are comparable. A standby that
  is opened read-only still reports counters normally, but they describe recovery apply work, not
  user workload.
- `open_mode` is the quickest way to explain "the workload chart is flat": a mounted database
  returns no user sessions and no new workload.

**G. Historical analysis**

The identity query is not a metric series; it is metadata. Its only historical role is the
fingerprint: `derive_counter_rate` refuses to compute a rate across a fingerprint change, so a
restart appears as `instance_changed` (one interval) followed by `baseline`, never as a spurious
negative or huge rate. Startup time also lets an operator align charts with restarts.

**H. Limitations and caveats**

- **RAC (potential):** `V$INSTANCE` describes only the current instance. `V$DATABASE` may return one
  row per instance in a RAC database. If it does, the `CROSS JOIN` produces more than one row and
  `.one()` raises `MultipleResultsFound`, which the classifier reports as a generic
  `connection_failed`. OraPulse does not support RAC; this is documented as a future work item, not
  a tested behaviour.
- **Version string:** truncation at 32 characters loses the release and edition detail. Use
  `V$VERSION` directly on the target if exact patch information is required.
- **Privileges:** requires `SELECT` on `V_$DATABASE`, `V_$INSTANCE`, `V_$VERSION` (normally via
  `SELECT_CATALOG_ROLE`). A missing grant produces `ORA-00942` → `view_unavailable`, and the whole
  identity preamble is marked unavailable — every group run then looks `partial`.
- **CDB/PDB (unverified):** the query does not report whether the connected container is the root
  or a PDB, so two PDBs of one CDB appear as different "databases" with the same `DBID` and
  different names only if `V$DATABASE.NAME` differs — which it does not for PDBs of a single CDB.
  See section 7.3.
- Fingerprint stability relies on `STARTUP_TIME` rendering identically each time. With python-oracledb
  the value arrives as a Python `datetime`, so rendering is stable; a change of driver or of the
  session's date formatting would still alter the fingerprint and cost one `baseline` interval.

---

### METRIC-002 — User session counts by state

**A. Identification and execution context**

| Attribute | Value |
|---|---|
| File / symbol | `oracle/metrics.py`, `GROUP_QUERY_PARTS[MetricGroup.SESSIONS]`, part `summary` |
| Executed by | `OracleMetricCollector.collect`, sessions group |
| Binding | None; unbounded (aggregation returns at most one row per state) |
| Cadence | Every sessions run, default 15 s |
| Norm | `normalize_rows(MetricGroup.SESSIONS, …)` → `sessions.total/active/inactive/other` |

**B. Original SQL**

```sql
SELECT CASE WHEN status = 'ACTIVE'   THEN 'active'
            WHEN status = 'INACTIVE' THEN 'inactive'
            ELSE 'other'
       END AS state,
       COUNT(*) AS value
  FROM v$session
 WHERE type = 'USER'
 GROUP BY CASE WHEN status = 'ACTIVE'   THEN 'active'
               WHEN status = 'INACTIVE' THEN 'inactive'
               ELSE 'other'
          END
```

**C. Technical explanation**

- `TYPE = 'USER'` restricts the count to user sessions; background processes (`TYPE = 'BACKGROUND'`)
  are excluded. This makes the number comparable to "how many application connections are there"
  rather than "how many Oracle processes exist" (contrast METRIC-004).
- `STATUS` in `V$SESSION` is `ACTIVE` (currently executing), `INACTIVE` (waiting for the next
  request), or one of the transitional/terminal values `KILLED`, `CACHED`, `SNIPED`. The `CASE`
  buckets the first two by name and everything else into `other`, so the three buckets always sum
  to the total user-session count.
- The `CASE` expression is repeated in `GROUP BY` because grouping by the projection alias is
  avoided deliberately; repeating the expression is portable across Oracle versions and cannot be
  confused with a column named `state`.
- The result is at most three rows (one per bucket). Buckets with no sessions produce no row; the
  normalizer therefore zero-initialises all three before adding, which is the only place in the
  collector where a missing row becomes a real zero. That is correct here: no row from this
  aggregate genuinely means "zero sessions in that bucket", not "data unavailable".
- `COUNT(*)` is exact; `V$SESSION` has one row per session, including the collector's own session.

**D. Oracle data sources**

| View | Type | Nature | Notes |
|---|---|---|---|
| `V$SESSION` | Dynamic performance view | Instantaneous, one row per session in this instance | Cheap to query; reading it takes no latch that matters at these rates. |

The view is instance-local. In RAC it shows only sessions of the connected instance unless `GV$SESSION`
is used (OraPulse does not).

**E. Collected data**

| Metric key | Unit | Kind | Meaning |
|---|---|---|---|
| `sessions.active` | sessions | gauge | User sessions executing a call right now. |
| `sessions.inactive` | sessions | gauge | User sessions connected but idle. Most pooled connections sit here. |
| `sessions.other` | sessions | gauge | User sessions in `KILLED`, `CACHED`, or `SNIPED` state. |
| `sessions.total` | sessions | gauge | Sum of the three; computed by OraPulse, not by Oracle. |

All are instantaneous gauges, count of sessions (not processes), database-wide within the instance.

**F. How OraPulse uses the data**

- The dashboard charts active/inactive/other and the total. `sessions.active` is one of the four
  overview tiles.
- An unexpectedly high `sessions.inactive` with a low active count indicates connection pooling that
  is too large, or connections that are never returned — a common cause of `ORA-00018`
  (maximum number of sessions exceeded) later.
- A rising `sessions.other` indicates sessions that were killed or marked for cleanup but are not
  gone; it is a strong hint of a hung client connection, a network partition, or a session marked
  `KILLED` that cannot roll back.
- Because this is a gauge, the alert rule `session_utilization` does **not** use it; it uses
  `sessions.utilization`/`sessions.limit` (METRIC-004) because only those express a limit.

**G. Historical analysis**

Gauges are stored as observed; no rate calculation applies. Trend lines are meaningful if the
sampling interval is regular (it is, modulo jitter and backoff). Reasonable derived analyses:

- time-averaged session count: `Σ samples / number of samples`;
- peak: `max(value)` per window — useful for sizing connection pools;
- ratio `active / total` per timestamp — a cheap "is the application busy" indicator;
- count of samples where `active = 0` and `total > 0` — a disconnected application, not a stopped
  database.

**H. Limitations and caveats**

- The collector's own target session is a user session and is counted (typically `INACTIVE` between
  statements, briefly `ACTIVE` during them). Fleet-wide session counts therefore include one
  OraPulse connection per target; with `NullPool` it exists only during collection.
- No breakdown by user, program, machine, or service. "Who has 400 sessions?" cannot be answered
  from the metric; the diagnostics snapshot only lists *active or blocking* sessions, so idle
  sessions belong to no persisted detail row.
- `sessions.total` is derived. If one bucket is missing due to a returned status value outside the
  three names, it lands in `other` and the total stays consistent; if Oracle returned a duplicate
  row for the same bucket, the counts are summed — neither case can silently under-count.
- Privilege: `SELECT` on `V_$SESSION` (or `SELECT_CATALOG_ROLE`).
- The session count is instance-local; in a CDB it depends on whether the view exposes only the
  current container (see 7.3).

---

### METRIC-003 — Active and blocking sessions (diagnostic snapshot)

**A. Identification and execution context**

| Attribute | Value |
|---|---|
| File / symbol | `oracle/metrics.py`, `GROUP_QUERY_PARTS[MetricGroup.SESSIONS]`, part `diagnostics` |
| Executed by | `OracleMetricCollector.collect`, sessions group |
| Binding | `:row_limit` — `ORAPULSE_COLLECTOR_MAX_ROWS`, default 100 (1–200) |
| Cadence | Every sessions run, default 15 s |
| Norm | None. Rows are persisted as a snapshot in `op_session_samples` (persistence cap 200, so the query bound is the binding one) |

**B. Original SQL**

```sql
SELECT sid, username, status, program, machine, sql_id, event, wait_class,
       blocking_session, seconds_in_wait
  FROM v$session
 WHERE type = 'USER'
   AND (status = 'ACTIVE' OR blocking_session IS NOT NULL)
 ORDER BY CASE WHEN blocking_session IS NOT NULL THEN 0 ELSE 1 END,
          seconds_in_wait DESC
 FETCH FIRST :row_limit ROWS ONLY
```

**C. Technical explanation**

- The filter deliberately includes *any* session that is blocking another (`BLOCKING_SESSION IS NOT
  NULL`), even if it is currently `INACTIVE`. An idle session holding a lock is exactly the case an
  operator needs to see; filtering on `ACTIVE` alone would hide the blocker and show only its
  victims.
- The `ORDER BY` has two keys. The `CASE` puts sessions that block others first (0) before merely
  active sessions (1), regardless of wait time. The second key, `seconds_in_wait DESC`, surfaces the
  longest-waiting sessions first within each group — the ones most likely to be the root cause.
- `FETCH FIRST :row_limit ROWS ONLY` is a bound parameter. Oracle accepts a bind in `FETCH FIRST`
  (12c+), which lets the same statement serve any configured limit without re-parsing.
- The statement is declared `bounded=True`, so the collector requests `row_limit + 1` rows. If the
  extra row exists, the whole part is marked `invalid_result`, its rows are discarded, and no
  session snapshot is stored. There is no partial diagnostic snapshot.
- `SID` alone is selected; `SERIAL#` is not. `SID` is reused after a session ends, so a persisted
  SID identifies a session slot, not necessarily the same session over time.

**D. Oracle data sources**

| View | Type | Nature | Notes |
|---|---|---|---|
| `V$SESSION` | Dynamic performance view | Instantaneous | One row per session. `BLOCKING_SESSION` holds the SID of the blocker in the same instance when the session is waiting on a lock; `BLOCKING_INSTANCE` (not selected) identifies the instance in RAC. |

**E. Collected data**

| Column | Oracle type | Stored in | Meaning |
|---|---|---|---|
| `SID` | `NUMBER` | `op_session_samples.sid` | Session identifier (session slot). |
| `USERNAME` | `VARCHAR2(128)` | `username` | Oracle user; `NULL` for some internal sessions. |
| `STATUS` | `VARCHAR2(8)` | `status` | `ACTIVE`, `INACTIVE`, `KILLED`, `CACHED`, `SNIPED`. |
| `PROGRAM` | `VARCHAR2(48)` | `program` | Client program name as reported by the client. Truncated by Oracle; spoofable by the client. |
| `MACHINE` | `VARCHAR2(64)` | `machine` | Client host name reported by the client. Also client-supplied. |
| `SQL_ID` | `VARCHAR2(13)` | `sql_id` | Current or last SQL; `NULL` for sessions that have not executed SQL. |
| `EVENT` | `VARCHAR2(64)` | `event` | Current or last wait event. |
| `WAIT_CLASS` | `VARCHAR2(64)` | `wait_class` | Wait class of `EVENT`. |
| `BLOCKING_SESSION` | `NUMBER` | `blocking_session` | SID of the blocking session, when blocked. |
| `SECONDS_IN_WAIT` | `NUMBER` | `seconds_in_wait` (clamped ≥ 0) | Seconds spent in the current wait. |

**F. How OraPulse uses the data**

- `services/diagnostics.py` derives blocking pairs (`blocking_session` → `sid`) and a root blocker
  by walking the pairs **inside a single run's snapshot**.
- The blocker table shows who holds the lock and which sessions wait on it, giving the operator the
  one fact they need for `ORA-00060` style incidents without any target-side privilege to kill
  sessions (OraPulse never kills sessions).
- `EVENT`/`WAIT_CLASS` on active sessions is a live wait hot-spot view complementary to the
  aggregated per-class counters of METRIC-007.
- `SQL_ID` on active sessions links the symptom to the current statement, and to persisted top-SQL
  rows when the statement is also in the top list.

**G. Historical analysis**

This is snapshot data, not a series: the diagnostics API returns rows pinned to one collection run,
so later runs never rewrite earlier evidence. `SECONDS_IN_WAIT` is a gauge; it must not be summed.
Useful derived history (not currently computed by OraPulse):

- count of snapshots in which a given blocking pair appeared — a recurrence measure;
- longest observed `SECONDS_IN_WAIT` per event, as an incident severity indicator;
- distinct `SQL_ID` values among blockers — aimed at identifying the statement that takes the lock.

**H. Limitations and caveats**

- **The row bound truncates silently.** The same value is bound into `FETCH FIRST` and used as the
  client fetch bound, so exactly `collector_max_rows` rows are returned and the collector's
  `limit + 1` overflow guard cannot fire. On a database with more than 100 active or blocking user
  sessions the snapshot is a deterministic truncation (blockers first, then longest waits) with no
  indication that rows were dropped. Raise `ORAPULSE_COLLECTOR_MAX_ROWS` (maximum 200; persistence
  also caps at 200) if that matters.
- **No `SERIAL#`:** a persisted SID may later belong to a different session. Do not join session
  snapshots across runs on SID alone.
- **No `BLOCKING_INSTANCE` / `BLOCKING_SESSION_STATUS`:** a blocker on another RAC instance is
  invisible, and a value in `BLOCKING_SESSION` is used without checking the status column. If
  `BLOCKING_SESSION_STATUS` were `UNKNOWN` the SID could be stale; OraPulse will still draw an
  arrow. Single-instance targets are unaffected in practice.
- **`SECONDS_IN_WAIT` semantics:** it describes the *current* wait. For a session that is not
  waiting it is stale or meaningless, yet the row may still be included because it blocks someone.
  Oracle 19c also marks this column as deprecated in favour of `TIME_SINCE_LAST_WAIT_MICRO`; OraPulse
  keeps using it because it is still populated (documented, not verified on a live 19c target in
  this session).
- **Root blocker derivation is snapshot-scoped.** A blocker that itself appears as a victim of a
  third session that fell outside the row bound yields an incomplete chain. No claim of a global
  root is made beyond the snapshot.
- **Client-supplied fields:** `PROGRAM`/`MACHINE` are self-reported and can be absent or misleading.
- Privilege: `SELECT` on `V_$SESSION`. Without it the part is `view_unavailable` and the panel
  must render "unavailable", not "no active sessions".

---

### METRIC-004 — Session and process resource limits

**A. Identification and execution context**

| Attribute | Value |
|---|---|
| File / symbol | `oracle/metrics.py`, `GROUP_QUERY_PARTS[MetricGroup.SESSIONS]`, part `resource_limits` |
| Executed by | `OracleMetricCollector.collect`; normalized by `normalize_resource_limits` (`max_rows = row_limit`) |
| Binding | None. Two rows are expected (at most two names match) |
| Cadence | Every sessions run, default 15 s |

**B. Original SQL**

```sql
SELECT resource_name, current_utilization, limit_value
  FROM v$resource_limit
 WHERE resource_name IN ('sessions', 'processes')
```

**C. Technical explanation**

- `V$RESOURCE_LIMIT` has one row per resource the instance tracks. The filter keeps exactly two
  resources: `sessions` (the maximum-number-of-sessions limit) and `processes` (the
  maximum-number-of-processes limit). Both names are lowercase in the view, so the literal
  comparison works exactly; there is no `UPPER()` conversion, and a name mismatch would silently
  return fewer rows.
- `CURRENT_UTILIZATION` is a `NUMBER`; it counts current allocation of the resource, including
  background sessions/processes.
- `LIMIT_VALUE` is character data and can hold the literal `UNLIMITED` as well as a number. The
  normalizer converts it with `Decimal`, keeps it only when it is a positive number, and drops
  unmaterialisable values. This is why `sessions.limit` may be absent while
  `sessions.utilization` is present.
- `MAX_UTILIZATION` (peak since startup) is deliberately not selected: OraPulse computes its own
  peaks from persisted samples instead of relying on a per-startup high-water mark.
- No `CON_ID` filter is applied. In a non-CDB the view is instance-wide; in a CDB the contents
  depend on the container the session is in (see 7.3).

**D. Oracle data sources**

| View | Type | Nature | Notes |
|---|---|---|---|
| `V$RESOURCE_LIMIT` | Dynamic performance view | Instantaneous utilization + configured limit | Values are derived from initialization parameters and OS limits at startup; `CURRENT_UTILIZATION` is live. |

**E. Collected data**

| Metric key | Dimension | Unit | Meaning |
|---|---|---|---|
| `sessions.utilization` | `sessions` | sessions | Current session slots in use, including background sessions. |
| `sessions.utilization` | `processes` | sessions | Current OS processes in use. |
| `sessions.limit` | `sessions` | sessions | Configured maximum sessions; absent if `UNLIMITED`. |
| `sessions.limit` | `processes` | sessions | Configured maximum processes; absent if `UNLIMITED`. |

All four are gauges. The unit is declared `sessions` even for the `processes` dimension; the
dimension is the discriminator.

**F. How OraPulse uses the data**

- The `session_utilization` alert compares `sessions.utilization / sessions.limit × 100` against
  80 % (warning) and 90 % (critical), with hysteresis and cooldown. It requires a fresh run of the
  sessions group and a numeric limit > 0.
- Capacity planning: which limit binds first is not always obvious. When `processes` approaches its
  limit, new connections fail with `ORA-00020` even if `sessions` has headroom, because every user
  session consumes a server process.
- Comparing utilization to `sessions.total` (METRIC-002) separates "user sessions" from
  "everything that consumes a slot" — the difference is the background/recursive overhead plus
  OraPulse's own session.

**G. Historical analysis**

Gauges; no rate calculation. Sound derived values:

- **Utilization %** = `utilization / limit × 100`, only when `limit > 0`.
- **Peak utilization** per window = `max(utilization)`, compared with the fixed limit rather than
  with `MAX_UTILIZATION` (which resets on restart).
- **Time to exhaustion**: with an observed growth rate `(u₂ − u₁)/(t₂ − t₁)` and `limit > 0`,
  `(limit − u) / growth` gives an hours-to-limit estimate; it is only meaningful while growth is
  monotonic and the workload is unchanged.

**H. Limitations and caveats**

- `CURRENT_UTILIZATION` for `sessions` counts **all** sessions, including background sessions, while
  `sessions.total` (METRIC-002) counts only `TYPE = 'USER'`. The two numbers are intentionally not
  equal; never display them as the same measure.
- Limits change only on restart or `ALTER SYSTEM`; a change appears as a step in `sessions.limit`, not
  as an anomaly in utilization.
- Resource limits enforced through profiles (per-user connection limits, idle time, CPU) are not
  visible here at all.
- `LIMIT_VALUE = 'UNLIMITED'` leaves a utilization series without a denominator; the alert rule then
  cannot fire, which is correct rather than a false zero.
- In a PDB, limits inherited from the root and PDB-level limits can differ; OraPulse does not
  collect the container identity, so an interpreted "limit" may not be the effective one.
- Privilege: `SELECT` on `V_$RESOURCE_LIMIT`.

---

### METRIC-005 — Instance workload counters

**A. Identification and execution context**

| Attribute | Value |
|---|---|
| File / symbol | `oracle/metrics.py`, `GROUP_QUERY_PARTS[MetricGroup.WORKLOAD]`, part `counters` |
| Executed by | `OracleMetricCollector.collect`, workload group |
| Binding | None; five rows expected |
| Cadence | Workload group, default 20 s |

**B. Original SQL**

```sql
SELECT name, value
  FROM v$sysstat
 WHERE name IN ('session logical reads', 'physical reads', 'redo size',
                'user commits', 'user rollbacks')
```

**C. Technical explanation**

- `V$SYSSTAT` exposes instance-wide cumulative statistics as `(NAME, VALUE)` pairs. Oracle's own
  spelling of these five names is lowercase, so the `IN` list matches without any case conversion.
- The five statistics are chosen to cover the four workload dimensions an operator needs at a
  glance: buffer demand (`session logical reads`), physical I/O (`physical reads`), write volume
  (`redo size`), and transaction completion/failure (`user commits`, `user rollbacks`).
- No `CLASS` filter is used; the names are unique in the view, so each returns exactly one row.
- `VALUE` is a cumulative `NUMBER` that increases monotonically from instance startup — except for
  the special case in which a statistic is reset by the instance re-creation, which the delta logic
  detects as `counter_reset`.
- The statement returns no dimension; each statistic is a single instance-wide series.

**D. Oracle data sources**

| View | Type | Nature | Notes |
|---|---|---|---|
| `V$SYSSTAT` | Dynamic performance view | Cumulative counters since instance startup | Instance-local (not database-wide in RAC). `V$SESSTAT`/`V$SYSSTAT` share the same underlying statistics; the `V$SYSSTAT` variant is system-wide. |

Definitions of the five statistics (Oracle Database Reference, "Statistics Descriptions"):

- **session logical reads** — logical reads performed by sessions, i.e. buffer-cache gets plus
  consistent gets (including reads of undo for read consistency). It is the standard proxy for
  buffer-cache demand, not for disk I/O.
- **physical reads** — blocks read from disk into the buffer cache, including direct reads. Does not
  include physical writes.
- **redo size** — total bytes of redo generated by the instance.
- **user commits** — user-issued commits (not commits by the recursive/SM** processes).
- **user rollbacks** — user-issued rollbacks.

**E. Collected data**

| Metric key | Raw unit | Stored unit | Meaning |
|---|---|---|---|
| `workload.logical_reads` | count | count_per_second | Buffer-cache reads per second after derivation. |
| `workload.physical_reads` | count | count_per_second | Disk reads per second. |
| `workload.redo_bytes` | bytes | bytes_per_second | Redo generation rate. |
| `workload.user_commits` | count | count_per_second | Commit rate. |
| `workload.user_rollbacks` | count | count_per_second | Rollback rate. |

Raw samples are gauges of a *counter*: `value = NULL`, `raw_value` = the cumulative number, `kind =
counter`. The per-second rate is filled in when the same run is completed and the predecessor is
known.

**F. How OraPulse uses the data**

- The workload chart answers "what is this database doing right now": reads from cache vs from disk,
  redo volume, and transaction throughput.
- **Buffer-cache effectiveness** ≈ `1 − physical_reads_rate / logical_reads_rate`, valid only when
  the denominator is comfortably large. A low ratio suggests a working set larger than the buffer
  cache, or direct-path scans dominating.
- **Rollback ratio** = `rollbacks / (commits + rollbacks)`. A sustained rise indicates application
  errors or a batch job that aborts repeatedly.
- **Redo rate** is the primary input for a redo-log capacity discussion and for correlating
  recovery/standby apply lag.
- `workload.logical_reads` is one of the overview's four metric tiles.

**G. Historical analysis**

- **Rate** = `(current_raw − previous_raw) / elapsed_seconds`, computed only when the two samples
  belong to consecutive runs of the same group with the same instance fingerprint and
  `current_raw ≥ previous_raw`.
- **Quality states** drive interpretation: `baseline` (first sample after start or after a gap),
  `counter_reset` (restart), `instance_changed`, `invalid_interval` (non-positive elapsed),
  `unavailable` (missing/negative/non-finite). A rate is only `valid` in the remaining case.
- For a restart, expect one interval of `counter_reset` and a new `baseline`; never plot across it.
- Longer-horizon metrics: hourly `sum(rate × interval)` approximates total reads in the hour; daily
  peak rates are a capacity metric; week-over-week comparison of the same hour isolates growth from
  periodic batch load.

**H. Limitations and caveats**

- The counters are **instance**-wide and **cumulative since startup**; dividing a cumulative value
  by uptime gives a lifetime average that is useless for detecting a current problem. Always use
  the derived rate.
- Nothing distinguishes foreground from background reads, nor user from recursive work.
- Physical reads alone do not measure I/O latency or throughput; a high read rate may be harmless
  if the cache is being warmed.
- A misspelled statistic name disappears silently: the row would simply not be returned, the
  normalizer would produce nothing for it, and only that key would be missing. The names above are
  documented Oracle statistics, but a version-specific rename is not detected by any assertion.
- Re-creating the instance (restart) resets all five counters. The delta logic handles this, but a
  histogram or cumulative plot over a restart window must be segmented.
- Privilege: `SELECT` on `V_$SYSSTAT`.

---

### METRIC-006 — Host CPU time

**A. Identification and execution context**

| Attribute | Value |
|---|---|
| File / symbol | `oracle/metrics.py`, `GROUP_QUERY_PARTS[MetricGroup.WORKLOAD]`, part `host_cpu` |
| Executed by | `OracleMetricCollector.collect`; normalized through the workload rule set (`normalize_rows(MetricGroup.WORKLOAD, …)`) |
| Binding | None; two rows expected |
| Cadence | Workload group, default 20 s |
| Derived value | `host.cpu_percent`, computed in `worker/service.py` after persistence of raw rates |

**B. Original SQL**

```sql
SELECT stat_name AS name, value
  FROM v$osstat
 WHERE stat_name IN ('BUSY_TIME', 'IDLE_TIME')
```

**C. Technical explanation**

- `V$OSSTAT` reports operating-system statistics as `(STAT_NAME, VALUE)` pairs. Re-aliasing
  `STAT_NAME` to `name` lets the shared workload normalizer look up a single `name` column for both
  this query and `V$SYSSTAT`; the mapping dictionaries are case-folded on the client side, so
  `BUSY_TIME` and `busy_time` both work.
- `BUSY_TIME` and `IDLE_TIME` are cumulative CPU ticks in **centiseconds**, summed over all
  processors on the host. They are not per-second values and not per-processor values.
- The two rows together describe the whole host: `BUSY_TIME + IDLE_TIME` is the total CPU time
  accounted for across all CPUs. The ratio of their *rates* is host CPU utilization.
- Since the values are cumulative from instance startup, the expression stored at collection time is
  again a counter (`value = NULL`, `raw_value` set).
- Only these two rows are selected; `NUM_CPUS`, `NUM_CPU_CORES`, `LOAD`, `PHYSICAL_MEMORY_BYTES`, and
  per-CPU rows are available in the view but not collected.

**D. Oracle data sources**

| View | Type | Nature | Notes |
|---|---|---|---|
| `V$OSSTAT` | Dynamic performance view | Cumulative OS counters, sampled by Oracle from the OS | Platform-dependent: which `STAT_NAME` rows exist varies by operating system and Oracle release. This is the only view in OraPulse whose *availability of rows* (not just of the view) varies by platform. |

**E. Collected data**

| Metric key | Raw unit | Stored unit | Meaning |
|---|---|---|---|
| `host.cpu_busy_time_cs` | centiseconds | centiseconds_per_second | Host CPU busy time rate, summed over all processors. |
| `host.cpu_idle_time_cs` | centiseconds | centiseconds_per_second | Host CPU idle time rate, summed over all processors. |
| `host.cpu_percent` | percent | percent | Derived host CPU utilization; gauge, quality `valid`, `raw_value = NULL`. |

**F. How OraPulse uses the data**

- The dashboard's headline "CPU" figure is `host.cpu_percent`: **busy_rate / (busy_rate + idle_rate)
  × 100**, computed only when both rates are `valid` and their sum is positive.
- The `host_cpu` alert rule warns at 75 % and is critical at 90 % (configurable, per-target), with
  hysteresis and cooldown.
- Comparing `host.cpu_percent` with the database workload counters answers the first triage
  question of any performance incident: is the host saturated, and if so, is it the database doing
  the work? A high host CPU with flat logical reads points outside the database; a high logical-read
  rate with moderate host CPU points at buffer-cache pressure or inefficient SQL.
- Because the values are host-wide, they are also the right basis for "is there CPU headroom for
  another instance on this host" — a database-only CPU figure would not answer that.

**G. Historical analysis**

- Rates: `Δcentiseconds / Δseconds`, giving centiseconds of CPU per second. Across N processors the
  theoretical maximum of `busy_rate + idle_rate` is `100 × N`; the percent formula cancels N.
- For one second of wall time on a 16-CPU host, `busy_rate ≈ 1600` means fully saturated.
- Percent is a ratio of two derived rates, so it inherits both quality flags: if either rate is not
  `valid` (baseline, reset, gap), `host.cpu_percent` is not produced at all — a missing point, not
  zero.
- Time-averaged and peak utilisation per window are the standard capacity-planning inputs. Because
  the raw ticks are cumulative and host-wide, adding samples from different targets on the same
  host would double-count; OraPulse has no host-level aggregation and does not attempt one.

**H. Limitations and caveats**

- **Platform dependence.** On platforms where Oracle does not publish `BUSY_TIME`/`IDLE_TIME`, the
  view exists but the rows do not: the part is `available` with zero rows, so *no* CPU metrics are
  produced and `host.cpu_percent` is absent (the alert rule then cannot fire). This differs from a
  privilege error and will not show up as `view_unavailable`.
- **Host-wide, not instance-wide.** In a consolidation scenario the percentage includes every
  process on the host. There is no per-instance CPU metric in OraPulse and `V$SYSSTAT`'s CPU-used
  statistics are not collected.
- **No CPU count.** `NUM_CPUS`/`NUM_CPU_CORES` are not collected, so utilization cannot be expressed
  per core, and a change in host CPU count (VM resize) appears as an unexplained shift in the raw
  rates with an unchanged percentage.
- **Cumulative counters.** Ticks accumulate from instance startup; after a long uptime, one more
  second changes the raw value by a tiny relative amount. The derived rate is unaffected, but a
  cumulative chart is unreadable.
- **Virtualisation.** CPU steal and hypervisor throttling are not represented; a guest can show
  "busy" for time it did not actually get.
- **Young instances.** Immediately after startup the centisecond resolution can make a single
  interval noisy; the percent is only computed when both rates are valid, but early values deserve
  less trust.
- Privilege: `SELECT` on `V_$OSSTAT`.

---

### METRIC-007 — Wait time by wait class

**A. Identification and execution context**

| Attribute | Value |
|---|---|
| File / symbol | `oracle/metrics.py`, `GROUP_QUERY_PARTS[MetricGroup.WAITS]`, part `classes` |
| Executed by | `OracleMetricCollector.collect`, waits group |
| Binding | None. Internally bounded by the constant `FETCH FIRST 20 ROWS ONLY`; `bounded=False`, so no `:row_limit` is passed, but the collector still applies its generic `row_limit + 1` fetch guard (`collector_max_rows`, default 100) |
| Cadence | Waits group, default 45 s |

**B. Original SQL**

```sql
SELECT wait_class,
       SUM(time_waited)  AS time_waited,
       SUM(total_waits)  AS total_waits
  FROM v$system_wait_class
 WHERE wait_class <> 'Idle'
 GROUP BY wait_class
 ORDER BY time_waited DESC
 FETCH FIRST 20 ROWS ONLY
```

**C. Technical explanation**

- `V$SYSTEM_WAIT_CLASS` already has one row per wait class. The `SUM … GROUP BY wait_class` is
  therefore an identity operation in a single-instance database; it makes the statement tolerant of
  a view that returns more than one row per class (for example a `CON_ID`-split result) by summing
  the parts.
- `wait_class <> 'Idle'` removes the idle class, which would otherwise dominate the total with
  client-wait time and is not an indicator of contention.
- `ORDER BY time_waited DESC` refers to the aggregate alias; Oracle permits ordering by a select
  alias. The result lists the classes that have consumed the most wait time since startup.
- `FETCH FIRST 20 ROWS ONLY` is a compile-time constant, not a bind. Oracle 19c has 14 wait classes,
  13 of them non-idle (Application, Administrative, Cluster, Commit, Concurrency, Configuration,
  Network, Other, Queueing, Recovery, Scheduler, System I/O, User I/O), so the cap is a safety bound
  rather than an active filter. If a future release adds classes beyond 20 the statement would
  silently return a truncated set: the collector's generic fetch guard compares against
  `collector_max_rows` (100 by default), not against 20, so a 21-row result would pass.
- Both selected measures are **cumulative counters in centiseconds** (hundredths of a second):
  `TIME_WAITED` and `TOTAL_WAITS`. The view also offers the `_FG` variants
  (`TIME_WAITED_FG`, `TOTAL_WAITS_FG`) which restrict to foreground waits; OraPulse does not select
  them, so background-process waits are included.
- No `CON_ID` filter: from the root of a CDB the view reports instance-wide (CON_ID 0) values.

**D. Oracle data sources**

| View | Type | Nature | Notes |
|---|---|---|---|
| `V$SYSTEM_WAIT_CLASS` | Dynamic performance view | Cumulative since instance startup | Instance-wide, aggregated across all sessions. One row per wait class. Centisecond resolution. |

Related views that are **not** used: `V$SYSTEM_EVENT` (per-event), `V$SESSION_WAIT` /
`V$SESSION_EVENT` (per-session), `V$ACTIVE_SESSION_HISTORY` (ASH, licensed feature, not used).

**E. Collected data**

| Metric key | Dimension | Raw unit | Stored unit | Meaning |
|---|---|---|---|---|
| `waits.time_waited` | wait class | centiseconds | centiseconds_per_second | Wait time accrued per second by that class, summed over all sessions. |
| `waits.total_waits` | wait class | count | count_per_second | Wait events completed per second in that class. |

Raw samples hold cumulative values; rates are derived. The wait class is the series dimension, so
each class is an independent counter.

**F. How OraPulse uses the data**

- The dominant wait class is the fastest indication of *where* time goes when the database is
  waiting:
  - **User I/O** — reads/writes slower than the session needs them (I/O subsystem, storage
    latency, large scans).
  - **System I/O** — background I/O (DBWR/LGWR/ARCn) competing with foreground work.
  - **Concurrency** — enqueue/latch contention (hot blocks, hot sequences, missing indexes causing
    many consistent reads of the same block).
  - **Application** — application-level locking or explicit waits (`enq: TX - row lock contention`,
    `library cache lock` from application DDL).
  - **Commit** — redo write latency on commit; a rising commit wait is a log-writer/storage signal.
  - **Network** — client-side transfer time; suggests result-set or network problems, not SQL
    inefficiency.
  - **Configuration**, **Administrative**, **Queueing**, **Recovery**, **Scheduler**, **Cluster**,
    **Other** — specific operational situations (log file switches, RMAN, Streams/AQ, recovery,
    job scheduling, RAC global cache).
- Two derived views of the same data are useful:
  - **share of wait time** = `time_waited_rate(class) / Σ time_waited_rate(all classes)`;
  - **average wait per event** = `time_waited_rate / total_waits_rate` seconds per wait.
- Because the rate is summed over sessions, the total across classes divided by 100 gives the
  **average number of sessions waiting** on non-idle events — a useful "how much concurrency is
  stuck" number that no single session view can provide.

**G. Historical analysis**

- Derivation follows the standard counter path: `Rate = Δcentiseconds / Δseconds`.
- Segment by instance generation (fingerprint); restarts reset all classes.
- A class with zero waits since startup is absent from the result entirely — absent means "no
  waits recorded", not "unavailable". A class that appears mid-series starts at a `baseline` point.
- Wait time is aggregated, so a single severe 30-second lock wait can dominate a chart for hours.
  Plotting both rate and cumulative share makes that visible.
- Handle zero totals: wait share requires a positive denominator; average wait per event requires
  `total_waits_rate > 0` in the interval (a class can accrue time without a completed event in that
  interval).

**H. Limitations and caveats**

- **Foreground and background waits are mixed.** `TIME_WAITED` includes both; the `_FG` columns are
  not collected. Background I/O during checkpointing can therefore look like application I/O.
- **No per-event or per-session granularity.** "User I/O" does not say whether the problem is
  `db file sequential read` or `direct path read`; that would require `V$SYSTEM_EVENT` (not
  collected, but cheap and currently absent — see section 8).
- **Centisecond resolution.** On a quiet instance, one event's contribution can be invisible until
  it accumulates; short-duration waits are under-represented.
- **Instance-local.** In RAC each instance has its own counters; OraPulse has no `GV$` variant and
  cannot produce a database-wide wait profile.
- **PDB-level attribution** is unavailable: from the root the view is instance-wide; from a PDB it
  may report only the PDB (unverified, see 7.3).
- **A CPU-bound database shows few waits**, not "healthy waits". Wait analysis must always be read
  together with host CPU and workload rate; low wait time with saturated CPU is a CPU problem.
- **The 20-row cap is not aligned with the configured bound.** Because the constant lives inside the
  SQL while the overflow guard compares against `collector_max_rows` (100), a result of 21–100 rows
  is silently truncated. With the 13–14 classes of current releases this is theoretical, but it is
  not asserted anywhere.
- `SUM()` prevents `ORA-01427`-style failures but also silently combines any duplicate rows rather
  than reporting them.
- Privilege: `SELECT` on `V_$SYSTEM_WAIT_CLASS`.

---

### METRIC-008 — SGA size and PGA allocation

**A. Identification and execution context**

| Attribute | Value |
|---|---|
| File / symbol | `oracle/metrics.py`, `GROUP_QUERY_PARTS[MetricGroup.MEMORY]`, part `memory` |
| Executed by | `OracleMetricCollector.collect`, memory group |
| Binding | None; three rows expected |
| Cadence | Memory group, default 60 s |

**B. Original SQL**

```sql
SELECT 'sga_bytes' AS name, SUM(value) AS value
  FROM v$sga
UNION ALL
SELECT name, value
  FROM v$pgastat
 WHERE name IN ('total PGA allocated', 'total PGA inuse')
```

**C. Technical explanation**

- `V$SGA` has one row per SGA component (`Fixed Size`, `Variable Size`, `Database Buffers`,
  `Redo Buffers`), each with `VALUE` in **bytes**. `SUM(value)` collapses the components into one
  total SGA figure. The literal `'sga_bytes'` is used as a synthetic statistic name so that both
  branches produce the same two columns and the client can key rows by name.
- `UNION ALL` (not `UNION`) avoids a sort/distinct step; the branches cannot collide because the
  `V$PGASTAT` filter admits only the two PGA statistic names, neither of which equals `sga_bytes`.
- `V$PGASTAT` rows are `(NAME, VALUE, UNIT)`. The two names selected are lowercase in the view.
  Their `VALUE` is already in bytes (the `UNIT` column says `bytes`); OraPulse does not select
  `UNIT`, so the byte assumption is hard-coded rather than read from the view.
- If `V$SGA` returned no rows, `SUM()` would be `NULL`; the normalizer drops non-numeric values, so
  the key would be absent rather than zero.
- The first branch's column names and types determine the result's shape; the literal is a
  `VARCHAR2` and `SUM` a `NUMBER`, matching `V$PGASTAT`'s `NAME`/`VALUE`.
- No `CON_ID` filter and no target/memory-management parameters are read.

**D. Oracle data sources**

| View | Type | Nature | Notes |
|---|---|---|---|
| `V$SGA` | Dynamic performance view | Instantaneous | Component sizes of the current SGA, in bytes. Changes when automatic/automatic-shared memory management resizes components. |
| `V$PGASTAT` | Dynamic performance view | Instantaneous, instance-wide | PGA statistics, in bytes. `total PGA allocated` may legitimately exceed `pga_aggregate_target`; `total PGA inuse` is the part currently in use. |

**E. Collected data**

| Metric key | Unit | Kind | Meaning |
|---|---|---|---|
| `memory.sga_bytes` | bytes | gauge | Total SGA allocated for this instance. |
| `memory.pga_allocated_bytes` | bytes | gauge | PGA memory currently allocated by the instance. |
| `memory.pga_inuse_bytes` | bytes | gauge | Portion of the allocated PGA memory currently in use. |

All are gauges in **bytes** (not KB, not MB). Presentation must convert; the API returns raw bytes
and the frontend formats them.

**F. How OraPulse uses the data**

- `memory.sga_bytes` is one of the overview's four metric tiles and is charted on the dashboard.
- **PGA overhead while idle** = `pga_allocated_bytes − pga_inuse_bytes`. A large, persistent gap
  means the instance is holding allocated PGA it is not using — typical of a working-size change or
  of a `pga_aggregate_target` that was reduced.
- SGA and PGA trends show memory-management resizing (AMM/ASMM), the effect of a parameter change,
  and whether a memory increase actually took effect.
- Neither the SGA target nor the PGA target is collected, so OraPulse cannot compute a "memory
  utilization %" and there is no memory alert rule. Any threshold would have to be relative (e.g. a
  step change) or absolute (bytes), not a percentage of a target.

**G. Historical analysis**

Gauges; no rate derivation. Valid analyses:

- step detection — a change in SGA/PGA usually follows a restart or a parameter change, so correlate
  with `startup_time` and with the instance fingerprint;
- peak and trough per window — PGA allocation is workload-driven and can swing widely within
  minutes; a 60 s cadence samples that envelope, not every transient;
- ratio `pga_inuse / pga_allocated` — a low ratio at low activity is normal and not a leak;
- long-term slope of `sga_bytes` — with ASMM the total SGA is fixed, so a trend implies resizing.

**H. Limitations and caveats**

- **No targets, no percentages.** `SGA_TARGET`, `SGA_MAX_SIZE`, `PGA_AGGREGATE_TARGET`,
  `PGA_AGGREGATE_LIMIT`, and `MEMORY_TARGET` are not queried. A memory alert cannot be expressed as
  "% of target" with the current data.
- `pga_allocated_bytes > pga_aggregate_target` is documented behaviour under pressure, not an error;
  without the target value OraPulse cannot even point that out.
- The SGA total is what the instance holds, not what the host has free. Host memory statistics are
  not collected.
- PGA is instance-wide; there is no per-session or per-component breakdown, and large single
  allocations (parallel query, large sorts) are invisible except as a bump in the total.
- `V$SGA` components differ slightly between releases (e.g. the presence of a `Shared Pool` row in
  some views); summing is robust to that, but the total is not comparable to a hand-summed list from
  a different release.
- CDB/PDB: the SGA belongs to the instance (root), while PGA has both a common and a PDB-attributable
  part; no `CON_ID` projection means a PDB-level view cannot be produced (unverified, see 7.3).
- Privilege: `SELECT` on `V_$SGA` and `V_$PGASTAT`.

---

### METRIC-009 — Permanent, undo and temporary tablespace space usage

**A. Identification and execution context**

| Attribute | Value |
|---|---|
| File / symbol | `oracle/metrics.py`, `GROUP_QUERY_PARTS[MetricGroup.STORAGE]`, part `tablespaces` |
| Executed by | `OracleMetricCollector.collect`, storage group |
| Binding | `:row_limit` — `collector_max_rows`, default 100 (1–200) |
| Cadence | Storage group, default 300 s |
| Detail rows | Persisted in `op_tablespace_samples` (cap 200) together with the temp value attached by name |

**B. Original SQL**

```sql
SELECT m.tablespace_name,
       m.used_space * t.block_size      AS used_bytes,
       m.tablespace_size * t.block_size AS capacity_bytes
  FROM dba_tablespace_usage_metrics m
  JOIN dba_tablespaces t
    ON t.tablespace_name = m.tablespace_name
 ORDER BY m.tablespace_name
 FETCH FIRST :row_limit ROWS ONLY
```

**C. Technical explanation**

- `DBA_TABLESPACE_USAGE_METRICS` reports `USED_SPACE` and `TABLESPACE_SIZE` **in blocks**, not bytes.
  `DBA_TABLESPACES.BLOCK_SIZE` (bytes per block for that tablespace) is the conversion factor, which
  is why the join exists at all. A tablespace with a non-default block size would be miscomputed if
  a single database block size were assumed, so the join is correct rather than decorative.
- `TABLESPACE_NAME` is unique in `DBA_TABLESPACES`, so the inner join is one-to-one and cannot
  duplicate or inflate rows.
- `TABLESPACE_SIZE` is documented as the **maximum possible size** of the tablespace, not the
  currently allocated size — for autoextensible datafiles it is the sum of `MAXBYTES`. The derived
  `capacity_bytes` is therefore a capacity ceiling.
- `USED_PERCENT` exists in `DBA_TABLESPACE_USAGE_METRICS` but is not selected: OraPulse derives the
  percentage itself so that numerator and denominator are both persisted and auditable.
- `ORDER BY tablespace_name` makes truncation deterministic — but *alphabetical*, not "the fullest
  first". With more than `row_limit` tablespaces the later names are dropped (see H).
- No `CON_ID` filter, no datafile-level projection.
- The view covers permanent, temporary and undo tablespaces. That means temporary tablespaces appear
  here *as well as* in METRIC-010, with a different meaning (allocated segments vs. actual temp
  usage).

**D. Oracle data sources**

| View | Type | Nature | Notes |
|---|---|---|---|
| `DBA_TABLESPACE_USAGE_METRICS` | Data dictionary view | Instantaneous aggregate space usage | `USED_SPACE`, `TABLESPACE_SIZE` in blocks; `USED_PERCENT` also available. Covers permanent, temporary and undo tablespaces. |
| `DBA_TABLESPACES` | Data dictionary view | Tablespace metadata | `BLOCK_SIZE` in bytes; also reports `CONTENTS`, `LOGGING`, `EXTENT_MANAGEMENT`, `SEGMENT_SPACE_MANAGEMENT`, which OraPulse does not collect. |

**E. Collected data**

| Metric key | Dimension | Unit | Meaning |
|---|---|---|---|
| `storage.tablespace_used_bytes` | tablespace name | bytes | Space currently used within the tablespace. |
| `storage.tablespace_capacity_bytes` | tablespace name | bytes | Maximum possible size of the tablespace. |

Both are gauges. Bytes, not blocks and not MB.

**F. How OraPulse uses the data**

- **Usage %** = `used_bytes / capacity_bytes × 100`, computed only when `capacity_bytes > 0`. The
  `tablespace_usage` alert fires at 80 % (warning) and 90 % (critical) with hysteresis/cooldown.
- The dashboard charts used and capacity as two series per tablespace (the capacity line moves only
  when the tablespace is resized).
- **Growth rate** and **days to full**: `growth = Δused/Δt`; `days = (capacity − used)/growth`
  (per day). This is the single most actionable capacity-planning calculation OraPulse can make
  from current data.
- Comparing used bytes against capacity distinguishes "nearly full because the tablespace is small"
  from "nearly full because of genuine growth": a flat used line with a high percentage is a sizing
  decision, a steep slope is a data-growth problem.
- Undo and temp tablespaces are included in the same series namespace. They must be interpreted
  differently: undo usage is retention-driven, temp usage is session-driven.

**G. Historical analysis**

Gauges; no rate derivation, but deterministic derived metrics:

- utilisation over time — a step up after a bulk load is expected; a step up with no deployment is
  a data-growth signal;
- capacity changes — a step in `capacity_bytes` is a resize (add datafile / raise `MAXSIZE`);
- days-to-full estimate (above), with the caveat that it presumes linear growth;
- rate of growth per day/week from `(max(used) − min(used)) / period`, which is more robust to
  intra-day churn than an endpoint-to-endpoint difference.

**H. Limitations and caveats**

- **Capacity is a ceiling, not disk space.** For autoextensible datafiles `TABLESPACE_SIZE` is the
  maximum the files may reach. A tablespace at 40 % of its maximum may already be consuming most of
  the filesystem; conversely it can reach 100 % while the filesystem is free if `MAXSIZE` is
  reached. Host/filesystem free space is not collected.
- **Alphabetical truncation.** Names beyond the `row_limit`-th in alphabetical order are not
  collected. The bind and the fetch bound are the same, so the overflow guard cannot detect it and
  the part still reports `available`. On a database with more than 100 tablespaces some are simply
  invisible to OraPulse.
- **`used_bytes` for temporary tablespaces is not the same measure as `storage.temp_used_bytes`.**
  The former is space allocated to temp segments as reported by the usage view; the latter is the
  sum of `BYTES_USED` across temp files. They can differ. Never add them, and never compare one
  series' total to the other's capacity.
- Undo tablespace "usage" is retention/undo-generation dependent and will oscillate; it is not a
  capacity leak.
- Segment- and object-level growth (which table grew?) is not collected; `DBA_SEGMENTS` is not
  queried.
- `DBA_*` views require `SELECT_CATALOG_ROLE` or explicit grants (`SELECT` on the underlying
  dictionary views/objects). `V_$` grants alone are insufficient.
- Potential (not verified in this session): on databases with very many datafiles, reading
  `DBA_TABLESPACE_USAGE_METRICS` can be less cheap than reading `V$TABLESPACE`/`DBA_DATA_FILES`
  arithmetic; a 300 s cadence keeps this negligible in either case.

---

### METRIC-010 — Temporary segment usage per temporary tablespace

**A. Identification and execution context**

| Attribute | Value |
|---|---|
| File / symbol | `oracle/metrics.py`, `GROUP_QUERY_PARTS[MetricGroup.STORAGE]`, part `temporary` |
| Executed by | `OracleMetricCollector.collect`; rows are converted **in the collector** to `storage.temp_used_bytes` `MetricValue`s (not via `normalize_rows`) and also retained as detail rows |
| Binding | `:row_limit` — `collector_max_rows`, default 100 |
| Cadence | Storage group, default 300 s |

**B. Original SQL**

```sql
SELECT tablespace_name, SUM(bytes_used) AS used_bytes
  FROM v$temp_space_header
 GROUP BY tablespace_name
 ORDER BY tablespace_name
 FETCH FIRST :row_limit ROWS ONLY
```

**C. Technical explanation**

- `V$TEMP_SPACE_HEADER` has one row **per temp file per locally managed temporary tablespace**
  (`TABLESPACE_NAME`, `FILE_ID`, `BYTES_USED`, `BYTES_FREE`). The aggregate produces one row per
  tablespace by summing the used bytes of all its files.
- `BYTES_USED` is the current space consumed by temp segments in that file — actual usage, not
  allocation of the datafile.
- The alias `used_bytes` is what the collector reads (`row["used_bytes"]`); a rename here would
  silently drop the metric because the collector reads fixed keys.
- Dictionary-managed temporary tablespaces are not represented in this view; only locally managed
  temp tablespaces appear.
- No capacity or free-space column is selected, and `BYTES_FREE` is not selected either, so the
  statement answers only "how much temp is in use".
- Ordering and the `:row_limit` bind behave as in METRIC-009 (alphabetical truncation, silent).

**D. Oracle data sources**

| View | Type | Nature | Notes |
|---|---|---|---|
| `V$TEMP_SPACE_HEADER` | Dynamic performance view | Instantaneous, per temp file | Locally managed temporary tablespaces only. `BYTES_USED`, `BYTES_FREE` in bytes. |

Complementary views that are **not** queried: `V$TEMPSEG_USAGE` (per-session temp usage),
`DBA_TEMP_FILES` (temp file sizes), `V$TEMP_EXTENT_POOL` (extent pool state).

**E. Collected data**

| Metric key | Dimension | Unit | Meaning |
|---|---|---|---|
| `storage.temp_used_bytes` | tablespace name | bytes | Bytes currently allocated to temp segments in that temporary tablespace. |

Gauge, bytes.

**F. How OraPulse uses the data**

- A rising temp usage indicates sorts, hash joins, or global temporary tables spilling to disk. It
  correlates strongly with **User I/O** wait time (METRIC-007) and with a high logical-read rate
  (METRIC-005) for the same period.
- Comparing temp usage against the *tablespace capacity* from METRIC-009 (join on tablespace name in
  the UI or in analysis) gives a usable "is the temp tablespace about to fill" signal — but the
  percentage must be computed from two different series, and the alert rule does not do it.
- The operational insights panel charts `storage.temp_used_bytes` per dimension.

**G. Historical analysis**

Gauge. Useful:

- peak temp per window — the number that sizes a temp tablespace;
- duration above a threshold — sustained temp pressure vs a single large batch;
- shape of the daily profile — a nightly report that sorts a large volume produces a repeatable
  block; growth in that block is a data-volume signal.

No rate derivation applies; differencing two gauge values gives "bytes added", not a throughput, and
negative values are legitimate (temp released).

**H. Limitations and caveats**

- **No denominator.** Capacity/free space is not collected, so a percentage cannot be produced from
  this query alone. The `tablespace_usage` alert does not consider temp actual usage.
- **Overlapping dimension names with METRIC-009.** Both series carry `tablespace_name` as dimension
  but different keys; a temporary tablespace therefore has both a `tablespace_used_bytes` entry and a
  `temp_used_bytes` entry. Summing across keys double-counts; charting them on one axis is
  misleading unless labelled.
- Only locally managed temp tablespaces; a dictionary-managed one would be invisible.
- Instance-local and container-sensitive; a PDB's temp usage may be reported through its own temp
  files (unverified, see 7.3).
- If a database has no temp tablespace (rare but possible for small instances), the part returns no
  rows and no temp series exists — absence, not zero.
- Privilege: `SELECT` on `V_$TEMP_SPACE_HEADER`.

---

### METRIC-011 — Top SQL by cumulative elapsed time

**A. Identification and execution context**

| Attribute | Value |
|---|---|
| File / symbol | `oracle/metrics.py`, `GROUP_QUERY_PARTS[MetricGroup.TOP_SQL]`, part `top_sql` |
| Executed by | `OracleMetricCollector.collect`, top-SQL group |
| Binding | `:row_limit` — `collector_sql_max_rows`, default 50 (1–100), **separate** from `collector_max_rows` |
| Cadence | Top-SQL group, default 60 s |
| Detail rows | Persisted in `op_top_sql_samples` (cap 100) with `plan_hash_value` |

**B. Original SQL**

```sql
SELECT sql_id, plan_hash_value, elapsed_time, cpu_time, buffer_gets, executions
  FROM v$sqlstats
 WHERE executions > 0
 ORDER BY elapsed_time DESC
 FETCH FIRST :row_limit ROWS ONLY
```

**C. Technical explanation**

- `V$SQLSTATS` holds one row per **unique `SQL_ID`**, aggregating all child cursors (all plans, all
  users, all modules) that share that text. It is not per child cursor — `V$SQL` is the per-child
  view, and it is not used.
- `WHERE executions > 0` excludes statements that were parsed/explained but never executed, which
  would otherwise rank high on some counters while contributing no work.
- `ORDER BY elapsed_time DESC` ranks by **cumulative** elapsed time since the statement was first
  loaded. This is the classic "top SQL by total time" ranking: it finds the statements that have
  consumed the most database time over the statistics window, not the ones currently running.
- All three time/volume counters are cumulative and monotonic for a given `SQL_ID` while that entry
  survives:
  - `ELAPSED_TIME` — microseconds,
  - `CPU_TIME` — microseconds,
  - `BUFFER_GETS` — buffer-cache block reads,
  - `EXECUTIONS` — cumulative execution count.
- `PLAN_HASH_VALUE` is the numeric hash of the plan (0 when the statement has no plan, e.g. some
  DDL/invalidated entries).
- `FETCH FIRST :row_limit` bounds the transfer; the ranking is computed inside Oracle, so a small
  bound still returns the true top N of the current statistics window.
- The statement is `bounded=True`, with the bind equal to the client fetch bound, so truncation by
  the ranking is intended and cannot be detected as overflow.

**D. Oracle data sources**

| View | Type | Nature | Notes |
|---|---|---|---|
| `V$SQLSTATS` | Dynamic performance view | Cumulative per `SQL_ID`, in the shared pool / library cache | Retains statistics longer than `V$SQL` (documented as a superset with longer retention), but entries are still aged out under shared-pool pressure and are lost on instance restart. Times in microseconds. |

**E. Collected data**

| Metric key | Dimension | Raw unit | Stored unit | Meaning |
|---|---|---|---|---|
| `top_sql.elapsed_time_us` | SQL_ID | microseconds | microseconds_per_second | Wall-clock time in the statement, per second. |
| `top_sql.cpu_time_us` | SQL_ID | microseconds | microseconds_per_second | CPU time in the statement, per second. |
| `top_sql.buffer_gets` | SQL_ID | count | count_per_second | Buffer gets per second. |
| `top_sql.executions` | SQL_ID | count | count_per_second | Executions per second. |

Detail rows additionally store `plan_hash_value` and (only with METRIC-012) bounded SQL text. Elapsed
and CPU are **microseconds**, not milliseconds or centiseconds — a unit confusion here produces
three-orders-of-magnitude errors in any report.

**F. How OraPulse uses the data**

- **Heavy hitters.** Cumulative elapsed time is the best single indicator of which statements matter
  for total database time.
- **Average latency per execution** = `elapsed_time / executions` (microseconds). This is the number
  to compare across releases of the same statement; it is meaningful while the execution count is
  large.
- **CPU share of elapsed** = `cpu_time / elapsed_time`. A value near 1 means the statement is CPU
  bound; well below 1 means it spends time waiting (I/O should then show up in METRIC-007).
- **Logical reads per execution** = `buffer_gets / executions` — an efficiency proxy; a jump usually
  means a plan change or a data-distribution change.
- **Plan regression detection** = a change in `plan_hash_value` for the same `sql_id` between
  consecutive samples. The detail table retains the hash precisely for this.
- The per-second deltas (once derived) show the statement's **current** share of activity, which is
  the metric that should drive "what is slow right now" investigations; the cumulative ranking
  cannot answer that.

**G. Historical analysis**

- Rate derivation follows the counter path, with one extra failure mode: a `SQL_ID` that disappears
  between runs (aged out, or its cursor evicted and not re-executed) simply stops; if it returns
  later, the new sample is a fresh cumulative value and will appear as a large positive delta or, if
  the new value is lower, as `counter_reset`. Both are correct interpretations of shared-pool
  behaviour, but neither is a real workload change.
- Per-execution latency history: recompute `elapsed_us / executions` at each sample rather than
  differencing; the ratio is stable even when the counters reset, provided `executions > 0`.
- Comparing the top-N list between two windows identifies statements that entered or left the
  ranking; that set difference is more informative than plotting all N series, which change identity
  as the ranking moves.
- Because the ranking is cumulative, a statement that was very expensive last month but idle since
  remains in the top list. Restrict analysis to the interval in which the counters moved.

**H. Limitations and caveats**

- **Cumulative ranking ≠ current load.** The most important interpretation caveat in this document.
  A "top SQL" list ordered by cumulative elapsed will be dominated by long-lived statements that are
  no longer problematic. Only the derived per-second rates describe the present.
- **Aging and flushing.** `V$SQLSTATS` entries can be aged out; `ALTER SYSTEM FLUSH SHARED_POOL`
  resets them. OraPulse will see the series end or the counter restart, not the underlying cause.
- **No text by default.** SQL IDs are opaque without text; METRIC-012 is opt-in. Binds are never
  collected.
- **No per-child detail.** Parallel or multiple-plan executions are merged into one `SQL_ID` row;
  `PLAN_HASH_VALUE` is one of possibly several plans.
- **No elapsed-time distribution.** Average latency hides a bimodal pattern (fast normally, minutes
  occasionally); `V$SQL`'s `*_TIME` histograms and ASH are not collected.
- Only statements with `executions > 0` are considered, and only the top `collector_sql_max_rows`
  (default 50) are transferred — statements outside the top N are not tracked at all, so a
  statement that becomes slow from a previously low baseline may enter the list only after its
  cumulative total grows.
- Instance-local (`V$SQLSTATS` is not a `GV$` view); no RAC-wide or PDB-wide ranking.
- Privilege: `SELECT` on `V_$SQLSTATS`.

---

### METRIC-012 — Top SQL with bounded SQL text (opt-in)

**A. Identification and execution context**

| Attribute | Value |
|---|---|
| File / symbol | `oracle/metrics.py`, `TOP_SQL_TEXT_QUERY` |
| Executed by | `OracleMetricCollector.collect`; when `include_sql_text` is true the top-SQL group's query tuple is **replaced** by this single statement, so METRIC-011 does not also run |
| Binding | `:row_limit` — `collector_sql_max_rows`, default 50 |
| Cadence | Top-SQL group, default 60 s, only when `ORAPULSE_COLLECTOR_SQL_TEXT_ENABLED=true` (default `false`) |
| Persistence bound | Text truncated to `ORAPULSE_COLLECTOR_SQL_TEXT_MAX_CHARS`, default 1000 (50–1000) |

**B. Original SQL**

```sql
SELECT sql_id, plan_hash_value, elapsed_time, cpu_time, buffer_gets, executions,
       SUBSTR(sql_text, 1, 1000) AS sql_text
  FROM v$sqlstats
 WHERE executions > 0
 ORDER BY elapsed_time DESC
 FETCH FIRST :row_limit ROWS ONLY
```

**C. Technical explanation**

- Identical to METRIC-011 plus one projected column. `SUBSTR(sql_text, 1, 1000)` bounds the text on
  the **target**, so the client never transfers more than 1,000 characters per row even though the
  column could be longer.
- In Oracle 19c, `V$SQLSTATS.SQL_TEXT` is documented as `VARCHAR2(1000)` — the full text lives in
  `SQL_FULLTEXT`, which is a `CLOB` and is not selected. The source comment in `metrics.py` says
  `SUBSTR` truncates "the CLOB"; that wording is inaccurate for this column, though harmless: the
  bound is correct either way and the value is at most 1,000 characters.
- The normalizer (used for the four counters) ignores `sql_text`; the collector stores the detail
  row, and `worker/service.py` truncates again to `collector_sql_text_max_chars` before persistence.
  The double bound is defensive: 1,000 from the target, ≤ 1,000 (and ≥ 50) from configuration.
- Everything else — the cumulative semantics, the binding, the ranking — is exactly METRIC-011.

**D. Oracle data sources**

Same as METRIC-011: `V$SQLSTATS`, per `SQL_ID`, cumulative, microseconds.

**E. Collected data**

The four counters and `plan_hash_value` as in METRIC-011, plus `op_top_sql_samples.sql_text`
(`VARCHAR2`/`TEXT`, nullable), containing the first `min(1000, collector_sql_text_max_chars)`
characters of the statement text.

**F. How OraPulse uses the data**

- Lets an operator read the statement behind a `SQL_ID` without connecting to the target — the
  feature that turns the top-SQL table from a ranking into something actionable.
- The text is displayed with React text escaping; it is never rendered as HTML and never
  interpreted.
- Text is not used for any analytic computation; it is evidence, not data.

**G. Historical analysis**

Text is versioned implicitly by `SQL_ID`: the same `SQL_ID` always hashes the same normalised text,
so a change in *meaning* under the same ID is not possible; a change in literals produces a different
`SQL_ID` (unless cursor sharing normalises them). Comparing stored text across samples is only useful
to confirm that the text was captured at all.

**H. Limitations and caveats**

- **Disabled by default** because SQL text can contain sensitive literals (account numbers, names,
  literals from ad-hoc queries). Enabling it is an explicit decision with a data-handling
  consequence: the text is persisted in the central schema and retained for the metrics retention
  period.
- Only the first 1,000 characters; long statements are cut mid-token.
- `SQL_TEXT` is the *first* 1,000 characters of the statement as stored, which for long statements
  may not include the most informative clause.
- Binds are never collected, so row-level values that caused a bad plan are not visible.
- The same aging/flushing caveats as METRIC-011.
- Because enabling the option replaces the group's query, there is no way to collect identical
  counters both with and without text; the counters are the same either way.
- Privilege: same as METRIC-011 (`V_$SQLSTATS`).

---

### AUX-001 — Read-only transaction enforcement

**A. Identification and execution context**

| Attribute | Value |
|---|---|
| File / symbol | `oracle/connections.py`, `set_read_only_transaction` (SQLAlchemy `begin` event) |
| Executed by | Every target connection, at the start of every transaction |
| Binding | None |

**B. Original SQL**

```sql
SET TRANSACTION READ ONLY
```

**C. Technical explanation**

- Executed on a raw python-oracledb cursor attached to the SQLAlchemy connection, because
  `SET TRANSACTION` is not a query SQLAlchemy can express and must be the **first** statement of the
  transaction.
- Read-only transactions in Oracle guarantee statement-level and transaction-level read consistency
  and prohibit DML/DDL/DCL in the transaction; an attempted write fails with `ORA-01456`. It is the
  database-enforced counterpart to the application-level rule that OraPulse never writes to a
  target.
- It uses undo for read consistency, exactly like a normal query, and is released at commit/rollback
  when the connection is closed (`NullPool`).
- `ALTER SESSION` is still permitted after it (Oracle allows it), but OraPulse issues none.

**D. Oracle data sources**

None; a transaction-control statement.

**E. Collected data**

None. The statement returns no rows and produces no samples; the only observable outcome is whether
the transaction begins at all.

**F. Use**

It is not data but an architectural guarantee: every metric statement above runs inside a read-only
transaction, so a defect that attempted a target write would fail at the database rather than depend
on code review.

**G. History**

None; no series exists. Its effect is visible only indirectly: a failure to establish the read-only
transaction surfaces as an error on every part of that run.

**H. Limitations**

- Read-only transactions do not prevent side effects through PL/SQL functions called from a query;
  OraPulse's SQL calls no user-defined functions, PL/SQL, or sequences.
- It is per transaction, so it must run on every `BEGIN`; the event listener ensures that, and it is
  re-issued on each new transaction from the same connection.
- Requires no extra privilege.

---

### AUX-002 — On-demand connection test

**A. Identification and execution context**

| Attribute | Value |
|---|---|
| File / symbol | `oracle/connections.py`, `TargetConnectionManager.test_connection` |
| Executed by | `POST /api/v1/targets/{target_id}/test` (Admin) via `api/targets.py` |
| Binding | None; one row |

**B. Original SQL**

```sql
SELECT SYS_CONTEXT('USERENV', 'DB_NAME'),
       SYS_CONTEXT('USERENV', 'SERVICE_NAME'),
       SYS_CONTEXT('USERENV', 'INSTANCE_NAME')
  FROM dual
```

**C. Technical explanation**

- `SYS_CONTEXT('USERENV', …)` reads the built-in `USERENV` namespace, which requires no object
  privileges and no `V$` access. It reports the database name, the service the session connected
  through, and the current instance name.
- It proves four things at once: the network path and listener are reachable, the service resolves,
  the credentials authenticate, and the account can execute a trivial query.
- `FROM dual` is the conventional single-row source; `USERENV` is evaluated per session.
- The result is **not persisted**; it is returned to the caller as a latency and three bounded
  identity strings, or as a safe error category.

**D. Oracle data sources**

The `USERENV` application context, populated at logon; `DUAL` is a one-row/one-column table.

**E. Collected data**

`success`, `latency_ms`, `database_name`, `service_name`, `instance_name` (each printable, ≤ 128
characters), `error_category`. Not stored.

**F. Use**

Lets an administrator validate credentials and DNS/service resolution before creating or updating a
target, without waiting for a collection cycle and without exposing Oracle diagnostics. A missing
`V$` grant does not fail this test, so a successful test does not prove collection will work.

**G. History**

None; the test is a point-in-time probe and overwrites nothing.

**H. Limitations**

- Does not test `V$`/`DBA_` privileges or `FETCH FIRST` support; collection can still fail.
- `SERVICE_NAME` may include the PDB suffix (`pdb.example.com`) and is not the database name; the
  two fields answer different questions.
- The error classifier used here is local (`_error_category`) and uses category strings not present
  in `CollectionErrorCategory` (`service_resolution`, `service_unavailable`,
  `listener_unavailable`); API consumers must not assume the two vocabularies are identical.

---

### AUX-003 — Capability probe (present in code, not executed)

**A. Identification**

| Attribute | Value |
|---|---|
| File / symbol | `oracle/capabilities.py` — `probe_capabilities`, `update_capability_rows`, `health_query` |
| Executed by | **Nothing.** A repository-wide search finds no call site, including in tests |

**B. Original SQL**

Each fixed statement is replayed with `{"row_limit": 1}` (so `FETCH FIRST 1 ROWS ONLY`), plus:

```sql
SELECT 1 FROM dual
```

**C. Technical explanation**

- The design intent is to test each fixed statement once per target and persist the resulting
  per-part capability status, in order to distinguish "the database is idle" from "this view is not
  granted" before the first collection.
- Today, capability status is recorded as a side effect of normal collection
  (`op_target_capabilities`, written by `persist_collection`), which covers the same need with no
  extra statements.
- `health_query` is a trivial connectivity check, also unused.

**D. Oracle data sources**

The same views the replayed statements read (section 7.4), plus `DUAL` for `health_query`. Replaying
a statement reads its view, so a probe is not privilege-free: it fails exactly where collection would
fail.

**E. Collected data**

No metric values. The intended output is a capability status per fixed part; today that status is
produced by normal collection and stored in `op_target_capabilities`.

**F. Use**

Intended to distinguish "the database is idle" from "this view is not granted" before the first
collection. The current implementation achieves the same coverage as a side effect of collection.

**G. History**

None; the module is uncalled, so no historical probe results exist.

**H. Limitations**

- Dead code with no call site, including tests. A reader should not assume a probe runs before
  collection.
- If enabled, it would add up to 13 extra statements per target and would touch every view in
  section 3 once, including the potentially expensive ones, for no data.
- `health_query` is a connectivity check that duplicates what the identity group already proves.

---

### AUX-004 — API readiness check (central schema only)

**A. Identification**

| Attribute | Value |
|---|---|
| File / symbol | `backend/src/orapulse/api/health.py` |
| Executed by | `GET /health/ready` |
| Target? | **No** — it runs against the central OraPulse schema |

**B. Original SQL**

```sql
SELECT 1 FROM dual
```

**C. Technical explanation**

A liveness check of the central Oracle connection pool. It has nothing to do with monitored targets
and is listed only to prevent it from being mistaken for a target query when auditing SQL
executions. Failure marks the API not ready; it does not imply anything about any target.

**D. Oracle data sources**

`DUAL` in the central OraPulse schema. No target view is involved.

**E. Collected data**

None; the response is a health status, not a metric.

**F. Use**

Readiness gating: an API instance that cannot reach its own schema cannot serve persisted metrics,
so it reports not-ready and should not receive traffic.

**G. History**

None.

**H. Limitations**

- It proves only that the central schema is reachable. It says nothing about the collector process
  (which is a separate entrypoint) or about any monitored target.

---

## 5. Relationships Between Metrics

A single series is rarely diagnostic. The value of OraPulse's catalog comes from the fact that its
groups observe orthogonal aspects of the same instance at nearly the same time. This section
describes the pairings that are genuinely useful, what a combination *suggests*, and how to present
it. **Correlation is not causation:** every combination below is an indicator that narrows the
search space, never a proof of a root cause. Different cadences (15 s to 300 s) also mean the
series are not sampled simultaneously; align by nearest timestamp and respect the freshness
threshold `2 × interval + ceil(jitter) + 5 s` before drawing a conclusion across groups.

### 5.1 Which resource is actually scarce?

**Host CPU (`host.cpu_percent`) + workload rate (`workload.logical_reads`) + wait classes
(share of `waits.time_waited`).**

| Pattern | Plausible reading | Not implied |
|---|---|---|
| CPU high, wait time low, reads high | The instance is CPU-bound or the host is shared with other work; the database is not waiting. | That SQL is inefficient — high reads may be necessary work. |
| CPU high, **User I/O** dominant | Reads are demanding disk and the CPU is also being spent on processing. | Which of the two is the true bottleneck. |
| CPU moderate, **User I/O** dominant, physical reads high | I/O-bound: the working set exceeds the buffer cache or scans bypass it. | That storage is slow — it may simply be doing more reads. |
| CPU low, waits low, reads low | Idle instance, or a client-side/network problem outside the database. | That the database is healthy — it may be unreachable from the application. |

Presentation: one chart with CPU % on the left axis and read rate on the right, and a stacked area of
wait-class shares underneath, sharing the time axis. This is the fastest triage view OraPulse can
build from existing data.

### 5.2 Is the buffer cache effective?

**`workload.logical_reads` + `workload.physical_reads`**, and **`top_sql.buffer_gets` /
`top_sql.executions`** for attribution.

- Hit-style ratio: `1 − physical_rate / logical_rate`. Guard the denominator: at low activity the
  ratio swings wildly and is meaningless.
- A falling ratio with a rising logical-read rate points at a working set that outgrew the cache or
  at direct-path scans; a falling ratio with a *stable* read rate points at cache shrinkage.
- `buffer_gets / executions` per SQL ID (from METRIC-011) distinguishes "many reads because it runs
  often" from "many reads per run" — the second is the one an index or plan change can fix.
- The ratio cannot be validated against `V$SYSSTAT`'s `db block gets`/`consistent gets` breakdown
  because those statistics are not collected; `session logical reads` is the sum of both.

### 5.3 How much concurrency is waiting, and on what?

**`waits.time_waited` rate per class + `sessions.active` + benchmark `top_sql.elapsed_time_us`
rate.**

- Sum the wait-class rates in **seconds per second** (centiseconds/s ÷ 100). That sum is the average
  number of sessions waiting on non-idle events. Compare it with `sessions.active`: a large share
  means most active sessions are stuck rather than working.
- The dominant class then names the kind of blockage (see METRIC-007). Present as a stacked area of
  wait-class shares with the active-session line overlaid.
- Note that `sessions.active` counts sessions executing a call, including those waiting; it is not a
  CPU-consumption measure.

### 5.4 Is the instance near a connection ceiling?

**`sessions.total` (user sessions) + `sessions.utilization`/`sessions.limit` for the `sessions`
and `processes` dimensions.**

- `sessions.total` describes the application-facing population; `sessions.utilization` includes
  background sessions and recursive connections.
- The gap between `sessions.total` and `sessions.utilization(sessions)` is roughly the background
  session count plus OraPulse's own session; a growing gap suggests background processes or
  recursive sessions are accumulating. The difference is *not* a precise count.
- If `processes` utilization approaches `processes` limit while `sessions` has headroom, new
  connections will fail with `ORA-00020` first. Present both utilization percentages side by side;
  the higher one is the binding constraint.
- If `sessions.limit` is absent (UNLIMITED), present utilization alone and no percentage — never a
  percentage against zero.

### 5.5 Where does total database time go?

**`top_sql.elapsed_time_us` rate + total non-idle wait rate + `host.cpu_percent`.**

- Elapsed time in top SQL already includes wait time, so the top-SQL rate is an approximation of the
  database time attributable to those statements — bounded by the top-N cut and by the exclusion of
  statements with `executions = 0`.
- `cpu_time / elapsed_time` per SQL ID splits the statement's own time into CPU and non-CPU. Compare
  with the class mix: a statement whose non-CPU time is large should correspond to the dominant
  wait class.
- The residual (total wait rate minus waits attributable to the collected top-N) is not computable;
  OraPulse has no per-session or per-SQL wait attribution. Treat the comparison as a sanity check,
  not a reconciliation.

### 5.6 Is temporary space pressure real?

**Temp usage (`storage.temp_used_bytes`) + tablespace capacity (same dimension) + User I/O wait
class + PGA in use.**

- Temp usage rising with a User I/O spike is consistent with sorts/hash joins spilling to disk.
- Temp usage near its tablespace capacity is a genuine capacity risk; the percentage must be
  computed by joining the two storage series on tablespace name, because there is no single metric
  that expresses it.
- PGA in use and temp usage are related but not interchangeable: a large hash join can spill even
  with generous PGA, and a small `pga_aggregate_target` (not collected) makes it likelier.
- The two storage series with the same dimension are *not* additive (see METRIC-009 H and
  METRIC-010 H).

### 5.7 Write-path health

**Redo rate (`workload.redo_bytes`) + Commit wait class + commit rate
(`workload.user_commits`).**

- Rising redo rate with rising Commit waits suggests log-writer or storage write latency limiting
  commit throughput.
- Rising commit rate with stable Commit waits suggests a healthy write path.
- `redo_bytes / commits` ≈ average redo per transaction — a useful per-transaction write-amplitude
  indicator; it is a quotient of rates and inherits both qualities.
- `user_rollbacks` rate relative to commits flags an application that aborts work; sustained high
  rollbacks also inflate undo and redo without producing durable results.

### 5.8 Locking and blocking

**Blocking snapshot (`blocking_session`, `sid`) + Concurrency/Application wait classes + active
session count.**

- A blocker in the diagnostics snapshot plus a high Concurrency share is consistent with enqueue
  contention; Application waits (`enq: TX - row lock contention`) move the diagnosis from "internal
  contention" toward "application transaction design".
- The snapshot shows a chain, not a trend: two snapshots 15 s apart may show completely different
  sessions. A blocker that persists across several snapshots is the strong signal.
- Cross-reference `sql_id` on the blocker with `top_sql` for the statement that takes the lock — only
  possible when the SQL ID is in the top-N list.

### 5.9 Memory and workload shape

**`memory.sga_bytes` + `memory.pga_allocated_bytes` + `workload.logical_reads` + `memory.pga_inuse_bytes`.**

- A step change in SGA with an unchanged workload usually follows a parameter change or restart;
  align with `startup_time`.
- PGA allocated climbing while in-use stays flat suggests allocation without demand (working-size
  hysteresis); PGA in-use climbing with temp usage suggests spill pressure.
- Without the memory targets, no "should this be bigger?" conclusion is possible.

### 5.10 Capacity and growth

**`storage.tablespace_used_bytes` over time + `storage.tablespace_capacity_bytes` steps +
`workload.redo_bytes` (write volume).**

- Used growing steadily with a flat capacity line is data growth: compute the slope and estimate
  days to full.
- Capacity stepping up right after used approaches it is a resize in reaction to pressure — a
  repeated pattern is a capacity-management problem.
- Elevated redo with flat tablespace usage suggests high update churn on existing rows rather than
  net growth.

### 5.11 Presentation rules that apply to every combination

- Always plot a rate for a counter and the raw value for a gauge; never overlay a cumulative series
  with a rate without saying which axis is which.
- Mark `baseline`, `counter_reset`, `instance_changed`, and `invalid_interval` points; do not connect
  across them. OraPulse's history API returns `quality` with every sample for exactly this purpose.
- Missing samples are gaps. A gap at the right edge of a chart is staleness, not zero.
- When comparing across cadences, say which group a series belongs to; a 15 s series smoothed over a
  300 s window is not the same statistic as a 300 s series.
- When a derived percentage is shown (utilisation, hit ratio, CPU share), show numerator and
  denominator or their guard: a percentage without a positive denominator is not a number.

---

## 6. Monitoring and Analysis Opportunities

Two categories are used throughout: **existing** (implemented in the current code, described in
sections 2 and 4) and **proposed** (achievable with data already collected, or requiring new
queries; not implemented). Every proposed item names the data it needs and whether that data is
already persisted.

### 6.1 Real-time health

| Capability | Status | Data / queries | Calculation | Presentation |
|---|---|---|---|---|
| Instance reachability and identity | existing | METRIC-001, run status | latest run status + freshness | target header, overview status |
| Collection freshness per group | existing | `op_collection_runs`, schedules | staleness if `now − last_success > 2·interval + ceil(jitter) + 5` | per-group status chips |
| Host CPU tile | existing | METRIC-006 → `host.cpu_percent` | derived gauge | overview tile, dashboard line |
| Session population | existing | METRIC-002 | gauges | stacked area active/inactive/other |
| Workload read volume tile | existing | METRIC-005 → `workload.logical_reads` | derived rate | overview tile, dashboard line |
| Memory tile | existing | METRIC-008 | gauge | overview tile |
| DB-time proxy ("how busy") | proposed | METRIC-002 + METRIC-007 | waiting sessions = Σ wait rate ÷ 100; compare with `sessions.active` | gauge next to CPU |
| Fresh top-SQL by *current* cost | proposed | METRIC-011 already collected | rank by per-second elapsed rate rather than cumulative value at read time | "hot SQL now" table |

The last row is pure presentation of existing data: the API already returns per-second rates for
`top_sql.elapsed_time_us`, so a "current" ranking needs no new query.

### 6.2 Performance analysis

| Capability | Status | Required data | Calculation / method | Notes |
|---|---|---|---|---|
| Bottleneck direction (CPU vs I/O vs lock vs commit vs network) | existing (manually) / proposed (systematised) | METRIC-006, METRIC-005, METRIC-007 | share of wait rates + CPU% | The data is collected; no UI presently combines the three into a ranked diagnosis. |
| Cache effectiveness | proposed | METRIC-005 | `1 − phys/logical` with denominator guard | Add an explicit "low-confidence" state under a read-rate floor. |
| Heavy-hitter SQL with plan regression | existing (data) / proposed (detector) | METRIC-011, `plan_hash_value` | compare consecutive `plan_hash_value` per `sql_id` | The detail table already stores the hash; no alert exists. |
| Per-execution latency trend per SQL | proposed | METRIC-011 | `elapsed/executions` per sample | Robust across counter resets while `executions > 0`. |
| Blocking chain and root blocker | existing | METRIC-003 | pairs within one snapshot | Snapshot-scoped; no cross-run trend. |
| Blocking recurrence | proposed | METRIC-003 history | count snapshots per pair / per blocker SQL | Requires SID+`sql_id`, both collected; fragile across SID reuse. |

### 6.3 Historical analysis

| Capability | Status | Required data | Calculation | Caveats |
|---|---|---|---|---|
| Metric history with downsampling | existing | `op_metric_samples` | page-local min/max only when the result fits one page | 30-day window, 2,000 points per series. |
| Restart segmentation | existing | `instance_fingerprint`, `quality` | split series on fingerprint change | `counter_reset` is expected at a restart. |
| Week-over-week / same-hour comparison | proposed | persisted rates | align windows by wall clock | Needs a full week of history; retention default 90 days is sufficient. |
| Workload growth | proposed | METRIC-005 rates | daily sums / peaks | Exclude windows containing restarts. |
| Anomaly detection / baselining | proposed | any counter rate or gauge | rolling median + MAD per hour-of-week | No model exists today; must be advisory, never an alert on its own. |
| Incident timeline | proposed | runs + samples + alerts | merge runs, quality states, alerts on one axis | Runs carry failure categories already. |

### 6.4 Capacity planning

| Capability | Status | Required data | Calculation | Additional data needed |
|---|---|---|---|---|
| Tablespace growth and days-to-full | proposed | METRIC-009 history | linear slope + `(capacity − used)/growth` | none; present with a confidence caveat |
| Peak session demand | proposed | METRIC-002 | `max(total)` per window | none |
| Session limit headroom | existing (alert) / proposed (trend) | METRIC-004 | util % over time | none |
| Host CPU headroom | proposed | METRIC-006 | peak % per window, per target | CPU count would be needed for per-core sizing (`V$OSSTAT.NUM_CPUS`, not collected) |
| Temp sizing | proposed | METRIC-010 + METRIC-009 | peak temp vs temp tablespace capacity | a temp-capacity metric would make this exact |
| Memory sizing | **not possible** | METRIC-008 only | absolute values and steps | SGA/PGA targets (`V$PARAMETER`/`V$PGASTAT` target row), free host memory |
| Redo/log capacity | proposed | METRIC-005 | redo bytes/day | redo log size and switch frequency (`V$LOG`, `V$LOG_HISTORY`) |

### 6.5 Alerting

| Rule | Status | Source | Threshold |
|---|---|---|---|
| Target unreachable | existing | run status | configurable cooldown; any failed run of the identity group |
| Collection stale | existing | schedules/runs | `2·interval + ceil(jitter) + 5 s` |
| Tablespace usage | existing | METRIC-009 | 80 % / 90 % of `capacity_bytes` |
| Session utilization | existing | METRIC-004 | 80 % / 90 % of `numeric limit` |
| Host CPU | existing | METRIC-006 | 75 % / 90 % |
| Blocking session | existing | METRIC-003 | blocking ≥ 300 s |
| Temp usage % | proposed | METRIC-010 + METRIC-009 | requires capacity per temp tablespace |
| Plan regression | proposed | METRIC-011 detail | `plan_hash_value` change with an elapsed rate increase |
| Counter reset storm | proposed | run history | repeated `counter_reset` on a stable instance lifecycle |
| Capability loss | proposed | `op_target_capabilities` | a previously available part becomes `view_unavailable` (currently visible only in status) |
| Wait-class shift | proposed | METRIC-007 | dominant class change with hysteresis |
| PGA allocated vs limit | proposed | METRIC-008 + new query | needs `PGA_AGGREGATE_LIMIT` |

### 6.6 Diagnostics

| Capability | Status | Data | Notes |
|---|---|---|---|
| Session/blocking snapshot | existing | `op_session_samples` | Run-pinned; Admin-only; capability-aware. |
| Tablespace snapshot + history | existing | `op_tablespace_samples` | Temp value attached by name. |
| Top-SQL detail with plan hash and optional text | existing | `op_top_sql_samples` | Text only under opt-in. |
| "Which SQL is this SID running, and is it a known heavy hitter?" | proposed (join) | METRIC-003 `sql_id` + METRIC-011 | Join in the UI; both collections are run-pinned so alignment is approximate. |
| Per-session wait breakdown | **not possible** | — | Requires `V$SESSION_WAIT`/`V$SESSION_EVENT`; not collected. |
| Per-event system waits | **not possible** | — | Requires `V$SYSTEM_EVENT`; not collected. |
| I/O latency by file | **not possible** | — | Requires `V$FILESTAT`/`V$IOSTAT_*`; not collected. |
| Segment-level growth | **not possible** | — | Requires `DBA_SEGMENTS` snapshots; not collected. |

The proposed rows above are deliberately conservative: each either reuses persisted data or names a
concrete new query. Nothing in this table should be read as a claim that the capability exists
today.

---

## 7. Important Oracle Considerations

### 7.1 Version compatibility

- **`FETCH FIRST n ROWS ONLY`** (used by METRIC-003, 009, 010, 011, 012) requires Oracle 12c or
  later. On an 11g target every bounded statement fails with a syntax error, which
  `classify_oracle_error` maps from `ORA-00933`/`ORA-00936`/`ORA-00905` to `unsupported_version`.
  The unbounded statements would still work, so an 11g target would produce identity, sessions
  summary, resource limits, workload, waits and memory but no diagnostics, storage or top SQL.
- **`V$SQLSTATS`** exists from 10g; its `SQL_TEXT` column type and the presence of
  `SQL_FULLTEXT` vary slightly by release. In 19c `SQL_TEXT` is `VARCHAR2(1000)` and `SQL_FULLTEXT`
  is the `CLOB`.
- **`V$RESOURCE_LIMIT`** has existed for many releases; `LIMIT_VALUE` is character data that can
  read `UNLIMITED`.
- **`V$OSSTAT`** names vary by platform and release; see 7.5.
- No statement uses a 19c-only feature beyond what 12c provides, so the effective minimum is 12c.
- The project's supported target is 19c; compatibility with other releases is asserted here from
  documented feature availability, not verified against a live database.

### 7.2 RAC and multi-instance deployments

OraPulse assumes a single instance:

- Every dynamic view used is the `V$` form. `V$SESSION`, `V$SYSSTAT`, `V$SYSTEM_WAIT_CLASS`,
  `V$OSSTAT`, `V$SQLSTATS`, `V$TEMP_SPACE_HEADER`, `V$SGA` and `V$PGASTAT` describe **the instance
  the session is connected to**. There is no `GV$` variant and no `INST_ID` projection, so a RAC
  database sampled through one service would report only whichever instance the connection landed
  on — and `NullPool` means a new connection per collection, so the instance can change between
  groups.
- `V$INSTANCE` describes the current instance only. `V$DATABASE` may return one row per instance;
  combined with the `CROSS JOIN`, that can make the identity statement return multiple rows, and
  `.one()` then fails (reported as a generic `connection_failed`). **Potential**, not tested.
- `BLOCKING_SESSION` is an instance-local SID; `BLOCKING_INSTANCE` is not selected, so a blocker on
  another instance cannot be represented. `blocking_pairs` would be incomplete or wrong.
- `host.cpu_percent` is **host** CPU. On a RAC node it describes that node, not the cluster; on a
  consolidation host it includes every instance.
- OraPulse's documented position is that RAC is not supported until implemented and tested. This
  section explains the mechanism by which it would break, not a workaround.

### 7.3 CDB and PDB

No statement filters or projects `CON_ID`, and the identity query does not report whether the
session is in the root or a PDB. Consequences, all **unverified** for lack of a live CDB test in
this session:

- **Identity.** All PDBs of a CDB share `DBID` and, in `V$DATABASE`, the container database's name
  when queried from the root. A target service that resolves to a PDB is identified by
  `SERVICE_NAME` and `INSTANCE_NAME`, not by a distinct database identity. Two PDBs registered as
  two OraPulse targets can therefore share a fingerprint component set; the fingerprint includes
  `database_name` and `instance_name`, so they will normally still differ — but a rename would
  look like a new "database".
- **Dynamic views.** Most `V$` views report instance-wide data from the root (for example
  `V$SYSTEM_WAIT_CLASS` CON_ID 0) and container-specific data when queried from a PDB. OraPulse
  will show whichever the connected container exposes, without saying which.
- **DBA_ views.** `DBA_TABLESPACE_USAGE_METRICS` and `DBA_TABLESPACES` are container-aware and
  normally show the current container's tablespaces.
- **`V$RESOURCE_LIMIT`** in a PDB reports PDB-level limits, which may differ from root limits that
  also constrain the session.
- **Practical consequence:** OraPulse can monitor a PDB through its own service, but it cannot tell
  the operator that it is doing so, cannot aggregate a CDB, and cannot distinguish PDB-level from
  instance-level CPU and wait figures. Section 8 lists the queries that would close this gap.

### 7.4 Privileges

| Capability | Objects |
|---|---|
| Identity | `V_$DATABASE`, `V_$INSTANCE`, `V_$VERSION` |
| Sessions | `V_$SESSION`, `V_$RESOURCE_LIMIT` |
| Workload | `V_$SYSSTAT`, `V_$OSSTAT` |
| Waits | `V_$SYSTEM_WAIT_CLASS` |
| Memory | `V_$SGA`, `V_$PGASTAT` |
| Storage | `DBA_TABLESPACE_USAGE_METRICS`, `DBA_TABLESPACES`, `V_$TEMP_SPACE_HEADER` |
| Top SQL | `V_$SQLSTATS` |

- `V$` in SQL is a synonym for the underlying `V_$` view; grants are on the `V_$` object (or via
  `SELECT_CATALOG_ROLE`, which covers the dynamic performance views and most `DBA_` catalog views).
  The project's practice is explicit, least-privilege grants documented in
  `docs/oracle-privileges.md`; OraPulse never issues a grant.
- A missing grant surfaces as `ORA-00942` or `ORA-01031`, classified as `view_unavailable` or
  `insufficient_privileges`. Because each part is isolated, only that capability degrades; the
  group's other parts still produce samples and the run is marked `partial`.
- The `DBA_` objects are the most likely to be missing on a least-privilege monitoring account and
  the most likely to require a DBA's explicit review.
- `SYSDBA` access exists in code only for local development, is restricted to the `SYS` user, and
  must be explicitly enabled; it is not needed by any statement above.
- No statement requires `V_$ACTIVE_SESSION_HISTORY`, `DBA_HIST_*`, or any Diagnostics/Tuning Pack
  feature.

### 7.5 Sampling, cumulative counters, and collection overhead

- **Counters vs gauges.** Five groups produce gauges (sessions, resource limits, memory, storage);
  three produce counters (workload statistics, host CPU ticks, wait time/counts, top SQL).
  Gauges are comparable values at a point in time; counters must be differenced. OraPulse stores
  raw counters with `value = NULL` and fills the derived rate into `value` after the run commits.
- **Counter regularity.** Rates assume the elapsed interval between two *consecutive* runs of the
  same group. Any backlog (backoff, lease loss, restarts, concurrency saturation) breaks the
  sequence; the service then treats the sample as a baseline instead of fabricating a rate over an
  unknown gap. This is correct but means a fleet under heavy scheduling pressure produces fewer
  rates than samples.
- **Restarts.** All cumulative counters reset. The identity fingerprint changes and the delta logic
  emits `instance_changed`/`counter_reset`, never a negative rate.
- **Resolution.** `V$SYSTEM_WAIT_CLASS` and `V$OSSTAT` are in centiseconds, top-SQL times in
  microseconds, and gauges in bytes or counts. The unit is stored on every sample
  (`unit`, `raw_unit`) and the API returns it; mixing them in one series is a bug, and the history
  service groups series by `(unit, dimension, kind)` precisely to prevent it.
- **Collection overhead.** At the defaults one target receives about 2,056 statements per hour.
  Most are cheap dictionary reads. The main costs are:
  - the **identity statement on every group run** (752 extra executions/hour) — cheap, but pure
    duplication of the identity group's own work;
  - `ORDER BY elapsed_time DESC` over `V$SQLSTATS`, which must consider every entry in the view —
    on a database with a very large number of SQL entries this is the most expensive statement in
    the set (**potential**, not measured);
  - `DBA_TABLESPACE_USAGE_METRICS` at 300 s — cheap at this cadence, potentially less so on
    databases with very many datafiles (**potential**).
- `stmtcachesize=0` avoids holding cursors on the target but means every statement is parsed per
  execution; at these rates the parse cost is negligible compared with the view access.
- Each collection uses a fresh connection (`NullPool`) inside a read-only transaction. The
  collector's own session is visible in `V$SESSION` and consumes a session slot while collecting.

### 7.6 Time and unit pitfalls

- OraPulse timestamps are UTC-naive in storage; interpretation must not assume local time. A
  target's own `STARTUP_TIME` is an Oracle `DATE` in the database time zone, and OraPulse does not
  convert it — it is used only as a fingerprint component.
- `DATE` has one-second resolution; `TIMESTAMP` (used for `sampled_at`) has more. Comparing a
  sample time to a target-side `DATE` will be off by fractions of a second, which matters only for
  sub-second correlations.
- `time_waited` is **centiseconds**, not seconds and not milliseconds; `elapsed_time`/`cpu_time`
  are **microseconds**; SGA/PGA/tablespace values are **bytes**. These three conventions differ
  between queries and are the most common source of misinterpretation in OraPulse reports.
- `TOTAL_WAITS` is a count of completed wait events, not of sessions or statements.
- `host.cpu_*` rates are summarised over all CPUs; dividing them by a CPU count gives per-CPU
  values, but the count is not collected.

---

## 8. Gaps and Potential Improvements

This section separates three kinds of statement: **missing data** (something OraPulse cannot answer
because no query collects it), **missing analysis** (the data is persisted but nothing computes the
result today), and **observations about the current implementation** (verified in source, without
a judgement about whether changing them is desirable).

### 8.1 Missing metrics

| Missing capability | Why it matters | Would need | Notes |
|---|---|---|---|
| Per-event system waits | "User I/O" does not say `db file sequential read` vs `direct path read` | `V$SYSTEM_EVENT` (`EVENT`, `TOTAL_WAITS`, `TIME_WAITED`, `WAIT_CLASS`) | Cheap view, same cumulative semantics; ~200 rows unfiltered, so a `WAIT_CLASS <> 'Idle'` filter and a top-N order are needed. |
| Per-session wait breakdown | Which session is burning time and on what | `V$SESSION_EVENT` or repeated `V$SESSION_WAIT` sampling | Sampling-based; not a counter that can be differenced per session reliably. |
| Instance/process CPU | Host CPU hides other instances on the same host | `V$SYSSTAT` CPU-used statistics (e.g. `CPU used by this session`, `CPU used by this call`) aggregated per instance | Also gives the DB-time numerator needed to compute DB time per second. |
| CPU count | Normalise CPU to per-core and size a host | `V$OSSTAT.NUM_CPUS`, `NUM_CPU_CORES`, or `V$PARAMETER cpu_count` | Two rows in a view already queried. |
| Memory targets | Any "memory utilisation %" | `V$PARAMETER` (`sga_target`, `pga_aggregate_target`, `memory_target`, `pga_aggregate_limit`) or the target row in `V$PGASTAT` | Without it, memory figures have no denominator. |
| Temp capacity | Temp usage percentage and alerting | `DBA_TEMP_FILES` (`bytes`, `maxbytes`, `autoextensible`) | `V$TEMP_SPACE_HEADER` gives usage only. |
| I/O latency and throughput | Distinguish "more I/O" from "slow I/O" | `V$FILESTAT`, `V$IOSTAT_FILE`, or `V$SYSMETRIC` I/O metrics | Platform/version sensitive; `V$IOSTAT_*` needs an I/O-capable platform. |
| Redo log configuration and switches | Explains Commit waits and redo pressure | `V$LOG`, `V$LOG_HISTORY`, `V$SYSSTAT` `redo synch time` | Small, cheap views. |
| Undo usage and retention | Separate undo growth from data growth | `V$UNDOSTAT`, `DBA_UNDO_EXTENTS` | `DBA_TABLESPACE_USAGE_METRICS` already covers undo size but not retention behaviour. |
| Segment/object growth | "Which table grew?" | `DBA_SEGMENTS` snapshots or `DBA_HIST_SEG_STAT` (not allowed: AWR) | Requires OraPulse-side snapshot diffing, not a single query. |
| Blocking detail | Cross-instance blockers, session identity | `SERIAL#`, `BLOCKING_INSTANCE`, `BLOCKING_SESSION_STATUS`, `LOGON_TIME` from `V$SESSION` | Columns are in a view already queried; adding them is a schema/API change. |
| Container/instance identity | CDB/PDB and RAC correctness | `CON_ID`/`CON_NAME`, `INST_ID` where applicable | Requires deciding the product stance first. |
| SQL execution history | Statements outside the top-N | `V$SQL` per-child rows, or hashed `SQL_ID` sets persisted over time | OraPulse stores only the cumulative top-N per run. |

### 8.2 Missing history and attribution

- **No Oracle-side history.** Nothing reads `DBA_HIST_*`, ASH, or AWR; that is a deliberate product
  constraint (no Diagnostics/Tuning Pack dependency). All history starts when OraPulse starts
  collecting, so a target registered today cannot be analysed for last month.
- **Cross-group attribution.** Samples from different groups carry different timestamps and no
  shared collection-run identity in the API. Comparing "wait spike at 10:07:15" with "CPU at
  10:07:20" requires joining on nearest time in the client, with the caveats of section 5.
- **Detail retention parity.** Scalar metrics and the session/tablespace/top-SQL detail tables are
  all pruned by the same `metrics_retention_days` cutoff, and a run row is deleted only when no
  sample references it. There is therefore no way to keep long history for capacity metrics while
  keeping short history for verbose details.
- **No derived-series persistence.** Percentages and ratios (tablespace %, CPU %, hit ratio,
  per-execution latency) are computed on read. That keeps storage small and avoids persisting
  derived data that could contradict the raw samples, but it also means every consumer must
  implement the same guards (positive denominator, valid quality) — and a bug in one consumer is
  invisible to the others.

### 8.3 Missing calculations (data already available)

1. **Current-cost top SQL ranking.** The API already returns `top_sql.*` rates; a ranking by rate
   instead of by cumulative value would answer "what is expensive now". No new query needed.
2. **Wait-share ranking.** Σ of `waits.time_waited` rates across classes gives both a share per
   class and the average number of waiting sessions; nothing computes it today.
3. **Cache-effectiveness ratio** with an activity floor, from `workload.logical_reads` and
   `workload.physical_reads`.
4. **Days-to-full** per tablespace from `storage.tablespace_used_bytes` history.
5. **Plan-regression detection** from `plan_hash_value` changes across `op_top_sql_samples`.
6. **Blocking recurrence** across session snapshots (fragile because `SERIAL#` is not collected, but
   possible at the `(blocking_session, sql_id)` level).
7. **Restart-aware segmentation** of every counter series in the UI — the `quality` field already
   supports it; the charts' gap handling is inferred, not quality-driven.
8. **Sustained-condition alerts** (e.g. "temp > X for 15 minutes") — the alert engine evaluates the
   latest run only; no rule uses a time window except blocking (`alert_blocking_seconds`).

### 8.4 Observations about the current implementation (verified in source)

| # | Observation | Location | Effect |
|---|---|---|---|
| 1 | The overflow guard cannot fire for bounded statements: the same value is bound into `FETCH FIRST` and passed to `fetchmany(limit + 1)`. | `oracle/collector.py:129-134` | Truncation by the bind is silent for session diagnostics, tablespaces, temp, and top SQL. The guard protects only unbounded parts. |
| 2 | The identity statement runs before every group in addition to its own group. | `oracle/collector.py:90-94` | 752 extra executions/hour per target at defaults; also means a missing identity grant marks every group `partial` even when its own parts succeed. |
| 3 | The waits statement has an internal `FETCH FIRST 20` while the client guard uses `collector_max_rows` (100). | `oracle/metrics.py:355` | The two bounds are not linked; a 21-row result would be silently truncated while the part reports `available`. Currently theoretical (13–14 classes). |
| 4 | A group's runs, capabilities, identity, samples and detail rows are committed in a single transaction; any exception rolls back and records a failed run. | `worker/service.py` (`collect_target_group`) | A detail-persistence defect discards samples that Oracle answered successfully, and a failed run also resets the counter baseline for the next interval. |
| 5 | `op_database_identities` defines `host_cpu_percent` and `host_cpu_source` columns that no code writes. | `models/collection.py` | Dead schema surface; derived CPU lives only in `op_metric_samples`. |
| 6 | `_MAX_GLOBAL = 16` but the validation message says "between 1 and 8". | `oracle/connections.py:162,181` | Misleading error text for an operator configuring concurrency. |
| 7 | `.one()` cardinality failures (`NoResultFound`, `MultipleResultsFound`) fall through to `connection_failed`. | `oracle/errors.py` | A RAC identity or a broken view is reported as a connection problem, which sends triage in the wrong direction. |
| 8 | `test_connection` classifies errors with a private vocabulary (`service_resolution`, `service_unavailable`, `listener_unavailable`) not present in `CollectionErrorCategory`. | `oracle/connections.py:426-439` | API consumers must not assume one enum across endpoints. |
| 9 | `sessions.utilization`/`sessions.limit` use the unit `sessions` for the `processes` dimension. | `oracle/metrics.py:547,562` | A consumer aggregating by unit would mix session and process counts. |
| 10 | The comment above `TOP_SQL_TEXT_QUERY` says `SUBSTR` truncates "the CLOB"; `V$SQLSTATS.SQL_TEXT` is `VARCHAR2(1000)` in 19c (`SQL_FULLTEXT` is the CLOB). | `oracle/metrics.py:404-406` | Documentation-only inaccuracy; the bound is correct. |
| 11 | `oracle/capabilities.py` (`probe_capabilities`, `update_capability_rows`, `health_query`) has no call site. | whole module | Capability probing exists only as a side effect of collection. |
| 12 | No statement projects `CON_ID` or `INST_ID`, and none filters on them. | all metric statements | CDB/PDB and RAC behaviour is undefined by construction (sections 7.2–7.3). |
| 13 | Session diagnostics omit `SERIAL#`, `BLOCKING_INSTANCE`, `BLOCKING_SESSION_STATUS`, and `LOGON_TIME`. | `oracle/metrics.py:315-319` | SID reuse and cross-instance blocking cannot be handled; snapshot-only chain analysis. |

None of these is an instruction to change code; they are recorded so that a future change is made
with the trade-offs visible.

### 8.5 Efficiency opportunities

- Cache or derive the identity once per collection cycle rather than per group, and reuse it across
  the groups due in that cycle (removes items 1–2 of the previous table at once).
- Replace the waits internal constant with the standard `:row_limit` bind so that all row-bounded
  statements share one mechanism and one guard.
- Persist detail rows in a separate transaction (or a savepoint) from scalar samples, so a detail
  write failure cannot discard metrics.
- Rank `V$SQLSTATS` by a cheaper predicate (e.g. `elapsed_time > :floor`) before ordering, if the
  view is large on production targets (**potential**; measure first).
- Consider selecting `NUM_CPUS` alongside the two CPU rows — one extra row from a view already read
  unlocks per-core normalisation.

### 8.6 Documentation drift (verified against source)

| Topic | `docs/metrics.md` / `docs/target-collection-queries.sql` state | Source (`core/config.py`, `oracle/*.py`) |
|---|---|---|
| Global target-connection limit | 8 | `_MAX_GLOBAL = 16` |
| `collector_concurrency` | 4 (range 1–8) | 12 (range 1–16) |
| `collector_max_rows` | 50 | 100 (1–200) |
| `collector_sql_max_rows` | 20 | 50 (1–100) |
| `collector_sql_text_max_chars` | 200 | 1000 (50–1000) |
| `CURRENT_UTILIZATION` type | described as "numeric text" | `NUMBER`; `LIMIT_VALUE` is the character column (`UNLIMITED` possible) |
| Tablespace capacity semantics | not stated | `TABLESPACE_SIZE` is the maximum possible size; the view covers permanent, temporary and undo tablespaces |
| Row-bound overflow protection | implied to detect truncation | cannot fire for bounded statements (8.4 #1) |

The source values are authoritative; this table exists so that the prose documentation can be
corrected deliberately. At the time of writing, several of the source values above come from an
uncommitted working-tree change that raised the committed defaults (concurrency 6 → 12 with bounds
1–8 → 1–16, `max_rows` 50 → 100, `sql_max_rows` 20 → 50, `sql_text_max_chars` 200 → 1000,
`_MAX_GLOBAL` 8 → 16). The drift may therefore partly resolve itself when that change is committed
and the prose documentation is updated to match.

---

## 9. Source Code Reference

Paths are relative to the repository root. Line counts are from the revision this document
describes; treat them as pointers, not as stable anchors.

### 9.1 Oracle adapter (the queries)

| File | Contents relevant to this document |
|---|---|
| `backend/src/orapulse/oracle/metrics.py` | `MetricGroup`; `MetricDefinition` / `METRIC_CATALOG` (26 keys); `MetricQuery` / `GROUP_QUERY_PARTS` (all twelve metric statements); `TOP_SQL_TEXT_QUERY`; `GROUP_QUERIES` / `CAPABILITY_QUERIES`; `IdentitySnapshot` / `identity_from_row`; `normalize_rows`; `normalize_resource_limits`; `MetricValue`. |
| `backend/src/orapulse/oracle/collector.py` | `OracleMetricCollector.collect` — identity preamble, per-part isolation, row bounds, overflow guard, special-cased `diagnostics`/`host_cpu`/`temporary`/`resource_limits` handling, retained detail rows, `success`/`partial` computation; `CollectedPart`, `TargetCollection`. |
| `backend/src/orapulse/oracle/deltas.py` | `derive_counter_rate` and the quality-state machine. |
| `backend/src/orapulse/oracle/errors.py` | `CapabilityStatus`, `CollectionErrorCategory`, `classify_oracle_error`. |
| `backend/src/orapulse/oracle/connections.py` | `TargetConnection`, `build_oracle_url`, `build_connect_args`, `TargetConnectionManager` (limits, read-only `begin` event, `collect_read_only`, `test_connection`, `_error_category`). |
| `backend/src/orapulse/oracle/capabilities.py` | `probe_capabilities`, `update_capability_rows`, `health_query` — present, unused. |

### 9.2 Collector worker (scheduling and persistence)

| File | Contents |
|---|---|
| `backend/src/orapulse/worker/service.py` | `collect_target_group`; `_counter_baselines`, `_counter_predecessor`, `apply_counter_baselines`; `_derive_host_cpu_percent`; `_persist_session_rows`, `_persist_tablespace_rows`, `_persist_top_sql_rows`. |
| `backend/src/orapulse/worker/repository.py` | `active_targets`, `due_groups`, `persist_collection` (status, capability upsert, identity upsert, catalog-filtered samples, backoff schedule). |
| `backend/src/orapulse/worker/scheduler.py` | Lease loop, poll, `_dispatch_due`, per-target exclusion, jitter, alert cadence. |
| `backend/src/orapulse/worker/alerts.py` | `evaluate_once` (collector-side alert entry point). |
| `backend/src/orapulse/models/collection.py` | Table definitions for lease, runs, schedules, metric samples, session/tablespace/top-SQL samples, capabilities, identities. |
| `backend/src/orapulse/core/config.py` | All `collector_*`, `metrics_retention_*`, `alert_*` settings and their validated ranges. |
| `backend/src/orapulse/core/freshness.py` | `stale_after(interval, jitter)`. |

### 9.3 Read paths and consumers

| File | Contents |
|---|---|
| `backend/src/orapulse/services/metrics.py` | `read_metric_history` (window/key/page validation, downsampling rules, series grouping), `cleanup_expired_storage`. |
| `backend/src/orapulse/repositories/metrics.py` | Bounded history filters and ordered retention deletes. |
| `backend/src/orapulse/schemas/metrics.py` | History limits: 30 days, 24 keys, 2,000 rows/pages. |
| `backend/src/orapulse/api/metrics.py` | History route (authenticated, Admin/Viewer scope). |
| `backend/src/orapulse/api/health.py` | `/health/live`, `/health/ready` (central `SELECT 1 FROM dual`). |
| `backend/src/orapulse/api/targets.py` | Target registry and `POST /{target_id}/test` (AUX-002). |
| `backend/src/orapulse/services/overview.py`, `repositories/overview.py`, `schemas/overview.py`, `api/overview.py` | Fleet overview, freshness classification, tile keys (`host.cpu_percent`, `sessions.active`, `workload.logical_reads`, `memory.sga_bytes`), 64-target cohort. |
| `backend/src/orapulse/services/diagnostics.py`, `repositories/diagnostics.py`, `schemas/diagnostics.py`, `api/diagnostics.py` | Run-pinned session/tablespace/top-SQL snapshots, blocking pairs, root blocker, sort token, capability propagation. |
| `backend/src/orapulse/services/alerts.py`, `repositories/alerts.py`, `api/alerts.py` | Six fixed rules, lifecycle, cooldown/hysteresis, acknowledgement, bounded listing. |

### 9.4 Frontend

| File | Contents |
|---|---|
| `frontend/src/features/metrics/DatabaseDashboardPage.tsx` | Dashboard keys, window selection, cadence-derived freshness. |
| `frontend/src/features/metrics/OperationalInsights.tsx` | Wait time, tablespace used/capacity, temp usage, top-SQL charts and detail tables. |
| `frontend/src/features/metrics/metricHistory.ts`, `useMetricHistory.ts` | Cursor merge, page/sample caps, series colouring. |
| `frontend/src/features/metrics/chartOptions.ts` | Palette, unit formatting, time axes. |
| `frontend/src/features/overview/*`, `frontend/src/features/alerts/*` | Overview tables/tiles and alert lifecycle UI. |

### 9.5 Project documentation used for verification

| File | Use |
|---|---|
| `docs/metrics.md` | Metric semantics, cadences, units, alert rules, capability behaviour (with the drift noted in 8.6). |
| `docs/oracle-privileges.md` | Fixed source views per capability; grant policy. |
| `docs/target-collection-queries.sql` | Operator-facing statement listing and grant checks. |
| `docs/data-model.md` | Storage model and indexes. |
| `docs/README.md`, `ai-docs/README.md` | Current status, invariants, maintainer maps. |
| `docs/architecture-decisions.md`, `docs/implementation-plan.md` | Decisions (ADRs) and verified checks. |

---

## 10. References

### 10.1 Oracle Database 19c documentation

All were consulted at `https://docs.oracle.com/en/database/oracle/oracle-database/19/refrn/`.
Behaviour quoted in this document is from these pages; anything not traceable to them is marked as
unverified or potential.

- Oracle Database Reference, 19c — table of contents: `index.html`
- `V$DATABASE`: `V-DATABASE.html`
- `V$INSTANCE`: `V-INSTANCE.html`
- `V$VERSION`: `V-VERSION.html`
- `V$SESSION`: `V-SESSION.html`
- `V$RESOURCE_LIMIT`: `V-RESOURCE_LIMIT.html`
- `V$SYSSTAT`: `V-SYSSTAT.html`
- `V$OSSTAT`: `V-OSSTAT.html`
- `V$SYSTEM_WAIT_CLASS`: `V-SYSTEM_WAIT_CLASS.html`
- `V$SGA`: `V-SGA.html`
- `V$PGASTAT`: `V-PGASTAT.html`
- `V$SQLSTATS`: `V-SQLSTATS.html`
- `V$TEMP_SPACE_HEADER`: `V-TEMP_SPACE_HEADER.html`
- `DBA_TABLESPACES`: `DBA_TABLESPACES.html`
- `DBA_TABLESPACE_USAGE_METRICS`: `DBA_TABLESPACE_USAGE_METRICS.html`
- Statistics descriptions (definitions of the five `V$SYSSTAT` names):
  `statistics-descriptions-2.html`

### 10.2 Client and project references

- python-oracledb documentation — connection `call_timeout`, `tcp_connect_timeout`, thin vs thick
  mode, `AUTH_MODE_SYSDBA`.
- SQLAlchemy 2.x documentation — `create_engine`, `NullPool`, connection events (`begin`).
- Project: `docs/metrics.md`, `docs/oracle-privileges.md`, `docs/target-collection-queries.sql`,
  `docs/data-model.md`, `docs/architecture-decisions.md`, `docs/implementation-plan.md`.

### 10.3 Verification status

| Item | Status |
|---|---|
| Every SQL statement executed against a monitored target is documented | verified by repository-wide search for `V$`/`V_$`/`GV$`/`DBA_`/`ALL_`/`DBA_HIST`/`AWR`/`ASH` identifiers and for all `execute(...)` call sites |
| SQL text matches source | verified line by line against `oracle/metrics.py` (reformatted only) |
| Column meanings, units, and view semantics | verified against the Oracle 19c pages above where cited |
| Runtime behaviour on a live target | **not verified in this session**; no target was contacted |
| RAC and CDB/PDB behaviour | **not verified**; documented as potential/undefined |
| Documentation drift (8.6) | verified against `core/config.py` and the prose docs in the repository |

