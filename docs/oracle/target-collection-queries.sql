-- OraPulse: every SQL statement that can run on a monitored target database
-- ============================================================================
--
-- Purpose: privilege review. Give this file to the target database administrator
-- so the roles and privileges of the monitoring identity can be checked against
-- the exact statements OraPulse executes.
--
-- Source of truth (this file is documentation; changing it does not change the
-- application):
--   backend/src/orapulse/oracle/metrics.py       GROUP_QUERY_PARTS (collection groups)
--   backend/src/orapulse/oracle/connections.py   SET TRANSACTION READ ONLY; Admin connection test
--
-- Statements are copied from that source with only whitespace and line breaks
-- reformatted for reading; tokens, predicates, literals, and view names are
-- unchanged.
--
-- Execution context
-- -----------------
-- * OraPulse never builds target SQL from requests, target metadata, or user
--   input. There is no arbitrary-SQL route.
-- * Every target connection is opened by the bounded target connection manager.
--   A driver hook runs `SET TRANSACTION READ ONLY` (section 0) before any SELECT,
--   so all statements below execute inside an Oracle read-only transaction.
-- * Driver call timeout is 60,000 ms; TCP connect timeout is 30 s. At most one
--   connection per target and 16 across all targets.
-- * `:row_limit` is a numeric bind variable, never string concatenation:
--     - sessions.diagnostics, storage.tablespaces, storage.temporary use
--       ORAPULSE_COLLECTOR_MAX_ROWS   (default 100, allowed 1..200)
--     - top_sql.top_sql uses
--       ORAPULSE_COLLECTOR_SQL_MAX_ROWS (default 50, allowed 1..100)
--   The adapter fetches at most `row_limit + 1` rows and records an
--   `invalid_result` failure if more arrive.
-- * waits.classes has a fixed `FETCH FIRST 20 ROWS ONLY` (no bind variable).
-- * To run a statement manually in a plain SQL client, replace `:row_limit`
--   with an integer literal (for example 100). The application never does this.
-- * Oracle 19c syntax. No `DBA_HIST_*`, AWR, ASH, or `V$ACTIVE_SESSION_HISTORY`
--   access; no SQL text or bind capture; no RAC/`GV$` collection.
-- * Each group records its own capability outcome from the real query result, so
--   a missing grant on one view is reported for that query only and does not
--   discard successful sibling queries.
--
-- Nothing here performs DDL, DML, grants, session termination, or package calls
-- on the target. Do not execute this file as a batch script; review it with the
-- target DBA first.

-- ---------------------------------------------------------------------------
-- 0. Session bootstrap: runs on every target connection, before any SELECT
-- ---------------------------------------------------------------------------
-- Issued by the DBAPI hook when a target transaction begins
-- (backend/src/orapulse/oracle/connections.py). It is a transaction control
-- statement and needs no object privilege; the identity still needs
-- CREATE SESSION to log on.
SET TRANSACTION READ ONLY;

-- ---------------------------------------------------------------------------
-- 1. Admin "Test connection" (POST /api/v1/targets/{target_id}/test)
-- ---------------------------------------------------------------------------
-- Group: none. Source: USERENV context only; no fixed view or dictionary access.
-- Runs once per Admin test request, in the read-only transaction above.
SELECT SYS_CONTEXT('USERENV', 'DB_NAME'),
       SYS_CONTEXT('USERENV', 'SERVICE_NAME'),
       SYS_CONTEXT('USERENV', 'INSTANCE_NAME')
FROM dual;

-- ---------------------------------------------------------------------------
-- 2. Identity
-- ---------------------------------------------------------------------------
-- Group: identity (default cadence 30 s).
-- Also executed first, on every run of every other group, before that group's
-- own statements - so this grant is needed for all collection, not only for
-- the identity group.
-- Source views: V$DATABASE, V$INSTANCE, V$VERSION
-- Unbounded (the query returns one row).
SELECT d.dbid,
       d.name AS database_name,
       d.database_role,
       d.open_mode,
       (SELECT MAX(banner) FROM v$version WHERE banner LIKE 'Oracle%') AS oracle_version,
       i.startup_time,
       i.instance_name,
       i.instance_number,
       i.host_name
FROM v$database d
CROSS JOIN v$instance i;

-- ---------------------------------------------------------------------------
-- 3. Sessions
-- ---------------------------------------------------------------------------
-- Group: sessions (default cadence 15 s).
-- Source views: V$SESSION, V$RESOURCE_LIMIT

-- 3a. Session-state counts (summary). Unbounded aggregate.
SELECT CASE
           WHEN status = 'ACTIVE' THEN 'active'
           WHEN status = 'INACTIVE' THEN 'inactive'
           ELSE 'other'
       END AS state,
       COUNT(*) AS value
FROM v$session
WHERE type = 'USER'
GROUP BY CASE
             WHEN status = 'ACTIVE' THEN 'active'
             WHEN status = 'INACTIVE' THEN 'inactive'
             ELSE 'other'
         END;

-- 3b. Diagnostic sample (diagnostics). Bounded by :row_limit.
-- Returns active user sessions and any session blocking another; no SQL text
-- and no bind values, and no serial#. A small sample, not a full session list.
SELECT sid,
       username,
       status,
       program,
       machine,
       sql_id,
       event,
       wait_class,
       blocking_session,
       seconds_in_wait
FROM v$session
WHERE type = 'USER'
  AND (status = 'ACTIVE' OR blocking_session IS NOT NULL)
ORDER BY CASE WHEN blocking_session IS NOT NULL THEN 0 ELSE 1 END,
         seconds_in_wait DESC
FETCH FIRST :row_limit ROWS ONLY;

-- 3c. Session and process limits (resource_limits). Unbounded; the predicate
-- returns at most two rows. CURRENT_UTILIZATION is numeric text and LIMIT_VALUE
-- is text that may read `UNLIMITED`; a non-numeric or non-positive limit is
-- skipped, so the utilization rule never fabricates a percentage.
SELECT resource_name,
       current_utilization,
       limit_value
FROM v$resource_limit
WHERE resource_name IN ('sessions', 'processes');

-- ---------------------------------------------------------------------------
-- 4. Workload
-- ---------------------------------------------------------------------------
-- Group: workload (default cadence 20 s).
-- Source views: V$SYSSTAT, V$OSSTAT

-- 4a. Cumulative workload counters. Unbounded (allowlisted names only).
SELECT name, value
FROM v$sysstat
WHERE name IN ('session logical reads',
               'physical reads',
               'redo size',
               'user commits',
               'user rollbacks');

-- 4b. Host CPU timers. Unbounded. CPU percent is derived only when both
-- BUSY_TIME and IDLE_TIME return valid counter deltas.
SELECT stat_name AS name, value
FROM v$osstat
WHERE stat_name IN ('BUSY_TIME', 'IDLE_TIME');

-- ---------------------------------------------------------------------------
-- 5. Waits
-- ---------------------------------------------------------------------------
-- Group: waits (default cadence 45 s).
-- Source view: V$SYSTEM_WAIT_CLASS. Cumulative class counters, not AWR/ASH
-- history. Fixed top-20 by accumulated wait time; no bind variable.
-- ORDER BY uses the alias, not `SUM(time_waited)`: Oracle 19c rejects the
-- repeated group function in this statement with ORA-00935.
SELECT wait_class,
       SUM(time_waited) AS time_waited,
       SUM(total_waits) AS total_waits
FROM v$system_wait_class
WHERE wait_class <> 'Idle'
GROUP BY wait_class
ORDER BY time_waited DESC
FETCH FIRST 20 ROWS ONLY;

-- ---------------------------------------------------------------------------
-- 6. Memory
-- ---------------------------------------------------------------------------
-- Group: memory (default cadence 60 s).
-- Source views: V$SGA, V$PGASTAT
-- Unbounded (three rows at most).
SELECT 'sga_bytes' AS name, SUM(value) AS value
FROM v$sga
UNION ALL
SELECT name, value
FROM v$pgastat
WHERE name IN ('total PGA allocated', 'total PGA inuse');

-- ---------------------------------------------------------------------------
-- 7. Storage
-- ---------------------------------------------------------------------------
-- Group: storage (default cadence 300 s).
-- Source views: DBA_TABLESPACE_USAGE_METRICS, DBA_TABLESPACES,
-- V$TEMP_SPACE_HEADER
-- The DBA_% views are data-dictionary views, not fixed views, and may need a
-- separate privilege decision from the V$ views.

-- 7a. Permanent tablespace usage (tablespaces). Bounded by :row_limit.
-- used_space / tablespace_size are block counts; multiplied by the tablespace
-- block size to bytes.
SELECT m.tablespace_name,
       m.used_space * t.block_size AS used_bytes,
       m.tablespace_size * t.block_size AS capacity_bytes
FROM dba_tablespace_usage_metrics m
JOIN dba_tablespaces t
  ON t.tablespace_name = m.tablespace_name
ORDER BY m.tablespace_name
FETCH FIRST :row_limit ROWS ONLY;

-- 7b. Temporary space usage (temporary). Bounded by :row_limit.
SELECT tablespace_name,
       SUM(bytes_used) AS used_bytes
FROM v$temp_space_header
GROUP BY tablespace_name
ORDER BY tablespace_name
FETCH FIRST :row_limit ROWS ONLY;

-- ---------------------------------------------------------------------------
-- 8. Top SQL
-- ---------------------------------------------------------------------------
-- Group: top_sql (default cadence 60 s).
-- Source view: V$SQLSTATS
-- Bounded by :row_limit, which uses ORAPULSE_COLLECTOR_SQL_MAX_ROWS (default
-- 20, allowed 1..100), not ORAPULSE_COLLECTOR_MAX_ROWS.
-- SQL IDs, plan hash where available, and numeric counters only by default;
-- no SQL text and no bind values.
SELECT sql_id,
       plan_hash_value,
       elapsed_time,
       cpu_time,
       buffer_gets,
       executions
FROM v$sqlstats
WHERE executions > 0
ORDER BY elapsed_time DESC
FETCH FIRST :row_limit ROWS ONLY;

-- 8b. OPTIONAL bounded SQL text (default OFF). Runs instead of 8a only when
-- ORAPULSE_COLLECTOR_SQL_TEXT_ENABLED=true. SUBSTR bounds the CLOB to 1000
-- characters at the target; the collector then stores at most
-- ORAPULSE_COLLECTOR_SQL_TEXT_MAX_CHARS (default 1000, allowed 50..1000).
-- Bind values are never selected. Review this opt-in with the target
-- administrator because SQL text may contain literals or sensitive context.
-- SELECT sql_id,
--        plan_hash_value,
--        elapsed_time,
--        cpu_time,
--        buffer_gets,
--        executions,
--        SUBSTR(sql_text, 1, 1000) AS sql_text
-- FROM v$sqlstats
-- WHERE executions > 0
-- ORDER BY elapsed_time DESC
-- FETCH FIRST :row_limit ROWS ONLY;

-- ============================================================================
-- Privilege summary
-- ============================================================================
--
-- Fixed views are SYS-owned objects under their V_$ names (V$DATABASE is a
-- public synonym). Direct grants must target the V_$ object, for example
-- `GRANT SELECT ON v_$session TO <monitoring user>`. In many deployments these
-- are instead reached through a catalog role; whether a role or direct grants
-- are appropriate is a target-side policy decision. OraPulse never issues
-- grants and never switches to SYS as a workaround.
--
-- | Oracle object                    | Used by                                   |
-- |----------------------------------|-------------------------------------------|
-- | dual, SYS_CONTEXT USERENV        | Admin connection test                     |
-- | V$DATABASE                       | identity; first statement of every group  |
-- | V$INSTANCE                       | identity; first statement of every group  |
-- | V$VERSION                        | identity; first statement of every group  |
-- | V$SESSION                        | sessions.summary, sessions.diagnostics    |
-- | V$RESOURCE_LIMIT                 | sessions.resource_limits                  |
-- | V$SYSSTAT                        | workload.counters                         |
-- | V$OSSTAT                         | workload.host_cpu                         |
-- | V$SYSTEM_WAIT_CLASS              | waits.classes                             |
-- | V$SGA                            | memory.memory                             |
-- | V$PGASTAT                        | memory.memory                             |
-- | DBA_TABLESPACE_USAGE_METRICS     | storage.tablespaces                       |
-- | DBA_TABLESPACES                  | storage.tablespaces                       |
-- | V$TEMP_SPACE_HEADER              | storage.temporary                         |
-- | V$SQLSTATS                       | top_sql.top_sql                           |
--
-- Plus CREATE SESSION so the identity can log on.
--
-- No row-level filtering is used: a grant is needed for the whole view. Oracle
-- does not offer per-column SELECT for these checks in a way OraPulse relies
-- on, and OraPulse does not request any additional object privileges.
--
-- ============================================================================
-- Read-only checks the DBA can run (not executed by OraPulse)
-- ============================================================================
--
-- Run as the monitoring identity to see what it actually holds.
--
-- Direct object grants on the objects above:
--
-- SELECT table_name, privilege, grantor
-- FROM user_tab_privs
-- WHERE table_name IN ('V_$DATABASE',
--                      'V_$INSTANCE',
--                      'V_$VERSION',
--                      'V_$SESSION',
--                      'V_$RESOURCE_LIMIT',
--                      'V_$SYSSTAT',
--                      'V_$OSSTAT',
--                      'V_$SYSTEM_WAIT_CLASS',
--                      'V_$SGA',
--                      'V_$PGASTAT',
--                      'V_$TEMP_SPACE_HEADER',
--                      'V_$SQLSTATS',
--                      'DBA_TABLESPACE_USAGE_METRICS',
--                      'DBA_TABLESPACES')
-- ORDER BY table_name, privilege;
--
-- Granted roles:
--
-- SELECT granted_role, admin_option, default_role
-- FROM user_role_privs
-- ORDER BY granted_role;
--
-- Effective access check: if the monitoring identity can run each statement in
-- this file (with `:row_limit` replaced by a literal, for example 50), it has
-- everything the collector needs for the groups you intend to enable. A denied
-- statement appears in OraPulse as a per-query capability state
-- (`insufficient_privileges` or `view_unavailable` for that group part) rather
-- than as a silent zero.
