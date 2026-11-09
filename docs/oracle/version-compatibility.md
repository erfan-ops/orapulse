# Oracle Version Compatibility

## Verified environment (2026-11-09)

| Item | Status |
|---|---|
| Central application schema | Reachable; Alembic revision `0005_top_sql_details (head)`; `alembic check` no drift; 21 live `TIMESTAMP(6)` columns with no time-zone variant. |
| Oracle release | Operator-confirmed Oracle 19c services. Central and target connections used the python-oracledb thin driver in this environment. |
| Supplied targets | `dwn`, `developn`, `payment` passed read-only `SYS_CONTEXT` identity checks. |
| Collection smoke | A separate 75-second collector run completed 63 target/group results across 12 enabled targets with no failures. |
| Failure isolation | A probe target that rejected connections produced failed runs while the supplied targets continued collecting. |
| Opt-in live test | `tests/test_oracle_live.py` exists and is read-only; it was not enabled in the default suite and skips with an explicit reason. |

These checks prove the exercised paths in this environment. They do not prove every future target,
grant, column, or Oracle patch level. Treat each new deployment target as needing capability
verification.

## Supported baseline

- Single-instance Oracle targets. Each configured target is one instance/endpoint.
- Real-time dynamic performance and data-dictionary views only: `V$DATABASE`, `V$INSTANCE`,
  `V$VERSION`, `V$SESSION`, `V$RESOURCE_LIMIT`, `V$SYSSTAT`, `V$OSSTAT`, `V$SYSTEM_WAIT_CLASS`,
  `V$SGA`, `V$PGASTAT`, `DBA_TABLESPACE_USAGE_METRICS`, `DBA_TABLESPACES`, `V$TEMP_SPACE_HEADER`, and
  `V$SQLSTATS`.
- Oracle 19c-compatible application DDL: constrained `INTEGER` booleans (no native `BOOLEAN`),
  32-character hexadecimal identifiers, and plain `TIMESTAMP` (no time zone).
- python-oracledb in thin mode by default. Do not assume Thick mode or a local Oracle client unless
  the deployment explicitly provides one.
- Migration identity: the dedicated `orapulse` schema. Never SYS.

See [Privileges and grants](privileges.md) for the view-to-capability mapping and
[Monitoring metrics](monitoring-metrics.md) for units and derivations. The exact statements are in
[target collection queries](target-collection-queries.sql) and the full
[query reference](metrics-reference.md).

## Capability detection

Every fixed query has its own capability result. A target/query failure never discards successful
sibling observations. `oracle/errors.py` classifies conditions into safe categories without returning
driver text:

| Condition | Recorded category |
|---|---|
| `ORA-01017` | Authentication failure |
| `ORA-01031` | Insufficient privileges |
| `ORA-00904`, `ORA-00942`, `ORA-04043` | View/column unavailable |
| `ORA-00933`, `ORA-00936`, `ORA-00905` | Unsupported SQL/version behavior |
| `ORA-03113`, `ORA-03114`, `DPY-4011` | Connection lost |
| `ORA-12154`, `ORA-12514`, `ORA-12541`, `ORA-12543`, `ORA-12170`, `DPY-6005` | Network/service failure |
| `ORA-01013`, `ORA-03136`, `DPY-4010` | Query timeout/cancellation |

The latest status per `(target, capability)` is persisted, so the UI and diagnostics APIs can show a
missing view or privilege instead of an empty successful result. `V$RESOURCE_LIMIT.LIMIT_VALUE` is
text and may be `UNLIMITED`; non-numeric limits are skipped rather than fabricated.

## Version-specific behavior and limits

- Column sets differ across Oracle releases. Queries use the columns required by the documented
  metric contract; a missing column surfaces as `view_unavailable` (or another safe category) and
  must be investigated against that release.
- The collector does not probe every possible alternative column or reconstruct missing metrics from
  unrelated views. Unsupported data remains missing, not zero.
- Temporary tablespace usage depends on a corresponding permanent tablespace row for the same name;
  it is not a complete temp-space inventory.
- Host CPU requires both valid busy/idle counter rates; otherwise CPU percent is absent.
- Top SQL is a periodic sample of the current shared SQL area from `V$SQLSTATS`, not AWR/ASH
  history.
- The central `orapulse` account does not need target performance views and, in the verified
  environment, could not query `V$INSTANCE` (expected). Target view grants belong on the dedicated
  monitoring identity.

## RAC and multi-instance scope

RAC is **not implemented**. The collector uses single-instance views and does not collect `GV$`
views or add `INST_ID` dimensions. Do not describe a deployment as RAC-supported until a separately
designed and tested implementation exists.

## Licensing exclusions

The default implementation does not query AWR, ASH, `DBA_HIST_*`, `V$ACTIVE_SESSION_HISTORY`, or any
Diagnostics/Tuning Pack feature. It does not require those licenses. The opt-in
`ORAPULSE_COLLECTOR_SQL_TEXT_ENABLED` variant reads a bounded `SUBSTR(sql_text, 1, 1000)` from
`V$SQLSTATS`; it still never collects bind values. Any future licensed integration must be a separate,
explicitly documented decision.

## How to verify a new target

1. Register the target with a dedicated least-privilege monitoring account (or an explicitly enabled
   development SYS/SYSDBA account).
2. Run the Admin "test connection" action; it executes only a read-only identity query and returns a
   safe category.
3. Run the collector and inspect the target's per-group capability state in the overview/diagnostics.
4. For a specific missing group, run the read-only grant checks in
   [target collection queries](target-collection-queries.sql) with the Oracle administrator.
5. Record the Oracle release, grant set, and capability gaps. Do not grant broader roles or switch to
   SYS to make a view appear.
