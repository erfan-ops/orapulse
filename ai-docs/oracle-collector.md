# Oracle Collector

## Entry and scheduling

`orapulse-collector` (`cli.py:run_collector`) creates the central engine, a `TargetConnectionManager`,
and `worker.scheduler.CollectorScheduler`. It requires a central URL and target encryption key and
installs `SIGINT`, `SIGTERM`, and (Windows) `SIGBREAK` handlers. On shutdown it stops scheduling,
drains the bounded thread pool, releases the lease, and disposes engines.

The scheduler loop:

1. Acquire/renew the singleton lease in `op_collector_lease` (`worker/repository.py`). A standby
   waits without collecting; lease renewal happens at one third of the lease period.
2. Discover enabled targets in stable order (max 64) and compute due groups from
   `op_collection_schedules`.
3. Dispatch at most one active group per target with random jitter into a bounded executor. A target
   cannot have overlapping work in one process.
4. Persist run, schedule, identity/capability state, scalar samples, and bounded diagnostic rows in a
   transaction. Success resets failures; failure increments capped exponential backoff.
5. Evaluate alerts on `ORAPULSE_COLLECTOR_ALERT_INTERVAL_SECONDS` from persisted state only.

A failed group/target must never block siblings. `_harvest_completed` isolates future exceptions and
applies local backoff.

## Connection manager

`oracle/connections.py`:

- One lazily created engine per target fingerprint (host/port/service/user/ciphertext/auth mode),
  with `NullPool`, `pool_pre_ping`, `hide_parameters`, and `echo=False`.
- Global and per-target `BoundedSemaphore`s. Default per-target limit is 1; global is bounded (16
  max). A configuration change disposes the old engine after active leases drain.
- `build_oracle_url` uses `URL.create(...)`, so special characters are escaped and no credential-
  bearing string is logged.
- `build_connect_args` adds `tcp_connect_timeout`, `events=False`, `stmtcachesize=0`, and explicit
  `oracledb.AUTH_MODE_SYSDBA` only for SYS targets. It rejects SYS without SYSDBA and SYSDBA without
  SYS.
- An engine `connect` listener sets `call_timeout`; a `begin` listener runs
  `SET TRANSACTION READ ONLY` before queries.
- `test_connection` executes only the fixed `SYS_CONTEXT` identity query and returns safe metadata/
  category. `collect_read_only` validates row limits, leases capacity, and calls the typed collector.

SYSDBA policy: enabled only when `environment == development`,
`ORAPULSE_ALLOW_DEVELOPMENT_SYSDBA == true`, and the username is exactly `SYS`. It is rejected in
production and is not the recommended production monitoring identity.

## Fixed queries and normalization

- `oracle/metrics.py` defines the metric catalog, groups, row limits, and fixed `text()` statements.
  No user input becomes SQL. Only `:row_limit` binds are used for bounded list queries.
- `oracle/collector.py` executes each group's parts independently, fetches at most `limit + 1` rows,
  rejects overflow, normalizes rows, and records per-part capability results.
- `oracle/errors.py` maps ORA/DPY conditions to safe categories; raw driver text is never returned.
- `oracle/deltas.py` enforces counter validity: positive elapsed time, stable instance fingerprint,
  non-decreasing raw value. First observations are baselines; resets/restarts invalidate rates.
- Strings are length-bounded (`safe_text`), numbers/decimals normalized, and unknown metric keys
  ignored at persistence.

Groups and defaults: identity 30 s (`V$DATABASE`, `V$INSTANCE`, `V$VERSION`), sessions 15 s
(`V$SESSION`, `V$RESOURCE_LIMIT`), workload 20 s (`V$SYSSTAT`, `V$OSSTAT`), waits 45 s
(`V$SYSTEM_WAIT_CLASS`), memory 60 s (`V$SGA`, `V$PGASTAT`), storage 300 s
(`DBA_TABLESPACE_USAGE_METRICS`, `DBA_TABLESPACES`, `V$TEMP_SPACE_HEADER`), top SQL 60 s
(`V$SQLSTATS`). See [`../docs/oracle/monitoring-metrics.md`](../docs/oracle/monitoring-metrics.md)
for units/derivations and [`../docs/architecture/backend.md`](../docs/architecture/backend.md#collector-architecture)
for the loop.

## Capability model

Each fixed query part has a capability key (for example `sessions.diagnostics`,
`top_sql.top_sql`). Latest status/error category is persisted per `(target, capability)`. A partial
run keeps successful siblings. Possible statuses: `available`, `insufficient_privileges`,
`unsupported_version`, `view_unavailable`, `connection_failed`, `unavailable`.

Never convert a failed/denied query into a successful empty list or zero. Diagnostics APIs expose the
capability state so the UI can explain missing data.

## Persistence

`worker/repository.py` creates/finds the lease, schedules, runs, capabilities, identity, scalar
`samples`, and bounded session/tablespace/top-SQL summaries. `worker/service.py` orchestrates one
group and computes intervals. All timestamps are UTC-naive plain `TIMESTAMP`.

Run status: `success`, `partial` (some parts failed), `failed`. `metrics_count` counts persisted
scalars; diagnostic summaries are stored separately.

## SQL text and licensing

- Default: no SQL text, no bind values, no AWR/ASH/`DBA_HIST_*`, no Diagnostics/Tuning Pack.
- `ORAPULSE_COLLECTOR_SQL_TEXT_ENABLED=true` selects a bounded `SUBSTR(sql_text, 1, 1000)` from
  `V$SQLSTATS`; storage truncates to `ORAPULSE_COLLECTOR_SQL_TEXT_MAX_CHARS` (default 1,000). The
  frontend renders it as text. Bind values are never collected.
- Top SQL is a sampled view of the current shared SQL area, not historical AWR analysis.
- RAC/`GV$`/`INST_ID` is not implemented or claimed.

## Verification expectations

Offline tests use fake adapters and SQLite and never touch Oracle. The opt-in
`tests/test_oracle_live.py` runs a read-only identity query only when
`ORAPULSE_LIVE_ORACLE_DSN/USER/PASSWORD` are set. Live verification on 2026-11-09 exercised 12
targets, probe failure isolation, and history reads with the collector stopped; see
`../STEP_08_PROGRESS.md`. Do not treat a successful offline suite as proof of live view/column/grant
compatibility.
