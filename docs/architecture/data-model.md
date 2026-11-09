# Data Model and Migrations

## Central-store boundary

OraPulse-owned state is persisted in the central Oracle application schema through SQLAlchemy models and Alembic migrations. Monitored Oracle databases are read-only sources; the collector never creates objects or writes application records on a target. Persisted timestamps use plain `TIMESTAMP` / SQLAlchemy `TIMESTAMP(timezone=False)` and an explicit UTC-naive convention.

Phase 2 introduced authentication/session and target-registry tables. Step 3 adds the collection schema in revision `0002_metric_collection`; Step 4 adds history and retention access-path indexes in `0003_history_retention`; Step 07 adds alert state in `0004_alerts` and plan-hash/optional-text columns in `0005_top_sql_details`. On 2026-11-09 `alembic current` reported `0005_top_sql_details (head)`, `alembic check` found no metadata drift, and a live data-dictionary query confirmed 21 plain `TIMESTAMP(6)` columns with no time-zone variant. No migration was applied by that verification pass.

| Table | Purpose and bounded data |
|---|---|
| `op_collector_lease` | Singleton named lease with owner and expiry, preventing duplicate active collector ownership. |
| `op_collection_runs` | One row per target/group attempt, including start/end, duration, status, safe error category, and sample count. |
| `op_collection_schedules` | Next attempt, last success, and consecutive failure count per target/group. |
| `op_metric_samples` | Scalar metric observations with key, optional dimension, kind, derived value, raw value, units, source, quality, instance fingerprint, and timestamp. A baseline or invalid counter rate has a null derived value, not a fabricated zero. |
| `op_session_samples` | Bounded session/blocker metadata: SID (no `serial#`), username/status/program/machine, SQL ID, event/wait class, blocker SID, and wait seconds. No SQL text or binds. |
| `op_tablespace_samples` | Bounded tablespace used/capacity bytes and optional observed temporary-used bytes. See [metric collection limitations](../oracle/monitoring-metrics.md#safety-licensing-and-limitations). |
| `op_top_sql_samples` | Bounded shared-pool SQL ID, optional `plan_hash_value`, and numeric elapsed/CPU/buffer-get/execution counters. `sql_text` is null unless bounded SQL-text capture is explicitly enabled; bind values are excluded. |
| `op_alerts` | One row per target, fixed rule key, and affected dimension fingerprint, with severity, active/resolved state, observed/threshold values, occurrence/resolution times, and optional acknowledgement actor/time. |
| `op_alert_events` | Append-only bounded transition history: `opened`, `escalated`, `resolved`, `reopened`, or `acknowledged`, with safe values and no raw Oracle diagnostics or SQL text. |
| `op_target_alert_rules` | Optional per-target override of a fixed rule's enablement and warning/critical thresholds; absence means the fleet default applies. |
| `op_target_capabilities` | Latest status, safe error category, and check time for each fixed collector capability. |
| `op_database_identities` | Latest safe database/instance metadata, a restart-sensitive instance fingerprint, last-seen timestamp, and reserved host CPU summary columns. |

Collection sample/run/schedule/capability/identity records reference registered targets; per-run observations reference their collection run. Migration indexes support target/group run lookup, target/metric/time and target/metric/dimension/time history lookup, sampled-time retention batches, run-to-sample joins, target/time diagnostic queries, blocker lookup, and next-attempt scheduling. Target deletion cascades to related collection records under the schema's foreign keys; treat it as a destructive removal of that target's stored samples as well as its registry entry.

## Counter and time semantics

- `MetricSample.value` is a gauge value or a derived per-second counter rate where a valid prior observation exists. `raw_value` retains the source counter snapshot. Both retain their raw/derived units and source.
- The first valid counter observation is marked as a baseline. Rates require a positive elapsed interval, stable instance fingerprint, and non-decreasing raw counter; restart, reset, missing input, or invalid interval does not yield a rate.
- `quality` distinguishes observed, baseline, valid-rate, reset, identity-change, and unavailable states as applicable. Unsupported measurements remain absent/null and capability state records why a fixed query failed.
- Dimensions are bounded strings (for example wait class, tablespace name, or SQL ID), not arbitrary labels or SQL payloads.
- Every persisted instant is normalized to UTC-naive immediately before writing. Treat a loaded plain `TIMESTAMP` value as UTC and attach UTC only at API/display boundaries.

## Migration verification and operational status

The collection, history/retention, and Step 07 alert/detail migrations are tested by generating Alembic upgrade SQL offline with the Oracle dialect and asserting the table set, query/retention indexes, revision chain, and plain timestamp/no-BOOLEAN constraints. On 2026-11-09 a read-only live check reported `alembic current` = `0005_top_sql_details (head)`, `alembic check` = no drift, and 21 plain `TIMESTAMP(6)` columns; that pass did not apply or downgrade a migration and does not prove every deployment privilege. Offline tests remain the source-level contract; live schema state can differ by deployment.

To inspect the generated SQL from `backend` without connecting:

```powershell
uv run alembic upgrade head --sql
```

For any deployment, back up the central schema, review the exact SQL and privileges, and use only the dedicated `orapulse` schema identity when an authorized operator applies it. Never use SYS or issue grants automatically. See [Oracle connections and privileges](../oracle/privileges.md).

## History reads and retention

Step 4 implements authenticated metric-history reads and an explicit Admin/CSRF-protected cleanup operation. `GET /api/v1/databases/{database_id}/metrics` returns catalog-approved metric series from the central schema. Queries require offset-aware timestamps, permit at most a 30-day inclusive window and 24 distinct metric keys, and return no more than 2,000 samples per page. A timestamp-plus-sample-ID cursor provides deterministic pagination. Positive-interval downsampling is applied only when all matching observations fit one page; if more observations remain, the API rejects the request rather than returning partial-range extrema. Retention is configured by `ORAPULSE_METRICS_RETENTION_DAYS` (default 90; 7–3,650 days) and `ORAPULSE_METRICS_RETENTION_BATCH_SIZE` (default 1,000; 1–5,000 rows per table and invocation).

No cleanup runs automatically. An Admin can request one bounded pass with `DELETE /api/v1/databases/metrics/expired`; it removes expired rows from each metric, session, tablespace, and top-SQL sample table, then deletes only old collection runs with no remaining child samples. Alert events and resolved alerts are removed by the separate Admin/CSRF-protected `DELETE /api/v1/alerts/expired` pass. Repeat as needed to drain a backlog and review the per-table counts. This affects only the central OraPulse schema, never monitored targets. See [metrics and collection](../oracle/monitoring-metrics.md#history-api-and-retention) for paging, downsampling, and alert-evaluation details.
