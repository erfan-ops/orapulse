# Monitoring Metrics and Collection

## Implemented scope

Step 3 implements a standalone collector for a single Oracle instance per target. It executes fixed, read-only `SELECT` statements and persists collection runs, schedules, latest capability state and identity, scalar metric samples, and bounded session, tablespace, and top-SQL summaries in the central OraPulse schema. Step 4 adds an authenticated, bounded metric-history API and explicit batched retention cleanup; the collector is still not started by FastAPI, and cleanup is not automatic. Step 6 adds an authenticated database-history dashboard, an Admin-only persisted fleet overview that reports per-collection-group freshness and recent failure categories, and bounded read-only session, tablespace, and top-SQL snapshot APIs; the dashboard renders metric history, session state, current tablespace utilization and history, and top-SQL rankings. Step 07 adds a collector-evaluated alert lifecycle over persisted central-store state, an authenticated alerts page and rule-configuration UI for Admins, blocker-to-waiter relationships in the bounded session sample, plan hashes, and an opt-in bounded SQL-text capture. Collector-process health and target-connecting diagnostic pages remain unavailable. On 2026-11-09 a separate 75-second collector run completed 63 target/group results across 12 enabled targets without failures, all three supplied targets passed read-only identity checks, and a failing probe target did not block healthy collection; see [the implementation plan](../implementation-plan.md) for exact evidence and remaining deployment-specific grant questions.

The collector creates a central-store lease before scheduling so separate collector processes do not collect concurrently. It discovers enabled targets in a stable order, limits discovery to 64 targets, submits bounded concurrent work, and allows at most one active group per target in one process. Defaults and hard bounds are listed below. Each target connection is manager-controlled, uses a read-only transaction, has a bounded call timeout, and runs only the collector's fixed SQL; target DDL/DML, grants, session termination, and arbitrary SQL are not supported.

Start the API and collector as separate processes from `backend` after configuring the central application schema and target-encryption key in the protected local environment:

```powershell
uv run orapulse-api
```

```powershell
uv run orapulse-collector
```

The collector exits with a configuration error if `ORAPULSE_DATABASE_URL` or `ORAPULSE_TARGET_ENCRYPTION_KEY` is absent. Apply reviewed migrations to the central schema using the dedicated `orapulse` schema identity only—never SYS. See [Oracle connections and privileges](privileges.md). Starting the command does not by itself prove a connection succeeded or that any target has the required grants.

## Collection groups and metric catalog

Intervals are configurable using the settings in the table. Every collected group also performs the fixed identity query, so the worker can associate observations with a stable instance fingerprint. The standalone `identity` group refreshes the persisted identity/capability state on its own cadence as well.

| Group / default interval | Metric keys and meaning | Source | Kind, units, and derivation |
|---|---|---|---|
| Identity / 30 s | Database ID/name, role, open mode, Oracle version, startup time, instance name/number, and host name, where returned. | `V$DATABASE`, `V$INSTANCE`, `V$VERSION` | Identity metadata, not a performance rate. A fingerprint based on database/instance/startup identity is used to reject rates across instance changes. |
| Sessions / 15 s | `sessions.total`, `sessions.active`, `sessions.inactive`, `sessions.other`; a bounded diagnostic sample also contains session ID (SID only; `serial#` is not collected), username, status, program, machine, SQL ID, event, wait class, blocker ID, and seconds in wait. | `V$SESSION`, `V$RESOURCE_LIMIT` | Session counts are gauges in sessions. Diagnostic rows are sampled for active user sessions or sessions with a blocker; they contain no SQL text or bind values. The same group records `sessions`/`processes` utilization and limit values from `V$RESOURCE_LIMIT`; text limits such as `UNLIMITED` are skipped rather than converted. |
| Workload / 20 s | `workload.logical_reads`, `workload.physical_reads`, `workload.redo_bytes`, `workload.user_commits`, `workload.user_rollbacks`; `host.cpu_busy_time_cs`, `host.cpu_idle_time_cs`, and derived `host.cpu_percent`. | `V$SYSSTAT`, `V$OSSTAT` | System statistics are cumulative counters (raw counts/bytes); rates are per second. Busy/idle raw values are centiseconds; their valid rates are centiseconds per second. CPU percent is calculated from the two valid busy/idle rates and is absent unless both are valid and their sum is positive. |
| Waits / 45 s | `waits.time_waited` and `waits.total_waits`, dimensioned by non-idle wait class. | `V$SYSTEM_WAIT_CLASS` | Cumulative wait-time counters (centiseconds) and wait-count counters; valid deltas are stored as per-second rates. |
| Memory / 60 s | `memory.sga_bytes`, `memory.pga_allocated_bytes`, `memory.pga_inuse_bytes`. | `V$SGA`, `V$PGASTAT` | Byte gauges. Allocated and in-use PGA remain separate observations; do not sum them as though independent memory pools. |
| Storage / 300 s | `storage.tablespace_used_bytes`, `storage.tablespace_capacity_bytes`, and `storage.temp_used_bytes`, dimensioned by tablespace name. | `DBA_TABLESPACE_USAGE_METRICS` joined to `DBA_TABLESPACES`; `V$TEMP_SPACE_HEADER` | Byte gauges. Used space and the view-reported capacity are block counts multiplied by block size. Temporary usage is recorded where a same-named tablespace has a corresponding permanent tablespace row; it is not a complete temp-space inventory API. A utilization percentage is not currently defined as a stored metric. |
| Top SQL / 60 s | `top_sql.elapsed_time_us`, `top_sql.cpu_time_us`, `top_sql.buffer_gets`, `top_sql.executions`, dimensioned by SQL ID. | `V$SQLSTATS` | Cumulative shared-pool counters (microseconds/counts); scalar samples retain raw values and derive rates only from valid same-SQL-ID samples. A separate bounded summary stores the observed raw counters, SQL ID, and `plan_hash_value` where the view returns one. SQL text is absent by default; `ORAPULSE_COLLECTOR_SQL_TEXT_ENABLED=true` adds a bounded `SUBSTR(sql_text, 1, 1000)` capture, stored truncated to `ORAPULSE_COLLECTOR_SQL_TEXT_MAX_CHARS` (default 1,000). This is periodic sampling of the current shared SQL area, not historical AWR analysis. |

The default jitter is 3 seconds. Collector worker concurrency defaults to 12 and is configurable from 1 to 16; target connection concurrency is bounded, with at most one connection per target and a global cap. Ordinary bounded-list collection defaults to 100 rows (`ORAPULSE_COLLECTOR_MAX_ROWS`, hard maximum 200) and top SQL to 50 rows (`ORAPULSE_COLLECTOR_SQL_MAX_ROWS`, hard maximum 100). Session, tablespace, and top-SQL list queries bind their row limit. Connection setup and database call timeouts are bounded by the connection manager (30 s connect, 60 s call) and the central store uses its own finite settings. Failed groups use capped exponential backoff (default base 15 seconds, maximum 900 seconds); another target or group can continue independently.

## Metric glossary and units

| Term | Meaning |
|---|---|
| **Metric key** | Fixed catalog identifier such as `host.cpu_percent` or `storage.tablespace_used_bytes`. Only catalog keys are accepted by history APIs. |
| **Dimension** | Optional bounded label identifying a series member: wait class, tablespace name, SQL ID, or blocked SID. Dimensions are not arbitrary user input. |
| **Gauge** | An instantaneous value that is meaningful on its own (sessions, bytes, percentages). Gauges are not differenced. |
| **Counter** | A cumulative Oracle statistic that only increases while the instance lives. Counters are stored raw and converted to a rate from valid consecutive samples. |
| **Raw value** | The source counter or gauge exactly as read, with its raw unit (for example centiseconds, bytes, microseconds, count). |
| **Derived value** | The display/analysis value. For counters this is a per-second rate; for gauges it equals the raw value where no conversion is needed. |
| **Baseline** | The first valid counter observation for an instance fingerprint. It has no rate and is stored with null derived value. |
| **Valid rate** | `(current_raw - previous_raw) / elapsed_seconds`, produced only when elapsed time is positive, the instance fingerprint matches, and the counter did not decrease. |
| **Instance fingerprint** | Restart-sensitive identity used to discard deltas across an instance restart or identity change. |
| **Quality** | Stored classification of an observation: observed, baseline, valid rate, reset, identity change, or unavailable. Clients must not treat null derived values as zero. |
| **Cadence / interval** | Configured seconds between attempts for a collection group. It describes the schedule, not the actual spacing of returned history points. |
| **Expected interval** | `expected_interval_seconds` in a history series, derived from the owning group's cadence and used by the UI to judge freshness. |
| **Freshness / stale** | A group is stale when its last success is older than `2 × interval + ceil(jitter) + 5` seconds. Targets aggregate group states without masking failures. |
| **Capability** | Per-fixed-query availability state: `available`, `insufficient_privileges`, `unsupported_version`, `view_unavailable`, `connection_failed`, or `unavailable`. |
| **Partial run** | A collection run where at least one fixed query failed but sibling observations succeeded. Successful siblings are still persisted. |
| **Unit conversions** | Session counts are counts; memory/storage are bytes; CPU busy/idle counters are centiseconds per second, and CPU percent is `100 × busy_rate / (busy_rate + idle_rate)` when both rates are valid and their sum is positive; wait time counters are centiseconds stored as per-second rates; top-SQL time counters are microseconds stored as per-second rates; redo is bytes. |

## Counter validity and unavailable data

A first observation is stored as a baseline, not presented as a valid rate. A rate is derived as `(current raw counter - previous raw counter) / elapsed seconds` only when elapsed time is positive, the instance fingerprint is stable, and the counter has not decreased. A restart, changed identity, reset, missing value, or invalid interval leaves the rate unavailable and updates/resets a baseline only where valid. Missing or unsupported metrics are not replaced with fabricated zeroes. Session aggregation's zero-valued state buckets represent the result of the explicit count query, not a substitute for an unavailable query.

Each fixed query has its own capability result. Insufficient privileges, missing views, unsupported SQL/version, connection errors, timeouts, invalid results, and overall availability are recorded using safe categories rather than raw driver messages. One optional query failure does not discard successful sibling queries. A group with at least one successful data query can still persist successful measurements while recording partial capability state.

Timestamps are persisted as plain SQL `TIMESTAMP` / SQLAlchemy `TIMESTAMP(timezone=False)` and normalized to UTC-naive values. Counter baseline and scheduling logic use these UTC-normalized instants.

## History API and retention

`GET /api/v1/databases/{database_id}/metrics` reads only persisted scalar samples from the central schema. An authenticated Admin or Viewer may read a registered target; unauthenticated requests are rejected. The query uses repeated `keys` parameters from the fixed metric catalog, offset-aware ISO-8601 `from` and `to` timestamps, optional `interval` in seconds, and optional `limit` (default 2,000). The range is inclusive and cannot exceed 30 days; requests accept up to 24 distinct keys and a 2,000-row maximum page. Invalid keys, duplicate keys, naive timestamps, oversized ranges or bounds, and malformed cursor pairs return validation errors. Passwords, credentials, raw Oracle diagnostics, and target connection data are not returned.

Pages are selected across all requested keys in descending `(sampled_at, sample_id)` order. When more rows remain, the response includes both `next_before` and `next_before_id`; supply both unchanged to fetch the next page. Points within each returned series are ordered ascending by UTC timestamp, encoded with `Z`. With `interval=0`, every row in the bounded page is returned. For a positive interval, buckets are fixed-width from the normalized `from` instant: each bucket retains its non-null minimum and maximum observations (or one latest non-null observation when they coincide), plus every null-valued sample so baseline/reset/unavailable gaps remain explicit. This does not interpolate gaps or fill outages with zeroes. Downsampling happens after page selection, preserves original values and units, and cannot emit more points than the page contained for that series. If downsampling is requested but more than one page of raw observations matches, the API returns `422` rather than downsampling only a partial range. Narrow the time range or raise `limit` up to 2,000 so the complete range fits one page; otherwise use `interval=0` with cursor pagination.

Every returned series includes `expected_interval_seconds`, derived from its collector group's configured cadence. It describes the collection schedule, not the observed spacing of returned points, which may be downsampled or sparse. Clients use it to derive freshness thresholds instead of hardcoded constants.

Retention settings are `ORAPULSE_METRICS_RETENTION_DAYS` (default 90; allowed 7–3,650 days) and `ORAPULSE_METRICS_RETENTION_BATCH_SIZE` (default 1,000; allowed 1–5,000 rows per table per call). No scheduled cleanup runs automatically. An Admin-only, CSRF-protected `DELETE /api/v1/databases/metrics/expired` performs one bounded pass across metric, session, tablespace and top-SQL samples, then removes up to one batch of expired collection runs only when no child samples remain. The response gives counts per table and configured retention age. Operators may repeat the request until counts are zero if older backlog remains. This cleanup only modifies OraPulse-owned central storage; it never writes to monitored targets.

## Fleet overview API

`GET /api/v1/overview` is an Admin-only, read-only snapshot built entirely from persisted central-store state. It does not contact monitored targets and does not infer collector-process health. Three populations are reported separately:

- `registered_targets` counts every registry row, including disabled targets that are never collected.
- `enabled_targets` counts registry rows with collection enabled.
- `included_targets` counts the enabled targets present in this response, capped at the 64-target collector cohort.
- `has_more_targets` is true when more enabled targets exist beyond that cohort.

The status counts (`healthy`, `degraded`, `unreachable`, `no_recent_success`, `stale`, `unavailable`) always sum to `included_targets`; targets outside the cohort are not assigned a status.

Each target reports `collection_groups` independently: latest persisted run status and safe error category, last success, next attempt, configured interval, consecutive failures, and the group's own status. Freshness uses the group's cadence—stale after `2 × interval + ceil(jitter) + 5` seconds—so a slow storage group is not judged by the sessions cadence. A target's status aggregates its groups without masking: any mix of healthy and non-healthy groups is `degraded`, while only an all-healthy target is `healthy`. Latest metric samples include persisted sample time and quality, so unavailable or baseline values are not shown as observed zeroes. `recent_failures` returns at most 10 runs and sets `has_more_failures`; error categories are restricted to the safe allowlist, and target credentials, ciphertext, or driver diagnostics are never returned.

## Alerts and rule evaluation

The standalone collector evaluates six fixed rules over persisted central-store state after collection cycles and on `ORAPULSE_COLLECTOR_ALERT_INTERVAL_SECONDS` (default 30 s). It reads stored runs, schedules, metric samples, tablespace samples, and session samples; evaluation never connects to a monitored target. The API process never starts an evaluator, so **if the collector is not running, alert state does not advance**. Alerts are informational and do not trigger remediation; no email, webhook, session kill, or target write is implemented.

| Rule key | Meaning | Threshold source |
|---|---|---|
| `target_unreachable` | A target's latest collection failures include network/connection categories and no group has succeeded since. | State based; not threshold configurable. |
| `collection_stale` | A group has not completed successfully within its own freshness window. | State based; unit is seconds. |
| `tablespace_usage` | Allocated tablespace usage percent crosses a warning or critical threshold, per tablespace. | `ORAPULSE_ALERT_TABLESPACE_WARNING_PERCENT` (80) / `..._CRITICAL_PERCENT` (90). |
| `session_utilization` | Session or process utilization from `V$RESOURCE_LIMIT` crosses a percentage threshold. | `ORAPULSE_ALERT_SESSION_WARNING_PERCENT` (80) / `..._CRITICAL_PERCENT` (90). |
| `host_cpu` | Persisted host CPU percent crosses a threshold. | `ORAPULSE_ALERT_CPU_WARNING_PERCENT` (75) / `..._CRITICAL_PERCENT` (90). |
| `blocking_session` | A sampled session has been blocked longer than the configured duration. | `ORAPULSE_ALERT_BLOCKING_SECONDS` (300). |

One alert row is kept per `(target, rule key, dimension)` fingerprint, where the dimension is the affected tablespace, limit name, or blocked SID as applicable. Active evaluations update `last_occurred_at` without adding events. Transition events are append-only and bounded: `opened`, `escalated`, `resolved`, `reopened`, and `acknowledged`. Restart or instance change is treated as a new baseline rather than an inferred recovery. `ORAPULSE_ALERT_COOLDOWN_SECONDS` (default 300) suppresses reopening immediately after resolution, and `ORAPULSE_ALERT_HYSTERESIS_PERCENT` (default 5) suppresses threshold chatter: percentage rules subtract that many points below the resolved band, second-based rules use 5% of the threshold (15 s for 300 s). Severity de-escalation is silent and does not emit an event.

Stopping the collector freezes alert state because evaluation runs only there. When collection resumes after a pause, each group's freshness window may already have expired, so a burst of `collection_stale` warnings can open (one per target/group fingerprint) and then resolve as the scheduler catches up. This is expected state-based behavior, not a duplicate-alert defect; use longer group intervals or a deployment that keeps the collector running continuously to avoid churn.

Per-target overrides are stored in `op_target_alert_rules`; rule definitions themselves are fixed in code. Any authenticated user can list alerts and read their bounded history. Acknowledgement and rule updates are Admin-only and CSRF-protected. Acknowledgement records an audit actor and does not suppress the condition. Alert events and resolved alerts are included in retention cleanup.

## Persisted diagnostic snapshots

`GET /api/v1/databases/{database_id}/sessions`, `/tablespaces`, `/tablespaces/history`, and `/top-sql` are Admin-only reads of already-persisted samples. They never connect to the monitored target, and the target must still exist in the registry (`404` otherwise).

- `sessions` and `tablespaces` return one bounded page (at most 200 rows) and record the original `sampled_at`, `run_id`, and `snapshot_count`. Continuation requests must repeat all three with an `offset`; this pins a page sequence to one immutable run so a newer snapshot cannot be spliced in. The session snapshot also returns `expected_interval_seconds` for the sessions cadence, `blocking_pairs` for waiter-to-blocker relationships found inside the same bounded snapshot (including a root SID obtained by following the recorded chain — cycles stop the walk — and a flag when the blocker itself is outside the sample), and `capability_status`/`capability_error` from the latest persisted capability state of the `sessions.diagnostics` query. A non-`available` status explains why source data is missing; it does not retry or fall back to another view.
- `top-sql` accepts only the fixed `sort_by` allowlist. The first page returns `next_sort_token`, an opaque base64url value binding the original sort field to the snapshot identity. Continuation requires that token; the route rejects a missing token, a changed `sort_by`, or a swapped run/timestamp with `422`. Rows contain SQL IDs, `plan_hash_value` when the source returned one, raw counters, and—only when SQL-text capture is enabled—bounded `sql_text`. Bind values are never collected. The response also carries `capability_status`/`capability_error` from the `top_sql.top_sql` capability state, using the same safe categories as collection so a missing view or privilege is visible instead of looking like an empty result.
- `tablespaces/history` is limited to a 30-day window and 2,000 points, and continues with the `after`/`after_id` cursor pair for ties.
- Retention cleanup can remove rows from a stored snapshot. A continuation whose run no longer matches, or whose row count differs from `snapshot_count`, returns `404` ("snapshot changed or expired") instead of silently returning partial data.

## Safety, licensing, and limitations

- Target SQL is fixed in `backend/src/orapulse/oracle/metrics.py`; it is not constructed from request or target-provided SQL. The connection manager starts Oracle transactions in read-only mode.
- The base collector does not query `DBA_HIST_*`, AWR, ASH, `V$ACTIVE_SESSION_HISTORY`, SQL text, or bind values, and does not rely on Diagnostic/Tuning Pack history. The single exception is the explicit opt-in `ORAPULSE_COLLECTOR_SQL_TEXT_ENABLED` top-SQL variant, which reads a bounded `sql_text` substring and still never collects bind values.
- Session and SQL summaries are bounded. SQL IDs and session metadata can still be operationally sensitive; restrict access to the OraPulse central schema and its backups.
- The current scope is single-instance. RAC/`GV$` collection and `INST_ID` dimensions are not implemented or claimed.
- The initial dashboard is Admin/Viewer authenticated at the history API; only Admins can discover/select/compare registry targets because target listing is Admin-only. Viewer routes accept a known database ID without target discovery. The shell clears target/history cached values, selected target and comparison state across sign-out, principal, or role changes, and an expired-session transition suppresses comparison requests before Viewer history continues.
- Metric history can be read through the bounded API and displayed on the authenticated database detail route (`/databases/{database_id}`). The dashboard supports 15-minute, 1-hour, and 6-hour windows; it fetches raw observations in cursor pages of up to 2,000 rows, with a hard five-page/10,000-sample cap per target/request. If complete history exceeds that cap or pagination is inconsistent, it reports an error rather than presenting partial results. Longer ranges remain disabled until safe complete-window backend aggregation is available. Comparisons are capped at three total targets: one selected database and up to two comparisons. Only the first three stable, sorted registered target IDs have palette slots; comparison candidates must be enabled and palette-eligible. Colors do not cycle, and an unsupported primary appears by itself. On registry failure, only the selected database history is requested. A failed comparison target suppresses partial comparison charts. The dashboard charts persisted CPU, active-session, separate SGA/PGA gauges, and one selectable workload rate; numeric Decimal display strings are normalized at the API boundary, raw counter strings remain lossless, null counter baselines/resets stay as gaps, and freshness is cadence-derived rather than fixed: each chart threshold is two expected collection intervals plus a 10-second margin, using the slowest cadence among the targets and dimensions actually selected. A selected target with no sample in the window counts as stale, so a fresh dimension cannot hide a missing one. Collection-gap markers are inferred from the selected series' cadence and are visual aids only, not persisted failed-collection events. Refresh advances the relative window to the current minute, or explicitly refetches if its minute bucket is unchanged. The database-history dashboard presents persisted tablespace, session-snapshot (with blocker relationships and server-pinned pages), and top-SQL observations plus an optional bounded SQL-text table for Admins; alerts are available at `/alerts` for every authenticated user, and the overview shows a persisted alert summary. Live target health and collector-process status remain unavailable; use the Admin fleet overview for persisted collection status. Retention cleanup is explicitly invoked by an Admin and is not scheduled automatically, so operators must plan central-schema capacity and invoke cleanup as part of their operations process.
- Exact view availability, source semantics, column compatibility, licensing and minimum direct grants depend on the Oracle release and deployment configuration. No grants are issued automatically. Review the views listed in [Oracle connections and privileges](privileges.md) with the Oracle administrator; do not switch to SYS or grant privileges as a workaround.

## Offline verification

Run from `backend`:

```powershell
uv run --no-sync ruff check .
uv run --no-sync ruff format --check .
uv run --no-sync ty check src tests
uv run --no-sync pytest tests/test_oracle_collection.py tests/test_worker_collection.py tests/test_metric_history.py tests/test_migrations.py
uv run --no-sync pytest
uv lock --offline --check
```

The collector, scheduler, persistence, history API, paging/downsampling, bounded retention cleanup, and Oracle 19c migration DDL are covered with fake adapters, SQLite, and offline tests. These checks do not connect to Oracle, apply migrations, verify live schema privileges, or establish that the documented sources are available on a particular target. See [the implementation plan](../implementation-plan.md) for the latest exact check outcomes and remaining phase gates.
