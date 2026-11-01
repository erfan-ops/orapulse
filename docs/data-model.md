# Data Model and Migrations

## Central-store boundary

OraPulse-owned state is persisted in the central Oracle application schema through SQLAlchemy models and Alembic migrations. Monitored Oracle databases are read-only sources; the collector never creates objects or writes application records on a target. Persisted timestamps use plain `TIMESTAMP` / SQLAlchemy `TIMESTAMP(timezone=False)` and an explicit UTC-naive convention.

Phase 2 introduced authentication/session and target-registry tables. Step 3 adds the collection schema in revision `0002_metric_collection`:

| Table | Purpose and bounded data |
|---|---|
| `op_collector_lease` | Singleton named lease with owner and expiry, preventing duplicate active collector ownership. |
| `op_collection_runs` | One row per target/group attempt, including start/end, duration, status, safe error category, and sample count. |
| `op_collection_schedules` | Next attempt, last success, and consecutive failure count per target/group. |
| `op_metric_samples` | Scalar metric observations with key, optional dimension, kind, derived value, raw value, units, source, quality, instance fingerprint, and timestamp. A baseline or invalid counter rate has a null derived value, not a fabricated zero. |
| `op_session_samples` | Bounded session/blocker metadata: SID, username/status/program/machine, SQL ID, event/wait class, blocker SID, and wait seconds. No SQL text or binds. |
| `op_tablespace_samples` | Bounded tablespace used/capacity bytes and optional observed temporary-used bytes. See [metric collection limitations](metrics.md#safety-licensing-and-limitations). |
| `op_top_sql_samples` | Bounded shared-pool SQL ID and numeric elapsed/CPU/buffer-get/execution counters. SQL text and bind values are excluded. |
| `op_target_capabilities` | Latest status, safe error category, and check time for each fixed collector capability. |
| `op_database_identities` | Latest safe database/instance metadata, a restart-sensitive instance fingerprint, last-seen timestamp, and reserved host CPU summary columns. |

Collection sample/run/schedule/capability/identity records reference registered targets; per-run observations reference their collection run. Migration indexes support target/group run lookup, target/metric/dimension/time sample lookup, run-to-sample joins, target/time diagnostic queries, blocker lookup, and next-attempt scheduling. Target deletion cascades to related collection records under the schema's foreign keys; treat it as a destructive removal of that target's stored samples as well as its registry entry.

## Counter and time semantics

- `MetricSample.value` is a gauge value or a derived per-second counter rate where a valid prior observation exists. `raw_value` retains the source counter snapshot. Both retain their raw/derived units and source.
- The first valid counter observation is marked as a baseline. Rates require a positive elapsed interval, stable instance fingerprint, and non-decreasing raw counter; restart, reset, missing input, or invalid interval does not yield a rate.
- `quality` distinguishes observed, baseline, valid-rate, reset, identity-change, and unavailable states as applicable. Unsupported measurements remain absent/null and capability state records why a fixed query failed.
- Dimensions are bounded strings (for example wait class, tablespace name, or SQL ID), not arbitrary labels or SQL payloads.
- Every persisted instant is normalized to UTC-naive immediately before writing. Treat a loaded plain `TIMESTAMP` value as UTC and attach UTC only at API/display boundaries.

## Migration verification and operational status

The collection migration is tested by generating Alembic upgrade SQL offline with the Oracle dialect and asserting the collection table set, key indexes, version, and plain timestamp/no-BOOLEAN constraints. This test does not connect to Oracle or prove that a deployed schema contains the revision. The operator previously reported reviewing and applying the Phase 2 security/registry migration (`0001_security_registry`); this session did not apply `0002_metric_collection` or query the live central schema. The deployed revision and privileges for the collection migration are therefore unverified here.

To inspect the generated SQL from `backend` without connecting:

```powershell
uv run alembic upgrade head --sql
```

For any deployment, back up the central schema, review the exact SQL and privileges, and use only the dedicated `orapulse` schema identity when an authorized operator applies it. Never use SYS or issue grants automatically. See [Oracle connections and privileges](oracle-privileges.md).

## Not yet implemented

Step 3 writes bounded observations centrally, but historical read repositories/services, metrics/history API routes, pagination/downsampling, retention policy and cleanup are Step 4 or later. Until those features land, there is no supported application API for querying these tables, and no automatic retention cleanup. Estimate storage and define an approved retention/backup policy before leaving collection enabled long term.
