# Oracle Data Dictionary and Performance Views Reference

A practical, source-based guide to the Oracle data dictionary, dynamic performance views, historical performance repository, and the SQL patterns used to turn their raw counters into diagnostic information.

---

## Table of Contents

1. [Introduction](#1-introduction)
2. [Oracle Dictionary and View Architecture](#2-oracle-dictionary-and-view-architecture)
3. [View Families and Their Differences](#3-view-families-and-their-differences)
4. [Instance and Database Information Views](#4-instance-and-database-information-views)
5. [System Statistics and Workload Views](#5-system-statistics-and-workload-views)
6. [Session and Process Views](#6-session-and-process-views)
7. [SQL and Execution Statistics Views](#7-sql-and-execution-statistics-views)
8. [Memory and Resource Views](#8-memory-and-resource-views)
9. [I/O and Storage Views](#9-io-and-storage-views)
10. [Tablespace and Segment Views](#10-tablespace-and-segment-views)
11. [Redo, Undo, and Transaction Views](#11-redo-undo-and-transaction-views)
12. [Wait Events and Contention Views](#12-wait-events-and-contention-views)
13. [Background Processes and Job Views](#13-background-processes-and-job-views)
14. [Historical Performance Views and AWR](#14-historical-performance-views-and-awr)
15. [Important Relationships and Join Patterns](#15-important-relationships-and-join-patterns)
16. [Metric Calculation Patterns](#16-metric-calculation-patterns)
17. [Oracle Architecture Relevant to Performance Monitoring](#17-oracle-architecture-relevant-to-performance-monitoring)
18. [Privileges and Access Requirements](#18-privileges-and-access-requirements)
19. [Version and Configuration Compatibility](#19-version-and-configuration-compatibility)
20. [Practical Monitoring and Diagnostic Scenarios](#20-practical-monitoring-and-diagnostic-scenarios)
21. [Additional Useful Views Worth Exploring](#21-additional-useful-views-worth-exploring)
22. [References](#22-references)

---

## 1. Introduction

### 1.1 Purpose

Oracle Database exposes an unusually large amount of information about itself. The same fact—how much CPU a statement consumed, which session is blocking another, how full a tablespace is, why a log switch is slow—is often available from several different views at different levels of aggregation and with different retention characteristics.

This document explains:

- how Oracle's dictionary and performance-view families are structured;
- what each important view contains and how its columns are measured;
- how views relate to one another and how to join them correctly;
- how to convert cumulative counters into rates, ratios, and per-transaction metrics;
- what the numbers mean in the context of Oracle's memory, process, I/O, undo, redo, and wait-event architecture;
- which privileges and licenses are required to read and use the information;
- how to investigate common production problems with executable SQL.

It is written for Oracle DBAs, backend developers, performance engineers, and developers of monitoring systems. It is an independent Oracle reference and does not describe any particular application's schema, queries, or monitoring design.

### 1.2 Scope and baseline

Unless stated otherwise:

- The baseline is **Oracle Database 19c** (19.x), with notes for **21c** and **23ai** where behavior or availability differs.
- Column data types are the documented types for 19c. Oracle sometimes widens identifier columns (for example, the 12.2 change from 30-byte to 128-byte names) or adds columns in later releases. **Always verify the exact definition in your database** before relying on a column in production code:

```sql
-- SQL*Plus
DESCRIBE v$session
DESCRIBE dba_hist_sqlstat

-- SQL (works from any client)
SELECT column_name, data_type, data_length, data_precision, data_scale, nullable
FROM   dba_tab_columns
WHERE  owner = 'SYS'
AND    table_name = 'V_$SESSION'      -- the underlying view of the V$SESSION synonym
ORDER  BY column_id;
```

- The important-column tables in this document are **selective**. Views such as `V$SESSION`, `V$SQL`, and `DBA_HIST_SQLSTAT` have dozens or hundreds of columns; only columns with routine diagnostic value are listed. A view's full column list is in the Oracle Database Reference for your release.
- Sizes are in bytes unless a column name or description states otherwise. Times are in the unit documented for that specific column—Oracle is not consistent across views: some columns are in hundredths of a second, some in microseconds, some in seconds, and some in milliseconds.
- SQL examples use bind variables (`:snap_id`, `:sql_id`) where the value would come from a monitoring tool, and SQL*Plus substitution variables (`&snap_id`) where an interactive DBA would type a value. Both are shown only where the distinction matters.
- `FETCH FIRST n ROWS ONLY` requires Oracle 12c or later. For 11g, replace it with a `ROWNUM` wrapper.
- Licensing statements are based on the 19c *Oracle Database Licensing Information User Manual*. **A privilege is not a license.** The fact that a user can `SELECT` from a view does not mean the organization is licensed to use the feature that populates or consumes it.

### 1.3 How to use this document

- Read Sections 2–3 to understand what kind of object you are querying.
- Use Sections 4–13 as a view-by-view reference.
- Use Section 14 for AWR, ASH, ADDM, and historical data.
- Use Section 15 when writing joins, and Section 16 when converting counters into metrics.
- Use Section 17 for the architectural meaning behind the columns.
- Use Sections 18–19 before granting access or building cross-version tooling.
- Use Section 20 as a recipe book for common investigations.

---

## 2. Oracle Dictionary and View Architecture

### 2.1 The layers of metadata

Oracle metadata is exposed through several distinct layers. Confusing them is a common source of both incorrect SQL and incorrect licensing assumptions.

```
DDL / runtime activity
        │
        ▼
Base dictionary tables  (OBJ$, TAB$, COL$, USER$, SEG$, ...)   ── stored in SYSTEM/SYSAUX
        │
        ├── Static dictionary views (USER_*, ALL_*, DBA_*, CDB_*)
        │
        ▼
Fixed tables / X$ structures  (in the SGA, memory-mapped)       ── instance state and counters
        │
        ├── V_$ / GV_$ views  (SYS-owned views over X$)
        │       │
        │       └── V$ / GV$ public synonyms
        │
        ├── V$ACTIVE_SESSION_HISTORY, V$SQL_MONITOR, ...           (special-purpose dynamic views)
        │
        ▼
AWR repository tables (WRH$ / WRM$ / WRI$ in SYSAUX)
        │
        └── DBA_HIST_* views  (historical, persistent, retained according to AWR settings)
```

There is also a separate **advisor repository** (task, finding, recommendation, and action tables) exposed through `DBA_ADVISOR_*` views, and a set of **PL/SQL packages** (`DBMS_WORKLOAD_REPOSITORY`, `DBMS_ADDM`, `DBMS_SQLTUNE`, `DBMS_STATS`, and others) that create, manage, or consume the data.

### 2.2 Static data dictionary views

Static dictionary views are SQL views over the base dictionary tables. They describe objects and configuration: tables, indexes, columns, constraints, users, privileges, tablespaces, data files, and so on.

Key properties:

- They are **persistent**. A row exists because an object exists, not because the instance is running.
- They are **transactionally consistent** with DDL. A committed `CREATE TABLE` is visible to other sessions.
- They are owned by `SYS` and are generally defined with `CREATE OR REPLACE VIEW`.
- They are protected by ordinary object privileges and by roles such as `SELECT_CATALOG_ROLE`.
- Reading them may access the **data dictionary cache** (row cache), `V$ROWCACHE`, because the underlying base tables are cached in the shared pool.

The three main visibility prefixes are `USER_`, `ALL_`, and `DBA_`; `CDB_` extends the model to multitenant databases. They are described in Section 3.

### 2.3 Dynamic performance views

Dynamic performance views (`V$`) expose **current instance state** and **cumulative counters**. They are not ordinary tables: they are views over **fixed tables** (historically called `X$` tables), which are memory structures in the SGA maintained by the Oracle kernel.

Key properties:

- They reflect the **current instance**, not the database as a whole. In RAC, `V$` returns the local instance and `GV$` returns all instances, with `INST_ID` identifying the source.
- Most values **reset when the instance restarts**. A counter that decreases or returns to zero usually means a restart, not a negative workload.
- Some views are available only after certain stages of startup. For example, instance-level views can often be queried in `NOMOUNT`, while views that need the control file or data dictionary require `MOUNT` or `OPEN`.
- They are owned by `SYS`; the public `V$` names are **synonyms** for `SYS.V_$...` views. The `V_$` views, in turn, select from internal `X$` fixed tables. The `X$` tables themselves are undocumented and should not be queried directly.
- The definitions of fixed views can be inspected (for supported views) through `V$FIXED_VIEW_DEFINITION`; the list of fixed tables and views is in `V$FIXED_TABLE`.
- Reading a `V$` view generally requires `SELECT` on the corresponding `V_$` view or a broad dictionary privilege. It does **not** automatically require a management-pack license—but some dynamic views are explicitly part of a licensed pack (notably `V$ACTIVE_SESSION_HISTORY`, `V$SQL_MONITOR`, and `V$SQL_PLAN_MONITOR`). See Section 18.

### 2.4 `V$`, `V_$`, `GV$`, and `GV_$`

The naming is mechanical:

| Name | What it is | Typical use |
|---|---|---|
| `X$...` | Internal fixed table in the SGA | Never query directly; undocumented |
| `V_$...` | SYS-owned view over one or more `X$` tables; the real object | Grant access here |
| `V$...` | Public synonym for `V_$...` | Convenient query name |
| `GV_$...` | SYS-owned view over `X$` with all RAC instances, including `INST_ID` | Underlying object for GV$ |
| `GV$...` | Public synonym for `GV_$...` | Cluster-wide queries |

Two practical consequences follow:

1. **Granting `SELECT ON V$SESSION` usually fails** because `V$SESSION` is a synonym, not an object. Grant on `V_$SESSION` instead.
2. `GV$` views contain an `INST_ID` column that `V$` views do not. In RAC, a query against `GV$SESSION` without an `INST_ID` predicate returns one row per session per instance, which can multiply aggregates if you forget to group by `INST_ID`.

### 2.5 Fixed tables versus dictionary views versus synonyms

These terms are often used loosely. The distinctions matter:

- A **fixed table** (`X$`) is a kernel-maintained memory structure. It is not stored in a data file and is not part of the data dictionary in the ordinary sense.
- A **dynamic performance view** (`V$`/`GV$`) is a view over fixed tables. It is a query interface, not a table.
- A **static dictionary view** (`DBA_TABLES`, `ALL_OBJECTS`, `USER_INDEXES`, `CDB_TABLES`) is a view over persistent dictionary base tables.
- A **synonym** is only a name. `V$SESSION` is a public synonym; the privilege is on `SYS.V_$SESSION`, the object.
- A **historical view** (`DBA_HIST_*`) is a view over AWR repository tables in `SYSAUX`. It is persistent and retained, unlike a `V$` view, but it is populated by periodic snapshots rather than by live kernel state.
- An **advisor view** (`DBA_ADVISOR_*`) is a view over the advisor repository. It records tasks, findings, recommendations, and actions produced by tools such as ADDM, SQL Tuning Advisor, and SQL Access Advisor.

### 2.6 What "scope" means

A view's scope answers: **how much of the database does one row describe?**

| Scope | Meaning | Examples |
|---|---|---|
| Session | One row per session or per session statistic | `V$SESSTAT`, `V$SESSION_EVENT`, `V$SESS_TIME_MODEL` |
| Process | One row per Oracle process | `V$PROCESS`, `V$BGPROCESS` |
| Instance | One row per instance or instance-wide aggregate | `V$INSTANCE`, `V$SYSSTAT`, `V$SYSTEM_EVENT` |
| Database | One row per database, or database-wide metadata | `V$DATABASE`, `DBA_TABLESPACES` |
| Cluster | One row per instance, optionally aggregated across instances | `GV$SESSION`, `GV$SYSTEM_EVENT` |
| Container | One row per PDB/root, identified by `CON_ID` | `V$CONTAINERS`, `V$PDBS`, `CDB_*` views |
| Historical interval | One row per snapshot or metric interval | `DBA_HIST_SYSSTAT`, `DBA_HIST_SYSMETRIC_SUMMARY` |

A single view can combine scopes. `V$SESSION` is one row per session; `V$SQL` is one row per child cursor (not per session and not per statement); `DBA_HIST_SQLSTAT` is one row per SQL statement per snapshot. Always identify the grain before aggregating.

### 2.7 Current, cumulative, sampled, and historical information

Four data models coexist in Oracle:

1. **Current state** — a value that describes "now": `V$SESSION.STATUS`, `V$LOCK.LMODE`, `V$DATAFILE.STATUS`, `V$LOG.STATUS`. Reading it twice gives a point-in-time snapshot; there is no delta to compute.
2. **Cumulative counters** — a value that increases from instance or object creation: `V$SYSSTAT.VALUE`, `V$SESSTAT.VALUE`, `V$FILESTAT.PHYRDS`, `V$SQLSTATS.EXECUTIONS`. A single reading is rarely meaningful; the change between two readings is.
3. **Sampled data** — periodic observations, often with derived deltas: `V$ACTIVE_SESSION_HISTORY` (approximately one sample per second per active session), `V$SYSMETRIC_HISTORY` (short-interval system metrics), `DBA_HIST_ACTIVE_SESS_HISTORY` (ASH flushed to disk).
4. **Historical aggregates** — values computed over a snapshot interval and stored in AWR: `DBA_HIST_SYSSTAT.VALUE` (the value at the snapshot), `DBA_HIST_SQLSTAT.*_DELTA` (the change since the previous snapshot), `DBA_HIST_SYSMETRIC_SUMMARY.AVERAGE` (the average over the interval).

A monitoring system must record which model it is using. Mixing a cumulative counter with a per-second metric, or comparing an AWR `VALUE` (a point-in-time cumulative figure) with a live `V$SYSSTAT.VALUE`, produces meaningless results unless the elapsed interval and restart behavior are handled.

---

## 3. View Families and Their Differences

### 3.1 `USER_*` views

`USER_*` views describe objects **owned by the current user**. They are the most restricted and the simplest:

- No `OWNER` column, because the owner is always the current user.
- Rows exist only for objects in the current schema.
- They are useful in application code that operates on "my" objects and should not depend on schema names.
- In a CDB, a `USER_*` view in a PDB shows objects owned by the current user in that PDB. A common user can own objects in multiple containers; the view reflects the container in which it is queried.

Examples: `USER_TABLES`, `USER_INDEXES`, `USER_TAB_COLUMNS`, `USER_SEGMENTS`, `USER_OBJECTS`, `USER_TABLESPACES` (tablespaces accessible to the user), `USER_FREE_SPACE`.

### 3.2 `ALL_*` views

`ALL_*` views describe objects **accessible to the current user**, whether owned by that user or granted to it. They include an `OWNER` column:

- Rows include objects owned by the user and objects on which the user has been granted privileges (directly or through roles), plus objects granted to `PUBLIC`.
- "Accessible" is privilege-based, not merely name-based. A table that exists but was never granted will not appear.
- They are the correct family for application code that must discover objects without assuming ownership.
- They can be significantly larger than `USER_*` views in a busy database.

Examples: `ALL_TABLES`, `ALL_INDEXES`, `ALL_OBJECTS`, `ALL_TAB_COLUMNS`, `ALL_SEGMENTS`, `ALL_TAB_STATISTICS`.

### 3.3 `DBA_*` views

`DBA_*` views describe **all objects in the database** (or all objects visible to the querying container in a CDB), regardless of ownership or grants:

- They include `OWNER`.
- They require a dictionary privilege such as `SELECT ANY DICTIONARY` or `SELECT_CATALOG_ROLE`, or explicit object grants.
- They are the primary family for monitoring and administration.
- In a multitenant database, querying a `DBA_*` view from the CDB root shows metadata for the whole CDB; querying from a PDB shows that PDB's metadata. `CDB_*` views are the explicit whole-CDB alternative.

Examples: `DBA_TABLES`, `DBA_TABLESPACES`, `DBA_DATA_FILES`, `DBA_SEGMENTS`, `DBA_OBJECTS`, `DBA_SCHEDULER_JOBS`, `DBA_HIST_*` (a distinct historical family).

### 3.4 `CDB_*` views

`CDB_*` views are the multitenant, whole-container family introduced with Oracle Database 12c:

- Available only in a **CDB** (not in a non-CDB).
- Queryable from the CDB root and, with appropriate privileges, from a PDB.
- Include a `CON_ID` column identifying the container.
- Cover objects across the root and all PDBs.
- They have counterparts in `DBA_*` (single-container view) and `USER_*`/`ALL_*` (single-schema/access view).

Examples: `CDB_TABLES`, `CDB_TABLESPACES`, `CDB_DATA_FILES`, `CDB_SEGMENTS`, `CDB_OBJECTS`, `CDB_USERS`, `CDB_SCHEDULER_JOBS`, `CDB_HIST_*` (AWR for the whole CDB, where available).

Not every `DBA_*` view has a `CDB_*` counterpart, and not every `CDB_*` view is available in every release. Verify in `DBA_VIEWS`/`CDB_VIEWS` for your version.

### 3.5 `V$` and `GV$`

`V$` views are **instance-local dynamic performance views**. `GV$` views are **cluster-wide** views that add `INST_ID` and return rows from every instance in a RAC cluster (or one row with `INST_ID = 1` in a single-instance database).

Rules of thumb:

- On a single-instance database, `V$` and `GV$` return the same data except that `GV$` includes `INST_ID`.
- On RAC, use `GV$` when you need cluster totals or cross-instance comparisons; use `V$` when you need the local instance.
- Aggregate with `GROUP BY INST_ID` before summing across instances if you want per-instance subtotals, and be explicit about whether a metric is instance-local (for example, `V$SGA`) or cluster-wide (for example, `GV$SESSION`).
- Some `V$` views are built from `GV$` with a filter for the current instance; others are genuinely instance-local. The exact definition is visible in `V$FIXED_VIEW_DEFINITION` where Oracle documents it.

### 3.6 `V_$` and `GV_$`

`V_$` and `GV_$` are the **underlying SYS-owned views**. The `V$` and `GV$` names are public synonyms.

This matters for grants:

```sql
-- Correct: grant on the underlying object
GRANT SELECT ON sys.v_$session TO monitor_user;
GRANT SELECT ON sys.v_$sqlstat TO monitor_user;

-- Usually incorrect: V$SESSION is a synonym
-- GRANT SELECT ON v$session TO monitor_user;   -- ORA-00942 / ORA-02030
```

It also matters for dependency and privilege auditing: a tool that says "I need `V$SESSION`" should translate that requirement into `SELECT ON SYS.V_$SESSION`.

### 3.7 `DBA_HIST_*` views

`DBA_HIST_*` views expose the **Automatic Workload Repository (AWR)**: periodic snapshots of performance data retained in `SYSAUX` across instance restarts.

- One row typically represents a snapshot or a snapshot interval, identified by `SNAP_ID`, `DBID`, and (where applicable) `INSTANCE_NUMBER`.
- Values are **historical**, not live. A snapshot is a point-in-time capture; `*_DELTA` columns describe the change between snapshots.
- Retention and interval are configurable and have finite defaults. Historical data disappears when it ages out or is purged.
- Most of the family requires the **Oracle Diagnostics Pack**; a small, explicitly listed set of views is exempt. See Sections 14 and 18.
- They are not a substitute for `V$` views: if you need the current wait, query `V$SESSION`; if you need what happened between 02:00 and 03:00 yesterday, query AWR.

### 3.8 `DBA_ADVISOR_*` views

`DBA_ADVISOR_*` views expose the **advisor framework repository**:

- `DBA_ADVISOR_TASKS` — advisor tasks and their execution state.
- `DBA_ADVISOR_EXECUTIONS` — individual executions of a task.
- `DBA_ADVISOR_FINDINGS` — findings produced by an advisor.
- `DBA_ADVISOR_RECOMMENDATIONS` — recommendations, linked to findings.
- `DBA_ADVISOR_ACTIONS` — concrete actions (SQL commands, advice) for a recommendation.
- `DBA_ADVISOR_LOG` — advisor run information.
- `DBA_ADDM_*` — ADDM-specific task, finding, and instance views.

The same views serve multiple advisors. The `ADVISOR_NAME` column distinguishes them: `ADDM`, `SQL Tuning Advisor`, `SQL Access Advisor`, and others. The licensing implication is advisor-specific: `DBA_ADVISOR_*` rows for ADDM require the Diagnostics Pack; rows for SQL Tuning Advisor or SQL Access Advisor require the Tuning Pack. See Section 14.7.

### 3.9 `DBMS_*` packages that expose or manage performance information

The packages are not views, but they are part of the same information ecosystem. Important examples:

| Package | What it does | Licensing note |
|---|---|---|
| `DBMS_WORKLOAD_REPOSITORY` | Creates, drops, and modifies AWR snapshots, baselines, and retention settings; generates AWR reports | Diagnostics Pack |
| `DBMS_ADDM` | Runs and manages ADDM analyses | Diagnostics Pack |
| `DBMS_ADVISOR` | Generic advisor framework; used by ADDM (Diagnostics Pack) and SQL Tuning/SQL Access Advisor (Tuning Pack) | Depends on advisor |
| `DBMS_SQLTUNE` | SQL Tuning Advisor, SQL profiles, SQL Tuning Sets | Tuning Pack, with SQL Tuning Set exceptions for EE |
| `DBMS_SQL_MONITOR` | Real-time SQL monitoring | Tuning Pack |
| `DBMS_STATS` | Optimizer statistics gathering and management | Database license; not a pack feature |
| `DBMS_APPLICATION_INFO` | Sets `MODULE`, `ACTION`, `CLIENT_INFO` for session attribution | Database license |
| `DBMS_SERVICE` | Creates and manages services used for workload routing and measurement | Database license |
| `DBMS_RESOURCE_MANAGER` | Resource plans, consumer groups, and resource manager statistics | Database license |
| `DBMS_AWRHUB` | AWR Hub operations | Diagnostics Pack plus OCI service subscription |
| `DBMS_PERF` | Performance reporting APIs | Listed in both Diagnostics and Tuning Pack contexts; verify the specific call |

### 3.10 Family comparison

| Family | Scope | Visibility | Persistence | Typical privilege | Pack |
|---|---|---|---|---|---|
| `USER_*` | Current schema | Own objects | Persistent | Object grants / schema owner | None |
| `ALL_*` | Accessible objects | Owned + granted | Persistent | Object grants / roles | None |
| `DBA_*` | Whole database/container | All objects | Persistent | `SELECT ANY DICTIONARY`, `SELECT_CATALOG_ROLE`, or object grants | None, unless the specific view is a pack view |
| `CDB_*` | Whole CDB | All containers | Persistent | CDB dictionary privileges | None |
| `V$` | Local instance | Kernel state | Resets at startup | `SELECT` on `V_$` object | None, except explicitly licensed views |
| `GV$` | Cluster | All instances | Resets at startup | `SELECT` on `GV_$` object | Same as `V$` |
| `V_$` / `GV_$` | Underlying views | SYS objects | Resets at startup | Object grant | Same as `V$` |
| `DBA_HIST_*` | Historical intervals | AWR repository | Persistent until purged | Object grant / dictionary role | Diagnostics Pack, with listed exceptions |
| `DBA_ADVISOR_*` | Advisor tasks | Advisor repository | Persistent until deleted | Object grant / dictionary role | Depends on advisor |

### 3.11 Static, dynamic, historical, and advisor views compared

| Property | Static dictionary | Dynamic performance | Historical (AWR) | Advisor |
|---|---|---|---|---|
| Source | Base dictionary tables | SGA fixed tables | AWR tables in `SYSAUX` | Advisor repository |
| Reflects | Committed DDL | Current instance state/counters | Past snapshot intervals | Advisor task results |
| Survives restart | Yes | No (counters reset) | Yes | Yes |
| Retention | Until object is dropped | Instance lifetime | AWR retention (default 8 days) | Until task is deleted/purged |
| Granularity | Object/configuration | Session/process/instance | Snapshot/metric interval | Task/finding/recommendation |
| Typical latency | Immediate | Immediate | Snapshot interval (default 60 min) | Advisor run time |
| Licensing | None | None, except licensed views | Diagnostics Pack, with exceptions | Advisor-dependent |

---

## 4. Instance and Database Information Views

This section covers the views that answer: *What instance am I connected to, what database is it, how is it configured, and what is it licensed/installed to do?*

### 4.1 V$INSTANCE

#### A. Overview

- **Full name:** `V$INSTANCE`
- **Category:** Instance and database information (dynamic performance view).
- **Purpose:** One row describing the current instance: its identity, host, version, startup time, status, role, and archiver state.
- **Type:** Dynamic performance view over fixed tables; instance-scoped.
- **Scope:** One row for the local instance. In RAC, `V$INSTANCE` describes the instance you are connected to; `GV$INSTANCE` lists all instances.
- **Currency:** Current state. Values change when the instance starts, mounts, opens, or changes role.

#### B. What Information It Exposes

`V$INSTANCE` is the first view a DBA queries after connecting. It establishes the context for every other measurement:

- which instance (name and number) and host;
- which Oracle version;
- when the instance started (the reference point for every cumulative counter);
- whether the instance is `STARTED`, `MOUNTED`, `OPEN`, or in a restricted/read-only state;
- whether it is a RAC instance (`PARALLEL`);
- its role in a Data Guard configuration (`PRIMARY`, `PHYSICAL STANDBY`, `LOGICAL STANDBY`);
- the active state used by the instance (for example, `NORMAL`, `QUIESCING`, `HALTED`);
- whether logins are allowed and whether a shutdown is pending.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `INSTANCE_NUMBER` | `NUMBER` | — | Instance number | Identifies the instance in RAC and in AWR joins (`DBA_HIST_*`) |
| `INSTANCE_NAME` | `VARCHAR2(16)` | — | Instance name | Must match the `INSTANCE_NAME` used in connect strings and Data Guard configuration |
| `HOST_NAME` | `VARCHAR2(64)` | — | Host machine name | Confirms which node you are on in RAC or a cluster |
| `VERSION` | `VARCHAR2(17)` | — | Oracle version | Version string; see also `V$VERSION` |
| `STARTUP_TIME` | `DATE` | date/time | Instance startup time | The baseline for cumulative counters; a recent value means counters are small |
| `STATUS` | `VARCHAR2(16)` | — | `STARTED`, `MOUNTED`, `OPEN`, or `OPEN MIGRATE` | `OPEN` is required for normal application use |
| `PARALLEL` | `VARCHAR2(3)` | — | `YES` if RAC, otherwise `NO` | Determines whether `GV$` cluster views are meaningful |
| `THREAD#` | `NUMBER` | — | Redo thread number | In RAC, maps the instance to its redo thread and undo tablespace |
| `ARCHIVER` | `VARCHAR2(7)` | — | `STARTED` or `STOPPED` | Archiver state; `STOPPED` with `LOG_MODE=ARCHIVELOG` is a serious condition |
| `LOG_SWITCH_WAIT` | `VARCHAR2(15)` | — | Event on which log switches are waiting | Non-null values suggest redo/archive pressure |
| `LOGINS` | `VARCHAR2(10)` | — | `ALLOWED` or `RESTRICTED` | Restricted mode limits connections to users with `RESTRICTED SESSION` |
| `SHUTDOWN_PENDING` | `VARCHAR2(3)` | — | `YES` or `NO` | Indicates a shutdown is in progress |
| `DATABASE_STATUS` | `VARCHAR2(17)` | — | `ACTIVE`, `SUSPENDED`, or `INSTANCE RECOVERY` | `SUSPENDED` means I/O is suspended (for example, after a storage failure) |
| `INSTANCE_ROLE` | `VARCHAR2(18)` | — | `PRIMARY_INSTANCE`, `SECONDARY_INSTANCE`, or `UNKNOWN` | Data Guard / RAC role at the instance level |
| `ACTIVE_STATE` | `VARCHAR2(9)` | — | `NORMAL`, `QUIESCING`, `QUIESCED`, `HALTED` | Database resource manager or administrative state |
| `BLOCKED` | `VARCHAR2(3)` | — | `YES` or `NO` | Whether the instance is blocked by another instance (RAC) |

#### D. Example SQL Queries

Current instance context:

```sql
SELECT instance_number,
       instance_name,
       host_name,
       version,
       TO_CHAR(startup_time, 'YYYY-MM-DD HH24:MI:SS') AS startup_time,
       status,
       database_status,
       instance_role,
       active_state,
       parallel,
       logins
FROM   v$instance;
```

Instance uptime in days and hours:

```sql
SELECT instance_name,
       startup_time,
       ROUND(SYSDATE - startup_time, 2) AS days_up,
       ROUND((SYSDATE - startup_time) * 24, 1) AS hours_up
FROM   v$instance;
```

RAC cluster overview:

```sql
SELECT inst_id,
       instance_number,
       instance_name,
       host_name,
       status,
       database_status,
       startup_time,
       parallel
FROM   gv$instance
ORDER  BY inst_id;
```

#### E. Interpretation and Analysis

- A `STARTUP_TIME` that is much more recent than the last known uptime means the instance restarted. All `V$` cumulative counters restarted with it; any rate calculation that spans the restart is invalid.
- `DATABASE_STATUS = 'SUSPENDED'` usually indicates that Oracle suspended I/O after a write error or an administrative action. Applications will hang; check the alert log and storage immediately.
- `ARCHIVER = 'STOPPED'` in `ARCHIVELOG` mode can eventually halt the database when the redo logs cannot be reused. Check `V$ARCHIVE_DEST_STATUS` and the alert log.
- `LOGINS = 'RESTRICTED'` is normal during maintenance but is a problem if unexpected.
- In RAC, a `BLOCKED = 'YES'` instance may be waiting on a cluster resource; compare with `GV$INSTANCE` and the alert logs of all nodes.

#### F. Related Views

- `V$DATABASE` — database-level identity, role, open mode, log mode.
- `V$VERSION` — detailed version banners.
- `GV$INSTANCE` — all RAC instances, with `INST_ID`.
- `V$ACTIVE_INSTANCES` — instance name/number/host mapping (available when the database is open).
- `V$THREAD` — redo thread information for RAC and Data Guard.
- `DBA_HIST_DATABASE_INSTANCE` — historical instance identity, startup time, version, and role for AWR data.

**Join key:** `INSTANCE_NUMBER` joins to `DBA_HIST_*` and to `V$ACTIVE_INSTANCES.INST_NUMBER`; `INSTANCE_NAME` joins to `V$THREAD`/`V$LOG` through the thread number, not directly.

#### G. Limitations

- `V$INSTANCE` reports the local instance only in RAC; use `GV$INSTANCE` for the cluster.
- Some columns are release-specific or may be `NULL` depending on platform and configuration (`LOG_SWITCH_WAIT`, `BLOCKED`).
- `V$INSTANCE` is available early in startup, but not every column is meaningful before `OPEN`.
- It does not report licensing or installed options; use `V$OPTION` and `V$LICENSE` for those (with the caveats in Sections 4.8 and 4.9).

---

### 4.2 V$DATABASE

#### A. Overview

- **Full name:** `V$DATABASE`
- **Category:** Instance and database information (dynamic performance view).
- **Purpose:** One row describing the database: DBID, name, creation/resetlogs information, log mode, open mode, role, protection mode, and Data Guard-related state.
- **Type:** Dynamic performance view over control-file/fixed-table information.
- **Scope:** Database-level; one row per database (per container view in a CDB).
- **Currency:** Current state, with control-file history fields.

#### B. What Information It Exposes

`V$DATABASE` answers questions that `V$INSTANCE` cannot:

- What is the database's unique identity (`DBID`, `NAME`, `DB_UNIQUE_NAME`)?
- Is it in `ARCHIVELOG` or `NOARCHIVELOG` mode?
- Is it open read-write, read-only, or mounted?
- Is it a primary or standby, and what protection mode is configured?
- When was the control file created, and what is its sequence/change/time?
- Is force logging enabled? Is flashback on?
- Is this a CDB?

These fields are essential for connecting to the correct database in a Data Guard or RAC environment and for interpreting AWR data, which is keyed by `DBID`.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `DBID` | `NUMBER` | — | Database identifier | The primary key for AWR and many data dictionary joins; it survives restarts and renames |
| `NAME` | `VARCHAR2(9)` | — | Database name | Short name from `DB_NAME`; not necessarily unique across environments |
| `DB_UNIQUE_NAME` | `VARCHAR2(30)` | — | Unique database name | Used by Data Guard and RMAN; should be unique across the enterprise |
| `CREATED` | `DATE` | date/time | Database creation time | Not the same as instance startup time |
| `RESETLOGS_CHANGE#` | `NUMBER` | SCN | SCN of the last resetlogs | Changes after `OPEN RESETLOGS`; important for recovery/Data Guard |
| `RESETLOGS_TIME` | `DATE` | date/time | Time of the last resetlogs | A recent resetlogs means a new incarnation |
| `LOG_MODE` | `VARCHAR2(12)` | — | `ARCHIVELOG` or `NOARCHIVELOG` | Archivelog mode is required for online backups and most Data Guard configurations |
| `OPEN_MODE` | `VARCHAR2(20)` | — | `READ WRITE`, `READ ONLY`, `MOUNTED`, etc. | Read-only or mounted states change what is measurable |
| `DATABASE_ROLE` | `VARCHAR2(16)` | — | `PRIMARY`, `PHYSICAL STANDBY`, `LOGICAL STANDBY`, `SNAPSHOT STANDBY` | Determines whether redo is being applied rather than generated |
| `PROTECTION_MODE` | `VARCHAR2(20)` | — | `MAXIMUM PERFORMANCE`, `MAXIMUM AVAILABILITY`, `MAXIMUM PROTECTION` | Data Guard protection level |
| `PROTECTION_LEVEL` | `VARCHAR2(30)` | — | Current protection level | May differ from the configured mode |
| `SWITCHOVER_STATUS` | `VARCHAR2(30)` | — | Whether a switchover is possible and in which direction | `TO PRIMARY`, `TO STANDBY`, `NOT ALLOWED`, `SESSIONS ACTIVE`, etc. |
| `DATAGUARD_BROKER` | `VARCHAR2(8)` | — | `ENABLED` or `DISABLED` | Whether the Data Guard broker manages the configuration |
| `FORCE_LOGGING` | `VARCHAR2(3)` | — | `YES` or `NO` | Force logging affects redo generation for `NOLOGGING` operations |
| `FLASHBACK_ON` | `VARCHAR2(18)` | — | `YES` or `NO` | Whether flashback database is enabled |
| `STARTUP_TIME` | `DATE` | date/time | Database startup time | Similar to `V$INSTANCE.STARTUP_TIME`; useful for historical correlation |
| `CDB` | `VARCHAR2(3)` | — | `YES` or `NO` | Whether this is a multitenant container database |
| `CON_ID` | `NUMBER` | — | Container ID | `0` from the root for CDB-wide data; `1` root; `n` PDB |

#### D. Example SQL Queries

Database identity and mode:

```sql
SELECT dbid,
       name,
       db_unique_name,
       database_role,
       open_mode,
       log_mode,
       protection_mode,
       protection_level,
       force_logging,
       flashback_on,
       cdb,
       TO_CHAR(created, 'YYYY-MM-DD HH24:MI:SS') AS created
FROM   v$database;
```

Check whether the database is in archivelog mode and when the last resetlogs occurred:

```sql
SELECT name,
       log_mode,
       TO_CHAR(resetlogs_time, 'YYYY-MM-DD HH24:MI:SS') AS last_resetlogs,
       resetlogs_change#,
       TO_CHAR(controlfile_time, 'YYYY-MM-DD HH24:MI:SS') AS controlfile_time
FROM   v$database;
```

Data Guard role and switchover readiness:

```sql
SELECT db_unique_name,
       database_role,
       protection_mode,
       protection_level,
       switchover_status,
       dataguard_broker
FROM   v$database;
```

#### E. Interpretation and Analysis

- `LOG_MODE = 'NOARCHIVELOG'` means archived redo is not being produced. Online backups and most standby configurations are impossible; redo logs may be overwritten. This is normal for some test databases and abnormal for production.
- `DATABASE_ROLE` determines which performance questions make sense. On a physical standby, the dominant activity may be `Media Recovery` waits and apply lag rather than application SQL.
- `PROTECTION_MODE` and `PROTECTION_LEVEL` can diverge if the configuration cannot sustain the requested level. A `MAXIMUM AVAILABILITY` configuration that has degraded is a Data Guard health issue, not a SQL tuning issue.
- `RESETLOGS_TIME` is a hard boundary for recovery and for interpreting historical data. AWR data from before a resetlogs may still exist, but the incarnation changes.
- `CDB = 'YES'` means container-specific views and `CON_ID` filtering matter; see Sections 3.4 and 19.

#### F. Related Views

- `V$INSTANCE` — instance identity and startup time.
- `V$DATABASE_INCARNATION` — all incarnations of the database, with resetlogs SCN/time and status.
- `V$CONTROLFILE` — control file names, status, block size, and record size.
- `V$DATAGUARD_STATS` — apply/transport lag on a standby.
- `V$ARCHIVE_DEST_STATUS` — archive destination health.
- `DBA_HIST_DATABASE_INSTANCE` — historical DBID/instance/version/role information.

#### G. Limitations

- `DBID` is unique per database, but cloned databases can share a DBID if cloned improperly; AWR data from such clones can collide.
- Some columns are meaningful only for specific configurations (Data Guard, CDB) and may be `NULL` or constant otherwise.
- `V$DATABASE` does not report tablespace or data file capacity; use `DBA_TABLESPACES` and `DBA_DATA_FILES`.
- The view requires the database to be at least mounted for most fields; in `NOMOUNT`, only instance-level views are useful.

---

### 4.3 V$VERSION

#### A. Overview

- **Full name:** `V$VERSION`
- **Category:** Instance and database information.
- **Purpose:** Version banner information for the Oracle server and installed components.
- **Type:** Dynamic performance view.
- **Scope:** Instance.
- **Currency:** Current; static for the life of the instance.

#### B. What Information It Exposes

`V$VERSION` returns one row per component banner. The first rows describe the Oracle Database server version; additional rows can describe components such as Oracle Database Java packages, Oracle XDK, and other installed pieces. It is the canonical way to confirm the exact release and patch-set level from SQL.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `BANNER` | `VARCHAR2` | — | Version banner | Present in all supported releases; good for simple display |
| `BANNER_FULL` | `VARCHAR2` | — | Full banner with version and build information | Added in newer releases (18c+); verify in your version |
| `BANNER_LEGACY` | `VARCHAR2` | — | Legacy-format banner | Useful when scripts expect the old format |
| `CON_ID` | `NUMBER` | — | Container ID | `0` for CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Server version:

```sql
SELECT banner
FROM   v$version
WHERE  banner LIKE 'Oracle Database%';
```

Full version information:

```sql
SELECT banner_full
FROM   v$version
WHERE  banner_full LIKE 'Oracle Database%';
```

All component banners:

```sql
SELECT banner
FROM   v$version
ORDER  BY banner;
```

#### E. Interpretation and Analysis

- The version string identifies the release and patch set, but not necessarily every one-off patch. Use `OPATCH` or the inventory for patch-level auditing.
- Applications and monitoring tools often parse the banner. Prefer `BANNER_FULL` where available and fall back to `BANNER` for older releases.
- Do not infer licensing from the version banner; use `V$OPTION` and the licensing guide.

#### F. Related Views

- `V$INSTANCE.VERSION` — compact version string.
- `PRODUCT_COMPONENT_VERSION` — component versions and status (static dictionary view).
- `DBA_REGISTRY` — installed database components and their versions.
- `V$OPTION` — installed options.

#### G. Limitations

- `BANNER_FULL` and `BANNER_LEGACY` are not present in every release; scripts should check `DBA_TAB_COLUMNS` or use `BANNER` only.
- The view does not prove that a feature is licensed, only that a component is installed or a banner is present.

---

### 4.4 V$PARAMETER

#### A. Overview

- **Full name:** `V$PARAMETER`
- **Category:** Instance and database information.
- **Purpose:** Current initialization parameter values for the session, including default/modifiability metadata.
- **Type:** Dynamic performance view.
- **Scope:** Session-visible parameter values; `V$SYSTEM_PARAMETER` is the instance-wide counterpart.
- **Currency:** Current. Values may reflect `ALTER SESSION` changes (for session-modifiable parameters) and `ALTER SYSTEM` changes.

#### B. What Information It Exposes

`V$PARAMETER` shows what the instance is currently using, not merely what is in the parameter file. It also tells you:

- whether the current value is the default;
- whether it can be changed at session or system level;
- whether the change takes effect immediately or after a restart;
- whether the parameter is deprecated or basic;
- a description and update comment.

This is the view to use when you need to know "what is the value right now?" `V$SPPARAMETER` answers "what is stored in the server parameter file?" and `V$SYSTEM_PARAMETER` answers "what is the instance-wide value, ignoring session overrides?"

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `NUM` | `NUMBER` | — | Parameter number | Internal ordering; not stable for scripts |
| `NAME` | `VARCHAR2` | — | Parameter name | Use this for lookups; names are stable |
| `TYPE` | `NUMBER` | — | Parameter type code | `1` Boolean, `2` String, `3` Integer, `4` Parameter file, `5` Reserved, `6` Big integer |
| `VALUE` | `VARCHAR2(4000)` | — | Current value | Stored as a string even for numeric parameters |
| `DISPLAY_VALUE` | `VARCHAR2(4000)` | — | Display-friendly value | May expand derived values |
| `DEFAULT_VALUE` | `VARCHAR2(4000)` | — | Default value | Compare with `VALUE` to detect explicit settings |
| `ISDEFAULT` | `VARCHAR2(9)` | — | `TRUE` or `FALSE` | `FALSE` means the value was explicitly set or derived from another parameter |
| `ISSES_MODIFIABLE` | `VARCHAR2(5)` | — | `TRUE` or `FALSE` | Whether `ALTER SESSION` can change it |
| `ISSYS_MODIFIABLE` | `VARCHAR2(9)` | — | `IMMEDIATE`, `DEFERRED`, or `FALSE` | Whether `ALTER SYSTEM` can change it, and when it takes effect |
| `ISPDB_MODIFIABLE` | `VARCHAR2(5)` | — | `TRUE` or `FALSE` | Whether the parameter can be set per PDB |
| `ISINSTANCE_MODIFIABLE` | `VARCHAR2(5)` | — | `TRUE` or `FALSE` | Whether the parameter can differ per RAC instance |
| `ISDEPRECATED` | `VARCHAR2(5)` | — | `TRUE` or `FALSE` | Deprecated parameter |
| `ISBASIC` | `VARCHAR2(5)` | — | `TRUE` or `FALSE` | Basic parameter, typically safe to tune |
| `DESCRIPTION` | `VARCHAR2(255)` | — | Parameter description | Useful for documentation |
| `UPDATE_COMMENT` | `VARCHAR2(255)` | — | Comment from the most recent update | Often shows the reason for a change |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Current values of important performance parameters:

```sql
SELECT name,
       value,
       isdefault,
       isses_modifiable,
       issys_modifiable,
       ispdb_modifiable,
       description
FROM   v$parameter
WHERE  name IN ('sga_target', 'sga_max_size', 'pga_aggregate_target',
                'memory_target', 'db_cache_size', 'shared_pool_size',
                'processes', 'sessions', 'optimizer_mode', 'statistics_level',
                'control_management_pack_access')
ORDER  BY name;
```

Find non-default parameters (useful for configuration review):

```sql
SELECT name, value, default_value, issys_modifiable
FROM   v$parameter
WHERE  isdefault = 'FALSE'
AND    name NOT LIKE '\_%' ESCAPE '\'
ORDER  BY name;
```

Compare memory with the server parameter file:

```sql
SELECT p.name,
       p.value        AS memory_value,
       s.value        AS spfile_value,
       s.isspecified  AS specified_in_spfile
FROM   v$parameter p
LEFT   JOIN v$spparameter s
       ON s.name = p.name
WHERE  p.name IN ('sga_target', 'pga_aggregate_target', 'memory_target',
                  'db_cache_size', 'shared_pool_size')
ORDER  BY p.name;
```

#### E. Interpretation and Analysis

- `ISDEFAULT = 'FALSE'` does not necessarily mean a human changed the parameter; some values are derived. Check `UPDATE_COMMENT` and the parameter file before assuming an intentional setting.
- `ISSYS_MODIFIABLE = 'FALSE'` means a restart is required. A monitoring tool that repeatedly tries `ALTER SYSTEM` will fail.
- `VALUE` for numeric parameters is a string. Convert explicitly (`TO_NUMBER`) and handle `UNLIMITED`-style values where they occur.
- Hidden parameters begin with `_` and are not documented; do not build monitoring on them.
- `STATISTICS_LEVEL` controls whether many performance views collect data (`BASIC`, `TYPICAL`, `ALL`). Changing it changes what is measurable; see Sections 7 and 8.

#### F. Related Views

- `V$SYSTEM_PARAMETER` — instance-wide values, unaffected by session changes.
- `V$SPPARAMETER` — values stored in the server parameter file.
- `V$PARAMETER2` — parameter values with list elements separated (useful for multi-value parameters).
- `DBA_HIST_PARAMETER` — historical parameter values captured by AWR.
- `V$PDBS` / `CDB_PDBS` — PDB-level parameter context in a CDB.

#### G. Limitations

- `V$PARAMETER` reflects the session, not necessarily the instance. A session may have changed a session-modifiable parameter.
- It does not show operating-system-level limits (for example, `ulimit`) or kernel parameters.
- It does not show parameters for other RAC instances; connect to each instance or use `GV$PARAMETER`.
- It does not prove that a setting is appropriate for the workload.

---

### 4.5 V$SYSTEM_PARAMETER

#### A. Overview

- **Full name:** `V$SYSTEM_PARAMETER`
- **Category:** Instance and database information.
- **Purpose:** Instance-wide initialization parameter values, ignoring session-level overrides.
- **Type:** Dynamic performance view.
- **Scope:** Instance.
- **Currency:** Current.

#### B. What Information It Exposes

`V$SYSTEM_PARAMETER` has the same columns as `V$PARAMETER` but reports the values in effect for the instance rather than the session. It is the correct view for answering "what is the instance-wide setting?" when the connected session may have run `ALTER SESSION`.

#### C. Important Columns (selective)

The columns are the same as `V$PARAMETER` (Section 4.4): `NAME`, `VALUE`, `DISPLAY_VALUE`, `DEFAULT_VALUE`, `ISDEFAULT`, `ISSES_MODIFIABLE`, `ISSYS_MODIFIABLE`, `ISPDB_MODIFIABLE`, `ISINSTANCE_MODIFIABLE`, `ISDEPRECATED`, `ISBASIC`, `DESCRIPTION`, `UPDATE_COMMENT`, `CON_ID`. Refer to that table for types and interpretation.

#### D. Example SQL Queries

Instance-wide values:

```sql
SELECT name, value, isdefault, issys_modifiable
FROM   v$system_parameter
WHERE  name IN ('processes', 'sessions', 'sga_target', 'pga_aggregate_target',
                'statistics_level', 'control_management_pack_access')
ORDER  BY name;
```

Detect parameters changed from their defaults at the instance level:

```sql
SELECT name, value, default_value
FROM   v$system_parameter
WHERE  isdefault = 'FALSE'
AND    name NOT LIKE '\_%' ESCAPE '\'
ORDER  BY name;
```

RAC-wide comparison:

```sql
SELECT inst_id, name, value
FROM   gv$system_parameter
WHERE  name = 'pga_aggregate_target'
ORDER  BY inst_id;
```

#### E. Interpretation and Analysis

- Use this view, not `V$PARAMETER`, when auditing instance configuration. A session that changed `optimizer_mode` or `statistics_level` locally would make `V$PARAMETER` misleading.
- In RAC, parameters can differ per instance (`ISINSTANCE_MODIFIABLE = 'TRUE'`); `GV$SYSTEM_PARAMETER` reveals per-instance values.
- In a CDB, some parameters are PDB-modifiable and some are CDB-wide; compare with `V$PDBS` and the `ISPDB_MODIFIABLE` flag.

#### F. Related Views

- `V$PARAMETER` — session-visible values.
- `V$SPPARAMETER` — parameter file contents.
- `GV$SYSTEM_PARAMETER` — all RAC instances.
- `DBA_HIST_PARAMETER` — historical values at each AWR snapshot.

#### G. Limitations

- It does not show session overrides; use `V$PARAMETER` for that.
- It does not show `ALTER SYSTEM` changes that are pending until restart; `V$SPPARAMETER` shows the stored value, while this view shows the current in-memory value.
- It requires a dictionary privilege or explicit grant, like other `V$` views.

---

### 4.6 V$SPPARAMETER

#### A. Overview

- **Full name:** `V$SPPARAMETER`
- **Category:** Instance and database information.
- **Purpose:** Contents of the server parameter file (`spfile`), including whether each parameter is explicitly specified.
- **Type:** Dynamic performance view.
- **Scope:** Instance / parameter file.
- **Currency:** Current file contents; changes when `ALTER SYSTEM ... SCOPE=SPFILE` or `CREATE/ALTER SPFILE` occurs.

#### B. What Information It Exposes

`V$SPPARAMETER` answers "what will the instance read at the next startup?" It is not the same as the current in-memory value. It is especially useful for:

- confirming that a change was persisted;
- finding parameters that are present in the spfile but differ from memory;
- detecting parameters that are not specified and therefore use defaults;
- reviewing RAC instance-specific parameter entries.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `NAME` | `VARCHAR2` | — | Parameter name | Matches `V$PARAMETER.NAME` |
| `VALUE` | `VARCHAR2(4000)` | — | Stored value | May be `?` or empty for unspecified parameters |
| `ISSPECIFIED` | `VARCHAR2(9)` | — | `TRUE` or `FALSE` | Whether the parameter is explicitly present in the spfile |
| `ORDINAL` | `NUMBER` | — | Position for multi-value parameters | Useful for list-valued parameters |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Check whether a parameter is persisted:

```sql
SELECT name, value, isspecified
FROM   v$spparameter
WHERE  name IN ('sga_target', 'pga_aggregate_target', 'memory_target',
                'processes', 'statistics_level')
ORDER  BY name;
```

Compare memory and spfile for all explicitly specified parameters:

```sql
SELECT s.name,
       s.value        AS spfile_value,
       p.value        AS memory_value
FROM   v$spparameter s
LEFT   JOIN v$parameter p
       ON p.name = s.name
WHERE  s.isspecified = 'TRUE'
ORDER  BY s.name;
```

#### E. Interpretation and Analysis

- A parameter with `ISSPECIFIED = 'FALSE'` is not in the spfile; the instance is using a default or a value derived from another parameter.
- A value in `V$SPPARAMETER` that differs from `V$PARAMETER` means the in-memory value was changed without persisting it, or the instance has not been restarted since the spfile changed.
- `ALTER SYSTEM ... SCOPE=SPFILE` changes this view but not the running instance. `SCOPE=MEMORY` changes the instance but not this view. `SCOPE=BOTH` changes both.
- For RAC, each instance can have its own spfile entry (for example, `*.parameter` versus `sid.parameter`); `GV$SPPARAMETER` helps compare instances.

#### F. Related Views

- `V$PARAMETER` — current session values.
- `V$SYSTEM_PARAMETER` — current instance values.
- `V$SPPARAMETER` — stored values.
- `V$PDBS`/`CDB_PDBS` — PDB context.

#### G. Limitations

- It reports the parameter file, not the running instance.
- `VALUE` is a string; numeric conversion is required.
- Multi-value parameters require attention to `ORDINAL`.
- It does not show operating-system or client-side configuration.

---

### 4.7 V$NLS_PARAMETERS

#### A. Overview

- **Full name:** `V$NLS_PARAMETERS`
- **Category:** Instance and database information.
- **Purpose:** Current NLS (National Language Support) parameter settings for the session.
- **Type:** Dynamic performance view.
- **Scope:** Session.
- **Currency:** Current.

#### B. What Information It Exposes

NLS settings control character sets, date and number formats, linguistic sorting, and territory conventions. They matter for performance when they affect implicit conversions, index usage, and sort behavior, and for correctness when they affect date/number parsing.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `PARAMETER` | `VARCHAR2` | — | NLS parameter name | For example, `NLS_CHARACTERSET`, `NLS_DATE_FORMAT`, `NLS_SORT` |
| `VALUE` | `VARCHAR2` | — | Current value | Session value, which may come from the database, instance, environment, or `ALTER SESSION` |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Current NLS settings:

```sql
SELECT parameter, value
FROM   v$nls_parameters
ORDER  BY parameter;
```

Check settings that commonly affect SQL behavior:

```sql
SELECT parameter, value
FROM   v$nls_parameters
WHERE  parameter IN ('NLS_CHARACTERSET', 'NLS_NCHAR_CHARACTERSET',
                     'NLS_DATE_FORMAT', 'NLS_TIMESTAMP_FORMAT',
                     'NLS_SORT', 'NLS_COMP', 'NLS_LANGUAGE', 'NLS_TERRITORY')
ORDER  BY parameter;
```

#### E. Interpretation and Analysis

- A session's `NLS_DATE_FORMAT` can differ from the database default. Literal date comparisons that rely on implicit conversion are fragile and can prevent index use.
- `NLS_SORT`/`NLS_COMP` affect ordering and comparison semantics, which can affect index usability and sort cost.
- Character set mismatches between client and database can cause conversion overhead and data loss.
- Do not change NLS settings to "fix" a query without understanding the semantic consequences.

#### F. Related Views

- `NLS_DATABASE_PARAMETERS` — database-level NLS settings.
- `NLS_INSTANCE_PARAMETERS` — instance-level settings.
- `NLS_SESSION_PARAMETERS` — session-level settings (static dictionary views).
- `V$PARAMETER` — where some NLS-related initialization parameters appear.

#### G. Limitations

- It shows the session, not the database defaults.
- Client-side NLS settings can be applied by the client environment after connection; the server view may not reflect every client-side formatting decision.
- It does not diagnose character-set corruption; use data validation and conversion functions.

---

### 4.8 V$OPTION

#### A. Overview

- **Full name:** `V$OPTION`
- **Category:** Instance and database information.
- **Purpose:** Installed Oracle Database options and features, with a `TRUE`/`FALSE` indicator.
- **Type:** Dynamic performance view.
- **Scope:** Instance/database.
- **Currency:** Current; reflects installation/edition, not entitlement.

#### B. What Information It Exposes

`V$OPTION` lists option names (for example, `Partitioning`, `Advanced Compression`, `Oracle Database Vault`, `Real Application Clusters`, `Multitenant`, `Diagnostics Pack`, `Tuning Pack`) and whether they are installed. It is commonly used to check feature availability before writing version- or edition-dependent SQL.

**Critical distinction:** `VALUE = 'TRUE'` means the feature is installed/enabled in the binary and database. It does **not** mean the organization has a license to use it. Licensing is governed by the Oracle license agreement and the Licensing Information User Manual, not by this view.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `PARAMETER` | `VARCHAR2(64)` | — | Option or feature name | The option identifier |
| `VALUE` | `VARCHAR2(64)` | — | `TRUE` or `FALSE` | Installed/enabled indicator, not a license |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Installed options:

```sql
SELECT parameter, value
FROM   v$option
WHERE  value = 'TRUE'
ORDER  BY parameter;
```

Check a specific feature:

```sql
SELECT parameter, value
FROM   v$option
WHERE  parameter IN ('Partitioning', 'Advanced Compression', 'Multitenant',
                     'Real Application Clusters', 'Diagnostics Pack', 'Tuning Pack')
ORDER  BY parameter;
```

#### E. Interpretation and Analysis

- Use this view for **capability detection**, not licensing compliance. A feature can be installed but unlicensed, and a licensed feature can be disabled by configuration.
- Some option names differ across releases; do not hard-code names without verifying in your version.
- `Diagnostics Pack`/`Tuning Pack` entries, when present, indicate availability; see Section 18 for the licensing rules and `CONTROL_MANAGEMENT_PACK_ACCESS`.

#### F. Related Views

- `V$LICENSE` — session/user limits and CPU counts.
- `DBA_REGISTRY` — installed components and versions.
- `PRODUCT_COMPONENT_VERSION` — component version/status.
- `V$PARAMETER` — `control_management_pack_access` controls pack functionality.

#### G. Limitations

- It does not prove entitlement.
- It does not show every separately licensed feature or every edition-specific restriction.
- Option names and availability vary by release and edition.

---

### 4.9 V$LICENSE

#### A. Overview

- **Full name:** `V$LICENSE`
- **Category:** Instance and database information.
- **Purpose:** License-related limits and current/high-water usage for sessions, users, and CPU counts.
- **Type:** Dynamic performance view.
- **Scope:** Instance/database.
- **Currency:** Current, with high-water marks since startup.

#### B. What Information It Exposes

`V$LICENSE` reports configured limits and observed usage for:

- concurrent sessions (`SESSIONS_MAX`, `SESSIONS_CURRENT`, `SESSIONS_HIGHWATER`);
- named users (`USERS_MAX`);
- logical CPUs, cores, and sockets, both current and high-water.

It is sometimes used for capacity and compliance discussions, but it is **not** a complete license audit view. It does not know about every option, processor-core licensing rule, or contract term.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SESSIONS_MAX` | `NUMBER` | sessions | Maximum concurrent user sessions allowed | Configured limit; `0` commonly indicates no limit (verify in your environment) |
| `SESSIONS_WARNING` | `NUMBER` | sessions | Warning threshold | Approaching this value is an early capacity signal |
| `SESSIONS_CURRENT` | `NUMBER` | sessions | Current concurrent user sessions | Compare with the limit |
| `SESSIONS_HIGHWATER` | `NUMBER` | sessions | Highest concurrent sessions since startup | Capacity planning input |
| `USERS_MAX` | `NUMBER` | users | Maximum named users | Configured limit |
| `CPU_COUNT_CURRENT` | `NUMBER` | CPUs | Current logical CPUs/processors | Relevant to processor licensing |
| `CPU_CORE_COUNT_CURRENT` | `NUMBER` | cores | Current CPU cores | Relevant to core-factor licensing |
| `CPU_SOCKET_COUNT_CURRENT` | `NUMBER` | sockets | Current CPU sockets | Relevant to socket-based licensing |
| `CPU_COUNT_HIGHWATER` | `NUMBER` | CPUs | Highest logical CPU count since startup | Can change with virtualization/hardware changes |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Session license usage:

```sql
SELECT sessions_max,
       sessions_warning,
       sessions_current,
       sessions_highwater,
       users_max
FROM   v$license;
```

CPU/core/socket counts:

```sql
SELECT cpu_count_current,
       cpu_core_count_current,
       cpu_socket_count_current,
       cpu_count_highwater
FROM   v$license;
```

#### E. Interpretation and Analysis

- A `SESSIONS_CURRENT` value close to `SESSIONS_MAX` can cause connection failures when the limit is reached. Check `V$RESOURCE_LIMIT` and `V$PARAMETER` (`sessions`, `processes`) as well.
- High-water marks are since instance startup, not since the beginning of the license term.
- CPU counts can vary with virtualization, CPU hot-add, and cluster membership. Licensing rules for partitioned/virtualized environments are contract-specific.
- Do not use this view alone to conclude compliance; use Oracle's licensing documentation and your contract.

#### F. Related Views

- `V$RESOURCE_LIMIT` — current/max utilization of `processes`, `sessions`, and other limits.
- `V$PARAMETER` — `processes`, `sessions`, `license_max_sessions`, `license_sessions_warning`.
- `V$OPTION` — installed options (not entitlement).
- `DBA_USERS` — user accounts, if named-user licensing is relevant.

#### G. Limitations

- It is not a complete license audit or entitlement view.
- `SESSIONS_MAX = 0` may mean "no limit" rather than "zero allowed"; confirm in your release.
- CPU counts may be unavailable or `NULL` on some platforms.
- It does not cover all separately licensed options or cloud-service terms.

---

### 4.10 V$CONTAINERS

#### A. Overview

- **Full name:** `V$CONTAINERS`
- **Category:** Instance and database information / multitenant.
- **Purpose:** Information about the root and all PDBs associated with the current instance.
- **Type:** Dynamic performance view.
- **Scope:** CDB (container-level rows), identified by `CON_ID`.
- **Currency:** Current.

#### B. What Information It Exposes

`V$CONTAINERS` is the container inventory for a CDB. It reports each container's identity, open mode, restrictions, size limits, application-container flags, undo mode, and creation metadata. It is the view to use when you need the root and all PDBs in one result set.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `CON_ID` | `NUMBER` | — | Container ID | `0` whole CDB/non-CDB; `1` root; `n` PDB |
| `DBID` | `NUMBER` | — | PDB identifier | Stored in file headers; useful for AWR/PDB correlation |
| `CON_UID` | `NUMBER` | — | Unique container identifier | Stable identifier for the PDB |
| `GUID` | `RAW(16)` | — | Globally unique identifier | Unique across databases |
| `NAME` | `VARCHAR2(128)` | — | Container name | `CDB$ROOT`, `PDB$SEED`, or a PDB name |
| `OPEN_MODE` | `VARCHAR2(10)` | — | `MOUNTED`, `READ WRITE`, `READ ONLY`, `MIGRATE` | Open mode determines availability |
| `RESTRICTED` | `VARCHAR2(3)` | — | `YES`/`NO` | Restricted mode limits connections |
| `OPEN_TIME` | `TIMESTAMP(3)` | date/time | Last open time | A recent value may indicate a restart or PDB open |
| `CREATE_SCN` | `NUMBER` | SCN | PDB creation SCN | Historical identity |
| `TOTAL_SIZE` | `NUMBER` | bytes | Disk bytes used by container data/temp files | `0` if closed |
| `BLOCK_SIZE` | `NUMBER` | bytes | Current PDB block size | Can differ from the root block size |
| `RECOVERY_STATUS` | `VARCHAR2(8)` | — | `ENABLED` or `DISABLED` | Whether recovery is enabled for the PDB |
| `SNAPSHOT_PARENT_CON_ID` | `NUMBER` | — | Parent container for a snapshot clone | `0` if not a snapshot clone |
| `APPLICATION_ROOT` | `VARCHAR2(3)` | — | Whether the PDB is an application root | Application-container topology |
| `APPLICATION_PDB` | `VARCHAR2(3)` | — | Whether the PDB is an application PDB | Application-container topology |
| `APPLICATION_SEED` | `VARCHAR2(3)` | — | Whether the PDB is an application seed | Application-container topology |
| `LOCAL_UNDO` | `NUMBER` | — | `1` local undo, `0` shared undo | Not relevant for `CDB$ROOT` |
| `CREATION_TIME` | `DATE` | date/time | PDB creation time | Historical identity |
| `MAX_SIZE` | `NUMBER` | bytes | Maximum disk bytes for data/temp files | Capacity limit |
| `LAST_CHANGED_BY` | `VARCHAR2(11)` | — | `COMMON USER` or `LOCAL USER` | Last change context |

#### D. Example SQL Queries

All containers:

```sql
SELECT con_id,
       name,
       open_mode,
       restricted,
       TO_CHAR(open_time, 'YYYY-MM-DD HH24:MI:SS') AS open_time,
       total_size / 1024 / 1024 AS total_size_mb,
       max_size / 1024 / 1024   AS max_size_mb,
       recovery_status,
       local_undo
FROM   v$containers
ORDER  BY con_id;
```

Open PDBs only:

```sql
SELECT con_id, name, open_mode
FROM   v$containers
WHERE  con_id > 1
AND    open_mode = 'READ WRITE'
ORDER  BY name;
```

Application-container topology:

```sql
SELECT con_id, name, application_root, application_pdb,
       application_seed, application_root_con_id, proxy_pdb
FROM   v$containers
WHERE  con_id > 1
ORDER  BY con_id;
```

#### E. Interpretation and Analysis

- `OPEN_MODE = 'MOUNTED'` means the PDB is not available to applications. A PDB that is unexpectedly mounted is a availability problem, not a SQL tuning problem.
- `RESTRICTED = 'YES'` limits connections; check whether a PDB open was intended to be restricted.
- `TOTAL_SIZE`/`MAX_SIZE` help identify PDB storage pressure; combine with `CDB_DATA_FILES` and `CDB_TABLESPACES`.
- `LOCAL_UNDO` affects undo management and some PDB-level operations; it is not directly a performance metric.
- `DBID`/`CON_UID` are useful for correlating PDB-level AWR data (`CON_DBID`/`CON_ID`).

#### F. Related Views

- `V$PDBS` — PDB-focused view, excluding the root.
- `CDB_PDBS` — static dictionary view of PDB metadata.
- `CDB_DATA_FILES`, `CDB_TABLESPACES`, `CDB_SEGMENTS`, `CDB_OBJECTS` — whole-CDB storage/metadata.
- `DBA_HIST_CON_SYSMETRIC_SUMM`, `DBA_HIST_ACTIVE_SESS_HISTORY` — PDB-aware historical data.

#### G. Limitations

- Only meaningful in a CDB; in a non-CDB the multitenant columns are not relevant.
- `TOTAL_SIZE` can be `0` for closed PDBs.
- Requires multitenant privileges and, in some configurations, a common user.
- It is a live view; it does not provide historical container sizes (use AWR PDB views where available).

---

### 4.11 V$PDBS

#### A. Overview

- **Full name:** `V$PDBS`
- **Category:** Instance and database information / multitenant.
- **Purpose:** Information about the PDBs associated with the current instance, excluding the root.
- **Type:** Dynamic performance view.
- **Scope:** PDB container rows.
- **Currency:** Current.

#### B. What Information It Exposes

`V$PDBS` is similar to `V$CONTAINERS` but focuses on PDBs and is the conventional view for listing them. It includes open mode, restriction status, size/max size, recovery status, application-container flags, proxy/snapshot flags, and creation metadata.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `CON_ID` | `NUMBER` | — | Container ID | `1` root; `n` PDB |
| `DBID` | `NUMBER` | — | PDB identifier | Stable identity |
| `CON_UID` | `NUMBER` | — | Unique identifier | Stable identity |
| `GUID` | `RAW(16)` | — | Globally unique identifier | Unique across databases |
| `NAME` | `VARCHAR2(128)` | — | PDB name | `PDB$SEED` or a user PDB |
| `OPEN_MODE` | `VARCHAR2(10)` | — | `MOUNTED`, `READ WRITE`, `READ ONLY`, `MIGRATE` | Availability |
| `RESTRICTED` | `VARCHAR2(3)` | — | `YES`, `NO`, or `NULL` | Restricted connections |
| `OPEN_TIME` | `TIMESTAMP(3) WITH TIME ZONE` | date/time | Last open time | Recent value may indicate restart/open |
| `CREATE_SCN` | `NUMBER` | SCN | Creation SCN | Historical identity |
| `TOTAL_SIZE` | `NUMBER` | bytes | Disk space used by data/temp files | Capacity |
| `MAX_SIZE` | `NUMBER` | bytes | Maximum disk space usable | Capacity limit |
| `RECOVERY_STATUS` | `VARCHAR2(8)` | — | `ENABLED`/`DISABLED` | Recovery configuration |
| `SNAPSHOT_PARENT_CON_ID` | `NUMBER` | — | Parent PDB for a snapshot clone | `0` otherwise |
| `APPLICATION_ROOT` | `VARCHAR2(3)` | — | Application root flag | Application containers |
| `APPLICATION_PDB` | `VARCHAR2(3)` | — | Application PDB flag | Application containers |
| `APPLICATION_SEED` | `VARCHAR2(3)` | — | Application seed flag | Application containers |
| `PROXY_PDB` | `VARCHAR2(3)` | — | Proxy PDB flag | Proxy PDBs |
| `LOCAL_UNDO` | `NUMBER` | — | `1` local undo, `0` shared undo | Undo mode |
| `CREATION_TIME` | `DATE` | date/time | PDB creation time | Historical identity |

#### D. Example SQL Queries

List PDBs and open modes:

```sql
SELECT con_id,
       name,
       open_mode,
       restricted,
       total_size / 1024 / 1024 AS size_mb,
       max_size / 1024 / 1024   AS max_mb,
       recovery_status
FROM   v$pdbs
ORDER  BY con_id;
```

Find read-write PDBs:

```sql
SELECT con_id, name, open_mode
FROM   v$pdbs
WHERE  open_mode = 'READ WRITE'
ORDER  BY name;
```

#### E. Interpretation and Analysis

- `PDB$SEED` is a template PDB; it should normally be `READ ONLY` and should not accept application connections.
- A user PDB in `MOUNTED` mode is unavailable. Check the alert log and `CDB_PDBS`.
- `TOTAL_SIZE` near `MAX_SIZE` indicates storage pressure at the PDB level; drill into `CDB_TABLESPACES` and `CDB_DATA_FILES`.
- `RESTRICTED = 'YES'` may be intentional during patching or upgrade; it is abnormal for normal production service.

#### F. Related Views

- `V$CONTAINERS` — root plus PDBs.
- `CDB_PDBS` — static metadata.
- `CDB_TABLESPACES`, `CDB_DATA_FILES`, `CDB_SEGMENTS` — storage details.
- `DBA_HIST_ACTIVE_SESS_HISTORY` / `DBA_HIST_SYSMETRIC_SUMMARY` with `CON_ID`/`CON_DBID` — historical PDB performance.

#### G. Limitations

- Does not include `CDB$ROOT`; use `V$CONTAINERS` for the root.
- Size fields reflect data/temp files and may not capture every storage component (for example, some external files).
- PDB-level performance data depends on whether the relevant AWR/ASH views capture `CON_ID`/`CON_DBID` in your release.

---

### 4.12 V$FIXED_TABLE and V$FIXED_VIEW_DEFINITION

#### A. Overview

- **Full names:** `V$FIXED_TABLE`, `V$FIXED_VIEW_DEFINITION`
- **Category:** Dictionary/dynamic-view introspection.
- **Purpose:** List fixed tables and views, and show the defining SQL for fixed views.
- **Type:** Dynamic performance views.
- **Scope:** Instance.
- **Currency:** Current.

#### B. What Information It Exposes

These views help you understand and validate the dynamic performance view layer:

- `V$FIXED_TABLE` lists fixed tables and views, their object IDs, types, and table numbers.
- `V$FIXED_VIEW_DEFINITION` shows the SQL definition of a fixed view (where Oracle exposes it).

They are useful when you need to confirm that a view exists, understand which underlying views it uses, or determine whether a `V$` name is a fixed view or a synonym.

#### C. Important Columns (selective)

`V$FIXED_TABLE`:

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `NAME` | `VARCHAR2` | — | Fixed table/view name | For example, `X$KSUSE`, `V$SESSION` |
| `OBJECT_ID` | `NUMBER` | — | Object ID | Internal identifier |
| `TYPE` | `VARCHAR2` | — | Object type | `TABLE` or `VIEW` |
| `TABLE_NUM` | `NUMBER` | — | Fixed table number | Internal |

`V$FIXED_VIEW_DEFINITION`:

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `VIEW_NAME` | `VARCHAR2` | — | Fixed view name | For example, `V$SESSION` |
| `VIEW_DEFINITION` | `VARCHAR2` | — | Defining SQL | Shows the underlying fixed tables/views |

#### D. Example SQL Queries

Does a view exist as a fixed view?

```sql
SELECT name, type, table_num
FROM   v$fixed_table
WHERE  name = 'V$SESSION';
```

Inspect the definition of a fixed view:

```sql
SELECT view_name, view_definition
FROM   v$fixed_view_definition
WHERE  view_name = 'V$SESSION';
```

Find fixed views related to a topic:

```sql
SELECT name, type
FROM   v$fixed_table
WHERE  name LIKE 'V$SQL%'
ORDER  BY name;
```

#### E. Interpretation and Analysis

- If a `V$` name is not in `V$FIXED_TABLE`, it may be a synonym to a different object, a release-specific view, or simply absent in your version.
- The definition can reveal whether a view is derived from `GV$` (and thus whether `INST_ID` is present) or from a specialized source.
- Fixed view definitions are not a stable programming interface; use them for investigation, not application code.

#### F. Related Views

- `V$FIXED_TABLE` — inventory of fixed objects.
- `V$FIXED_VIEW_DEFINITION` — definitions.
- `DBA_VIEWS` / `ALL_VIEWS` — SQL text of ordinary dictionary views.
- `DBA_OBJECTS` — object metadata.

#### G. Limitations

- Not all fixed views have exposed definitions.
- The definitions can be long and version-specific.
- Do not query `X$` tables directly; they are undocumented and can change without notice.

---

## 5. System Statistics and Workload Views

This section covers the cumulative counters and time-model statistics that describe what the instance and its sessions have done. These views are the raw material for nearly every performance calculation in Oracle.

### 5.1 V$SYSSTAT

#### A. Overview

- **Full name:** `V$SYSSTAT`
- **Category:** System statistics and workload.
- **Purpose:** Instance-wide cumulative statistics, such as logical reads, physical reads, redo size, parse counts, and CPU used.
- **Type:** Dynamic performance view over fixed tables.
- **Scope:** Instance.
- **Currency:** Cumulative since instance startup; some statistics reset at other events.

#### B. What Information It Exposes

`V$SYSSTAT` is the instance-level counter table. Each row is a named statistic with a cumulative `VALUE`. The names cover:

- **Workload counts:** `execute count`, `user commits`, `user rollbacks`, `parse count (total)`, `parse count (hard)`.
- **Logical I/O:** `session logical reads`, `db block gets`, `consistent gets`.
- **Physical I/O:** `physical reads`, `physical writes`, `physical reads direct`, `physical writes direct`.
- **Redo:** `redo size`, `redo writes`, `redo synch time`, `redo synch writes`.
- **CPU:** `CPU used by this session` (despite the name, instance-wide in this view), `CPU used by this session` is measured in centiseconds.
- **Memory/cache:** `recursive calls`, `sorts (memory)`, `sorts (disk)`, `table scans (long tables)`, `table scans (short tables)`.
- **Network:** `bytes sent via SQL*Net to client`, `bytes received via SQL*Net from client`.

Because the view includes `NAME`, you can query it directly without joining `V$STATNAME`. The `CLASS` column groups statistics by category.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `STATISTIC#` | `NUMBER` | — | Statistic number | Not guaranteed stable across releases; prefer `NAME` |
| `NAME` | `VARCHAR2(64)` | — | Statistic name | Stable identifier for scripts |
| `CLASS` | `NUMBER` | bitmap | Statistic class | `1` User, `2` Redo, `4` Enqueue, `8` Cache, `16` OS, `32` RAC, `64` SQL, `128` Debug; additive |
| `VALUE` | `NUMBER` | stat-specific | Cumulative value | Unit depends on the statistic; see the name and documentation |
| `STAT_ID` | `NUMBER` | — | Statistic identifier | Used by some historical/derived views |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Key workload counters:

```sql
SELECT name, value
FROM   v$sysstat
WHERE  name IN ('session logical reads',
                'physical reads',
                'physical writes',
                'redo size',
                'CPU used by this session',
                'parse count (total)',
                'parse count (hard)',
                'execute count',
                'user commits',
                'user rollbacks',
                'sorts (memory)',
                'sorts (disk)')
ORDER  BY name;
```

Statistics by class (for example, redo-related):

```sql
SELECT name, value
FROM   v$sysstat
WHERE  BITAND(class, 2) = 2
ORDER  BY name;
```

Top statistics by current cumulative value (useful as a first look, not a rate):

```sql
SELECT name, value
FROM   v$sysstat
WHERE  value > 0
ORDER  BY value DESC
FETCH FIRST 30 ROWS ONLY;
```

Calculate a rate from two readings taken `:elapsed_seconds` apart:

```sql
-- Replace the two subqueries with values captured by your monitoring tool.
WITH s1 AS (
  SELECT name, value
  FROM   v$sysstat
  WHERE  name IN ('session logical reads', 'physical reads', 'redo size')
),
s2 AS (
  SELECT name, value
  FROM   v$sysstat
  WHERE  name IN ('session logical reads', 'physical reads', 'redo size')
)
SELECT s2.name,
       s2.value - s1.value AS delta,
       ROUND((s2.value - s1.value) / :elapsed_seconds, 2) AS per_second
FROM   s2
JOIN   s1 ON s1.name = s2.name;
```

The two subqueries above read the same live view at nearly the same time; a real monitor captures values at two different times. Section 16 shows the correct sampling pattern.

#### E. Interpretation and Analysis

- A single `VALUE` is not a performance measurement. Convert it to a rate (`delta / elapsed seconds`) or a ratio before interpreting it.
- `session logical reads` counts buffer accesses (blocks), not rows. High values can be normal for a busy database; compare with `physical reads` and elapsed time.
- `physical reads` much greater than the buffer cache can serve suggests a working set larger than the cache, or inefficient SQL doing repeated scans.
- `redo size` is bytes of redo generated. A high rate increases log switch frequency, archiving, and Data Guard transport load.
- `parse count (hard)` relative to `execute count` indicates hard-parse pressure. A high hard-parse ratio often points to literals instead of binds, or to shared-pool pressure.
- `sorts (disk)` indicates sorts that spilled to temporary tablespace. Compare with `sorts (memory)` and with `V$SQL_WORKAREA`.
- `CPU used by this session` is in centiseconds (hundredths of a second). Do not compare it directly with microsecond time-model values.
- A counter that decreases between samples usually means the instance restarted. Check `V$INSTANCE.STARTUP_TIME` before computing a delta.

#### F. Related Views

- `V$STATNAME` — statistic names, classes, and IDs (the authoritative name/class mapping).
- `V$SESSTAT` — per-session version of the same statistics (requires a join to `V$STATNAME`).
- `V$SYS_TIME_MODEL` — time-based statistics (DB time, DB CPU) rather than event counters.
- `DBA_HIST_SYSSTAT` — historical snapshot values.
- `V$SYSMETRIC_HISTORY` — pre-computed rate metrics for some system statistics.

#### G. Limitations

- Cumulative since instance startup; values reset on restart.
- `STATISTIC#` is not stable across releases; use `NAME`.
- Units vary by statistic and are not encoded in the view. Consult the Oracle Database Reference for the exact definition.
- On some platforms, timing-based statistics may be zero if timing is disabled; `TIMED_STATISTICS`/`STATISTICS_LEVEL` affects collection.
- The view is instance-local; use `GV$SYSSTAT` for RAC-wide counters.

---

### 5.2 V$SESSTAT

#### A. Overview

- **Full name:** `V$SESSTAT`
- **Category:** System statistics and workload (session-level).
- **Purpose:** Per-session cumulative statistics.
- **Type:** Dynamic performance view.
- **Scope:** Session.
- **Currency:** Cumulative for the life of the session.

#### B. What Information It Exposes

`V$SESSTAT` is the session-level counterpart of `V$SYSSTAT`. It lets you answer: *What has this session done?* It is the basis for session-level CPU, I/O, parse, and logical-read analysis. Because it contains only `STATISTIC#` and not the statistic name, it must be joined to `V$STATNAME`.

Typical uses:

- finding the session with the highest CPU or logical reads in a sample;
- attributing physical I/O to a session;
- checking whether a session is doing excessive hard parsing;
- comparing a session's work with its elapsed time.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SID` | `NUMBER` | — | Session identifier | Joins to `V$SESSION.SID`; not unique over time because SIDs are reused |
| `STATISTIC#` | `NUMBER` | — | Statistic number | Join to `V$STATNAME.STATISTIC#` |
| `VALUE` | `NUMBER` | stat-specific | Cumulative value for the session | Unit depends on the statistic |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Current top sessions by CPU:

```sql
SELECT s.sid,
       s.serial#,
       s.username,
       s.status,
       st.value AS cpu_centiseconds
FROM   v$sesstat st
JOIN   v$statname n ON n.statistic# = st.statistic#
JOIN   v$session s  ON s.sid = st.sid
WHERE  n.name = 'CPU used by this session'
AND    st.value > 0
ORDER  BY st.value DESC
FETCH FIRST 20 ROWS ONLY;
```

All key statistics for one session:

```sql
SELECT n.name, st.value
FROM   v$sesstat st
JOIN   v$statname n ON n.statistic# = st.statistic#
WHERE  st.sid = :sid
AND    n.name IN ('CPU used by this session',
                  'session logical reads',
                  'physical reads',
                  'physical writes',
                  'parse count (total)',
                  'parse count (hard)',
                  'execute count',
                  'user commits',
                  'redo size')
ORDER  BY n.name;
```

Session logical reads and physical reads together:

```sql
SELECT s.sid,
       s.serial#,
       s.username,
       SUM(CASE WHEN n.name = 'session logical reads' THEN st.value END) AS logical_reads,
       SUM(CASE WHEN n.name = 'physical reads'       THEN st.value END) AS physical_reads
FROM   v$sesstat st
JOIN   v$statname n ON n.statistic# = st.statistic#
JOIN   v$session s  ON s.sid = st.sid
WHERE  n.name IN ('session logical reads', 'physical reads')
GROUP  BY s.sid, s.serial#, s.username
ORDER  BY logical_reads DESC
FETCH FIRST 20 ROWS ONLY;
```

#### E. Interpretation and Analysis

- Session statistics are cumulative for the session's life, not for the current statement. A long-lived session accumulates large values even if it is idle now.
- SIDs are reused. When sampling, capture `V$SESSION.SERIAL#` at the same time; otherwise a later join may attribute values to a different session.
- A session with high `CPU used by this session` but low `session logical reads` may be doing CPU-bound computation (PL/SQL, sorting, hashing, compression) rather than buffer-intensive SQL.
- A session with high `physical reads` relative to logical reads is doing a lot of disk I/O; combine with `V$SESS_IO` and `V$SESSION_EVENT`.
- `parse count (hard)` near `parse count (total)` indicates little cursor reuse. Check bind usage and `V$SQL_SHARED_CURSOR`.

#### F. Related Views

- `V$STATNAME` — name/class mapping.
- `V$SESSION` — session identity, status, SQL, and wait state.
- `V$SESS_IO` — session I/O counters (block gets, physical reads, block changes).
- `V$SESSION_EVENT` — session wait totals.
- `V$SESS_TIME_MODEL` — session time-model statistics.
- `V$SESSTAT` vs `V$SYSSTAT`: per-session vs instance-wide.

#### G. Limitations

- No statistic name; a join is mandatory.
- No serial number; capture it from `V$SESSION` when consistency matters.
- Rows disappear when the session ends, so historical attribution requires ASH/AWR, not this view.
- Visibility may be restricted; broad monitoring requires a dictionary privilege.
- Values are cumulative and unitless in the view; use the documented unit for each statistic.

---

### 5.3 V$STATNAME

#### A. Overview

- **Full name:** `V$STATNAME`
- **Category:** System statistics and workload (metadata).
- **Purpose:** Decodes statistic numbers into names and classes for `V$SESSTAT`, `V$SYSSTAT`, and related views.
- **Type:** Dynamic performance view.
- **Scope:** Instance.
- **Currency:** Current; the set of statistics is fixed for the instance.

#### B. What Information It Exposes

`V$STATNAME` is the lookup table for statistics. It tells you:

- the stable `NAME` for a `STATISTIC#`;
- the `CLASS` bitmap (user, redo, enqueue, cache, OS, RAC, SQL, debug);
- a `DISPLAY_NAME` that may be more readable but is not guaranteed stable;
- the `STAT_ID` used by some other views.

Use `NAME`, not `STATISTIC#`, in scripts. Oracle explicitly warns that statistic numbers are not guaranteed to remain constant across releases.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `STATISTIC#` | `NUMBER` | — | Statistic number | Join key; not stable across releases |
| `NAME` | `VARCHAR2(64)` | — | Statistic name | Stable; use for filtering and reporting |
| `CLASS` | `NUMBER` | bitmap | Statistic class | Additive bitmap: 1 User, 2 Redo, 4 Enqueue, 8 Cache, 16 OS, 32 RAC, 64 SQL, 128 Debug |
| `STAT_ID` | `NUMBER` | — | Statistic identifier | Used by some derived views |
| `DISPLAY_NAME` | `VARCHAR2(64)` | — | Human-readable name | May change across releases; do not depend on it in scripts |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Resolve a statistic number:

```sql
SELECT statistic#, name, class, display_name
FROM   v$statname
WHERE  statistic# = :statistic_number;
```

List statistics by class:

```sql
SELECT name, class
FROM   v$statname
WHERE  BITAND(class, 64) = 64
ORDER  BY name;
```

Find statistics matching a pattern:

```sql
SELECT statistic#, name, class
FROM   v$statname
WHERE  name LIKE '%parse%'
ORDER  BY name;
```

#### E. Interpretation and Analysis

- `CLASS` is a bitmap, not an enum. Use `BITAND(class, n) = n` to test membership.
- `DISPLAY_NAME` is convenient for reports but can change; `NAME` is the stable key.
- The absence of a statistic in `V$STATNAME` means the instance does not expose it in this release/configuration.

#### F. Related Views

- `V$SYSSTAT` — includes `NAME` directly, but `STATISTIC#` still maps here.
- `V$SESSTAT` — requires this join.
- `V$SYS_TIME_MODEL` / `V$SESS_TIME_MODEL` — use `STAT_ID`/`STAT_NAME` rather than `STATISTIC#`.
- `DBA_HIST_SYSSTAT` — stores `STAT_NAME` and `STAT_ID`.

#### G. Limitations

- `STATISTIC#` values can change across releases and even across instances of different versions.
- Not every statistic appears in every view or every release.
- `DISPLAY_NAME` is not a stable contract.

---

### 5.4 V$SYSTEM_EVENT

#### A. Overview

- **Full name:** `V$SYSTEM_EVENT`
- **Category:** System statistics and workload (wait events).
- **Purpose:** Instance-wide cumulative totals for each wait event: number of waits, timeouts, and time waited.
- **Type:** Dynamic performance view.
- **Scope:** Instance.
- **Currency:** Cumulative since instance startup.

#### B. What Information It Exposes

`V$SYSTEM_EVENT` is the first view most DBAs use for wait analysis. It tells you how much time the instance has spent waiting on each event and how many waits occurred. It includes foreground-only variants (`*_FG`) so you can separate user-visible wait time from background-process wait time.

Wait events are organized into wait classes: `Administrative`, `Application`, `Cluster`, `Commit`, `Concurrency`, `Configuration`, `Idle`, `Network`, `Other`, `Scheduler`, `System I/O`, `User I/O`. **Idle events must normally be excluded** from performance analysis; they represent sessions waiting for work, not database contention.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `EVENT` | `VARCHAR2(64)` | — | Wait event name | Stable name for filtering and reporting |
| `EVENT_ID` | `NUMBER` | — | Event identifier | Joins to `V$EVENT_NAME.EVENT_ID` |
| `WAIT_CLASS_ID` | `NUMBER` | — | Wait class identifier | Joins to wait-class views |
| `WAIT_CLASS#` | `NUMBER` | — | Wait class number | Internal ordering |
| `WAIT_CLASS` | `VARCHAR2(64)` | — | Wait class name | Exclude `Idle` for performance work |
| `TOTAL_WAITS` | `NUMBER` | waits | Total waits for the event | Combine with time to derive average |
| `TOTAL_TIMEOUTS` | `NUMBER` | waits | Total timeouts | Timeouts can indicate latency or polling behavior |
| `TIME_WAITED` | `NUMBER` | hundredths of a second | Total time waited | Convenient but less precise than microseconds |
| `AVERAGE_WAIT` | `NUMBER` | hundredths of a second | Average wait time | `TIME_WAITED / TOTAL_WAITS` |
| `TIME_WAITED_MICRO` | `NUMBER` | microseconds | Total time waited | Preferred for precision and ratios |
| `TOTAL_WAITS_FG` | `NUMBER` | waits | Foreground waits | User-visible wait count |
| `TOTAL_TIMEOUTS_FG` | `NUMBER` | waits | Foreground timeouts | User-visible timeouts |
| `TIME_WAITED_FG` | `NUMBER` | hundredths of a second | Foreground time waited | User-visible wait time |
| `AVERAGE_WAIT_FG` | `NUMBER` | hundredths of a second | Foreground average wait | `TIME_WAITED_FG / TOTAL_WAITS_FG` |
| `TIME_WAITED_MICRO_FG` | `NUMBER` | microseconds | Foreground time waited | Preferred foreground measure |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Top non-idle wait events by cumulative time:

```sql
SELECT event,
       wait_class,
       total_waits,
       total_timeouts,
       ROUND(time_waited_micro / 1000000, 2) AS seconds,
       ROUND(time_waited_micro / NULLIF(total_waits, 0), 1) AS avg_microseconds
FROM   v$system_event
WHERE  wait_class <> 'Idle'
ORDER  BY time_waited_micro DESC
FETCH FIRST 25 ROWS ONLY;
```

Foreground wait profile:

```sql
SELECT event,
       wait_class,
       total_waits_fg,
       ROUND(time_waited_micro_fg / 1000000, 2) AS fg_seconds,
       ROUND(time_waited_micro_fg / NULLIF(total_waits_fg, 0), 1) AS fg_avg_microseconds
FROM   v$system_event
WHERE  wait_class <> 'Idle'
AND    total_waits_fg > 0
ORDER  BY time_waited_micro_fg DESC
FETCH FIRST 25 ROWS ONLY;
```

Timeouts by event (possible polling/latency symptoms):

```sql
SELECT event, wait_class, total_waits, total_timeouts,
       ROUND(100 * total_timeouts / NULLIF(total_waits, 0), 2) AS timeout_pct
FROM   v$system_event
WHERE  wait_class <> 'Idle'
AND    total_waits > 0
ORDER  BY total_timeouts DESC
FETCH FIRST 20 ROWS ONLY;
```

#### E. Interpretation and Analysis

- Always exclude `Idle` for performance analysis. Idle waits (for example, `SQL*Net message from client`, `pmon timer`, `smon timer`) do not represent contention.
- A high total time with a low average indicates many short waits; a low total time with a high average indicates a few slow waits. The two patterns suggest different causes.
- `db file sequential read` is single-block physical I/O, typically index or table access by rowid. High time can mean storage latency, an overloaded I/O subsystem, or excessive single-block reads from poor plans.
- `db file scattered read` is multiblock physical I/O, typically full table/index fast full scans. High time can mean large scans or an insufficient buffer cache.
- `log file sync` measures commit latency (waiting for LGWR to flush redo). High average latency can indicate slow storage, excessive commit rate, or redo log sizing issues.
- `enq: TX - row lock contention` indicates application-level row-lock contention; investigate the blocking transaction and the application's transaction design.
- `library cache` / `cursor: pin S wait on X` / `latch` events point to shared-pool or parsing pressure.
- Wait events are **symptoms**, not root causes. Use `V$ACTIVE_SESSION_HISTORY` to attribute a wait to a SQL ID, module, action, and blocking session. Section 12 covers the ASH views.

#### F. Related Views

- `V$EVENT_NAME` — event metadata: parameters, wait class, event ID.
- `V$SESSION_EVENT` — the same events at session level.
- `V$SYSTEM_WAIT_CLASS` — wait time aggregated by class.
- `V$ACTIVE_SESSION_HISTORY` — sampled attribution of waits to sessions/SQL.
- `DBA_HIST_SYSTEM_EVENT` — historical snapshots of this view.
- `V$EVENT_HISTOGRAM` — wait-time distribution for an event.

#### G. Limitations

- Cumulative since instance startup; must be differenced for a time window.
- `TIME_WAITED` and `AVERAGE_WAIT` are in hundredths of a second; use `TIME_WAITED_MICRO` for precision.
- On platforms without a fast timing mechanism, timing values can be zero unless timing is enabled.
- Background and foreground waits are combined in the non-`_FG` columns; use the `_FG` columns to isolate user-visible waits.
- Event names and wait classes can change across releases; verify with `V$EVENT_NAME`.
- The view is instance-local; use `GV$SYSTEM_EVENT` for RAC.

---

### 5.5 V$SESSION_EVENT

#### A. Overview

- **Full name:** `V$SESSION_EVENT`
- **Category:** System statistics and workload (session wait events).
- **Purpose:** Cumulative wait event totals for each session.
- **Type:** Dynamic performance view.
- **Scope:** Session.
- **Currency:** Cumulative for the life of the session.

#### B. What Information It Exposes

`V$SESSION_EVENT` lets you profile a single session's wait history: which events it waited on, how many times, and for how long. It is useful for:

- diagnosing a specific long-running or blocked session;
- comparing a session's wait profile with the instance profile;
- checking whether a session is dominated by I/O, commits, network, or concurrency.

It is not a current-wait view. For the event a session is waiting on right now, use `V$SESSION_WAIT` or the wait columns in `V$SESSION`.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SID` | `NUMBER` | — | Session identifier | Joins to `V$SESSION.SID` |
| `EVENT#` | `NUMBER` | — | Event number | Internal; prefer `EVENT` |
| `EVENT` | `VARCHAR2(64)` | — | Event name | The waited-on event |
| `TOTAL_WAITS` | `NUMBER` | waits | Waits for this event by the session | Combine with time |
| `TOTAL_TIMEOUTS` | `NUMBER` | waits | Timeouts | Polling/latency indicator |
| `TIME_WAITED` | `NUMBER` | hundredths of a second | Total time waited | Less precise than microseconds |
| `AVERAGE_WAIT` | `NUMBER` | hundredths of a second | Average wait | `TIME_WAITED / TOTAL_WAITS` |
| `MAX_WAIT` | `NUMBER` | hundredths of a second | Maximum single wait | Outlier detection |
| `TIME_WAITED_MICRO` | `NUMBER` | microseconds | Total time waited | Preferred precision |
| `EVENT_ID` | `NUMBER` | — | Event identifier | Joins to `V$EVENT_NAME` |
| `WAIT_CLASS_ID` | `NUMBER` | — | Wait class identifier | Class attribution |
| `WAIT_CLASS#` | `NUMBER` | — | Wait class number | Internal |
| `WAIT_CLASS` | `VARCHAR2(64)` | — | Wait class name | Exclude `Idle` |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Wait profile for one session:

```sql
SELECT event,
       wait_class,
       total_waits,
       total_timeouts,
       ROUND(time_waited_micro / 1000000, 2) AS seconds,
       ROUND(time_waited_micro / NULLIF(total_waits, 0), 1) AS avg_microseconds
FROM   v$session_event
WHERE  sid = :sid
AND    wait_class <> 'Idle'
ORDER  BY time_waited_micro DESC;
```

Sessions with the highest foreground wait time:

```sql
SELECT se.sid,
       s.serial#,
       s.username,
       s.status,
       SUM(se.time_waited_micro) / 1000000 AS total_seconds
FROM   v$session_event se
JOIN   v$session s ON s.sid = se.sid
WHERE  se.wait_class <> 'Idle'
GROUP  BY se.sid, s.serial#, s.username, s.status
ORDER  BY total_seconds DESC
FETCH FIRST 20 ROWS ONLY;
```

Specific event across sessions:

```sql
SELECT se.sid, s.serial#, s.username, se.total_waits,
       ROUND(se.time_waited_micro / 1000000, 2) AS seconds
FROM   v$session_event se
JOIN   v$session s ON s.sid = se.sid
WHERE  se.event = 'log file sync'
ORDER  BY se.time_waited_micro DESC;
```

#### E. Interpretation and Analysis

- Compare the session's dominant wait class with the instance's. A session dominated by `User I/O` while the instance is dominated by `Commit` is doing something different from the workload average.
- `MAX_WAIT` much larger than `AVERAGE_WAIT` indicates an outlier; a single long wait can dominate total time.
- For a blocked session, `enq: TX - row lock contention` or `enq: TM - contention` usually points to another session; check `V$LOCK` and `V$SESSION.BLOCKING_SESSION`.
- Session-level cumulative values reset when the session ends. For a session that has already disconnected, use ASH/AWR.

#### F. Related Views

- `V$SESSION` — session identity, status, current SQL.
- `V$SESSION_WAIT` — current/last wait details.
- `V$SESSION_WAIT_HISTORY` — last ten waits.
- `V$SESSTAT` — session counters.
- `V$SESS_TIME_MODEL` — session time breakdown.
- `V$ACTIVE_SESSION_HISTORY` — sampled session activity with SQL attribution.

#### G. Limitations

- Session-scoped and lost when the session ends.
- No serial number; SID reuse can misattribute if you join later.
- Cumulative; use deltas for a time window.
- Idle events are included; filter them out.
- Visibility may be restricted for other users' sessions.

---

### 5.6 V$EVENT_NAME

#### A. Overview

- **Full name:** `V$EVENT_NAME`
- **Category:** System statistics and workload (wait-event metadata).
- **Purpose:** The catalog of wait events: event number, name, parameter descriptions, and wait class.
- **Type:** Dynamic performance view.
- **Scope:** Instance.
- **Currency:** Current; the event catalog is fixed for the instance/version.

#### B. What Information It Exposes

`V$EVENT_NAME` is the reference table for interpreting wait events. It tells you:

- the numeric `EVENT#` and `EVENT_ID`;
- the event `NAME` (for example, `db file sequential read`);
- the meaning of parameters `P1`, `P2`, and `P3` via `PARAMETER1`, `PARAMETER2`, `PARAMETER3`;
- the wait class and its identifiers.

For example, `db file sequential read` uses `P1` = file number, `P2` = block number, `P3` = number of blocks. Knowing the parameter meanings is essential to interpreting `V$SESSION_WAIT.P1/P2/P3` and ASH rows.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `EVENT#` | `NUMBER` | — | Event number | Internal; `EVENT_ID` is also available |
| `EVENT_ID` | `NUMBER` | — | Event identifier | Joins to `V$SYSTEM_EVENT.EVENT_ID` |
| `NAME` | `VARCHAR2(64)` | — | Event name | The name shown in wait views |
| `PARAMETER1` | `VARCHAR2(64)` | — | Description of `P1` | Tells you what the first wait parameter means |
| `PARAMETER2` | `VARCHAR2(64)` | — | Description of `P2` | Tells you what the second wait parameter means |
| `PARAMETER3` | `VARCHAR2(64)` | — | Description of `P3` | Tells you what the third wait parameter means |
| `WAIT_CLASS` | `VARCHAR2(64)` | — | Wait class name | Grouping for analysis |
| `WAIT_CLASS_ID` | `NUMBER` | — | Wait class identifier | Joins to wait-class views |
| `WAIT_CLASS#` | `NUMBER` | — | Wait class number | Internal |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Look up an event and its parameter meanings:

```sql
SELECT event#, event_id, name, wait_class,
       parameter1, parameter2, parameter3
FROM   v$event_name
WHERE  name = 'db file sequential read';
```

List all non-idle User I/O events:

```sql
SELECT name, parameter1, parameter2, parameter3
FROM   v$event_name
WHERE  wait_class = 'User I/O'
ORDER  BY name;
```

Find events by name pattern:

```sql
SELECT name, wait_class, parameter1, parameter2, parameter3
FROM   v$event_name
WHERE  name LIKE '%log file%'
ORDER  BY name;
```

#### E. Interpretation and Analysis

- Use `PARAMETER1`/`2`/`3` to decode `P1`/`P2`/`P3` in `V$SESSION_WAIT`, `V$SESSION`, and ASH. For `db file sequential read`, `P1` is the file number, not the file name; join to `V$DATAFILE`/`DBA_DATA_FILES` on `FILE#`/`FILE_ID`.
- Wait classes drive high-level diagnosis: `User I/O`, `System I/O`, `Commit`, `Concurrency`, `Application`, `Cluster`, `Network`, `Configuration`, `Administrative`, `Scheduler`, `Other`.
- New events appear in new releases; do not hard-code a list of event names without a fallback.

#### F. Related Views

- `V$SYSTEM_EVENT` — event totals by `EVENT`/`EVENT_ID`.
- `V$SESSION_EVENT` — session totals.
- `V$SESSION_WAIT` — current wait parameters.
- `V$ACTIVE_SESSION_HISTORY` — sampled waits with parameters.
- `V$EVENT_HISTOGRAM` — wait-time distribution.

#### G. Limitations

- It describes events, not current activity.
- Parameter meanings are event-specific and can change across releases; verify for your version.
- It is instance-local; event catalogs can differ between versions/instances.

---

### 5.7 V$SYS_TIME_MODEL

#### A. Overview

- **Full name:** `V$SYS_TIME_MODEL`
- **Category:** System statistics and workload (time model).
- **Purpose:** Instance-wide time-model statistics: DB time, DB CPU, background time, parse time, PL/SQL time, and related categories.
- **Type:** Dynamic performance view.
- **Scope:** Instance.
- **Currency:** Cumulative since instance startup, in microseconds.

#### B. What Information It Exposes

The time model answers: *Where did the time go?* Instead of raw counters, it provides elapsed and CPU time categories:

- `DB time` — time spent by foreground sessions in database calls (not wall-clock time and not background processes);
- `DB CPU` — CPU time within DB time;
- `background elapsed time` / `background CPU time` — background-process time;
- `parse time elapsed` / `hard parse elapsed time` — parsing cost;
- `SQL execute elapsed time` — SQL execution;
- `PL/SQL execution elapsed time` — PL/SQL interpreter time;
- `connection management call elapsed time`, `sequence load elapsed time`, `failed parse elapsed time`, and others.

The statistics are hierarchical/contained: `DB CPU` is part of `DB time`; `hard parse elapsed time` is part of `parse time elapsed`; children do not necessarily sum to the parent. Do not add parent and child values.

The most important derived metric is **Average Active Sessions (AAS)**:

```
AAS = (DB time delta in seconds) / (elapsed wall-clock seconds)
```

AAS approximates the average number of sessions actively doing database work during the interval. It is the foundation of Oracle's own performance methodology.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `STAT_ID` | `NUMBER` | — | Statistic identifier | Internal; use `STAT_NAME` |
| `STAT_NAME` | `VARCHAR2(64)` | — | Time statistic name | Stable name such as `DB time` |
| `VALUE` | `NUMBER` | microseconds | Accumulated time | Divide by 1,000,000 for seconds |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Current time-model values in seconds:

```sql
SELECT stat_name,
       ROUND(value / 1000000, 2) AS seconds
FROM   v$sys_time_model
WHERE  stat_name IN ('DB time',
                     'DB CPU',
                     'background elapsed time',
                     'background CPU time',
                     'parse time elapsed',
                     'hard parse elapsed time',
                     'SQL execute elapsed time',
                     'PL/SQL execution elapsed time')
ORDER  BY value DESC;
```

DB CPU as a percentage of DB time:

```sql
SELECT ROUND(100 * cpu.value / NULLIF(dbtime.value, 0), 2) AS db_cpu_pct_of_db_time
FROM   v$sys_time_model dbtime
JOIN   v$sys_time_model cpu
       ON cpu.stat_name = 'DB CPU'
WHERE  dbtime.stat_name = 'DB time';
```

Instance time-model history (AWR):

```sql
SELECT s.snap_id,
       s.begin_interval_time,
       t.stat_name,
       ROUND((t.value - LAG(t.value) OVER (PARTITION BY t.stat_name
                                           ORDER BY s.snap_id)) / 1000000, 2) AS delta_seconds
FROM   dba_hist_sys_time_model t
JOIN   dba_hist_snapshot s
       ON s.snap_id = t.snap_id
      AND s.dbid = t.dbid
      AND s.instance_number = t.instance_number
WHERE  t.stat_name IN ('DB time', 'DB CPU')
ORDER  BY t.stat_name, s.snap_id;
```

#### E. Interpretation and Analysis

- `DB time` is cumulative and grows monotonically (apart from restarts). A single value is not a workload measure; its delta over an interval is.
- If `DB time` grows much faster than wall-clock time, more sessions are active concurrently. AAS = DB time delta / elapsed seconds.
- `DB CPU / DB time` is the fraction of database time spent on CPU. A value near 100% suggests CPU-bound work; a lower value suggests significant waiting. Do not apply a universal target; compare with the baseline and the workload's SLA.
- `hard parse elapsed time` growing out of proportion suggests parsing pressure (literal SQL, bind issues, shared-pool churn).
- `background elapsed time` is useful for separating maintenance/background activity from user workload.
- Parallel queries can make `DB time` exceed wall-clock elapsed time because it accumulates across parallel execution servers.

#### F. Related Views

- `V$SESS_TIME_MODEL` — per-session time model.
- `V$SYSTEM_WAIT_CLASS` — wait-class distribution that complements DB time.
- `V$SYSSTAT` — counter-based statistics.
- `DBA_HIST_SYS_TIME_MODEL` — historical time-model values.
- `V$SYSMETRIC_SUMMARY` / `V$SYSMETRIC_HISTORY` — pre-computed metrics such as Average Active Sessions.

#### G. Limitations

- Cumulative since instance startup; restart resets values.
- Values are buffered; a long operation can be underreported by up to about 5 seconds.
- `DB time` excludes background processes and is not wall-clock time.
- Hierarchical statistics must not be summed blindly.
- On some platforms/configurations, timing may be less precise or disabled.

---

### 5.8 V$SESS_TIME_MODEL

#### A. Overview

- **Full name:** `V$SESS_TIME_MODEL`
- **Category:** System statistics and workload (session time model).
- **Purpose:** Per-session time-model statistics.
- **Type:** Dynamic performance view.
- **Scope:** Session.
- **Currency:** Cumulative for the session, in microseconds.

#### B. What Information It Exposes

`V$SESS_TIME_MODEL` is the session-level counterpart of `V$SYS_TIME_MODEL`. It answers: *How did this session spend its time?* You can see whether a session is dominated by DB CPU, parsing, PL/SQL, SQL execution, or other categories. It is particularly useful when a session is slow but its wait events do not fully explain the time.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SID` | `NUMBER` | — | Session identifier | Joins to `V$SESSION.SID` |
| `STAT_ID` | `NUMBER` | — | Statistic identifier | Internal; use `STAT_NAME` |
| `STAT_NAME` | `VARCHAR2(64)` | — | Time statistic name | Same names as `V$SYS_TIME_MODEL` |
| `VALUE` | `NUMBER` | microseconds | Accumulated time for the session | Divide by 1,000,000 for seconds |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Time breakdown for one session:

```sql
SELECT stat_name,
       ROUND(value / 1000000, 3) AS seconds
FROM   v$sess_time_model
WHERE  sid = :sid
ORDER  BY value DESC;
```

Top sessions by DB time:

```sql
SELECT t.sid,
       s.serial#,
       s.username,
       s.status,
       ROUND(t.value / 1000000, 2) AS db_time_seconds
FROM   v$sess_time_model t
JOIN   v$session s ON s.sid = t.sid
WHERE  t.stat_name = 'DB time'
ORDER  BY t.value DESC
FETCH FIRST 20 ROWS ONLY;
```

Session CPU versus DB time:

```sql
SELECT s.sid,
       s.username,
       ROUND(cpu.value / 1000000, 2) AS cpu_seconds,
       ROUND(dbtime.value / 1000000, 2) AS db_time_seconds,
       ROUND(100 * cpu.value / NULLIF(dbtime.value, 0), 2) AS cpu_pct
FROM   v$sess_time_model dbtime
JOIN   v$sess_time_model cpu
       ON cpu.sid = dbtime.sid
      AND cpu.stat_name = 'DB CPU'
JOIN   v$session s ON s.sid = dbtime.sid
WHERE  dbtime.stat_name = 'DB time'
ORDER  BY dbtime.value DESC
FETCH FIRST 20 ROWS ONLY;
```

#### E. Interpretation and Analysis

- A session with high `DB time` and high `DB CPU` is doing CPU work. A session with high `DB time` and low `DB CPU` is waiting; use `V$SESSION_EVENT` or ASH to find the wait.
- `parse time elapsed` high relative to `DB time` suggests parsing overhead; check `V$SESSTAT` parse counters and `V$SQL_SHARED_CURSOR`.
- `PL/SQL execution elapsed time` high suggests work in PL/SQL rather than SQL; the SQL may be recursive and appear under child SQL IDs.
- Session time-model values reset when the session ends.
- The same containment rules as `V$SYS_TIME_MODEL` apply: do not sum parent and child.

#### F. Related Views

- `V$SYS_TIME_MODEL` — instance-level time model.
- `V$SESSION_EVENT` — session wait totals.
- `V$SESSTAT` — session counters.
- `V$SESSION` — session identity/status.
- `V$ACTIVE_SESSION_HISTORY` — sampled attribution across sessions.

#### G. Limitations

- Session-scoped; lost when the session ends.
- No serial number; capture `SERIAL#` from `V$SESSION` for consistent attribution.
- Cumulative; use deltas for a window.
- Background-process time is excluded except for statistics specific to background processes.
- Time is buffered and may lag by up to about 5 seconds.

---

### 5.9 V$SYSTEM_WAIT_CLASS

#### A. Overview

- **Full name:** `V$SYSTEM_WAIT_CLASS`
- **Category:** System statistics and workload (wait classes).
- **Purpose:** Instance-wide wait time and wait counts aggregated by wait class.
- **Type:** Dynamic performance view.
- **Scope:** Instance.
- **Currency:** Cumulative since instance startup.

#### B. What Information It Exposes

`V$SYSTEM_WAIT_CLASS` collapses many individual wait events into a small number of classes. It is the fastest way to answer: *Is the instance waiting on I/O, commits, concurrency, network, or something else?* It is also the basis for wait-class percentage calculations.

The `_FG` variants separate foreground from background wait activity, which matters because background waits can dominate raw totals on an idle system.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `WAIT_CLASS_ID` | `NUMBER` | — | Wait class identifier | Join key to other wait-class views |
| `WAIT_CLASS#` | `NUMBER` | — | Wait class number | Internal |
| `WAIT_CLASS` | `VARCHAR2(64)` | — | Wait class name | Exclude `Idle` |
| `TOTAL_WAITS` | `NUMBER` | waits | Total waits in the class | Frequency |
| `TIME_WAITED` | `NUMBER` | hundredths of a second | Total time waited | Class total |
| `TOTAL_WAITS_FG` | `NUMBER` | waits | Foreground waits | User-visible frequency |
| `TIME_WAITED_FG` | `NUMBER` | hundredths of a second | Foreground time waited | User-visible time |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Wait-class profile:

```sql
SELECT wait_class,
       total_waits,
       total_waits_fg,
       ROUND(time_waited / 100, 2)    AS seconds,
       ROUND(time_waited_fg / 100, 2) AS fg_seconds
FROM   v$system_wait_class
WHERE  wait_class <> 'Idle'
ORDER  BY time_waited DESC;
```

Percentage of non-idle wait time by class:

```sql
SELECT wait_class,
       ROUND(time_waited / 100, 2) AS seconds,
       ROUND(100 * time_waited / SUM(time_waited) OVER (), 2) AS pct_of_non_idle
FROM   v$system_wait_class
WHERE  wait_class <> 'Idle'
ORDER  BY time_waited DESC;
```

#### E. Interpretation and Analysis

- `User I/O` and `System I/O` dominate in I/O-bound workloads; `Commit` in transaction-heavy workloads; `Concurrency` in contention-heavy workloads; `Application` in application-induced waits; `Cluster` in RAC interconnect issues; `Network` in client/database-link latency.
- A class with high total time but low foreground time may be background activity; do not attribute it to user response time.
- Percentages are relative to the interval or the instance lifetime; a lifetime percentage can hide a recent shift. Use deltas or AWR.
- Wait-class names are stable enough for reporting, but new classes can appear in new releases.

#### F. Related Views

- `V$SESSION_WAIT_CLASS` — per-session class totals.
- `V$SYSTEM_EVENT` — event-level detail within each class.
- `V$EVENT_NAME` — event-to-class mapping.
- `V$SYS_TIME_MODEL` — DB time denominator for wait percentages.
- `DBA_HIST_SYSTEM_EVENT` / `DBA_HIST_SYSMETRIC_SUMMARY` — historical class analysis.

#### G. Limitations

- Cumulative; must be differenced for a window.
- `TIME_WAITED` is in hundredths of a second, not microseconds.
- Includes idle classes; filter.
- Aggregation hides which event within the class is responsible; drill into `V$SYSTEM_EVENT` or ASH.
- Instance-local; use `GV$SYSTEM_WAIT_CLASS` for RAC.

---

### 5.10 V$SESSION_WAIT_CLASS

#### A. Overview

- **Full name:** `V$SESSION_WAIT_CLASS`
- **Category:** System statistics and workload (session wait classes).
- **Purpose:** Per-session wait time and wait counts by wait class.
- **Type:** Dynamic performance view.
- **Scope:** Session.
- **Currency:** Cumulative for the session.

#### B. What Information It Exposes

`V$SESSION_WAIT_CLASS` lets you compare sessions by wait class without drilling into individual events. It is useful for:

- identifying sessions dominated by commit latency, I/O, or concurrency;
- comparing an application session with the instance profile;
- quick triage when many sessions are active.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SID` | `NUMBER` | — | Session identifier | Joins to `V$SESSION.SID` |
| `SERIAL#` | `NUMBER` | — | Session serial number | Disambiguates SID reuse |
| `WAIT_CLASS_ID` | `NUMBER` | — | Wait class identifier | Join key |
| `WAIT_CLASS#` | `NUMBER` | — | Wait class number | Internal |
| `WAIT_CLASS` | `VARCHAR2(64)` | — | Wait class name | Exclude `Idle` |
| `TOTAL_WAITS` | `NUMBER` | waits | Waits by the session in the class | Frequency |
| `TIME_WAITED` | `NUMBER` | hundredths of a second | Time waited by the session | Class total |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Wait classes for one session:

```sql
SELECT wait_class,
       total_waits,
       ROUND(time_waited / 100, 2) AS seconds
FROM   v$session_wait_class
WHERE  sid = :sid
AND    wait_class <> 'Idle'
ORDER  BY time_waited DESC;
```

Top sessions by non-idle wait time, with their dominant class:

```sql
SELECT *
FROM (
  SELECT wc.sid,
         wc.serial#,
         s.username,
         wc.wait_class,
         wc.time_waited,
         ROW_NUMBER() OVER (PARTITION BY wc.sid ORDER BY wc.time_waited DESC) AS rn
  FROM   v$session_wait_class wc
  JOIN   v$session s ON s.sid = wc.sid
  WHERE  wc.wait_class <> 'Idle'
)
WHERE  rn = 1
ORDER  BY time_waited DESC
FETCH FIRST 20 ROWS ONLY;
```

#### E. Interpretation and Analysis

- A session dominated by `Commit` may be committing too frequently or waiting on slow log I/O; check `log file sync` and LGWR/redo latency.
- A session dominated by `Concurrency` may be contending on latches, mutexes, or enqueues; drill into events.
- A session dominated by `User I/O` may benefit from indexing, partitioning, or a better plan; confirm with `V$SQL` and `V$SQL_PLAN`.
- The class profile is cumulative; for a current problem, compare recent ASH samples rather than lifetime totals.

#### F. Related Views

- `V$SYSTEM_WAIT_CLASS` — instance-level class profile.
- `V$SESSION_EVENT` — event detail for the session.
- `V$SESSION_WAIT` — current wait.
- `V$SESSION` — session identity/status.
- `V$ACTIVE_SESSION_HISTORY` — sampled recent activity.

#### G. Limitations

- Session-scoped; lost when the session ends.
- Cumulative; lifetime totals can hide a recent change.
- Includes idle classes; filter.
- No event-level detail; use `V$SESSION_EVENT`.
- Visibility may be restricted.

---

### 5.11 V$EVENT_HISTOGRAM (additional)

#### A. Overview

- **Full name:** `V$EVENT_HISTOGRAM` (and `V$EVENT_HISTOGRAM_MICRO` where available)
- **Category:** System statistics and workload (wait-time distribution).
- **Purpose:** Distribution of wait times for wait events, in buckets.
- **Type:** Dynamic performance view.
- **Scope:** Instance.
- **Currency:** Current cumulative distribution since instance startup.

#### B. What Information It Exposes

Average wait time can hide a bimodal distribution: most waits are fast, but a few are very slow. `V$EVENT_HISTOGRAM` shows how many waits fell into each time bucket, allowing you to see tail latency. It is useful for storage latency, commit latency, and other event-specific investigations.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `EVENT#` | `NUMBER` | — | Event number | Internal |
| `EVENT` | `VARCHAR2(64)` | — | Event name | Filter by event |
| `WAIT_TIME_MILLI` | `NUMBER` | milliseconds | Bucket upper bound | Bucket boundary |
| `WAIT_COUNT` | `NUMBER` | waits | Number of waits that waited at least this bucket boundary | Cumulative distribution; subtract adjacent buckets for per-bucket counts |
| `LAST_UPDATE_TIME` | `DATE` | date/time | Last update | Freshness; may be `TIMESTAMP` in newer releases |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

`V$EVENT_HISTOGRAM_MICRO` provides microsecond buckets where available; verify its presence and column names in your release.

#### D. Example SQL Queries

Distribution for a storage read event:

```sql
SELECT event,
       wait_time_milli,
       wait_count
FROM   v$event_histogram
WHERE  event = 'db file sequential read'
ORDER  BY wait_time_milli;
```

Distribution for commit latency:

```sql
SELECT event,
       wait_time_milli,
       wait_count
FROM   v$event_histogram
WHERE  event = 'log file sync'
ORDER  BY wait_time_milli;
```

#### E. Interpretation and Analysis

- `WAIT_COUNT` is cumulative "at least this boundary"; subtract adjacent bucket counts to obtain the number of waits that fell into each bucket.
- A long tail (many waits in high-millisecond buckets) is often more damaging to response time than a modest average increase.
- Compare the tail before and after a storage or configuration change.
- For `db file sequential read`, a tail above the storage's normal latency suggests intermittent I/O stalls, queueing, or a noisy neighbor.
- For `log file sync`, a tail indicates commit latency spikes that can cause application timeouts even when the average looks acceptable.

#### F. Related Views

- `V$SYSTEM_EVENT` — totals and averages.
- `V$EVENT_NAME` — event metadata.
- `V$FILE_HISTOGRAM` / `V$TEMP_HISTOGRAM` — I/O latency histograms for files/temp.
- `V$ACTIVE_SESSION_HISTORY` — sampled event attribution.

#### G. Limitations

- Histogram buckets and availability vary by release.
- `WAIT_COUNT` is cumulative across bucket boundaries; differencing is required for per-bucket counts. Counters are also cumulative over time; use deltas or AWR for a window.
- Does not attribute waits to SQL/session by itself.
- Idle events may be present; filter as appropriate.

---

## 6. Session and Process Views

This section covers the views that answer: *Who is connected, what are they doing, what are they waiting on, what locks or transactions do they hold, and how close is the instance to a resource limit?*

### 6.1 V$SESSION

#### A. Overview

- **Full name:** `V$SESSION`
- **Category:** Sessions and processes.
- **Purpose:** One row per session: identity, user/schema, client, status, current SQL, current or last wait, blocking information, and resource usage.
- **Type:** Dynamic performance view.
- **Scope:** Session; instance-local. Use `GV$SESSION` for RAC.
- **Currency:** Current state plus cumulative/session-lifetime fields.

#### B. What Information It Exposes

`V$SESSION` is the central session view. It combines:

- **Identity:** `SID`, `SERIAL#`, `AUDSID`, `PADDR`, `USER#`, `USERNAME`, `SCHEMANAME`.
- **Client:** `OSUSER`, `MACHINE`, `PROCESS`, `PORT`, `TERMINAL`, `PROGRAM`, `MODULE`, `ACTION`, `CLIENT_INFO`, `SERVICE_NAME`, `SERVICE_HASH`.
- **State:** `STATUS` (`ACTIVE`, `INACTIVE`, `KILLED`, `CACHED`, `SNIPED`), `STATE`, `LAST_CALL_ET`, `LOGON_TIME`.
- **SQL:** `SQL_ID`, `SQL_CHILD_NUMBER`, `SQL_EXEC_START`, `SQL_EXEC_ID`, previous SQL fields.
- **Wait:** `EVENT`, `WAIT_CLASS`, `P1/P2/P3` with text descriptions, `WAIT_TIME_MICRO`, `TIME_REMAINING_MICRO`, `TIME_SINCE_LAST_WAIT_MICRO`, `SEQ#`.
- **Blocking:** `BLOCKING_SESSION_STATUS`, `BLOCKING_INSTANCE`, `BLOCKING_SESSION`, and final-blocking variants.
- **Row wait:** `ROW_WAIT_OBJ#`, `ROW_WAIT_FILE#`, `ROW_WAIT_BLOCK#`, `ROW_WAIT_ROW#`.
- **PGA:** `PGA_TARGET`, `PGA_USED_MEM`, `PGA_ALLOC_MEM`, `PGA_FREEABLE_MEM`, `PGA_MAX_MEM`.

`STATUS = 'ACTIVE'` means the session is currently executing a database call or waiting on a non-idle event. It does **not** necessarily mean the session is consuming CPU; inspect `EVENT`/`WAIT_CLASS` and `STATE`.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SADDR` | `RAW(4\|8)` | — | Session address | Joins to `V$TRANSACTION.SES_ADDR`; not stable across restarts |
| `SID` | `NUMBER` | — | Session identifier | Reused over time; pair with `SERIAL#` |
| `SERIAL#` | `NUMBER` | — | Session serial number | Disambiguates a reused SID |
| `AUDSID` | `NUMBER` | — | Auditing session ID | Useful for auditing correlation |
| `PADDR` | `RAW(4\|8)` | — | Process address | Joins to `V$PROCESS.ADDR` |
| `USER#` | `NUMBER` | — | Oracle user ID | Joins to `DBA_USERS.USER_ID` |
| `USERNAME` | `VARCHAR2(128)` | — | Database username | `NULL` for some background sessions |
| `COMMAND` | `NUMBER` | — | Command type | Numeric SQL command code |
| `OWNERID` | `NUMBER` | — | Owner ID for migrated sessions | `2147483644` for a non-migrated session; see docs |
| `TADDR` | `VARCHAR2(16)` | — | Transaction address | Transaction state address |
| `LOCKWAIT` | `VARCHAR2(16)` | — | Address of the lock being waited on | Non-null when waiting on a lock |
| `STATUS` | `VARCHAR2(8)` | — | `ACTIVE`, `INACTIVE`, `KILLED`, `CACHED`, `SNIPED` | Session state |
| `SERVER` | `VARCHAR2(9)` | — | `DEDICATED`, `SHARED`, `PSEUDO`, `POOLED`, `NONE` | Connection model |
| `SCHEMA#` | `NUMBER` | — | Schema ID | Current schema |
| `SCHEMANAME` | `VARCHAR2(128)` | — | Current schema name | May differ from `USERNAME` after `ALTER SESSION SET CURRENT_SCHEMA` |
| `OSUSER` | `VARCHAR2(128)` | — | Operating-system user | Useful for attribution |
| `PROCESS` | `VARCHAR2(24)` | — | Client process identifier | OS process ID from the client side |
| `MACHINE` | `VARCHAR2(64)` | — | Client machine | Attribution |
| `PORT` | `NUMBER` | — | Client port | Attribution |
| `TERMINAL` | `VARCHAR2(30)` | — | Client terminal | Attribution |
| `PROGRAM` | `VARCHAR2(48)` | — | Client program | Attribution |
| `TYPE` | `VARCHAR2(10)` | — | Session type | `USER`, `BACKGROUND`, `RECURSIVE` |
| `SQL_ADDRESS` | `RAW(4\|8)` | — | SQL address | Join key to `V$SQL`/`V$SQLAREA` |
| `SQL_HASH_VALUE` | `NUMBER` | — | SQL hash value | Legacy join key |
| `SQL_ID` | `VARCHAR2(13)` | — | Current SQL identifier | Primary SQL join key |
| `SQL_CHILD_NUMBER` | `NUMBER` | — | Current child cursor | Plan/child identification |
| `SQL_EXEC_START` | `DATE` | date/time | Current SQL execution start | Execution timing |
| `SQL_EXEC_ID` | `NUMBER` | — | Current SQL execution ID | Joins to `V$SQL_MONITOR` |
| `PREV_SQL_ID` | `VARCHAR2(13)` | — | Previous SQL identifier | Find the last statement |
| `ROW_WAIT_OBJ#` | `NUMBER` | — | Object ID of the row being waited on | Joins to `DBA_OBJECTS.OBJECT_ID` |
| `ROW_WAIT_FILE#` | `NUMBER` | — | File number of the row | Join to `V$DATAFILE.FILE#` |
| `ROW_WAIT_BLOCK#` | `NUMBER` | — | Block number of the row | Row-level contention diagnosis |
| `ROW_WAIT_ROW#` | `NUMBER` | — | Row slot number | Row-level contention diagnosis |
| `LOGON_TIME` | `DATE` | date/time | Logon time | Session age |
| `LAST_CALL_ET` | `NUMBER` | seconds | Seconds since the session's last call | Long idle/active duration |
| `MODULE` | `VARCHAR2(64)` | — | Application module | Set via `DBMS_APPLICATION_INFO` |
| `ACTION` | `VARCHAR2(64)` | — | Application action | Set via `DBMS_APPLICATION_INFO` |
| `CLIENT_INFO` | `VARCHAR2(64)` | — | Client information | Set via `DBMS_APPLICATION_INFO` |
| `SERVICE_NAME` | `VARCHAR2(64)` | — | Service name | Workload routing/attribution |
| `EVENT` | `VARCHAR2(64)` | — | Current/last wait event | NULL or a non-wait event when on CPU |
| `WAIT_CLASS` | `VARCHAR2(64)` | — | Wait class | Exclude `Idle` for performance analysis |
| `P1TEXT`/`P2TEXT`/`P3TEXT` | `VARCHAR2(64)` | — | Wait parameter descriptions | Decode `P1`/`P2`/`P3` |
| `P1`/`P2`/`P3` | `NUMBER` | — | Wait parameters | Event-specific meaning |
| `WAIT_TIME_MICRO` | `NUMBER` | microseconds | Time in current/last wait | Precision timing |
| `TIME_REMAINING_MICRO` | `NUMBER` | microseconds | Remaining wait time | `>0` remaining, `0` timed out, `-1` indefinite, `NULL` not waiting |
| `TIME_SINCE_LAST_WAIT_MICRO` | `NUMBER` | microseconds | Time since the last wait ended | Recent-wait context |
| `STATE` | `VARCHAR2(19)` | — | Wait state | `WAITING`, `WAITED UNKNOWN TIME`, `WAITED SHORT TIME`, `WAITED KNOWN TIME` |
| `SEQ#` | `NUMBER` | — | Wait sequence number | Identifies the wait |
| `BLOCKING_SESSION_STATUS` | `VARCHAR2(11)` | — | `VALID`, `NO HOLDER`, `GLOBAL`, `NOT IN WAIT`, `UNKNOWN` | Whether `BLOCKING_SESSION` is usable |
| `BLOCKING_INSTANCE` | `NUMBER` | — | Blocking instance number | RAC-aware blocking |
| `BLOCKING_SESSION` | `NUMBER` | — | Blocking SID | Same-instance blocker |
| `FINAL_BLOCKING_SESSION_STATUS` | `VARCHAR2(11)` | — | Status of the ultimate blocker | Useful for chains |
| `FINAL_BLOCKING_INSTANCE` | `NUMBER` | — | Ultimate blocker instance | RAC |
| `FINAL_BLOCKING_SESSION` | `NUMBER` | — | Ultimate blocker SID | Root cause of a blocking chain |
| `PGA_USED_MEM` | `NUMBER` | bytes | PGA memory used by the session | Memory attribution |
| `PGA_ALLOC_MEM` | `NUMBER` | bytes | PGA memory allocated | Memory attribution |
| `PGA_MAX_MEM` | `NUMBER` | bytes | Maximum PGA memory used | Memory high-water |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Active user sessions:

```sql
SELECT sid,
       serial#,
       username,
       schemaname,
       osuser,
       machine,
       program,
       module,
       action,
       status,
       event,
       wait_class,
       sql_id,
       last_call_et
FROM   v$session
WHERE  status = 'ACTIVE'
AND    type = 'USER'
ORDER  BY last_call_et DESC;
```

Active sessions with wait details:

```sql
SELECT sid,
       serial#,
       username,
       event,
       wait_class,
       state,
       ROUND(wait_time_micro / 1000, 1) AS wait_ms,
       p1text, p1, p2text, p2, p3text, p3,
       sql_id,
       blocking_session,
       last_call_et
FROM   v$session
WHERE  status = 'ACTIVE'
AND    type = 'USER'
ORDER  BY wait_time_micro DESC;
```

Sessions blocked and their blockers:

```sql
SELECT sid,
       serial#,
       username,
       event,
       wait_class,
       blocking_session_status,
       blocking_instance,
       blocking_session,
       final_blocking_session,
       last_call_et
FROM   v$session
WHERE  blocking_session IS NOT NULL
ORDER  BY blocking_session, sid;
```

Full blocking tree (11g+; `blocking_session` is populated for enqueue and buffer waits):

```sql
SELECT LEVEL AS chain_level,
       sid,
       serial#,
       username,
       event,
       wait_class,
       blocking_session,
       final_blocking_session,
       last_call_et
FROM   v$session
WHERE  type = 'USER'
START WITH blocking_session IS NULL
       AND sid IN (SELECT blocking_session
                   FROM   v$session
                   WHERE  blocking_session IS NOT NULL)
CONNECT BY PRIOR sid = blocking_session
ORDER  SIBLINGS BY sid;
```

Session plus operating-system process details:

```sql
SELECT s.sid,
       s.serial#,
       s.username,
       s.status,
       s.machine,
       s.program,
       p.spid       AS os_process_id,
       p.pname,
       p.background,
       p.pga_used_mem,
       p.pga_alloc_mem
FROM   v$session s
JOIN   v$process p ON p.addr = s.paddr
WHERE  s.type = 'USER'
ORDER  BY s.sid;
```

Current SQL text for active sessions:

```sql
SELECT s.sid,
       s.serial#,
       s.username,
       s.sql_id,
       s.sql_child_number,
       q.sql_text
FROM   v$session s
JOIN   v$sql q
       ON q.sql_id = s.sql_id
      AND q.child_number = s.sql_child_number
WHERE  s.status = 'ACTIVE'
AND    s.type = 'USER';
```

#### E. Interpretation and Analysis

- `STATUS = 'ACTIVE'` with `EVENT` non-null means the session is waiting. With `EVENT` null or an `ON CPU` state, it is consuming CPU (or doing non-wait work).
- `LAST_CALL_ET` is seconds since the last call. A long `LAST_CALL_ET` on an `ACTIVE` session suggests a long-running call; on an `INACTIVE` session it suggests an idle connection.
- `BLOCKING_SESSION` is only usable when `BLOCKING_SESSION_STATUS = 'VALID'`. `GLOBAL` means the blocker is in another RAC instance; use `GV$SESSION`/`GV$LOCK` with `INST_ID`.
- `FINAL_BLOCKING_SESSION` follows the chain to the ultimate blocker; it is often more useful than the immediate blocker.
- `ROW_WAIT_OBJ#`/`FILE#`/`BLOCK#`/`ROW#` identify the exact row being waited on for row-level contention. Join `ROW_WAIT_OBJ#` to `DBA_OBJECTS.OBJECT_ID`.
- `MODULE`/`ACTION` are only useful if the application sets them with `DBMS_APPLICATION_INFO`; otherwise they may be null or generic.
- `MACHINE`/`PROGRAM` often identify the application server or client; `SERVICE_NAME` identifies the service used.
- A session can have `STATUS = 'ACTIVE'` and an idle wait class (for example, `SQL*Net message from client`) while it is between calls; use `STATE` and `WAIT_CLASS` to distinguish.
- For historical session activity, `V$SESSION` cannot help after the session ends; use ASH.

#### F. Related Views

- `V$PROCESS` — OS process details via `PADDR = ADDR`.
- `V$SESSTAT` — session counters via `SID`.
- `V$SESSION_EVENT` — session wait totals via `SID`.
- `V$SESSION_WAIT` — current wait details via `SID`.
- `V$SESSION_WAIT_HISTORY` — last ten waits.
- `V$SESSION_LONGOPS` — long-running operation progress via `SID`.
- `V$LOCK` / `V$LOCKED_OBJECT` — locks held/waited via `SID`.
- `V$TRANSACTION` — active transaction via `SADDR = SES_ADDR`.
- `V$SQL` / `V$SQLSTATS` — SQL text and stats via `SQL_ID`.
- `V$ACTIVE_SESSION_HISTORY` — sampled history with session/SQL attribution.
- `DBA_USERS` — user metadata via `USER# = USER_ID`.
- `GV$SESSION` — all RAC instances.

#### G. Limitations

- Session visibility can be restricted; a user without a broad dictionary privilege may see only their own sessions or a subset.
- SIDs are reused; always pair `SID` with `SERIAL#` when storing or joining later.
- `V$SESSION` is instance-local; on RAC, use `GV$SESSION` for cross-instance sessions.
- Current fields can change between the time you read them and the time you act; for stable historical evidence, use ASH/AWR.
- Some columns (`BLOCKING_SESSION`, row-wait fields) are populated only for specific wait types.
- `STATUS = 'ACTIVE'` is not equivalent to "using CPU"; always inspect the wait state.
- The view does not show the full SQL text; join to `V$SQL`/`V$SQLSTATS` for that.

---

### 6.2 GV$SESSION

#### A. Overview

- **Full name:** `GV$SESSION`
- **Category:** Sessions and processes (RAC).
- **Purpose:** Cluster-wide session information, with one row per session per instance and an `INST_ID` column.
- **Type:** Dynamic performance view (global).
- **Scope:** Cluster.
- **Currency:** Current state.

#### B. What Information It Exposes

`GV$SESSION` has the same columns as `V$SESSION` plus `INST_ID`. It lets you:

- find sessions across all RAC instances;
- identify cross-instance blockers (`BLOCKING_INSTANCE`);
- compare session counts and activity by instance;
- join to `GV$PROCESS`, `GV$SESSTAT`, and `GV$SESSION_EVENT` using `INST_ID` and the appropriate keys.

#### C. Important Columns (selective)

All `V$SESSION` columns (Section 6.1), plus:

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `INST_ID` | `NUMBER` | — | RAC instance number | Part of the unique key; include it in joins and grouping |

#### D. Example SQL Queries

Sessions by instance:

```sql
SELECT inst_id,
       COUNT(*) AS sessions,
       SUM(CASE WHEN status = 'ACTIVE' THEN 1 ELSE 0 END) AS active_sessions
FROM   gv$session
WHERE  type = 'USER'
GROUP  BY inst_id
ORDER  BY inst_id;
```

Cross-instance blocking pairs:

```sql
SELECT b.inst_id       AS blocker_inst,
       b.sid           AS blocker_sid,
       b.serial#       AS blocker_serial,
       b.username      AS blocker_user,
       w.inst_id       AS waiter_inst,
       w.sid           AS waiter_sid,
       w.serial#       AS waiter_serial,
       w.username      AS waiter_user,
       w.event,
       w.wait_class
FROM   gv$session w
JOIN   gv$session b
       ON b.inst_id = w.blocking_instance
      AND b.sid     = w.blocking_session
WHERE  w.blocking_session IS NOT NULL
ORDER  BY b.inst_id, b.sid, w.inst_id, w.sid;
```

#### E. Interpretation and Analysis

- Group or filter by `INST_ID` before aggregating; otherwise you get one row per instance and may double-count cluster totals.
- A waiter with `BLOCKING_SESSION_STATUS = 'GLOBAL'` has a blocker on another instance; join to `GV$SESSION` with `INST_ID = BLOCKING_INSTANCE`.
- `GV$SESSION` includes background sessions on every instance; filter `TYPE = 'USER'` for application analysis.

#### F. Related Views

- `V$SESSION` — local instance.
- `GV$PROCESS` — process details by `INST_ID`/`ADDR`.
- `GV$SESSTAT` — session stats by `INST_ID`/`SID`.
- `GV$SESSION_EVENT` — session events by `INST_ID`/`SID`.
- `GV$LOCK` — cluster-wide locks.
- `GV$INSTANCE` — instance metadata.

#### G. Limitations

- In a non-RAC database, `GV$SESSION` returns the same rows as `V$SESSION` with `INST_ID = 1`.
- Cross-instance joins must include `INST_ID`; omitting it multiplies rows.
- Visibility rules and serial-number caveats are the same as `V$SESSION`.
- Cluster-wide queries can be more expensive than local queries.

---

### 6.3 V$PROCESS

#### A. Overview

- **Full name:** `V$PROCESS`
- **Category:** Sessions and processes.
- **Purpose:** One row per Oracle process (foreground server process or background process), including OS process ID, process name, and PGA memory usage.
- **Type:** Dynamic performance view.
- **Scope:** Process; instance-local.
- **Currency:** Current.

#### B. What Information It Exposes

`V$PROCESS` maps Oracle sessions to operating-system processes and shows process-level memory:

- `PID` is the Oracle process ID; `SPID` is the OS process ID.
- `PNAME` is the background process name (for example, `DBW0`, `LGWR`, `PMON`); `BACKGROUND = '1'` identifies background processes.
- `ADDR` joins to `V$SESSION.PADDR`.
- PGA fields show used, allocated, freeable, and maximum PGA memory for the process.

It is useful for correlating an Oracle session with OS tools (`top`, `ps`, `perf`), and for identifying which background process is consuming memory or I/O.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `ADDR` | `RAW(4\|8)` | — | Process address | Joins to `V$SESSION.PADDR` |
| `PID` | `NUMBER` | — | Oracle process ID | Internal process identifier |
| `SPID` | `VARCHAR2(24)` | — | Operating-system process ID | Use with OS monitoring tools |
| `PNAME` | `VARCHAR2(5)` | — | Background process name | `DBW0`, `LGWR`, `PMON`, etc.; null for foreground |
| `USERNAME` | `VARCHAR2(128)` | — | Oracle username | Process owner |
| `SERIAL#` | `NUMBER` | — | Process serial number | Distinguishes reused process slots |
| `TERMINAL` | `VARCHAR2(30)` | — | Terminal | Client attribution |
| `PROGRAM` | `VARCHAR2(48)` | — | Program name | Client attribution |
| `TRACEID` | `VARCHAR2(255)` | — | Trace identifier | Diagnostic correlation |
| `TRACEFILE` | `VARCHAR2(513)` | — | Trace file name | Diagnostic correlation |
| `BACKGROUND` | `VARCHAR2(1)` | — | `1` if background, else `0` | Background vs foreground |
| `LATCHWAIT` | `VARCHAR2(16)` | — | Latch address being waited on | Latch diagnosis |
| `LATCHSPIN` | `VARCHAR2(16)` | — | Latch address being spun on | Latch diagnosis |
| `PGA_USED_MEM` | `NUMBER` | bytes | PGA memory used | Process memory |
| `PGA_ALLOC_MEM` | `NUMBER` | bytes | PGA memory allocated | Process memory |
| `PGA_FREEABLE_MEM` | `NUMBER` | bytes | Freeable PGA memory | Process memory |
| `PGA_MAX_MEM` | `NUMBER` | bytes | Maximum PGA memory used | High-water mark |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Foreground processes and their sessions:

```sql
SELECT s.sid,
       s.serial#,
       s.username,
       p.pid,
       p.spid,
       p.program,
       p.pga_used_mem,
       p.pga_alloc_mem
FROM   v$process p
JOIN   v$session s ON s.paddr = p.addr
WHERE  p.background = '0'
ORDER  BY p.pga_used_mem DESC;
```

Background processes:

```sql
SELECT pname, pid, spid, background, pga_used_mem, pga_alloc_mem
FROM   v$process
WHERE  background = '1'
ORDER  BY pname;
```

Top PGA consumers:

```sql
SELECT p.spid,
       p.pname,
       p.program,
       p.pga_used_mem / 1024 / 1024 AS used_mb,
       p.pga_alloc_mem / 1024 / 1024 AS alloc_mb,
       p.pga_max_mem / 1024 / 1024 AS max_mb
FROM   v$process p
ORDER  BY p.pga_used_mem DESC
FETCH FIRST 20 ROWS ONLY;
```

#### E. Interpretation and Analysis

- `SPID` is the link to OS-level monitoring; use it to inspect CPU, memory, and I/O of a specific Oracle process.
- A foreground process with a growing `PGA_USED_MEM` may be running a large sort/hash operation; check `V$SQL_WORKAREA_ACTIVE` and `V$TEMPSEG_USAGE`.
- Background-process PGA usage is usually small; large values may indicate an internal operation (for example, RMAN, Data Pump, or parallel recovery).
- `LATCHWAIT`/`LATCHSPIN` non-null indicates a process waiting/spinning on a latch; correlate with `V$LATCH`/`V$LATCH_MISSES`.
- `BACKGROUND = '1'` with `PNAME` null can occur for certain process types. `V$PROCESS` does not have a `DESCRIPTION` column; use `V$BGPROCESS.DESCRIPTION` for background process descriptions.

#### F. Related Views

- `V$SESSION` — session details via `PADDR = ADDR`.
- `V$BGPROCESS` — background process descriptions and error state via `PADDR`.
- `V$PROCESS_MEMORY` — detailed process memory breakdown (where available).
- `V$SESS_IO` — session I/O via `SID`.
- `GV$PROCESS` — all RAC instances.

#### G. Limitations

- It describes Oracle processes, not arbitrary OS processes.
- `SPID` may be truncated or formatted as a string; convert carefully for OS commands.
- PGA fields are process-level; a session and its process are usually 1:1 for dedicated servers, but shared-server sessions complicate the mapping.
- Instance-local; use `GV$PROCESS` for RAC.
- Process addresses are not stable across restarts.

---

### 6.4 V$SESSION_CONNECT_INFO

#### A. Overview

- **Full name:** `V$SESSION_CONNECT_INFO`
- **Category:** Sessions and processes (client/network information).
- **Purpose:** Network connection information for logged-in sessions: authentication type, client library/version, driver, character set, and Oracle Net banners.
- **Type:** Dynamic performance view.
- **Scope:** Session.
- **Currency:** Current.

#### B. What Information It Exposes

This view helps answer: *What client is connected, through what driver, with what character set and authentication method?* It is useful for:

- identifying legacy or unexpected client versions/drivers;
- diagnosing character-set issues;
- confirming authentication type (database, OS, network, proxy);
- distinguishing thin JDBC, OCI, and instant-client connections.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SID` | `NUMBER` | — | Session identifier | Joins to `V$SESSION.SID` |
| `SERIAL#` | `NUMBER` | — | Session serial number | Joins to `V$SESSION.SERIAL#` |
| `AUTHENTICATION_TYPE` | `VARCHAR2(26)` | — | Authentication method | `DATABASE`, `OS`, `NETWORK`, `PROXY`, `PASSWORD`, etc. |
| `OSUSER` | `VARCHAR2(128)` | — | External username | OS identity |
| `NETWORK_SERVICE_BANNER` | `VARCHAR2(4000)` | — | Oracle Net service banners | One row per banner; client/network stack detail |
| `CLIENT_CHARSET` | `VARCHAR2(40)` | — | Client character set | From `NLS_LANG` or OCI; `Unknown` for some clients |
| `CLIENT_CONNECTION` | `VARCHAR2(13)` | — | `Heterogeneous` or `Homogeneous` | Connection type |
| `CLIENT_OCI_LIBRARY` | `VARCHAR2(27)` | — | OCI library type | `Home-based`, instant client variants, `Unknown` |
| `CLIENT_VERSION` | `VARCHAR2(40)` | — | Client library version | Version mismatch diagnosis |
| `CLIENT_DRIVER` | `VARCHAR2(30)` | — | Client driver | Null for pooled connections |
| `CLIENT_LOBATTR` | `VARCHAR2(23)` | — | Client LOB flags | LOB behavior |
| `CLIENT_REGID` | `NUMBER` | — | Query-cache registration ID | Client-side caching |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Client inventory:

```sql
SELECT s.sid,
       s.serial#,
       s.username,
       c.authentication_type,
       c.client_driver,
       c.client_version,
       c.client_charset,
       c.client_oci_library,
       c.client_connection
FROM   v$session s
LEFT   JOIN v$session_connect_info c
       ON c.sid = s.sid
      AND c.serial# = s.serial#
WHERE  s.type = 'USER'
ORDER  BY s.sid;
```

Client version distribution:

```sql
SELECT client_version,
       client_driver,
       COUNT(*) AS sessions
FROM   v$session_connect_info
GROUP  BY client_version, client_driver
ORDER  BY sessions DESC;
```

#### E. Interpretation and Analysis

- A mix of client versions/drivers can explain behavior differences between applications; some drivers set different NLS or fetch behavior.
- `CLIENT_CHARSET = 'Unknown'` is common for older clients or JDBC thin connections; do not interpret it as an error by itself.
- Oracle Net banners can reveal middle-tier or connection-pooling components.
- Authentication type helps explain privilege context (OS authentication, proxy, global user).

#### F. Related Views

- `V$SESSION` — session identity and status.
- `V$SESSION_CONNECT_INFO` — connection details.
- `V$PROCESS` — OS process details.
- `NLS_SESSION_PARAMETERS` / `V$NLS_PARAMETERS` — session NLS settings.
- `DBA_USERS` — authentication and account status.

#### G. Limitations

- Some fields are `NULL` or `Unknown` for older clients, thin drivers, or pooled connections.
- One session can produce multiple rows because of multiple network service banners.
- It does not show the full connection string or password/credential information.
- Instance-local; use `GV$SESSION_CONNECT_INFO` for RAC.

---

### 6.5 V$SESSION_LONGOPS

#### A. Overview

- **Full name:** `V$SESSION_LONGOPS`
- **Category:** Sessions and processes (long-running operations).
- **Purpose:** Progress information for operations running longer than approximately six seconds.
- **Type:** Dynamic performance view.
- **Scope:** Session/operation.
- **Currency:** Current, updated periodically.

#### B. What Information It Exposes

`V$SESSION_LONGOPS` reports operations such as:

- long-running SQL statements (when the optimizer and statistics permit progress reporting);
- index creation/rebuild;
- table scans;
- RMAN backup/restore operations;
- parallel query;
- Data Pump operations (where instrumented);
- other server operations that register progress.

Columns such as `SOFAR`, `TOTALWORK`, and `UNITS` provide progress; `TIME_REMAINING` and `ELAPSED_SECONDS` provide timing. `SQL_ID`/`SQL_EXEC_ID` tie the operation to SQL Monitoring where available.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SID` | `NUMBER` | — | Session processing the operation | Main session for parallel operations |
| `SERIAL#` | `NUMBER` | — | Session serial number | Disambiguates SID reuse |
| `OPNAME` | `VARCHAR2(64)` | — | Operation name | For example, `Table Scan`, `Index Create` |
| `TARGET` | `VARCHAR2(64)` | — | Object being operated on | Table/index name |
| `SOFAR` | `NUMBER` | `UNITS` | Work done so far | Progress numerator |
| `TOTALWORK` | `NUMBER` | `UNITS` | Total work | Progress denominator |
| `UNITS` | `VARCHAR2(32)` | — | Unit of `SOFAR`/`TOTALWORK` | Blocks, rows, bytes, etc. |
| `START_TIME` | `DATE` | date/time | Operation start | Duration |
| `LAST_UPDATE_TIME` | `DATE` | date/time | Last statistics update | Freshness |
| `TIME_REMAINING` | `NUMBER` | seconds | Estimated seconds remaining | Progress estimate |
| `ELAPSED_SECONDS` | `NUMBER` | seconds | Seconds elapsed | Duration |
| `MESSAGE` | `VARCHAR2(512)` | — | Human-readable progress message | Quick status |
| `USERNAME` | `VARCHAR2(30)` | — | User performing the operation | Attribution |
| `SQL_ID` | `VARCHAR2(13)` | — | Associated SQL ID | Link to SQL |
| `SQL_EXEC_START` | `DATE` | date/time | SQL execution start | Execution identification |
| `SQL_EXEC_ID` | `NUMBER` | — | SQL execution ID | Link to `V$SQL_MONITOR` |
| `SQL_PLAN_LINE_ID` | `NUMBER` | — | Plan line ID | Link to `V$SQL_PLAN` |
| `QCSID` | `NUMBER` | — | Parallel query coordinator SID | Parallel operation attribution |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Current long operations:

```sql
SELECT sid,
       serial#,
       opname,
       target,
       sofar,
       totalwork,
       units,
       ROUND(100 * sofar / NULLIF(totalwork, 0), 1) AS pct_done,
       time_remaining,
       elapsed_seconds,
       sql_id,
       message
FROM   v$session_longops
WHERE  totalwork > 0
ORDER  BY start_time DESC;
```

Long operations for one session:

```sql
SELECT opname, target, sofar, totalwork, units,
       time_remaining, elapsed_seconds, message
FROM   v$session_longops
WHERE  sid = :sid
AND    serial# = :serial
ORDER  BY start_time DESC;
```

Join to SQL text:

```sql
SELECT l.sid,
       l.serial#,
       l.opname,
       l.target,
       l.sofar,
       l.totalwork,
       l.units,
       l.time_remaining,
       q.sql_text
FROM   v$session_longops l
LEFT   JOIN v$sql q
       ON q.sql_id = l.sql_id
      AND q.child_number = 0
WHERE  l.totalwork > 0
ORDER  BY l.start_time DESC;
```

#### E. Interpretation and Analysis

- `SOFAR/TOTALWORK` gives the progress fraction, but `TOTALWORK` can be an estimate; a progress percentage of 99% can persist for a long time.
- `TIME_REMAINING` is an estimate based on current throughput; it can be wrong if the workload changes.
- A long operation with `TIME_REMAINING` not decreasing may be stuck on I/O or contention; check `V$SESSION_WAIT`/ASH.
- `OPNAME`/`TARGET` identify the operation; `SQL_ID` links to the SQL and plan.
- Parallel operations may show progress under the coordinator (`QCSID`) rather than each parallel server.

#### F. Related Views

- `V$SESSION` — session status/waits.
- `V$SQL` / `V$SQL_MONITOR` — SQL detail and live monitoring (Tuning Pack for SQL Monitor).
- `V$SESSION_LONGOPS` — operation progress.
- `V$RMAN_STATUS` / `V$BACKUP_ASYNC_IO` — RMAN-specific progress.
- `V$ACTIVE_SESSION_HISTORY` — sampled activity.

#### G. Limitations

- Only operations longer than about 6 seconds are reported.
- Not every operation is instrumented or reports meaningful progress.
- Query progress for SQL requires cost-based optimization and sufficient statistics/timing.
- Rows can persist after completion; filter by `TIME_REMAINING > 0` or `LAST_UPDATE_TIME` for current operations.
- `TOTALWORK` can be zero or estimated; handle division by zero.
- Instance-local; use `GV$SESSION_LONGOPS` for RAC.

---

### 6.6 V$LOCK

#### A. Overview

- **Full name:** `V$LOCK`
- **Category:** Sessions and processes (locking).
- **Purpose:** Locks currently held or requested by sessions, with lock type, IDs, mode, request mode, and blocking state.
- **Type:** Dynamic performance view.
- **Scope:** Session/lock.
- **Currency:** Current.

#### B. What Information It Exposes

`V$LOCK` shows the lock manager's current state. For each lock it reports:

- which session holds or requests it (`SID`);
- the lock type (`TM`, `TX`, `UL`, and many system types);
- the lock identifiers (`ID1`, `ID2`), whose meaning depends on `TYPE`;
- the held mode (`LMODE`) and requested mode (`REQUEST`);
- how long the current mode has been held (`CTIME`);
- whether the lock is blocking others (`BLOCK`).

It is the core view for diagnosing enqueue contention, especially `TM` (table) and `TX` (transaction) locks.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SID` | `NUMBER` | — | Session holding/requesting the lock | Joins to `V$SESSION.SID` |
| `TYPE` | `VARCHAR2(2)` | — | Lock type | `TM` table, `TX` transaction, `UL` user, plus system locks |
| `ID1` | `NUMBER` | — | Lock identifier 1 | Type-specific; for `TM`, the object ID; for `TX`, undo segment/slot information |
| `ID2` | `NUMBER` | — | Lock identifier 2 | Type-specific; for `TX`, the transaction sequence |
| `LMODE` | `NUMBER` | mode | Held lock mode | `0` none, `1` null, `2` row-S, `3` row-X, `4` share, `5` S/Row-X, `6` exclusive |
| `REQUEST` | `NUMBER` | mode | Requested lock mode | `>0` when waiting/requesting |
| `CTIME` | `NUMBER` | seconds | Seconds since the current mode was granted | How long the lock has been held |
| `BLOCK` | `NUMBER` | — | Whether the lock blocks others | `0` no, `1` yes, `2` may block remote (RAC) |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Locks that are blocking or waiting:

```sql
SELECT l.sid,
       s.serial#,
       s.username,
       l.type,
       l.id1,
       l.id2,
       l.lmode,
       l.request,
       l.ctime,
       l.block,
       s.event,
       s.wait_class
FROM   v$lock l
JOIN   v$session s ON s.sid = l.sid
WHERE  l.block = 1
OR     l.request > 0
ORDER  BY l.block DESC, l.ctime DESC;
```

Find the object behind a TM lock:

```sql
SELECT l.sid,
       s.username,
       l.type,
       l.id1,
       o.owner,
       o.object_name,
       o.object_type,
       l.lmode,
       l.request
FROM   v$lock l
JOIN   v$session s ON s.sid = l.sid
LEFT   JOIN dba_objects o
       ON o.object_id = l.id1
WHERE  l.type = 'TM'
AND    (l.block = 1 OR l.request > 0)
ORDER  BY l.sid;
```

Blocking pairs:

```sql
SELECT b.sid           AS blocker_sid,
       b.serial#       AS blocker_serial,
       bu.username     AS blocker_user,
       w.sid           AS waiter_sid,
       w.serial#       AS waiter_serial,
       wu.username     AS waiter_user,
       w.event,
       w.wait_class
FROM   v$lock b
JOIN   v$lock w
       ON w.id1 = b.id1
      AND w.id2 = b.id2
      AND w.type = b.type
      AND w.request > 0
      AND b.lmode > 0
JOIN   v$session bu ON bu.sid = b.sid
JOIN   v$session wu ON wu.sid = w.sid
WHERE  b.block = 1
ORDER  BY b.sid, w.sid;
```

#### E. Interpretation and Analysis

- `REQUEST > 0` and `LMODE = 0` indicates a session waiting for a lock it does not hold. `LMODE > 0` and `BLOCK = 1` indicates a holder blocking others.
- For `TM` locks, `ID1` is the object ID; join to `DBA_OBJECTS.OBJECT_ID`. `TM` contention is often caused by unindexed foreign keys, `LOCK TABLE`, DDL, or conflicting DML.
- For `TX` locks, `ID1` encodes the undo segment and slot, and `ID2` is the transaction sequence. Use `V$LOCKED_OBJECT` or `V$TRANSACTION` to map to the transaction/row.
- `CTIME` tells you how long the lock has been held, not how long the waiter has waited. For wait duration, use `V$SESSION.LAST_CALL_ET`/`WAIT_TIME_MICRO` or ASH.
- `BLOCK = 2` is RAC-specific: the lock is not blocking local processes but may block remote ones.
- Lock waits are normal in small doses; sustained contention is the problem. Compare with application concurrency and transaction duration.

#### F. Related Views

- `V$LOCKED_OBJECT` — object-level DML locks with object/session details.
- `V$SESSION` — session identity, event, blocking session.
- `V$TRANSACTION` — transaction details via `SES_ADDR`.
- `V$ENQUEUE_LOCK` / `V$ENQUEUE_STAT` — enqueue details/statistics (where available).
- `DBA_BLOCKERS` / `DBA_WAITERS` — simple blocker/waiter views.
- `V$WAIT_CHAINS` — blocking chains (where available).
- `GV$LOCK` — cluster-wide locks.

#### G. Limitations

- `V$LOCK` shows current locks only; it does not retain history.
- `ID1`/`ID2` meanings are type-specific; do not interpret them generically.
- It does not show the exact row for a `TX` lock; use `V$SESSION.ROW_WAIT_*` or `V$LOCKED_OBJECT` for object-level detail.
- Some lock types are internal/system locks; filter to user-relevant types for contention analysis.
- Instance-local; use `GV$LOCK` for RAC.
- Visibility can be restricted.

---

### 6.7 V$LOCKED_OBJECT

#### A. Overview

- **Full name:** `V$LOCKED_OBJECT`
- **Category:** Sessions and processes (object-level locks).
- **Purpose:** Objects currently locked by DML transactions, with the locking session and lock mode.
- **Type:** Dynamic performance view.
- **Scope:** Object/session.
- **Currency:** Current.

#### B. What Information It Exposes

`V$LOCKED_OBJECT` is a more convenient view than `V$LOCK` for answering: *Which table is locked, and by whom?* It reports:

- the object ID and locking session;
- the Oracle and OS usernames;
- the OS process;
- the lock mode.

It is especially useful for `TM` lock contention and for finding the object behind a blocking transaction.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `XIDUSN` | `NUMBER` | — | Undo segment number | Transaction identity component |
| `XIDSLOT` | `NUMBER` | — | Slot number | Transaction identity component |
| `XIDSQN` | `NUMBER` | — | Sequence number | Transaction identity component |
| `OBJECT_ID` | `NUMBER` | — | Locked object ID | Joins to `DBA_OBJECTS.OBJECT_ID` |
| `SESSION_ID` | `NUMBER` | — | Locking session ID | Joins to `V$SESSION.SID` |
| `ORACLE_USERNAME` | `VARCHAR2(128)` | — | Oracle username | Attribution |
| `OS_USER_NAME` | `VARCHAR2(128)` | — | OS username | Attribution |
| `PROCESS` | `VARCHAR2(24)` | — | OS process | Attribution |
| `LOCKED_MODE` | `NUMBER` | mode | Lock mode | `2` row-S, `3` row-X, `4` share, `5` S/Row-X, `6` exclusive |

#### D. Example SQL Queries

Locked objects with session details:

```sql
SELECT lo.session_id,
       s.serial#,
       s.username,
       s.status,
       o.owner,
       o.object_name,
       o.object_type,
       lo.locked_mode,
       lo.oracle_username,
       lo.os_user_name,
       lo.process
FROM   v$locked_object lo
JOIN   v$session s ON s.sid = lo.session_id
JOIN   dba_objects o ON o.object_id = lo.object_id
ORDER  BY lo.session_id, o.owner, o.object_name;
```

Tables with DML lock contention:

```sql
SELECT o.owner,
       o.object_name,
       COUNT(*) AS locked_sessions,
       MIN(lo.locked_mode) AS min_mode,
       MAX(lo.locked_mode) AS max_mode
FROM   v$locked_object lo
JOIN   dba_objects o ON o.object_id = lo.object_id
GROUP  BY o.owner, o.object_name
ORDER  BY locked_sessions DESC;
```

#### E. Interpretation and Analysis

- A table with many locked sessions and a high lock mode may be the center of an application contention problem.
- The `XIDUSN`/`XIDSLOT`/`XIDSQN` triple identifies the transaction; join to `V$TRANSACTION` on the same triple to see undo usage and status.
- `LOCKED_MODE` values follow the lock-mode scale; a mode 6 (exclusive) lock is stronger than mode 3 (row-X), but DML on the same table can still coexist at lower modes.
- The view reports objects locked by DML, not every lock; use `V$LOCK` for enqueues/latches.
- The blocking session may not be the same as the locking session in a multi-level chain; use `V$SESSION.BLOCKING_SESSION`/`FINAL_BLOCKING_SESSION`.

#### F. Related Views

- `V$LOCK` — all locks, including system locks.
- `V$TRANSACTION` — transaction status/undo usage via XID columns.
- `V$SESSION` — session details via `SESSION_ID`.
- `DBA_OBJECTS` — object metadata via `OBJECT_ID`.
- `DBA_BLOCKERS` / `DBA_WAITERS` — simplified blocking views.

#### G. Limitations

- Only object-level DML locks, not all lock types.
- A session can appear multiple times if it locks multiple objects.
- Does not show the exact row; use `V$SESSION.ROW_WAIT_*` for row-level detail.
- Locks disappear when the transaction commits/rolls back or the session ends.
- Instance-local; use `GV$LOCKED_OBJECT` for RAC.

---

### 6.8 V$TRANSACTION

#### A. Overview

- **Full name:** `V$TRANSACTION`
- **Category:** Sessions and processes (transactions).
- **Purpose:** Active transactions, their undo usage, status, start time, and I/O activity.
- **Type:** Dynamic performance view.
- **Scope:** Transaction.
- **Currency:** Current.

#### B. What Information It Exposes

`V$TRANSACTION` shows what each active transaction is doing:

- transaction ID (`XIDUSN`, `XIDSLOT`, `XIDSQN`, `XID`);
- status (`ACTIVE`, `COMMITTED`, `ROLLBACK`, `UNKNOWN`);
- start time/SCN;
- undo blocks and undo records used;
- logical/physical I/O and consistent gets/changes;
- whether it is parallel (`PTX`), recursive, no-undo, or a space transaction;
- the owning session address (`SES_ADDR`).

It is central to undo pressure, long-running transaction, and undo-retention investigations.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `ADDR` | `RAW(4\|8)` | — | Transaction state address | Internal; can join to other transaction views |
| `XID` | `RAW(8)` | — | Transaction ID | Compact transaction identifier |
| `XIDUSN` | `NUMBER` | — | Undo segment number | Transaction identity; joins to `V$LOCK.ID1` components |
| `XIDSLOT` | `NUMBER` | — | Slot number | Transaction identity |
| `XIDSQN` | `NUMBER` | — | Sequence number | Transaction identity |
| `STATUS` | `VARCHAR2(16)` | — | `ACTIVE`, `COMMITTED`, `ROLLBACK`, `UNKNOWN` | Transaction state |
| `START_TIME` | `VARCHAR2(20)` | — | Start time as a string | Human-readable, not a `DATE` |
| `START_DATE` | `DATE` | date/time | Start time as a `DATE` | Use for duration calculations |
| `START_SCN` | `NUMBER` | SCN | Start SCN | Transaction age/ordering |
| `SES_ADDR` | `RAW(4\|8)` | — | Owning session address | Joins to `V$SESSION.SADDR` |
| `USED_UBLK` | `NUMBER` | blocks | Undo blocks used | Undo consumption |
| `USED_UREC` | `NUMBER` | records | Undo records used | Undo consumption |
| `LOG_IO` | `NUMBER` | — | Logical I/O | Work done |
| `PHY_IO` | `NUMBER` | — | Physical I/O | Work done |
| `CR_GET` | `NUMBER` | — | Consistent gets | Work done |
| `CR_CHANGE` | `NUMBER` | — | Consistent changes | Work done |
| `NAME` | `VARCHAR2(256)` | — | Named transaction name | Set via `DBMS_TRANSACTION` |
| `PTX` | `VARCHAR2(3)` | — | `YES` if parallel | Parallel transaction |
| `RECURSIVE` | `VARCHAR2(3)` | — | `YES` if recursive | Recursive transaction |
| `NOUNDO` | `VARCHAR2(3)` | — | `YES` if no-undo | Special transaction |
| `SPACE` | `VARCHAR2(3)` | — | `YES` if space transaction | Special transaction |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Active transactions with their sessions:

```sql
SELECT s.sid,
       s.serial#,
       s.username,
       t.xid,
       t.status,
       t.start_date,
       ROUND((SYSDATE - t.start_date) * 24 * 60, 1) AS minutes_open,
       t.used_ublk,
       t.used_urec,
       t.log_io,
       t.phy_io
FROM   v$transaction t
JOIN   v$session s ON s.saddr = t.ses_addr
ORDER  BY t.start_date;
```

Longest-running transactions:

```sql
SELECT s.sid,
       s.serial#,
       s.username,
       t.start_date,
       ROUND((SYSDATE - t.start_date) * 24, 2) AS hours_open,
       t.used_ublk,
       t.used_urec
FROM   v$transaction t
JOIN   v$session s ON s.saddr = t.ses_addr
ORDER  BY t.start_date
FETCH FIRST 20 ROWS ONLY;
```

Undo usage by transaction:

```sql
SELECT t.xid,
       s.username,
       t.used_ublk,
       t.used_urec,
       t.status
FROM   v$transaction t
JOIN   v$session s ON s.saddr = t.ses_addr
ORDER  BY t.used_ublk DESC
FETCH FIRST 20 ROWS ONLY;
```

#### E. Interpretation and Analysis

- A long-running active transaction holds undo and can cause undo tablespace growth and `ORA-01555` risk for long queries. Check `V$UNDOSTAT` and `DBA_UNDO_EXTENTS`.
- `USED_UBLK`/`USED_UREC` growing quickly indicates a large or long transaction; monitor against undo tablespace capacity.
- `STATUS = 'COMMITTED'` means the transaction has committed but undo may not yet be cleaned up; it can still affect undo/space.
- `PTX = 'YES'` indicates a parallel transaction; it may have multiple parent/child relationships and undo across parallel servers.
- `START_DATE` is the right column for duration; `START_TIME` is a string.
- A transaction with no owning session (`SES_ADDR` not matching) may be a prepared/distributed transaction or a background operation; investigate with `DBA_2PC_PENDING`/`DBA_2PC_NEIGHBORS` if relevant.

#### F. Related Views

- `V$SESSION` — owner session via `SADDR = SES_ADDR`.
- `V$LOCK` — locks held by the transaction (`TX` locks).
- `V$LOCKED_OBJECT` — objects locked by the transaction (XID columns).
- `V$UNDOSTAT` — undo interval statistics.
- `V$ROLLSTAT` — rollback/undo segment statistics.
- `DBA_UNDO_EXTENTS` — undo extent usage.
- `DBA_2PC_PENDING` / `DBA_2PC_NEIGHBORS` — distributed transactions.

#### G. Limitations

- Shows current transactions; committed/rolled-back transactions disappear after cleanup.
- Undo usage is a snapshot; it changes quickly.
- `START_TIME` is a string; use `START_DATE` for arithmetic.
- Some special transaction types (`PTX`, `NOUNDO`, `SPACE`) need specialized interpretation.
- Instance-local; use `GV$TRANSACTION` for RAC.

---

### 6.9 V$RESOURCE_LIMIT

#### A. Overview

- **Full name:** `V$RESOURCE_LIMIT`
- **Category:** Sessions and processes (resource limits).
- **Purpose:** Current and maximum utilization of Oracle resources such as processes, sessions, and DML locks, with configured limits.
- **Type:** Dynamic performance view.
- **Scope:** Instance.
- **Currency:** Current, with `MAX_UTILIZATION` since startup.

#### B. What Information It Exposes

`V$RESOURCE_LIMIT` answers: *How close is the instance to a resource limit?* It reports rows for resources such as:

- `processes`
- `sessions`
- `enqueue_locks`
- `enqueue_resources`
- `dml_locks`
- `transactions`
- `ges_*` / `ges_procs` (RAC)
- `job_queue_processes`
- `parallel_max_servers`

For each, it shows current utilization, maximum utilization since startup, initial allocation, and the limit value. It is the view to check before an `ORA-00018` (maximum number of sessions exceeded) or `ORA-00020` (maximum number of processes exceeded).

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `RESOURCE_NAME` | `VARCHAR2(128)` | — | Resource name | `processes`, `sessions`, `dml_locks`, etc. |
| `CURRENT_UTILIZATION` | `NUMBER` | count | Current usage | Compare with limit |
| `MAX_UTILIZATION` | `NUMBER` | count | Maximum since instance startup | Capacity high-water |
| `INITIAL_ALLOCATION` | `VARCHAR2(40)` | — | Initial allocation | May be `UNLIMITED` |
| `LIMIT_VALUE` | `VARCHAR2(40)` | — | Maximum allowed | May be `UNLIMITED`; exceeding causes errors |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Resource utilization versus limits:

```sql
SELECT resource_name,
       current_utilization,
       max_utilization,
       initial_allocation,
       limit_value
FROM   v$resource_limit
ORDER  BY resource_name;
```

Sessions and processes headroom:

```sql
SELECT resource_name,
       current_utilization,
       max_utilization,
       limit_value,
       CASE
         WHEN limit_value = 'UNLIMITED' THEN NULL
         ELSE ROUND(100 * current_utilization / TO_NUMBER(limit_value), 2)
       END AS pct_used
FROM   v$resource_limit
WHERE  resource_name IN ('processes', 'sessions')
ORDER  BY resource_name;
```

Resources at or near their maximum:

```sql
SELECT resource_name,
       current_utilization,
       max_utilization,
       limit_value,
       limit_num
FROM (
  SELECT resource_name,
         current_utilization,
         max_utilization,
         limit_value,
         CASE
           WHEN limit_value <> 'UNLIMITED' THEN TO_NUMBER(limit_value)
         END AS limit_num
  FROM   v$resource_limit
)
WHERE  limit_num > 0
AND    current_utilization >= 0.8 * limit_num
ORDER  BY current_utilization / limit_num DESC;
```

#### E. Interpretation and Analysis

- `CURRENT_UTILIZATION / LIMIT_VALUE` is the pressure ratio. A ratio near 1 means new sessions/processes may fail.
- `MAX_UTILIZATION` shows the historical high-water since startup, which is useful for capacity planning even if current usage is low.
- `processes` and `sessions` are related but not identical; `sessions` is usually derived from `processes` plus recursive sessions. Check both.
- `dml_locks` exhaustion causes `ORA-00054`/`ORA-00060`-style problems; high concurrent DML can consume them.
- `enqueue_locks`/`enqueue_resources` pressure can cause `ORA-00054`/`ORA-04021`-style waits.
- Do not conclude that a high ratio is a problem without checking the trend; a short spike may be normal.

#### F. Related Views

- `V$PARAMETER` — `processes`, `sessions`, `dml_locks`, `transactions`.
- `V$LICENSE` — session/user license limits.
- `V$SESSION` — current sessions.
- `V$PROCESS` — current processes.
- `DBA_HIST_RESOURCE_LIMIT` — historical snapshot values.

#### G. Limitations

- `INITIAL_ALLOCATION` and `LIMIT_VALUE` are strings; `UNLIMITED` requires special handling.
- `MAX_UTILIZATION` resets at startup.
- It does not show OS-level limits (process ulimits, file descriptors, memory).
- Some resource names are version/configuration-specific.
- Instance-local; use `GV$RESOURCE_LIMIT` for RAC.

---

### 6.10 V$SESS_IO (additional)

#### A. Overview

- **Full name:** `V$SESS_IO`
- **Category:** Sessions and processes (session I/O).
- **Purpose:** Per-session I/O counters: block gets, consistent gets, physical reads, block changes, and consistent changes.
- **Type:** Dynamic performance view.
- **Scope:** Session.
- **Currency:** Cumulative for the session.

#### B. What Information It Exposes

`V$SESS_IO` is a compact session I/O profile. It is useful for ranking sessions by logical or physical I/O and for comparing a session's I/O with its elapsed time or SQL work.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SID` | `NUMBER` | — | Session identifier | Joins to `V$SESSION.SID` |
| `BLOCK_GETS` | `NUMBER` | blocks | Current-mode block gets | DML/index block access |
| `CONSISTENT_GETS` | `NUMBER` | blocks | Consistent-mode gets | Query reads |
| `PHYSICAL_READS` | `NUMBER` | blocks | Physical reads | Disk I/O |
| `BLOCK_CHANGES` | `NUMBER` | blocks | Blocks changed | DML intensity |
| `CONSISTENT_CHANGES` | `NUMBER` | — | Consistent changes | Undo/read consistency work |
| `OPTIMIZED_PHYSICAL_READS` | `NUMBER` | blocks | Physical reads from Database Smart Flash Cache | Flash cache effectiveness |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Top sessions by physical reads:

```sql
SELECT s.sid,
       s.serial#,
       s.username,
       i.physical_reads,
       i.block_gets,
       i.consistent_gets,
       i.block_changes
FROM   v$sess_io i
JOIN   v$session s ON s.sid = i.sid
ORDER  BY i.physical_reads DESC
FETCH FIRST 20 ROWS ONLY;
```

Session I/O for one SID:

```sql
SELECT sid, block_gets, consistent_gets, physical_reads,
       block_changes, consistent_changes, optimized_physical_reads
FROM   v$sess_io
WHERE  sid = :sid;
```

Logical reads per physical read:

```sql
SELECT s.sid,
       s.username,
       i.block_gets + i.consistent_gets AS logical_reads,
       i.physical_reads,
       ROUND((i.block_gets + i.consistent_gets) / NULLIF(i.physical_reads, 0), 2) AS lio_per_pio
FROM   v$sess_io i
JOIN   v$session s ON s.sid = i.sid
WHERE  i.physical_reads > 0
ORDER  BY i.physical_reads DESC
FETCH FIRST 20 ROWS ONLY;
```

#### E. Interpretation and Analysis

- A high logical-to-physical ratio is generally cache-friendly, but it is not automatically good; a statement doing millions of logical reads may still be inefficient.
- A session with high `BLOCK_CHANGES` is doing DML; check commits and undo usage.
- `OPTIMIZED_PHYSICAL_READS` indicates reads served by Database Smart Flash Cache (if configured); compare with total physical reads.
- Session counters are cumulative; use deltas for a window.

#### F. Related Views

- `V$SESSION` — session identity.
- `V$SESSTAT` — broader session statistics.
- `V$SESSION_EVENT` — wait profile.
- `V$SQLSTATS` — SQL-level I/O.
- `V$FILESTAT` / `V$IOSTAT_FILE` — file-level I/O.

#### G. Limitations

- Session-scoped; lost when the session ends.
- Counts blocks, not bytes or rows.
- Cumulative; use deltas.
- Does not attribute I/O to individual SQL statements; use `V$SQLSTATS`/`V$SQL` for that.
- Instance-local; use `GV$SESS_IO` for RAC.

---

## 7. SQL and Execution Statistics Views

This section covers the views that answer: *Which SQL statements are consuming resources, what plans are they using, how much of the work happens at each plan step, and what is in the shared pool?*

### 7.1 V$SQL

#### A. Overview

- **Full name:** `V$SQL`
- **Category:** SQL and execution statistics.
- **Purpose:** One row per **child cursor** in the shared pool: SQL text, execution statistics, plan hash, parse/load information, waits, and memory usage.
- **Type:** Dynamic performance view.
- **Scope:** Child cursor (SQL statement + child number); shared pool.
- **Currency:** Cumulative for the life of the cursor, while it remains in the shared pool.

#### B. What Information It Exposes

`V$SQL` is the primary live SQL statistics view. For each child cursor it reports:

- identity: `SQL_ID`, `CHILD_NUMBER`, `ADDRESS`, `HASH_VALUE`, `PLAN_HASH_VALUE`;
- text: first 1,000 characters in `SQL_TEXT`, full text in `SQL_FULLTEXT`;
- execution counts: `EXECUTIONS`, `FETCHES`, `END_OF_FETCH_COUNT`, `PARSE_CALLS`, `LOADS`, `INVALIDATIONS`;
- resource usage: `BUFFER_GETS`, `DISK_READS`, `DIRECT_WRITES`, `CPU_TIME`, `ELAPSED_TIME`, `ROWS_PROCESSED`, `SORTS`;
- wait components: `APPLICATION_WAIT_TIME`, `CONCURRENCY_WAIT_TIME`, `CLUSTER_WAIT_TIME`, `USER_IO_WAIT_TIME`, `PLSQL_EXEC_TIME`, `JAVA_EXEC_TIME`;
- memory: `SHARABLE_MEM`, `PERSISTENT_MEM`, `RUNTIME_MEM`;
- attribution: `PARSING_SCHEMA_NAME`, `MODULE`, `ACTION`, `SERVICE`, `PROGRAM_ID`, `PROGRAM_LINE#`;
- cursor behavior: `IS_BIND_SENSITIVE`, `IS_BIND_AWARE`, `IS_OBSOLETE`, `SQL_PROFILE`.

A parent SQL statement can have multiple child cursors when the optimizer environment, bind metadata, or other sharing criteria differ. `V$SQL` shows each child separately; `V$SQLAREA` and `V$SQLSTATS` aggregate at the statement level.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SQL_TEXT` | `VARCHAR2(1000)` | — | First 1,000 characters of SQL | Display/debug; use `SQL_FULLTEXT` for the whole statement |
| `SQL_FULLTEXT` | `CLOB` | — | Full SQL text | Canonical statement text |
| `SQL_ID` | `VARCHAR2(13)` | — | SQL identifier | Primary join key to plan/stat/AWR views |
| `CHILD_NUMBER` | `NUMBER` | — | Child cursor number | Distinguishes plans/environments for the same SQL |
| `SHARABLE_MEM` | `NUMBER` | bytes | Shared memory used by the child | Shared-pool pressure |
| `PERSISTENT_MEM` | `NUMBER` | bytes | Fixed memory for the cursor lifetime | Shared-pool pressure |
| `RUNTIME_MEM` | `NUMBER` | bytes | Runtime memory for the cursor | Shared-pool pressure |
| `SORTS` | `NUMBER` | count | Sorts performed | Sort activity |
| `VERSION_COUNT` | `NUMBER` | count | Number of child cursors for the parent | Child-cursor bloat |
| `LOADED_VERSIONS` | `NUMBER` | count | Child cursors currently loaded | Shared-pool behavior |
| `OPEN_VERSIONS` | `NUMBER` | count | Child cursors currently open | Cursor activity |
| `USERS_OPENING` | `NUMBER` | count | Users with the cursor open | Cursor sharing |
| `FETCHES` | `NUMBER` | count | Fetches | Fetch behavior |
| `EXECUTIONS` | `NUMBER` | count | Executions | Work volume |
| `PX_SERVERS_EXECUTIONS` | `NUMBER` | count | Parallel execution server executions | Parallel work |
| `END_OF_FETCH_COUNT` | `NUMBER` | count | Executions fetched to completion | Completion rate |
| `USERS_EXECUTING` | `NUMBER` | count | Users currently executing the cursor | Concurrency |
| `LOADS` | `NUMBER` | count | Load/reload count | Library cache churn |
| `FIRST_LOAD_TIME` | `VARCHAR2` | — | First load time (formatted string) | Age of the cursor |
| `LAST_LOAD_TIME` | `VARCHAR2` | — | Last load time (formatted string) | Reload behavior |
| `LAST_ACTIVE_TIME` | `DATE` | date/time | Last active time | Recency |
| `INVALIDATIONS` | `NUMBER` | count | Invalidations | DDL/statistics changes |
| `PARSE_CALLS` | `NUMBER` | count | Parse calls | Parse pressure |
| `DISK_READS` | `NUMBER` | blocks | Physical reads | I/O cost |
| `DIRECT_WRITES` | `NUMBER` | blocks | Direct writes | Direct-path operations |
| `BUFFER_GETS` | `NUMBER` | blocks | Logical reads (buffer gets) | CPU/cache cost |
| `APPLICATION_WAIT_TIME` | `NUMBER` | microseconds | Application wait time | Wait component |
| `CONCURRENCY_WAIT_TIME` | `NUMBER` | microseconds | Concurrency wait time | Wait component |
| `CLUSTER_WAIT_TIME` | `NUMBER` | microseconds | Cluster wait time | RAC wait component |
| `USER_IO_WAIT_TIME` | `NUMBER` | microseconds | User I/O wait time | I/O wait component |
| `PLSQL_EXEC_TIME` | `NUMBER` | microseconds | PL/SQL execution time | PL/SQL cost |
| `JAVA_EXEC_TIME` | `NUMBER` | microseconds | Java execution time | Java cost |
| `ROWS_PROCESSED` | `NUMBER` | rows | Rows processed | Result size |
| `COMMAND_TYPE` | `NUMBER` | — | SQL command type | Statement class |
| `OPTIMIZER_MODE` | `VARCHAR2` | — | Optimizer mode | Plan environment |
| `PARSING_SCHEMA_NAME` | `VARCHAR2(128)` | — | Parsing schema | Attribution |
| `MODULE` | `VARCHAR2(64)` | — | Module at parse time | Application attribution |
| `ACTION` | `VARCHAR2(64)` | — | Action at parse time | Application attribution |
| `CPU_TIME` | `NUMBER` | microseconds | CPU time for parse/execute/fetch | CPU cost |
| `ELAPSED_TIME` | `NUMBER` | microseconds | Elapsed time for parse/execute/fetch | Response-time cost |
| `CHILD_ADDRESS` | `RAW(4\|8)` | — | Child cursor address | Join key |
| `OBJECT_STATUS` | `VARCHAR2` | — | Cursor object status | Validity |
| `IS_OBSOLETE` | `VARCHAR2(1)` | — | Whether the child is obsolete | Cursor lifecycle |
| `IS_BIND_SENSITIVE` | `VARCHAR2(1)` | — | Whether the cursor is bind-sensitive | Adaptive cursor sharing |
| `IS_BIND_AWARE` | `VARCHAR2(1)` | — | Whether the cursor is bind-aware | Adaptive cursor sharing |
| `SQL_PROFILE` | `VARCHAR2` | — | SQL profile name | Plan management |
| `EXACT_MATCHING_SIGNATURE` | `NUMBER` | — | Exact text signature | Group identical statements |
| `FORCE_MATCHING_SIGNATURE` | `NUMBER` | — | Literal-normalized signature | Group statements differing only in literals |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Top SQL by elapsed time:

```sql
SELECT sql_id,
       child_number,
       executions,
       ROUND(elapsed_time / 1000000, 2) AS elapsed_seconds,
       ROUND(cpu_time / 1000000, 2)     AS cpu_seconds,
       buffer_gets,
       disk_reads,
       rows_processed,
       ROUND(elapsed_time / NULLIF(executions, 0) / 1000, 2) AS avg_elapsed_ms
FROM   v$sql
WHERE  executions > 0
ORDER  BY elapsed_time DESC
FETCH FIRST 20 ROWS ONLY;
```

Top SQL by CPU time:

```sql
SELECT sql_id,
       child_number,
       executions,
       ROUND(cpu_time / 1000000, 2) AS cpu_seconds,
       ROUND(cpu_time / NULLIF(executions, 0) / 1000, 2) AS avg_cpu_ms,
       buffer_gets,
       disk_reads
FROM   v$sql
WHERE  executions > 0
ORDER  BY cpu_time DESC
FETCH FIRST 20 ROWS ONLY;
```

Top SQL by buffer gets:

```sql
SELECT sql_id,
       child_number,
       executions,
       buffer_gets,
       ROUND(buffer_gets / NULLIF(executions, 0)) AS gets_per_exec,
       disk_reads,
       rows_processed
FROM   v$sql
WHERE  executions > 0
ORDER  BY buffer_gets DESC
FETCH FIRST 20 ROWS ONLY;
```

Child cursors for a SQL ID:

```sql
SELECT child_number,
       plan_hash_value,
       executions,
       loads,
       invalidations,
       parse_calls,
       buffer_gets,
       disk_reads,
       ROUND(elapsed_time / 1000000, 2) AS elapsed_seconds,
       first_load_time,
       last_load_time,
       is_bind_sensitive,
       is_bind_aware,
       sql_profile
FROM   v$sql
WHERE  sql_id = :sql_id
ORDER  BY child_number;
```

Find statements with many child cursors:

```sql
SELECT sql_id,
       COUNT(*) AS child_cursors,
       COUNT(DISTINCT plan_hash_value) AS distinct_plans,
       SUM(executions) AS executions
FROM   v$sql
GROUP  BY sql_id
HAVING COUNT(*) > 1
ORDER  BY child_cursors DESC
FETCH FIRST 20 ROWS ONLY;
```

Full SQL text for a SQL ID:

```sql
SELECT sql_id, child_number, sql_fulltext
FROM   v$sql
WHERE  sql_id = :sql_id
AND    child_number = :child_number;
```

#### E. Interpretation and Analysis

- `V$SQL` is one row per **child cursor**, not per statement. Summing across children is usually what you want for a statement's total, but a per-child breakdown is essential when plans differ.
- `EXECUTIONS` can be zero for a cursor that was parsed but never executed, or for a cursor whose statistics were reset. Per-execution averages must handle zero.
- `ELAPSED_TIME` is the sum of parse, execute, and fetch time, and includes time spent waiting. A high elapsed time with low CPU time points to waits; inspect `V$SQL` wait components, `V$SESSION_EVENT`, or ASH.
- `CPU_TIME` and `ELAPSED_TIME` are in microseconds; `V$SQLSTATS` uses the same units.
- `BUFFER_GETS` is a logical-read count, not rows. A statement with high buffer gets per execution is expensive in CPU/cache terms even if it returns few rows.
- `DISK_READS` is blocks, not bytes. Use the block size to convert if needed.
- `ROWS_PROCESSED / EXECUTIONS` is average rows per execution; a very high value may indicate a large result set, while a very low value for a scan may indicate a poor predicate or missing index.
- `PARSE_CALLS / EXECUTIONS` near 1 suggests a parse per execution (soft parse); `LOADs` and `INVALIDATIONS` indicate library-cache churn.
- `VERSION_COUNT`/child cursors in `V$SQLAREA` reveal whether the statement has many children; inspect `V$SQL_SHARED_CURSOR` for reasons.
- `IS_BIND_SENSITIVE`/`IS_BIND_AWARE` indicate adaptive cursor sharing; multiple child cursors may be intentional.
- `SQL_FULLTEXT` is a `CLOB`; some client tools truncate it in display, but it holds the full statement.
- A cursor can age out of the shared pool; then `V$SQL` no longer shows it. `V$SQLSTATS` may retain aggregate statistics longer, and AWR retains history.

#### F. Related Views

- `V$SQLAREA` — one row per SQL string, aggregating child cursors.
- `V$SQLSTATS` — one row per SQL ID, optimized for scalable aggregate queries.
- `V$SQL_PLAN` — execution plan for a child cursor.
- `V$SQL_PLAN_STATISTICS` / `V$SQL_PLAN_STATISTICS_ALL` — row-source statistics.
- `V$SQL_MONITOR` / `V$SQL_PLAN_MONITOR` — monitored executions (Tuning Pack).
- `V$SQL_WORKAREA` / `V$SQL_WORKAREA_ACTIVE` — work-area memory/temp usage.
- `V$SQL_SHARED_CURSOR` — reasons for child cursors.
- `V$OPEN_CURSOR` — currently open cursors.
- `DBA_HIST_SQLSTAT` / `DBA_HIST_SQLTEXT` / `DBA_HIST_SQL_PLAN` — historical SQL.
- `V$ACTIVE_SESSION_HISTORY` — sampled SQL activity.

**Join keys:** `SQL_ID` + `CHILD_NUMBER` to `V$SQL_PLAN`/`V$SQL_PLAN_STATISTICS`/`V$SQL_PLAN_STATISTICS_ALL`; `SQL_ID` to `V$SQLSTATS`/AWR; `SQL_ID` + `SQL_EXEC_START` + `SQL_EXEC_ID` to `V$SQL_MONITOR`.

#### G. Limitations

- Cursor statistics are cumulative for the cursor's lifetime and reset when the cursor is reloaded/invalidated (behavior can vary by statistic).
- Cursors age out of the shared pool; statistics disappear from `V$SQL` after that.
- `SQL_TEXT` is truncated at 1,000 characters; use `SQL_FULLTEXT`.
- `V$SQL` does not include statements that are not in the shared pool (for example, some recursive or PL/SQL-only activity).
- Parallel execution can make elapsed/CPU time exceed wall-clock time and can distribute work across PX servers.
- The view is instance-local; use `GV$SQL` for RAC, and be careful with `INST_ID` in joins.
- Reading `V$SQL` on a very busy system can be expensive because it is a large fixed view.

---

### 7.2 V$SQLAREA

#### A. Overview

- **Full name:** `V$SQLAREA`
- **Category:** SQL and execution statistics.
- **Purpose:** One row per SQL string (parent statement), aggregating statistics across child cursors.
- **Type:** Dynamic performance view.
- **Scope:** SQL statement (parent cursor).
- **Currency:** Cumulative while the parent cursor is in the shared pool.

#### B. What Information It Exposes

`V$SQLAREA` is the statement-level aggregate. It provides:

- total executions, elapsed time, CPU time, buffer gets, disk reads, rows processed, fetches, parse calls;
- `VERSION_COUNT`/`LOADED_VERSIONS`/`OPEN_VERSIONS` to show child-cursor count;
- plan hash value (for the parent/current plan);
- first/last load and last active time;
- module/action/schema attribution.

It is convenient for "top SQL" reports where child-cursor detail is not needed. `V$SQLSTATS` is often a better choice for scalable top-SQL queries because it is optimized for that purpose.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SQL_TEXT` | `VARCHAR2(1000)` | — | First 1,000 characters | Display |
| `SQL_FULLTEXT` | `CLOB` | — | Full SQL text | Canonical text |
| `SQL_ID` | `VARCHAR2(13)` | — | SQL identifier | Join key |
| `SHARABLE_MEM` | `NUMBER` | bytes | Shared memory for all children | Shared-pool cost |
| `VERSION_COUNT` | `NUMBER` | count | Number of child cursors | Child-cursor bloat |
| `LOADED_VERSIONS` | `NUMBER` | count | Loaded child cursors | Cache behavior |
| `OPEN_VERSIONS` | `NUMBER` | count | Open child cursors | Cursor activity |
| `USERS_OPENING` | `NUMBER` | count | Users with the cursor open | Sharing |
| `FETCHES` | `NUMBER` | count | Fetches | Fetch behavior |
| `EXECUTIONS` | `NUMBER` | count | Executions across children | Work volume |
| `PX_SERVERS_EXECUTIONS` | `NUMBER` | count | Parallel server executions | Parallel work |
| `END_OF_FETCH_COUNT` | `NUMBER` | count | Fully fetched executions | Completion |
| `USERS_EXECUTING` | `NUMBER` | count | Users currently executing | Concurrency |
| `LOADS` | `NUMBER` | count | Load/reload count | Library cache churn |
| `FIRST_LOAD_TIME` | `VARCHAR2` | — | First load time | Cursor age |
| `LAST_LOAD_TIME` | `VARCHAR2` | — | Last load time | Reload behavior |
| `LAST_ACTIVE_TIME` | `DATE` | date/time | Last active time | Recency |
| `INVALIDATIONS` | `NUMBER` | count | Invalidations | DDL/statistics changes |
| `PARSE_CALLS` | `NUMBER` | count | Parse calls | Parse pressure |
| `DISK_READS` | `NUMBER` | blocks | Physical reads | I/O cost |
| `DIRECT_WRITES` | `NUMBER` | blocks | Direct writes | Direct-path operations |
| `BUFFER_GETS` | `NUMBER` | blocks | Logical reads | CPU/cache cost |
| `ROWS_PROCESSED` | `NUMBER` | rows | Rows processed | Result size |
| `COMMAND_TYPE` | `NUMBER` | — | SQL command type | Statement class |
| `OPTIMIZER_MODE` | `VARCHAR2` | — | Optimizer mode | Plan environment |
| `PARSING_SCHEMA_NAME` | `VARCHAR2(128)` | — | Parsing schema | Attribution |
| `MODULE` | `VARCHAR2(64)` | — | Module at parse time | Attribution |
| `ACTION` | `VARCHAR2(64)` | — | Action at parse time | Attribution |
| `CPU_TIME` | `NUMBER` | microseconds | CPU time | CPU cost |
| `ELAPSED_TIME` | `NUMBER` | microseconds | Elapsed time | Response-time cost |
| `PLAN_HASH_VALUE` | `NUMBER` | — | Current plan hash | Plan identity |
| `SQL_PROFILE` | `VARCHAR2` | — | SQL profile name | Plan management |
| `EXACT_MATCHING_SIGNATURE` | `NUMBER` | — | Exact text signature | Grouping |
| `FORCE_MATCHING_SIGNATURE` | `NUMBER` | — | Literal-normalized signature | Grouping |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Top statements by elapsed time:

```sql
SELECT sql_id,
       version_count,
       executions,
       ROUND(elapsed_time / 1000000, 2) AS elapsed_seconds,
       ROUND(cpu_time / 1000000, 2)     AS cpu_seconds,
       buffer_gets,
       disk_reads,
       rows_processed
FROM   v$sqlarea
WHERE  executions > 0
ORDER  BY elapsed_time DESC
FETCH FIRST 20 ROWS ONLY;
```

Statements with the most child cursors:

```sql
SELECT sql_id,
       version_count,
       loaded_versions,
       open_versions,
       executions,
       SUBSTR(sql_text, 1, 120) AS sql_snippet
FROM   v$sqlarea
WHERE  version_count > 1
ORDER  BY version_count DESC
FETCH FIRST 20 ROWS ONLY;
```

Statements with high parse-to-execute ratios:

```sql
SELECT sql_id,
       executions,
       parse_calls,
       ROUND(parse_calls / NULLIF(executions, 0), 2) AS parses_per_exec,
       SUBSTR(sql_text, 1, 120) AS sql_snippet
FROM   v$sqlarea
WHERE  executions > 0
AND    parse_calls > executions
ORDER  BY parse_calls DESC
FETCH FIRST 20 ROWS ONLY;
```

#### E. Interpretation and Analysis

- `VERSION_COUNT > 1` means multiple child cursors exist. The aggregate hides plan differences; drill into `V$SQL`.
- `PARSE_CALLS / EXECUTIONS` near or above 1 suggests parsing on every execution; investigate bind usage and cursor sharing.
- `EXECUTIONS = 0` can occur for parsed-but-never-executed cursors; per-execution averages are invalid.
- `ELAPSED_TIME` and `CPU_TIME` are aggregate across children; a single expensive child can dominate.
- `PLAN_HASH_VALUE` in `V$SQLAREA` is a single value for the parent; when children have different plans, inspect `V$SQL` per child.
- `ROWS_PROCESSED` can be large for statements that process many rows internally but return few; combine with plan statistics.

#### F. Related Views

- `V$SQL` — child-cursor detail.
- `V$SQLSTATS` — statement-level aggregate optimized for top-SQL queries.
- `V$SQL_PLAN` — plan detail.
- `V$SQL_SHARED_CURSOR` — child-cursor reasons.
- `DBA_HIST_SQLSTAT` — historical SQL statistics.

#### G. Limitations

- One row per SQL string, so plan differences are hidden.
- Cumulative while the parent is in the shared pool; disappears when aged out.
- `SQL_TEXT` truncated; use `SQL_FULLTEXT`.
- Aggregate statistics can include multiple plans/environments; per-execution averages can be misleading.
- Instance-local; use `GV$SQLAREA` for RAC.

---

### 7.3 V$SQLSTATS

#### A. Overview

- **Full name:** `V$SQLSTATS`
- **Category:** SQL and execution statistics.
- **Purpose:** One row per SQL ID, with aggregate execution statistics, designed for fast and scalable top-SQL queries and longer retention than `V$SQL`/`V$SQLAREA`.
- **Type:** Dynamic performance view.
- **Scope:** SQL statement.
- **Currency:** Cumulative; statistics may persist after cursors age out.

#### B. What Information It Exposes

`V$SQLSTATS` provides statement-level statistics without the child-cursor explosion of `V$SQL`. It includes:

- `SQL_ID`, `SQL_TEXT` (first 1,000 characters), `SQL_FULLTEXT` (CLOB);
- `LAST_ACTIVE_TIME`, `PLAN_HASH_VALUE`;
- `PARSE_CALLS`, `EXECUTIONS`, `FETCHES`, `BUFFER_GETS`, `DISK_READS`, `ROWS_PROCESSED`;
- `CPU_TIME`, `ELAPSED_TIME`, `AVG_HARD_PARSE_TIME`;
- `SHARABLE_MEM`;
- `CON_ID`.

It is well suited for monitoring queries that need "top SQL by elapsed time/CPU/buffer gets" without scanning all child cursors. Oracle describes it as faster and more scalable than `V$SQL`/`V$SQLAREA` for this purpose.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SQL_ID` | `VARCHAR2(13)` | — | SQL identifier | Primary key |
| `SQL_TEXT` | `VARCHAR2(1000)` | — | First 1,000 characters | Display |
| `SQL_FULLTEXT` | `CLOB` | — | Full SQL text | Canonical text |
| `LAST_ACTIVE_TIME` | `DATE` | date/time | Last time statistics were updated | Recency |
| `PLAN_HASH_VALUE` | `NUMBER` | — | Current plan hash | Plan identity |
| `PARSE_CALLS` | `NUMBER` | count | Parse calls | Parse pressure |
| `EXECUTIONS` | `NUMBER` | count | Executions | Work volume |
| `FETCHES` | `NUMBER` | count | Fetches | Fetch behavior |
| `BUFFER_GETS` | `NUMBER` | blocks | Logical reads | CPU/cache cost |
| `DISK_READS` | `NUMBER` | blocks | Physical reads | I/O cost |
| `ROWS_PROCESSED` | `NUMBER` | rows | Rows processed | Result size |
| `CPU_TIME` | `NUMBER` | microseconds | CPU time for parse/execute/fetch | CPU cost |
| `ELAPSED_TIME` | `NUMBER` | microseconds | Elapsed time; includes QC and PX workers | Response-time cost |
| `AVG_HARD_PARSE_TIME` | `NUMBER` | microseconds | Average hard-parse time | Parse cost |
| `SHARABLE_MEM` | `NUMBER` | bytes | Shared memory for all cursors with this text/plan | Shared-pool cost |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Top SQL by elapsed time using `V$SQLSTATS`:

```sql
SELECT sql_id,
       executions,
       ROUND(elapsed_time / 1000000, 2) AS elapsed_seconds,
       ROUND(cpu_time / 1000000, 2)     AS cpu_seconds,
       buffer_gets,
       disk_reads,
       ROUND(elapsed_time / NULLIF(executions, 0) / 1000, 2) AS avg_elapsed_ms,
       last_active_time
FROM   v$sqlstats
WHERE  executions > 0
ORDER  BY elapsed_time DESC
FETCH FIRST 20 ROWS ONLY;
```

Top SQL by average elapsed time (statements with meaningful execution counts):

```sql
SELECT sql_id,
       executions,
       ROUND(elapsed_time / executions / 1000, 2) AS avg_elapsed_ms,
       ROUND(cpu_time / executions / 1000, 2)     AS avg_cpu_ms,
       buffer_gets,
       disk_reads
FROM   v$sqlstats
WHERE  executions >= 10
ORDER  BY elapsed_time / executions DESC
FETCH FIRST 20 ROWS ONLY;
```

SQL text for a statement:

```sql
SELECT sql_id, sql_fulltext
FROM   v$sqlstats
WHERE  sql_id = :sql_id;
```

#### E. Interpretation and Analysis

- `V$SQLSTATS` aggregates by SQL ID rather than by child cursor, so it is excellent for top-SQL reports but hides plan differences. Use `V$SQL` when plan/child detail matters.
- `ELAPSED_TIME` includes query coordinator and parallel worker time; values can exceed wall-clock time.
- `AVG_HARD_PARSE_TIME` helps identify statements whose hard parsing is expensive; combine with `PARSE_CALLS`/`EXECUTIONS`.
- `LAST_ACTIVE_TIME` tells you whether the statement is still active; a statement with old activity may no longer be in the shared pool.
- Statistics can persist after cursors age out, but this is not a historical repository; use AWR for history.

#### F. Related Views

- `V$SQL` / `V$SQLAREA` — child/parent detail.
- `V$SQL_PLAN` — plan detail.
- `V$SQL_MONITOR` — active execution detail (Tuning Pack).
- `DBA_HIST_SQLSTAT` — historical snapshots.
- `V$SQL_SHARED_CURSOR` — child-cursor reasons.

#### G. Limitations

- Aggregates child cursors; plan differences are hidden.
- Not a complete history; statements can disappear after aging/purge.
- `SQL_TEXT` is truncated; use `SQL_FULLTEXT`.
- Per-execution averages are misleading when execution counts differ widely.
- Instance-local; use `GV$SQLSTATS` for RAC.
- Retention and exact aggregation behavior can vary by release.

---

### 7.4 V$SQL_PLAN

#### A. Overview

- **Full name:** `V$SQL_PLAN`
- **Category:** SQL and execution statistics (execution plans).
- **Purpose:** The execution plan used by a child cursor, one row per plan step.
- **Type:** Dynamic performance view.
- **Scope:** Child cursor plan step.
- **Currency:** Current while the child cursor is in the shared pool.

#### B. What Information It Exposes

`V$SQL_PLAN` exposes the actual plan Oracle is using, not an `EXPLAIN PLAN` guess:

- plan identity: `SQL_ID`, `PLAN_HASH_VALUE`, `FULL_PLAN_HASH_VALUE`, `CHILD_NUMBER`, `TIMESTAMP`;
- tree structure: `ID`, `PARENT_ID`, `DEPTH`, `POSITION`;
- operation: `OPERATION`, `OPTIONS`, `OBJECT_OWNER`, `OBJECT_NAME`, `OBJECT_TYPE`, `OPTIMIZER`;
- cost/cardinality: `COST`, `CARDINALITY`, `BYTES`, `CPU_COST`, `IO_COST`, `TEMP_SPACE`, `TIME`;
- predicates: `ACCESS_PREDICATES`, `FILTER_PREDICATES`;
- metadata: `OTHER_XML` (outline data, SQL profile, adaptive plan info, dynamic statistics).

It is the view to use when you need the real plan for a live SQL ID.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SQL_ID` | `VARCHAR2(13)` | — | SQL identifier | Join key |
| `PLAN_HASH_VALUE` | `NUMBER` | — | Plan hash | Compare plans cheaply |
| `FULL_PLAN_HASH_VALUE` | `NUMBER` | — | Full plan hash | Not comparable across releases |
| `ADDRESS` | `RAW(4\|8)` | — | Parent cursor address | Join key |
| `HASH_VALUE` | `NUMBER` | — | Parent hash value | Join key |
| `CHILD_ADDRESS` | `RAW(4\|8)` | — | Child cursor address | Join key |
| `CHILD_NUMBER` | `NUMBER` | — | Child cursor number | Plan belongs to this child |
| `TIMESTAMP` | `DATE` | date/time | Plan generation time | Plan age |
| `ID` | `NUMBER` | — | Plan step ID | Tree node identifier |
| `PARENT_ID` | `NUMBER` | — | Parent step ID | Tree structure |
| `DEPTH` | `NUMBER` | — | Depth in the plan tree | Root = 0 |
| `POSITION` | `NUMBER` | — | Order among siblings | Display order |
| `OPERATION` | `VARCHAR2(120)` | — | Operation | For example, `TABLE ACCESS` |
| `OPTIONS` | `VARCHAR2(120)` | — | Operation option | For example, `FULL`, `INDEX RANGE SCAN` |
| `OBJECT_OWNER` | `VARCHAR2(128)` | — | Object owner | Object access |
| `OBJECT_NAME` | `VARCHAR2(128)` | — | Object name | Object access |
| `OBJECT_TYPE` | `VARCHAR2(80)` | — | Object type | Table, index, etc. |
| `OPTIMIZER` | `VARCHAR2(80)` | — | Optimizer mode/analysis state | Plan environment |
| `COST` | `NUMBER` | cost units | Optimizer cost | Estimated cost |
| `CARDINALITY` | `NUMBER` | rows | Estimated rows | Estimate quality |
| `BYTES` | `NUMBER` | bytes | Estimated bytes | Estimate quality |
| `CPU_COST` | `NUMBER` | cost units | Estimated CPU cost | Cost breakdown |
| `IO_COST` | `NUMBER` | cost units | Estimated I/O cost | Cost breakdown |
| `TEMP_SPACE` | `NUMBER` | bytes | Estimated temp space | Sort/hash cost |
| `TIME` | `NUMBER` | seconds | Estimated elapsed time | Estimate |
| `ACCESS_PREDICATES` | `VARCHAR2(4000)` | — | Access predicates | Index/scan keys |
| `FILTER_PREDICATES` | `VARCHAR2(4000)` | — | Filter predicates | Row filtering |
| `OTHER_XML` | `CLOB` | — | Plan metadata | Outline/profile/adaptive info |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Display a plan in tree order:

```sql
SELECT id,
       parent_id,
       depth,
       position,
       LPAD(' ', depth * 2) || operation || ' ' || options AS operation,
       object_owner,
       object_name,
       cost,
       cardinality,
       bytes,
       access_predicates,
       filter_predicates
FROM   v$sql_plan
WHERE  sql_id = :sql_id
AND    child_number = :child_number
START WITH parent_id IS NULL
CONNECT BY PRIOR id = parent_id
ORDER SIBLINGS BY position;
```

Compare plan hashes for a SQL ID:

```sql
SELECT sql_id, child_number, plan_hash_value,
       TO_CHAR(timestamp, 'YYYY-MM-DD HH24:MI:SS') AS plan_time
FROM   v$sql_plan
WHERE  sql_id = :sql_id
GROUP  BY sql_id, child_number, plan_hash_value, timestamp
ORDER  BY child_number;
```

Find plans with full table scans on a large table:

```sql
SELECT sql_id, child_number, id, operation, options,
       object_owner, object_name, cost, cardinality
FROM   v$sql_plan
WHERE  operation = 'TABLE ACCESS'
AND    options = 'FULL'
AND    object_name = :table_name
ORDER  BY sql_id, child_number, id;
```

Inspect adaptive-plan metadata:

```sql
SELECT sql_id, child_number, id, operation, options,
       DBMS_LOB.SUBSTR(other_xml, 4000, 1) AS other_xml
FROM   v$sql_plan
WHERE  sql_id = :sql_id
AND    other_xml IS NOT NULL
ORDER  BY id;
```

#### E. Interpretation and Analysis

- `ID`/`PARENT_ID` define the plan tree; `ORDER BY id` does not always display the tree in execution order. Use `START WITH parent_id IS NULL CONNECT BY PRIOR id = parent_id ORDER SIBLINGS BY position`.
- `COST`/`CARDINALITY`/`BYTES` are optimizer estimates. Comparing estimated rows with actual rows from `V$SQL_PLAN_STATISTICS_ALL` reveals cardinality misestimates.
- `ACCESS_PREDICATES` shows how rows are located (for example, index range keys); `FILTER_PREDICATES` shows post-access filtering.
- A plan with `TABLE ACCESS FULL` is not automatically bad; it may be optimal for a large fraction of the table. Judge it against actual rows, I/O, and the workload.
- `OTHER_XML` can contain outline data, SQL profile information, dynamic statistics, and adaptive-plan details. It is a `CLOB`; use `DBMS_LOB.SUBSTR` for display.
- The plan is per child cursor. If the statement has multiple children, inspect each child's plan.
- `PLAN_HASH_VALUE` is convenient for grouping; `FULL_PLAN_HASH_VALUE` is more complete but not comparable across releases.

#### F. Related Views

- `V$SQL` — child cursor identity/statistics.
- `V$SQL_PLAN_STATISTICS` / `V$SQL_PLAN_STATISTICS_ALL` — actual row-source statistics for plan steps.
- `V$SQL_MONITOR` / `V$SQL_PLAN_MONITOR` — live monitoring by plan line.
- `V$SQL_WORKAREA` — work-area usage by operation.
- `DBA_HIST_SQL_PLAN` — historical plans captured by AWR.
- `PLAN_TABLE` — `EXPLAIN PLAN` output (not necessarily the actual plan).

#### G. Limitations

- The plan is available only while the child cursor is in the shared pool.
- It shows the plan Oracle used, but not necessarily the plan that will be used after a schema/statistics change.
- `OTHER_XML` may be `NULL` for some statements or releases.
- `FULL_PLAN_HASH_VALUE` is not comparable across database releases.
- `EXPLAIN PLAN` output can differ from `V$SQL_PLAN`; use the latter for the real plan.
- Instance-local; use `GV$SQL_PLAN` for RAC (and include `INST_ID`).

---

### 7.5 V$SQL_PLAN_STATISTICS

#### A. Overview

- **Full name:** `V$SQL_PLAN_STATISTICS`
- **Category:** SQL and execution statistics (row-source statistics).
- **Purpose:** Actual execution statistics at each plan step (row source) for a child cursor.
- **Type:** Dynamic performance view.
- **Scope:** Plan step/child cursor.
- **Currency:** Cumulative and last-execution values, while the cursor remains in the shared pool.

#### B. What Information It Exposes

This view answers: *What actually happened at each step of the plan?* For each operation it reports:

- starts, output rows, buffer gets (consistent and current), disk reads/writes, elapsed time;
- both cumulative (`STARTS`, `OUTPUT_ROWS`, `CR_BUFFER_GETS`, etc.) and last-execution (`LAST_*`) values.

It is essential for diagnosing cardinality misestimates, excessive buffer gets at a specific step, and unexpected row counts.

**Collection requirement:** row-source statistics are controlled by `STATISTICS_LEVEL`. With `BASIC`, they are not collected. `TYPICAL` or `ALL` enables collection in many configurations; the per-execution `LAST_*` values require `ALL` (or a statement-level `/*+ GATHER_PLAN_STATISTICS */` hint). Because collection behavior varies with release and statement, verify whether the view is populated in your environment before treating an empty result as evidence of no activity.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `ADDRESS` | `RAW(4\|8)` | — | Parent cursor address | Join key |
| `HASH_VALUE` | `NUMBER` | — | Parent hash value | Join key |
| `SQL_ID` | `VARCHAR2(13)` | — | SQL identifier | Join key |
| `PLAN_HASH_VALUE` | `NUMBER` | — | Plan hash | Plan identity |
| `FULL_PLAN_HASH_VALUE` | `NUMBER` | — | Full plan hash | Not cross-release comparable |
| `CHILD_ADDRESS` | `RAW(4\|8)` | — | Child cursor address | Join key |
| `CHILD_NUMBER` | `NUMBER` | — | Child cursor number | Join key |
| `OPERATION_ID` | `NUMBER` | — | Plan operation ID | Joins to `V$SQL_PLAN.ID` |
| `EXECUTIONS` | `NUMBER` | count | Executions | Work volume |
| `LAST_STARTS` | `NUMBER` | count | Starts in the last execution | Last-execution behavior |
| `STARTS` | `NUMBER` | count | Cumulative starts | Step invocations |
| `LAST_OUTPUT_ROWS` | `NUMBER` | rows | Rows produced in the last execution | Cardinality check |
| `OUTPUT_ROWS` | `NUMBER` | rows | Cumulative rows produced | Cardinality check |
| `LAST_CR_BUFFER_GETS` | `NUMBER` | blocks | Consistent gets in the last execution | Last-execution I/O |
| `CR_BUFFER_GETS` | `NUMBER` | blocks | Cumulative consistent gets | Step cost |
| `LAST_CU_BUFFER_GETS` | `NUMBER` | blocks | Current-mode gets in the last execution | Last-execution I/O |
| `CU_BUFFER_GETS` | `NUMBER` | blocks | Cumulative current-mode gets | Step cost |
| `LAST_DISK_READS` | `NUMBER` | blocks | Disk reads in the last execution | Last-execution I/O |
| `DISK_READS` | `NUMBER` | blocks | Cumulative disk reads | Step cost |
| `LAST_DISK_WRITES` | `NUMBER` | blocks | Disk writes in the last execution | Last-execution I/O |
| `DISK_WRITES` | `NUMBER` | blocks | Cumulative disk writes | Step cost |
| `LAST_ELAPSED_TIME` | `NUMBER` | microseconds | Elapsed time in the last execution | Last-execution cost |
| `ELAPSED_TIME` | `NUMBER` | microseconds | Cumulative elapsed time | Step cost |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Actual versus estimated rows per plan step:

```sql
SELECT p.id,
       LPAD(' ', p.depth * 2) || p.operation || ' ' || p.options AS operation,
       p.object_name,
       p.cardinality AS estimated_rows,
       s.output_rows AS actual_rows,
       CASE
         WHEN p.cardinality > 0
         THEN ROUND(s.output_rows / p.cardinality, 2)
         ELSE NULL
       END AS actual_to_estimated,
       s.starts,
       s.cr_buffer_gets,
       s.disk_reads,
       ROUND(s.elapsed_time / 1000, 1) AS elapsed_ms
FROM   v$sql_plan p
JOIN   v$sql_plan_statistics s
       ON s.sql_id = p.sql_id
      AND s.child_number = p.child_number
      AND s.operation_id = p.id
WHERE  p.sql_id = :sql_id
AND    p.child_number = :child_number
ORDER  BY p.id;
```

Steps with the highest buffer gets:

```sql
SELECT p.sql_id,
       p.child_number,
       s.operation_id,
       p.operation,
       p.options,
       p.object_name,
       s.cr_buffer_gets,
       s.cu_buffer_gets,
       s.disk_reads,
       s.output_rows
FROM   v$sql_plan p
JOIN   v$sql_plan_statistics s
       ON s.sql_id = p.sql_id
      AND s.child_number = p.child_number
      AND s.operation_id = p.id
WHERE  p.sql_id = :sql_id
ORDER  BY (s.cr_buffer_gets + s.cu_buffer_gets) DESC;
```

#### E. Interpretation and Analysis

- Compare `CARDINALITY` (estimate) with `OUTPUT_ROWS` (actual). Large underestimates/overestimates can explain a poor join order or access method.
- `STARTS` counts how many times the operation was invoked. A high `STARTS` with low `OUTPUT_ROWS` per start can indicate a nested-loop inner step being executed many times.
- `CR_BUFFER_GETS`/`CU_BUFFER_GETS` show logical I/O at the step; a single step with a huge share of buffer gets is a tuning target.
- `DISK_READS` shows physical I/O at the step; compare with `CARDINALITY` and the access method.
- `ELAPSED_TIME` is cumulative; `LAST_ELAPSED_TIME` is the last execution. Do not mix them.
- Because collection depends on `STATISTICS_LEVEL`/hints, absence of rows is not evidence that the step did no work.
- Cardinality estimates can be wrong because of stale statistics, skewed data, correlated predicates, or functions on columns; check `DBA_TAB_STATISTICS`/`DBA_IND_STATISTICS` and the predicates.

#### F. Related Views

- `V$SQL_PLAN` — plan structure/estimates.
- `V$SQL_PLAN_STATISTICS_ALL` — plan + row-source + work-area statistics.
- `V$SQL` — statement-level totals.
- `V$SQL_MONITOR` / `V$SQL_PLAN_MONITOR` — live monitoring.
- `DBA_TAB_STATISTICS` / `DBA_IND_STATISTICS` — optimizer statistics.

#### G. Limitations

- Requires a `STATISTICS_LEVEL`/hint configuration that enables row-source statistics; with `BASIC` it is empty, and `LAST_*` values require `ALL` in typical configurations.
- Available only while the child cursor is in the shared pool.
- Cumulative/last values can reset on cursor reload/invalidation.
- Does not show wait events per step; use SQL Monitor/ASH for that.
- `OPERATION_ID` joins to `V$SQL_PLAN.ID`; verify the join in your release.
- Instance-local; use `GV$SQL_PLAN_STATISTICS` for RAC.

---

### 7.6 V$SQL_PLAN_STATISTICS_ALL

#### A. Overview

- **Full name:** `V$SQL_PLAN_STATISTICS_ALL`
- **Category:** SQL and execution statistics (plan + row source + work area).
- **Purpose:** Combines `V$SQL_PLAN`, `V$SQL_PLAN_STATISTICS`, and `V$SQL_WORKAREA` into one row per plan step, including memory/temp usage for sort/hash operations.
- **Type:** Dynamic performance view.
- **Scope:** Plan step/child cursor.
- **Currency:** Cumulative and last-execution values while the cursor is in the shared pool.

#### B. What Information It Exposes

This is the most complete live per-step view. It includes:

- all plan structure/estimate columns from `V$SQL_PLAN`;
- actual row-source statistics (`STARTS`, `OUTPUT_ROWS`, `CR_BUFFER_GETS`, `DISK_READS`, `ELAPSED_TIME`, and `LAST_*` variants);
- work-area columns (`POLICY`, `ESTIMATED_OPTIMAL_SIZE`, `ESTIMATED_ONEPASS_SIZE`, `LAST_MEMORY_USED`, `LAST_EXECUTION`, `LAST_DEGREE`, `OPTIMAL_EXECUTIONS`, `ONEPASS_EXECUTIONS`, `MULTIPASSES_EXECUTIONS`, `MAX_TEMPSEG_SIZE`, `LAST_TEMPSEG_SIZE`).

It is the go-to view for "where did this statement spend its time and memory?" without joining three views manually.

#### C. Important Columns (selective)

All `V$SQL_PLAN` and `V$SQL_PLAN_STATISTICS` columns (Sections 7.4 and 7.5), plus:

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `POLICY` | `VARCHAR2(40)` | — | Work-area sizing policy | `MANUAL` or `AUTO` |
| `ESTIMATED_OPTIMAL_SIZE` | `NUMBER` | KB | Estimated optimal work-area size | Memory estimate |
| `ESTIMATED_ONEPASS_SIZE` | `NUMBER` | KB | Estimated one-pass size | Memory estimate |
| `LAST_MEMORY_USED` | `NUMBER` | KB | Memory used in the last execution | Actual memory |
| `LAST_EXECUTION` | `VARCHAR2(40)` | — | Last execution mode | `OPTIMAL`, `ONE PASS`, `MULTI-PASS` |
| `LAST_DEGREE` | `NUMBER` | — | Last degree of parallelism | Parallel work |
| `OPTIMAL_EXECUTIONS` | `NUMBER` | count | Optimal executions | Work-area efficiency |
| `ONEPASS_EXECUTIONS` | `NUMBER` | count | One-pass executions | Spill behavior |
| `MULTIPASSES_EXECUTIONS` | `NUMBER` | count | Multi-pass executions | Severe memory pressure |
| `MAX_TEMPSEG_SIZE` | `NUMBER` | bytes | Maximum temp segment size | Temp usage |
| `LAST_TEMPSEG_SIZE` | `NUMBER` | bytes | Last temp segment size | Temp usage |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Plan steps with actual rows, buffer gets, and work-area mode:

```sql
SELECT id,
       LPAD(' ', depth * 2) || operation || ' ' || options AS operation,
       object_name,
       cardinality AS estimated_rows,
       output_rows,
       starts,
       cr_buffer_gets,
       disk_reads,
       ROUND(elapsed_time / 1000, 1) AS elapsed_ms,
       last_execution,
       last_memory_used,
       max_tempseg_size
FROM   v$sql_plan_statistics_all
WHERE  sql_id = :sql_id
AND    child_number = :child_number
ORDER  BY id;
```

Multi-pass work areas for a statement:

```sql
SELECT sql_id,
       child_number,
       id,
       operation,
       options,
       last_execution,
       last_memory_used,
       estimated_optimal_size,
       multipasses_executions,
       max_tempseg_size
FROM   v$sql_plan_statistics_all
WHERE  sql_id = :sql_id
AND    multipasses_executions > 0
ORDER  BY id;
```

Steps with the largest temp usage:

```sql
SELECT sql_id,
       child_number,
       id,
       operation,
       options,
       last_execution,
       last_memory_used,
       max_tempseg_size
FROM   v$sql_plan_statistics_all
WHERE  max_tempseg_size IS NOT NULL
ORDER  BY max_tempseg_size DESC
FETCH FIRST 20 ROWS ONLY;
```

#### E. Interpretation and Analysis

- `LAST_EXECUTION = 'MULTI-PASS'` means the work area did not fit in memory and had to make multiple passes over temp data. This is usually much slower than `ONE PASS` or `OPTIMAL`.
- `ESTIMATED_OPTIMAL_SIZE` versus `LAST_MEMORY_USED` shows whether the memory manager estimated the operation correctly.
- `MAX_TEMPSEG_SIZE` identifies statements that spill large amounts of data to temp; correlate with `V$TEMPSEG_USAGE` and `DBA_TEMP_FREE_SPACE`.
- `LAST_DEGREE` shows parallelism; a change in degree can explain a plan/performance change.
- The same caveats as `V$SQL_PLAN_STATISTICS` apply: row-source statistics require a `STATISTICS_LEVEL`/hint configuration that enables them, and `LAST_*` values require `ALL` in typical configurations.
- Do not assume a high `MAX_TEMPSEG_SIZE` is a problem; large hash joins/sorts may legitimately spill. Judge against memory and elapsed time.

#### F. Related Views

- `V$SQL_PLAN` — plan only.
- `V$SQL_PLAN_STATISTICS` — row-source stats only.
- `V$SQL_WORKAREA` — work-area history.
- `V$SQL_WORKAREA_ACTIVE` — currently active work areas.
- `V$SQL_MONITOR` / `V$SQL_PLAN_MONITOR` — live monitoring.
- `V$TEMPSEG_USAGE` / `DBA_TEMP_FREE_SPACE` — temp usage.

#### G. Limitations

- Requires a `STATISTICS_LEVEL`/hint configuration that enables row-source statistics; with `BASIC` the statistics are not collected, and `LAST_*` values require `ALL` in typical configurations.
- Available only while the child cursor is in the shared pool.
- Combines multiple sources; column semantics follow the underlying views.
- Does not show per-step wait events; use SQL Monitor/ASH.
- Instance-local; use `GV$SQL_PLAN_STATISTICS_ALL` for RAC.

---

### 7.7 V$SQL_MONITOR

#### A. Overview

- **Full name:** `V$SQL_MONITOR`
- **Category:** SQL and execution statistics (real-time SQL monitoring).
- **Purpose:** Live monitoring of SQL executions, one entry per execution (plus separate coordinator/parallel-server rows sharing an execution key).
- **Type:** Dynamic performance view.
- **Scope:** SQL execution.
- **Currency:** Live, refreshed periodically while the execution runs; retained for a short period after completion.

**Licensing:** `V$SQL_MONITOR` is part of Oracle **Tuning Pack** (which requires Diagnostics Pack). Do not query or use it without the appropriate pack license.

#### B. What Information It Exposes

`V$SQL_MONITOR` shows:

- which SQL execution is running (`SQL_ID`, `SQL_EXEC_ID`, `SQL_EXEC_START`);
- status (`QUEUED`, `EXECUTING`, `DONE`, etc.);
- live elapsed/CPU time, buffer gets, disk reads, fetches;
- the session/user/process;
- the execution key (`KEY`) used to join to `V$SQL_PLAN_MONITOR` for per-plan-line detail;
- parallel execution rows (coordinator and PX servers).

SQL monitoring is automatically enabled for long-running statements and parallel statements (subject to configuration and licensing); it can also be forced with the `/*+ MONITOR */` hint. It is not a complete statement history.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `KEY` | `NUMBER` | — | Artificial join key | Joins to `V$SQL_PLAN_MONITOR.KEY` |
| `STATUS` | `VARCHAR2(19)` | — | Execution status | `QUEUED`, `EXECUTING`, `DONE`, etc. |
| `SQL_ID` | `VARCHAR2(13)` | — | SQL identifier | Execution key component |
| `SQL_EXEC_START` | `DATE` | date/time | Execution start | Execution key component |
| `SQL_EXEC_ID` | `NUMBER` | — | Execution identifier | Execution key component |
| `SQL_TEXT` | `VARCHAR2(2000)` | — | First 2,000 characters | Display |
| `USERNAME` | `VARCHAR2(128)` | — | Database user | Attribution |
| `SID` | `NUMBER` | — | Session ID | Attribution |
| `PROCESS_NAME` | `VARCHAR2(5)` | — | Process name | `ora` for foreground; PX/background names otherwise |
| `ELAPSED_TIME` | `NUMBER` | microseconds | Live elapsed time | Updated during execution |
| `CPU_TIME` | `NUMBER` | microseconds | Live CPU time | Updated during execution |
| `BUFFER_GETS` | `NUMBER` | blocks | Buffer gets | Live logical I/O |
| `DISK_READS` | `NUMBER` | blocks | Disk reads | Live physical I/O |
| `FETCHES` | `NUMBER` | count | Fetches | Live fetch count |
| `LAST_REFRESH_TIME` | `DATE` | date/time | Last statistics refresh | Freshness |

#### D. Example SQL Queries

Currently executing monitored statements:

```sql
SELECT sql_id,
       sql_exec_id,
       status,
       username,
       sid,
       ROUND(elapsed_time / 1000000, 2) AS elapsed_seconds,
       ROUND(cpu_time / 1000000, 2)     AS cpu_seconds,
       buffer_gets,
       disk_reads,
       last_refresh_time
FROM   v$sql_monitor
WHERE  status = 'EXECUTING'
ORDER  BY elapsed_time DESC;
```

Recently completed monitored executions:

```sql
SELECT sql_id,
       sql_exec_id,
       status,
       ROUND(elapsed_time / 1000000, 2) AS elapsed_seconds,
       ROUND(cpu_time / 1000000, 2)     AS cpu_seconds,
       buffer_gets,
       disk_reads,
       last_refresh_time
FROM   v$sql_monitor
WHERE  last_refresh_time > SYSDATE - 1/24
ORDER  BY elapsed_time DESC;
```

Per-plan-line monitoring for one execution:

```sql
SELECT m.sql_id,
       m.sql_exec_id,
       p.plan_line_id,
       p.plan_operation,
       p.plan_options,
       p.plan_object_name,
       p.output_rows,
       p.cr_buffer_gets,
       p.disk_reads,
       ROUND(p.elapsed_time / 1000, 1) AS elapsed_ms
FROM   v$sql_monitor m
JOIN   v$sql_plan_monitor p
       ON p.key = m.key
WHERE  m.sql_id = :sql_id
AND    m.sql_exec_id = :sql_exec_id
ORDER  BY p.plan_line_id;
```

#### E. Interpretation and Analysis

- SQL monitoring gives a live, per-plan-line view of where a statement is spending time and rows. It is much richer than `V$SQL` for a single long execution.
- `STATUS = 'EXECUTING'` identifies active executions; completed executions remain for a short time (retention is limited).
- Parallel executions produce multiple rows sharing the execution key; aggregate carefully. The coordinator row and PX rows can both contribute.
- `ELAPSED_TIME`/`CPU_TIME` are live and may lag; `LAST_REFRESH_TIME` tells you how fresh they are.
- If a statement is not monitored, `V$SQL_MONITOR` will not show it; use `V$SQL`/ASH instead.

#### F. Related Views

- `V$SQL_PLAN_MONITOR` — per-plan-line monitoring via `KEY`.
- `V$SQL_MONITOR_SESSTAT` / `V$SQL_MONITOR_STATNAME` — session/statistic detail for monitored executions (where available).
- `V$SQL` — statement/child statistics.
- `V$SQL_PLAN_STATISTICS_ALL` — cumulative row-source stats.
- `V$ACTIVE_SESSION_HISTORY` — sampled activity.
- `DBMS_SQL_MONITOR` — SQL monitoring control API (Tuning Pack).

#### G. Limitations

- Tuning Pack license required.
- Only monitored executions appear; not all statements are monitored.
- Retention after completion is limited.
- Parallel rows need careful aggregation.
- Live values can lag; use `LAST_REFRESH_TIME`.
- Some columns/features are release-specific.
- Instance-local; use `GV$SQL_MONITOR` for RAC.

---

### 7.8 V$SQL_WORKAREA

#### A. Overview

- **Full name:** `V$SQL_WORKAREA`
- **Category:** SQL and execution statistics (work areas).
- **Purpose:** Work-area usage history for cursors that used sort/hash/group-by operations: estimated sizes, last memory used, execution mode, temp segment size.
- **Type:** Dynamic performance view.
- **Scope:** Cursor/work area.
- **Currency:** Cumulative statistics while the cursor is in the shared pool.

#### B. What Information It Exposes

`V$SQL_WORKAREA` tells you how SQL operations used PGA/temp memory:

- which operation (`OPERATION_TYPE`) and plan operation (`OPERATION_ID`) used a work area;
- sizing policy (`MANUAL`/`AUTO`);
- estimated optimal/one-pass sizes;
- last memory used and last execution mode (`OPTIMAL`, `ONE PASS`, `MULTI-PASS`);
- execution counts by mode;
- temp segment sizes when spilling occurs.

It is the historical/aggregate companion to `V$SQL_WORKAREA_ACTIVE`.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `ADDRESS` | `RAW(4\|8)` | — | Parent cursor address | Join key to `V$SQL`/`V$SQLAREA` |
| `HASH_VALUE` | `NUMBER` | — | Parent hash value | Join key |
| `SQL_ID` | `VARCHAR2(13)` | — | SQL identifier | Join key |
| `CHILD_NUMBER` | `NUMBER` | — | Child cursor number | Join key |
| `WORKAREA_ADDRESS` | `RAW(4\|8)` | — | Work-area handle address | Primary key |
| `OPERATION_TYPE` | `VARCHAR2(160)` | — | Operation using the work area | `SORT`, `HASH JOIN`, `GROUP BY`, etc. |
| `OPERATION_ID` | `NUMBER` | — | Plan operation ID | Joins to `V$SQL_PLAN.ID` |
| `POLICY` | `VARCHAR2(40)` | — | Sizing policy | `MANUAL` or `AUTO` |
| `ESTIMATED_OPTIMAL_SIZE` | `NUMBER` | bytes | Estimated optimal size | Memory estimate |
| `ESTIMATED_ONEPASS_SIZE` | `NUMBER` | bytes | Estimated one-pass size | Memory estimate |
| `LAST_MEMORY_USED` | `NUMBER` | bytes | Memory used in the last execution | Actual memory |
| `LAST_EXECUTION` | `VARCHAR2(40)` | — | Last execution mode | `OPTIMAL`, `ONE PASS`, `MULTI-PASS` |
| `LAST_DEGREE` | `NUMBER` | — | Last degree of parallelism | Parallel work |
| `TOTAL_EXECUTIONS` | `NUMBER` | count | Total executions | Work volume |
| `OPTIMAL_EXECUTIONS` | `NUMBER` | count | Optimal executions | Efficiency |
| `ONEPASS_EXECUTIONS` | `NUMBER` | count | One-pass executions | Spill |
| `MULTIPASSES_EXECUTIONS` | `NUMBER` | count | Multi-pass executions | Severe spill |
| `ACTIVE_TIME` | `NUMBER` | hundredths of a second | Average active time | Cost |
| `MAX_TEMPSEG_SIZE` | `NUMBER` | bytes | Maximum temp segment size | Temp usage |
| `LAST_TEMPSEG_SIZE` | `NUMBER` | bytes | Last temp segment size | Temp usage |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Cursors with multi-pass work areas:

```sql
SELECT sql_id,
       child_number,
       operation_type,
       policy,
       last_execution,
       last_memory_used,
       estimated_optimal_size,
       total_executions,
       multipasses_executions,
       max_tempseg_size
FROM   v$sql_workarea
WHERE  multipasses_executions > 0
ORDER  BY multipasses_executions DESC
FETCH FIRST 20 ROWS ONLY;
```

Largest temp consumers:

```sql
SELECT sql_id,
       child_number,
       operation_type,
       last_execution,
       last_memory_used,
       max_tempseg_size,
       last_tempseg_size
FROM   v$sql_workarea
WHERE  max_tempseg_size IS NOT NULL
ORDER  BY max_tempseg_size DESC
FETCH FIRST 20 ROWS ONLY;
```

Join to SQL text:

```sql
SELECT w.sql_id,
       w.child_number,
       w.operation_type,
       w.last_execution,
       w.last_memory_used,
       w.max_tempseg_size,
       SUBSTR(q.sql_text, 1, 120) AS sql_snippet
FROM   v$sql_workarea w
JOIN   v$sql q
       ON q.sql_id = w.sql_id
      AND q.child_number = w.child_number
WHERE  w.multipasses_executions > 0
ORDER  BY w.max_tempseg_size DESC;
```

#### E. Interpretation and Analysis

- `MULTIPASSES_EXECUTIONS > 0` is a red flag: the operation did not fit in memory and made multiple passes, which can be much slower.
- `ONE PASS` is often acceptable for large operations; `OPTIMAL` is best.
- `LAST_MEMORY_USED` far below `ESTIMATED_OPTIMAL_SIZE` may indicate an overestimate; far above may indicate an underestimate or a plan change.
- `MAX_TEMPSEG_SIZE` tells you the worst temp usage; correlate with temp tablespace capacity and `V$TEMPSEG_USAGE`.
- `POLICY = 'MANUAL'` means the operation is not managed by automatic PGA memory management; review `SORT_AREA_SIZE`/`HASH_AREA_SIZE`-style settings.

#### F. Related Views

- `V$SQL_WORKAREA_ACTIVE` — currently active work areas.
- `V$SQL_PLAN_STATISTICS_ALL` — per-step work-area stats.
- `V$PGASTAT` — PGA memory statistics.
- `V$PGA_TARGET_ADVICE` — PGA sizing advice.
- `V$TEMPSEG_USAGE` / `DBA_TEMP_FREE_SPACE` — temp usage.
- `V$SQL` / `V$SQL_PLAN` — SQL/plan context.

#### G. Limitations

- Statistics are per cursor and disappear when the cursor ages out.
- `LAST_MEMORY_USED`/`LAST_EXECUTION` describe only the last execution.
- Not every operation uses a work area; absence is normal.
- Work-area sizing depends on `PGA_AGGREGATE_TARGET`/`PGA_AGGREGATE_LIMIT` and `WORKAREA_SIZE_POLICY`.
- Instance-local; use `GV$SQL_WORKAREA` for RAC.

---

### 7.9 V$SQL_WORKAREA_ACTIVE

#### A. Overview

- **Full name:** `V$SQL_WORKAREA_ACTIVE`
- **Category:** SQL and execution statistics (active work areas).
- **Purpose:** Work areas currently active in the instance, with live memory and temp usage.
- **Type:** Dynamic performance view.
- **Scope:** Active work area.
- **Currency:** Live.

#### B. What Information It Exposes

This view shows what is happening **right now** in PGA/temp memory:

- which session/SQL/execution owns an active work area;
- operation type and plan operation ID;
- policy and active time;
- work-area size, expected size, actual/peak memory used, number of passes;
- temp segment size/tablespace/file/block when spilling.

It is the view for diagnosing an active temp-space or PGA spike.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SQL_HASH_VALUE` | `NUMBER` | — | SQL hash value | Legacy join key |
| `SQL_ID` | `VARCHAR2(13)` | — | SQL identifier | Join key |
| `SQL_EXEC_START` | `DATE` | date/time | Execution start | Execution identity |
| `SQL_EXEC_ID` | `NUMBER` | — | Execution ID | Join to `V$SQL_MONITOR` |
| `WORKAREA_ADDRESS` | `RAW(4\|8)` | — | Work-area handle address | Primary key |
| `OPERATION_TYPE` | `VARCHAR2(160)` | — | Operation type | `SORT`, `HASH JOIN`, etc. |
| `OPERATION_ID` | `NUMBER` | — | Plan operation ID | Joins to `V$SQL_PLAN.ID` |
| `POLICY` | `VARCHAR2(24)` | — | Sizing policy | `MANUAL` or `AUTO` |
| `SID` | `NUMBER` | — | Session ID | Attribution |
| `QCINST_ID` | `NUMBER` | — | Query coordinator instance | RAC/parallel |
| `QCSID` | `NUMBER` | — | Query coordinator SID | Parallel attribution |
| `ACTIVE_TIME` | `NUMBER` | microseconds | Average active time | Cost |
| `WORK_AREA_SIZE` | `NUMBER` | bytes | Maximum size currently used | Memory usage |
| `EXPECTED_SIZE` | `NUMBER` | bytes | Expected size from memory manager | Estimate |
| `ACTUAL_MEM_USED` | `NUMBER` | bytes | PGA memory currently allocated | Live memory |
| `MAX_MEM_USED` | `NUMBER` | bytes | Maximum memory used | Peak |
| `NUMBER_PASSES` | `NUMBER` | passes | Number of passes (`0` = optimal) | Spill severity |
| `TEMPSEG_SIZE` | `NUMBER` | bytes | Temp segment size | Temp usage |
| `TABLESPACE` | `VARCHAR2(128)` | — | Temp tablespace | Temp location |
| `SEGRFNO#` | `NUMBER` | — | Relative file number | Temp location |
| `SEGBLK#` | `NUMBER` | — | Block number | Temp location |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Active work areas by memory usage:

```sql
SELECT sid,
       sql_id,
       operation_type,
       policy,
       ROUND(actual_mem_used / 1024 / 1024, 1) AS actual_mb,
       ROUND(max_mem_used / 1024 / 1024, 1)    AS max_mb,
       number_passes,
       ROUND(tempseg_size / 1024 / 1024, 1)    AS temp_mb,
       tablespace
FROM   v$sql_workarea_active
ORDER  BY actual_mem_used DESC;
```

Active spills to temp:

```sql
SELECT sid,
       sql_id,
       operation_type,
       number_passes,
       ROUND(tempseg_size / 1024 / 1024, 1) AS temp_mb,
       tablespace,
       segrfno#,
       segblk#
FROM   v$sql_workarea_active
WHERE  tempseg_size IS NOT NULL
ORDER  BY tempseg_size DESC;
```

Join to session details:

```sql
SELECT w.sid,
       s.username,
       s.status,
       w.sql_id,
       w.operation_type,
       w.number_passes,
       ROUND(w.actual_mem_used / 1024 / 1024, 1) AS actual_mb,
       ROUND(w.tempseg_size / 1024 / 1024, 1)    AS temp_mb
FROM   v$sql_workarea_active w
JOIN   v$session s ON s.sid = w.sid
ORDER  BY w.actual_mem_used DESC;
```

#### E. Interpretation and Analysis

- `NUMBER_PASSES > 0` means the operation is spilling; higher pass counts are much more expensive.
- `ACTUAL_MEM_USED` close to `WORK_AREA_SIZE` suggests the work area is using its full allocation; `MAX_MEM_USED` shows the peak.
- A single active work area with a large `TEMPSEG_SIZE` can explain a temp tablespace spike; join to `V$TEMPSEG_USAGE` for the full picture.
- `QCINST_ID`/`QCSID` matter for parallel queries; the work area may belong to a parallel server, not the coordinator.
- The view is live; values change quickly. Use repeated samples or ASH for trends.

#### F. Related Views

- `V$SQL_WORKAREA` — aggregate work-area history.
- `V$SQL_PLAN_STATISTICS_ALL` — per-step work-area stats.
- `V$TEMPSEG_USAGE` — session temp segment usage.
- `V$TEMP_SPACE_HEADER` / `DBA_TEMP_FREE_SPACE` — temp tablespace capacity.
- `V$PGASTAT` / `V$PGA_TARGET_ADVICE` — PGA memory.
- `V$SQL_MONITOR` — live execution detail.

#### G. Limitations

- Only currently active work areas; does not show history.
- Values change quickly; a single sample may miss a spike.
- Not every operation uses a work area.
- Some columns are version-specific.
- Instance-local; use `GV$SQL_WORKAREA_ACTIVE` for RAC.

---

### 7.10 V$OPEN_CURSOR

#### A. Overview

- **Full name:** `V$OPEN_CURSOR`
- **Category:** SQL and execution statistics (open cursors).
- **Purpose:** Cursors currently open in each session, including SQL text and cursor type.
- **Type:** Dynamic performance view.
- **Scope:** Session/cursor.
- **Currency:** Current.

#### B. What Information It Exposes

`V$OPEN_CURSOR` answers: *Which cursors does this session have open?* It is used for:

- diagnosing `ORA-01000: maximum open cursors exceeded`;
- finding sessions that hold many cursors;
- identifying cursor leaks in application code;
- checking the SQL behind an open cursor.

It is not a historical view; closed cursors disappear.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SID` | `NUMBER` | — | Session ID | Joins to `V$SESSION.SID` |
| `USER_NAME` | `VARCHAR2(128)` | — | User name | Attribution |
| `ADDRESS` | `RAW(4\|8)` | — | Cursor address | Join key |
| `HASH_VALUE` | `NUMBER` | — | SQL hash value | Legacy join key |
| `SQL_ID` | `VARCHAR2(13)` | — | SQL identifier | Join key |
| `SQL_TEXT` | `VARCHAR2(60)` | — | First 60 characters of SQL | Short display |
| `LAST_SQL_ACTIVE_TIME` | `DATE` | date/time | Last SQL activity | Recency |
| `SQL_EXEC_ID` | `NUMBER` | — | SQL execution ID | Execution identity |
| `CURSOR_TYPE` | `VARCHAR2(64)` | — | Cursor type | `OPEN`, `OPEN-RECURSIVE`, `DICTIONARY`, `PL/SQL CURSOR`, etc. |
| `CHILD_ADDRESS` | `RAW(4\|8)` | — | Child cursor address | Join key |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Open cursor count by session:

```sql
SELECT s.sid,
       s.serial#,
       s.username,
       COUNT(*) AS open_cursors
FROM   v$open_cursor o
JOIN   v$session s ON s.sid = o.sid
GROUP  BY s.sid, s.serial#, s.username
ORDER  BY open_cursors DESC
FETCH FIRST 20 ROWS ONLY;
```

Open cursors for one session:

```sql
SELECT sql_id, child_address, cursor_type, last_sql_active_time,
       sql_text
FROM   v$open_cursor
WHERE  sid = :sid
ORDER  BY last_sql_active_time DESC;
```

Sessions near the `open_cursors` parameter limit:

```sql
SELECT o.sid,
       s.username,
       COUNT(*) AS open_cursors,
       p.value AS open_cursors_limit
FROM   v$open_cursor o
JOIN   v$session s ON s.sid = o.sid
CROSS  JOIN v$parameter p
WHERE  p.name = 'open_cursors'
GROUP  BY o.sid, s.username, p.value
ORDER  BY open_cursors DESC;
```

#### E. Interpretation and Analysis

- A session with a steadily growing open-cursor count may have a cursor leak; check application code for unclosed cursors/statements.
- `CURSOR_TYPE` distinguishes normal SQL cursors from PL/SQL, dictionary, and recursive cursors. Dictionary cursors can inflate counts during parsing/DDL.
- `SQL_TEXT` is only 60 characters; join to `V$SQL` using `SQL_ID`/`CHILD_ADDRESS` for full text.
- `OPEN_CURSORS` parameter exhaustion produces `ORA-01000`; monitor the high-water and compare with the parameter.
- The view shows open cursors, not all cursors in the shared pool; use `V$SQL` for the latter.

#### F. Related Views

- `V$SESSION` — session details.
- `V$SQL` / `V$SQLAREA` — cursor statistics/text.
- `V$PARAMETER` — `open_cursors` limit.
- `V$SQLSTATS` — statement-level stats.
- `V$LIBRARYCACHE` — library cache activity.

#### G. Limitations

- Current only; closed/aged cursors disappear.
- `SQL_TEXT` is truncated at 60 characters.
- One SQL statement can have multiple open cursors (different child cursors).
- Visibility can be restricted.
- Instance-local; use `GV$OPEN_CURSOR` for RAC.

---

### 7.11 V$LIBRARYCACHE

#### A. Overview

- **Full name:** `V$LIBRARYCACHE`
- **Category:** SQL and execution statistics (library cache).
- **Purpose:** Library cache namespace statistics: gets, get hits, pins, pin hits, reloads, invalidations, and RAC DLM activity.
- **Type:** Dynamic performance view.
- **Scope:** Instance; one row per namespace.
- **Currency:** Cumulative since instance startup.

#### B. What Information It Exposes

The library cache stores parsed SQL, PL/SQL, and other shared objects. `V$LIBRARYCACHE` reports, per namespace (for example, `SQL AREA`, `TABLE/PROCEDURE`, `BODY`, `TRIGGER`, `INDEX`, `CLUSTER`, `OBJECT`, `PIPE`, `JAVA SOURCE`):

- `GETS`/`GETHITS` and hit ratio;
- `PINS`/`PINHITS` and pin hit ratio;
- `RELOADS` — objects reloaded because they were not found or were invalidated;
- `INVALIDATIONS` — objects marked invalid by dependent changes;
- RAC DLM lock/pin/invalidation counters.

`RELOADS` and low pin-hit ratios are signals of shared-pool/library-cache pressure or excessive invalidation, not proof of a problem by themselves.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `NAMESPACE` | `VARCHAR2(64)` | — | Library cache namespace | Grouping key |
| `GETS` | `NUMBER` | count | Requests for locks on objects | Activity |
| `GETHITS` | `NUMBER` | count | Handle found in memory | Cache hits |
| `GETHITRATIO` | `NUMBER` | ratio | `GETHITS/GETS` | 0–1 |
| `PINS` | `NUMBER` | count | PIN requests | Activity |
| `PINHITS` | `NUMBER` | count | Metadata pieces found in memory | Cache hits |
| `PINHITRATIO` | `NUMBER` | ratio | `PINHITS/PINS` | 0–1 |
| `RELOADS` | `NUMBER` | count | Objects reloaded from disk | Library cache misses |
| `INVALIDATIONS` | `NUMBER` | count | Objects marked invalid | DDL/dependency churn |
| `DLM_LOCK_REQUESTS` | `NUMBER` | count | RAC lock GET requests | RAC activity |
| `DLM_PIN_REQUESTS` | `NUMBER` | count | RAC PIN requests | RAC activity |
| `DLM_PIN_RELEASES` | `NUMBER` | count | RAC PIN releases | RAC activity |
| `DLM_INVALIDATION_REQUESTS` | `NUMBER` | count | RAC invalidation GET requests | RAC activity |
| `DLM_INVALIDATIONS` | `NUMBER` | count | RAC invalidation pings | RAC activity |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Library cache namespace profile:

```sql
SELECT namespace,
       gets,
       gethits,
       ROUND(gethitratio * 100, 2) AS get_hit_pct,
       pins,
       pinhits,
       ROUND(pinhitratio * 100, 2) AS pin_hit_pct,
       reloads,
       invalidations
FROM   v$librarycache
ORDER  BY reloads DESC;
```

SQL AREA detail:

```sql
SELECT namespace, gets, gethits, gethitratio,
       pins, pinhits, pinhitratio, reloads, invalidations
FROM   v$librarycache
WHERE  namespace = 'SQL AREA';
```

RAC DLM activity:

```sql
SELECT namespace,
       dlm_lock_requests,
       dlm_pin_requests,
       dlm_pin_releases,
       dlm_invalidation_requests,
       dlm_invalidations
FROM   v$librarycache
WHERE  dlm_lock_requests > 0
ORDER  BY dlm_lock_requests DESC;
```

#### E. Interpretation and Analysis

- `RELOADS` increasing over time indicates objects are being reloaded; possible causes include shared-pool pressure, invalidations, or `FLUSH SHARED_POOL`.
- Low `PINHITRATIO` for `SQL AREA` may suggest cursors aging out or not being reused; correlate with `V$SGASTAT` free memory and `V$SQL` parse/load counts.
- High `INVALIDATIONS` often follows DDL, statistics gathering, or dependency changes; it is not always a problem.
- RAC DLM counters indicate cross-instance library-cache coordination; high values may point to hot objects or insufficient cache.
- Hit ratios can be misleading: a high ratio on a tiny number of gets is not meaningful. Use deltas and workload context.

#### F. Related Views

- `V$SGASTAT` — shared pool component memory.
- `V$SHARED_POOL_ADVICE` — shared pool sizing advice.
- `V$SQL` / `V$SQLAREA` — cursor loads/reloads.
- `V$DB_OBJECT_CACHE` — objects in the library cache.
- `V$ROWCACHE` — data dictionary cache statistics.
- `DBA_HIST_LATCH` / `DBA_HIST_LATCH_MISSES_SUMMARY` — historical latch data (Diagnostics Pack).

#### G. Limitations

- Cumulative since startup; use deltas for a window.
- Hit ratios do not measure elapsed time or user impact.
- Namespace names and counters vary by release.
- It does not show which SQL/object caused reloads; join to other views.
- Instance-local; use `GV$LIBRARYCACHE` for RAC.

---

### 7.12 V$SQL_SHARED_CURSOR (additional)

#### A. Overview

- **Full name:** `V$SQL_SHARED_CURSOR`
- **Category:** SQL and execution statistics (cursor sharing diagnostics).
- **Purpose:** Explains why a child cursor is not shared with existing cursors, via a set of `Y`/`N` reason flags and an XML `REASON` column.
- **Type:** Dynamic performance view.
- **Scope:** Child cursor.
- **Currency:** Current.

#### B. What Information It Exposes

When a SQL statement has many child cursors, this view tells you why. Each row corresponds to a child cursor and marks the applicable non-sharing reasons:

- `BIND_MISMATCH` — bind metadata differs;
- `USER_BIND_PEEK_MISMATCH` — bind peeking produced a different plan;
- `OPTIMIZER_MISMATCH` / `OPTIMIZER_MODE_MISMATCH` — optimizer environment differs;
- `LITERAL_MISMATCH` — non-data literals differ;
- `TRANSLATION_MISMATCH` — base objects differ;
- `AUTH_CHECK_MISMATCH` — authorization/translation check failed;
- `ROLL_INVALID_MISMATCH` — rolling invalidation window exceeded;
- `PX_MISMATCH` — parallelization parameters differ;
- `PDML_ENV_MISMATCH` — PDML environment differs;
- `STB_OBJECT_MISMATCH` — SQL plan baseline/profile/patch changed;
- `PURGED_CURSOR` — child marked for purge;
- `BIND_LENGTH_UPGRADEABLE` — bind lengths exceed those used to build the child;
- `USE_FEEDBACK_STATS` — reoptimization with improved inputs.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SQL_ID` | `VARCHAR2(13)` | — | SQL identifier | Join to `V$SQL` |
| `ADDRESS` | `RAW(4\|8)` | — | Parent cursor address | Join key |
| `CHILD_ADDRESS` | `RAW(4\|8)` | — | Child cursor address | Join key |
| `CHILD_NUMBER` | `NUMBER` | — | Child cursor number | Join key |
| `REASON` | `CLOB` | — | XML reason document | Human-readable explanation |
| `BIND_MISMATCH` | `VARCHAR2(1)` | — | Bind metadata mismatch | `Y`/`N` |
| `USER_BIND_PEEK_MISMATCH` | `VARCHAR2(1)` | — | Bind-peek mismatch | `Y`/`N` |
| `OPTIMIZER_MISMATCH` | `VARCHAR2(1)` | — | Optimizer environment mismatch | `Y`/`N` |
| `OPTIMIZER_MODE_MISMATCH` | `VARCHAR2(1)` | — | Optimizer mode mismatch | `Y`/`N` |
| `LITERAL_MISMATCH` | `VARCHAR2(1)` | — | Literal mismatch | `Y`/`N` |
| `TRANSLATION_MISMATCH` | `VARCHAR2(1)` | — | Base-object mismatch | `Y`/`N` |
| `AUTH_CHECK_MISMATCH` | `VARCHAR2(1)` | — | Authorization mismatch | `Y`/`N` |
| `ROLL_INVALID_MISMATCH` | `VARCHAR2(1)` | — | Rolling invalidation mismatch | `Y`/`N` |
| `PX_MISMATCH` | `VARCHAR2(1)` | — | Parallelization mismatch | `Y`/`N` |
| `PDML_ENV_MISMATCH` | `VARCHAR2(1)` | — | PDML environment mismatch | `Y`/`N` |
| `STB_OBJECT_MISMATCH` | `VARCHAR2(1)` | — | Plan baseline/profile/patch mismatch | `Y`/`N` |
| `PURGED_CURSOR` | `VARCHAR2(1)` | — | Cursor marked for purge | `Y`/`N` |
| `BIND_LENGTH_UPGRADEABLE` | `VARCHAR2(1)` | — | Bind length upgrade required | `Y`/`N` |
| `USE_FEEDBACK_STATS` | `VARCHAR2(1)` | — | Reoptimization with feedback | `Y`/`N` |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Reasons for all child cursors of a SQL ID:

```sql
SELECT child_number,
       reason,
       bind_mismatch,
       user_bind_peek_mismatch,
       optimizer_mismatch,
       optimizer_mode_mismatch,
       literal_mismatch,
       translation_mismatch,
       auth_check_mismatch,
       roll_invalid_mismatch,
       px_mismatch,
       stb_object_mismatch,
       purged_cursor,
       bind_length_upgradeable
FROM   v$sql_shared_cursor
WHERE  sql_id = :sql_id
ORDER  BY child_number;
```

Count child cursors by reason:

```sql
SELECT 'BIND_MISMATCH' AS reason, COUNT(*) AS children
FROM   v$sql_shared_cursor WHERE bind_mismatch = 'Y'
UNION ALL
SELECT 'OPTIMIZER_MISMATCH', COUNT(*) FROM v$sql_shared_cursor WHERE optimizer_mismatch = 'Y'
UNION ALL
SELECT 'LITERAL_MISMATCH', COUNT(*) FROM v$sql_shared_cursor WHERE literal_mismatch = 'Y'
UNION ALL
SELECT 'TRANSLATION_MISMATCH', COUNT(*) FROM v$sql_shared_cursor WHERE translation_mismatch = 'Y'
ORDER  BY children DESC;
```

#### E. Interpretation and Analysis

- `BIND_MISMATCH` often means different bind types/lengths are used for the same SQL; check application bind definitions.
- `USER_BIND_PEEK_MISMATCH` is expected with adaptive cursor sharing; it may be intentional.
- `OPTIMIZER_MISMATCH`/`OPTIMIZER_MODE_MISMATCH` means sessions have different optimizer environments (for example, `OPTIMIZER_MODE`, `OPTIMIZER_FEATURES_ENABLE`); check session parameters.
- `LITERAL_MISMATCH` indicates literal SQL; use binds or `CURSOR_SHARING` (with caution).
- `TRANSLATION_MISMATCH` means the same SQL text resolves to different objects (for example, different schemas or synonyms); check `CURRENT_SCHEMA`.
- `STB_OBJECT_MISMATCH` indicates plan management objects changed; inspect SQL plan baselines/profiles.
- `PURGED_CURSOR` is a lifecycle signal, not necessarily a performance problem.

#### F. Related Views

- `V$SQL` / `V$SQLAREA` — child/parent stats.
- `V$SQL_PLAN` — plans for each child.
- `V$SQLSTATS` — aggregate stats.
- `V$SQL_BIND_CAPTURE` — captured bind values.
- `DBA_HIST_SQLSTAT` — historical stats.

#### G. Limitations

- Only exists while the cursor is in the shared pool.
- Reason flags vary by release; verify column names.
- A `Y` flag explains non-sharing but does not prove performance impact.
- `REASON` is a CLOB/XML; parsing it is optional.
- Instance-local; use `GV$SQL_SHARED_CURSOR` for RAC.

---

## 8. Memory and Resource Views

This section covers SGA/PGA memory structure, buffer cache behavior, and the advisory views that estimate the effect of changing memory sizes. The architectural context is in Section 17.

### 8.1 V$SGA

#### A. Overview

- **Full name:** `V$SGA`
- **Category:** Memory and resources.
- **Purpose:** Summary of the System Global Area (SGA) components and their sizes.
- **Type:** Dynamic performance view.
- **Scope:** Instance.
- **Currency:** Current.

#### B. What Information It Exposes

`V$SGA` returns a small number of rows summarizing the major SGA components, such as:

- `Fixed Size`
- `Variable Size`
- `Database Buffers`
- `Redo Buffers`

It is a high-level view. Use `V$SGAINFO` for more component detail and `V$SGASTAT` for allocation detail within pools.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `NAME` | `VARCHAR2(20)` | — | SGA component name | High-level component |
| `VALUE` | `NUMBER` | bytes | Component size | Convert to MB/GB for display |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

SGA component sizes:

```sql
SELECT name,
       ROUND(value / 1024 / 1024, 1) AS size_mb
FROM   v$sga
ORDER  BY name;
```

Total SGA:

```sql
SELECT ROUND(SUM(value) / 1024 / 1024, 1) AS total_sga_mb
FROM   v$sga;
```

#### E. Interpretation and Analysis

- `Database Buffers` is the buffer cache portion; its size is a major determinant of physical I/O.
- `Redo Buffers` is the redo log buffer; too small can increase `log file sync`/`log buffer space` waits, but larger is not always better.
- `Variable Size` includes the shared pool, large pool, Java pool, streams pool, and other allocations; use `V$SGAINFO`/`V$SGASTAT` to break it down.
- Compare with `SGA_TARGET`/`SGA_MAX_SIZE`/`MEMORY_TARGET` to see whether the SGA is at its target.
- This view is a summary; it does not show free space inside the shared pool.

#### F. Related Views

- `V$SGAINFO` — detailed SGA component sizes and resizability.
- `V$SGASTAT` — allocation detail by pool and name.
- `V$SGA_DYNAMIC_COMPONENTS` — dynamic component sizes/targets.
- `V$SGA_RESIZE_OPS` — recent resize operations.
- `V$PARAMETER` — `sga_target`, `sga_max_size`, `memory_target`.

#### G. Limitations

- Summary only; not suitable for diagnosing shared-pool fragmentation.
- Current values only; no history.
- `CON_ID` semantics follow the container context.
- It does not include PGA.

---

### 8.2 V$SGAINFO

#### A. Overview

- **Full name:** `V$SGAINFO`
- **Category:** Memory and resources.
- **Purpose:** Detailed SGA component sizes, including whether each component is resizable.
- **Type:** Dynamic performance view.
- **Scope:** Instance.
- **Currency:** Current.

#### B. What Information It Exposes

`V$SGAINFO` lists individual SGA components (for example, buffer cache, shared pool, large pool, Java pool, streams pool, redo buffer, fixed SGA, granule size) with their current sizes and a `RESIZEABLE` flag. It is more granular than `V$SGA` and is useful for capacity reporting and for confirming automatic memory management behavior.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `NAME` | `VARCHAR2` | — | SGA component name | Component identifier |
| `BYTES` | `NUMBER` | bytes | Component size | Convert for display |
| `RESIZEABLE` | `VARCHAR2(3)` | — | `YES`/`NO` | Whether the component can be resized dynamically |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

SGA component detail:

```sql
SELECT name,
       ROUND(bytes / 1024 / 1024, 1) AS size_mb,
       resizeable
FROM   v$sgainfo
ORDER  BY bytes DESC;
```

Total and resizable components:

```sql
SELECT resizeable,
       COUNT(*) AS components,
       ROUND(SUM(bytes) / 1024 / 1024, 1) AS total_mb
FROM   v$sgainfo
GROUP  BY resizeable;
```

#### E. Interpretation and Analysis

- `RESIZEABLE = 'YES'` components can be adjusted by automatic memory management or `ALTER SYSTEM`; `NO` components are fixed at startup.
- `Granule Size` determines the minimum unit of SGA resize; a small granule allows finer adjustments.
- `Maximum SGA Size` shows the upper bound; compare with `SGA_MAX_SIZE`/`MEMORY_MAX_TARGET`.
- Component sizes should be interpreted with `V$SGASTAT` free-space data; a large shared pool can still be fragmented or full.

#### F. Related Views

- `V$SGA` — summary.
- `V$SGASTAT` — allocation detail.
- `V$SGA_DYNAMIC_COMPONENTS` — dynamic component targets.
- `V$MEMORY_DYNAMIC_COMPONENTS` — memory target components.
- `V$PARAMETER` — memory parameters.

#### G. Limitations

- Current only; no history.
- Component naming can vary by release/configuration.
- It does not show free memory inside each pool; use `V$SGASTAT`.

---

### 8.3 V$SGASTAT

#### A. Overview

- **Full name:** `V$SGASTAT`
- **Category:** Memory and resources.
- **Purpose:** Detailed SGA memory allocation by pool and named statistic, including free and permanent memory.
- **Type:** Dynamic performance view.
- **Scope:** Instance.
- **Currency:** Current.

#### B. What Information It Exposes

`V$SGASTAT` breaks the SGA into rows such as:

- shared pool `free memory`, `permanent memory`, and named allocations (for example, `sql area`, `library cache`, `row cache`, `miscellaneous`);
- large pool allocations;
- Java pool, streams pool, in-memory pool, NUMA pool allocations;
- buffer cache and other components, depending on release.

It is the view to use when you need to know how full the shared pool is, how much is free, or which named allocation is consuming memory.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `POOL` | `VARCHAR2(14)` | — | Pool name | `shared pool`, `large pool`, `java pool`, `streams pool`, `in-memory pool`, `numa pool`, etc. |
| `NAME` | `VARCHAR2(26)` | — | Allocation name | `free memory`, `sql area`, etc. |
| `BYTES` | `NUMBER` | bytes | Allocated bytes | Convert for display |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Shared pool free and permanent memory:

```sql
SELECT name, ROUND(bytes / 1024 / 1024, 1) AS mb
FROM   v$sgastat
WHERE  pool = 'shared pool'
AND    name IN ('free memory', 'permanent memory')
ORDER  BY name;
```

Top shared-pool allocations:

```sql
SELECT name, ROUND(bytes / 1024 / 1024, 1) AS mb
FROM   v$sgastat
WHERE  pool = 'shared pool'
ORDER  BY bytes DESC
FETCH FIRST 20 ROWS ONLY;
```

Memory by pool:

```sql
SELECT NVL(pool, '(none)') AS pool,
       ROUND(SUM(bytes) / 1024 / 1024, 1) AS total_mb
FROM   v$sgastat
GROUP  BY pool
ORDER  BY total_mb DESC;
```

#### E. Interpretation and Analysis

- `free memory` in the shared pool is not the only measure of health; fragmentation and reserved-area behavior matter. A small free amount can still be normal if the pool is stable.
- `sql area` growth indicates parsed SQL memory; correlate with `V$SQL`/`V$SQLSTATS` and shared-pool advice.
- `library cache` and `row cache` allocations reflect cached metadata; large values are not automatically problems.
- A shrinking `free memory` combined with increasing `RELOADS`/parse failures suggests shared-pool pressure.
- `permanent memory` is memory that cannot be freed; its growth can reduce available shared-pool capacity.

#### F. Related Views

- `V$SGA` / `V$SGAINFO` — component sizes.
- `V$SHARED_POOL_ADVICE` — sizing advice.
- `V$LIBRARYCACHE` — library cache hit/reload behavior.
- `V$ROWCACHE` — dictionary cache.
- `V$DB_OBJECT_CACHE` — cached objects.
- `V$SQL` / `V$SQLSTATS` — SQL memory consumers.

#### G. Limitations

- `POOL`/`NAME` values and granularity vary by release and configuration.
- Current only.
- `free memory` can be misleading without understanding sub-pools and reserved areas.
- It does not show PGA memory.

---

### 8.4 V$PGASTAT

#### A. Overview

- **Full name:** `V$PGASTAT`
- **Category:** Memory and resources (PGA).
- **Purpose:** PGA memory usage and automatic PGA memory manager statistics.
- **Type:** Dynamic performance view.
- **Scope:** Instance.
- **Currency:** Current, with cumulative counters since startup.

#### B. What Information It Exposes

`V$PGASTAT` reports:

- the PGA aggregate target and auto target;
- total PGA in use/allocated and maximum allocated;
- freeable PGA memory;
- process count and maximum process count;
- PGA memory freed back to the OS;
- PGA used for automatic/manual work areas;
- over-allocation count;
- bytes processed / extra bytes read-written and cache hit percentage (work-area advice inputs);
- recompute counts.

It is the primary view for assessing whether `PGA_AGGREGATE_TARGET` (or `MEMORY_TARGET`) is adequate.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `NAME` | `VARCHAR2(64)` | — | Statistic name | See the documented statistics list |
| `VALUE` | `NUMBER` | `UNIT` | Statistic value | Unit depends on the row |
| `UNIT` | `VARCHAR2(12)` | — | Unit | `bytes`, `microseconds`, or `percent` |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

PGA target and usage:

```sql
SELECT name,
       value,
       unit
FROM   v$pgastat
WHERE  name IN ('aggregate PGA target parameter',
                'aggregate PGA auto target',
                'total PGA in use',
                'total PGA allocated',
                'maximum PGA allocated',
                'total freeable PGA memory',
                'process count',
                'max processes count',
                'over allocation count',
                'cache hit percentage')
ORDER  BY name;
```

PGA usage as a percentage of the target:

```sql
SELECT ROUND(100 * used.value / NULLIF(target.value, 0), 2) AS pct_of_target
FROM   v$pgastat used
JOIN   v$pgastat target
       ON target.name = 'aggregate PGA target parameter'
WHERE  used.name = 'total PGA allocated';
```

Work-area cache hit percentage and over-allocation:

```sql
SELECT name, value, unit
FROM   v$pgastat
WHERE  name IN ('cache hit percentage', 'over allocation count',
                'bytes processed', 'extra bytes read/written')
ORDER  BY name;
```

#### E. Interpretation and Analysis

- `total PGA allocated` near or above `aggregate PGA target parameter` indicates PGA pressure; the instance may be spilling to temp or hitting `PGA_AGGREGATE_LIMIT`.
- `over allocation count` increasing means the PGA target is too small for the workload; correlate with `V$SQL_WORKAREA` multi-pass executions.
- `cache hit percentage` is the estimated work-area cache hit ratio from the PGA advisory; a low value suggests more PGA would help, but it is a model, not a guarantee.
- `total freeable PGA memory` is memory the instance could release; a low value under pressure is a warning sign.
- `max processes count` relates to `PROCESSES`/`SESSIONS` limits and PGA allocation.
- Do not interpret `total PGA in use` as a leak; PGA is allocated/freed by design. A steadily growing value with no workload change can indicate a leak or a long-lived work area.

#### F. Related Views

- `V$PGA_TARGET_ADVICE` — estimated effect of changing the PGA target.
- `V$PROCESS` — per-process PGA.
- `V$PROCESS_MEMORY` — detailed process memory (where available).
- `V$SQL_WORKAREA` / `V$SQL_WORKAREA_ACTIVE` — work-area memory/temp.
- `V$MEMORY_TARGET_ADVICE` — automatic memory management advice.
- `V$PARAMETER` — `pga_aggregate_target`, `pga_aggregate_limit`, `memory_target`.

#### G. Limitations

- Some statistics are cumulative since startup; use deltas for a window.
- `cache hit percentage` and advice values are estimates.
- Units vary by row; always read `UNIT`.
- It does not show individual session/process PGA; use `V$PROCESS`.
- Instance-local; use `GV$PGASTAT` for RAC.

---

### 8.5 V$PGA_TARGET_ADVICE

#### A. Overview

- **Full name:** `V$PGA_TARGET_ADVICE`
- **Category:** Memory and resources (PGA advice).
- **Purpose:** Estimates the effect of different `PGA_AGGREGATE_TARGET` values on cache hit percentage, extra I/O, and over-allocation.
- **Type:** Dynamic performance view.
- **Scope:** Instance.
- **Currency:** Current advice, based on observed work-area behavior.

#### B. What Information It Exposes

The view presents hypothetical PGA targets as multiples of the current target, with estimates:

- `ESTD_PGA_CACHE_HIT_PERCENTAGE` — estimated work-area cache hit percentage;
- `ESTD_EXTRA_BYTES_RW` — estimated extra bytes read/written at that target;
- `ESTD_OVERALLOC_COUNT` — estimated over-allocation count;
- `BYTES_PROCESSED` and `ESTD_TIME`.

It is advisory: the estimates are based on the workload observed since startup and may not hold after a workload change.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `PGA_TARGET_FOR_ESTIMATE` | `NUMBER` | bytes | Hypothetical PGA target | Candidate size |
| `PGA_TARGET_FACTOR` | `NUMBER` | ratio | Target divided by current target | Multiplier such as `0.25`, `0.5`, `1`, `1.5`, `2` |
| `ADVICE_STATUS` | `VARCHAR2(3)` | — | `ON`/`OFF` | Advice enabled/disabled |
| `BYTES_PROCESSED` | `NUMBER` | bytes | Bytes processed by work areas | Workload volume |
| `ESTD_TIME` | `NUMBER` | seconds | Estimated time to process those bytes | Cost estimate |
| `ESTD_EXTRA_BYTES_RW` | `NUMBER` | bytes | Estimated extra bytes read/written at that target | Spill cost |
| `ESTD_PGA_CACHE_HIT_PERCENTAGE` | `NUMBER` | percent | Estimated cache hit percentage | Memory benefit |
| `ESTD_OVERALLOC_COUNT` | `NUMBER` | count | Estimated over-allocation count | Pressure indicator |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

PGA advice curve:

```sql
SELECT pga_target_for_estimate / 1024 / 1024 AS target_mb,
       pga_target_factor,
       estd_pga_cache_hit_percentage,
       estd_extra_bytes_rw / 1024 / 1024 AS extra_mb,
       estd_overalloc_count,
       advice_status
FROM   v$pga_target_advice
ORDER  BY pga_target_for_estimate;
```

Find the smallest target with no estimated over-allocation:

```sql
SELECT pga_target_for_estimate / 1024 / 1024 AS target_mb,
       estd_pga_cache_hit_percentage,
       estd_overalloc_count
FROM   v$pga_target_advice
WHERE  estd_overalloc_count = 0
ORDER  BY pga_target_for_estimate
FETCH FIRST 5 ROWS ONLY;
```

#### E. Interpretation and Analysis

- The advice curve often shows diminishing returns: beyond a certain target, cache hit percentage rises slowly while memory use grows.
- A nonzero `ESTD_OVERALLOC_COUNT` at the current target suggests the target is too small.
- `ESTD_EXTRA_BYTES_RW` quantifies spill cost; increasing the target should reduce it.
- The advice is based on observed work areas; a change in SQL/plan mix can invalidate the recommendation.
- Compare the advice with actual `V$PGASTAT` over-allocation and `V$SQL_WORKAREA` multi-pass counts.

#### F. Related Views

- `V$PGASTAT` — current PGA behavior.
- `V$SQL_WORKAREA` — work-area execution modes.
- `V$MEMORY_TARGET_ADVICE` — memory-target advice.
- `V$PARAMETER` — `pga_aggregate_target`.

#### G. Limitations

- Advice is workload-dependent and based on the current instance lifetime.
- `ADVICE_STATUS = 'OFF'` means advice is disabled; results may be stale or absent.
- It does not account for non-work-area PGA (PL/SQL, sessions, etc.).
- Instance-local; use `GV$PGA_TARGET_ADVICE` for RAC.

---

### 8.6 V$MEMORY_TARGET_ADVICE

#### A. Overview

- **Full name:** `V$MEMORY_TARGET_ADVICE`
- **Category:** Memory and resources (automatic memory management advice).
- **Purpose:** Estimates DB time at different `MEMORY_TARGET` sizes.
- **Type:** Dynamic performance view.
- **Scope:** Instance.
- **Currency:** Current advice.

#### B. What Information It Exposes

When automatic memory management is enabled, Oracle can redistribute memory between SGA and PGA. This view estimates the DB time that would result from different total memory targets. It helps answer: *Would giving the instance more/less total memory materially improve performance?*

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `MEMORY_SIZE` | `NUMBER` | bytes | Current or proposed memory size | Target candidate |
| `MEMORY_SIZE_FACTOR` | `NUMBER` | ratio | Multiple of current size | 0.25, 0.5, 0.75, 1, 1.5, 1.75, 2 |
| `ESTD_DB_TIME` | `NUMBER` | DB time (estimated) | Estimated DB time for the workload | Lower is better |
| `ESTD_DB_TIME_FACTOR` | `NUMBER` | ratio | Estimated DB time relative to current | <1 means improvement |
| `VERSION` | `NUMBER` | — | Recommendation version | Changes as advice is recomputed |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Memory-target advice curve:

```sql
SELECT memory_size / 1024 / 1024 AS memory_mb,
       memory_size_factor,
       estd_db_time,
       estd_db_time_factor,
       version
FROM   v$memory_target_advice
ORDER  BY memory_size;
```

Current versus doubled memory:

```sql
SELECT memory_size / 1024 / 1024 AS memory_mb,
       estd_db_time_factor
FROM   v$memory_target_advice
WHERE  memory_size_factor IN (1, 2)
ORDER  BY memory_size_factor;
```

#### E. Interpretation and Analysis

- `ESTD_DB_TIME_FACTOR < 1` indicates an estimated improvement; the magnitude suggests whether the change is worth the memory.
- A flat curve (little change beyond a point) suggests the instance is not memory-bound at that workload.
- The estimate is based on the observed workload; a different workload may produce different results.
- Consider `MEMORY_MAX_TARGET` and OS memory before changing `MEMORY_TARGET`.

#### F. Related Views

- `V$MEMORY_DYNAMIC_COMPONENTS` — current dynamic component sizes/targets.
- `V$MEMORY_RESIZE_OPS` — recent resize operations.
- `V$PGA_TARGET_ADVICE` — PGA-specific advice.
- `V$DB_CACHE_ADVICE` / `V$SHARED_POOL_ADVICE` — component advice.
- `V$PARAMETER` — `memory_target`, `memory_max_target`.

#### G. Limitations

- Only meaningful with automatic memory management enabled.
- Advice is workload-dependent.
- It estimates DB time, not user response time or SLA.
- It does not replace OS-level memory analysis.
- Instance-local; use `GV$MEMORY_TARGET_ADVICE` for RAC.

---

### 8.7 V$BUFFER_POOL_STATISTICS

#### A. Overview

- **Full name:** `V$BUFFER_POOL_STATISTICS`
- **Category:** Memory and resources (buffer cache).
- **Purpose:** Per-buffer-pool statistics: buffer counts, gets, writes, scans, and buffer-cache waits.
- **Type:** Dynamic performance view.
- **Scope:** Instance/buffer pool.
- **Currency:** Cumulative since instance startup.

#### B. What Information It Exposes

This view reports activity for each buffer pool (`DEFAULT`, `KEEP`, `RECYCLE`, and non-standard block-size pools):

- buffer set sizes and counts;
- `BUF_GOT` (buffers gotten), `SUM_WRITE` (buffers written), `SUM_SCAN` (buffers scanned);
- `FREE_BUFFER_WAIT`, `WRITE_COMPLETE_WAIT`, `BUFFER_BUSY_WAIT` (cache contention indicators);
- `DB_BLOCK_GETS`, `CONSISTENT_GETS`, `PHYSICAL_READS`, `PHYSICAL_WRITES`, `DB_BLOCK_CHANGE`.

It is useful for comparing pool behavior and detecting buffer-cache pressure.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `ID` | `NUMBER` | — | Buffer pool identifier | Pool identity |
| `NAME` | `VARCHAR2(20)` | — | Pool name | `DEFAULT`, `KEEP`, `RECYCLE` |
| `BLOCK_SIZE` | `NUMBER` | bytes | Pool block size | Standard or non-standard block size |
| `SET_MSIZE` | `NUMBER` | buffers | Maximum set size | Pool capacity |
| `CNUM_REPL` | `NUMBER` | buffers | Buffers on replacement list | Pool composition |
| `CNUM_WRITE` | `NUMBER` | buffers | Buffers on write list | Dirty buffer count |
| `CNUM_SET` | `NUMBER` | buffers | Buffers in set | Pool size |
| `BUF_GOT` | `NUMBER` | count | Buffers gotten | Activity |
| `SUM_WRITE` | `NUMBER` | count | Buffers written | Write activity |
| `SUM_SCAN` | `NUMBER` | count | Buffers scanned | Scan activity |
| `FREE_BUFFER_WAIT` | `NUMBER` | waits | Free-buffer waits | Cache pressure |
| `WRITE_COMPLETE_WAIT` | `NUMBER` | waits | Write-complete waits | Cache pressure |
| `BUFFER_BUSY_WAIT` | `NUMBER` | waits | Buffer-busy waits | Hot-block contention |
| `FREE_BUFFER_INSPECTED` | `NUMBER` | buffers | Free buffers inspected | Replacement work |
| `DIRTY_BUFFERS_INSPECTED` | `NUMBER` | buffers | Dirty buffers inspected | Replacement work |
| `DB_BLOCK_CHANGE` | `NUMBER` | blocks | Blocks changed | DML intensity |
| `DB_BLOCK_GETS` | `NUMBER` | blocks | Current-mode gets | DML/index access |
| `CONSISTENT_GETS` | `NUMBER` | blocks | Consistent gets | Query access |
| `PHYSICAL_READS` | `NUMBER` | blocks | Physical reads | Disk I/O |
| `PHYSICAL_WRITES` | `NUMBER` | blocks | Physical writes | Disk I/O |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Buffer pool activity:

```sql
SELECT name,
       block_size,
       cnum_set,
       buf_got,
       sum_write,
       sum_scan,
       free_buffer_wait,
       write_complete_wait,
       buffer_busy_wait,
       physical_reads,
       physical_writes
FROM   v$buffer_pool_statistics
ORDER  BY name;
```

Cache hit ratio by pool (with the usual caveat):

```sql
SELECT name,
       ROUND(100 * (1 - physical_reads /
                    NULLIF(db_block_gets + consistent_gets, 0)), 2) AS hit_ratio_pct
FROM   v$buffer_pool_statistics
WHERE  db_block_gets + consistent_gets > 0;
```

Top buffer-busy wait pools:

```sql
SELECT name, buffer_busy_wait, free_buffer_wait, write_complete_wait
FROM   v$buffer_pool_statistics
ORDER  BY buffer_busy_wait DESC;
```

#### E. Interpretation and Analysis

- `FREE_BUFFER_WAIT` and `WRITE_COMPLETE_WAIT` growing indicate the cache cannot supply clean buffers quickly; causes include a too-small cache, heavy DML, or slow writes.
- `BUFFER_BUSY_WAIT` indicates multiple sessions waiting for the same block; common with hot tables/indexes and high concurrency.
- A high cache hit ratio does not prove good performance; a query doing millions of logical reads can have a high hit ratio and still be expensive.
- `KEEP`/`RECYCLE` pools should be used deliberately; a `KEEP` pool that is too small can still cause waits.
- Non-standard block-size pools have separate statistics; do not mix them with the default pool.

#### F. Related Views

- `V$DB_CACHE_ADVICE` — cache size advice.
- `V$BUFFER_POOL` — pool configuration (where available).
- `V$SGASTAT` — buffer cache memory.
- `V$SYSTEM_EVENT` — `db file sequential/scattered read`, `free buffer waits`, `buffer busy waits`.
- `V$SQL`/`V$SQLSTATS` — SQL-level I/O.
- `V$BH` — buffer cache contents (advanced).

#### G. Limitations

- Cumulative since startup; use deltas for a window.
- Hit ratios are workload-dependent and can be misleading.
- `V$BUFFER_POOL_STATISTICS` may not be available in all releases/configurations; `V$BUFFER_POOL`/`V$SGASTAT` are alternatives.
- It does not show which objects are hot; use `V$SEGMENT_STATISTICS` or `V$BH`.
- Instance-local; use `GV$BUFFER_POOL_STATISTICS` for RAC.

---

### 8.8 V$DB_CACHE_ADVICE

#### A. Overview

- **Full name:** `V$DB_CACHE_ADVICE`
- **Category:** Memory and resources (buffer cache advice).
- **Purpose:** Estimates the effect of different buffer cache sizes on physical reads and read time.
- **Type:** Dynamic performance view.
- **Scope:** Instance/buffer pool.
- **Currency:** Advice based on observed workload; may be historical if advice is disabled.

#### B. What Information It Exposes

For each buffer pool and a range of hypothetical sizes, the view estimates:

- physical reads (`ESTD_PHYSICAL_READS`);
- physical-read factor relative to the current size (`ESTD_PHYSICAL_READ_FACTOR`);
- physical-read time and percentage of DB time (`ESTD_PHYSICAL_READ_TIME`, `ESTD_PCT_OF_DB_TIME_FOR_READS`);
- RAC cluster read estimates (`ESTD_CLUSTER_READS`, `ESTD_CLUSTER_READ_TIME`).

It is used to decide whether increasing the buffer cache would meaningfully reduce I/O.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `ID` | `NUMBER` | — | Buffer pool identifier | 1–8 |
| `NAME` | `VARCHAR2(20)` | — | Buffer pool name | `DEFAULT`, `KEEP`, `RECYCLE` |
| `BLOCK_SIZE` | `NUMBER` | bytes | Pool block size | Standard/non-standard |
| `ADVICE_STATUS` | `VARCHAR2(3)` | — | `ON`/`OFF` | Advice running/disabled |
| `SIZE_FOR_ESTIMATE` | `NUMBER` | MB | Hypothetical cache size | Candidate size |
| `SIZE_FACTOR` | `NUMBER` | ratio | Size relative to current | Multiplier |
| `BUFFERS_FOR_ESTIMATE` | `NUMBER` | buffers | Hypothetical buffer count | Candidate size |
| `ESTD_PHYSICAL_READ_FACTOR` | `NUMBER` | ratio | Estimated reads / actual reads | <1 means fewer reads |
| `ESTD_PHYSICAL_READS` | `NUMBER` | reads | Estimated physical reads | Lower is better |
| `ESTD_PHYSICAL_READ_TIME` | `NUMBER` | seconds | Estimated disk read time | Cost estimate |
| `ESTD_PCT_OF_DB_TIME_FOR_READS` | `NUMBER` | percent | Estimated read time as % of DB time | Impact estimate |
| `ESTD_CLUSTER_READS` | `NUMBER` | reads | Estimated RAC global cache reads | RAC only |
| `ESTD_CLUSTER_READ_TIME` | `NUMBER` | seconds | Estimated RAC read time | RAC only |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Cache advice for the default pool:

```sql
SELECT size_for_estimate AS size_mb,
       size_factor,
       estd_physical_reads,
       estd_physical_read_factor,
       estd_physical_read_time,
       estd_pct_of_db_time_for_reads,
       advice_status
FROM   v$db_cache_advice
WHERE  name = 'DEFAULT'
ORDER  BY size_for_estimate;
```

Find the size beyond which read reduction flattens:

```sql
SELECT size_for_estimate AS size_mb,
       estd_physical_read_factor,
       estd_physical_reads
FROM   v$db_cache_advice
WHERE  name = 'DEFAULT'
AND    advice_status = 'ON'
ORDER  BY size_for_estimate;
```

#### E. Interpretation and Analysis

- A large drop in `ESTD_PHYSICAL_READ_FACTOR` as size increases suggests the cache is currently undersized.
- If the curve flattens, additional cache buys little; the working set may already fit, or the workload may be dominated by full scans/direct I/O.
- `ESTD_PCT_OF_DB_TIME_FOR_READS` puts the benefit in context; reducing a small fraction of DB time may not justify memory.
- `ADVICE_STATUS = 'OFF'` means estimates are historical (from when advice was last on) or unavailable; do not treat them as live.
- The advice is based on the observed access pattern; a plan/workload change can invalidate it.

#### F. Related Views

- `V$BUFFER_POOL_STATISTICS` — current cache behavior.
- `V$SGASTAT` — buffer cache memory.
- `V$SYSTEM_EVENT` — read wait events.
- `V$IOSTAT_FILE` / `V$FILESTAT` — file-level I/O.
- `V$MEMORY_TARGET_ADVICE` — total memory advice.

#### G. Limitations

- Advice is workload-dependent and based on the instance's observed behavior.
- Requires cache advice to be enabled (`DB_CACHE_ADVICE` parameter/`ADVICE_STATUS`).
- It estimates physical reads/time, not user response time.
- Direct reads/full scans may not benefit from a larger cache.
- Instance-local; use `GV$DB_CACHE_ADVICE` for RAC.

---

### 8.9 V$SHARED_POOL_ADVICE

#### A. Overview

- **Full name:** `V$SHARED_POOL_ADVICE`
- **Category:** Memory and resources (shared pool advice).
- **Purpose:** Estimates the effect of different shared pool sizes on library cache memory, object reloads, and parse time.
- **Type:** Dynamic performance view.
- **Scope:** Instance.
- **Currency:** Current advice based on observed library cache behavior.

#### B. What Information It Exposes

For a range of hypothetical shared pool sizes, the view estimates:

- library cache memory used (`ESTD_LC_SIZE`);
- number of library cache objects (`ESTD_LC_MEMORY_OBJECTS`);
- parse/load time saved (`ESTD_LC_TIME_SAVED`, `ESTD_LC_TIME_SAVED_FACTOR`);
- load time (`ESTD_LC_LOAD_TIME`, `ESTD_LC_LOAD_TIME_FACTOR`);
- object hits (`ESTD_LC_MEMORY_OBJECT_HITS`).

It helps decide whether increasing the shared pool would reduce reloads/parsing.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SHARED_POOL_SIZE_FOR_ESTIMATE` | `NUMBER` | MB | Hypothetical shared pool size | Candidate size |
| `SHARED_POOL_SIZE_FACTOR` | `NUMBER` | ratio | Size relative to current | Multiplier |
| `ESTD_LC_SIZE` | `NUMBER` | MB | Estimated library cache memory used | Memory estimate |
| `ESTD_LC_MEMORY_OBJECTS` | `NUMBER` | count | Estimated library cache objects | Object count |
| `ESTD_LC_TIME_SAVED` | `NUMBER` | seconds | Estimated parse time saved | Benefit |
| `ESTD_LC_TIME_SAVED_FACTOR` | `NUMBER` | ratio | Relative parse time saved | <1 means improvement |
| `ESTD_LC_LOAD_TIME` | `NUMBER` | seconds | Estimated load time | Cost |
| `ESTD_LC_LOAD_TIME_FACTOR` | `NUMBER` | ratio | Relative load time | <1 means improvement |
| `ESTD_LC_MEMORY_OBJECT_HITS` | `NUMBER` | hits | Estimated object hits | Benefit |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Shared pool advice curve:

```sql
SELECT shared_pool_size_for_estimate AS size_mb,
       shared_pool_size_factor,
       estd_lc_size,
       estd_lc_memory_objects,
       estd_lc_time_saved,
       estd_lc_time_saved_factor,
       estd_lc_load_time_factor
FROM   v$shared_pool_advice
ORDER  BY shared_pool_size_for_estimate;
```

Find the size where time-saved factor stops improving:

```sql
SELECT shared_pool_size_for_estimate AS size_mb,
       estd_lc_time_saved_factor
FROM   v$shared_pool_advice
ORDER  BY shared_pool_size_for_estimate;
```

#### E. Interpretation and Analysis

- A significant improvement in `ESTD_LC_TIME_SAVED_FACTOR` as size increases suggests shared-pool pressure.
- A flat curve suggests the current pool is adequate for the observed library cache workload.
- `ESTD_LC_SIZE` shows how much of the pool the library cache is estimated to use; if it approaches the pool size, free memory may be tight.
- The advice does not account for non-library-cache shared-pool consumers (row cache, SQL area fragmentation, PL/SQL, etc.); use `V$SGASTAT` too.

#### F. Related Views

- `V$SGASTAT` — shared pool allocation/free memory.
- `V$LIBRARYCACHE` — reloads/hit ratios.
- `V$ROWCACHE` — dictionary cache.
- `V$SQL` — cursor loads/reloads.
- `V$DB_OBJECT_CACHE` — cached objects.

#### G. Limitations

- Advice is based on observed library cache behavior; workload changes can invalidate it.
- Estimates are models, not guarantees.
- Does not cover all shared-pool consumers.
- Instance-local; use `GV$SHARED_POOL_ADVICE` for RAC.

---

### 8.10 V$ROWCACHE (additional)

#### A. Overview

- **Full name:** `V$ROWCACHE`
- **Category:** Memory and resources (data dictionary cache).
- **Purpose:** Statistics for the data dictionary (row) cache: gets, misses, scans, modifications, and flushes by cache.
- **Type:** Dynamic performance view.
- **Scope:** Instance.
- **Currency:** Cumulative since instance startup.

#### B. What Information It Exposes

The row cache caches dictionary rows used during parsing and DDL. `V$ROWCACHE` reports activity and misses by dictionary cache (for example, `dc_objects`, `dc_tablespaces`, `dc_users`, `dc_sequences`, `dc_profiles`). A high miss rate can indicate shared-pool pressure, hard parsing, or excessive DDL.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `CACHE#` | `NUMBER` | — | Cache number | Internal ID |
| `CACHE_NAME` | `VARCHAR2` | — | Cache name | For example, `dc_objects` |
| `GETS` | `NUMBER` | count | Requests | Activity |
| `GETMISSES` | `NUMBER` | count | Misses | Cache effectiveness |
| `SCANS` | `NUMBER` | count | Scans | Activity |
| `SCANMISSES` | `NUMBER` | count | Scan misses | Cache effectiveness |
| `SCANGETS` | `NUMBER` | count | Scan gets | Activity |
| `SCANGETMISSES` | `NUMBER` | count | Scan get misses | Cache effectiveness |
| `MODIFICATIONS` | `NUMBER` | count | Modifications | DDL/update activity |
| `FLUSHES` | `NUMBER` | count | Flushes | Cache churn |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Row cache hit ratio by cache:

```sql
SELECT cache_name,
       gets,
       getmisses,
       ROUND(100 * (1 - getmisses / NULLIF(gets, 0)), 2) AS get_hit_pct,
       scans,
       scanmisses,
       modifications,
       flushes
FROM   v$rowcache
WHERE  gets > 0
ORDER  BY getmisses DESC;
```

Caches with the most flushes:

```sql
SELECT cache_name, flushes, modifications
FROM   v$rowcache
ORDER  BY flushes DESC
FETCH FIRST 20 ROWS ONLY;
```

#### E. Interpretation and Analysis

- A low hit ratio on a heavily used cache (for example, `dc_objects`) suggests the dictionary cache is under pressure or being invalidated.
- `FLUSHES`/`MODIFICATIONS` increasing rapidly can indicate DDL churn, statistics changes, or object recreation.
- Hard parsing drives row cache activity; correlate with `V$SYSSTAT` parse counters.
- A high hit ratio on a tiny number of gets is not meaningful; use deltas and absolute misses.

#### F. Related Views

- `V$SGASTAT` — shared pool memory.
- `V$LIBRARYCACHE` — library cache activity.
- `V$SYSSTAT` — parse counters.
- `V$SQL` — hard parsing/cursor loads.
- `V$SHARED_POOL_ADVICE` — shared pool sizing.

#### G. Limitations

- Cumulative since startup; use deltas.
- Cache names and counts vary by release.
- Hit ratios can be misleading.
- It does not show which SQL caused the misses.
- Instance-local; use `GV$ROWCACHE` for RAC.

---

## 9. I/O and Storage Views

This section covers the views that answer: *How much I/O is the database doing, to which files/functions, with what latency, and how much space is used or free?*

### 9.1 V$IOSTAT_FILE

#### A. Overview

- **Full name:** `V$IOSTAT_FILE`
- **Category:** I/O and storage.
- **Purpose:** I/O statistics per file: small/large reads and writes, request counts, service times, latency, and async I/O mode.
- **Type:** Dynamic performance view.
- **Scope:** File.
- **Currency:** Cumulative since instance startup.

#### B. What Information It Exposes

`V$IOSTAT_FILE` provides file-level I/O detail:

- data/temp files have per-file rows; other file types (control, log, archive, etc.) are consolidated by type;
- small (single-block) and large (multiblock) read/write megabytes and request counts;
- service time and synchronous single-block read latency;
- async I/O availability (`ASYNC_IO`) and access method (`ACCESS_METHOD`);
- read retries caused by errors.

It is one of the best views for identifying which files are I/O-hot and how slow the storage is.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `FILE_NO` | `NUMBER` | — | File number | Join to `V$DATAFILE.FILE#`/`DBA_DATA_FILES.FILE_ID` |
| `FILETYPE_ID` | `NUMBER` | — | File type ID | Data, log, archive, etc. |
| `FILETYPE_NAME` | `VARCHAR2(28)` | — | File type/name | Data/temp file name or type label |
| `SMALL_READ_MEGABYTES` | `NUMBER` | MB | Single-block read volume | Throughput |
| `SMALL_WRITE_MEGABYTES` | `NUMBER` | MB | Single-block write volume | Throughput |
| `LARGE_READ_MEGABYTES` | `NUMBER` | MB | Multiblock read volume | Throughput |
| `LARGE_WRITE_MEGABYTES` | `NUMBER` | MB | Multiblock write volume | Throughput |
| `SMALL_READ_REQS` | `NUMBER` | requests | Single-block read requests | IOPS |
| `SMALL_WRITE_REQS` | `NUMBER` | requests | Single-block write requests | IOPS |
| `SMALL_SYNC_READ_REQS` | `NUMBER` | requests | Synchronous single-block reads | Latency-sensitive reads |
| `LARGE_READ_REQS` | `NUMBER` | requests | Multiblock read requests | IOPS |
| `LARGE_WRITE_REQS` | `NUMBER` | requests | Multiblock write requests | IOPS |
| `SMALL_READ_SERVICETIME` | `NUMBER` | milliseconds | Total single-block read service time | Latency denominator |
| `SMALL_WRITE_SERVICETIME` | `NUMBER` | milliseconds | Total single-block write service time | Latency denominator |
| `SMALL_SYNC_READ_LATENCY` | `NUMBER` | milliseconds | Synchronous single-block read latency | Direct latency measure |
| `LARGE_READ_SERVICETIME` | `NUMBER` | milliseconds | Total multiblock read service time | Latency denominator |
| `LARGE_WRITE_SERVICETIME` | `NUMBER` | milliseconds | Total multiblock write service time | Latency denominator |
| `ASYNCH_IO` | `VARCHAR2(9)` | — | `ASYNC_ON`/`ASYNC_OFF` | Async I/O status |
| `ACCESS_METHOD` | `VARCHAR2(11)` | — | I/O path | `OS_LIB`, `ODM_LIB`, `ASM_MANAGED`, `DNFS_LIB` |
| `RETRIES_ON_ERROR` | `NUMBER` | count | Read retries on error | Storage errors |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Average single-block read latency by file:

```sql
SELECT file_no,
       filetype_name,
       small_read_reqs,
       ROUND(small_read_servicetime / NULLIF(small_read_reqs, 0), 2) AS avg_read_ms,
       small_sync_read_latency,
       access_method,
       asynch_io
FROM   v$iostat_file
WHERE  small_read_reqs > 0
ORDER  BY avg_read_ms DESC
FETCH FIRST 20 ROWS ONLY;
```

I/O volume by file type:

```sql
SELECT filetype_name,
       ROUND(SUM(small_read_megabytes + large_read_megabytes), 1) AS read_mb,
       ROUND(SUM(small_write_megabytes + large_write_megabytes), 1) AS write_mb,
       SUM(small_read_reqs + large_read_reqs) AS read_reqs,
       SUM(small_write_reqs + large_write_reqs) AS write_reqs
FROM   v$iostat_file
GROUP  BY filetype_name
ORDER  BY read_mb DESC;
```

Join data files to get names:

```sql
SELECT d.name,
       i.small_read_reqs,
       ROUND(i.small_read_servicetime / NULLIF(i.small_read_reqs, 0), 2) AS avg_read_ms,
       i.small_sync_read_latency,
       i.access_method
FROM   v$iostat_file i
JOIN   v$datafile d ON d.file# = i.file_no
WHERE  i.small_read_reqs > 0
ORDER  BY i.small_read_reqs DESC
FETCH FIRST 20 ROWS ONLY;
```

#### E. Interpretation and Analysis

- Average latency = service time / request count. Compare with the storage's normal latency; there is no universal threshold.
- A file with high request counts and high latency is an I/O hotspot; investigate the SQL/segments accessing it.
- `SMALL_SYNC_READ_LATENCY` is a direct synchronous single-block read latency; spikes can explain `db file sequential read` waits.
- `ASYNC_OFF` may indicate a platform/configuration limitation; it can increase synchronous I/O waits.
- `ACCESS_METHOD` tells you whether I/O goes through OS, ASM, direct NFS, or an ODM library; different paths have different behavior.
- `RETRIES_ON_ERROR` > 0 suggests storage errors; check the alert log and storage.

#### F. Related Views

- `V$FILESTAT` — data file block I/O and timing.
- `V$DATAFILE` — file names/status.
- `V$IOSTAT_FUNCTION` — I/O by database function.
- `V$IOSTAT_FUNCTION_DETAIL` — function × file type.
- `V$SYSTEM_EVENT` — I/O wait events.
- `V$SEGMENT_STATISTICS` — segment-level I/O.

#### G. Limitations

- Cumulative since startup; use deltas for a window.
- Service time is aggregate; averages can hide tail latency; use histograms where available.
- Data/temp files have per-file rows; other file types are consolidated.
- Some counters may be unavailable on certain platforms.
- Instance-local; use `GV$IOSTAT_FILE` for RAC.

---

### 9.2 V$IOSTAT_FUNCTION

#### A. Overview

- **Full name:** `V$IOSTAT_FUNCTION`
- **Category:** I/O and storage.
- **Purpose:** I/O statistics by database function (DBWR, LGWR, ARCH, RMAN, recovery, etc.).
- **Type:** Dynamic performance view.
- **Scope:** Instance/function.
- **Currency:** Cumulative since instance startup.

#### B. What Information It Exposes

This view attributes I/O to the Oracle component that issued it:

- `DBWR` (database writer)
- `LGWR` (log writer)
- `ARCH` (archiver)
- `RMAN` (backup/restore)
- `Recovery`
- `Buffer Cache Reads`, `Direct Reads`, `Direct Writes`, `Smart Scan`, `Streams AQ`, `Data Pump`, `XDB`, `Others`

For each function it reports small/large read/write megabytes and request counts, plus `NUMBER_OF_WAITS` and `WAIT_TIME` (milliseconds).

It is useful for answering: *Is the I/O from user queries, DBWR writes, LGWR commits, RMAN, or recovery?*

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `FUNCTION_ID` | `NUMBER` | — | Function identifier | Internal |
| `FUNCTION_NAME` | `VARCHAR2(18)` | — | Function name | `DBWR`, `LGWR`, `ARCH`, `RMAN`, etc. |
| `SMALL_READ_MEGABYTES` | `NUMBER` | MB | Single-block read volume | Throughput |
| `SMALL_WRITE_MEGABYTES` | `NUMBER` | MB | Single-block write volume | Throughput |
| `LARGE_READ_MEGABYTES` | `NUMBER` | MB | Multiblock read volume | Throughput |
| `LARGE_WRITE_MEGABYTES` | `NUMBER` | MB | Multiblock write volume | Throughput |
| `SMALL_READ_REQS` | `NUMBER` | requests | Single-block read requests | IOPS |
| `SMALL_WRITE_REQS` | `NUMBER` | requests | Single-block write requests | IOPS |
| `LARGE_READ_REQS` | `NUMBER` | requests | Multiblock read requests | IOPS |
| `LARGE_WRITE_REQS` | `NUMBER` | requests | Multiblock write requests | IOPS |
| `NUMBER_OF_WAITS` | `NUMBER` | waits | Synchronous I/O waits | Latency pressure |
| `WAIT_TIME` | `NUMBER` | milliseconds | Total synchronous I/O wait time | Latency pressure |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

I/O by function:

```sql
SELECT function_name,
       ROUND(small_read_megabytes + large_read_megabytes, 1) AS read_mb,
       ROUND(small_write_megabytes + large_write_megabytes, 1) AS write_mb,
       small_read_reqs + large_read_reqs AS read_reqs,
       small_write_reqs + large_write_reqs AS write_reqs,
       number_of_waits,
       ROUND(wait_time / NULLIF(number_of_waits, 0), 2) AS avg_wait_ms
FROM   v$iostat_function
ORDER  BY read_mb + write_mb DESC;
```

Functions with the longest average wait:

```sql
SELECT function_name,
       number_of_waits,
       ROUND(wait_time / NULLIF(number_of_waits, 0), 2) AS avg_wait_ms
FROM   v$iostat_function
WHERE  number_of_waits > 0
ORDER  BY avg_wait_ms DESC;
```

#### E. Interpretation and Analysis

- `DBWR` writes indicate dirty-buffer flushing; high DBWR I/O can cause `free buffer waits` and `db file parallel write` waits.
- `LGWR` I/O relates to commit/redo writes; slow LGWR I/O increases `log file sync`/`log file parallel write` waits.
- `ARCH` I/O relates to archiving; high values can delay log switches.
- `RMAN`/`Recovery` I/O can dominate during backups or recovery and affect user workload.
- `Direct Reads`/`Direct Writes` often come from parallel queries, direct-path loads, or RMAN; they bypass the buffer cache.
- Compare the function mix with the time of day and workload; a backup window explains RMAN I/O.

#### F. Related Views

- `V$IOSTAT_FILE` — per-file detail.
- `V$IOSTAT_FUNCTION_DETAIL` — function × file type.
- `V$SYSTEM_EVENT` — `db file parallel write`, `log file parallel write`, etc.
- `V$BACKUP_ASYNC_IO` / `V$BACKUP_SYNC_IO` — RMAN I/O detail.
- `V$SESS_IO` — session I/O.

#### G. Limitations

- Cumulative since startup; use deltas.
- Function names/coverage vary by release.
- `WAIT_TIME` is synchronous wait time; async I/O may not be fully represented.
- It does not attribute I/O to SQL/segments; combine with `V$IOSTAT_FILE` and segment stats.
- Instance-local; use `GV$IOSTAT_FUNCTION` for RAC.

---

### 9.3 V$IOSTAT_FUNCTION_DETAIL

#### A. Overview

- **Full name:** `V$IOSTAT_FUNCTION_DETAIL`
- **Category:** I/O and storage.
- **Purpose:** I/O statistics by database function **and file type**.
- **Type:** Dynamic performance view.
- **Scope:** Instance/function/file type.
- **Currency:** Cumulative since instance startup.

#### B. What Information It Exposes

This view combines the function dimension of `V$IOSTAT_FUNCTION` with the file-type dimension (control file, data file, log file, archive log, temp file, backup, flashback log, Data Pump dump file, other). It answers: *Which function is doing I/O to which kind of file?* For example, LGWR writes to log files, DBWR writes to data files, RMAN reads/writes backups.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `FUNCTION_ID` | `NUMBER` | — | Function identifier | Internal |
| `FUNCTION_NAME` | `VARCHAR2(18)` | — | Function name | `DBWR`, `LGWR`, `RMAN`, etc. |
| `FILETYPE_ID` | `NUMBER` | — | File type identifier | Internal |
| `FILETYPE_NAME` | `VARCHAR2(28)` | — | File type name | `Data File`, `Log File`, `Archive Log`, etc. |
| `SMALL_READ_MEGABYTES` | `NUMBER` | MB | Single-block read volume | Throughput |
| `SMALL_WRITE_MEGABYTES` | `NUMBER` | MB | Single-block write volume | Throughput |
| `LARGE_READ_MEGABYTES` | `NUMBER` | MB | Multiblock read volume | Throughput |
| `LARGE_WRITE_MEGABYTES` | `NUMBER` | MB | Multiblock write volume | Throughput |
| `SMALL_READ_REQS` | `NUMBER` | requests | Single-block read requests | IOPS |
| `SMALL_WRITE_REQS` | `NUMBER` | requests | Single-block write requests | IOPS |
| `LARGE_READ_REQS` | `NUMBER` | requests | Multiblock read requests | IOPS |
| `LARGE_WRITE_REQS` | `NUMBER` | requests | Multiblock write requests | IOPS |
| `NUMBER_OF_WAITS` | `NUMBER` | waits | Synchronous I/O waits | Latency pressure |
| `WAIT_TIME` | `NUMBER` | milliseconds | Total synchronous I/O wait time | Latency pressure |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

I/O matrix by function and file type:

```sql
SELECT function_name,
       filetype_name,
       ROUND(small_read_megabytes + large_read_megabytes, 1) AS read_mb,
       ROUND(small_write_megabytes + large_write_megabytes, 1) AS write_mb,
       small_read_reqs + large_read_reqs AS read_reqs,
       small_write_reqs + large_write_reqs AS write_reqs,
       number_of_waits,
       ROUND(wait_time / NULLIF(number_of_waits, 0), 2) AS avg_wait_ms
FROM   v$iostat_function_detail
ORDER  BY write_mb DESC;
```

Writes to data files by function:

```sql
SELECT function_name,
       ROUND(small_write_megabytes + large_write_megabytes, 1) AS write_mb,
       small_write_reqs + large_write_reqs AS write_reqs
FROM   v$iostat_function_detail
WHERE  filetype_name = 'Data File'
ORDER  BY write_mb DESC;
```

#### E. Interpretation and Analysis

- The matrix quickly separates log-write I/O (LGWR/log files) from data-write I/O (DBWR/data files) and backup I/O (RMAN/backup files).
- If LGWR log-file writes dominate write latency, check redo log placement and storage latency.
- If DBWR data-file writes dominate, check dirty-buffer flushing, checkpoint tuning, and storage throughput.
- If RMAN backup I/O dominates during a backup window, that may be expected; correlate with the schedule.

#### F. Related Views

- `V$IOSTAT_FUNCTION` — function totals.
- `V$IOSTAT_FILE` — file totals.
- `V$FILESTAT` — data file block I/O.
- `V$SYSTEM_EVENT` — I/O wait events.
- `V$BACKUP_ASYNC_IO` / `V$BACKUP_SYNC_IO` — RMAN detail.

#### G. Limitations

- Cumulative since startup; use deltas.
- Function/file-type categories vary by release.
- It does not identify individual files or SQL.
- Instance-local; use `GV$IOSTAT_FUNCTION_DETAIL` for RAC.

---

### 9.4 V$FILESTAT

#### A. Overview

- **Full name:** `V$FILESTAT`
- **Category:** I/O and storage.
- **Purpose:** Block-level I/O statistics and timing for each data file.
- **Type:** Dynamic performance view.
- **Scope:** Data file.
- **Currency:** Cumulative since instance startup.

#### B. What Information It Exposes

`V$FILESTAT` reports, per data file:

- physical reads and writes (`PHYRDS`, `PHYWRTS`);
- physical blocks read/written (`PHYBLKRD`, `PHYBLKWRT`);
- single-block reads (`SINGLEBLKRDS`);
- read/write time (`READTIM`, `WRITETIM`), single-block read time, average I/O time, and min/max single-block read/write times.

It is the classic data-file I/O view; `V$IOSTAT_FILE` provides richer request/latency detail.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `FILE#` | `NUMBER` | — | File number | Joins to `V$DATAFILE.FILE#` |
| `PHYRDS` | `NUMBER` | reads | Physical reads | Read IOPS |
| `PHYWRTS` | `NUMBER` | writes | Physical writes | Write IOPS |
| `PHYBLKRD` | `NUMBER` | blocks | Physical blocks read | Throughput |
| `PHYBLKWRT` | `NUMBER` | blocks | Physical blocks written | Throughput |
| `SINGLEBLKRDS` | `NUMBER` | reads | Single-block reads | Random I/O |
| `READTIM` | `NUMBER` | hundredths of a second | Total read time | Latency denominator |
| `WRITETIM` | `NUMBER` | hundredths of a second | Total write time | Latency denominator |
| `SINGLEBLKRDTIM` | `NUMBER` | hundredths of a second | Single-block read time | Random read latency |
| `AVGIOTIM` | `NUMBER` | hundredths of a second | Average I/O time | Overall latency |
| `LSTIOTIM` | `NUMBER` | hundredths of a second | Last I/O time | Recent latency |
| `MINIOTIM` | `NUMBER` | hundredths of a second | Minimum I/O time | Baseline |
| `MAXIORTM` | `NUMBER` | hundredths of a second | Maximum read time | Tail latency |
| `MAXIOWTM` | `NUMBER` | hundredths of a second | Maximum write time | Tail latency |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Per-file I/O with average read latency:

```sql
SELECT d.name,
       f.phyrds,
       f.phywrts,
       f.phyblkrd,
       f.phyblkwrt,
       ROUND(f.readtim * 10 / NULLIF(f.phyblkrd, 0), 2)  AS avg_read_ms_per_block,
       ROUND(f.writetim * 10 / NULLIF(f.phyblkwrt, 0), 2) AS avg_write_ms_per_block,
       f.maxiortm * 10 AS max_read_ms,
       f.maxiowtm * 10 AS max_write_ms
FROM   v$filestat f
JOIN   v$datafile d ON d.file# = f.file#
ORDER  BY f.phyrds DESC;
```

Top files by physical reads:

```sql
SELECT d.name, f.phyrds, f.phyblkrd, f.singleblkrds
FROM   v$filestat f
JOIN   v$datafile d ON d.file# = f.file#
ORDER  BY f.phyblkrd DESC
FETCH FIRST 20 ROWS ONLY;
```

#### E. Interpretation and Analysis

- `READTIM`/`WRITETIM` are in hundredths of a second; multiply by 10 to get milliseconds. Average per block = total time / blocks.
- A high `MAXIORTM`/`MAXIOWTM` relative to average indicates tail latency; storage queues or intermittent stalls can cause this.
- A file with high `SINGLEBLKRDS` and high `SINGLEBLKRDTIM` is doing random single-block I/O with high latency; investigate the SQL accessing it.
- `PHYWRTS` high relative to reads suggests write-heavy DML or checkpoint activity.
- `AVGIOTIM` is a rough average; `V$IOSTAT_FILE` provides separate small/large request latencies.

#### F. Related Views

- `V$DATAFILE` — file names/status.
- `V$IOSTAT_FILE` — richer per-file I/O.
- `V$IOSTAT_FUNCTION` — I/O by function.
- `V$SYSTEM_EVENT` — `db file sequential/scattered read`, `db file parallel write`.
- `V$SEGMENT_STATISTICS` — segment-level I/O.
- `DBA_DATA_FILES` — file size/autoextend.

#### G. Limitations

- Cumulative since startup; use deltas.
- Only data files; temp files are in `V$TEMPSTAT` (where available) or `V$IOSTAT_FILE`.
- Timing units are centiseconds; precision is limited.
- Averages hide distribution; use histograms/IOSTAT views.
- Instance-local; use `GV$FILESTAT` for RAC.

---

### 9.5 V$DATAFILE

#### A. Overview

- **Full name:** `V$DATAFILE`
- **Category:** I/O and storage.
- **Purpose:** One row per data file: identity, tablespace, status, size, checkpoint/resetlogs information, and current name.
- **Type:** Dynamic performance view.
- **Scope:** Database/instance (control-file information).
- **Currency:** Current.

#### B. What Information It Exposes

`V$DATAFILE` reports the control file's view of each data file:

- file number and relative file number;
- tablespace number;
- status/enabled state;
- size in bytes/blocks;
- checkpoint SCN/time, last change, offline/online change;
- creation and resetlogs information;
- file name and block size;
- whether the file is plugged in.

It is complementary to `DBA_DATA_FILES`: `V$DATAFILE` is control-file/instance-oriented; `DBA_DATA_FILES` is dictionary-oriented and includes autoextend/max size.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `FILE#` | `NUMBER` | — | Absolute file number | Join key |
| `CREATION_CHANGE#` | `NUMBER` | SCN | File creation SCN | File identity |
| `CREATION_TIME` | `DATE` | date/time | File creation time | File age |
| `TS#` | `NUMBER` | — | Tablespace number | Joins to tablespace metadata |
| `RFILE#` | `NUMBER` | — | Relative file number | Tablespace-relative ID |
| `STATUS` | `VARCHAR2(9)` | — | File status | `SYSTEM`, `ONLINE`, `OFFLINE`, `RECOVER`, `SYSOFF` (verify values) |
| `ENABLED` | `VARCHAR2(10)` | — | `READ WRITE`, `READ ONLY`, `DISABLED` | Access mode |
| `CHECKPOINT_CHANGE#` | `NUMBER` | SCN | Checkpoint SCN | Recovery/checkpoint state |
| `CHECKPOINT_TIME` | `DATE` | date/time | Checkpoint time | Checkpoint state |
| `UNRECOVERABLE_CHANGE#` | `NUMBER` | SCN | Last unrecoverable change | `NOLOGGING` activity |
| `UNRECOVERABLE_TIME` | `DATE` | date/time | Time of last unrecoverable change | `NOLOGGING` activity |
| `LAST_CHANGE#` | `NUMBER` | SCN | Last SCN in the file | Change tracking |
| `LAST_TIME` | `DATE` | date/time | Time of last change | Change tracking |
| `OFFLINE_CHANGE#` | `NUMBER` | SCN | SCN when taken offline | Offline history |
| `ONLINE_CHANGE#` | `NUMBER` | SCN | SCN when brought online | Online history |
| `ONLINE_TIME` | `DATE` | date/time | Time brought online | Online history |
| `BYTES` | `NUMBER` | bytes | File size | Capacity |
| `BLOCKS` | `NUMBER` | blocks | File size in blocks | Capacity |
| `CREATE_BYTES` | `NUMBER` | bytes | Size at creation | Growth |
| `NAME` | `VARCHAR2(513)` | — | File name | Path |
| `PLUGGED_IN` | `VARCHAR2(3)` | — | Whether plugged in | Multitenant |
| `BLOCK_SIZE` | `NUMBER` | bytes | File block size | I/O unit |
| `RESETLOGS_CHANGE#` | `NUMBER` | SCN | Resetlogs SCN | Incarnation |
| `RESETLOGS_TIME` | `DATE` | date/time | Resetlogs time | Incarnation |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Data file inventory:

```sql
SELECT file#,
       name,
       status,
       enabled,
       ROUND(bytes / 1024 / 1024, 1) AS size_mb,
       block_size,
       TO_CHAR(creation_time, 'YYYY-MM-DD HH24:MI:SS') AS created,
       plugged_in
FROM   v$datafile
ORDER  BY file#;
```

Files with unrecoverable changes (NOLOGGING activity):

```sql
SELECT file#, name, unrecoverable_change#, unrecoverable_time
FROM   v$datafile
WHERE  unrecoverable_change# > 0
ORDER  BY unrecoverable_time DESC;
```

Offline files:

```sql
SELECT file#, name, status, enabled, offline_change#
FROM   v$datafile
WHERE  status = 'OFFLINE'
ORDER  BY file#;
```

#### E. Interpretation and Analysis

- `STATUS`/`ENABLED` changes are important: an offline or disabled data file can make parts of the database unavailable.
- `UNRECOVERABLE_CHANGE#`/`UNRECOVERABLE_TIME` indicate `NOLOGGING` or unrecoverable operations; these files may require special handling after a restore.
- A large gap between `CREATE_BYTES` and `BYTES` indicates file growth; compare with `DBA_DATA_FILES.MAXBYTES`/autoextend.
- `CHECKPOINT_CHANGE#`/`TIME` help assess checkpoint progress and recovery point.
- `PLUGGED_IN` is relevant in multitenant databases; plugged-in files have different identity semantics.

#### F. Related Views

- `DBA_DATA_FILES` — dictionary view with autoextend/max size.
- `V$FILESTAT` — I/O statistics.
- `V$IOSTAT_FILE` — richer I/O.
- `V$DATAFILE_HEADER` — file header information (where available).
- `V$TABLESPACE` — tablespace names/IDs.
- `DBA_TABLESPACES` — tablespace metadata.

#### G. Limitations

- Control-file view; may not reflect dictionary attributes like autoextend.
- `STATUS` values can vary by release/state.
- Does not show free space; use `DBA_FREE_SPACE`/`DBA_TABLESPACE_USAGE_METRICS`.
- Instance-local; use `GV$DATAFILE` for RAC.

---

### 9.6 V$TEMPFILE

#### A. Overview

- **Full name:** `V$TEMPFILE`
- **Category:** I/O and storage.
- **Purpose:** One row per temp file: identity, tablespace, size, block size, status, and name.
- **Type:** Dynamic performance view.
- **Scope:** Database/instance.
- **Currency:** Current.

#### B. What Information It Exposes

`V$TEMPFILE` reports the temp files used by temporary tablespaces. It is the temp-file counterpart of `V$DATAFILE` and is useful for capacity and configuration checks.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `FILE#` | `NUMBER` | — | Absolute file number | Join key |
| `CREATION_CHANGE#` | `NUMBER` | SCN | Creation SCN | File identity |
| `CREATION_TIME` | `DATE` | date/time | Creation time | File age |
| `TS#` | `NUMBER` | — | Tablespace number | Tablespace identity |
| `RFILE#` | `NUMBER` | — | Relative file number | Tablespace-relative ID |
| `STATUS` | `VARCHAR2(9)` | — | File status | Availability |
| `ENABLED` | `VARCHAR2(10)` | — | Access mode | `READ WRITE`, etc. |
| `BYTES` | `NUMBER` | bytes | File size | Capacity |
| `BLOCKS` | `NUMBER` | blocks | File size in blocks | Capacity |
| `CREATE_BYTES` | `NUMBER` | bytes | Size at creation | Growth |
| `BLOCK_SIZE` | `NUMBER` | bytes | Block size | I/O unit |
| `NAME` | `VARCHAR2(513)` | — | File name | Path |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Temp file inventory:

```sql
SELECT file#, name, status, enabled,
       ROUND(bytes / 1024 / 1024, 1) AS size_mb,
       block_size
FROM   v$tempfile
ORDER  BY file#;
```

Temp space by tablespace:

```sql
SELECT t.name AS tablespace_name,
       COUNT(*) AS temp_files,
       ROUND(SUM(f.bytes) / 1024 / 1024, 1) AS total_mb
FROM   v$tempfile f
JOIN   v$tablespace t ON t.ts# = f.ts#
GROUP  BY t.name
ORDER  BY total_mb DESC;
```

#### E. Interpretation and Analysis

- A temp tablespace with several files can spread I/O; check file placement if temp I/O is a bottleneck.
- A temp file with `STATUS`/`ENABLED` issues can cause temp allocation failures.
- Compare total temp file size with `DBA_TEMP_FREE_SPACE` and `V$TEMP_SPACE_HEADER` to see how much is free.
- Autoextend settings are in `DBA_TEMP_FILES`, not `V$TEMPFILE`.

#### F. Related Views

- `DBA_TEMP_FILES` — autoextend/max size and dictionary details.
- `V$TEMP_SPACE_HEADER` — per-file used/free.
- `V$TEMPSEG_USAGE` — session temp usage.
- `DBA_TEMP_FREE_SPACE` — tablespace-level temp free space.
- `V$TABLESPACE` — tablespace names/IDs.
- `V$IOSTAT_FILE` — temp file I/O.

#### G. Limitations

- Does not show free space or autoextend details.
- Temp files are not backed up in the same way as data files; recovery semantics differ.
- Instance-local; use `GV$TEMPFILE` for RAC.

---

### 9.7 V$TEMPSEG_USAGE

#### A. Overview

- **Full name:** `V$TEMPSEG_USAGE`
- **Category:** I/O and storage (temporary space).
- **Purpose:** Temporary space currently allocated by sessions, with the SQL and session responsible.
- **Type:** Dynamic performance view.
- **Scope:** Session/temp segment.
- **Currency:** Current.

#### B. What Information It Exposes

`V$TEMPSEG_USAGE` shows which sessions are using temp space and why:

- user/session identity;
- SQL address/hash/SQL ID;
- tablespace and segment type (`SORT`, `HASH`, `DATA`, `INDEX`, `LOB_DATA`, `LOB_INDEX`);
- extents, blocks, initial extent location (`SEGFILE#`, `SEGBLK#`, `SEGRFNO#`);
- container ID.

It is the key view for a temp tablespace spike: *Who is using the temp space?*

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `USERNAME` | `VARCHAR2(128)` | — | User who requested temp space | Attribution |
| `USER` | `VARCHAR2(128)` | — | Obsolete; same as `USERNAME` | Compatibility |
| `SESSION_ADDR` | `RAW(4\|8)` | — | Session address | Joins to `V$SESSION.SADDR` |
| `SESSION_NUM` | `NUMBER` | — | Session serial/identifier | Session attribution |
| `SQLADDR` | `RAW(4\|8)` | — | SQL address | Join key |
| `SQLHASH` | `NUMBER` | — | SQL hash value | Legacy join key |
| `SQL_ID` | `VARCHAR2(13)` | — | SQL identifier | Join to `V$SQL` |
| `TABLESPACE` | `VARCHAR2(30)` | — | Temp tablespace | Capacity attribution |
| `CONTENTS` | `VARCHAR2(9)` | — | `TEMPORARY` or `PERMANENT` | Tablespace type |
| `SEGTYPE` | `VARCHAR2(9)` | — | Segment type | `SORT`, `HASH`, `DATA`, `INDEX`, `LOB_DATA`, `LOB_INDEX` |
| `SEGFILE#` | `NUMBER` | — | Initial extent file number | Location |
| `SEGBLK#` | `NUMBER` | — | Initial extent block number | Location |
| `EXTENTS` | `NUMBER` | count | Extents allocated | Temp usage |
| `BLOCKS` | `NUMBER` | blocks | Blocks allocated | Temp usage |
| `SEGRFNO#` | `NUMBER` | — | Relative file number | Location |
| `TS#` | `NUMBER` | — | Tablespace number | Tablespace identity |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |
| `SQL_ID_TEMPSEG` | `VARCHAR2(13)` | — | SQL ID that created the temp segment | Attribution |

#### D. Example SQL Queries

Current temp usage by session:

```sql
SELECT s.sid,
       s.serial#,
       s.username,
       u.tablespace,
       u.segtype,
       u.extents,
       u.blocks,
       u.blocks * t.block_size / 1024 / 1024 AS size_mb,
       u.sql_id
FROM   v$tempseg_usage u
JOIN   v$session s ON s.saddr = u.session_addr
JOIN   dba_tablespaces t ON t.tablespace_name = u.tablespace
ORDER  BY u.blocks DESC;
```

Top temp consumers:

```sql
SELECT username,
       session_addr,
       sql_id,
       tablespace,
       segtype,
       blocks,
       extents
FROM   v$tempseg_usage
ORDER  BY blocks DESC
FETCH FIRST 20 ROWS ONLY;
```

Join to SQL text (V$TEMPSEG_USAGE has `SESSION_ADDR`, not `SID`; join through `V$SESSION.SADDR`):

```sql
SELECT s.sid,
       s.serial#,
       u.sql_id,
       u.tablespace,
       u.segtype,
       u.blocks,
       q.sql_text
FROM   v$tempseg_usage u
JOIN   v$session s ON s.saddr = u.session_addr
LEFT   JOIN v$sql q
       ON q.sql_id = u.sql_id
      AND q.child_number = 0
ORDER  BY u.blocks DESC;
```

#### E. Interpretation and Analysis

- A session with a large `BLOCKS` value and `SEGTYPE = 'HASH'` is doing a hash join/sort that spilled to temp; check `V$SQL_WORKAREA_ACTIVE`.
- `SEGTYPE = 'SORT'` indicates sort spill; `DATA`/`INDEX` can indicate global temporary tables or other temp segments.
- `SQL_ID` identifies the statement responsible; join to `V$SQL`/`V$SQLSTATS` for text and plan.
- A few sessions consuming most temp space can starve others and cause `ORA-01652`; monitor `DBA_TEMP_FREE_SPACE`.
- Temp usage is transient; sample repeatedly to find the peak.

#### F. Related Views

- `V$SESSION` — session details via `SADDR = SESSION_ADDR`.
- `V$SQL` / `V$SQLSTATS` — SQL text/stats via `SQL_ID`.
- `V$SQL_WORKAREA_ACTIVE` — active work areas and temp segments.
- `V$TEMP_SPACE_HEADER` — per-file used/free.
- `DBA_TEMP_FREE_SPACE` — tablespace-level free space.
- `V$SORT_SEGMENT` — sort segment usage (where available).

#### G. Limitations

- Current only; temp usage disappears when the operation ends.
- `SESSION_NUM` is not the same as `SID`; join via `SESSION_ADDR`.
- `USER` is obsolete; use `USERNAME`.
- It shows allocated temp segments, not necessarily the peak historical usage.
- Instance-local; use `GV$TEMPSEG_USAGE` for RAC.

---

### 9.8 V$TEMP_SPACE_HEADER

#### A. Overview

- **Full name:** `V$TEMP_SPACE_HEADER`
- **Category:** I/O and storage (temporary space).
- **Purpose:** Per-file, per-locally-managed-temp-tablespace used/free space as recorded in the space header.
- **Type:** Dynamic performance view.
- **Scope:** Temp file/tablespace.
- **Currency:** Current.

#### B. What Information It Exposes

This view reports, for each temp file:

- tablespace name;
- file ID and relative file number;
- bytes/blocks used;
- bytes/blocks free.

It is a file-level complement to `DBA_TEMP_FREE_SPACE` and `V$TEMPSEG_USAGE`.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `TABLESPACE_NAME` | `VARCHAR2(30)` | — | Temp tablespace name | Capacity attribution |
| `FILE_ID` | `NUMBER` | — | Absolute file number | Join to `V$TEMPFILE.FILE#` |
| `BYTES_USED` | `NUMBER` | bytes | Bytes in use | Usage |
| `BLOCKS_USED` | `NUMBER` | blocks | Blocks in use | Usage |
| `BYTES_FREE` | `NUMBER` | bytes | Bytes free | Headroom |
| `BLOCKS_FREE` | `NUMBER` | blocks | Blocks free | Headroom |
| `RELATIVE_FNO` | `NUMBER` | — | Relative file number | Location |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Temp usage by file:

```sql
SELECT tablespace_name,
       file_id,
       relative_fno,
       ROUND(bytes_used / 1024 / 1024, 1) AS used_mb,
       ROUND(bytes_free / 1024 / 1024, 1) AS free_mb,
       ROUND(100 * bytes_used / NULLIF(bytes_used + bytes_free, 0), 2) AS used_pct
FROM   v$temp_space_header
ORDER  BY tablespace_name, file_id;
```

Temp tablespace summary:

```sql
SELECT tablespace_name,
       ROUND(SUM(bytes_used) / 1024 / 1024, 1) AS used_mb,
       ROUND(SUM(bytes_free) / 1024 / 1024, 1) AS free_mb,
       ROUND(100 * SUM(bytes_used) / NULLIF(SUM(bytes_used + bytes_free), 0), 2) AS used_pct
FROM   v$temp_space_header
GROUP  BY tablespace_name
ORDER  BY used_pct DESC;
```

#### E. Interpretation and Analysis

- A temp tablespace at or near 100% used can cause `ORA-01652` for sorts/hash joins; check `V$TEMPSEG_USAGE` for the responsible sessions.
- Free space in temp is reusable; a high-water mark that remains high after the operation ends is normal. Do not shrink temp solely because `BYTES_USED` was once high.
- Compare file-level used/free with `DBA_TEMP_FREE_SPACE` for a tablespace-level view.
- Autoextend temp files can mask capacity problems until the disk fills; check `DBA_TEMP_FILES.MAXBYTES`.

#### F. Related Views

- `DBA_TEMP_FILES` — temp file definitions/autoextend.
- `DBA_TEMP_FREE_SPACE` — tablespace-level free space.
- `V$TEMPSEG_USAGE` — session usage.
- `V$TEMPFILE` — file identity/status.
- `V$SORT_SEGMENT` — sort segment usage (where available).

#### G. Limitations

- Applies to locally managed temp tablespaces; dictionary-managed behavior differs.
- Current only.
- `BYTES_FREE` can be fragmented; a large free total does not guarantee a single large contiguous allocation.
- Instance-local; use `GV$TEMP_SPACE_HEADER` for RAC.

---

### 9.9 V$FILESPACE_USAGE

#### A. Overview

- **Full name:** `V$FILESPACE_USAGE`
- **Category:** I/O and storage (space usage).
- **Purpose:** Space allocation summary for each data file and temp file.
- **Type:** Dynamic performance view.
- **Scope:** File.
- **Currency:** Current.

#### B. What Information It Exposes

`V$FILESPACE_USAGE` summarizes allocation for data and temp files: allocated space, current file size, maximum file size, and the SCN of the last change. It is useful for a quick file-level capacity view, especially with autoextend.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `TABLESPACE_ID` | `NUMBER` | — | Tablespace ID | Attribution |
| `RFNO` | `NUMBER` | — | Relative file number | File identity |
| `ALLOCATED_SPACE` | `NUMBER` | bytes | Total allocated space | Usage |
| `FILE_SIZE` | `NUMBER` | bytes | Current file size | Capacity |
| `FILE_MAXSIZE` | `NUMBER` | bytes | Maximum file size | Autoextend ceiling |
| `CHANGESCN8` | `NUMBER` | SCN | SCN of last change | Freshness |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

File allocation versus maximum size:

```sql
SELECT f.tablespace_id,
       f.rfno,
       ROUND(f.allocated_space / 1024 / 1024, 1) AS allocated_mb,
       ROUND(f.file_size / 1024 / 1024, 1) AS file_size_mb,
       ROUND(f.file_maxsize / 1024 / 1024, 1) AS max_mb,
       ROUND(100 * f.allocated_space / NULLIF(f.file_maxsize, 0), 2) AS pct_of_max
FROM   v$filespace_usage f
ORDER  BY pct_of_max DESC;
```

Join to file names:

```sql
SELECT d.name,
       ROUND(f.allocated_space / 1024 / 1024, 1) AS allocated_mb,
       ROUND(f.file_size / 1024 / 1024, 1) AS file_size_mb,
       ROUND(f.file_maxsize / 1024 / 1024, 1) AS max_mb
FROM   v$filespace_usage f
JOIN   v$datafile d ON d.rfile# = f.rfno
ORDER  BY f.allocated_space DESC;
```

#### E. Interpretation and Analysis

- `ALLOCATED_SPACE` close to `FILE_MAXSIZE` means the file is near its autoextend ceiling; growth may fail.
- `FILE_SIZE` below `FILE_MAXSIZE` with autoextend enabled means the file can grow; check OS disk space.
- `CHANGESCN8` helps detect whether the file has changed recently.
- The view is a summary; use `DBA_DATA_FILES`/`DBA_FREE_SPACE` for detailed free-space analysis.

#### F. Related Views

- `DBA_DATA_FILES` / `DBA_TEMP_FILES` — definitions/autoextend.
- `DBA_FREE_SPACE` — free extents.
- `DBA_TABLESPACE_USAGE_METRICS` — tablespace usage.
- `V$DATAFILE` / `V$TEMPFILE` — file identity/status.
- `V$TEMP_SPACE_HEADER` — temp file used/free.

#### G. Limitations

- Summary only; no free-extent detail.
- `FILE_MAXSIZE` may be `0` or unlimited-like for some files; handle carefully.
- Does not account for filesystem free space.
- Instance-local; use `GV$FILESPACE_USAGE` for RAC.

---

### 9.10 V$ASM_DISK

#### A. Overview

- **Full name:** `V$ASM_DISK`
- **Category:** I/O and storage (Automatic Storage Management).
- **Purpose:** One row per ASM disk: disk group, disk name, path, status, size, free space, I/O counters, and errors.
- **Type:** Dynamic performance view.
- **Scope:** ASM disk (cluster-wide in RAC, depending on query context).
- **Currency:** Current.

**Important:** `V$ASM_DISK` performs disk discovery on every query and is resource-intensive. For routine monitoring, use `V$ASM_DISK_STAT`.

#### B. What Information It Exposes

For each ASM disk, the view reports:

- disk group number and disk number;
- disk name/path/failure group;
- mount status, header status, mode status, and state;
- OS size, total size, free space (MB);
- read/write request counts, errors, timeouts, bytes read/written;
- sector sizes and voting-file flag.

It is used for ASM capacity, disk health, and I/O analysis.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `GROUP_NUMBER` | `NUMBER` | — | Disk group number | `0` if ungrouped |
| `DISK_NUMBER` | `NUMBER` | — | Disk number within group | Disk identity |
| `NAME` | `VARCHAR2(30)` | — | Disk name | ASM disk name |
| `PATH` | `VARCHAR2(256)` | — | OS path | Device path |
| `FAILGROUP` | `VARCHAR2(30)` | — | Failure group | Redundancy placement |
| `MOUNT_STATUS` | `VARCHAR2(7)` | — | `MISSING`, `CLOSED`, `OPENED`, `CACHED`, `IGNORED`, `CLOSING` | Availability |
| `HEADER_STATUS` | `VARCHAR2(12)` | — | `UNKNOWN`, `CANDIDATE`, `INCOMPATIBLE`, `PROVISIONED`, `MEMBER`, `FORMER`, `CONFLICT`, `FOREIGN` | Disk membership |
| `MODE_STATUS` | `VARCHAR2(7)` | — | `ONLINE`, `OFFLINE`, `SYNCING` | I/O mode |
| `STATE` | `VARCHAR2(8)` | — | `UNKNOWN`, `NORMAL`, `ADDING`, `DROPPING`, `HUNG`, `FORCING` | Disk state |
| `OS_MB` | `NUMBER` | MB | OS-reported size | Capacity |
| `TOTAL_MB` | `NUMBER` | MB | Total disk capacity | Capacity |
| `FREE_MB` | `NUMBER` | MB | Unused capacity | Headroom |
| `READS` | `NUMBER` | requests | Read I/O requests | IOPS |
| `WRITES` | `NUMBER` | requests | Write I/O requests | IOPS |
| `READ_ERRS` | `NUMBER` | errors | Failed reads | Health |
| `WRITE_ERRS` | `NUMBER` | errors | Failed writes | Health |
| `READ_TIMEOUT` | `NUMBER` | timeouts | Read timeouts | Health |
| `WRITE_TIMEOUT` | `NUMBER` | timeouts | Write timeouts | Health |
| `BYTES_READ` | `NUMBER` | bytes | Bytes read | Throughput |
| `BYTES_WRITTEN` | `NUMBER` | bytes | Bytes written | Throughput |
| `SECTOR_SIZE` | `NUMBER` | bytes | Physical sector size | I/O alignment |
| `LOGICAL_SECTOR_SIZE` | `NUMBER` | bytes | Logical sector size | I/O unit |
| `VOTING_FILE` | `VARCHAR2(1)` | — | `Y`/`N` | Cluster voting file |
| `CON_ID` | `NUMBER` | — | Container ID | Always `0` for this view |

#### D. Example SQL Queries

ASM disk inventory:

```sql
SELECT group_number,
       disk_number,
       name,
       path,
       failgroup,
       mount_status,
       header_status,
       mode_status,
       state,
       total_mb,
       free_mb,
       reads,
       writes,
       read_errs,
       write_errs
FROM   v$asm_disk
ORDER  BY group_number, disk_number;
```

Disk errors:

```sql
SELECT group_number, disk_number, name, path,
       read_errs, write_errs, read_timeout, write_timeout
FROM   v$asm_disk
WHERE  read_errs > 0 OR write_errs > 0
OR     read_timeout > 0 OR write_timeout > 0;
```

Use the lightweight stat view for monitoring:

```sql
SELECT group_number, disk_number, name, total_mb, free_mb,
       reads, writes, bytes_read, bytes_written
FROM   v$asm_disk_stat
ORDER  BY group_number, disk_number;
```

#### E. Interpretation and Analysis

- `MOUNT_STATUS` other than `OPENED`/`CACHED` can indicate a disk that is not usable; `MISSING` is serious.
- `HEADER_STATUS` other than `MEMBER` (for a disk in a group) can indicate a provisioning/foreign/former disk.
- `MODE_STATUS = 'OFFLINE'`/`STATE` abnormal values require ASM investigation (`V$ASM_OPERATION`, alert logs).
- `FREE_MB` low relative to `TOTAL_MB` means the disk group is filling; compare with `V$ASM_DISKGROUP.USABLE_FILE_MB`.
- `READ_ERRS`/`WRITE_ERRS`/timeouts > 0 are health signals; correlate with storage logs.
- `V$ASM_DISK` discovery can be expensive; use `V$ASM_DISK_STAT` for frequent polling.

#### F. Related Views

- `V$ASM_DISK_STAT` — lightweight disk stats.
- `V$ASM_DISKGROUP` / `V$ASM_DISKGROUP_STAT` — disk group capacity/state.
- `V$ASM_DISK_IOSTAT` — ASM disk I/O statistics.
- `V$ASM_OPERATION` — long-running ASM operations.
- `V$ASM_FILE` / `V$ASM_ALIAS` — ASM file/alias information.
- `V$ASM_CLIENT` — databases using the disk group.

#### G. Limitations

- `V$ASM_DISK` performs discovery; avoid frequent queries.
- Visibility/rows depend on whether you are connected to an ASM instance or a database instance.
- ASM views require ASM privileges (`SYSASM`/`SYSDBA` or grants).
- `CON_ID` is always `0`.
- Not meaningful in a non-ASM environment.

---

### 9.11 V$ASM_DISKGROUP

#### A. Overview

- **Full name:** `V$ASM_DISKGROUP`
- **Category:** I/O and storage (ASM).
- **Purpose:** One row per ASM disk group: name, state, redundancy, capacity, free/usable space, offline disks, and compatibility.
- **Type:** Dynamic performance view.
- **Scope:** ASM disk group.
- **Currency:** Current.

**Important:** Like `V$ASM_DISK`, this view performs discovery; use `V$ASM_DISKGROUP_STAT` for routine monitoring.

#### B. What Information It Exposes

For each disk group, the view reports:

- group number and name;
- state relative to the instance (`MOUNTED`, `DISMOUNTED`, `BROKEN`, etc.);
- redundancy type (`EXTERN`, `NORMAL`, `HIGH`, `FLEX`, `EXTEND`);
- total/free/usable file MB, required mirror free MB;
- offline disk count;
- sector/block/allocation unit sizes;
- software/database compatibility;
- voting-file flag.

It is the primary ASM capacity/redundancy view.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `GROUP_NUMBER` | `NUMBER` | — | Cluster-wide group number | Primary key |
| `NAME` | `VARCHAR2(30)` | — | Disk group name | Identity |
| `STATE` | `VARCHAR2(11)` | — | `BROKEN`, `CONNECTED`, `DISMOUNTED`, `MOUNTED`, `QUIESCING`, `RESTRICTED`, `UNKNOWN` | Availability |
| `TYPE` | `VARCHAR2(6)` | — | `EXTEND`, `EXTERN`, `FLEX`, `HIGH`, `NORMAL` | Redundancy |
| `TOTAL_MB` | `NUMBER` | MB | Total capacity | Capacity |
| `FREE_MB` | `NUMBER` | MB | Unused capacity | Headroom |
| `USABLE_FILE_MB` | `NUMBER` | MB | Free space safely usable | Safe headroom |
| `REQUIRED_MIRROR_FREE_MB` | `NUMBER` | MB | Space needed to restore redundancy | Safety reserve |
| `OFFLINE_DISKS` | `NUMBER` | count | Offline disks | Health |
| `SECTOR_SIZE` | `NUMBER` | bytes | Physical sector size | I/O alignment |
| `LOGICAL_SECTOR_SIZE` | `NUMBER` | bytes | Logical sector size | I/O unit |
| `BLOCK_SIZE` | `NUMBER` | bytes | ASM metadata block size | ASM config |
| `ALLOCATION_UNIT_SIZE` | `NUMBER` | bytes | Allocation unit size | ASM config |
| `COMPATIBILITY` | `VARCHAR2(60)` | — | Minimum ASM software version | Compatibility |
| `DATABASE_COMPATIBILITY` | `VARCHAR2(60)` | — | Minimum database version | Compatibility |
| `VOTING_FILES` | `VARCHAR2(1)` | — | `Y`/`N` | Cluster voting |
| `CON_ID` | `NUMBER` | — | Container ID | Always `0` for this view |

#### D. Example SQL Queries

Disk group capacity:

```sql
SELECT name,
       state,
       type,
       total_mb,
       free_mb,
       usable_file_mb,
       required_mirror_free_mb,
       offline_disks,
       compatibility,
       database_compatibility
FROM   v$asm_diskgroup
ORDER  BY name;
```

Disk groups with low usable space:

```sql
SELECT name,
       ROUND(100 * free_mb / NULLIF(total_mb, 0), 2) AS free_pct,
       usable_file_mb,
       required_mirror_free_mb
FROM   v$asm_diskgroup
WHERE  state = 'MOUNTED'
ORDER  BY free_pct;
```

Use the stat view for monitoring:

```sql
SELECT name, state, type, total_mb, free_mb,
       usable_file_mb, offline_disks
FROM   v$asm_diskgroup_stat
ORDER  BY name;
```

#### E. Interpretation and Analysis

- `USABLE_FILE_MB` is more meaningful than raw `FREE_MB` because it accounts for redundancy restoration; use it for capacity planning.
- `REQUIRED_MIRROR_FREE_MB` is the reserve needed to restore redundancy after a disk failure; ignoring it can make a disk group unable to rebalance.
- `OFFLINE_DISKS > 0` indicates degraded redundancy; investigate immediately.
- `STATE = 'MOUNTED'` is required for use; `DISMOUNTED`/`BROKEN` mean the group is unavailable.
- `COMPATIBILITY`/`DATABASE_COMPATIBILITY` must be compatible with the software/database versions in use.
- `V$ASM_DISKGROUP` discovery can be expensive; use `V$ASM_DISKGROUP_STAT` for frequent polling.

#### F. Related Views

- `V$ASM_DISKGROUP_STAT` — lightweight stats.
- `V$ASM_DISK` / `V$ASM_DISK_STAT` — member disks.
- `V$ASM_DISK_IOSTAT` — disk I/O.
- `V$ASM_OPERATION` — rebalance/other operations.
- `V$ASM_CLIENT` — database clients.
- `V$ASM_FILE` — ASM files.

#### G. Limitations

- Discovery overhead; avoid frequent queries.
- Availability depends on ASM configuration/connection context.
- Requires ASM privileges.
- `CON_ID` is always `0`.
- Not meaningful in a non-ASM environment.

---

## 10. Tablespace and Segment Views

This section covers the static dictionary views that answer: *How much space do tablespaces, files, segments, tables, indexes, and LOBs use, and are their optimizer statistics current?*

### 10.1 DBA_TABLESPACES

#### A. Overview

- **Full name:** `DBA_TABLESPACES`
- **Category:** Tablespace and segment metadata.
- **Purpose:** One row per tablespace: block size, extent/allocation management, contents, status, logging, compression, encryption, and retention attributes.
- **Type:** Static data dictionary view.
- **Scope:** Database (or container, depending on query context).
- **Currency:** Current; changes with DDL.

#### B. What Information It Exposes

`DBA_TABLESPACES` describes the *definition* of each tablespace, not its current free space:

- block size and default extent sizes;
- contents (`PERMANENT`, `TEMPORARY`, `UNDO`);
- status (`ONLINE`, `OFFLINE`, `READ ONLY`);
- extent management (`LOCAL`/`DICTIONARY`) and allocation type (`SYSTEM`, `UNIFORM`, `USER`);
- segment space management (`AUTO`/`MANUAL`);
- bigfile flag, encryption, logging, force logging;
- default compression and undo retention attributes.

It is the starting point for tablespace capacity and configuration analysis; pair it with `DBA_DATA_FILES`, `DBA_FREE_SPACE`, and `DBA_TABLESPACE_USAGE_METRICS`.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `TABLESPACE_NAME` | `VARCHAR2(30)` | — | Tablespace name | Primary key |
| `BLOCK_SIZE` | `NUMBER` | bytes | Tablespace block size | I/O/space unit |
| `INITIAL_EXTENT` | `NUMBER` | bytes | Default initial extent | Allocation |
| `NEXT_EXTENT` | `NUMBER` | bytes | Default next extent | Allocation |
| `MIN_EXTLEN` | `NUMBER` | bytes | Minimum extent length | Allocation |
| `MIN_EXTENTS` | `NUMBER` | count | Default minimum extents | Allocation |
| `MAX_EXTENTS` | `NUMBER` | count | Default maximum extents | Allocation |
| `MAX_SIZE` | `NUMBER` | Oracle blocks | Default maximum segment size | Capacity |
| `STATUS` | `VARCHAR2(9)` | — | `ONLINE`, `OFFLINE`, `READ ONLY` | Availability |
| `CONTENTS` | `VARCHAR2(9)` | — | `UNDO`, `PERMANENT`, `TEMPORARY`, etc. | Tablespace type |
| `LOGGING` | `VARCHAR2(9)` | — | `LOGGING`/`NOLOGGING` | Redo generation default |
| `FORCE_LOGGING` | `VARCHAR2(3)` | — | `YES`/`NO` | Force logging |
| `EXTENT_MANAGEMENT` | `VARCHAR2(10)` | — | `DICTIONARY`/`LOCAL` | Extent management |
| `ALLOCATION_TYPE` | `VARCHAR2(9)` | — | `SYSTEM`, `UNIFORM`, `USER` | Local extent allocation |
| `SEGMENT_SPACE_MANAGEMENT` | `VARCHAR2(6)` | — | `MANUAL`/`AUTO` | Free-space management |
| `BIGFILE` | `VARCHAR2(3)` | — | `YES`/`NO` | Bigfile tablespace |
| `ENCRYPTED` | `VARCHAR2(3)` | — | `YES`/`NO` | Encryption |
| `RETENTION` | `VARCHAR2(11)` | — | `GUARANTEE`, `NOGUARANTEE`, `NOT APPLY` | Undo retention |
| `DEF_TAB_COMPRESSION` | `VARCHAR2(8)` | — | `ENABLED`/`DISABLED` | Default compression |
| `COMPRESS_FOR` | `VARCHAR2(30)` | — | Compression type | Default compression |
| `LOST_WRITE_PROTECT` | `VARCHAR2(7)` | — | `ENABLED`, `OFF`, `SUSPEND` | Lost-write protection |
| `SHARED` | `VARCHAR2(12)` | — | Shared tablespace mode | Multitenant/shared |
| `PLUGGED_IN` | `VARCHAR2(3)` | — | `YES`/`NO` | Plugged-in tablespace |

#### D. Example SQL Queries

Tablespace definitions:

```sql
SELECT tablespace_name,
       block_size,
       contents,
       status,
       extent_management,
       allocation_type,
       segment_space_management,
       bigfile,
       encrypted,
       logging,
       force_logging,
       retention
FROM   dba_tablespaces
ORDER  BY tablespace_name;
```

Permanent tablespaces only:

```sql
SELECT tablespace_name, block_size, status, logging, bigfile
FROM   dba_tablespaces
WHERE  contents = 'PERMANENT'
ORDER  BY tablespace_name;
```

Tablespaces with non-default compression:

```sql
SELECT tablespace_name, def_tab_compression, compress_for
FROM   dba_tablespaces
WHERE  def_tab_compression = 'ENABLED'
ORDER  BY tablespace_name;
```

#### E. Interpretation and Analysis

- `CONTENTS` determines how to monitor the tablespace: permanent (data files/free space), temporary (temp files/temp segments), undo (undo segments/retention).
- `STATUS = 'OFFLINE'` or `'READ ONLY'` changes what applications can do; an unexpectedly offline tablespace is an availability problem.
- `SEGMENT_SPACE_MANAGEMENT = 'AUTO'` uses bitmap free-space management; `MANUAL` uses free lists and can suffer more contention.
- `BIGFILE = 'YES'` supports a single large file; capacity planning differs from smallfile tablespaces.
- `FORCE_LOGGING = 'YES'` ensures redo for `NOLOGGING` operations, affecting redo volume and Data Guard.
- `RETENTION` matters for undo tablespaces: `GUARANTEE` can cause undo space pressure if `UNDO_RETENTION`/tablespace size is insufficient.

#### F. Related Views

- `DBA_DATA_FILES` — permanent data files.
- `DBA_TEMP_FILES` — temp files.
- `DBA_FREE_SPACE` — free extents in permanent tablespaces.
- `DBA_TABLESPACE_USAGE_METRICS` — used/total space.
- `DBA_SEGMENTS` — segments in the tablespace.
- `V$TABLESPACE` — dynamic tablespace identity.
- `CDB_TABLESPACES` — whole-CDB metadata.

#### G. Limitations

- Definition only; no current free space or usage.
- `MAX_SIZE` is in blocks, not bytes; convert with `BLOCK_SIZE`.
- Status/attributes can vary by release and multitenant context.
- Does not show data file autoextend settings; use `DBA_DATA_FILES`/`DBA_TEMP_FILES`.
- Querying from a PDB vs root changes visible rows.

---

### 10.2 DBA_DATA_FILES

#### A. Overview

- **Full name:** `DBA_DATA_FILES`
- **Category:** Tablespace and segment metadata (files).
- **Purpose:** One row per data file: name, file ID, tablespace, size, blocks, status, autoextend settings, and online status.
- **Type:** Static data dictionary view.
- **Scope:** Database/container.
- **Currency:** Current; changes with DDL.

#### B. What Information It Exposes

`DBA_DATA_FILES` is the primary data-file capacity view:

- file name, file ID, tablespace;
- current size (`BYTES`, `BLOCKS`);
- autoextend flag, maximum size, increment;
- user-usable bytes/blocks;
- status and online status;
- lost-write protection.

It is used with `DBA_FREE_SPACE` to compute used/free space and with `DBA_TABLESPACES` to get block size/contents.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `FILE_NAME` | `VARCHAR2(513)` | — | File path/name | Identity |
| `FILE_ID` | `NUMBER` | — | Absolute file number | Join key |
| `TABLESPACE_NAME` | `VARCHAR2(30)` | — | Owning tablespace | Join key |
| `BYTES` | `NUMBER` | bytes | File size | Current capacity |
| `BLOCKS` | `NUMBER` | blocks | File size in blocks | Current capacity |
| `STATUS` | `VARCHAR2(9)` | — | `AVAILABLE`/`INVALID` | File usability |
| `RELATIVE_FNO` | `NUMBER` | — | Relative file number | Tablespace-relative ID |
| `AUTOEXTENSIBLE` | `VARCHAR2(3)` | — | `YES`/`NO` | Autoextend enabled |
| `MAXBYTES` | `NUMBER` | bytes | Maximum file size | Autoextend ceiling |
| `MAXBLOCKS` | `NUMBER` | blocks | Maximum file size in blocks | Autoextend ceiling |
| `INCREMENT_BY` | `NUMBER` | Oracle blocks | Autoextend increment | Growth step |
| `USER_BYTES` | `NUMBER` | bytes | Bytes usable for user data | Effective capacity |
| `USER_BLOCKS` | `NUMBER` | blocks | Blocks usable for user data | Effective capacity |
| `ONLINE_STATUS` | `VARCHAR2(7)` | — | `ONLINE`, `OFFLINE`, `RECOVER`, `SYSOFF`, `SYSTEM` | Availability |
| `LOST_WRITE_PROTECT` | `VARCHAR2(7)` | — | `ENABLED`, `OFF`, `SUSPEND` | Protection |

#### D. Example SQL Queries

Data file inventory with autoextend:

```sql
SELECT tablespace_name,
       file_id,
       file_name,
       ROUND(bytes / 1024 / 1024, 1) AS size_mb,
       autoextensible,
       ROUND(maxbytes / 1024 / 1024, 1) AS max_mb,
       increment_by,
       status,
       online_status
FROM   dba_data_files
ORDER  BY tablespace_name, file_id;
```

Files near their autoextend maximum:

```sql
SELECT tablespace_name,
       file_name,
       ROUND(bytes / 1024 / 1024, 1) AS size_mb,
       ROUND(maxbytes / 1024 / 1024, 1) AS max_mb,
       ROUND(100 * bytes / NULLIF(maxbytes, 0), 2) AS pct_of_max
FROM   dba_data_files
WHERE  autoextensible = 'YES'
AND    maxbytes > 0
ORDER  BY pct_of_max DESC;
```

#### E. Interpretation and Analysis

- `BYTES` near `MAXBYTES` with `AUTOEXTENSIBLE = 'YES'` means the file is close to its ceiling; growth may fail even if the filesystem has space.
- `USER_BYTES` is slightly smaller than `BYTES` because of file metadata; use it for usable capacity.
- `STATUS = 'INVALID'` indicates the file number is unused (for example, a dropped tablespace file) and should not be counted.
- `ONLINE_STATUS` values other than `ONLINE` indicate availability issues; `RECOVER` means media recovery may be required.
- `INCREMENT_BY` is in Oracle blocks; convert with the tablespace block size.
- Do not sum `BYTES` and `MAXBYTES` across files without accounting for autoextend and free space; use a capacity query.

#### F. Related Views

- `DBA_TABLESPACES` — block size/contents.
- `DBA_FREE_SPACE` — free extents.
- `DBA_TABLESPACE_USAGE_METRICS` — used/total space.
- `V$DATAFILE` — control-file view.
- `V$FILESTAT` / `V$IOSTAT_FILE` — I/O.
- `DBA_TEMP_FILES` — temp files.

#### G. Limitations

- Dictionary view; may not reflect a very recent file operation until the dictionary is updated.
- `MAXBYTES` can be 0 or an effectively unlimited value for some files/platforms; handle carefully.
- Does not show free space within the file; use `DBA_FREE_SPACE`.
- Encrypted tablespaces may require a wallet/keystore for some queries (documented behavior).
- Query context (root vs PDB) changes visible files.

---

### 10.3 DBA_TEMP_FILES

#### A. Overview

- **Full name:** `DBA_TEMP_FILES`
- **Category:** Tablespace and segment metadata (temp files).
- **Purpose:** One row per temp file: name, file ID, tablespace, size, autoextend settings, and status.
- **Type:** Static data dictionary view.
- **Scope:** Database/container.
- **Currency:** Current.

#### B. What Information It Exposes

`DBA_TEMP_FILES` is the temp-file capacity/configuration view. It reports file size, autoextend/max size, user-usable bytes/blocks, status, and relative file number. It complements `V$TEMPFILE`, `V$TEMP_SPACE_HEADER`, and `DBA_TEMP_FREE_SPACE`.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `FILE_NAME` | `VARCHAR2(513)` | — | Temp file path/name | Identity |
| `FILE_ID` | `NUMBER` | — | Absolute file number | Join key |
| `TABLESPACE_NAME` | `VARCHAR2(30)` | — | Owning temp tablespace | Join key |
| `BYTES` | `NUMBER` | bytes | File size | Capacity |
| `BLOCKS` | `NUMBER` | blocks | File size in blocks | Capacity |
| `STATUS` | `VARCHAR2(9)` | — | File status | Availability |
| `RELATIVE_FNO` | `NUMBER` | — | Relative file number | Tablespace-relative ID |
| `AUTOEXTENSIBLE` | `VARCHAR2(3)` | — | `YES`/`NO` | Autoextend |
| `MAXBYTES` | `NUMBER` | bytes | Maximum size | Ceiling |
| `MAXBLOCKS` | `NUMBER` | blocks | Maximum size in blocks | Ceiling |
| `INCREMENT_BY` | `NUMBER` | Oracle blocks | Autoextend increment | Growth step |
| `USER_BYTES` | `NUMBER` | bytes | Usable bytes | Effective capacity |
| `USER_BLOCKS` | `NUMBER` | blocks | Usable blocks | Effective capacity |

#### D. Example SQL Queries

Temp file inventory:

```sql
SELECT tablespace_name,
       file_id,
       file_name,
       ROUND(bytes / 1024 / 1024, 1) AS size_mb,
       autoextensible,
       ROUND(maxbytes / 1024 / 1024, 1) AS max_mb,
       increment_by,
       status
FROM   dba_temp_files
ORDER  BY tablespace_name, file_id;
```

Temp files near their maximum:

```sql
SELECT tablespace_name,
       file_name,
       ROUND(bytes / 1024 / 1024, 1) AS size_mb,
       ROUND(maxbytes / 1024 / 1024, 1) AS max_mb,
       ROUND(100 * bytes / NULLIF(maxbytes, 0), 2) AS pct_of_max
FROM   dba_temp_files
WHERE  autoextensible = 'YES'
AND    maxbytes > 0
ORDER  BY pct_of_max DESC;
```

#### E. Interpretation and Analysis

- Temp files grow on demand; a file at `MAXBYTES` can cause temp allocation failures.
- Autoextend can hide capacity problems until the filesystem fills; monitor OS space.
- Temp file status issues affect all sessions needing temp space.
- Temp space is reused; a file that grew large does not necessarily need shrinking, but a persistently oversized temp tablespace may be resized.

#### F. Related Views

- `V$TEMPFILE` — dynamic file identity/status.
- `V$TEMP_SPACE_HEADER` — per-file used/free.
- `DBA_TEMP_FREE_SPACE` — tablespace-level free space.
- `V$TEMPSEG_USAGE` — session usage.
- `DBA_TABLESPACES` — tablespace definition.
- `V$IOSTAT_FILE` — temp file I/O.

#### G. Limitations

- Definition/capacity only; no current used/free.
- Autoextend behavior depends on OS/filesystem limits.
- Temp files are not permanently backed up like data files.
- Query context (root vs PDB) changes visible files.

---

### 10.4 DBA_FREE_SPACE

#### A. Overview

- **Full name:** `DBA_FREE_SPACE`
- **Category:** Tablespace and segment metadata (free space).
- **Purpose:** Free extents in permanent tablespaces, by tablespace and file.
- **Type:** Static data dictionary view.
- **Scope:** Database/container.
- **Currency:** Current.

#### B. What Information It Exposes

`DBA_FREE_SPACE` reports each free extent:

- tablespace name;
- file ID and block ID;
- size in bytes and blocks;
- relative file number.

It is used to compute free space per tablespace/file and to assess fragmentation. It does **not** include temp tablespaces; use `DBA_TEMP_FREE_SPACE`/`V$TEMP_SPACE_HEADER` for temp.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `TABLESPACE_NAME` | `VARCHAR2(30)` | — | Tablespace name | Join key |
| `FILE_ID` | `NUMBER` | — | File number | Join to `DBA_DATA_FILES.FILE_ID` |
| `BLOCK_ID` | `NUMBER` | blocks | Starting block of the extent | Location |
| `BYTES` | `NUMBER` | bytes | Extent size | Free space |
| `BLOCKS` | `NUMBER` | blocks | Extent size in blocks | Free space |
| `RELATIVE_FNO` | `NUMBER` | — | Relative file number | Location |

#### D. Example SQL Queries

Free space by tablespace:

```sql
SELECT tablespace_name,
       ROUND(SUM(bytes) / 1024 / 1024, 1) AS free_mb,
       COUNT(*) AS free_extents,
       ROUND(MAX(bytes) / 1024 / 1024, 1) AS largest_free_mb
FROM   dba_free_space
GROUP  BY tablespace_name
ORDER  BY free_mb;
```

Free space by file:

```sql
SELECT tablespace_name, file_id,
       ROUND(SUM(bytes) / 1024 / 1024, 1) AS free_mb,
       COUNT(*) AS free_extents,
       ROUND(MAX(bytes) / 1024 / 1024, 1) AS largest_free_mb
FROM   dba_free_space
GROUP  BY tablespace_name, file_id
ORDER  BY tablespace_name, file_id;
```

Tablespace used/free summary:

```sql
SELECT d.tablespace_name,
       ROUND(SUM(d.bytes) / 1024 / 1024, 1) AS size_mb,
       ROUND(NVL(SUM(f.free_bytes), 0) / 1024 / 1024, 1) AS free_mb,
       ROUND(100 * (SUM(d.bytes) - NVL(SUM(f.free_bytes), 0)) / SUM(d.bytes), 2) AS used_pct
FROM   dba_data_files d
LEFT   JOIN (SELECT tablespace_name, SUM(bytes) AS free_bytes
             FROM   dba_free_space
             GROUP  BY tablespace_name) f
       ON f.tablespace_name = d.tablespace_name
GROUP  BY d.tablespace_name
ORDER  BY used_pct DESC;
```

#### E. Interpretation and Analysis

- Free space can be fragmented: many small extents may prevent a large segment from extending even if total free space is sufficient. Check `MAX(bytes)` and extent count.
- A file with no free space produces no row; absence of a row does not mean "no data file".
- Offline files in locally managed tablespaces may not show free extents; account for this in reports.
- Free space is not the same as reclaimable space; deleted segments may leave free extents that are reusable.
- For a more direct used/total view, use `DBA_TABLESPACE_USAGE_METRICS`.

#### F. Related Views

- `DBA_DATA_FILES` — file sizes.
- `DBA_TABLESPACES` — tablespace definitions.
- `DBA_TABLESPACE_USAGE_METRICS` — used/total space.
- `DBA_SEGMENTS` — segment allocations.
- `DBA_EXTENTS` — extent-level allocation.
- `DBA_TEMP_FREE_SPACE` — temp free space.

#### G. Limitations

- Permanent tablespaces only; no temp.
- Offline/read-only states can affect visibility.
- Free extents can be fragmented.
- It is a point-in-time dictionary view; frequent queries on a busy database can be expensive.
- Query context (root vs PDB) changes visible rows.

---

### 10.5 DBA_SEGMENTS

#### A. Overview

- **Full name:** `DBA_SEGMENTS`
- **Category:** Tablespace and segment metadata.
- **Purpose:** One row per segment (table, index, LOB, partition, etc.) with owner, type, tablespace, size, blocks, extents, and storage attributes.
- **Type:** Static data dictionary view.
- **Scope:** Database/container.
- **Currency:** Current; updates as segments grow/shrink.

#### B. What Information It Exposes

`DBA_SEGMENTS` is the primary segment-size view:

- owner, segment name, partition/subpartition name;
- segment type (`TABLE`, `INDEX`, `LOBSEGMENT`, `TABLE PARTITION`, etc.);
- tablespace;
- bytes/blocks/extents;
- initial/next extent sizes, min/max extents, percent increase;
- header file/block, relative file number;
- buffer pool and In-Memory attributes.

It is used for top-segment reports, capacity planning, and identifying large/unusual allocations.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `OWNER` | `VARCHAR2(128)` | — | Segment owner | Attribution |
| `SEGMENT_NAME` | `VARCHAR2(128)` | — | Segment name | Identity |
| `PARTITION_NAME` | `VARCHAR2(128)` | — | Partition name | `NULL` for nonpartitioned |
| `SEGMENT_TYPE` | `VARCHAR2(18)` | — | Segment type | Table, index, LOB, partition, etc. |
| `SEGMENT_SUBTYPE` | `VARCHAR2(10)` | — | LOB subtype | `SECUREFILE`, `ASSM`, `MSSM`, or `NULL` |
| `TABLESPACE_NAME` | `VARCHAR2(30)` | — | Tablespace | Capacity attribution |
| `BYTES` | `NUMBER` | bytes | Segment size | Capacity |
| `BLOCKS` | `NUMBER` | Oracle blocks | Segment size in blocks | Capacity |
| `EXTENTS` | `NUMBER` | count | Extents allocated | Fragmentation |
| `INITIAL_EXTENT` | `NUMBER` | bytes | Initial extent | Allocation |
| `NEXT_EXTENT` | `NUMBER` | bytes | Next extent | Allocation |
| `MIN_EXTENTS` | `NUMBER` | count | Minimum extents | Allocation |
| `MAX_EXTENTS` | `NUMBER` | count | Maximum extents | Allocation |
| `MAX_SIZE` | `NUMBER` | Oracle blocks | Maximum blocks | Allocation |
| `PCT_INCREASE` | `NUMBER` | percent | Extent growth percentage | Allocation |
| `HEADER_FILE` | `NUMBER` | — | File containing the segment header | Location |
| `HEADER_BLOCK` | `NUMBER` | — | Block containing the segment header | Location |
| `RELATIVE_FNO` | `NUMBER` | — | Relative file number | Location |
| `BUFFER_POOL` | `VARCHAR2(7)` | — | `DEFAULT`, `KEEP`, `RECYCLE` | Buffer pool |
| `INMEMORY` | `VARCHAR2(8)` | — | `ENABLED`/`DISABLED` | In-Memory Column Store |
| `INMEMORY_PRIORITY` | `VARCHAR2(8)` | — | In-Memory priority | In-Memory |
| `INMEMORY_COMPRESSION` | `VARCHAR2(17)` | — | In-Memory compression | In-Memory |

#### D. Example SQL Queries

Top segments by size:

```sql
SELECT owner,
       segment_name,
       segment_type,
       tablespace_name,
       ROUND(bytes / 1024 / 1024, 1) AS size_mb,
       blocks,
       extents
FROM   dba_segments
ORDER  BY bytes DESC
FETCH FIRST 25 ROWS ONLY;
```

Space by tablespace and segment type:

```sql
SELECT tablespace_name,
       segment_type,
       COUNT(*) AS segments,
       ROUND(SUM(bytes) / 1024 / 1024, 1) AS total_mb
FROM   dba_segments
GROUP  BY tablespace_name, segment_type
ORDER  BY total_mb DESC;
```

Segments with many extents:

```sql
SELECT owner, segment_name, segment_type, tablespace_name,
       bytes, blocks, extents
FROM   dba_segments
WHERE  extents > 100
ORDER  BY extents DESC
FETCH FIRST 20 ROWS ONLY;
```

#### E. Interpretation and Analysis

- `BYTES` is allocated space, not necessarily used space; a table can have allocated empty blocks. Use `DBA_TABLES.NUM_ROWS`/`BLOCKS` and `DBA_TABLESPACE_USAGE_METRICS` for usage context.
- A segment with many extents may indicate fragmentation or a small extent size; it is not automatically a performance problem, but it can complicate space management.
- `SEGMENT_TYPE` distinguishes table/index/LOB/partition segments; summing all types gives total allocated space.
- Partitioned tables have per-partition rows; summing across partitions gives the table total.
- `BUFFER_POOL`/`INMEMORY` attributes affect caching; a large segment in `KEEP` or In-Memory can consume significant memory.

#### F. Related Views

- `DBA_EXTENTS` — extent-level detail.
- `DBA_TABLES` / `DBA_INDEXES` / `DBA_LOBS` — object metadata.
- `DBA_TABLESPACES` / `DBA_DATA_FILES` — tablespace/file context.
- `DBA_FREE_SPACE` — free space.
- `DBA_HIST_SEG_STAT` — historical segment statistics (exempt from Diagnostics Pack per licensing guide; see Section 14).
- `V$SEGMENT_STATISTICS` — segment-level I/O/contention.

#### G. Limitations

- Allocated bytes, not used bytes.
- Updates asynchronously with DDL/space changes.
- `SEGMENT_TYPE`/`SUBTYPE` values vary by release.
- Does not show segments in temp tablespaces (temp segments are transient).
- Query context (root vs PDB) changes visible rows.

---

### 10.6 DBA_EXTENTS

#### A. Overview

- **Full name:** `DBA_EXTENTS`
- **Category:** Tablespace and segment metadata (extents).
- **Purpose:** One row per extent allocated to a segment, with file/block location and size.
- **Type:** Static data dictionary view.
- **Scope:** Database/container.
- **Currency:** Current.

#### B. What Information It Exposes

`DBA_EXTENTS` shows the physical allocation of each segment:

- owner, segment name, partition;
- segment type;
- tablespace;
- extent ID;
- file ID, block ID, bytes, blocks, relative file number.

It is used for extent maps, fragmentation analysis, and locating a segment's physical extents.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `OWNER` | `VARCHAR2(128)` | — | Segment owner | Attribution |
| `SEGMENT_NAME` | `VARCHAR2(128)` | — | Segment name | Identity |
| `PARTITION_NAME` | `VARCHAR2(128)` | — | Partition name | Identity |
| `SEGMENT_TYPE` | `VARCHAR2(18)` | — | Segment type | Table/index/LOB/etc. |
| `TABLESPACE_NAME` | `VARCHAR2(30)` | — | Tablespace | Location |
| `EXTENT_ID` | `NUMBER` | — | Extent number within the segment | Ordering |
| `FILE_ID` | `NUMBER` | — | File number | Location |
| `BLOCK_ID` | `NUMBER` | — | Starting block | Location |
| `BYTES` | `NUMBER` | bytes | Extent size | Allocation |
| `BLOCKS` | `NUMBER` | blocks | Extent size in blocks | Allocation |
| `RELATIVE_FNO` | `NUMBER` | — | Relative file number | Location |

#### D. Example SQL Queries

Extent map for a segment:

```sql
SELECT extent_id, file_id, block_id, bytes, blocks, relative_fno
FROM   dba_extents
WHERE  owner = :owner
AND    segment_name = :segment_name
ORDER  BY extent_id;
```

Segments with the most extents:

```sql
SELECT owner, segment_name, segment_type, tablespace_name,
       COUNT(*) AS extents,
       SUM(bytes) AS total_bytes
FROM   dba_extents
GROUP  BY owner, segment_name, segment_type, tablespace_name
ORDER  BY extents DESC
FETCH FIRST 20 ROWS ONLY;
```

Extents in a file:

```sql
SELECT owner, segment_name, segment_type, extent_id, block_id, blocks
FROM   dba_extents
WHERE  file_id = :file_id
ORDER  BY block_id;
```

#### E. Interpretation and Analysis

- Many small extents for a large segment can indicate fragmentation or a small uniform extent size; it can affect space management but not necessarily query performance.
- `EXTENT_ID` ordering shows allocation order, not physical order; use `BLOCK_ID` for physical location.
- Extent size distribution helps assess whether a segment is growing in large chunks or tiny increments.
- Extents are allocated per segment/partition; summing across partitions gives the table total.

#### F. Related Views

- `DBA_SEGMENTS` — segment totals.
- `DBA_FREE_SPACE` — free extents.
- `DBA_DATA_FILES` — file sizes.
- `DBA_TABLESPACES` — tablespace context.
- `DBA_OBJECTS` — object metadata.

#### G. Limitations

- Can return many rows for large databases; filter by owner/segment.
- Does not show free space.
- Extent maps can change while queried on a busy database.
- Query context (root vs PDB) changes visible rows.

---

### 10.7 DBA_TABLES

#### A. Overview

- **Full name:** `DBA_TABLES`
- **Category:** Tablespace and segment metadata (tables).
- **Purpose:** One row per table: owner, tablespace, storage, statistics, partitioning, compression, caching, and In-Memory attributes.
- **Type:** Static data dictionary view.
- **Scope:** Database/container.
- **Currency:** Current; statistics fields update when statistics are gathered.

#### B. What Information It Exposes

`DBA_TABLES` combines table definition and optimizer statistics:

- owner/table name, tablespace, partitioning;
- `NUM_ROWS`, `BLOCKS`, `EMPTY_BLOCKS`, `AVG_ROW_LEN`, `CHAIN_CNT`, `SAMPLE_SIZE`, `LAST_ANALYZED`;
- `DEGREE`, `INSTANCES`, `CACHE`, `BUFFER_POOL`, `ROW_MOVEMENT`;
- compression, logging, read-only, segment-created, result cache;
- In-Memory attributes.

It is used for statistics validation, table inventory, and capacity context. For row counts and staleness, `DBA_TAB_STATISTICS` is more precise because it includes partitions/subpartitions.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `OWNER` | `VARCHAR2(128)` | — | Table owner | Attribution |
| `TABLE_NAME` | `VARCHAR2(128)` | — | Table name | Identity |
| `TABLESPACE_NAME` | `VARCHAR2(30)` | — | Tablespace | Location |
| `NUM_ROWS` | `NUMBER` | rows | Number of rows (statistics) | Not necessarily current |
| `BLOCKS` | `NUMBER` | blocks | Blocks below high-water mark | Size |
| `EMPTY_BLOCKS` | `NUMBER` | blocks | Empty blocks below high-water mark | Free space |
| `AVG_SPACE` | `NUMBER` | bytes | Average free space in blocks | Space |
| `CHAIN_CNT` | `NUMBER` | rows | Chained rows | Row migration risk |
| `AVG_ROW_LEN` | `NUMBER` | bytes | Average row length | Size/statistics |
| `SAMPLE_SIZE` | `NUMBER` | rows | Statistics sample size | Statistics quality |
| `LAST_ANALYZED` | `DATE` | date/time | Last statistics gathering | Staleness |
| `PARTITIONED` | `VARCHAR2(3)` | — | `YES`/`NO` | Partitioning |
| `TEMPORARY` | `VARCHAR2(1)` | — | `Y`/`N` | Temporary table |
| `SECONDARY` | `VARCHAR2(1)` | — | `Y`/`N` | Secondary object |
| `NESTED` | `VARCHAR2(3)` | — | `YES`/`NO` | Nested table |
| `BUFFER_POOL` | `VARCHAR2(7)` | — | `DEFAULT`, `KEEP`, `RECYCLE` | Caching |
| `ROW_MOVEMENT` | `VARCHAR2(8)` | — | `ENABLED`/`DISABLED` | Row movement |
| `GLOBAL_STATS` | `VARCHAR2(3)` | — | `YES`/`NO` | Global statistics |
| `USER_STATS` | `VARCHAR2(3)` | — | `YES`/`NO` | User-set statistics |
| `DEGREE` | `VARCHAR2(10)` | — | Degree of parallelism | Parallel DML/query |
| `INSTANCES` | `VARCHAR2(10)` | — | `INSTANCES` setting | RAC parallelism |
| `CACHE` | `VARCHAR2(8)` | — | `Y`/`N` | Cache hint |
| `TABLE_LOCK` | `VARCHAR2(8)` | — | Table locking | Locking mode |
| `LOGGING` | `VARCHAR2(3)` | — | `YES`/`NO` | Logging |
| `COMPRESSION` | `VARCHAR2(8)` | — | `ENABLED`/`DISABLED` | Compression |
| `COMPRESS_FOR` | `VARCHAR2(30)` | — | Compression type | Compression |
| `DROPPED` | `VARCHAR2(3)` | — | `YES`/`NO` | Dropped table in recycle bin |
| `READ_ONLY` | `VARCHAR2(3)` | — | `YES`/`NO` | Read-only table |
| `SEGMENT_CREATED` | `VARCHAR2(3)` | — | `YES`/`NO` | Deferred segment creation |
| `RESULT_CACHE` | `VARCHAR2(7)` | — | `DEFAULT`/`FORCE` | Result cache |
| `CLUSTERING` | `VARCHAR2(3)` | — | `YES`/`NO` | Attribute clustering |
| `ACTIVITY_TRACKING` | `VARCHAR2(23)` | — | Activity tracking setting | Heat map |
| `DML_LOCKING` | `VARCHAR2(13)` | — | DML locking setting | Locking |
| `INMEMORY` | `VARCHAR2(8)` | — | `ENABLED`/`DISABLED` | In-Memory |

#### D. Example SQL Queries

Table inventory with statistics:

```sql
SELECT owner,
       table_name,
       tablespace_name,
       num_rows,
       blocks,
       avg_row_len,
       last_analyzed,
       partitioned,
       compression
FROM   dba_tables
WHERE  owner = :owner
ORDER  BY table_name;
```

Large tables with stale statistics:

```sql
SELECT owner,
       table_name,
       num_rows,
       last_analyzed,
       ROUND(SYSDATE - last_analyzed, 1) AS days_since_stats
FROM   dba_tables
WHERE  num_rows > 100000
AND    (last_analyzed IS NULL OR last_analyzed < SYSDATE - 30)
ORDER  BY num_rows DESC
FETCH FIRST 50 ROWS ONLY;
```

Tables with chained rows:

```sql
SELECT owner, table_name, num_rows, chain_cnt
FROM   dba_tables
WHERE  chain_cnt > 0
ORDER  BY chain_cnt DESC
FETCH FIRST 20 ROWS ONLY;
```

#### E. Interpretation and Analysis

- `NUM_ROWS`/`BLOCKS`/`LAST_ANALYZED` are optimizer statistics, not live counts. They can be stale or absent; check `DBA_TAB_STATISTICS.STALE_STATS`.
- `CHAIN_CNT` > 0 indicates chained/migrated rows; high values can increase I/O. It is often fixed by increasing `PCTFREE` or reorganizing.
- `EMPTY_BLOCKS` indicates allocated but unused blocks; a high value can mean space was allocated but not filled.
- `DEGREE`/`INSTANCES` affect parallel execution; a high default degree can cause excessive parallelism.
- `COMPRESSION`/`INMEMORY` affect storage/CPU trade-offs; verify they are intentional.
- `DROPPED = 'YES'` tables are in the recycle bin; they still consume space until purged.

#### F. Related Views

- `DBA_TAB_STATISTICS` — partition/subpartition statistics and staleness.
- `DBA_TAB_COLUMNS` / `DBA_TAB_COL_STATISTICS` — column statistics.
- `DBA_INDEXES` — indexes on the table.
- `DBA_SEGMENTS` — allocated space.
- `DBA_LOBS` — LOB columns.
- `DBA_TAB_PARTITIONS` — partition metadata.

#### G. Limitations

- Statistics fields can be stale/absent.
- Does not show live row counts.
- Partitioned table rows may be per-table or per-partition depending on statistics type; use `DBA_TAB_STATISTICS`.
- Query context (root vs PDB) changes visible rows.
- Some columns are version-specific.

---

### 10.8 DBA_INDEXES

#### A. Overview

- **Full name:** `DBA_INDEXES`
- **Category:** Tablespace and segment metadata (indexes).
- **Purpose:** One row per index: owner, table, type, uniqueness, tablespace, storage, statistics, partitioning, visibility, and compression.
- **Type:** Static data dictionary view.
- **Scope:** Database/container.
- **Currency:** Current; statistics update when gathered.

#### B. What Information It Exposes

`DBA_INDEXES` combines index definition and statistics:

- owner/index name, table owner/name, index type, uniqueness;
- tablespace, compression, prefix length;
- `BLEVEL`, `LEAF_BLOCKS`, `DISTINCT_KEYS`, `AVG_LEAF_BLOCKS_PER_KEY`, `AVG_DATA_BLOCKS_PER_KEY`, `CLUSTERING_FACTOR`;
- `NUM_ROWS`, `SAMPLE_SIZE`, `LAST_ANALYZED`;
- `STATUS`, `VISIBILITY`, `DEGREE`, `PARTITIONED`, `TEMPORARY`, `GENERATED`, `SECONDARY`;
- `BUFFER_POOL`, `GLOBAL_STATS`, `USER_STATS`, `DURATION`;
- `SEGMENT_CREATED`, `ORPHANED_ENTRIES`.

It is used for index inventory, statistics validation, and identifying unusable/invisible indexes.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `OWNER` | `VARCHAR2(128)` | — | Index owner | Attribution |
| `INDEX_NAME` | `VARCHAR2(128)` | — | Index name | Identity |
| `INDEX_TYPE` | `VARCHAR2(27)` | — | Index type | `NORMAL`, `BITMAP`, `FUNCTION-BASED NORMAL`, etc. |
| `TABLE_OWNER` | `VARCHAR2(128)` | — | Table owner | Attribution |
| `TABLE_NAME` | `VARCHAR2(128)` | — | Table name | Join key |
| `TABLE_TYPE` | `VARCHAR2(11)` | — | Table type | `TABLE`, `CLUSTER`, etc. |
| `UNIQUENESS` | `VARCHAR2(9)` | — | `UNIQUE`/`NONUNIQUE` | Constraint |
| `COMPRESSION` | `VARCHAR2(13)` | — | `ENABLED`/`DISABLED` | Index compression |
| `PREFIX_LENGTH` | `NUMBER` | — | Prefix length | Compression |
| `TABLESPACE_NAME` | `VARCHAR2(30)` | — | Tablespace | Location |
| `BLEVEL` | `NUMBER` | levels | B-tree level | Index height |
| `LEAF_BLOCKS` | `NUMBER` | blocks | Leaf blocks | Index size |
| `DISTINCT_KEYS` | `NUMBER` | keys | Distinct keys | Selectivity |
| `AVG_LEAF_BLOCKS_PER_KEY` | `NUMBER` | blocks | Average leaf blocks per key | Selectivity |
| `AVG_DATA_BLOCKS_PER_KEY` | `NUMBER` | blocks | Average data blocks per key | Clustering |
| `CLUSTERING_FACTOR` | `NUMBER` | — | Table clustering relative to index | Index efficiency |
| `STATUS` | `VARCHAR2(8)` | — | `VALID`/`UNUSABLE` | Usability |
| `NUM_ROWS` | `NUMBER` | rows | Indexed rows (statistics) | Statistics |
| `SAMPLE_SIZE` | `NUMBER` | rows | Statistics sample size | Statistics quality |
| `LAST_ANALYZED` | `DATE` | date/time | Last statistics gathering | Staleness |
| `DEGREE` | `VARCHAR2(10)` | — | Degree of parallelism | Parallel index |
| `PARTITIONED` | `VARCHAR2(3)` | — | `YES`/`NO` | Partitioning |
| `TEMPORARY` | `VARCHAR2(1)` | — | `Y`/`N` | Temporary index |
| `GENERATED` | `VARCHAR2(1)` | — | `Y`/`N` | System-generated |
| `SECONDARY` | `VARCHAR2(1)` | — | `Y`/`N` | Secondary index |
| `BUFFER_POOL` | `VARCHAR2(7)` | — | Buffer pool | Caching |
| `GLOBAL_STATS` | `VARCHAR2(3)` | — | `YES`/`NO` | Global statistics |
| `USER_STATS` | `VARCHAR2(3)` | — | `YES`/`NO` | User-set statistics |
| `DURATION` | `VARCHAR2(15)` | — | Temporary index duration | Temporary indexes |
| `VISIBILITY` | `VARCHAR2(9)` | — | `VISIBLE`/`INVISIBLE` | Optimizer visibility |
| `SEGMENT_CREATED` | `VARCHAR2(3)` | — | `YES`/`NO` | Deferred segment creation |
| `ORPHANED_ENTRIES` | `VARCHAR2(3)` | — | `YES`/`NO` | Orphaned index entries |

#### D. Example SQL Queries

Index inventory for a table:

```sql
SELECT index_name,
       index_type,
       uniqueness,
       tablespace_name,
       status,
       visibility,
       blevel,
       leaf_blocks,
       distinct_keys,
       clustering_factor,
       num_rows,
       last_analyzed,
       compression
FROM   dba_indexes
WHERE  table_owner = :owner
AND    table_name = :table_name
ORDER  BY index_name;
```

Unusable or invisible indexes:

```sql
SELECT owner, index_name, table_owner, table_name,
       index_type, status, visibility
FROM   dba_indexes
WHERE  status = 'UNUSABLE'
OR     visibility = 'INVISIBLE'
ORDER  BY owner, index_name;
```

Large indexes:

```sql
SELECT owner, index_name, table_owner, table_name,
       index_type, blevel, leaf_blocks, num_rows
FROM   dba_indexes
ORDER  BY leaf_blocks DESC
FETCH FIRST 20 ROWS ONLY;
```

#### E. Interpretation and Analysis

- `STATUS = 'UNUSABLE'` means the index cannot be used for queries (often after a failed rebuild or partition maintenance); queries may fall back to full scans.
- `VISIBILITY = 'INVISIBLE'` means the optimizer ignores the index; it still consumes space and must be maintained on DML.
- `BLEVEL`/`LEAF_BLOCKS` indicate index height/size; a high `BLEVEL` increases index lookup cost, but a rebuild is not automatically beneficial.
- `CLUSTERING_FACTOR` close to `NUM_ROWS` suggests the table is well clustered by the index; a high value means index range scans may visit many table blocks.
- `DISTINCT_KEYS`/`NUM_ROWS` gives selectivity; a low ratio may make the index less useful for equality predicates.
- `LAST_ANALYZED`/`SAMPLE_SIZE` indicate statistics quality.
- `ORPHANED_ENTRIES = 'YES'` can indicate index/table inconsistency (for example, after certain partition operations); investigate.

#### F. Related Views

- `DBA_IND_STATISTICS` — partition/subpartition statistics and staleness.
- `DBA_IND_COLUMNS` — indexed columns.
- `DBA_INDEXES` — index definition/statistics.
- `DBA_TABLES` — table statistics.
- `DBA_SEGMENTS` — index segment size.
- `DBA_INDEX_USAGE` — index usage tracking (12c+, where enabled).
- `V$OBJECT_USAGE` — index usage monitoring (if enabled).

#### G. Limitations

- Statistics fields can be stale/absent.
- Does not show actual index usage unless usage monitoring is enabled.
- `STATUS`/`VISIBILITY` semantics matter; an invisible index is not "unused".
- Partitioned indexes have per-partition rows in related views; `DBA_INDEXES` may show global/aggregate values.
- Query context (root vs PDB) changes visible rows.

---

### 10.9 DBA_LOBS

#### A. Overview

- **Full name:** `DBA_LOBS`
- **Category:** Tablespace and segment metadata (LOBs).
- **Purpose:** One row per LOB column (BLOB/CLOB) in all tables, with storage/segment information.
- **Type:** Static data dictionary view.
- **Scope:** Database/container.
- **Currency:** Current.

#### B. What Information It Exposes

`DBA_LOBS` describes LOB columns and their storage:

- owner/table/column;
- LOB segment name and tablespace;
- LOB index name;
- chunk size, PCTVERSION, retention, free pools;
- caching/logging, in-row storage, temporary/secondary flags.

It is used for LOB space analysis and configuration review. BFILEs are excluded because they are stored outside the database.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `OWNER` | `VARCHAR2(128)` | — | Table owner | Attribution |
| `TABLE_NAME` | `VARCHAR2(128)` | — | Table name | Identity |
| `COLUMN_NAME` | `VARCHAR2(128)` | — | LOB column name | Identity |
| `SEGMENT_NAME` | `VARCHAR2(128)` | — | LOB segment name | Join to `DBA_SEGMENTS` |
| `TABLESPACE_NAME` | `VARCHAR2(30)` | — | LOB tablespace | Capacity |
| `INDEX_NAME` | `VARCHAR2(128)` | — | LOB index name | Index space |
| `CHUNK` | `NUMBER` | bytes | LOB chunk size | I/O/storage |
| `PCTVERSION` | `NUMBER` | percent | Undo retention percentage | LOB versioning |
| `RETENTION` | `VARCHAR2(7)` | — | Retention setting | LOB versioning |
| `FREEPOOLS` | `NUMBER` | count | Free pools | Storage |
| `CACHE` | `VARCHAR2(20)` | — | Caching mode | Read behavior |
| `LOGGING` | `VARCHAR2(3)` | — | `YES`/`NO` | Redo |
| `IN_ROW` | `VARCHAR2(3)` | — | `YES`/`NO` | In-row storage |
| `TEMPORARY` | `VARCHAR2(3)` | — | `YES`/`NO` | Temporary LOB |
| `SECONDARY` | `VARCHAR2(3)` | — | `YES`/`NO` | Secondary LOB |

#### D. Example SQL Queries

LOB columns in a schema:

```sql
SELECT owner,
       table_name,
       column_name,
       segment_name,
       tablespace_name,
       index_name,
       chunk,
       pctversion,
       retention,
       cache,
       logging,
       in_row
FROM   dba_lobs
WHERE  owner = :owner
ORDER  BY table_name, column_name;
```

LOB space by tablespace:

```sql
SELECT l.tablespace_name,
       COUNT(*) AS lob_columns,
       ROUND(SUM(s.bytes) / 1024 / 1024, 1) AS lob_segment_mb
FROM   dba_lobs l
JOIN   dba_segments s
       ON s.owner = l.owner
      AND s.segment_name = l.segment_name
GROUP  BY l.tablespace_name
ORDER  BY lob_segment_mb DESC;
```

#### E. Interpretation and Analysis

- `CHUNK` affects LOB I/O granularity; larger chunks can improve sequential access but waste space for small LOBs.
- `CACHE`/`LOGGING` affect performance and redo; `NOCACHE` LOBs may do more I/O, while `LOGGING` LOBs generate more redo.
- `IN_ROW` controls whether small LOBs are stored inline; inline LOBs can reduce I/O.
- `PCTVERSION`/`RETENTION` control LOB version retention and undo/space usage.
- LOB segments can dominate tablespace usage; always include them in capacity analysis.

#### F. Related Views

- `DBA_SEGMENTS` — LOB segment/index size.
- `DBA_TAB_COLUMNS` — LOB column metadata.
- `DBA_LOB_PARTITIONS` / `DBA_LOB_SUBPARTITIONS` — partitioned LOBs.
- `DBA_INDEXES` — LOB index.
- `DBA_TABLES` — table metadata.

#### G. Limitations

- Excludes BFILEs.
- Does not show actual LOB size distribution.
- Some columns are version-specific.
- Partitioned LOBs may have additional per-partition views.
- Query context (root vs PDB) changes visible rows.

---

### 10.10 DBA_OBJECTS

#### A. Overview

- **Full name:** `DBA_OBJECTS`
- **Category:** Tablespace and segment metadata (objects).
- **Purpose:** One row per database object: owner, name, type, IDs, creation/DDL times, status, and flags.
- **Type:** Static data dictionary view.
- **Scope:** Database/container.
- **Currency:** Current.

#### B. What Information It Exposes

`DBA_OBJECTS` is the general object inventory:

- owner, object name, subobject name;
- object ID and data object ID;
- object type (table, index, view, package, etc.);
- created/last DDL time/timestamp;
- status (`VALID`/`INVALID`);
- temporary/generated/secondary flags;
- namespace, edition, sharing, Oracle-maintained, application, etc.

It is the join hub for object-level metadata and is used to resolve object IDs from other views.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `OWNER` | `VARCHAR2(128)` | — | Object owner | Attribution |
| `OBJECT_NAME` | `VARCHAR2(128)` | — | Object name | Identity |
| `SUBOBJECT_NAME` | `VARCHAR2(128)` | — | Subobject name (partition, etc.) | Identity |
| `OBJECT_ID` | `NUMBER` | — | Dictionary object ID | Join key |
| `DATA_OBJECT_ID` | `NUMBER` | — | Data object ID | Segment identity |
| `OBJECT_TYPE` | `VARCHAR2(23)` | — | Object type | Table, index, view, etc. |
| `CREATED` | `DATE` | date/time | Creation time | Age |
| `LAST_DDL_TIME` | `DATE` | date/time | Last DDL time | Change tracking |
| `TIMESTAMP` | `VARCHAR2(19)` | — | Last DDL timestamp string | Change tracking |
| `STATUS` | `VARCHAR2(7)` | — | `VALID`/`INVALID` | Object validity |
| `TEMPORARY` | `VARCHAR2(1)` | — | `Y`/`N` | Temporary object |
| `GENERATED` | `VARCHAR2(1)` | — | `Y`/`N` | System-generated |
| `SECONDARY` | `VARCHAR2(1)` | — | `Y`/`N` | Secondary object |
| `NAMESPACE` | `NUMBER` | — | Object namespace | Internal |
| `EDITION_NAME` | `VARCHAR2(128)` | — | Edition | Editions |
| `SHARING` | `VARCHAR2(13)` | — | `METADATA LINK`, `DATA LINK`, `NONE`, etc. | Multitenant |
| `ORACLE_MAINTAINED` | `VARCHAR2(1)` | — | `Y`/`N` | Oracle-maintained |
| `APPLICATION` | `VARCHAR2(1)` | — | `Y`/`N` | Application container |
| `DEFAULT_COLLATION` | `VARCHAR2(100)` | — | Default collation | Collation |
| `DUPLICATED` | `VARCHAR2(1)` | — | `Y`/`N` | Duplicated object |
| `SHARDED` | `VARCHAR2(1)` | — | `Y`/`N` | Sharded |
| `CREATED_APPID` | `NUMBER` | — | Creating application ID | Application container |
| `CREATED_STMTID` | `NUMBER` | — | Creating statement ID | Application container |

#### D. Example SQL Queries

Object inventory for a schema:

```sql
SELECT object_type, COUNT(*) AS objects
FROM   dba_objects
WHERE  owner = :owner
GROUP  BY object_type
ORDER  BY objects DESC;
```

Resolve object IDs from a lock or row wait:

```sql
SELECT object_id, owner, object_name, object_type, subobject_name
FROM   dba_objects
WHERE  object_id = :object_id;
```

Invalid objects:

```sql
SELECT owner, object_name, object_type, status, last_ddl_time
FROM   dba_objects
WHERE  status = 'INVALID'
ORDER  BY owner, object_type, object_name;
```

#### E. Interpretation and Analysis

- `STATUS = 'INVALID'` for PL/SQL objects means they may recompile on next use; persistent invalidity can indicate dependency problems.
- `LAST_DDL_TIME` helps correlate performance changes with DDL/statistics operations.
- `OBJECT_ID` is the join key from `V$LOCK.ID1` (TM locks), `V$SESSION.ROW_WAIT_OBJ#`, `DBA_SEGMENTS`, and many other views.
- `DATA_OBJECT_ID` identifies the segment; it can change after a table move/reorganization.
- `TEMPORARY = 'Y'` indicates a temporary object; it should not be treated as persistent.
- `SHARING` matters in multitenant databases; metadata links/data links behave differently from local objects.

#### F. Related Views

- `DBA_SEGMENTS` — segment space.
- `DBA_TABLES` / `DBA_INDEXES` / `DBA_LOBS` — type-specific metadata.
- `DBA_DEPENDENCIES` — object dependencies.
- `DBA_SOURCE` — PL/SQL source.
- `V$LOCK` / `V$SESSION` — object IDs in locks/row waits.
- `CDB_OBJECTS` — whole-CDB view.

#### G. Limitations

- Includes many object types; filter by type/owner.
- `TIMESTAMP` is a string; use `LAST_DDL_TIME` for date arithmetic.
- It does not show object size; use `DBA_SEGMENTS`.
- Some columns are version/edition/multitenant-specific.
- Query context (root vs PDB) changes visible rows.

---

### 10.11 DBA_TAB_STATISTICS

#### A. Overview

- **Full name:** `DBA_TAB_STATISTICS`
- **Category:** Tablespace and segment metadata (optimizer statistics).
- **Purpose:** Optimizer statistics for tables, partitions, and subpartitions, including row/block counts, last analyzed time, staleness, and statistics locks.
- **Type:** Static data dictionary view.
- **Scope:** Database/container.
- **Currency:** Current statistics metadata; updates when statistics are gathered.

#### B. What Information It Exposes

`DBA_TAB_STATISTICS` is the authoritative view for table statistics status:

- `NUM_ROWS`, `BLOCKS`, `AVG_ROW_LEN`, `SAMPLE_SIZE`, `LAST_ANALYZED`;
- `STALE_STATS` (`YES`/`NO`);
- `STATTYPE_LOCKED` (statistics lock type);
- `GLOBAL_STATS`/`USER_STATS`;
- `OBJECT_TYPE` (`TABLE`, `PARTITION`, `SUBPARTITION`).

It is more precise than `DBA_TABLES` for partitioned tables and for staleness detection.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `OWNER` | `VARCHAR2(128)` | — | Table owner | Attribution |
| `TABLE_NAME` | `VARCHAR2(128)` | — | Table name | Identity |
| `PARTITION_NAME` | `VARCHAR2(128)` | — | Partition name | `NULL` for table-level |
| `SUBPARTITION_NAME` | `VARCHAR2(128)` | — | Subpartition name | `NULL` if not subpartitioned |
| `OBJECT_TYPE` | `VARCHAR2(12)` | — | `TABLE`, `PARTITION`, `SUBPARTITION` | Row grain |
| `NUM_ROWS` | `NUMBER` | rows | Rows | Statistics |
| `BLOCKS` | `NUMBER` | blocks | Blocks below high-water mark | Statistics |
| `AVG_ROW_LEN` | `NUMBER` | bytes | Average row length | Statistics |
| `SAMPLE_SIZE` | `NUMBER` | rows | Sample size | Quality |
| `LAST_ANALYZED` | `DATE` | date/time | Last analyzed | Staleness |
| `STALE_STATS` | `VARCHAR2(3)` | — | `YES`/`NO` | Staleness flag |
| `STATTYPE_LOCKED` | `VARCHAR2(7)` | — | Statistics lock type | Prevent gathering |
| `GLOBAL_STATS` | `VARCHAR2(3)` | — | `YES`/`NO` | Global statistics |
| `USER_STATS` | `VARCHAR2(3)` | — | `YES`/`NO` | User-set statistics |

#### D. Example SQL Queries

Stale table statistics:

```sql
SELECT owner,
       table_name,
       partition_name,
       object_type,
       num_rows,
       last_analyzed,
       stale_stats,
       stattype_locked
FROM   dba_tab_statistics
WHERE  stale_stats = 'YES'
ORDER  BY owner, table_name, partition_name;
```

Statistics for one table:

```sql
SELECT owner, table_name, partition_name, subpartition_name,
       object_type, num_rows, blocks, avg_row_len,
       sample_size, last_analyzed, stale_stats, stattype_locked
FROM   dba_tab_statistics
WHERE  owner = :owner
AND    table_name = :table_name
ORDER  BY partition_name, subpartition_name;
```

Tables with statistics locks:

```sql
SELECT owner, table_name, partition_name, object_type, stattype_locked
FROM   dba_tab_statistics
WHERE  stattype_locked IS NOT NULL
ORDER  BY owner, table_name;
```

#### E. Interpretation and Analysis

- `STALE_STATS = 'YES'` means the statistics are stale relative to the table's change counters; the optimizer may still use them, but they may be inaccurate.
- `LAST_ANALYZED` older than the data's change pattern suggests stale statistics; compare with DML activity.
- `STATTYPE_LOCKED` prevents `DBMS_STATS` from gathering/changing statistics; this is sometimes intentional for volatile tables or plan stability.
- `GLOBAL_STATS = 'YES'` means global statistics were gathered; `NO` means they were derived from partitions.
- `OBJECT_TYPE` tells you whether a row is table-level, partition-level, or subpartition-level; aggregating without filtering can double-count.
- Use `DBMS_STATS.REPORT_STATS`/`DBMS_STATS.GATHER_*` for actions; this view is for inspection.

#### F. Related Views

- `DBA_TABLES` — table definition/statistics.
- `DBA_TAB_COL_STATISTICS` — column statistics.
- `DBA_IND_STATISTICS` — index statistics.
- `DBA_TAB_PARTITIONS` — partition metadata.
- `DBA_HIST_*` — historical workload, not statistics history.
- `DBMS_STATS` package — statistics management.

#### G. Limitations

- Metadata only; does not show whether statistics are *accurate*, only whether they are stale/locked.
- `STALE_STATS` depends on monitoring; it may be `NULL`/unavailable in some configurations.
- Partition/subpartition rows can multiply counts if not filtered.
- Query context (root vs PDB) changes visible rows.

---

### 10.12 DBA_IND_STATISTICS

#### A. Overview

- **Full name:** `DBA_IND_STATISTICS`
- **Category:** Tablespace and segment metadata (index optimizer statistics).
- **Purpose:** Optimizer statistics for indexes, partitions, and subpartitions: rows, leaf blocks, distinct keys, clustering factor, last analyzed, staleness, and statistics locks.
- **Type:** Static data dictionary view.
- **Scope:** Database/container.
- **Currency:** Current statistics metadata.

#### B. What Information It Exposes

`DBA_IND_STATISTICS` is the index counterpart of `DBA_TAB_STATISTICS`. It provides:

- `NUM_ROWS`, `LEAF_BLOCKS`, `DISTINCT_KEYS`, `AVG_LEAF_BLOCKS_PER_KEY`, `AVG_DATA_BLOCKS_PER_KEY`, `CLUSTERING_FACTOR`, `BLEVEL`;
- `SAMPLE_SIZE`, `LAST_ANALYZED`, `STALE_STATS`, `STATTYPE_LOCKED`;
- `GLOBAL_STATS`/`USER_STATS`;
- `OBJECT_TYPE` (`INDEX`, `PARTITION`, `SUBPARTITION`).

It is used to assess index statistics quality and staleness.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `OWNER` | `VARCHAR2(128)` | — | Index owner | Attribution |
| `INDEX_NAME` | `VARCHAR2(128)` | — | Index name | Identity |
| `TABLE_OWNER` | `VARCHAR2(128)` | — | Table owner | Attribution |
| `TABLE_NAME` | `VARCHAR2(128)` | — | Table name | Join key |
| `PARTITION_NAME` | `VARCHAR2(128)` | — | Partition name | Identity |
| `SUBPARTITION_NAME` | `VARCHAR2(128)` | — | Subpartition name | Identity |
| `OBJECT_TYPE` | `VARCHAR2(12)` | — | `INDEX`, `PARTITION`, `SUBPARTITION` | Row grain |
| `NUM_ROWS` | `NUMBER` | rows | Indexed rows | Statistics |
| `LEAF_BLOCKS` | `NUMBER` | blocks | Leaf blocks | Size |
| `DISTINCT_KEYS` | `NUMBER` | keys | Distinct keys | Selectivity |
| `AVG_LEAF_BLOCKS_PER_KEY` | `NUMBER` | blocks | Average leaf blocks per key | Selectivity |
| `AVG_DATA_BLOCKS_PER_KEY` | `NUMBER` | blocks | Average data blocks per key | Clustering |
| `CLUSTERING_FACTOR` | `NUMBER` | — | Clustering factor | Efficiency |
| `BLEVEL` | `NUMBER` | levels | B-tree level | Height |
| `SAMPLE_SIZE` | `NUMBER` | rows | Sample size | Quality |
| `LAST_ANALYZED` | `DATE` | date/time | Last analyzed | Staleness |
| `STALE_STATS` | `VARCHAR2(3)` | — | `YES`/`NO` | Staleness |
| `STATTYPE_LOCKED` | `VARCHAR2(7)` | — | Statistics lock type | Prevent gathering |
| `GLOBAL_STATS` | `VARCHAR2(3)` | — | `YES`/`NO` | Global statistics |
| `USER_STATS` | `VARCHAR2(3)` | — | `YES`/`NO` | User-set statistics |

#### D. Example SQL Queries

Stale index statistics:

```sql
SELECT owner,
       index_name,
       table_owner,
       table_name,
       partition_name,
       object_type,
       num_rows,
       leaf_blocks,
       last_analyzed,
       stale_stats,
       stattype_locked
FROM   dba_ind_statistics
WHERE  stale_stats = 'YES'
ORDER  BY owner, index_name, partition_name;
```

Statistics for a table's indexes:

```sql
SELECT i.owner,
       i.index_name,
       i.object_type,
       i.num_rows,
       i.leaf_blocks,
       i.distinct_keys,
       i.clustering_factor,
       i.blevel,
       i.last_analyzed,
       i.stale_stats
FROM   dba_ind_statistics i
WHERE  i.table_owner = :owner
AND    i.table_name = :table_name
ORDER  BY i.index_name, i.partition_name;
```

#### E. Interpretation and Analysis

- `STALE_STATS = 'YES'` indicates index statistics may not reflect current data; this can affect plan choices.
- `CLUSTERING_FACTOR` close to `NUM_ROWS` indicates good table clustering by the index; a high value means range scans may touch many table blocks.
- `BLEVEL`/`LEAF_BLOCKS` show index height/size; a high `BLEVEL` increases lookup cost.
- `DISTINCT_KEYS / NUM_ROWS` indicates selectivity; a low ratio may make the index less attractive for equality predicates.
- `STATTYPE_LOCKED` prevents statistics changes; use deliberately.
- `OBJECT_TYPE` matters: partition/subpartition rows can multiply aggregates.

#### F. Related Views

- `DBA_INDEXES` — index definition/statistics.
- `DBA_TAB_STATISTICS` — table statistics.
- `DBA_IND_COLUMNS` — indexed columns.
- `DBA_TAB_COL_STATISTICS` — column statistics.
- `DBMS_STATS` — statistics management.

#### G. Limitations

- Metadata only; does not prove accuracy.
- `STALE_STATS` may be `NULL`/unavailable in some configurations.
- Partition/subpartition rows can multiply counts.
- Statistics quality depends on sample size and method.
- Query context (root vs PDB) changes visible rows.

---

### 10.13 DBA_TABLESPACE_USAGE_METRICS (additional)

#### A. Overview

- **Full name:** `DBA_TABLESPACE_USAGE_METRICS`
- **Category:** Tablespace and segment metadata (usage metrics).
- **Purpose:** Tablespace used/total space and used percentage, including temp tablespaces.
- **Type:** Static data dictionary view (metric-style).
- **Scope:** Database/container.
- **Currency:** Current.

#### B. What Information It Exposes

The view reports, per tablespace:

- `USED_SPACE` and `TABLESPACE_SIZE` in Oracle blocks;
- `USED_PERCENT`.

It is a convenient cross-tablespace usage view, including temporary tablespaces (unlike `DBA_FREE_SPACE`).

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `TABLESPACE_NAME` | `VARCHAR2(30)` | — | Tablespace name | Identity |
| `USED_SPACE` | `NUMBER` | Oracle blocks | Used space | Usage |
| `TABLESPACE_SIZE` | `NUMBER` | Oracle blocks | Total size | Capacity |
| `USED_PERCENT` | `NUMBER` | percent | Used percentage | Headroom |

#### D. Example SQL Queries

Tablespace usage with block-size conversion:

```sql
SELECT m.tablespace_name,
       ROUND(m.used_space * t.block_size / 1024 / 1024, 1) AS used_mb,
       ROUND(m.tablespace_size * t.block_size / 1024 / 1024, 1) AS total_mb,
       m.used_percent
FROM   dba_tablespace_usage_metrics m
JOIN   dba_tablespaces t
       ON t.tablespace_name = m.tablespace_name
ORDER  BY m.used_percent DESC;
```

Tablespaces above 80% used:

```sql
SELECT tablespace_name, used_percent
FROM   dba_tablespace_usage_metrics
WHERE  used_percent >= 80
ORDER  BY used_percent DESC;
```

#### E. Interpretation and Analysis

- `USED_PERCENT` is a quick headroom indicator, but it does not account for autoextend/max size unless the tablespace has already grown.
- A tablespace at 100% may still autoextend if files have `MAXBYTES` headroom; check `DBA_DATA_FILES`/`DBA_TEMP_FILES`.
- Temp tablespace usage can be transient; a high percentage during a large sort is not necessarily a permanent problem.
- Use this view for a quick scan, then drill into files/segments for detail.

#### F. Related Views

- `DBA_TABLESPACES` — block size/contents.
- `DBA_DATA_FILES` / `DBA_TEMP_FILES` — file capacity.
- `DBA_FREE_SPACE` — permanent free space.
- `DBA_TEMP_FREE_SPACE` — temp free space.
- `V$TEMP_SPACE_HEADER` — temp file used/free.

#### G. Limitations

- `USED_SPACE`/`TABLESPACE_SIZE` are in blocks; convert with the tablespace block size.
- Does not account for autoextend ceilings.
- Usage can change immediately after the query.
- Availability/columns can vary by release.
- Query context (root vs PDB) changes visible rows.

---

### 10.14 DBA_TEMP_FREE_SPACE (additional)

#### A. Overview

- **Full name:** `DBA_TEMP_FREE_SPACE`
- **Category:** Tablespace and segment metadata (temp space).
- **Purpose:** Temporary tablespace size, allocated space, and free space.
- **Type:** Static data dictionary view.
- **Scope:** Database/container.
- **Currency:** Current.

#### B. What Information It Exposes

`DBA_TEMP_FREE_SPACE` reports, per temp tablespace:

- `TABLESPACE_SIZE` — total size;
- `ALLOCATED_SPACE` — allocated space;
- `FREE_SPACE` — free space.

It is a convenient tablespace-level summary for temp capacity.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `TABLESPACE_NAME` | `VARCHAR2(30)` | — | Temp tablespace name | Identity |
| `TABLESPACE_SIZE` | `NUMBER` | bytes | Total temp tablespace size | Capacity |
| `ALLOCATED_SPACE` | `NUMBER` | bytes | Allocated space | Usage |
| `FREE_SPACE` | `NUMBER` | bytes | Free space | Headroom |

#### D. Example SQL Queries

Temp tablespace free space:

```sql
SELECT tablespace_name,
       ROUND(tablespace_size / 1024 / 1024, 1) AS size_mb,
       ROUND(allocated_space / 1024 / 1024, 1) AS allocated_mb,
       ROUND(free_space / 1024 / 1024, 1) AS free_mb,
       ROUND(100 * allocated_space / NULLIF(tablespace_size, 0), 2) AS used_pct
FROM   dba_temp_free_space
ORDER  BY used_pct DESC;
```

#### E. Interpretation and Analysis

- `ALLOCATED_SPACE` close to `TABLESPACE_SIZE` means temp is nearly full; check `V$TEMPSEG_USAGE` for the responsible sessions.
- `FREE_SPACE` is reusable; a low value during a large sort/hash operation can cause `ORA-01652`.
- Autoextend temp files can grow beyond `TABLESPACE_SIZE` up to `MAXBYTES`; check `DBA_TEMP_FILES`.
- This is a tablespace-level summary; use `V$TEMP_SPACE_HEADER` for per-file detail.

#### F. Related Views

- `DBA_TEMP_FILES` — temp file capacity/autoextend.
- `V$TEMP_SPACE_HEADER` — per-file used/free.
- `V$TEMPSEG_USAGE` — session temp usage.
- `V$SQL_WORKAREA_ACTIVE` — active spills.
- `DBA_TABLESPACES` — tablespace definition.

#### G. Limitations

- Summary only; no per-session attribution.
- Free space can be fragmented.
- Autoextend can mask capacity problems.
- Query context (root vs PDB) changes visible rows.

---

## 11. Redo, Undo, and Transaction Views

This section covers the views that answer: *Is redo being generated, archived, and applied fast enough? Is undo space sufficient and retained long enough? Which transactions are consuming undo?*

### 11.1 V$LOG

#### A. Overview

- **Full name:** `V$LOG`
- **Category:** Redo, undo, and transactions (online redo logs).
- **Purpose:** One row per online redo log group: thread, sequence, size, members, archive status, status, and SCN range.
- **Type:** Dynamic performance view.
- **Scope:** Instance/database; one row per thread/group.
- **Currency:** Current.

#### B. What Information It Exposes

`V$LOG` describes the online redo log groups:

- group and thread number;
- sequence number;
- size (`BYTES`) and block size;
- number of members;
- archived flag;
- status (`UNUSED`, `CURRENT`, `ACTIVE`, `CLEARING`, `CLEARING_CURRENT`, `INACTIVE`);
- first/next change SCN and times.

It is used for log switch/archive analysis and for detecting logs waiting to be archived.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `GROUP#` | `NUMBER` | — | Log group number | Identity |
| `THREAD#` | `NUMBER` | — | Thread number | RAC/Data Guard |
| `SEQUENCE#` | `NUMBER` | — | Log sequence number | Ordering |
| `BYTES` | `NUMBER` | bytes | Log size | Capacity |
| `BLOCKSIZE` | `NUMBER` | bytes | Log block size (`512` or `4096`) | I/O unit |
| `MEMBERS` | `NUMBER` | count | Members in the group | Redundancy |
| `ARCHIVED` | `VARCHAR2(3)` | — | `YES`/`NO` | Archived status |
| `STATUS` | `VARCHAR2(16)` | — | Log status | `CURRENT`, `ACTIVE`, `INACTIVE`, etc. |
| `FIRST_CHANGE#` | `NUMBER` | SCN | Lowest SCN in the log | Log range |
| `FIRST_TIME` | `DATE` | date/time | Time of the first SCN | Log age |
| `NEXT_CHANGE#` | `NUMBER` | SCN | Highest SCN in the log | Log range |
| `NEXT_TIME` | `DATE` | date/time | Time of the highest SCN | Log age |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Online redo log status:

```sql
SELECT group#,
       thread#,
       sequence#,
       ROUND(bytes / 1024 / 1024, 1) AS size_mb,
       members,
       archived,
       status,
       first_change#,
       next_change#
FROM   v$log
ORDER  BY thread#, group#;
```

Unarchived active/current logs:

```sql
SELECT group#, thread#, sequence#, status, archived, bytes
FROM   v$log
WHERE  archived = 'NO'
AND    status IN ('ACTIVE', 'CURRENT')
ORDER  BY thread#, sequence#;
```

Log switch frequency from history:

```sql
SELECT thread#,
       sequence#,
       first_time,
       LAG(first_time) OVER (PARTITION BY thread# ORDER BY sequence#) AS previous_switch,
       ROUND((first_time - LAG(first_time) OVER (PARTITION BY thread# ORDER BY sequence#)) * 24 * 60, 2) AS minutes_between
FROM   v$log_history
WHERE  first_time > SYSDATE - 1
ORDER  BY thread#, sequence#;
```

#### E. Interpretation and Analysis

- `STATUS = 'ACTIVE'`/`'CURRENT'` with `ARCHIVED = 'NO'` in archivelog mode means archiving is behind; if all groups fill, the database can stall.
- Frequent log switches (short `minutes_between`) can indicate undersized logs or excessive redo; check `redo size` rate and log size.
- `UNUSED` means the group has never been used (or was re-created after resetlogs); `CLEARING`/`CLEARING_CURRENT` are transient clear-log states.
- `MEMBERS = 1` means no multiplexing; a single log file failure can lose redo. Consider multiplexing for production.
- `NEXT_TIME` null/current log semantics: for `CURRENT`, `NEXT_TIME` may be `NULL`; use `FIRST_TIME` and current time.

#### F. Related Views

- `V$LOGFILE` — members/paths/status.
- `V$LOG_HISTORY` — historical log switch records.
- `V$ARCHIVED_LOG` — archived log records.
- `V$ARCHIVE_DEST` / `V$ARCHIVE_DEST_STATUS` — archive destinations.
- `V$LOGSTDBY_STATS` — Data Guard apply stats.
- `V$SYSTEM_EVENT` — `log file switch*`, `log file sync`.

#### G. Limitations

- Current control-file view; history is limited by control file retention.
- Status semantics can vary in Data Guard/standby contexts.
- It does not show archive destination errors; use `V$ARCHIVE_DEST_STATUS`.
- Instance-local; use `GV$LOG` for RAC.

---

### 11.2 V$LOGFILE

#### A. Overview

- **Full name:** `V$LOGFILE`
- **Category:** Redo, undo, and transactions (redo log members).
- **Purpose:** One row per redo log member: group, status, type, path, and recovery-destination flag.
- **Type:** Dynamic performance view.
- **Scope:** Instance/database.
- **Currency:** Current.

#### B. What Information It Exposes

`V$LOGFILE` lists the physical redo log files (members) and their status:

- group number;
- member status (`INVALID`, `STALE`, `DELETED`, or null for in-use);
- type (`ONLINE`/`STANDBY`);
- path;
- whether the file is in the fast recovery area.

It is used to verify multiplexing and to find missing/stale members.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `GROUP#` | `NUMBER` | — | Log group number | Join to `V$LOG.GROUP#` |
| `STATUS` | `VARCHAR2(7)` | — | Member status | `INVALID`, `STALE`, `DELETED`, or null |
| `TYPE` | `VARCHAR2(7)` | — | `ONLINE`/`STANDBY` | Member type |
| `MEMBER` | `VARCHAR2(513)` | — | File path | Location |
| `IS_RECOVERY_DEST_FILE` | `VARCHAR2(3)` | — | `YES`/`NO` | Fast recovery area |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Redo log members:

```sql
SELECT group#, status, type, member, is_recovery_dest_file
FROM   v$logfile
ORDER  BY group#, member;
```

Members with non-null status:

```sql
SELECT group#, status, type, member
FROM   v$logfile
WHERE  status IS NOT NULL
ORDER  BY group#;
```

Groups with only one member:

```sql
SELECT group#, COUNT(*) AS members
FROM   v$logfile
GROUP  BY group#
HAVING COUNT(*) = 1
ORDER  BY group#;
```

#### E. Interpretation and Analysis

- `STATUS = 'INVALID'` means the member is inaccessible; `STALE` means its contents are incomplete; `DELETED` means it is no longer used.
- A group with one member is not multiplexed; consider adding a member on a different storage device.
- Members of the same group should be on different failure domains; same-device members do not protect against device failure.
- `IS_RECOVERY_DEST_FILE = 'YES'` means the member is in the fast recovery area; capacity/retention policies apply.

#### F. Related Views

- `V$LOG` — group status/size/sequence.
- `V$LOG_HISTORY` — log switch history.
- `V$ARCHIVED_LOG` — archived logs.
- `V$RECOVERY_FILE_DEST` — fast recovery area configuration.
- `V$FLASH_RECOVERY_AREA_USAGE` — FRA usage.

#### G. Limitations

- It lists members but not their size; size is at the group level in `V$LOG`.
- It does not show archive destination paths; use `V$ARCHIVE_DEST`.
- Status values can be transient during maintenance.
- Instance-local; use `GV$LOGFILE` for RAC.

---

### 11.3 V$LOG_HISTORY

#### A. Overview

- **Full name:** `V$LOG_HISTORY`
- **Category:** Redo, undo, and transactions (log history).
- **Purpose:** Historical record of redo log switches, from the control file.
- **Type:** Dynamic performance view.
- **Scope:** Database (control file).
- **Currency:** Historical records retained in the control file.

#### B. What Information It Exposes

`V$LOG_HISTORY` reports each archived/used log record:

- record ID/stamp;
- thread and sequence;
- first/next change SCN and times;
- resetlogs change/time.

It is used to calculate log switch intervals, redo generation rates, and to correlate activity with a time window.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `RECID` | `NUMBER` | — | Control file record ID | Internal |
| `STAMP` | `NUMBER` | — | Record stamp | Internal |
| `THREAD#` | `NUMBER` | — | Thread number | RAC/Data Guard |
| `SEQUENCE#` | `NUMBER` | — | Log sequence | Ordering |
| `FIRST_CHANGE#` | `NUMBER` | SCN | Lowest SCN in the log | Range |
| `FIRST_TIME` | `DATE` | date/time | Time of the first SCN | Log start |
| `NEXT_CHANGE#` | `NUMBER` | SCN | Highest SCN in the log | Range |
| `RESETLOGS_CHANGE#` | `NUMBER` | SCN | Resetlogs SCN when written | Incarnation |
| `RESETLOGS_TIME` | `DATE` | date/time | Resetlogs time | Incarnation |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Recent log switches:

```sql
SELECT thread#, sequence#, first_time, next_change#,
       resetlogs_change#, resetlogs_time
FROM   v$log_history
WHERE  first_time > SYSDATE - 1
ORDER  BY thread#, sequence#;
```

Log switch interval:

```sql
SELECT thread#,
       sequence#,
       first_time,
       ROUND((first_time - LAG(first_time) OVER (PARTITION BY thread# ORDER BY sequence#)) * 24 * 60, 2) AS minutes_since_prev
FROM   v$log_history
WHERE  first_time > SYSDATE - 1
ORDER  BY thread#, sequence#;
```

Approximate redo rate using SCN change and time:

```sql
SELECT thread#,
       sequence#,
       first_change#,
       next_change#,
       next_change# - first_change# AS scn_delta,
       first_time,
       ROUND((next_change# - first_change#) / NULLIF((first_time - LAG(first_time) OVER (PARTITION BY thread# ORDER BY sequence#)) * 86400, 0), 2) AS scn_per_second
FROM   v$log_history
WHERE  first_time > SYSDATE - 1
ORDER  BY thread#, sequence#;
```

#### E. Interpretation and Analysis

- Short intervals between switches can mean the logs are too small for the redo rate, or a redo spike occurred.
- SCN-per-second is a rough indicator; actual redo bytes come from `V$SYSSTAT 'redo size'` or `V$ARCHIVED_LOG.BLOCKS`.
- The history is limited by `CONTROL_FILE_RECORD_KEEP_TIME`; older records may be overwritten. Use `V$ARCHIVED_LOG`/RMAN catalog for longer retention.
- Resetlogs changes indicate a new incarnation; do not compare sequences across resetlogs blindly.

#### F. Related Views

- `V$LOG` — current groups.
- `V$ARCHIVED_LOG` — archived log records.
- `V$ARCHIVE_DEST_STATUS` — archive health.
- `V$SYSTEM_EVENT` — log switch waits.
- `V$SYSSTAT` — `redo size`.

#### G. Limitations

- Limited retention in the control file.
- Does not store redo bytes per log directly; `BLOCKS` in `V$ARCHIVED_LOG` can help.
- Records can be overwritten; not a long-term archive.
- `CON_ID` semantics in multitenant environments need care.

---

### 11.4 V$LOGSTATS — existence and alternatives

#### A. Overview

- **Full name:** `V$LOGSTATS`
- **Category:** Requested redo statistics view.
- **Status:** **Not a documented Oracle dynamic performance view** in Oracle Database 19c, 21c, or 23ai. A search of the Oracle Database Reference for those releases does not return a `V$LOGSTATS` view; the documented redo views are `V$LOG`, `V$LOGFILE`, `V$LOG_HISTORY`, `V$ARCHIVED_LOG`, and related destination/standby views.
- **Purpose of this subsection:** To prevent the reader from building monitoring on a view that may not exist, and to map the likely intent (redo statistics) to supported views.

#### B. What to use instead

| Need | Supported view | Notes |
|---|---|---|
| Current online log groups/status/size | `V$LOG` | Current group state and SCN range |
| Log member paths/status | `V$LOGFILE` | Multiplexing/health |
| Log switch history | `V$LOG_HISTORY` | Control-file retention |
| Archived log history | `V$ARCHIVED_LOG` | Archive records, sequence, first/next SCN, blocks |
| Archive destination health | `V$ARCHIVE_DEST` / `V$ARCHIVE_DEST_STATUS` | Status/error/sequence |
| Redo generation rate | `V$SYSSTAT` (`redo size`, `redo writes`, `redo synch time`) | Cumulative counters; difference over time |
| Redo write/commit latency | `V$SYSTEM_EVENT` (`log file sync`, `log file parallel write`) | Wait time/count |
| Data Guard apply/transport | `V$DATAGUARD_STATS`, `V$LOGSTDBY_STATS` | Standby-specific |

#### C. Example replacement queries

Current redo counters:

```sql
SELECT name, value
FROM   v$sysstat
WHERE  name IN ('redo size', 'redo writes', 'redo synch time', 'redo synch writes')
ORDER  BY name;
```

Log switch and archive status:

```sql
SELECT l.group#, l.thread#, l.sequence#, l.status, l.archived,
       l.bytes, f.member
FROM   v$log l
JOIN   v$logfile f ON f.group# = l.group#
ORDER  BY l.thread#, l.group#, f.member;
```

Archive destination health:

```sql
SELECT dest_id, status, destination, log_sequence, error
FROM   v$archive_dest_status
ORDER  BY dest_id;
```

#### D. Interpretation and Analysis

- Use `V$LOG`/`V$LOG_HISTORY` for log-switch behavior and `V$SYSSTAT` for redo volume.
- Use `V$ARCHIVE_DEST_STATUS` for archive lag/errors; `V$LOG.ARCHIVED` alone does not show why archiving is slow.
- If a script or tool references `V$LOGSTATS`, verify it against `V$FIXED_TABLE` in the target release before deployment.

#### E. Related Views

- `V$LOG`, `V$LOGFILE`, `V$LOG_HISTORY`, `V$ARCHIVED_LOG`.
- `V$ARCHIVE_DEST`, `V$ARCHIVE_DEST_STATUS`, `V$ARCHIVE_PROCESSES`.
- `V$SYSSTAT`, `V$SYSTEM_EVENT`.
- `V$DATAGUARD_STATS`, `V$LOGSTDBY_STATS`.

#### F. Limitations

- The name may exist as a site-local/custom view or an undocumented internal view in some environment; that does not make it a supported Oracle interface.
- Do not infer its columns from the name.

---

### 11.5 V$ARCHIVED_LOG

#### A. Overview

- **Full name:** `V$ARCHIVED_LOG`
- **Category:** Redo, undo, and transactions (archived redo).
- **Purpose:** Archived redo log records from the control file: sequence, thread, SCN range, destination, status, completion time, and backup/apply state.
- **Type:** Dynamic performance view.
- **Scope:** Database (control file).
- **Currency:** Historical records retained in the control file.

#### B. What Information It Exposes

`V$ARCHIVED_LOG` is the archived-log inventory:

- record ID/stamp, name, destination ID;
- thread/sequence, resetlogs identity;
- first/next change SCN/time;
- blocks/block size;
- creator/registrar (`ARCH`, `LGWR`, `RMAN`, `RFS`, etc.);
- standby destination/apply state;
- deletion/status;
- completion time, backup count, FRA flag, FAL flag, end-of-redo type.

It is used for archive gap analysis, backup/recovery, and Data Guard verification.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `RECID` | `NUMBER` | — | Record ID | Internal |
| `STAMP` | `NUMBER` | — | Record stamp | Internal |
| `NAME` | `VARCHAR2(513)` | — | Archived log file name | `NULL` if cleared/deleted |
| `DEST_ID` | `NUMBER` | — | Original archive destination | `0` if unavailable |
| `THREAD#` | `NUMBER` | — | Thread number | RAC/Data Guard |
| `SEQUENCE#` | `NUMBER` | — | Log sequence | Ordering |
| `RESETLOGS_CHANGE#` | `NUMBER` | SCN | Resetlogs SCN | Incarnation |
| `RESETLOGS_TIME` | `DATE` | date/time | Resetlogs time | Incarnation |
| `RESETLOGS_ID` | `NUMBER` | — | Resetlogs identifier | Incarnation |
| `FIRST_CHANGE#` | `NUMBER` | SCN | First change | Range |
| `FIRST_TIME` | `DATE` | date/time | First change time | Range |
| `NEXT_CHANGE#` | `NUMBER` | SCN | First change in next log | Range |
| `NEXT_TIME` | `DATE` | date/time | Next change time | Range |
| `BLOCKS` | `NUMBER` | blocks | Archived log size in blocks | Size |
| `BLOCK_SIZE` | `NUMBER` | bytes | Logical redo block size | Size |
| `CREATOR` | `VARCHAR2(7)` | — | Creator | `ARCH`, `LGWR`, `RMAN`, etc. |
| `REGISTRAR` | `VARCHAR2(7)` | — | Registrar | `RFS`, `ARCH`, `RMAN`, etc. |
| `STANDBY_DEST` | `VARCHAR2(3)` | — | `YES`/`NO` | Standby destination |
| `ARCHIVED` | `VARCHAR2(3)` | — | `YES`/`NO` | Archived vs inspected only |
| `APPLIED` | `VARCHAR2(9)` | — | `NO`, `IN-MEMORY`, `YES` | Standby apply state |
| `DELETED` | `VARCHAR2(3)` | — | `YES`/`NO` | Physically deleted |
| `STATUS` | `VARCHAR2(1)` | — | `A` available, `D` deleted, `U` unavailable, `X` expired | Availability |
| `COMPLETION_TIME` | `DATE` | date/time | Archiving completion time | Latency |
| `BACKUP_COUNT` | `NUMBER` | count | Backup count (0–15) | Backup status |
| `IS_RECOVERY_DEST_FILE` | `VARCHAR2(3)` | — | `YES`/`NO` | FRA |
| `FAL` | `VARCHAR2(3)` | — | `YES`/`NO` | FAL request |
| `END_OF_REDO_TYPE` | `VARCHAR2(10)` | — | `SWITCHOVER`, `TERMINAL`, `RESETLOGS`, `ACTIVATION` | Special end |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Recent archived logs:

```sql
SELECT thread#, sequence#, name, first_change#, next_change#,
       blocks * block_size / 1024 / 1024 AS size_mb,
       completion_time, status, applied
FROM   v$archived_log
WHERE  completion_time > SYSDATE - 1
ORDER  BY thread#, sequence#;
```

Archived logs not yet backed up:

```sql
SELECT thread#, sequence#, name, completion_time, backup_count
FROM   v$archived_log
WHERE  status = 'A'
AND    backup_count = 0
ORDER  BY completion_time;
```

Archive gap candidates (missing sequences):

```sql
SELECT thread#,
       sequence#,
       LAG(sequence#) OVER (PARTITION BY thread# ORDER BY sequence#) AS prev_seq,
       sequence# - LAG(sequence#) OVER (PARTITION BY thread# ORDER BY sequence#) - 1 AS gap
FROM   v$archived_log
WHERE  status = 'A'
ORDER  BY thread#, sequence#;
```

#### E. Interpretation and Analysis

- A sequence gap can indicate a missing archived log, a deleted log, or a standby that has not received it; correlate with `V$ARCHIVE_DEST_STATUS` and `V$ARCHIVE_GAP`.
- `STATUS = 'A'` means available; `D` deleted, `U` unavailable, `X` expired. Do not assume `NAME` is non-null.
- `APPLIED = 'YES'` on a standby indicates the log was applied; `IN-MEMORY` is a transient state.
- `BACKUP_COUNT = 0` means no RMAN backup has captured the log; FRA retention may keep it, but a backup gap is a risk.
- `COMPLETION_TIME - FIRST_TIME` approximates archive latency; large values may indicate slow destination I/O or network.
- `CREATOR`/`REGISTRAR` help distinguish normal archiving from RFS/standby or RMAN behavior.

#### F. Related Views

- `V$LOG` / `V$LOG_HISTORY` — online log state/history.
- `V$ARCHIVE_DEST` / `V$ARCHIVE_DEST_STATUS` — destinations.
- `V$ARCHIVE_GAP` — gap detection (standby).
- `V$DATAGUARD_STATS` — lag.
- `V$RMAN_STATUS` / `V$BACKUP_SET` — backup status.
- `V$FLASH_RECOVERY_AREA_USAGE` — FRA space.

#### G. Limitations

- Control-file retention limits; older records are overwritten.
- `NAME` can be null after deletion/clearing.
- Status/apply semantics differ on primary vs standby.
- It is not a substitute for the RMAN catalog for long-term backup history.
- Instance-local; use `GV$ARCHIVED_LOG` for RAC.

---

### 11.6 V$ARCHIVE_DEST

#### A. Overview

- **Full name:** `V$ARCHIVE_DEST`
- **Category:** Redo, undo, and transactions (archive destinations).
- **Purpose:** Current configuration and status of log archive destinations.
- **Type:** Dynamic performance view.
- **Scope:** Instance/database.
- **Currency:** Current.

#### B. What Information It Exposes

`V$ARCHIVE_DEST` describes each destination (local archive, standby, alternate):

- destination ID/name;
- status (`VALID`, `INACTIVE`, `DEFERRED`, `ERROR`, `DISABLED`, `BAD PARAM`, `ALTERNATE`, `FULL`);
- binding (`MANDATORY`/`OPTIONAL`);
- target (`PRIMARY`/`STANDBY`/`LOCAL`/`REMOTE`);
- archiver (`ARCn`, `LGWR`, `FOREGROUND`, `RFS`);
- schedule, destination path/service;
- log sequence, error, transmit mode, validity, DB unique name, applied SCN.

It is used to verify that archive destinations are configured and healthy.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `DEST_ID` | `NUMBER` | — | Destination ID (1–31) | Identity |
| `DEST_NAME` | `VARCHAR2(256)` | — | Destination parameter name | `LOG_ARCHIVE_DEST_n` |
| `STATUS` | `VARCHAR2(9)` | — | Destination status | `VALID`, `ERROR`, `DEFERRED`, etc. |
| `BINDING` | `VARCHAR2(9)` | — | `MANDATORY`/`OPTIONAL` | Failure impact |
| `TARGET` | `VARCHAR2(7)` | — | `PRIMARY`/`STANDBY`/`LOCAL`/`REMOTE` | Destination type |
| `ARCHIVER` | `VARCHAR2(10)` | — | Archiver process | `ARCn`, `LGWR`, `FOREGROUND`, `RFS` |
| `SCHEDULE` | `VARCHAR2(8)` | — | `INACTIVE`, `PENDING`, `ACTIVE`, `LATENT` | State |
| `DESTINATION` | `VARCHAR2(256)` | — | Destination path/service | Location |
| `LOG_SEQUENCE` | `NUMBER` | — | Last log sequence to archive | Progress |
| `ERROR` | `VARCHAR2(256)` | — | Error text | Failure reason |
| `TRANSMIT_MODE` | `VARCHAR2(12)` | — | `SYNCHRONOUS`, `PARALLELSYNC`, `ASYNCHRONOUS` | Data Guard transport |
| `VALID_NOW` | `VARCHAR2(16)` | — | `YES` or reason not valid | Current usability |
| `DB_UNIQUE_NAME` | `VARCHAR2(30)` | — | Destination DB unique name | Standby identity |
| `APPLIED_SCN` | `NUMBER` | SCN | Last applied SCN | Standby progress |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Archive destinations:

```sql
SELECT dest_id,
       dest_name,
       status,
       binding,
       target,
       archiver,
       destination,
       log_sequence,
       error,
       valid_now
FROM   v$archive_dest
WHERE  status <> 'INACTIVE'
ORDER  BY dest_id;
```

Failed destinations:

```sql
SELECT dest_id, dest_name, status, error, destination
FROM   v$archive_dest
WHERE  status = 'ERROR'
OR     valid_now <> 'YES'
ORDER  BY dest_id;
```

#### E. Interpretation and Analysis

- `STATUS = 'ERROR'` means archiving to that destination failed; check `ERROR` and the alert log. A mandatory destination failure can stall log reuse.
- `BINDING = 'MANDATORY'` makes successful archival required; `OPTIONAL` destinations can fail without stopping the database (subject to `LOG_ARCHIVE_MIN_SUCCEED_DEST`).
- `VALID_NOW` explains why a destination is not usable (`WRONG VALID_TYPE`, `WRONG VALID_ROLE`, `INACTIVE`); compare with the database role.
- `TRANSMIT_MODE` affects commit latency in Data Guard: synchronous modes can increase `log file sync` waits.
- `APPLIED_SCN` on a standby helps assess apply progress; use `V$DATAGUARD_STATS` for lag.

#### F. Related Views

- `V$ARCHIVE_DEST_STATUS` — richer status including error/sequence/standby info.
- `V$ARCHIVED_LOG` — archived log records.
- `V$DATAGUARD_STATS` — apply/transport lag.
- `V$ARCHIVE_GAP` — gap detection.
- `V$LOG` — online log status.
- `V$REDO_DEST_RESP_HISTOGRAM` — destination response histogram (where available).

#### G. Limitations

- Configuration/status view; it does not prove that a destination is receiving data continuously. Check `APPLIED_SCN`/lag.
- `DESTINATION` semantics differ for local paths vs `SERVICE=` descriptors.
- Status values are transient during reconfiguration.
- `CON_ID` semantics in a CDB need care.

---

### 11.7 V$UNDOSTAT

#### A. Overview

- **Full name:** `V$UNDOSTAT`
- **Category:** Redo, undo, and transactions (undo statistics).
- **Purpose:** Undo usage and behavior in 10-minute intervals over the last four days (576 rows).
- **Type:** Dynamic performance view.
- **Scope:** Instance.
- **Currency:** Rolling interval history; the first row is the partial current interval.

#### B. What Information It Exposes

`V$UNDOSTAT` summarizes undo activity per interval:

- undo blocks consumed, transaction count;
- longest query length and SQL ID;
- maximum concurrent transactions;
- unexpired extent stealing/reuse counts;
- expired extent stealing/reuse counts;
- `ORA-01555` count (`SSOLDERRCNT`);
- no-space errors (`NOSPACEERRCNT`);
- active/unexpired/expired blocks;
- tuned undo retention.

It is the primary view for undo sizing and retention tuning.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `BEGIN_TIME` | `DATE` | date/time | Interval start | Time filter |
| `END_TIME` | `DATE` | date/time | Interval end | Time filter |
| `UNDOTSN` | `NUMBER` | — | Active undo tablespace ID | Undo tablespace |
| `UNDOBLKS` | `NUMBER` | blocks | Undo blocks consumed | Undo rate |
| `TXNCOUNT` | `NUMBER` | count | Transactions executed | Workload |
| `MAXQUERYLEN` | `NUMBER` | seconds | Longest query length | Retention requirement |
| `MAXQUERYID` | `VARCHAR2(13)` | — | Longest-running SQL ID | Attribution |
| `MAXCONCURRENCY` | `NUMBER` | count | Max concurrent transactions | Undo concurrency |
| `UNXPSTEALCNT` | `NUMBER` | count | Attempts to steal unexpired extents | Retention pressure |
| `UNXPBLKRELCNT` | `NUMBER` | blocks | Unexpired blocks removed for reuse | Retention pressure |
| `UNXPBLKREUCNT` | `NUMBER` | blocks | Unexpired blocks reused | Retention pressure |
| `EXPSTEALCNT` | `NUMBER` | count | Attempts to steal expired extents | Space pressure |
| `EXPBLKRELCNT` | `NUMBER` | blocks | Expired blocks stolen | Space pressure |
| `EXPBLKREUCNT` | `NUMBER` | blocks | Expired blocks reused | Space pressure |
| `SSOLDERRCNT` | `NUMBER` | count | `ORA-01555` occurrences | Snapshot-too-old errors |
| `NOSPACEERRCNT` | `NUMBER` | count | Undo space request failures | Undo exhaustion |
| `ACTIVEBLKS` | `NUMBER` | blocks | Active undo blocks at sample | Current undo |
| `UNEXPIREDBLKS` | `NUMBER` | blocks | Unexpired undo blocks | Retention |
| `EXPIREDBLKS` | `NUMBER` | blocks | Expired undo blocks | Reclaimable |
| `TUNED_UNDORETENTION` | `NUMBER` | seconds | Tuned undo retention | Recommended retention |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Undo behavior over the last 24 hours:

```sql
SELECT begin_time,
       end_time,
       undoblks,
       txncount,
       maxquerylen,
       maxqueryid,
       maxconcurrency,
       unxpstealcnt,
       ssolderrcnt,
       nospaceerrcnt,
       activeblks,
       unexpiredblks,
       expiredblks,
       tuned_undoretention
FROM   v$undostat
WHERE  begin_time > SYSDATE - 1
ORDER  BY begin_time DESC;
```

Intervals with undo errors:

```sql
SELECT begin_time, end_time, ssolderrcnt, nospaceerrcnt,
       maxquerylen, undoblks, tuned_undoretention
FROM   v$undostat
WHERE  ssolderrcnt > 0
OR     nospaceerrcnt > 0
ORDER  BY begin_time DESC;
```

Retention pressure indicators:

```sql
SELECT begin_time,
       maxquerylen,
       tuned_undoretention,
       unxpstealcnt,
       unxpblkreucnt,
       activeblks,
       unexpiredblks,
       expiredblks
FROM   v$undostat
WHERE  unxpstealcnt > 0
ORDER  BY begin_time DESC;
```

#### E. Interpretation and Analysis

- `SSOLDERRCNT > 0` means queries hit `ORA-01555`; increase undo tablespace/retention, shorten long queries, or reduce undo generation.
- `NOSPACEERRCNT > 0` means undo space could not be allocated; the undo tablespace is too small or growth is constrained.
- `UNXPSTEALCNT`/`UNXPBLKREUCNT` > 0 indicates unexpired undo was reused, a sign that retention is under pressure.
- `MAXQUERYLEN` is the longest query duration in the interval; `TUNED_UNDORETENTION` is the tuned retention needed to avoid `ORA-01555`. Compare them.
- `ACTIVEBLKS`/`UNEXPIREDBLKS`/`EXPIREDBLKS` show undo composition; active undo cannot be reused, unexpired is retained, expired is reclaimable.
- Undo tablespace sizing should account for peak concurrent DML and the longest query, not just average usage.
- The first row is the current partial interval; exclude it from interval-to-interval comparisons if needed.

#### F. Related Views

- `V$TRANSACTION` — active transaction undo usage.
- `V$ROLLSTAT` — undo segment statistics.
- `DBA_UNDO_EXTENTS` — undo extent status.
- `DBA_ROLLBACK_SEGS` — undo segment metadata.
- `DBA_TABLESPACES` — undo tablespace attributes/retention.
- `DBA_HIST_UNDOSTAT` — historical undo statistics (exempt from Diagnostics Pack per licensing guide).
- `V$TEMPSEG_USAGE` — temp usage (separate from undo).

#### G. Limitations

- Rolling 4-day window (576 × 10 minutes); older data disappears unless captured elsewhere.
- Summary per interval; does not identify every transaction.
- `TUNED_UNDORETENTION` is advisory and not meaningful on Active Data Guard standbys (per docs).
- Manual undo management returns `NULL` values; automatic undo management is required.
- Instance-local; use `GV$UNDOSTAT` for RAC.

---

### 11.8 V$ROLLSTAT

#### A. Overview

- **Full name:** `V$ROLLSTAT`
- **Category:** Redo, undo, and transactions (rollback/undo segments).
- **Purpose:** Statistics for online undo/rollback segments: size, extents, writes, transactions, waits, shrinks/wraps/extends, and status.
- **Type:** Dynamic performance view.
- **Scope:** Instance/undo segment.
- **Currency:** Cumulative for the segment.

#### B. What Information It Exposes

`V$ROLLSTAT` reports per undo segment:

- segment number, latch, extents, size;
- bytes written, active transactions;
- header gets/waits;
- optimal size, high-water size, shrinks, wraps, extends;
- average shrink/active size;
- status and current extent/block.

It is used for undo segment behavior and space management, though automatic undo management reduces the need for manual segment tuning.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `USN` | `NUMBER` | — | Undo segment number | Identity |
| `LATCH` | `NUMBER` | — | Latch for the segment | Internal |
| `EXTENTS` | `NUMBER` | count | Extents in the segment | Size/fragmentation |
| `RSSIZE` | `NUMBER` | bytes | Segment size | Capacity |
| `WRITES` | `NUMBER` | bytes | Bytes written | Undo generation |
| `XACTS` | `NUMBER` | count | Active transactions | Concurrency |
| `GETS` | `NUMBER` | count | Header gets | Activity |
| `WAITS` | `NUMBER` | count | Header waits | Contention |
| `OPTSIZE` | `NUMBER` | bytes | Optimal size | Tuning |
| `HWMSIZE` | `NUMBER` | bytes | High-water mark size | Peak |
| `SHRINKS` | `NUMBER` | count | Shrinks | Space management |
| `WRAPS` | `NUMBER` | count | Wraps | Reuse |
| `EXTENDS` | `NUMBER` | count | Extends | Growth |
| `AVESHRINK` | `NUMBER` | bytes | Average shrink size | Space behavior |
| `AVEACTIVE` | `NUMBER` | bytes | Average active extent size | Active usage |
| `STATUS` | `VARCHAR2(15)` | — | `ONLINE`, `PENDING OFFLINE`, `OFFLINE`, `FULL` | Availability |
| `CUREXT` | `NUMBER` | — | Current extent | Location |
| `CURBLK` | `NUMBER` | — | Current block | Location |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Undo segment status:

```sql
SELECT usn, status, extents, rssize, writes, xacts, waits,
       hwmsize, shrinks, wraps, extends
FROM   v$rollstat
ORDER  BY usn;
```

Segments with waits:

```sql
SELECT usn, status, gets, waits, xacts, rssize
FROM   v$rollstat
WHERE  waits > 0
ORDER  BY waits DESC;
```

Join to segment names:

```sql
SELECT r.usn,
       n.name,
       r.status,
       r.extents,
       r.rssize,
       r.xacts,
       r.waits
FROM   v$rollstat r
JOIN   v$rollname n ON n.usn = r.usn
ORDER  BY r.usn;
```

#### E. Interpretation and Analysis

- `STATUS = 'FULL'` can indicate the undo segment cannot extend; check undo tablespace free space/autoextend.
- `WAITS`/`GETS` indicate header contention; automatic undo management usually minimizes this, but high concurrency can still cause waits.
- `HWMSIZE`/`EXTENDS`/`SHRINKS` show growth/shrink behavior; frequent shrink/grow can waste I/O.
- `WRITES` is bytes written, not undo blocks; compare with `V$UNDOSTAT.UNDOBLKS`.
- `XACTS` shows active transactions per segment; a high value may indicate concurrency on a few segments.

#### F. Related Views

- `V$ROLLNAME` — segment name mapping.
- `DBA_ROLLBACK_SEGS` — undo segment metadata.
- `V$UNDOSTAT` — interval undo statistics.
- `DBA_UNDO_EXTENTS` — undo extent status.
- `V$TRANSACTION` — active transactions.
- `DBA_TABLESPACES` — undo tablespace.

#### G. Limitations

- Cumulative per segment; use deltas.
- Automatic undo management abstracts much of the manual tuning this view once supported.
- `RSSIZE` may differ slightly from `DBA_SEGMENTS.BYTES` (off by a block, per docs).
- Does not show the SQL causing undo generation; use `V$TRANSACTION`/`V$ACTIVE_SESSION_HISTORY`.
- Instance-local; use `GV$ROLLSTAT` for RAC.

---

### 11.9 V$TRANSACTION (cross-reference)

`V$TRANSACTION` is documented in Section 6.8. For undo analysis, the key columns are `XIDUSN`/`XIDSLOT`/`XIDSQN`, `STATUS`, `START_DATE`, `USED_UBLK`, `USED_UREC`, `SES_ADDR`, and `CON_ID`. Join to `V$SESSION` on `SADDR = SES_ADDR` and to `V$UNDOSTAT`/`DBA_UNDO_EXTENTS` for undo pressure context.

---

### 11.10 V$FAST_START_TRANSACTIONS

#### A. Overview

- **Full name:** `V$FAST_START_TRANSACTIONS`
- **Category:** Redo, undo, and transactions (recovery progress).
- **Purpose:** Progress of parallel transaction recovery after instance/crash recovery.
- **Type:** Dynamic performance view.
- **Scope:** Instance/recovery transaction.
- **Currency:** Current during recovery.

#### B. What Information It Exposes

During recovery, Oracle may recover transactions in parallel. This view shows:

- undo segment/slot/sequence;
- state (`TO BE RECOVERED`, `RECOVERED`, `RECOVERING`);
- undo blocks done/total;
- server process ID, CPU time;
- parent transaction info for PDML;
- transaction IDs;
- recovery server count.

It is used to monitor recovery progress and estimate completion. Serial recovery is not displayed.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `USN` | `NUMBER` | — | Undo segment number | Transaction identity |
| `SLT` | `NUMBER` | — | Slot | Transaction identity |
| `SEQ` | `NUMBER` | — | Sequence | Transaction identity |
| `STATE` | `VARCHAR2(16)` | — | `TO BE RECOVERED`, `RECOVERED`, `RECOVERING` | Progress state |
| `UNDOBLOCKSDONE` | `NUMBER` | blocks | Undo blocks completed | Progress |
| `UNDOBLOCKSTOTAL` | `NUMBER` | blocks | Total undo blocks | Progress denominator |
| `PID` | `NUMBER` | — | Server process ID | Recovery worker |
| `CPUTIME` | `NUMBER` | seconds | Recovery CPU time | Cost |
| `PARENTUSN` | `NUMBER` | — | Parent undo segment (PDML) | Parallel transaction |
| `PARENTSLT` | `NUMBER` | — | Parent slot | Parallel transaction |
| `PARENTSEQ` | `NUMBER` | — | Parent sequence | Parallel transaction |
| `XID` | `RAW(8)` | — | Transaction ID | Identity |
| `PXID` | `RAW(8)` | — | Parent transaction ID | Parallel transaction |
| `RCVSERVERS` | `NUMBER` | count | Recovery servers used | Parallelism |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Recovery progress:

```sql
SELECT usn, slt, seq, state,
       undoblocksdone,
       undoblockstotal,
       ROUND(100 * undoblocksdone / NULLIF(undoblockstotal, 0), 1) AS pct_done,
       pid,
       cputime,
       rcservers
FROM   v$fast_start_transactions
ORDER  BY usn, slt, seq;
```

Transactions still to recover:

```sql
SELECT usn, slt, seq, state, undoblocksdone, undoblockstotal
FROM   v$fast_start_transactions
WHERE  state <> 'RECOVERED'
ORDER  BY undoblockstotal DESC;
```

#### E. Interpretation and Analysis

- `UNDOBLOCKSDONE/UNDOBLOCKSTOTAL` is the recovery progress fraction.
- `STATE = 'RECOVERING'` is active; `TO BE RECOVERED` is queued; `RECOVERED` is complete.
- `RCVSERVERS` indicates parallel recovery; more servers can speed recovery but consume resources.
- A stuck recovery may indicate a corrupt undo block or I/O problem; check the alert log and `V$RECOVERY_PROGRESS`.

#### F. Related Views

- `V$FAST_START_SERVERS` — recovery servers (where available).
- `V$RECOVERY_PROGRESS` — overall recovery progress.
- `V$INSTANCE_RECOVERY` — recovery-related instance parameters/estimates.
- `V$TRANSACTION` — active transactions.
- `V$UNDOSTAT` — undo statistics.

#### G. Limitations

- Only parallel recovery is displayed; serial recovery is not.
- Available primarily during recovery; may be empty in normal operation.
- Progress estimates can be inaccurate.
- Instance-local; use `GV$FAST_START_TRANSACTIONS` for RAC.

---

### 11.11 V$ARCHIVE_DEST_STATUS (additional)

#### A. Overview

- **Full name:** `V$ARCHIVE_DEST_STATUS`
- **Category:** Redo, undo, and transactions (archive destination health).
- **Purpose:** Detailed status of archive destinations, including errors, sequences, standby apply progress, and configuration.
- **Type:** Dynamic performance view.
- **Scope:** Instance/database.
- **Currency:** Current.

#### B. What Information It Exposes

This view supplements `V$ARCHIVE_DEST` with runtime detail:

- destination status/type/mode;
- database mode/recovery mode/protection mode;
- destination path;
- standby redo log file/sequence;
- archived/applied thread and sequence;
- error text;
- whether the destination is active.

It is the best single view for Data Guard archive health.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `DEST_ID` | `NUMBER` | — | Destination ID | Identity |
| `DEST_NAME` | `VARCHAR2(256)` | — | Destination name | Identity |
| `STATUS` | `VARCHAR2(9)` | — | Destination status | Health |
| `TYPE` | `VARCHAR2(9)` | — | Destination type | `LOCAL`/`PHYSICAL`/`LOGICAL` |
| `DATABASE_MODE` | `VARCHAR2(14)` | — | Database mode | Primary/standby |
| `RECOVERY_MODE` | `VARCHAR2(18)` | — | Recovery mode | Managed recovery state |
| `PROTECTION_MODE` | `VARCHAR2(20)` | — | Protection mode | Data Guard |
| `DESTINATION` | `VARCHAR2(256)` | — | Destination path/service | Location |
| `STANDBY_LOGFILE` | `VARCHAR2(513)` | — | Standby redo log file | Standby config |
| `ARCHIVED_THREAD#` | `NUMBER` | — | Archived thread | Progress |
| `ARCHIVED_SEQ#` | `NUMBER` | — | Archived sequence | Progress |
| `APPLIED_THREAD#` | `NUMBER` | — | Applied thread | Apply progress |
| `APPLIED_SEQ#` | `NUMBER` | — | Applied sequence | Apply progress |
| `ERROR` | `VARCHAR2(256)` | — | Error text | Failure reason |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Archive destination health:

```sql
SELECT dest_id,
       dest_name,
       status,
       type,
       database_mode,
       recovery_mode,
       protection_mode,
       destination,
       archived_thread#,
       archived_seq#,
       applied_thread#,
       applied_seq#,
       error
FROM   v$archive_dest_status
ORDER  BY dest_id;
```

Destinations with errors:

```sql
SELECT dest_id, dest_name, status, error, destination
FROM   v$archive_dest_status
WHERE  status <> 'VALID'
OR     error IS NOT NULL
ORDER  BY dest_id;
```

#### E. Interpretation and Analysis

- `STATUS`/`ERROR` identify failing destinations; a mandatory destination failure can stall archiving.
- `RECOVERY_MODE` indicates whether managed recovery is running on a standby.
- `ARCHIVED_SEQ#`/`APPLIED_SEQ#` show transport/apply progress; compare with the primary's current sequence for lag.
- `PROTECTION_MODE`/`DATABASE_MODE` confirm the Data Guard configuration.
- `STANDBY_LOGFILE` helps verify standby redo log configuration.

#### F. Related Views

- `V$ARCHIVE_DEST` — configuration/status.
- `V$ARCHIVED_LOG` — archived records.
- `V$DATAGUARD_STATS` — lag metrics.
- `V$ARCHIVE_GAP` — gaps.
- `V$LOGSTDBY_STATS` — logical standby stats.

#### G. Limitations

- Status/columns can vary by release and Data Guard configuration.
- It does not replace alert-log/Data Guard broker diagnostics for complex failures.
- `ERROR` may be truncated.
- Instance-local; use `GV$ARCHIVE_DEST_STATUS` for RAC.

---

## 12. Wait Events and Contention Views

This section covers the views that answer: *What are sessions waiting on right now, what did they wait on recently, and which latches/mutexes/enqueues are contended?*

### 12.1 V$EVENT_NAME (cross-reference)

`V$EVENT_NAME` is documented in Section 5.6. It is the catalog of wait events and the source for decoding `P1`/`P2`/`P3` parameters in the views below.

### 12.2 V$SYSTEM_EVENT (cross-reference)

`V$SYSTEM_EVENT` is documented in Section 5.4. It provides instance-wide cumulative wait totals.

### 12.3 V$SESSION_EVENT (cross-reference)

`V$SESSION_EVENT` is documented in Section 5.5. It provides session-level cumulative wait totals.

### 12.4 V$SESSION_WAIT

#### A. Overview

- **Full name:** `V$SESSION_WAIT`
- **Category:** Wait events and contention.
- **Purpose:** The current wait (or the most recent wait) for each session, with event, parameters, state, and timing.
- **Type:** Dynamic performance view.
- **Scope:** Session.
- **Currency:** Current.

#### B. What Information It Exposes

`V$SESSION_WAIT` is the detailed current-wait view. For each session it reports:

- `SEQ#` (wait sequence), `EVENT`, `WAIT_CLASS`;
- `P1`/`P2`/`P3` and their text descriptions;
- `STATE` (`WAITING`, `WAITED UNKNOWN TIME`, `WAITED SHORT TIME`, `WAITED KNOWN TIME`);
- `WAIT_TIME_MICRO`, `TIME_REMAINING_MICRO`, `TIME_SINCE_LAST_WAIT_MICRO`;
- deprecated `WAIT_TIME`/`SECONDS_IN_WAIT` for compatibility.

It is nearly the same information as the wait columns in `V$SESSION`, but focused and easier to query for current waits.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SID` | `NUMBER` | — | Session ID | Join to `V$SESSION.SID` |
| `SEQ#` | `NUMBER` | — | Wait sequence | Increments per wait |
| `EVENT` | `VARCHAR2(64)` | — | Current/last event | `NULL`/non-wait event when on CPU |
| `WAIT_CLASS_ID` | `NUMBER` | — | Wait class ID | Join key |
| `WAIT_CLASS#` | `NUMBER` | — | Wait class number | Internal |
| `WAIT_CLASS` | `VARCHAR2(64)` | — | Wait class | Exclude `Idle` |
| `STATE` | `VARCHAR2(19)` | — | Wait state | `WAITING`, `WAITED SHORT TIME`, `WAITED UNKNOWN TIME`, `WAITED KNOWN TIME` |
| `P1TEXT`/`P2TEXT`/`P3TEXT` | `VARCHAR2(64)` | — | Parameter descriptions | Decode `P1`/`P2`/`P3` |
| `P1`/`P2`/`P3` | `NUMBER` | — | Wait parameters | Event-specific |
| `P1RAW`/`P2RAW`/`P3RAW` | `RAW(8)` | — | Hex parameter values | Low-level diagnosis |
| `WAIT_TIME_MICRO` | `NUMBER` | microseconds | Time in current/last wait | Precision timing |
| `TIME_REMAINING_MICRO` | `NUMBER` | microseconds | Remaining wait time | `>0` remaining, `0` timed out, `-1` indefinite, `NULL` not waiting |
| `TIME_SINCE_LAST_WAIT_MICRO` | `NUMBER` | microseconds | Time since last wait ended | Recent context |
| `WAIT_TIME` | `NUMBER` | hundredths of a second | Deprecated time field | `0` currently waiting; `>0` last wait; `-1` <0.01s; `-2` timing off |
| `SECONDS_IN_WAIT` | `NUMBER` | seconds | Deprecated wait duration | Use microsecond columns |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Current waits for active sessions:

```sql
SELECT w.sid,
       s.serial#,
       s.username,
       w.event,
       w.wait_class,
       w.state,
       ROUND(w.wait_time_micro / 1000, 1) AS wait_ms,
       w.time_remaining_micro,
       w.p1text, w.p1, w.p2text, w.p2, w.p3text, w.p3,
       s.sql_id,
       s.blocking_session
FROM   v$session_wait w
JOIN   v$session s ON s.sid = w.sid
WHERE  s.status = 'ACTIVE'
AND    s.type = 'USER'
AND    w.wait_class <> 'Idle'
ORDER  BY w.wait_time_micro DESC;
```

Wait parameters for a specific event:

```sql
SELECT w.sid,
       w.event,
       w.p1text, w.p1,
       w.p2text, w.p2,
       w.p3text, w.p3
FROM   v$session_wait w
WHERE  w.event = 'db file sequential read';
```

#### E. Interpretation and Analysis

- `STATE = 'WAITING'` means the session is currently waiting; `WAITED SHORT TIME`/`WAITED UNKNOWN TIME` indicate it just finished a wait.
- `TIME_REMAINING_MICRO` semantics: `>0` remaining wait, `0` timed out, `-1` indefinite, `NULL` not waiting. Use it to distinguish timeouts from ongoing waits.
- Decode parameters with `P1TEXT`/`P2TEXT`/`P3TEXT` or `V$EVENT_NAME`. For `db file sequential read`, `P1` is file number and `P2` is block number; join `P1` to `V$DATAFILE.FILE#`.
- `IGNORE` idle waits; they are not contention.
- Current wait is a snapshot; for trend/history, use `V$SESSION_WAIT_HISTORY` or ASH.
- A session may show an event even when it is on CPU (last wait), so check `STATE`/`WAIT_CLASS`.

#### F. Related Views

- `V$SESSION` — session identity/status, including wait columns.
- `V$SESSION_EVENT` — cumulative event totals.
- `V$SESSION_WAIT_HISTORY` — last ten waits.
- `V$EVENT_NAME` — parameter descriptions.
- `V$ACTIVE_SESSION_HISTORY` — sampled history.
- `V$SESSION_WAIT_CLASS` — session wait-class totals.

#### G. Limitations

- Current/last wait only; no history.
- `WAIT_TIME`/`SECONDS_IN_WAIT` deprecated; use `WAIT_TIME_MICRO`/`STATE`.
- Timing may be unavailable/zero if timing is disabled.
- It does not attribute the wait to a SQL plan line; use ASH/SQL Monitor.
- Instance-local; use `GV$SESSION_WAIT` for RAC.

---

### 12.5 V$SESSION_WAIT_HISTORY

#### A. Overview

- **Full name:** `V$SESSION_WAIT_HISTORY`
- **Category:** Wait events and contention.
- **Purpose:** The last ten wait events for each active session.
- **Type:** Dynamic performance view.
- **Scope:** Session.
- **Currency:** Recent history; per-session ring buffer.

#### B. What Information It Exposes

For each session, this view keeps up to ten recent waits with:

- sequence (`SEQ# = 1` is the most recent);
- event number/name;
- `WAIT_TIME` (hundredths) and `WAIT_TIME_MICRO` (microseconds);
- `TIME_SINCE_LAST_WAIT_MICRO`;
- wait parameters (`P1`/`P2`/`P3` and texts).

It is useful for a quick "what has this session been waiting on?" without ASH sampling.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SID` | `NUMBER` | — | Session ID | Join to `V$SESSION.SID` |
| `SEQ#` | `NUMBER` | — | Wait sequence; `1` = most recent | Ordering |
| `EVENT#` | `NUMBER` | — | Event number | Internal |
| `EVENT` | `VARCHAR2(64)` | — | Event name | Wait type |
| `WAIT_TIME` | `NUMBER` | hundredths of a second | Wait time | Legacy |
| `WAIT_TIME_MICRO` | `NUMBER` | microseconds | Wait time | Precision |
| `TIME_SINCE_LAST_WAIT_MICRO` | `NUMBER` | microseconds | Time since previous wait ended | Recent context |
| `P1TEXT`/`P2TEXT`/`P3TEXT` | `VARCHAR2(64)` | — | Parameter descriptions | Decode |
| `P1`/`P2`/`P3` | `NUMBER` | — | Parameters | Event-specific |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Recent waits for one session:

```sql
SELECT seq#,
       event,
       ROUND(wait_time_micro / 1000, 2) AS wait_ms,
       time_since_last_wait_micro,
       p1text, p1, p2text, p2, p3text, p3
FROM   v$session_wait_history
WHERE  sid = :sid
ORDER  BY seq#;
```

Recent waits across active sessions:

```sql
SELECT h.sid,
       s.username,
       h.seq#,
       h.event,
       ROUND(h.wait_time_micro / 1000, 2) AS wait_ms
FROM   v$session_wait_history h
JOIN   v$session s ON s.sid = h.sid
WHERE  s.status = 'ACTIVE'
AND    s.type = 'USER'
ORDER  BY h.sid, h.seq#;
```

#### E. Interpretation and Analysis

- `SEQ# = 1` is the most recent wait; higher numbers are older.
- A session cycling through the same few events suggests a repeated pattern (for example, sequential reads followed by commits).
- `WAIT_TIME_MICRO` is more precise than `WAIT_TIME`.
- The buffer holds only ten waits; a session doing many short waits may show a truncated view.

#### F. Related Views

- `V$SESSION_WAIT` — current wait.
- `V$SESSION_EVENT` — cumulative totals.
- `V$SESSION` — session identity.
- `V$ACTIVE_SESSION_HISTORY` — longer sampled history.
- `V$EVENT_NAME` — event parameters.

#### G. Limitations

- Only last ten waits.
- Active sessions only; idle sessions may not have recent entries.
- No SQL/plan attribution.
- Values may be overwritten quickly.
- Instance-local; use `GV$SESSION_WAIT_HISTORY` for RAC.

---

### 12.6 V$ACTIVE_SESSION_HISTORY

#### A. Overview

- **Full name:** `V$ACTIVE_SESSION_HISTORY` (ASH)
- **Category:** Wait events and contention (sampled active-session history).
- **Purpose:** Samples of active sessions, approximately once per second, recording what each active session was doing (wait event, SQL, blocking, module/action, resource usage).
- **Type:** Dynamic performance view over an in-memory rolling buffer.
- **Scope:** Session sample; instance-local (GV$ for RAC).
- **Currency:** Recent history; older samples are flushed to AWR (`DBA_HIST_ACTIVE_SESS_HISTORY`).

**Licensing:** ASH is part of Oracle **Diagnostics Pack**. `V$ACTIVE_SESSION_HISTORY` and its underlying `X$ASH` are explicitly listed as Diagnostics Pack functionality. See Section 18.

#### B. What Information It Exposes

ASH is the most important diagnostic view for "why was the database slow at 10:15?" Each row records an active session at a sample:

- sample identity/time (`SAMPLE_ID`, `SAMPLE_TIME`);
- session identity (`SESSION_ID`, `SESSION_SERIAL#`, `USER_ID`, `SESSION_TYPE`);
- SQL (`SQL_ID`, `SQL_CHILD_NUMBER`, `SQL_OPNAME`, `SQL_PLAN_HASH_VALUE`, `SQL_EXEC_ID`);
- wait (`EVENT`, `WAIT_CLASS`, `SESSION_STATE`, `TIME_WAITED`, parameters);
- blocking (`BLOCKING_SESSION`, `BLOCKING_SESSION_STATUS`, `BLOCKING_INST_ID`);
- application attribution (`MODULE`, `ACTION`, `PROGRAM`, `MACHINE`, `SERVICE_HASH`, `CLIENT_ID`);
- resource usage (`PGA_ALLOCATED`, `TEMP_SPACE_ALLOCATED`);
- flags such as `IS_AWR_SAMPLE`, `IN_PARSE`, `IN_SQL_EXECUTION`, `IN_PLSQL_EXECUTION`.

A session is sampled if it is **active**—on CPU or waiting on a non-idle event. Idle sessions are not sampled. Sample counts therefore approximate the distribution of active-session time, not wall-clock time.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SAMPLE_ID` | `NUMBER` | — | Sample identifier | Identity |
| `SAMPLE_TIME` | `TIMESTAMP(3)` | date/time | Sample time | Time filter |
| `SAMPLE_TIME_UTC` | `TIMESTAMP(3)` | date/time | UTC sample time | Global correlation |
| `SESSION_ID` | `NUMBER` | — | Session ID | Joins to `V$SESSION.SID` |
| `SESSION_SERIAL#` | `NUMBER` | — | Session serial number | Session identity |
| `SESSION_TYPE` | `VARCHAR2(10)` | — | `FOREGROUND`/`BACKGROUND` | Workload separation |
| `USER_ID` | `NUMBER` | — | Oracle user ID | Joins to `DBA_USERS.USER_ID` |
| `SQL_ID` | `VARCHAR2(13)` | — | SQL identifier | Join to `V$SQL`/AWR |
| `SQL_CHILD_NUMBER` | `NUMBER` | — | Child cursor | Plan identity |
| `SQL_OPCODE` | `NUMBER` | — | SQL operation code | Command type |
| `SQL_OPNAME` | `VARCHAR2(64)` | — | SQL operation name | Command type |
| `SQL_PLAN_HASH_VALUE` | `NUMBER` | — | Plan hash | Plan identity |
| `SQL_EXEC_ID` | `NUMBER` | — | Execution ID | Join to SQL Monitor |
| `EVENT` | `VARCHAR2(64)` | — | Wait event | `NULL` when on CPU |
| `WAIT_CLASS` | `VARCHAR2(64)` | — | Wait class | Grouping |
| `SESSION_STATE` | `VARCHAR2(7)` | — | `WAITING`/`ON CPU` | CPU vs wait |
| `TIME_WAITED` | `NUMBER` | microseconds | Time waited for the event | Duration |
| `WAIT_TIME` | `NUMBER` | — | Wait time field | Use cautiously |
| `BLOCKING_SESSION_STATUS` | `VARCHAR2(11)` | — | `VALID`, `NO HOLDER`, `GLOBAL`, `NOT IN WAIT`, `UNKNOWN` | Blocker usability |
| `BLOCKING_SESSION` | `NUMBER` | — | Blocking session ID | Same-instance blocker |
| `BLOCKING_SESSION_SERIAL#` | `NUMBER` | — | Blocker serial number | Blocker identity |
| `BLOCKING_INST_ID` | `NUMBER` | — | Blocker instance | RAC |
| `MODULE` | `VARCHAR2(64)` | — | Module | Application attribution |
| `ACTION` | `VARCHAR2(64)` | — | Action | Application attribution |
| `PROGRAM` | `VARCHAR2(48)` | — | Program | Attribution |
| `MACHINE` | `VARCHAR2(64)` | — | Client machine | Attribution |
| `PGA_ALLOCATED` | `NUMBER` | bytes | PGA allocated at sample | Memory attribution |
| `TEMP_SPACE_ALLOCATED` | `NUMBER` | bytes | Temp space at sample | Temp attribution |
| `IS_AWR_SAMPLE` | `VARCHAR2(1)` | — | `Y`/`N` | Will be/is in AWR |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Top wait classes/events in the last ten minutes:

```sql
SELECT NVL(wait_class, 'CPU') AS wait_class,
       COUNT(*) AS samples
FROM   v$active_session_history
WHERE  sample_time > SYSTIMESTAMP - INTERVAL '10' MINUTE
GROUP  BY NVL(wait_class, 'CPU')
ORDER  BY samples DESC;
```

Top SQL by sampled activity:

```sql
SELECT sql_id,
       COUNT(*) AS samples
FROM   v$active_session_history
WHERE  sample_time > SYSTIMESTAMP - INTERVAL '10' MINUTE
AND    session_type = 'FOREGROUND'
AND    sql_id IS NOT NULL
GROUP  BY sql_id
ORDER  BY samples DESC
FETCH FIRST 20 ROWS ONLY;
```

Activity by module/action:

```sql
SELECT NVL(module, '(none)') AS module,
       NVL(action, '(none)') AS action,
       COUNT(*) AS samples
FROM   v$active_session_history
WHERE  sample_time > SYSTIMESTAMP - INTERVAL '30' MINUTE
AND    session_type = 'FOREGROUND'
GROUP  BY NVL(module, '(none)'), NVL(action, '(none)')
ORDER  BY samples DESC
FETCH FIRST 20 ROWS ONLY;
```

Blocking samples:

```sql
SELECT blocking_session,
       blocking_session_serial#,
       COUNT(*) AS samples
FROM   v$active_session_history
WHERE  sample_time > SYSTIMESTAMP - INTERVAL '30' MINUTE
AND    blocking_session IS NOT NULL
GROUP  BY blocking_session, blocking_session_serial#
ORDER  BY samples DESC;
```

Timeline of active sessions by wait class:

```sql
SELECT TRUNC(sample_time, 'MI') AS minute,
       NVL(wait_class, 'CPU') AS wait_class,
       COUNT(*) AS samples
FROM   v$active_session_history
WHERE  sample_time > SYSTIMESTAMP - INTERVAL '1' HOUR
GROUP  BY TRUNC(sample_time, 'MI'), NVL(wait_class, 'CPU')
ORDER  BY minute, samples DESC;
```

#### E. Interpretation and Analysis

- Counts are **samples**, approximately one per active session per second. A count of 600 samples in a 10-minute window approximates 600 active-session-seconds (about 1 average active session). Do not treat counts as exact seconds across all conditions.
- `SESSION_STATE = 'ON CPU'` samples have `EVENT = NULL`; treat `NVL(wait_class,'CPU')` as CPU when grouping.
- A wait class dominating the samples is the first diagnostic lead; drill into `EVENT`, then `SQL_ID`, `MODULE`, `MACHINE`, and `BLOCKING_SESSION`.
- Top SQL by samples is not the same as top SQL by elapsed time; ASH measures where active sessions were sampled, which weights long-running/concurrent activity.
- `TIME_WAITED` is microseconds and may be zero/NULL depending on sample position; sample counts are usually more robust for distribution.
- `BLOCKING_SESSION` is populated only for same-instance enqueue/buffer-busy waits; `GLOBAL` means another RAC instance.
- `IS_AWR_SAMPLE = 'Y'` indicates the sample is (or will be) in AWR; in-memory ASH covers a shorter window than AWR.
- ASH is ideal for "what happened at time T"; `V$SYSTEM_EVENT` is cumulative and cannot answer that.

#### F. Related Views

- `DBA_HIST_ACTIVE_SESS_HISTORY` — persistent ASH in AWR.
- `DBA_HIST_ASH_SNAPSHOT` — ASH snapshot helper view.
- `V$SESSION` — current session detail.
- `V$SESSION_WAIT` — current wait.
- `V$SQL` / `V$SQLSTATS` — SQL detail.
- `V$EVENT_NAME` — event parameters.
- `V$ACTIVE_SESSION_HISTORY` is also available as `GV$ACTIVE_SESSION_HISTORY` for RAC.

#### G. Limitations

- **Diagnostics Pack license required.**
- In-memory ASH is a rolling buffer; retention depends on activity and release (commonly on the order of the last 30 minutes). Historical ASH depends on AWR retention.
- Only active sessions are sampled; idle sessions are invisible.
- Sample-based estimates have statistical error, especially for short windows.
- Not all background activity is captured with the same granularity.
- `SESSION_ID` is not `SID`; join to `V$SESSION.SID` and use `SESSION_SERIAL#` for identity.
- Instance-local; use `GV$ACTIVE_SESSION_HISTORY` for cluster-wide analysis.

---

### 12.7 V$SYSTEM_WAIT_CLASS (cross-reference)

Documented in Section 5.9.

### 12.8 V$SESSION_WAIT_CLASS (cross-reference)

Documented in Section 5.10.

### 12.9 V$LATCH

#### A. Overview

- **Full name:** `V$LATCH`
- **Category:** Wait events and contention (latches).
- **Purpose:** Aggregate latch statistics by latch name, including gets, misses, sleeps, spin gets, immediate gets/misses, and wait time.
- **Type:** Dynamic performance view.
- **Scope:** Instance/latch name.
- **Currency:** Cumulative since instance startup.

#### B. What Information It Exposes

Latches are lightweight serialization mechanisms protecting shared-memory structures. `V$LATCH` aggregates parent and child latches by name and reports:

- `GETS` (willing-to-wait requests);
- `MISSES` (requests that had to wait);
- `SLEEPS` (requests that caused a sleep);
- `SPIN_GETS` (requests that succeeded while spinning);
- `IMMEDIATE_GETS`/`IMMEDIATE_MISSES` (no-wait mode);
- `WAIT_TIME` (microseconds).

It is used to identify latch contention hotspots. `V$LATCH_CHILDREN` breaks a parent latch into children; `V$LATCH_MISSES` shows the code locations where misses occur.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `NAME` | `VARCHAR2(64)` | — | Latch name | Grouping key |
| `LATCH#` | `NUMBER` | — | Latch number | Identity |
| `LEVEL#` | `NUMBER` | — | Latch level | Internal |
| `ADDR` | `RAW(4\|8)` | — | Latch address | Internal |
| `HASH` | `NUMBER` | — | Latch hash | Internal |
| `GETS` | `NUMBER` | count | Willing-to-wait requests | Activity |
| `MISSES` | `NUMBER` | count | Requests that had to wait | Contention |
| `SLEEPS` | `NUMBER` | count | Requests that slept | Contention |
| `SPIN_GETS` | `NUMBER` | count | Requests that succeeded while spinning | Spin efficiency |
| `IMMEDIATE_GETS` | `NUMBER` | count | No-wait requests | Activity |
| `IMMEDIATE_MISSES` | `NUMBER` | count | No-wait failures | Contention |
| `WAIT_TIME` | `NUMBER` | microseconds | Elapsed wait time | Impact |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

> Some legacy columns (`WAITERS_WOKEN`, `WAITS_HOLDING_LATCH`, `SLEEP[1..11]`) are deprecated and report 0; use `V$EVENT_HISTOGRAM` for latch wait distribution.

#### D. Example SQL Queries

Latches with the most misses:

```sql
SELECT name,
       gets,
       misses,
       ROUND(100 * misses / NULLIF(gets, 0), 3) AS miss_pct,
       sleeps,
       spin_gets,
       immediate_gets,
       immediate_misses,
       ROUND(wait_time / 1000, 1) AS wait_ms
FROM   v$latch
WHERE  gets > 0
ORDER  BY misses DESC
FETCH FIRST 20 ROWS ONLY;
```

Latches with the most wait time:

```sql
SELECT name, gets, misses, sleeps,
       ROUND(wait_time / 1000000, 2) AS wait_seconds
FROM   v$latch
WHERE  wait_time > 0
ORDER  BY wait_time DESC
FETCH FIRST 20 ROWS ONLY;
```

#### E. Interpretation and Analysis

- `MISSES/GETS` and `SLEEPS/MISSES` indicate contention severity. A high miss ratio with many sleeps is more serious than a high ratio with successful spins.
- `SPIN_GETS/MISSES` shows spin effectiveness; a low ratio means sessions often sleep.
- `IMMEDIATE_MISSES` can matter for no-wait latch paths; compare with `IMMEDIATE_GETS`.
- Latch contention is often a symptom of shared-pool/library-cache pressure, heavy concurrency, or a hot object; correlate with `V$LIBRARYCACHE`, `V$SQL`, and ASH.
- Latch waits are usually short; high total wait time across many sessions can still matter.
- Do not tune latches directly; address the underlying concurrency or memory pressure.

#### F. Related Views

- `V$LATCH_CHILDREN` — per-child latch detail.
- `V$LATCH_PARENT` — parent latch detail (where available).
- `V$LATCH_MISSES` — miss locations.
- `V$LATCHHOLDER` — current latch holders (where available).
- `V$EVENT_HISTOGRAM` — `latch free`/`latch:%` distribution.
- `V$SYSTEM_EVENT` — latch wait totals.
- `V$LIBRARYCACHE` — library cache pressure.

#### G. Limitations

- Cumulative since startup; use deltas.
- Aggregated by name; child-level hotspots are hidden (use `V$LATCH_CHILDREN`).
- Some columns are deprecated/zero.
- Latch contention is a symptom, not a root cause.
- Instance-local; use `GV$LATCH` for RAC.

---

### 12.10 V$LATCH_CHILDREN

#### A. Overview

- **Full name:** `V$LATCH_CHILDREN`
- **Category:** Wait events and contention (child latches).
- **Purpose:** Per-child latch statistics for parent latches that have children.
- **Type:** Dynamic performance view.
- **Scope:** Instance/child latch.
- **Currency:** Cumulative since instance startup.

#### B. What Information It Exposes

Many latches are split into child latches to reduce contention. `V$LATCH_CHILDREN` shows each child separately:

- parent/child identity (`LATCH#`, `CHILD#`, `NAME`);
- gets, misses, sleeps, spin gets, immediate gets/misses;
- wait time.

It is used when `V$LATCH` shows a hot parent but you need to know whether one child is disproportionately hot.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `ADDR` | `RAW(4\|8)` | — | Child latch address | Identity |
| `LATCH#` | `NUMBER` | — | Parent latch number | Grouping |
| `CHILD#` | `NUMBER` | — | Child number | Identity |
| `NAME` | `VARCHAR2(64)` | — | Latch name | Grouping |
| `GETS` | `NUMBER` | count | Willing-to-wait requests | Activity |
| `MISSES` | `NUMBER` | count | Requests that had to wait | Contention |
| `SLEEPS` | `NUMBER` | count | Requests that slept | Contention |
| `SPIN_GETS` | `NUMBER` | count | Successful spins | Spin efficiency |
| `IMMEDIATE_GETS` | `NUMBER` | count | No-wait requests | Activity |
| `IMMEDIATE_MISSES` | `NUMBER` | count | No-wait failures | Contention |
| `WAIT_TIME` | `NUMBER` | microseconds | Wait time | Impact |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Hottest child latches:

```sql
SELECT name,
       child#,
       gets,
       misses,
       sleeps,
       spin_gets,
       ROUND(wait_time / 1000, 1) AS wait_ms
FROM   v$latch_children
WHERE  gets > 0
ORDER  BY misses DESC
FETCH FIRST 20 ROWS ONLY;
```

Children of a specific latch:

```sql
SELECT name, child#, gets, misses, sleeps, spin_gets, immediate_misses
FROM   v$latch_children
WHERE  name = :latch_name
ORDER  BY child#;
```

#### E. Interpretation and Analysis

- If one child has most of the misses, the contention is localized; if all children are hot, the parent-level demand is high.
- Child latch skew can result from hash distribution or hot buffers; `V$LATCH_MISSES` can show the code path.
- Use deltas; cumulative values on a long-running instance are dominated by history.

#### F. Related Views

- `V$LATCH` — parent/aggregate.
- `V$LATCH_MISSES` — miss locations.
- `V$LATCH_PARENT` — parent detail.
- `V$EVENT_HISTOGRAM` — wait distribution.

#### G. Limitations

- Only latches with children appear.
- Cumulative; use deltas.
- Child numbering and names vary by release.
- It does not identify the SQL/object causing contention.
- Instance-local; use `GV$LATCH_CHILDREN` for RAC.

---

### 12.11 V$LATCH_MISSES

#### A. Overview

- **Full name:** `V$LATCH_MISSES`
- **Category:** Wait events and contention (latch miss locations).
- **Purpose:** Statistics about missed latch acquisition attempts, grouped by latch and code location.
- **Type:** Dynamic performance view.
- **Scope:** Instance/latch/location.
- **Currency:** Cumulative since instance startup.

#### B. What Information It Exposes

`V$LATCH_MISSES` shows where in the Oracle kernel latch misses occur:

- parent latch name;
- obsolete `WHERE` (same as `LOCATION`);
- no-wait failure count (`NWFAIL_COUNT`);
- sleep count (`SLEEP_COUNT`);
- waiter sleep count (`WTR_SLP_COUNT`);
- long-hold count (`LONGHOLD_COUNT`);
- code location (`LOCATION`).

It is primarily useful for Oracle support/advanced diagnosis: the location identifies the internal code path, not an application object.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `PARENT_NAME` | `VARCHAR2(64)` | — | Parent latch name | Grouping |
| `WHERE` | `VARCHAR2(80)` | — | Obsolete; equals `LOCATION` | Compatibility |
| `NWFAIL_COUNT` | `NUMBER` | count | No-wait failures | Contention |
| `SLEEP_COUNT` | `NUMBER` | count | Acquisition attempts that slept | Contention |
| `WTR_SLP_COUNT` | `NUMBER` | count | Waiter sleeps | Contention |
| `LONGHOLD_COUNT` | `NUMBER` | count | Long-hold occurrences | Holder behavior |
| `LOCATION` | `VARCHAR2(80)` | — | Code location | Kernel path |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Top latch miss locations:

```sql
SELECT parent_name,
       location,
       nwfail_count,
       sleep_count,
       wtr_slp_count,
       longhold_count
FROM   v$latch_misses
ORDER  BY sleep_count DESC
FETCH FIRST 20 ROWS ONLY;
```

Miss locations for a specific latch:

```sql
SELECT location, nwfail_count, sleep_count, wtr_slp_count, longhold_count
FROM   v$latch_misses
WHERE  parent_name = :latch_name
ORDER  BY sleep_count DESC;
```

#### E. Interpretation and Analysis

- High `SLEEP_COUNT` at a location indicates the code path where waiters sleep; high `LONGHOLD_COUNT` suggests a holder keeping the latch too long.
- The `LOCATION` string is an internal code identifier; actionable tuning usually comes from the broader latch/library-cache context, not from the string itself.
- Correlate with `V$LATCH`/`V$LATCH_CHILDREN` and ASH; latch misses are symptoms.

#### F. Related Views

- `V$LATCH` / `V$LATCH_CHILDREN` — aggregate/child stats.
- `V$LATCHHOLDER` — current holders (where available).
- `V$EVENT_HISTOGRAM` — latch wait distribution.
- `V$SYSTEM_EVENT` — latch wait totals.

#### G. Limitations

- Cumulative; use deltas.
- `WHERE` is obsolete; use `LOCATION`.
- Code locations are internal and version-specific.
- It does not attribute contention to SQL/objects.
- Instance-local; use `GV$LATCH_MISSES` for RAC.

---

### 12.12 V$MUTEX_SLEEP

#### A. Overview

- **Full name:** `V$MUTEX_SLEEP`
- **Category:** Wait events and contention (mutexes).
- **Purpose:** Sleep counts and wait time by mutex type and code location.
- **Type:** Dynamic performance view.
- **Scope:** Instance/mutex type/location.
- **Currency:** Cumulative since instance startup.

#### B. What Information It Exposes

Mutexes are lightweight serialization objects used in the shared pool/library cache. `V$MUTEX_SLEEP` reports, for each `MUTEX_TYPE`/`LOCATION` pair:

- number of sleeps;
- total wait time (microseconds).

It is used to identify mutex contention hotspots (for example, cursor pin mutexes) and is often correlated with `cursor: pin S wait on X`/`library cache` waits.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `MUTEX_TYPE` | `VARCHAR2(32)` | — | Mutex type | Protected object/action |
| `LOCATION` | `VARCHAR2(40)` | — | Code location | Kernel path |
| `SLEEPS` | `NUMBER` | count | Sleeps for this type/location | Contention |
| `WAIT_TIME` | `NUMBER` | microseconds | Wait time | Impact |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Top mutex sleep locations:

```sql
SELECT mutex_type,
       location,
       sleeps,
       ROUND(wait_time / 1000000, 2) AS wait_seconds
FROM   v$mutex_sleep
ORDER  BY wait_time DESC
FETCH FIRST 20 ROWS ONLY;
```

#### E. Interpretation and Analysis

- High sleeps/wait time on cursor-related mutex types often indicates shared-pool/cursor concurrency (hard parsing, child-cursor churn, version counts).
- Correlate with `V$SQL_SHARED_CURSOR`, `V$LIBRARYCACHE`, `V$SQL` child counts, and ASH.
- Mutex contention is usually a symptom of parsing/concurrency pressure, not something to tune directly.

#### F. Related Views

- `V$MUTEX_SLEEP_HISTORY` — recent individual sleep events with sessions.
- `V$EVENT_HISTOGRAM` — `cursor: pin S wait on X` etc.
- `V$LIBRARYCACHE` — library cache pressure.
- `V$SQL_SHARED_CURSOR` — child-cursor reasons.
- `V$ACTIVE_SESSION_HISTORY` — sampled contention.

#### G. Limitations

- Cumulative; use deltas.
- `LOCATION`/`MUTEX_TYPE` are internal/version-specific.
- Aggregated; no session attribution (use history view).
- Instance-local; use `GV$MUTEX_SLEEP` for RAC.

---

### 12.13 V$MUTEX_SLEEP_HISTORY

#### A. Overview

- **Full name:** `V$MUTEX_SLEEP_HISTORY`
- **Category:** Wait events and contention (mutex history).
- **Purpose:** Circular-buffer history of mutex sleeps, including requesting/blocking sessions, timestamp, type, location, and sleep count.
- **Type:** Dynamic performance view.
- **Scope:** Instance/sleep event.
- **Currency:** Recent history.

#### B. What Information It Exposes

For each recorded mutex sleep, the view shows:

- mutex identifier/type/location;
- sleep timestamp;
- gets and sleeps;
- requesting and blocking session IDs;
- mutex value (holder/session reference);
- container ID.

It is useful for attributing mutex contention to specific sessions, not just types/locations.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `MUTEX_IDENTIFIER` | `NUMBER` | — | Mutex identifier | Identity |
| `SLEEP_TIMESTAMP` | `TIMESTAMP(6)` | date/time | Sleep time | Time filter |
| `MUTEX_TYPE` | `VARCHAR2(32)` | — | Mutex type | Contention area |
| `GETS` | `NUMBER` | count | Gets since creation | Activity |
| `SLEEPS` | `NUMBER` | count | Sleeps by requester | Severity |
| `REQUESTING_SESSION` | `NUMBER` | — | Requesting SID | Waiter |
| `BLOCKING_SESSION` | `NUMBER` | — | Blocking SID | Holder |
| `LOCATION` | `VARCHAR2(40)` | — | Code location | Kernel path |
| `MUTEX_VALUE` | `RAW(4\|8)` | — | Holder/reference value | Internal |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Recent mutex sleeps:

```sql
SELECT mutex_type,
       location,
       requesting_session,
       blocking_session,
       sleep_timestamp,
       sleeps
FROM   v$mutex_sleep_history
ORDER  BY sleep_timestamp DESC
FETCH FIRST 50 ROWS ONLY;
```

Blocking pairs:

```sql
SELECT requesting_session, blocking_session,
       mutex_type, location, COUNT(*) AS occurrences
FROM   v$mutex_sleep_history
WHERE  blocking_session IS NOT NULL
GROUP  BY requesting_session, blocking_session, mutex_type, location
ORDER  BY occurrences DESC;
```

#### E. Interpretation and Analysis

- A small set of blocking sessions repeatedly holding a mutex may indicate cursor/concurrency hotspots.
- `MUTEX_TYPE`/`LOCATION` identify the protected area; combine with `V$SQL`/`V$SQL_SHARED_CURSOR`.
- `GETS`/`SLEEPS` indicates how contended the mutex was.
- The history is a circular buffer; it can be overwritten quickly under heavy contention.

#### F. Related Views

- `V$MUTEX_SLEEP` — aggregate type/location stats.
- `V$SESSION` — session identity.
- `V$ACTIVE_SESSION_HISTORY` — sampled contention.
- `V$EVENT_HISTOGRAM` — cursor/library cache wait distribution.
- `V$LIBRARYCACHE` / `V$SQL_SHARED_CURSOR` — root-cause context.

#### G. Limitations

- Circular buffer; limited history.
- SID reuse can complicate later interpretation; capture serial numbers separately.
- Internal types/locations are version-specific.
- Instance-local; use `GV$MUTEX_SLEEP_HISTORY` for RAC.

---

### 12.14 V$WAIT_CHAINS (additional)

#### A. Overview

- **Full name:** `V$WAIT_CHAINS`
- **Category:** Wait events and contention (blocking chains).
- **Purpose:** Blocking/waiting chains among sessions, including chain cycles.
- **Type:** Dynamic performance view.
- **Scope:** Instance/session chain.
- **Currency:** Current.

#### B. What Information It Exposes

`V$WAIT_CHAINS` reports hierarchical wait chains:

- chain ID and whether it is a cycle (`CHAIN_IS_CYCLE`);
- level in the chain;
- sample/session identity;
- blocker session/serial;
- session/blocker types and events;
- wait classes.

It is convenient for identifying a root blocker and cycles (deadlock-like chains).

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `CHAIN_ID` | `NUMBER` | — | Chain identifier | Grouping |
| `CHAIN_IS_CYCLE` | `VARCHAR2(1)` | — | `Y`/`N` | Cycle detection |
| `LEVEL` | `NUMBER` | — | Level in the chain | Root/leaf |
| `SAMPLE_ID` | `NUMBER` | — | Sample ID | Identity |
| `SAMPLE_TIME` | `TIMESTAMP(3)` | date/time | Sample time | Freshness |
| `SESSION_ID` | `NUMBER` | — | Session ID | Waiter |
| `SESSION_SERIAL#` | `NUMBER` | — | Session serial | Waiter identity |
| `BLOCKER_SESSION` | `NUMBER` | — | Blocker SID | Holder |
| `BLOCKER_SESSION_SERIAL#` | `NUMBER` | — | Blocker serial | Holder identity |
| `SESSION_TYPE` | `VARCHAR2(10)` | — | Session type | Workload |
| `BLOCKER_SESSION_TYPE` | `VARCHAR2(10)` | — | Blocker type | Workload |
| `EVENT` | `VARCHAR2(64)` | — | Waiter event | Wait type |
| `BLOCKER_EVENT` | `VARCHAR2(64)` | — | Blocker event | Blocker state |
| `WAIT_CLASS` | `VARCHAR2(64)` | — | Waiter wait class | Classification |
| `BLOCKER_WAIT_CLASS` | `VARCHAR2(64)` | — | Blocker wait class | Classification |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Current wait chains:

```sql
SELECT chain_id,
       chain_is_cycle,
       level,
       session_id,
       session_serial#,
       blocker_session,
       blocker_session_serial#,
       event,
       wait_class
FROM   v$wait_chains
ORDER  BY chain_id, level;
```

Cycles:

```sql
SELECT chain_id, level, session_id, blocker_session, event, wait_class
FROM   v$wait_chains
WHERE  chain_is_cycle = 'Y'
ORDER  BY chain_id, level;
```

#### E. Interpretation and Analysis

- Level 1 (or the lowest level) is typically the root blocker; higher levels are waiters.
- `CHAIN_IS_CYCLE = 'Y'` indicates a cycle; Oracle may resolve it by deadlock detection, but persistent cycles are serious.
- Compare with `V$SESSION.BLOCKING_SESSION`/`FINAL_BLOCKING_SESSION`; `V$WAIT_CHAINS` gives a chain view.
- Wait class/event identify what the blocker is doing; the blocker may itself be waiting on I/O, a latch, or an enqueue.

#### F. Related Views

- `V$SESSION` — session detail/blocking columns.
- `V$LOCK` / `V$LOCKED_OBJECT` — lock detail.
- `V$ACTIVE_SESSION_HISTORY` — sampled blocking.
- `DBA_BLOCKERS` / `DBA_WAITERS` — simplified views.

#### G. Limitations

- Availability/columns vary by release (verify in yours).
- Current snapshot only.
- Chains can change between query and action.
- SID reuse requires serial-number context.
- Instance-local; use `GV$WAIT_CHAINS` for RAC.

---

### 12.15 V$EVENT_HISTOGRAM (cross-reference)

Documented in Section 5.11. It complements latch/mutex/event analysis with wait-time distributions.

---

## 13. Background Processes and Job Views

This section covers the views that answer: *Which background processes are running, what are scheduled jobs doing, and what is the Data Guard apply/transport state?*

### 13.1 DBA_SCHEDULER_JOBS

#### A. Overview

- **Full name:** `DBA_SCHEDULER_JOBS`
- **Category:** Background processes and jobs (Scheduler).
- **Purpose:** One row per Scheduler job: owner, job type/action, schedule, enabled/state, run counts, failures, last/next run, job class/priority.
- **Type:** Static data dictionary view.
- **Scope:** Database/container.
- **Currency:** Current job definitions/state.

#### B. What Information It Exposes

`DBA_SCHEDULER_JOBS` describes the Scheduler job catalog:

- owner, job name/subname, job style;
- job type (`PLSQL_BLOCK`, `STORED_PROCEDURE`, `EXECUTABLE`, `CHAIN`, etc.) and action;
- program/schedule references;
- start/end dates, repeat interval;
- enabled flag and runtime state (`SCHEDULED`, `RUNNING`, `BROKEN`, etc.);
- job class, priority, run count, max runs, failure count, retry settings;
- last start date, last run duration, next run date, max run duration.

It is the primary view for Scheduler job health.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `OWNER` | `VARCHAR2(128)` | — | Job owner | Attribution |
| `JOB_NAME` | `VARCHAR2(128)` | — | Job name | Identity |
| `JOB_SUBNAME` | `VARCHAR2(128)` | — | Subjob name | Chain steps |
| `JOB_STYLE` | `VARCHAR2(11)` | — | `REGULAR`/`LIGHTWEIGHT` | Job style |
| `JOB_CREATOR` | `VARCHAR2(128)` | — | Creator | Attribution |
| `CLIENT_ID` | `VARCHAR2(64)` | — | Client identifier | Attribution |
| `PROGRAM_OWNER`/`PROGRAM_NAME` | `VARCHAR2(128)` | — | Program reference | Reuse |
| `JOB_TYPE` | `VARCHAR2(16)` | — | Job type | `PLSQL_BLOCK`, `STORED_PROCEDURE`, `EXECUTABLE`, `CHAIN`, etc. |
| `JOB_ACTION` | `VARCHAR2(4000)` | — | Job action | What it runs |
| `NUMBER_OF_ARGUMENTS` | `NUMBER` | count | Number of arguments | Arguments |
| `SCHEDULE_OWNER`/`SCHEDULE_NAME` | `VARCHAR2(128)` | — | Schedule reference | Reuse |
| `SCHEDULE_TYPE` | `VARCHAR2(16)` | — | Schedule type | `ONCE`, `CALENDAR`, `EVENT`, etc. |
| `START_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | date/time | First run | Schedule |
| `REPEAT_INTERVAL` | `VARCHAR2(4000)` | — | Repeat interval/calendar | Schedule |
| `END_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | date/time | Schedule end | Schedule |
| `ENABLED` | `VARCHAR2(5)` | — | `TRUE`/`FALSE` | Job enabled |
| `STATE` | `VARCHAR2(19)` | — | Runtime state | `SCHEDULED`, `RUNNING`, `BROKEN`, etc. |
| `JOB_CLASS` | `VARCHAR2(128)` | — | Job class | Resource/priority |
| `JOB_PRIORITY` | `NUMBER` | — | Relative priority | Scheduling |
| `RUN_COUNT` | `NUMBER` | count | Runs | History |
| `MAX_RUNS` | `NUMBER` | count | Maximum runs | Limit |
| `FAILURE_COUNT` | `NUMBER` | count | Consecutive failures | Health |
| `MAX_FAILURES` | `NUMBER` | count | Failure threshold | Auto-disable |
| `RETRY_ON_FAILURE` | `VARCHAR2(5)` | — | Retry flag | Health |
| `LAST_START_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | date/time | Last run start | Recency |
| `LAST_RUN_DURATION` | `INTERVAL DAY(3) TO SECOND(0)` | interval | Last run duration | Performance |
| `NEXT_RUN_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | date/time | Next run | Scheduling |
| `SCHEDULE_LIMIT` | `INTERVAL DAY(3) TO SECOND(0)` | interval | Max window to start | Scheduling |
| `MAX_RUN_DURATION` | `INTERVAL DAY(3) TO SECOND(0)` | interval | Max runtime before termination | Guardrail |
| `COMMENTS` | `VARCHAR2(4000)` | — | Comments | Documentation |

#### D. Example SQL Queries

Enabled jobs and next run:

```sql
SELECT owner,
       job_name,
       job_type,
       enabled,
       state,
       run_count,
       failure_count,
       TO_CHAR(last_start_date, 'YYYY-MM-DD HH24:MI:SS TZR') AS last_start,
       TO_CHAR(next_run_date, 'YYYY-MM-DD HH24:MI:SS TZR') AS next_run
FROM   dba_scheduler_jobs
WHERE  enabled = 'TRUE'
ORDER  BY next_run_date;
```

Broken/failing jobs:

```sql
SELECT owner, job_name, state, failure_count, max_failures,
       retry_on_failure, last_start_date
FROM   dba_scheduler_jobs
WHERE  state = 'BROKEN'
OR     failure_count > 0
ORDER  BY failure_count DESC;
```

Long-running jobs:

```sql
SELECT owner, job_name, state, last_start_date, last_run_duration,
       max_run_duration
FROM   dba_scheduler_jobs
WHERE  last_run_duration IS NOT NULL
ORDER  BY last_run_duration DESC
FETCH FIRST 20 ROWS ONLY;
```

#### E. Interpretation and Analysis

- `STATE = 'BROKEN'` means the job exceeded its failure threshold and is not running; fix the cause and re-enable.
- `FAILURE_COUNT`/`RETRY_ON_FAILURE` indicate intermittent problems; check `DBA_SCHEDULER_JOB_RUN_DETAILS` for errors.
- `NEXT_RUN_DATE` in the past can indicate a scheduling problem or a disabled/broken job.
- `LAST_RUN_DURATION` growing over time may indicate data growth or contention; compare with the job's expected runtime.
- `MAX_RUN_DURATION` terminates long runs; ensure it is intentional.
- Job class/priority affect resource management and concurrency.

#### F. Related Views

- `DBA_SCHEDULER_RUNNING_JOBS` — currently running jobs.
- `DBA_SCHEDULER_JOB_RUN_DETAILS` — run history/errors.
- `DBA_SCHEDULER_JOB_LOG` — job log.
- `DBA_SCHEDULER_PROGRAMS` / `DBA_SCHEDULER_SCHEDULES` — program/schedule definitions.
- `DBA_SCHEDULER_JOB_CLASSES` — job classes.
- `DBA_JOBS` — legacy `DBMS_JOB` jobs.

#### G. Limitations

- It shows definitions/state, not detailed run history; use job run details/log.
- Time zone semantics matter; `TIMESTAMP WITH TIME ZONE` values should be compared consistently.
- Job state can change during the query.
- Query context (root vs PDB) changes visible jobs.
- `JOB_ACTION` can be long; display carefully.

---

### 13.2 DBA_SCHEDULER_RUNNING_JOBS

#### A. Overview

- **Full name:** `DBA_SCHEDULER_RUNNING_JOBS`
- **Category:** Background processes and jobs (running jobs).
- **Purpose:** Scheduler jobs currently running, with session, elapsed time, and CPU used.
- **Type:** Dynamic-style dictionary view (current state).
- **Scope:** Database/container.
- **Currency:** Current.

#### B. What Information It Exposes

For each running job:

- owner/job name/subname, job style/creator/client;
- program/job type/action;
- schedule/start/end;
- job class/priority;
- session ID;
- elapsed time and CPU used (intervals).

It is used to see what the Scheduler is running right now and how long it has been running.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SID` | `NUMBER` | — | Session running the job | Join to `V$SESSION` |
| `JOB_NAME` | `VARCHAR2(128)` | — | Job name | Identity |
| `OWNER` | `VARCHAR2(128)` | — | Job owner | Attribution |
| `JOB_SUBNAME` | `VARCHAR2(128)` | — | Subjob name | Chain steps |
| `JOB_STYLE` | `VARCHAR2(11)` | — | Job style | Scheduler |
| `JOB_CREATOR` | `VARCHAR2(128)` | — | Creator | Attribution |
| `CLIENT_ID` | `VARCHAR2(64)` | — | Client identifier | Attribution |
| `PROGRAM_OWNER`/`PROGRAM_NAME` | `VARCHAR2(128)` | — | Program reference | Reuse |
| `JOB_TYPE` | `VARCHAR2(16)` | — | Job type | Action type |
| `JOB_ACTION` | `VARCHAR2(4000)` | — | Job action | What it runs |
| `SCHEDULE_OWNER`/`SCHEDULE_NAME` | `VARCHAR2(128)` | — | Schedule reference | Reuse |
| `SCHEDULE_TYPE` | `VARCHAR2(16)` | — | Schedule type | Scheduling |
| `START_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | date/time | Run start | Duration |
| `JOB_CLASS` | `VARCHAR2(128)` | — | Job class | Resource/priority |
| `JOB_PRIORITY` | `NUMBER` | — | Priority | Scheduling |
| `ELAPSED_TIME` | `INTERVAL DAY TO SECOND` | interval | Elapsed run time | Performance |
| `CPU_USED` | `INTERVAL DAY TO SECOND` | interval | CPU used | Performance |

#### D. Example SQL Queries

Currently running jobs:

```sql
SELECT owner,
       job_name,
       sid,
       start_date,
       elapsed_time,
       cpu_used,
       job_class,
       job_priority
FROM   dba_scheduler_running_jobs
ORDER  BY start_date;
```

Join to session wait state:

```sql
SELECT r.owner,
       r.job_name,
       r.sid,
       s.username,
       s.status,
       s.event,
       s.wait_class,
       r.elapsed_time,
       r.cpu_used
FROM   dba_scheduler_running_jobs r
LEFT   JOIN v$session s ON s.sid = r.sid
ORDER  BY r.start_date;
```

#### E. Interpretation and Analysis

- A job running much longer than its usual duration may be blocked or processing more data; check the session's wait event/SQL.
- `CPU_USED` close to `ELAPSED_TIME` suggests CPU-bound work; low CPU suggests waiting.
- Multiple jobs in the same job class may be serialized; check `DBA_SCHEDULER_JOB_CLASSES`.
- A job with `SID` null may be between phases or not yet assigned a session.

#### F. Related Views

- `DBA_SCHEDULER_JOBS` — job definitions/state.
- `DBA_SCHEDULER_JOB_RUN_DETAILS` — run history.
- `V$SESSION` — session detail via `SID`.
- `V$SESSION_LONGOPS` — long operation progress.
- `DBA_SCHEDULER_JOB_LOG` — job log.

#### G. Limitations

- Current only; no history.
- `ELAPSED_TIME`/`CPU_USED` are intervals; format for display.
- Session may change/end during the query.
- Query context (root vs PDB) changes visible jobs.

---

### 13.3 DBA_JOBS

#### A. Overview

- **Full name:** `DBA_JOBS`
- **Category:** Background processes and jobs (legacy `DBMS_JOB`).
- **Purpose:** One row per legacy `DBMS_JOB` job, with owner, last/this/next dates, interval, failures, broken flag, and PL/SQL body.
- **Type:** Static data dictionary view.
- **Scope:** Database/container.
- **Currency:** Current.

#### B. What Information It Exposes

`DBA_JOBS` is the legacy job view:

- job ID, log/privilege/schema user;
- last/this/next execution dates;
- total execution time;
- broken flag, interval, failures;
- the PL/SQL block (`WHAT`);
- instance affinity.

The `DBMS_JOB` facility is deprecated; new work should use `DBMS_SCHEDULER`/`DBA_SCHEDULER_JOBS`. The view remains for environments that still use `DBMS_JOB`.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `JOB` | `NUMBER` | — | Job ID | Identity |
| `LOG_USER` | `VARCHAR2(128)` | — | Login user at submission | Attribution |
| `PRIV_USER` | `VARCHAR2(128)` | — | Privilege user | Security context |
| `SCHEMA_USER` | `VARCHAR2(128)` | — | Parsing schema | Execution context |
| `LAST_DATE` | `DATE` | date/time | Last successful execution | Recency |
| `THIS_DATE` | `DATE` | date/time | Current execution start | Running |
| `NEXT_DATE` | `DATE` | date/time | Next execution | Scheduling |
| `TOTAL_TIME` | `NUMBER` | seconds | Total time of last execution | Performance |
| `BROKEN` | `VARCHAR2(1)` | — | `Y`/`N` | Disabled due to failures |
| `INTERVAL` | `VARCHAR2(200)` | — | Next-date expression | Scheduling |
| `FAILURES` | `NUMBER` | count | Failed starts since last success | Health |
| `WHAT` | `VARCHAR2(4000)` | — | PL/SQL block | Action |
| `INSTANCE` | `NUMBER` | — | Instance affinity | RAC |

#### D. Example SQL Queries

Legacy jobs:

```sql
SELECT job,
       schema_user,
       last_date,
       this_date,
       next_date,
       total_time,
       broken,
       failures,
       SUBSTR(what, 1, 120) AS what_snippet
FROM   dba_jobs
ORDER  BY next_date;
```

Broken/failing jobs:

```sql
SELECT job, schema_user, broken, failures, next_date, what
FROM   dba_jobs
WHERE  broken = 'Y'
OR     failures > 0
ORDER  BY failures DESC;
```

#### E. Interpretation and Analysis

- `BROKEN = 'Y'` means the job will not run until fixed and reset; `FAILURES` shows repeated failures.
- `THIS_DATE` non-null indicates the job is running.
- `TOTAL_TIME` is seconds for the last execution; compare with expected runtime.
- `NEXT_DATE` in the past may indicate a scheduling problem or a broken job.
- `INTERVAL` is a date expression evaluated at execution time; errors there can break scheduling.

#### F. Related Views

- `DBA_SCHEDULER_JOBS` — modern Scheduler jobs.
- `DBA_JOBS_RUNNING` — currently running legacy jobs (where available).
- `DBA_JOBS_LOG`? — verify availability/name in your release.
- `V$SESSION` — session detail for running jobs.

#### G. Limitations

- Legacy/deprecated facility; prefer `DBMS_SCHEDULER`.
- No modern job class/priority/resource management.
- `WHAT` is a PL/SQL block; it may be truncated in display.
- Time zone/date semantics are simpler than Scheduler.
- Query context (root vs PDB) changes visible jobs.

---

### 13.4 V$BGPROCESS

#### A. Overview

- **Full name:** `V$BGPROCESS`
- **Category:** Background processes and jobs.
- **Purpose:** One row per background process, with address, serial number, name, description, error, type, priority, and container ID.
- **Type:** Dynamic performance view.
- **Scope:** Instance/background process.
- **Currency:** Current.

#### B. What Information It Exposes

`V$BGPROCESS` lists background processes such as DBWn, LGWR, CKPT, ARCn, MMON, MMNL, SMON, PMON, RECO, CJQ0, Jnnn, QMNn, and others. For each it reports:

- process address/serial;
- name (short) and description;
- error number;
- type (`SLAVE` for background workers);
- OS priority string;
- container ID.

It is used to confirm that expected background processes are running and to spot errors.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `PADDR` | `RAW(4\|8)` | — | Process state address | Joins to `V$PROCESS.ADDR` |
| `PSERIAL#` | `NUMBER` | — | Process serial number | Identity |
| `NAME` | `VARCHAR2(5)` | — | Background process name | `DBW0`, `LGWR`, etc. |
| `DESCRIPTION` | `VARCHAR2(64)` | — | Description | Human-readable role |
| `ERROR` | `NUMBER` | — | Error encountered | Nonzero indicates a problem |
| `TYPE` | `VARCHAR2(5)` | — | `SLAVE` for background workers | Process type |
| `PRIORITY` | `VARCHAR2(8)` | — | OS priority string | Scheduling |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

All background processes:

```sql
SELECT name, description, error, type, priority, paddr, pserial#
FROM   v$bgprocess
ORDER  BY name;
```

Processes with errors:

```sql
SELECT name, description, error, paddr
FROM   v$bgprocess
WHERE  error <> 0;
```

Join to OS process details:

```sql
SELECT b.name,
       b.description,
       b.error,
       p.spid,
       p.pga_used_mem,
       p.pga_alloc_mem
FROM   v$bgprocess b
JOIN   v$process p ON p.addr = b.paddr
ORDER  BY b.name;
```

#### E. Interpretation and Analysis

- `ERROR <> 0` indicates a background process error; check the alert log and trace files.
- Missing expected processes (for example, no ARCn in archivelog mode, no DBWn) is a serious configuration/health issue.
- `NAME` is only 5 characters; `DESCRIPTION` gives the role.
- `PRIORITY` (`TS`/`RT` on Linux) shows OS scheduling; real-time priority may be intentional for critical processes.
- Join to `V$PROCESS` for OS PID and memory.

#### F. Related Views

- `V$PROCESS` — OS process details via `PADDR = ADDR`.
- `V$INSTANCE` — instance status/archiver state.
- `V$SESSION` — background sessions (`TYPE = 'BACKGROUND'`).
- `V$MANAGED_STANDBY` — Data Guard processes.
- `V$LOGSTDBY_STATS` — logical standby stats.

#### G. Limitations

- It lists background processes, not foreground server processes.
- `NAME` truncation can make similar processes hard to distinguish; use `DESCRIPTION`/`PADDR`.
- Error meaning depends on the process; check the alert log.
- Instance-local; use `GV$BGPROCESS` for RAC.

---

### 13.5 V$PROCESS (cross-reference)

Documented in Section 6.3. Use it with `V$BGPROCESS` to map background process names to OS process IDs and memory.

### 13.6 V$SESSION (cross-reference)

Documented in Section 6.1. Background sessions appear with `TYPE = 'BACKGROUND'`; join to `V$BGPROCESS`/`V$PROCESS` for detail.

### 13.7 V$DATAGUARD_STATS

#### A. Overview

- **Full name:** `V$DATAGUARD_STATS`
- **Category:** Background processes and jobs (Data Guard).
- **Purpose:** Data Guard metrics on a target database: transport lag, apply lag, apply finish time, estimated startup time.
- **Type:** Dynamic performance view.
- **Scope:** Target database (standby or primary); returns no rows on a primary for standby metrics.
- **Currency:** Current, computed periodically.

#### B. What Information It Exposes

`V$DATAGUARD_STATS` reports named Data Guard metrics:

- `transport lag` — how far redo transport lags redo generation;
- `apply lag` — how far the standby's applied data lags the primary;
- `apply finish time` — estimated time to apply all received redo;
- `estimated startup time` — estimated time to start/open the database.

Each row includes source database identity, value, unit, computation time, and datum time. An unchanging lag value across queries can indicate the standby is not receiving data.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SOURCE_DBID` | `NUMBER` | — | Source database ID | Identity |
| `SOURCE_DB_UNIQUE_NAME` | `VARCHAR2(32)` | — | Source DB unique name | Identity |
| `NAME` | `VARCHAR2(32)` | — | Metric name | `apply lag`, `transport lag`, etc. |
| `VALUE` | `VARCHAR2(64)` | — | Metric value | String representation |
| `UNIT` | `VARCHAR2(30)` | — | Unit | Seconds, etc. |
| `TIME_COMPUTED` | `VARCHAR2(30)` | — | Local target time computed | Freshness |
| `DATUM_TIME` | `VARCHAR2(30)` | — | Local target time data received | Freshness |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Data Guard metrics:

```sql
SELECT name, value, unit, time_computed, datum_time
FROM   v$dataguard_stats
ORDER  BY name;
```

Apply/transport lag only:

```sql
SELECT name, value, unit
FROM   v$dataguard_stats
WHERE  name IN ('apply lag', 'transport lag');
```

#### E. Interpretation and Analysis

- `apply lag`/`transport lag` growing over time indicates the standby is falling behind; check network, archive destinations, and standby I/O.
- A lag value that does not change across queries, combined with an old `DATUM_TIME`, suggests the target is not receiving updates.
- `apply finish time` estimates catch-up time; compare with operational tolerance.
- `VALUE` is a string; parse/convert for calculations and handle formats like `+00 00:00:00`.
- Metrics are computed periodically; use `TIME_COMPUTED`/`DATUM_TIME` for freshness.

#### F. Related Views

- `V$ARCHIVE_DEST` / `V$ARCHIVE_DEST_STATUS` — destination health.
- `V$ARCHIVED_LOG` — archived log records.
- `V$ARCHIVE_GAP` — gap detection.
- `V$MANAGED_STANDBY` — standby processes.
- `V$LOGSTDBY_STATS` — logical standby stats.
- `DBA_HIST_*` — historical Data Guard metrics where captured.

#### G. Limitations

- Returns no rows on a primary for standby metrics (per docs).
- Values are formatted strings; parsing is required.
- Computation interval can lag; check `TIME_COMPUTED`/`DATUM_TIME`.
- It does not replace Data Guard broker/alert-log diagnostics.
- Instance-local; use `GV$DATAGUARD_STATS` for RAC.

---

## 14. Historical Performance Views and AWR

This section covers Oracle's persistent performance history: the Automatic Workload Repository (AWR), Active Session History (ASH), Automatic Database Diagnostic Monitor (ADDM), and the `DBA_HIST_*` views. It also explains the licensing rules that govern their use.

### 14.1 Automatic Workload Repository (AWR)

#### What AWR collects

AWR periodically captures a snapshot of instance performance data into tables in `SYSAUX` and exposes it through `DBA_HIST_*` views. The repository includes, among other things:

- system statistics (`DBA_HIST_SYSSTAT`);
- system wait events (`DBA_HIST_SYSTEM_EVENT`);
- time-model statistics (`DBA_HIST_SYS_TIME_MODEL`);
- system metrics (`DBA_HIST_SYSMETRIC_SUMMARY`, `DBA_HIST_SYSMETRIC_HISTORY`);
- ASH samples (`DBA_HIST_ACTIVE_SESS_HISTORY`);
- SQL statistics, text, plans, and bind metadata (`DBA_HIST_SQLSTAT`, `DBA_HIST_SQLTEXT`, `DBA_HIST_SQL_PLAN`, `DBA_HIST_SQL_BIND_METADATA`);
- segment statistics (`DBA_HIST_SEG_STAT`, `DBA_HIST_SEG_STAT_OBJ`);
- tablespace space usage (`DBA_HIST_TBSPC_SPACE_USAGE`);
- file metrics (`DBA_HIST_FILEMETRIC_HISTORY`), data file and tablespace information;
- resource limits (`DBA_HIST_RESOURCE_LIMIT`);
- initialization parameters (`DBA_HIST_PARAMETER`);
- OS statistics (`DBA_HIST_OSSTAT`), service statistics (`DBA_HIST_SERVICE_STAT`), wait-class metrics, latch/mutex summaries, and more.

AWR is **not** a continuous trace. It is a sequence of point-in-time snapshots plus interval aggregates. Between snapshots, detail is lost. This is why ASH (one-second samples) is important for short-duration problems.

#### How snapshots work

- The **MMON** background process creates snapshots automatically. The default interval is **60 minutes**; the default retention is **8 days**.
- A snapshot captures current cumulative counters and stores them keyed by `SNAP_ID`, `DBID`, and `INSTANCE_NUMBER`.
- The snapshot's `BEGIN_INTERVAL_TIME`/`END_INTERVAL_TIME` (in `DBA_HIST_SNAPSHOT`) define the interval represented by deltas.
- You can create, drop, or modify snapshots with `DBMS_WORKLOAD_REPOSITORY`:

```sql
-- Create an immediate snapshot
EXEC DBMS_WORKLOAD_REPOSITORY.create_snapshot();

-- Change interval (minutes) and retention (minutes)
BEGIN
  DBMS_WORKLOAD_REPOSITORY.modify_snapshot_settings(
    interval  => 60,
    retention => 8 * 24 * 60
  );
END;
/

-- Drop a snapshot range
EXEC DBMS_WORKLOAD_REPOSITORY.drop_snapshot_range(
       low_snap_id  => 100,
       high_snap_id => 110);
```

- `DBA_HIST_WR_CONTROL` shows the current interval/retention/top-N settings.
- **Baselines** preserve a snapshot range beyond normal retention. They are stored in `DBA_HIST_BASELINE` and are retained until dropped. Baseline templates can create baselines automatically for repeating periods.
- Snapshot creation can fail or be skipped if the database is unavailable; `DBA_HIST_SNAPSHOT.ERROR_COUNT`/`SNAP_FLAG` help detect issues.

#### Historical data versus live `V$` data

| Aspect | Live `V$` | Historical `DBA_HIST_*` |
|---|---|---|
| Time model | Current + cumulative since startup | Snapshot intervals, retained across restarts |
| Granularity | Immediate | 60-minute default snapshot interval |
| Retention | Instance lifetime | 8-day default; baselines preserve longer |
| Restart | Counters reset | History continues, with `STARTUP_TIME` marking restarts |
| Detail | Session/child cursor/plan step | Aggregated SQL/segment/system data + ASH samples |
| Licensing | Mostly included | Diagnostics Pack, with six exempt views |

#### Retention

- Default: 8 days of snapshots, 60-minute interval. This is configurable, but increasing retention increases `SYSAUX` usage.
- AWR purge removes older snapshots; baselines are exempt.
- ASH history in AWR follows AWR retention; in-memory ASH is much shorter.
- Historical data can be exported/imported (`DBMS_WORKLOAD_REPOSITORY`/AWR Hub) but that is outside the scope of this document.

#### Licensing

AWR is part of the **Oracle Diagnostics Pack**. Direct access to `DBA_HIST_*` views and `DBMS_WORKLOAD_REPOSITORY` requires the pack license, with the specific exceptions listed in Section 18.5 and Section 22.2. A database privilege does not grant a license.

---

### 14.2 Active Session History (ASH)

ASH samples **active sessions approximately once per second**, recording what each active session is doing. A session is active if it is on CPU or waiting on a non-idle event. ASH answers questions that AWR's 60-minute snapshots cannot: *What happened during the 10-minute spike at 14:05?*

Two forms exist:

- **In-memory ASH:** `V$ACTIVE_SESSION_HISTORY` (and `GV$ACTIVE_SESSION_HISTORY`). A rolling buffer; the exact window depends on activity and release, commonly on the order of the last 30 minutes.
- **Persistent ASH:** `DBA_HIST_ACTIVE_SESS_HISTORY`, populated from ASH samples flushed to AWR. Retention follows AWR.

ASH rows include session identity, SQL ID/child/plan, wait event/class, blocking session, module/action, and resource usage. Sample counts approximate active-session time: 600 samples in a 10-minute window ≈ 600 active-session-seconds ≈ 1 average active session.

ASH is part of the **Diagnostics Pack**. Both `V$ACTIVE_SESSION_HISTORY` and its underlying `X$ASH` are explicitly listed as pack functionality.

---

### 14.3 Automatic Database Diagnostic Monitor (ADDM)

ADDM analyzes the workload between two AWR snapshots and produces findings and recommendations. By default it runs automatically after each AWR snapshot and analyzes the interval between the last two snapshots. It is designed to answer: *What was the biggest problem in this interval, and what should be done?*

ADDM output is stored in the advisor repository and exposed through:

- `DBA_ADVISOR_TASKS` / `DBA_ADVISOR_FINDINGS` / `DBA_ADVISOR_RECOMMENDATIONS` / `DBA_ADVISOR_ACTIONS`;
- `DBA_ADDM_TASKS` / `DBA_ADDM_FINDINGS` / `DBA_ADDM_INSTANCES` / `DBA_ADDM_FDG_BREAKDOWN` (release-dependent).

ADDM requires the **Diagnostics Pack**. It is not a substitute for ASH when the problem is shorter than a snapshot interval or when you need per-session/per-SQL detail.

You can run ADDM manually with `DBMS_ADDM`:

```sql
-- Analyze the instance between two snapshots
DECLARE
  l_task_name VARCHAR2(128);
BEGIN
  DBMS_ADDM.analyze_inst(
    task_name   => 'ADDM_10_11',
    begin_snap  => 10,
    end_snap    => 11
  );
END;
/

-- Retrieve findings
SELECT task_name, finding_id, type, message, impact
FROM   dba_advisor_findings
WHERE  task_name = 'ADDM_10_11'
ORDER  BY impact DESC;
```

Package/procedure names and parameters can vary by release; verify in the PL/SQL Packages and Types Reference for your version.

---

### 14.4 DBA_HIST_SNAPSHOT

#### A. Overview

- **Full name:** `DBA_HIST_SNAPSHOT`
- **Category:** Historical performance (AWR).
- **Purpose:** The AWR snapshot catalog: snapshot ID, database/instance, startup time, interval begin/end, flush elapsed, snapshot level, error count, and flags.
- **Type:** Historical AWR view.
- **Scope:** Database/instance snapshot.
- **Currency:** Historical.

**Licensing:** This is one of the **exempt** `DBA_HIST_*` views that can be used without the Diagnostics Pack license.

#### B. What Information It Exposes

`DBA_HIST_SNAPSHOT` is the time axis for AWR analysis. Every historical query starts here:

- which snapshots exist for a DBID/instance;
- the exact interval each snapshot covers;
- the instance startup time (to detect restarts);
- whether the snapshot had errors or was taken manually/imported;
- time-zone-aware timestamp variants.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SNAP_ID` | `NUMBER` | — | Snapshot ID | Join key |
| `DBID` | `NUMBER` | — | Database ID | Join key |
| `INSTANCE_NUMBER` | `NUMBER` | — | Instance number | Join key in RAC |
| `STARTUP_TIME` | `TIMESTAMP(3)` | date/time | Instance startup time | Detects restarts between snapshots |
| `BEGIN_INTERVAL_TIME` | `TIMESTAMP(3)` | date/time | Interval start | Delta baseline |
| `END_INTERVAL_TIME` | `TIMESTAMP(3)` | date/time | Interval end / snapshot time | Delta endpoint |
| `FLUSH_ELAPSED` | `INTERVAL DAY(5) TO SECOND(1)` | interval | Time to perform the snapshot | Snapshot overhead |
| `SNAP_LEVEL` | `NUMBER` | — | Snapshot level | Detail level |
| `ERROR_COUNT` | `NUMBER` | — | Errors in snapshot tables | Data quality |
| `SNAP_FLAG` | `NUMBER` | — | Insertion condition | `0` automatic, `1` manual, `2` imported, `4` without pack |
| `SNAP_TIMEZONE` | `INTERVAL DAY(0) TO SECOND(0)` | interval | Timezone offset from UTC | Time-zone handling |
| `BEGIN_INTERVAL_TIME_TZ` | `TIMESTAMP(3) WITH TIME ZONE` | date/time | Interval start with timezone | Time-zone-aware |
| `END_INTERVAL_TIME_TZ` | `TIMESTAMP(3) WITH TIME ZONE` | date/time | Interval end with timezone | Time-zone-aware |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Snapshots in the last 24 hours:

```sql
SELECT snap_id,
       dbid,
       instance_number,
       TO_CHAR(begin_interval_time, 'YYYY-MM-DD HH24:MI:SS') AS begin_time,
       TO_CHAR(end_interval_time, 'YYYY-MM-DD HH24:MI:SS')   AS end_time,
       startup_time,
       error_count,
       snap_flag
FROM   dba_hist_snapshot
WHERE  end_interval_time > SYSTIMESTAMP - INTERVAL '1' DAY
ORDER  BY dbid, instance_number, snap_id;
```

Find a snapshot pair around a time:

```sql
SELECT snap_id, begin_interval_time, end_interval_time
FROM   dba_hist_snapshot
WHERE  end_interval_time BETWEEN TIMESTAMP '2026-11-08 09:00:00'
                              AND TIMESTAMP '2026-11-08 11:00:00'
ORDER  BY snap_id;
```

Detect restarts between snapshots:

```sql
SELECT snap_id,
       startup_time,
       LAG(startup_time) OVER (PARTITION BY dbid, instance_number ORDER BY snap_id) AS prev_startup
FROM   dba_hist_snapshot
WHERE  dbid = :dbid
AND    instance_number = :inst
ORDER  BY snap_id;
```

#### E. Interpretation and Analysis

- `STARTUP_TIME` changes mark an instance restart; counters reset at that point. Do not compute deltas across a restart without special handling.
- `ERROR_COUNT > 0` means some AWR data for that snapshot may be incomplete; treat historical numbers with caution.
- `SNAP_FLAG = 1` indicates a manual snapshot; `2` imported; `4` taken without Diagnostics/Tuning Pack (per docs).
- `FLUSH_ELAPSED` unusually high may indicate snapshot overhead impacting the instance.
- `BEGIN_INTERVAL_TIME`/`END_INTERVAL_TIME` are the correct interval bounds for delta normalization; do not use `SYSDATE` for historical intervals.

#### F. Related Views

- `DBA_HIST_DATABASE_INSTANCE` — instance identity/startup/version/role.
- `DBA_HIST_WR_CONTROL` — AWR interval/retention settings.
- `DBA_HIST_BASELINE` — baselines.
- `DBA_HIST_SYSSTAT` / `DBA_HIST_SYSTEM_EVENT` / `DBA_HIST_SQLSTAT` / `DBA_HIST_ACTIVE_SESS_HISTORY` — data keyed by `SNAP_ID`.
- `DBA_HIST_ASH_SNAPSHOT` — ASH snapshot helper.

#### G. Limitations

- Snapshot interval (default 60 minutes) limits resolution; short spikes may be invisible.
- Retention default 8 days; older data is purged unless baselined.
- Snapshot data can be missing/incomplete (`ERROR_COUNT`).
- `SNAP_FLAG = 4` snapshots may lack some pack-dependent data.
- Time-zone handling requires care; use the `_TZ` columns where available.

---

### 14.5 DBA_HIST_DATABASE_INSTANCE

#### A. Overview

- **Full name:** `DBA_HIST_DATABASE_INSTANCE`
- **Category:** Historical performance (AWR).
- **Purpose:** Database/instance identity for AWR data: DBID, instance number/name, startup time, version, DB/unique name, host, platform, role, RAC/CDB/edition.
- **Type:** Historical AWR view.
- **Scope:** Database/instance.
- **Currency:** Historical.

**Licensing:** Exempt from Diagnostics Pack per the licensing guide (one of the six listed views).

#### B. What Information It Exposes

This view tells you *which database and instance* a set of AWR snapshots belongs to, and whether the instance is RAC/CDB. It is essential when AWR data from multiple databases/instances is stored in one repository or when comparing history across restarts.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `DBID` | `NUMBER` | — | Database ID | Join key |
| `INSTANCE_NUMBER` | `NUMBER` | — | Instance number | Join key |
| `STARTUP_TIME` | `TIMESTAMP(3)` | date/time | Startup time | Restart boundary |
| `STARTUP_TIME_TZ` | `TIMESTAMP(3) WITH TIME ZONE` | date/time | Startup time with timezone | Time-zone-aware |
| `VERSION` | `VARCHAR2(17)` | — | Database version | Version context |
| `DB_NAME` | `VARCHAR2(9)` | — | Database name | Identity |
| `DB_UNIQUE_NAME` | `VARCHAR2(30)` | — | Unique database name | Identity |
| `INSTANCE_NAME` | `VARCHAR2(16)` | — | Instance name | Identity |
| `HOST_NAME` | `VARCHAR2(64)` | — | Host name | Identity |
| `PLATFORM_NAME` | `VARCHAR2(101)` | — | Platform | Context |
| `DATABASE_ROLE` | `VARCHAR2(16)` | — | Primary/standby role | Context |
| `PARALLEL` | `VARCHAR2(3)` | — | `YES` if RAC | Cluster context |
| `CDB` | `VARCHAR2(3)` | — | `YES` if CDB | Multitenant context |
| `EDITION` | `VARCHAR2(7)` | — | Edition code | Edition context |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

AWR database/instance inventory:

```sql
SELECT dbid,
       instance_number,
       db_name,
       db_unique_name,
       instance_name,
       host_name,
       version,
       database_role,
       parallel,
       cdb,
       edition,
       startup_time
FROM   dba_hist_database_instance
ORDER  BY dbid, instance_number, startup_time;
```

RAC instances in AWR:

```sql
SELECT dbid, instance_number, instance_name, host_name, startup_time
FROM   dba_hist_database_instance
WHERE  parallel = 'YES'
ORDER  BY dbid, instance_number;
```

#### E. Interpretation and Analysis

- `PARALLEL = 'YES'` means the database is RAC; AWR data has per-instance rows.
- `CDB = 'YES'` means multitenant; `CON_ID`/`CON_DBID` filtering matters.
- `DATABASE_ROLE` identifies primary/standby; standby AWR data may not exist or may be limited.
- `VERSION` matters when interpreting view/column availability.
- `STARTUP_TIME` marks a counter reset; compare with `DBA_HIST_SNAPSHOT.STARTUP_TIME`.

#### F. Related Views

- `DBA_HIST_SNAPSHOT` — snapshot intervals.
- `V$DATABASE` / `V$INSTANCE` — current identity.
- `DBA_HIST_WR_CONTROL` — AWR settings.
- `CDB_HIST_DATABASE_INSTANCE` — whole-CDB variant where available.

#### G. Limitations

- Historical metadata may not include every database/instance if AWR data was imported.
- Edition/role/CDB columns are release-dependent.
- It does not show current status.
- Query context and repository contents affect visible rows.

---

### 14.6 DBA_HIST_SYSSTAT

#### A. Overview

- **Full name:** `DBA_HIST_SYSSTAT`
- **Category:** Historical performance (AWR system statistics).
- **Purpose:** Snapshot values of `V$SYSSTAT` (and some OLAP statistics).
- **Type:** Historical AWR view.
- **Scope:** Instance/snapshot/statistic.
- **Currency:** Historical.

**Licensing:** Diagnostics Pack (not one of the exempt views).

#### B. What Information It Exposes

`DBA_HIST_SYSSTAT` stores the cumulative value of each system statistic at each snapshot:

- statistic name/ID;
- value at the snapshot;
- database/instance/snapshot identifiers;
- container IDs.

It is the historical counterpart of `V$SYSSTAT`. To get a rate, subtract values between snapshots and divide by elapsed seconds. AWR does not store a precomputed delta for SYSSTAT, so your query must do it.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SNAP_ID` | `NUMBER` | — | Snapshot ID | Join key |
| `DBID` | `NUMBER` | — | Database ID | Join key |
| `INSTANCE_NUMBER` | `NUMBER` | — | Instance number | Join key |
| `STAT_ID` | `NUMBER` | — | Statistic ID | Internal |
| `STAT_NAME` | `VARCHAR2(64)` | — | Statistic name | Stable filter key |
| `VALUE` | `NUMBER` | stat-specific | Value at the snapshot | Cumulative; difference for rate |
| `CON_DBID` | `NUMBER` | — | PDB database ID | Multitenant |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Statistic values over time:

```sql
SELECT s.snap_id,
       s.begin_interval_time,
       h.value
FROM   dba_hist_sysstat h
JOIN   dba_hist_snapshot s
       ON s.snap_id = h.snap_id
      AND s.dbid = h.dbid
      AND s.instance_number = h.instance_number
WHERE  h.stat_name = 'redo size'
AND    h.dbid = :dbid
AND    h.instance_number = :inst
AND    s.end_interval_time > SYSTIMESTAMP - INTERVAL '1' DAY
ORDER  BY s.snap_id;
```

Rate per second between snapshots:

```sql
WITH x AS (
  SELECT h.snap_id,
         h.value,
         s.begin_interval_time,
         s.end_interval_time,
         (CAST(s.end_interval_time AS DATE) - CAST(s.begin_interval_time AS DATE)) * 86400 AS elapsed_seconds
  FROM   dba_hist_sysstat h
  JOIN   dba_hist_snapshot s
         ON s.snap_id = h.snap_id
        AND s.dbid = h.dbid
        AND s.instance_number = h.instance_number
  WHERE  h.stat_name = 'physical reads'
  AND    h.dbid = :dbid
  AND    h.instance_number = :inst
)
SELECT snap_id,
       begin_interval_time,
       value - LAG(value) OVER (ORDER BY snap_id) AS delta,
       ROUND((value - LAG(value) OVER (ORDER BY snap_id)) /
             NULLIF(elapsed_seconds, 0), 2) AS per_second
FROM   x
ORDER  BY snap_id;
```

#### E. Interpretation and Analysis

- Values are cumulative **at the snapshot**, not interval sums. Difference consecutive snapshots for interval activity.
- Check `DBA_HIST_SNAPSHOT.STARTUP_TIME` for restarts; a negative delta usually means a counter reset.
- Normalize by the actual interval seconds from `BEGIN_INTERVAL_TIME`/`END_INTERVAL_TIME`; snapshot intervals are not always exactly 60 minutes.
- `STAT_NAME` is the stable key; `STAT_ID` can vary across releases.
- Missing snapshots create gaps; `LAG` may span a longer interval, so use the elapsed seconds, not a fixed assumption.

#### F. Related Views

- `DBA_HIST_SNAPSHOT` — interval bounds.
- `V$SYSSTAT` — live cumulative values.
- `DBA_HIST_SYSTEM_EVENT` — wait-event history.
- `DBA_HIST_SYS_TIME_MODEL` — time-model history.
- `DBA_HIST_SYSMETRIC_SUMMARY` — precomputed rate metrics.

#### G. Limitations

- Diagnostics Pack license required.
- Snapshot interval limits resolution.
- No precomputed deltas; you must calculate them.
- Missing/error snapshots affect results.
- Unit depends on the statistic; the view does not encode units.
- RAC requires per-instance analysis; aggregating across instances can be misleading.

---

### 14.7 DBA_HIST_SYSTEM_EVENT

#### A. Overview

- **Full name:** `DBA_HIST_SYSTEM_EVENT`
- **Category:** Historical performance (AWR wait events).
- **Purpose:** Snapshot values of `V$SYSTEM_EVENT`: total waits, timeouts, time waited (microseconds), and foreground variants, by event and wait class.
- **Type:** Historical AWR view.
- **Scope:** Instance/snapshot/event.
- **Currency:** Historical.

**Licensing:** Diagnostics Pack.

#### B. What Information It Exposes

This view stores historical wait-event totals. It is used to answer: *Which wait events dominated during a past interval?* Values are cumulative at each snapshot; difference consecutive snapshots for interval wait time.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SNAP_ID` | `NUMBER` | — | Snapshot ID | Join key |
| `DBID` | `NUMBER` | — | Database ID | Join key |
| `INSTANCE_NUMBER` | `NUMBER` | — | Instance number | Join key |
| `EVENT_ID` | `NUMBER` | — | Event ID | Internal |
| `EVENT_NAME` | `VARCHAR2(64)` | — | Event name | Filter/group |
| `WAIT_CLASS_ID` | `NUMBER` | — | Wait class ID | Join key |
| `WAIT_CLASS` | `VARCHAR2(64)` | — | Wait class | Grouping |
| `TOTAL_WAITS` | `NUMBER` | waits | Cumulative waits | Difference for interval |
| `TOTAL_TIMEOUTS` | `NUMBER` | waits | Cumulative timeouts | Difference |
| `TIME_WAITED_MICRO` | `NUMBER` | microseconds | Cumulative wait time | Difference for interval |
| `TOTAL_WAITS_FG` | `NUMBER` | waits | Foreground waits | Difference |
| `TOTAL_TIMEOUTS_FG` | `NUMBER` | waits | Foreground timeouts | Difference |
| `TIME_WAITED_MICRO_FG` | `NUMBER` | microseconds | Foreground wait time | Difference |
| `CON_DBID` | `NUMBER` | — | PDB database ID | Multitenant |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Top wait events in one snapshot interval:

```sql
WITH e AS (
  SELECT h.snap_id,
         h.event_name,
         h.wait_class,
         h.time_waited_micro,
         LAG(h.time_waited_micro) OVER (PARTITION BY h.event_name ORDER BY h.snap_id) AS prev_time,
         h.total_waits,
         LAG(h.total_waits) OVER (PARTITION BY h.event_name ORDER BY h.snap_id) AS prev_waits
  FROM   dba_hist_system_event h
  WHERE  h.dbid = :dbid
  AND    h.instance_number = :inst
  AND    h.snap_id BETWEEN :begin_snap AND :end_snap
)
SELECT event_name,
       wait_class,
       SUM(time_waited_micro - prev_time) / 1000000 AS seconds,
       SUM(total_waits - prev_waits) AS waits
FROM   e
WHERE  prev_time IS NOT NULL
AND    wait_class <> 'Idle'
GROUP  BY event_name, wait_class
ORDER  BY seconds DESC
FETCH FIRST 20 ROWS ONLY;
```

Wait time by class for a snapshot:

```sql
SELECT wait_class,
       SUM(time_waited_micro) / 1000000 AS seconds
FROM   dba_hist_system_event
WHERE  snap_id = :snap_id
AND    dbid = :dbid
AND    instance_number = :inst
AND    wait_class <> 'Idle'
GROUP  BY wait_class
ORDER  BY seconds DESC;
```

#### E. Interpretation and Analysis

- Difference consecutive snapshots per event; a simple `SUM` over a range sums cumulative values and is wrong.
- Use `TIME_WAITED_MICRO` for precision; `TIME_WAITED` is not present in this view (the microsecond column is the reliable one).
- Exclude `Idle` for performance analysis.
- Compare interval wait time with DB time for the same interval to get wait-class percentages.
- A wait event that appears only in some snapshots may be a transient issue; ASH can localize it further.

#### F. Related Views

- `DBA_HIST_SNAPSHOT` — interval bounds.
- `DBA_HIST_SYS_TIME_MODEL` — DB time/CPU for the denominator.
- `DBA_HIST_ACTIVE_SESS_HISTORY` — ASH attribution.
- `V$SYSTEM_EVENT` — live cumulative values.
- `DBA_HIST_SYSMETRIC_SUMMARY` — wait-class metrics.

#### G. Limitations

- Diagnostics Pack license required.
- Snapshot resolution (60 min) hides short spikes.
- Cumulative values require differencing; resets/missing snapshots complicate.
- Event/class names can change across releases.
- RAC per-instance analysis is required.

---

### 14.8 DBA_HIST_SYSMETRIC_SUMMARY

#### A. Overview

- **Full name:** `DBA_HIST_SYSMETRIC_SUMMARY`
- **Category:** Historical performance (AWR system metrics summary).
- **Purpose:** Summary statistics (min/max/average/standard deviation) for system metrics over each snapshot interval.
- **Type:** Historical AWR view.
- **Scope:** Instance/snapshot/metric.
- **Currency:** Historical.

**Licensing:** Diagnostics Pack.

#### B. What Information It Exposes

This view stores, per snapshot and metric:

- metric name/unit;
- number of intervals observed;
- minimum/maximum/average/standard deviation;
- sum of squares;
- PDB/container identity.

It is the historical counterpart of `V$SYSMETRIC_SUMMARY` for the "System Metrics Long Duration" group. Metrics include CPU utilization, average active sessions, physical reads/writes per second, logons, executions, and many others.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SNAP_ID` | `NUMBER` | — | Snapshot ID | Join key |
| `DBID` | `NUMBER` | — | Database ID | Join key |
| `INSTANCE_NUMBER` | `NUMBER` | — | Instance number | Join key |
| `BEGIN_TIME` | `DATE` | date/time | Interval begin | Time filter |
| `END_TIME` | `DATE` | date/time | Interval end | Time filter |
| `INTSIZE` | `NUMBER` | hundredths of a second | Interval size | Sampling interval |
| `GROUP_ID` | `NUMBER` | — | Metric group | Grouping |
| `METRIC_ID` | `NUMBER` | — | Metric ID | Internal |
| `METRIC_NAME` | `VARCHAR2(64)` | — | Metric name | Filter/group |
| `METRIC_UNIT` | `VARCHAR2(64)` | — | Unit | Units |
| `NUM_INTERVAL` | `NUMBER` | count | Intervals observed | Data quality |
| `MINVAL` | `NUMBER` | metric-specific | Minimum value | Distribution |
| `MAXVAL` | `NUMBER` | metric-specific | Maximum value | Distribution |
| `AVERAGE` | `NUMBER` | metric-specific | Average value | Central tendency |
| `STANDARD_DEVIATION` | `NUMBER` | metric-specific | Standard deviation | Variability |
| `SUM_SQUARES` | `NUMBER` | — | Sum of squared deviations | Variability |
| `CON_DBID` | `NUMBER` | — | PDB database ID | Multitenant |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Average active sessions over time:

```sql
SELECT s.begin_time,
       m.metric_name,
       m.average,
       m.maxval,
       m.metric_unit
FROM   dba_hist_sysmetric_summary m
JOIN   dba_hist_snapshot s
       ON s.snap_id = m.snap_id
      AND s.dbid = m.dbid
      AND s.instance_number = m.instance_number
WHERE  m.metric_name = 'Average Active Sessions'
AND    m.dbid = :dbid
AND    m.instance_number = :inst
AND    s.end_interval_time > SYSTIMESTAMP - INTERVAL '1' DAY
ORDER  BY s.snap_id;
```

Host CPU utilization:

```sql
SELECT s.begin_time,
       m.metric_name,
       ROUND(m.average, 2) AS avg_pct,
       ROUND(m.maxval, 2) AS max_pct,
       m.metric_unit
FROM   dba_hist_sysmetric_summary m
JOIN   dba_hist_snapshot s
       ON s.snap_id = m.snap_id
      AND s.dbid = m.dbid
      AND s.instance_number = m.instance_number
WHERE  m.metric_name IN ('Host CPU Utilization (%)',
                         'Database CPU Time Ratio',
                         'Database Wait Time Ratio')
AND    s.end_interval_time > SYSTIMESTAMP - INTERVAL '1' DAY
ORDER  BY s.begin_time, m.metric_name;
```

Metrics with high variability:

```sql
SELECT metric_name,
       ROUND(AVG(average), 2) AS avg_value,
       ROUND(AVG(standard_deviation), 2) AS avg_stddev,
       ROUND(MAX(maxval), 2) AS max_value
FROM   dba_hist_sysmetric_summary
WHERE  snap_id BETWEEN :begin_snap AND :end_snap
AND    dbid = :dbid
AND    instance_number = :inst
GROUP  BY metric_name
ORDER  BY avg_stddev DESC;
```

#### E. Interpretation and Analysis

- `AVERAGE` is the interval average; `MAXVAL` catches peaks that the average hides.
- Metric names/units are the stable keys; `METRIC_ID` is internal.
- `NUM_INTERVAL` less than expected may indicate missing samples; check data quality.
- Precomputed metrics are convenient but may not match a rate you calculate from raw counters due to interval alignment and sampling.
- Use this view for workload trends; use ASH for attribution.

#### F. Related Views

- `DBA_HIST_SYSMETRIC_HISTORY` — individual metric values.
- `V$SYSMETRIC_SUMMARY` / `V$SYSMETRIC_HISTORY` — live equivalents.
- `DBA_HIST_SNAPSHOT` — interval context.
- `DBA_HIST_SYSSTAT` / `DBA_HIST_SYSTEM_EVENT` — raw counters/events.
- `DBA_HIST_ACTIVE_SESS_HISTORY` — ASH.

#### G. Limitations

- Diagnostics Pack license required.
- Metric availability varies by release/edition/configuration.
- Aggregated over the snapshot interval; short spikes may be diluted (use `MAXVAL`/ASH).
- `SUM_SQUARES`/standard deviation semantics should be used carefully.
- PDB metrics require `CON_DBID`/`CON_ID` filtering.

---

### 14.9 DBA_HIST_SYSMETRIC_HISTORY

#### A. Overview

- **Full name:** `DBA_HIST_SYSMETRIC_HISTORY`
- **Category:** Historical performance (AWR system metrics history).
- **Purpose:** Historical values of system metrics at their sampling intervals (snapshots of `V$SYSMETRIC_HISTORY`).
- **Type:** Historical AWR view.
- **Scope:** Instance/metric/interval.
- **Currency:** Historical.

**Licensing:** Diagnostics Pack.

#### B. What Information It Exposes

Unlike the summary view, this view stores individual metric values over time:

- snapshot/interval identity;
- metric name/unit;
- value;
- PDB/container identity.

It is used for finer-grained historical trends of system metrics (subject to AWR/ASH retention).

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SNAP_ID` | `NUMBER` | — | Snapshot ID | Join key |
| `DBID` | `NUMBER` | — | Database ID | Join key |
| `INSTANCE_NUMBER` | `NUMBER` | — | Instance number | Join key |
| `BEGIN_TIME` | `DATE` | date/time | Interval begin | Time filter |
| `END_TIME` | `DATE` | date/time | Interval end | Time filter |
| `INTSIZE` | `NUMBER` | hundredths of a second | Interval size | Sampling |
| `GROUP_ID` | `NUMBER` | — | Metric group | Grouping |
| `METRIC_ID` | `NUMBER` | — | Metric ID | Internal |
| `METRIC_NAME` | `VARCHAR2(64)` | — | Metric name | Filter/group |
| `VALUE` | `NUMBER` | metric-specific | Metric value | Time series |
| `METRIC_UNIT` | `VARCHAR2(64)` | — | Unit | Units |
| `CON_DBID` | `NUMBER` | — | PDB database ID | Multitenant |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Metric time series:

```sql
SELECT begin_time,
       metric_name,
       value,
       metric_unit
FROM   dba_hist_sysmetric_history
WHERE  metric_name = 'Average Active Sessions'
AND    dbid = :dbid
AND    instance_number = :inst
AND    begin_time > SYSDATE - 1
ORDER  BY begin_time;
```

Compare two metrics over time:

```sql
SELECT begin_time,
       MAX(CASE WHEN metric_name = 'Average Active Sessions' THEN value END) AS aas,
       MAX(CASE WHEN metric_name = 'Host CPU Utilization (%)' THEN value END) AS host_cpu_pct
FROM   dba_hist_sysmetric_history
WHERE  dbid = :dbid
AND    instance_number = :inst
AND    begin_time > SYSDATE - 1
GROUP  BY begin_time
ORDER  BY begin_time;
```

#### E. Interpretation and Analysis

- This view has more granular values than the summary view; use it for trend shape and spikes.
- Metric sampling intervals/`INTSIZE` matter; do not compare values from different interval groups directly.
- Some metrics are computed per second and some are percentages; always read `METRIC_UNIT`.
- AWR retention limits history.
- Use ASH for per-session attribution of a spike.

#### F. Related Views

- `DBA_HIST_SYSMETRIC_SUMMARY` — interval summary.
- `V$SYSMETRIC_HISTORY` — live history.
- `DBA_HIST_SNAPSHOT` — interval context.
- `DBA_HIST_ACTIVE_SESS_HISTORY` — ASH.
- `DBA_HIST_SYS_TIME_MODEL` — DB time/CPU.

#### G. Limitations

- Diagnostics Pack license required.
- Metric availability/interval groups vary by release.
- Retention follows AWR; older values are purged.
- Values can be missing for some intervals.
- PDB filtering requires `CON_DBID`/`CON_ID`.

---

### 14.10 DBA_HIST_ACTIVE_SESS_HISTORY

#### A. Overview

- **Full name:** `DBA_HIST_ACTIVE_SESS_HISTORY`
- **Category:** Historical performance (persistent ASH).
- **Purpose:** ASH samples flushed to AWR, retained according to AWR retention.
- **Type:** Historical AWR view.
- **Scope:** Session sample.
- **Currency:** Historical.

**Licensing:** Diagnostics Pack (ASH functionality).

#### B. What Information It Exposes

This is the historical version of `V$ACTIVE_SESSION_HISTORY`. It records, for each active-session sample:

- snapshot/sample/time;
- session identity/type/user;
- SQL ID/child/plan/execution;
- wait event/class/state/parameters;
- blocking session/instance;
- module/action/program/machine/service;
- PGA/temp allocation;
- delta time/I/O metrics (`TM_DELTA_*`, `DELTA_*`).

It is the primary view for post-incident analysis: *What was the database doing at 02:15?*

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SNAP_ID` | `NUMBER` | — | Snapshot ID | Join key |
| `DBID` | `NUMBER` | — | Database ID | Join key |
| `INSTANCE_NUMBER` | `NUMBER` | — | Instance number | Join key |
| `SAMPLE_ID` | `NUMBER` | — | Sample ID | Identity |
| `SAMPLE_TIME` | `TIMESTAMP(3)` | date/time | Sample time | Time filter |
| `SAMPLE_TIME_UTC` | `TIMESTAMP(3)` | date/time | UTC sample time | Global correlation |
| `SESSION_ID` | `NUMBER` | — | Session ID | Joins to `V$SESSION.SID` |
| `SESSION_SERIAL#` | `NUMBER` | — | Session serial | Session identity |
| `SESSION_TYPE` | `VARCHAR2(10)` | — | `FOREGROUND`/`BACKGROUND` | Workload |
| `USER_ID` | `NUMBER` | — | Oracle user ID | Attribution |
| `SQL_ID` | `VARCHAR2(13)` | — | SQL identifier | Join to SQL views |
| `SQL_CHILD_NUMBER` | `NUMBER` | — | Child cursor | Plan identity |
| `SQL_OPCODE` | `NUMBER` | — | SQL operation code | Command type |
| `SQL_OPNAME` | `VARCHAR2(64)` | — | SQL operation name | Command type |
| `SQL_PLAN_HASH_VALUE` | `NUMBER` | — | Plan hash | Plan identity |
| `SQL_EXEC_ID` | `NUMBER` | — | Execution ID | Execution identity |
| `SQL_EXEC_START` | `DATE` | date/time | Execution start | Execution identity |
| `EVENT` | `VARCHAR2(64)` | — | Wait event | `NULL` when on CPU |
| `EVENT_ID` | `NUMBER` | — | Event ID | Internal |
| `WAIT_CLASS` | `VARCHAR2(64)` | — | Wait class | Grouping |
| `WAIT_CLASS_ID` | `NUMBER` | — | Wait class ID | Join key |
| `SESSION_STATE` | `VARCHAR2(7)` | — | `WAITING`/`ON CPU` | CPU vs wait |
| `TIME_WAITED` | `NUMBER` | microseconds | Time waited | Duration |
| `P1`/`P2`/`P3` | `NUMBER` | — | Wait parameters | Event-specific |
| `P1TEXT`/`P2TEXT`/`P3TEXT` | `VARCHAR2(64)` | — | Parameter descriptions | Decode |
| `BLOCKING_SESSION_STATUS` | `VARCHAR2(11)` | — | Blocker status | Usability |
| `BLOCKING_SESSION` | `NUMBER` | — | Blocking session ID | Same-instance blocker |
| `BLOCKING_SESSION_SERIAL#` | `NUMBER` | — | Blocker serial | Blocker identity |
| `BLOCKING_INST_ID` | `NUMBER` | — | Blocker instance | RAC |
| `MODULE` | `VARCHAR2(64)` | — | Module | Attribution |
| `ACTION` | `VARCHAR2(64)` | — | Action | Attribution |
| `PROGRAM` | `VARCHAR2(64)` | — | Program | Attribution |
| `MACHINE` | `VARCHAR2(64)` | — | Client machine | Attribution |
| `PGA_ALLOCATED` | `NUMBER` | bytes | PGA allocated | Memory attribution |
| `TEMP_SPACE_ALLOCATED` | `NUMBER` | bytes | Temp space allocated | Temp attribution |
| `CON_DBID` | `NUMBER` | — | PDB database ID | Multitenant |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Top wait classes during an interval:

```sql
SELECT NVL(wait_class, 'CPU') AS wait_class,
       COUNT(*) AS samples
FROM   dba_hist_active_sess_history
WHERE  sample_time BETWEEN TIMESTAMP '2026-11-08 13:00:00'
                       AND TIMESTAMP '2026-11-08 14:00:00'
AND    session_type = 'FOREGROUND'
GROUP  BY NVL(wait_class, 'CPU')
ORDER  BY samples DESC;
```

Top SQL during an interval:

```sql
SELECT sql_id,
       COUNT(*) AS samples
FROM   dba_hist_active_sess_history
WHERE  sample_time BETWEEN TIMESTAMP '2026-11-08 13:00:00'
                       AND TIMESTAMP '2026-11-08 14:00:00'
AND    session_type = 'FOREGROUND'
AND    sql_id IS NOT NULL
GROUP  BY sql_id
ORDER  BY samples DESC
FETCH FIRST 20 ROWS ONLY;
```

Activity by module:

```sql
SELECT NVL(module, '(none)') AS module,
       COUNT(*) AS samples
FROM   dba_hist_active_sess_history
WHERE  sample_time > SYSTIMESTAMP - INTERVAL '1' HOUR
AND    session_type = 'FOREGROUND'
GROUP  BY NVL(module, '(none)')
ORDER  BY samples DESC;
```

Blocking chains in history:

```sql
SELECT blocking_session,
       blocking_session_serial#,
       COUNT(*) AS samples
FROM   dba_hist_active_sess_history
WHERE  sample_time > SYSTIMESTAMP - INTERVAL '1' HOUR
AND    blocking_session IS NOT NULL
GROUP  BY blocking_session, blocking_session_serial#
ORDER  BY samples DESC;
```

Join to a specific snapshot:

```sql
SELECT a.sample_time,
       a.session_id,
       a.sql_id,
       a.event,
       a.wait_class,
       a.session_state
FROM   dba_hist_active_sess_history a
WHERE  a.snap_id = :snap_id
AND    a.dbid = :dbid
AND    a.instance_number = :inst
AND    a.session_type = 'FOREGROUND'
ORDER  BY a.sample_time, a.session_id;
```

#### E. Interpretation and Analysis

- Sample counts approximate active-session time; use them for distribution, not exact duration.
- `SESSION_STATE = 'ON CPU'` rows have `EVENT = NULL`; group them as `CPU`.
- Filter `SESSION_TYPE = 'FOREGROUND'` to focus on user workload; background samples can dominate on an idle system.
- `BLOCKING_SESSION`/`BLOCKING_INST_ID` identify blockers; `GLOBAL` status means another instance.
- `SQL_ID`/`SQL_CHILD_NUMBER`/`SQL_PLAN_HASH_VALUE` attribute activity to SQL/plan; join to `DBA_HIST_SQLSTAT`/`DBA_HIST_SQL_PLAN` for details.
- `MODULE`/`ACTION`/`MACHINE`/`SERVICE` provide application attribution if the application sets them.
- `TM_DELTA_*`/`DELTA_*` columns provide time/I/O deltas for the sample; use with care and check units.
- For a snapshot-level join, the docs recommend `DBA_HIST_ASH_SNAPSHOT`, not `DBA_HIST_SNAPSHOT`, because ASH snapshots may differ.

#### F. Related Views

- `V$ACTIVE_SESSION_HISTORY` — in-memory ASH.
- `DBA_HIST_ASH_SNAPSHOT` — ASH snapshot helper.
- `DBA_HIST_SNAPSHOT` — AWR snapshot intervals.
- `DBA_HIST_SQLSTAT` / `DBA_HIST_SQL_PLAN` / `DBA_HIST_SQLTEXT` — SQL detail.
- `DBA_HIST_SYSTEM_EVENT` — aggregate waits.
- `DBA_HIST_SYSMETRIC_SUMMARY` — metrics.

#### G. Limitations

- Diagnostics Pack license required.
- Retention follows AWR; in-memory ASH is shorter.
- Sample-based estimates have statistical error.
- Only active sessions are sampled.
- Snapshot joins should use `DBA_HIST_ASH_SNAPSHOT` per documentation; `SNAP_ID` semantics can be subtle.
- RAC/multitenant filtering by `INSTANCE_NUMBER`/`CON_ID` is essential.

---

### 14.11 DBA_HIST_SQLSTAT

#### A. Overview

- **Full name:** `DBA_HIST_SQLSTAT`
- **Category:** Historical performance (AWR SQL statistics).
- **Purpose:** SQL execution statistics per snapshot, with cumulative (`*_TOTAL`) and interval (`*_DELTA`) values, plan identity, parsing schema, module/action, and optimizer context.
- **Type:** Historical AWR view.
- **Scope:** SQL statement/plan/snapshot/instance.
- **Currency:** Historical.

**Licensing:** Diagnostics Pack.

#### B. What Information It Exposes

`DBA_HIST_SQLSTAT` is the historical counterpart of `V$SQL`/`V$SQLSTATS`, but at snapshot granularity. It stores:

- SQL ID, plan hash, parsing schema, module/action, SQL profile;
- executions, parse calls, fetches, rows processed;
- buffer gets, disk reads, direct writes, physical read/write requests/bytes;
- CPU time, elapsed time, I/O wait, cluster wait, application wait, concurrency wait, PL/SQL/Java time;
- sorts, loads, invalidations, parallel server executions;
- bind data (if captured);
- `*_DELTA` values for interval analysis.

AWR captures a top-N set of SQL statements per snapshot (controlled by `TOPNSQL`), so not every statement is necessarily present.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SNAP_ID` | `NUMBER` | — | Snapshot ID | Join key |
| `DBID` | `NUMBER` | — | Database ID | Join key |
| `INSTANCE_NUMBER` | `NUMBER` | — | Instance number | Join key |
| `SQL_ID` | `VARCHAR2(13)` | — | SQL identifier | Join key |
| `PLAN_HASH_VALUE` | `NUMBER` | — | Plan hash | Plan identity |
| `PARSING_SCHEMA_NAME` | `VARCHAR2(128)` | — | Parsing schema | Attribution |
| `MODULE` | `VARCHAR2(64)` | — | Module at first parse | Attribution |
| `ACTION` | `VARCHAR2(64)` | — | Action at first parse | Attribution |
| `SQL_PROFILE` | `VARCHAR2(64)` | — | SQL profile | Plan management |
| `OPTIMIZER_COST` | `NUMBER` | cost | Optimizer cost | Plan cost |
| `OPTIMIZER_MODE` | `VARCHAR2(10)` | — | Optimizer mode | Environment |
| `OPTIMIZER_ENV_HASH_VALUE` | `NUMBER` | — | Optimizer environment hash | Environment |
| `EXECUTIONS_TOTAL` | `NUMBER` | count | Cumulative executions | Total |
| `EXECUTIONS_DELTA` | `NUMBER` | count | Interval executions | Rate |
| `PARSE_CALLS_TOTAL` | `NUMBER` | count | Cumulative parse calls | Total |
| `PARSE_CALLS_DELTA` | `NUMBER` | count | Interval parse calls | Rate |
| `FETCHES_TOTAL` | `NUMBER` | count | Cumulative fetches | Total |
| `FETCHES_DELTA` | `NUMBER` | count | Interval fetches | Rate |
| `ROWS_PROCESSED_TOTAL` | `NUMBER` | rows | Cumulative rows | Total |
| `ROWS_PROCESSED_DELTA` | `NUMBER` | rows | Interval rows | Rate |
| `BUFFER_GETS_TOTAL` | `NUMBER` | blocks | Cumulative buffer gets | Total |
| `BUFFER_GETS_DELTA` | `NUMBER` | blocks | Interval buffer gets | Rate |
| `DISK_READS_TOTAL` | `NUMBER` | blocks | Cumulative disk reads | Total |
| `DISK_READS_DELTA` | `NUMBER` | blocks | Interval disk reads | Rate |
| `DIRECT_WRITES_TOTAL` | `NUMBER` | blocks | Cumulative direct writes | Total |
| `DIRECT_WRITES_DELTA` | `NUMBER` | blocks | Interval direct writes | Rate |
| `PHYSICAL_READ_REQUESTS_TOTAL` | `NUMBER` | requests | Cumulative physical read requests | Total |
| `PHYSICAL_READ_REQUESTS_DELTA` | `NUMBER` | requests | Interval read requests | Rate |
| `PHYSICAL_READ_BYTES_TOTAL` | `NUMBER` | bytes | Cumulative bytes read | Total |
| `PHYSICAL_READ_BYTES_DELTA` | `NUMBER` | bytes | Interval bytes read | Rate |
| `PHYSICAL_WRITE_REQUESTS_TOTAL` | `NUMBER` | requests | Cumulative write requests | Total |
| `PHYSICAL_WRITE_REQUESTS_DELTA` | `NUMBER` | requests | Interval write requests | Rate |
| `PHYSICAL_WRITE_BYTES_TOTAL` | `NUMBER` | bytes | Cumulative bytes written | Total |
| `PHYSICAL_WRITE_BYTES_DELTA` | `NUMBER` | bytes | Interval bytes written | Rate |
| `IO_INTERCONNECT_BYTES_TOTAL` | `NUMBER` | bytes | Cumulative interconnect bytes | RAC |
| `IO_INTERCONNECT_BYTES_DELTA` | `NUMBER` | bytes | Interval interconnect bytes | RAC |
| `CPU_TIME_TOTAL` | `NUMBER` | microseconds | Cumulative CPU time | Total |
| `CPU_TIME_DELTA` | `NUMBER` | microseconds | Interval CPU time | Rate |
| `ELAPSED_TIME_TOTAL` | `NUMBER` | microseconds | Cumulative elapsed time | Total |
| `ELAPSED_TIME_DELTA` | `NUMBER` | microseconds | Interval elapsed time | Rate |
| `IOWAIT_TOTAL` | `NUMBER` | microseconds | Cumulative I/O wait | Total |
| `IOWAIT_DELTA` | `NUMBER` | microseconds | Interval I/O wait | Rate |
| `CLWAIT_TOTAL` | `NUMBER` | microseconds | Cumulative cluster wait | RAC |
| `CLWAIT_DELTA` | `NUMBER` | microseconds | Interval cluster wait | RAC |
| `APWAIT_TOTAL` | `NUMBER` | microseconds | Cumulative application wait | Total |
| `APWAIT_DELTA` | `NUMBER` | microseconds | Interval application wait | Rate |
| `CCWAIT_TOTAL` | `NUMBER` | microseconds | Cumulative concurrency wait | Total |
| `CCWAIT_DELTA` | `NUMBER` | microseconds | Interval concurrency wait | Rate |
| `PLSEXEC_TIME_TOTAL` | `NUMBER` | microseconds | Cumulative PL/SQL time | Total |
| `PLSEXEC_TIME_DELTA` | `NUMBER` | microseconds | Interval PL/SQL time | Rate |
| `JAVEXEC_TIME_TOTAL` | `NUMBER` | microseconds | Cumulative Java time | Total |
| `JAVEXEC_TIME_DELTA` | `NUMBER` | microseconds | Interval Java time | Rate |
| `SORTS_TOTAL` | `NUMBER` | count | Cumulative sorts | Total |
| `SORTS_DELTA` | `NUMBER` | count | Interval sorts | Rate |
| `LOADS_TOTAL` | `NUMBER` | count | Cumulative loads | Total |
| `LOADS_DELTA` | `NUMBER` | count | Interval loads | Rate |
| `INVALIDATIONS_TOTAL` | `NUMBER` | count | Cumulative invalidations | Total |
| `INVALIDATIONS_DELTA` | `NUMBER` | count | Interval invalidations | Rate |
| `PX_SERVERS_EXECS_TOTAL` | `NUMBER` | count | Cumulative PX server executions | Total |
| `PX_SERVERS_EXECS_DELTA` | `NUMBER` | count | Interval PX server executions | Rate |
| `FORCE_MATCHING_SIGNATURE` | `NUMBER` | — | Literal-normalized signature | Grouping |
| `BIND_DATA` | `RAW(2000)` | — | Captured bind data | Bind values |
| `CON_DBID` | `NUMBER` | — | PDB database ID | Multitenant |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Top SQL by elapsed time in a snapshot range:

```sql
SELECT sql_id,
       plan_hash_value,
       SUM(executions_delta) AS executions,
       ROUND(SUM(elapsed_time_delta) / 1000000, 2) AS elapsed_seconds,
       ROUND(SUM(cpu_time_delta) / 1000000, 2)     AS cpu_seconds,
       SUM(buffer_gets_delta) AS buffer_gets,
       SUM(disk_reads_delta) AS disk_reads,
       ROUND(SUM(elapsed_time_delta) / NULLIF(SUM(executions_delta), 0) / 1000, 2) AS avg_elapsed_ms
FROM   dba_hist_sqlstat
WHERE  dbid = :dbid
AND    instance_number = :inst
AND    snap_id BETWEEN :begin_snap AND :end_snap
GROUP  BY sql_id, plan_hash_value
ORDER  BY elapsed_seconds DESC
FETCH FIRST 20 ROWS ONLY;
```

Top SQL by CPU time:

```sql
SELECT sql_id,
       plan_hash_value,
       SUM(executions_delta) AS executions,
       ROUND(SUM(cpu_time_delta) / 1000000, 2) AS cpu_seconds,
       SUM(buffer_gets_delta) AS buffer_gets,
       SUM(disk_reads_delta) AS disk_reads
FROM   dba_hist_sqlstat
WHERE  dbid = :dbid
AND    instance_number = :inst
AND    snap_id BETWEEN :begin_snap AND :end_snap
GROUP  BY sql_id, plan_hash_value
ORDER  BY cpu_seconds DESC
FETCH FIRST 20 ROWS ONLY;
```

SQL with plan changes across snapshots:

```sql
SELECT sql_id,
       COUNT(DISTINCT plan_hash_value) AS plans,
       MIN(snap_id) AS first_snap,
       MAX(snap_id) AS last_snap
FROM   dba_hist_sqlstat
WHERE  dbid = :dbid
AND    instance_number = :inst
AND    snap_id BETWEEN :begin_snap AND :end_snap
GROUP  BY sql_id
HAVING COUNT(DISTINCT plan_hash_value) > 1
ORDER  BY plans DESC;
```

Join to text and plan:

```sql
SELECT t.sql_id,
       t.sql_text,
       p.plan_hash_value,
       p.id,
       p.operation,
       p.options,
       p.object_name,
       p.cost,
       p.cardinality
FROM   dba_hist_sqltext t
LEFT   JOIN dba_hist_sql_plan p
       ON p.dbid = t.dbid
      AND p.sql_id = t.sql_id
WHERE  t.dbid = :dbid
AND    t.sql_id = :sql_id
ORDER  BY p.plan_hash_value, p.id;
```

#### E. Interpretation and Analysis

- `*_DELTA` values are the interval change; `*_TOTAL` is cumulative for the SQL statement. Use deltas for "what happened in this interval".
- AWR captures top-N SQL; a statement absent from `DBA_HIST_SQLSTAT` may still have run, just below the capture threshold.
- `ELAPSED_TIME_DELTA` includes waits and parallel worker time; `CPU_TIME_DELTA` is CPU only.
- Per-execution averages can be misleading when execution counts vary; a statement with one slow execution and thousands of fast ones has a misleading average.
- `PLAN_HASH_VALUE` distinguishes plans; a change in plan hash with a performance change is a strong lead.
- `PARSING_SCHEMA_NAME`/`MODULE`/`ACTION` attribute the statement.
- `BIND_DATA` may be captured depending on configuration; it is useful for bind-sensitive plans but can be large/sensitive.
- Compare `IOWAIT_DELTA`/`CLWAIT_DELTA`/`APWAIT_DELTA`/`CCWAIT_DELTA` with `ELAPSED_TIME_DELTA` to see where time went.

#### F. Related Views

- `DBA_HIST_SQLTEXT` — SQL text via `DBID`/`SQL_ID`.
- `DBA_HIST_SQL_PLAN` — plan via `DBID`/`SQL_ID`/`PLAN_HASH_VALUE`.
- `DBA_HIST_SNAPSHOT` — interval bounds.
- `DBA_HIST_ACTIVE_SESS_HISTORY` — ASH attribution.
- `DBA_HIST_SQL_BIND_METADATA` — bind metadata.
- `V$SQL` / `V$SQLSTATS` — live equivalents.
- `DBA_HIST_SQLSTAT` is also available as `CDB_HIST_SQLSTAT` in multitenant environments where available.

#### G. Limitations

- Diagnostics Pack license required.
- Top-N capture means incomplete SQL coverage.
- Snapshot resolution (default 60 min) hides short statements.
- `*_DELTA` can be affected by missing snapshots/restarts.
- Bind data may be absent or sensitive.
- RAC/multitenant aggregation needs `INSTANCE_NUMBER`/`CON_ID` handling.

---

### 14.12 DBA_HIST_SQLTEXT

#### A. Overview

- **Full name:** `DBA_HIST_SQLTEXT`
- **Category:** Historical performance (AWR SQL text).
- **Purpose:** SQL text for statements captured in AWR, keyed by `DBID` and `SQL_ID`.
- **Type:** Historical AWR view.
- **Scope:** SQL statement.
- **Currency:** Historical.

**Licensing:** Diagnostics Pack.

#### B. What Information It Exposes

This view stores the full SQL text (`CLOB`) and command type for captured SQL. It is the historical counterpart of `V$SQL.SQL_FULLTEXT` and is used when the live cursor is gone.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `DBID` | `NUMBER` | — | Database ID | Join key |
| `SQL_ID` | `VARCHAR2(13)` | — | SQL identifier | Join key |
| `SQL_TEXT` | `CLOB` | — | Full SQL text | Statement text |
| `COMMAND_TYPE` | `NUMBER` | — | Oracle command type | Statement class |
| `CON_DBID` | `NUMBER` | — | PDB database ID | Multitenant |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

SQL text for a captured statement:

```sql
SELECT sql_id, command_type, sql_text
FROM   dba_hist_sqltext
WHERE  dbid = :dbid
AND    sql_id = :sql_id;
```

Search captured SQL by text (use sparingly; CLOB search can be expensive):

```sql
SELECT sql_id, DBMS_LOB.SUBSTR(sql_text, 200, 1) AS text_snippet
FROM   dba_hist_sqltext
WHERE  dbid = :dbid
AND    DBMS_LOB.INSTR(sql_text, :search_text) > 0
FETCH FIRST 20 ROWS ONLY;
```

#### E. Interpretation and Analysis

- `SQL_TEXT` is a `CLOB`; display tools may truncate it.
- `COMMAND_TYPE` helps classify (SELECT, INSERT, UPDATE, etc.).
- A SQL ID can have multiple plans over time; text is statement-level, not plan-level.
- If a statement is not in AWR, its text is not here; use live `V$SQL`/`V$SQLSTATS` if the cursor still exists.

#### F. Related Views

- `DBA_HIST_SQLSTAT` — statistics.
- `DBA_HIST_SQL_PLAN` — plans.
- `DBA_HIST_SQL_BIND_METADATA` — binds.
- `V$SQL` / `V$SQLSTATS` — live text/stats.

#### G. Limitations

- Diagnostics Pack license required.
- Only captured SQL (top-N) is present.
- CLOB text can be large; search/filter carefully.
- SQL text may contain sensitive literals.
- Multitenant filtering may be required.

---

### 14.13 DBA_HIST_SQL_PLAN

#### A. Overview

- **Full name:** `DBA_HIST_SQL_PLAN`
- **Category:** Historical performance (AWR SQL plans).
- **Purpose:** Execution plans for SQL captured in AWR, keyed by `DBID`, `SQL_ID`, and `PLAN_HASH_VALUE`.
- **Type:** Historical AWR view.
- **Scope:** SQL plan step.
- **Currency:** Historical.

**Licensing:** Diagnostics Pack.

#### B. What Information It Exposes

This is the historical counterpart of `V$SQL_PLAN`: plan tree structure, operations, objects, cost/cardinality/bytes/time/temp space, predicates, and `OTHER_XML` metadata for each captured plan.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `DBID` | `NUMBER` | — | Database ID | Join key |
| `SQL_ID` | `VARCHAR2(13)` | — | SQL identifier | Join key |
| `PLAN_HASH_VALUE` | `NUMBER` | — | Plan hash | Join key |
| `ID` | `NUMBER` | — | Plan step ID | Tree |
| `OPERATION` | `VARCHAR2(30)` | — | Operation | Plan operation |
| `OPTIONS` | `VARCHAR2(30)` | — | Options | Operation variant |
| `OBJECT_OWNER` | `VARCHAR2(128)` | — | Object owner | Object access |
| `OBJECT_NAME` | `VARCHAR2(128)` | — | Object name | Object access |
| `OBJECT_TYPE` | `VARCHAR2(20)` | — | Object type | Object access |
| `PARENT_ID` | `NUMBER` | — | Parent step | Tree |
| `DEPTH` | `NUMBER` | — | Depth | Tree |
| `POSITION` | `NUMBER` | — | Sibling order | Display |
| `COST` | `NUMBER` | cost | Optimizer cost | Estimate |
| `CARDINALITY` | `NUMBER` | rows | Estimated rows | Estimate |
| `BYTES` | `NUMBER` | bytes | Estimated bytes | Estimate |
| `TIME` | `NUMBER` | seconds | Estimated elapsed time | Estimate |
| `TEMP_SPACE` | `NUMBER` | bytes | Estimated temp space | Estimate |
| `ACCESS_PREDICATES` | `VARCHAR2(4000)` | — | Access predicates | Decode |
| `FILTER_PREDICATES` | `VARCHAR2(4000)` | — | Filter predicates | Decode |
| `TIMESTAMP` | `DATE` | date/time | Plan timestamp | Plan age |
| `OTHER_XML` | `CLOB` | — | Plan metadata | Outline/profile/adaptive |
| `CON_DBID` | `NUMBER` | — | PDB database ID | Multitenant |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Display a historical plan:

```sql
SELECT id,
       parent_id,
       depth,
       position,
       LPAD(' ', depth * 2) || operation || ' ' || options AS operation,
       object_owner,
       object_name,
       cost,
       cardinality,
       bytes,
       access_predicates,
       filter_predicates
FROM   dba_hist_sql_plan
WHERE  dbid = :dbid
AND    sql_id = :sql_id
AND    plan_hash_value = :plan_hash
START WITH parent_id IS NULL
CONNECT BY PRIOR id = parent_id
ORDER SIBLINGS BY position;
```

Compare plans for a SQL ID:

```sql
SELECT plan_hash_value,
       COUNT(*) AS plan_steps,
       MAX(timestamp) AS last_seen
FROM   dba_hist_sql_plan
WHERE  dbid = :dbid
AND    sql_id = :sql_id
GROUP  BY plan_hash_value
ORDER  BY last_seen DESC;
```

Find full scans of a table in history:

```sql
SELECT sql_id, plan_hash_value, id, operation, options,
       object_owner, object_name, cost, cardinality
FROM   dba_hist_sql_plan
WHERE  dbid = :dbid
AND    object_name = :table_name
AND    operation = 'TABLE ACCESS'
AND    options = 'FULL'
ORDER  BY sql_id, plan_hash_value, id;
```

#### E. Interpretation and Analysis

- Historical plans let you compare what changed between two periods even after the cursor aged out.
- `PLAN_HASH_VALUE` groups plan steps; `FULL_PLAN_HASH_VALUE` is not in this historical view (verify in your release) but `PLAN_HASH_VALUE` is sufficient for most comparisons.
- Estimated `CARDINALITY`/`COST` can be compared with historical SQL stats and ASH to understand plan regressions.
- `OTHER_XML` can contain outline/profile/adaptive metadata; parse it only if needed.
- A statement can have multiple plans over time; join `DBA_HIST_SQLSTAT` on `SQL_ID` + `PLAN_HASH_VALUE` to see which plan was active in which snapshot.

#### F. Related Views

- `DBA_HIST_SQLSTAT` — statistics by SQL/plan/snapshot.
- `DBA_HIST_SQLTEXT` — text.
- `DBA_HIST_SQL_BIND_METADATA` — binds.
- `V$SQL_PLAN` — live plan.
- `DBA_HIST_ACTIVE_SESS_HISTORY` — ASH plan hash.

#### G. Limitations

- Diagnostics Pack license required.
- Only captured SQL/plans are present.
- `OTHER_XML` may be absent for some statements.
- Historical plans may not include every plan ever used if capture was incomplete.
- Multitenant filtering may be required.

---

### 14.14 DBA_HIST_SEG_STAT

#### A. Overview

- **Full name:** `DBA_HIST_SEG_STAT`
- **Category:** Historical performance (AWR segment statistics).
- **Purpose:** Historical segment-level statistics: logical/physical reads, writes, block changes, buffer busy/ITL/row-lock waits, space used/allocated, and more.
- **Type:** Historical AWR view.
- **Scope:** Segment/snapshot/instance.
- **Currency:** Historical.

**Licensing:** Exempt from the Diagnostics Pack per the licensing guide (one of the six listed views: `DBA_HIST_SNAPSHOT`, `DBA_HIST_DATABASE_INSTANCE`, `DBA_HIST_SNAP_ERROR`, `DBA_HIST_SEG_STAT`, `DBA_HIST_SEG_STAT_OBJ`, `DBA_HIST_UNDOSTAT`).

#### B. What Information It Exposes

`DBA_HIST_SEG_STAT` stores, per segment per snapshot:

- tablespace/object/data object IDs;
- logical/physical reads and writes;
- direct physical reads/writes;
- DB block changes;
- buffer busy/ITL/row-lock waits;
- space used/allocated;
- table scans;
- physical read/write requests;
- In-Memory/compression counters;
- `*_TOTAL` and `*_DELTA` variants.

It is used to find historical segment "hot spots" and growth.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SNAP_ID` | `NUMBER` | — | Snapshot ID | Join key |
| `DBID` | `NUMBER` | — | Database ID | Join key |
| `INSTANCE_NUMBER` | `NUMBER` | — | Instance number | Join key |
| `TS#` | `NUMBER` | — | Tablespace number | Location |
| `OBJ#` | `NUMBER` | — | Dictionary object ID | Join to `DBA_OBJECTS.OBJECT_ID` |
| `DATAOBJ#` | `NUMBER` | — | Data object ID | Segment identity |
| `CON_DBID` | `NUMBER` | — | PDB database ID | Multitenant |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |
| `LOGICAL_READS_TOTAL` | `NUMBER` | blocks | Cumulative logical reads | Total |
| `LOGICAL_READS_DELTA` | `NUMBER` | blocks | Interval logical reads | Hot spot |
| `PHYSICAL_READS_TOTAL` | `NUMBER` | blocks | Cumulative physical reads | Total |
| `PHYSICAL_READS_DELTA` | `NUMBER` | blocks | Interval physical reads | Hot spot |
| `PHYSICAL_WRITES_TOTAL` | `NUMBER` | blocks | Cumulative physical writes | Total |
| `PHYSICAL_WRITES_DELTA` | `NUMBER` | blocks | Interval physical writes | Hot spot |
| `PHYSICAL_READS_DIRECT_TOTAL` | `NUMBER` | blocks | Cumulative direct reads | Total |
| `PHYSICAL_READS_DIRECT_DELTA` | `NUMBER` | blocks | Interval direct reads | Direct I/O |
| `PHYSICAL_WRITES_DIRECT_TOTAL` | `NUMBER` | blocks | Cumulative direct writes | Total |
| `PHYSICAL_WRITES_DIRECT_DELTA` | `NUMBER` | blocks | Interval direct writes | Direct I/O |
| `DB_BLOCK_CHANGES_TOTAL` | `NUMBER` | blocks | Cumulative block changes | Total |
| `DB_BLOCK_CHANGES_DELTA` | `NUMBER` | blocks | Interval block changes | DML hot spot |
| `BUFFER_BUSY_WAITS_TOTAL` | `NUMBER` | waits | Cumulative buffer busy waits | Total |
| `BUFFER_BUSY_WAITS_DELTA` | `NUMBER` | waits | Interval buffer busy waits | Contention |
| `ITL_WAITS_TOTAL` | `NUMBER` | waits | Cumulative ITL waits | Total |
| `ITL_WAITS_DELTA` | `NUMBER` | waits | Interval ITL waits | Contention |
| `ROW_LOCK_WAITS_TOTAL` | `NUMBER` | waits | Cumulative row-lock waits | Total |
| `ROW_LOCK_WAITS_DELTA` | `NUMBER` | waits | Interval row-lock waits | Contention |
| `TABLE_SCANS_TOTAL` | `NUMBER` | scans | Cumulative table scans | Total |
| `TABLE_SCANS_DELTA` | `NUMBER` | scans | Interval table scans | Access pattern |
| `SPACE_USED_TOTAL` | `NUMBER` | bytes | Cumulative space used | Growth |
| `SPACE_USED_DELTA` | `NUMBER` | bytes | Interval space change | Growth |
| `SPACE_ALLOCATED_TOTAL` | `NUMBER` | bytes | Cumulative space allocated | Growth |
| `SPACE_ALLOCATED_DELTA` | `NUMBER` | bytes | Interval allocation change | Growth |
| `PHYSICAL_READ_REQUESTS_TOTAL` | `NUMBER` | requests | Cumulative read requests | Total |
| `PHYSICAL_READ_REQUESTS_DELTA` | `NUMBER` | requests | Interval read requests | I/O |
| `PHYSICAL_WRITE_REQUESTS_TOTAL` | `NUMBER` | requests | Cumulative write requests | Total |
| `PHYSICAL_WRITE_REQUESTS_DELTA` | `NUMBER` | requests | Interval write requests | I/O |
| `CHAIN_ROW_EXCESS_TOTAL` | `NUMBER` | rows | Cumulative chained row excess | Total |
| `CHAIN_ROW_EXCESS_DELTA` | `NUMBER` | rows | Interval chained row excess | Row migration |

#### D. Example SQL Queries

Top segments by logical reads in a snapshot:

```sql
SELECT o.owner,
       o.object_name,
       o.object_type,
       s.obj#,
       s.dataobj#,
       s.logical_reads_delta,
       s.physical_reads_delta,
       s.buffer_busy_waits_delta,
       s.row_lock_waits_delta,
       s.space_used_delta
FROM   dba_hist_seg_stat s
LEFT   JOIN dba_objects o
       ON o.object_id = s.obj#
WHERE  s.snap_id = :snap_id
AND    s.dbid = :dbid
AND    s.instance_number = :inst
ORDER  BY s.logical_reads_delta DESC
FETCH FIRST 20 ROWS ONLY;
```

Top segments by physical reads over a range:

```sql
SELECT o.owner,
       o.object_name,
       o.object_type,
       SUM(s.physical_reads_delta) AS physical_reads,
       SUM(s.logical_reads_delta)  AS logical_reads,
       SUM(s.buffer_busy_waits_delta) AS buffer_busy_waits
FROM   dba_hist_seg_stat s
LEFT   JOIN dba_objects o ON o.object_id = s.obj#
WHERE  s.dbid = :dbid
AND    s.instance_number = :inst
AND    s.snap_id BETWEEN :begin_snap AND :end_snap
GROUP  BY o.owner, o.object_name, o.object_type
ORDER  BY physical_reads DESC
FETCH FIRST 20 ROWS ONLY;
```

Segment growth:

```sql
SELECT o.owner,
       o.object_name,
       o.object_type,
       SUM(s.space_used_delta) AS space_used_change_bytes
FROM   dba_hist_seg_stat s
LEFT   JOIN dba_objects o ON o.object_id = s.obj#
WHERE  s.dbid = :dbid
AND    s.instance_number = :inst
AND    s.snap_id BETWEEN :begin_snap AND :end_snap
GROUP  BY o.owner, o.object_name, o.object_type
HAVING SUM(s.space_used_delta) > 0
ORDER  BY space_used_change_bytes DESC
FETCH FIRST 20 ROWS ONLY;
```

#### E. Interpretation and Analysis

- `*_DELTA` is the interval change; `*_TOTAL` is cumulative since instance startup.
- `OBJ#` joins to `DBA_OBJECTS.OBJECT_ID`; for partitioned objects, `DATAOBJ#` identifies the partition/subobject. Use `DBA_HIST_SEG_STAT_OBJ` for segment name resolution where available.
- High `LOGICAL_READS_DELTA` highlights buffer-hot segments; high `PHYSICAL_READS_DELTA` highlights disk-hot segments.
- `BUFFER_BUSY_WAITS_DELTA`/`ITL_WAITS_DELTA`/`ROW_LOCK_WAITS_DELTA` indicate contention at the segment level; drill into SQL/session/ASH.
- `SPACE_USED_DELTA` can be negative (deletes/space release); positive values indicate growth.
- `CHAIN_ROW_EXCESS_DELTA` indicates chained rows; consider `PCTFREE`/reorganization.
- Segment statistics are sampled at snapshot time; a hot segment between snapshots may be under-represented.

#### F. Related Views

- `DBA_HIST_SEG_STAT_OBJ` — segment object metadata.
- `DBA_SEGMENTS` — current segment sizes.
- `DBA_OBJECTS` — object names/types.
- `DBA_HIST_SQLSTAT` — SQL-level attribution.
- `DBA_HIST_ACTIVE_SESS_HISTORY` — ASH.
- `V$SEGMENT_STATISTICS` — live segment stats (where enabled).

#### G. Limitations

- Exempt from Diagnostics Pack, but still subject to AWR retention.
- `OBJ#`/`DATAOBJ#` may be harder to resolve for dropped/reorganized objects; use the historical object view.
- Snapshot interval limits resolution.
- `*_TOTAL` resets at instance startup.
- PDB/RAC filtering is required.

---

### 14.15 DBA_HIST_TBSPC_SPACE_USAGE

#### A. Overview

- **Full name:** `DBA_HIST_TBSPC_SPACE_USAGE`
- **Category:** Historical performance (AWR tablespace space usage).
- **Purpose:** Historical tablespace size, maximum size, and used size (in database blocks) per snapshot.
- **Type:** Historical AWR view.
- **Scope:** Tablespace/snapshot.
- **Currency:** Historical.

**Licensing:** Diagnostics Pack.

#### B. What Information It Exposes

This view stores, per snapshot and tablespace:

- tablespace ID;
- tablespace size, max size, used size (database blocks);
- runtime;
- PDB/container identity.

It is used for historical capacity forecasting and growth analysis.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SNAP_ID` | `NUMBER` | — | Snapshot ID | Join key |
| `DBID` | `NUMBER` | — | Database ID | Join key |
| `TABLESPACE_ID` | `NUMBER` | — | Tablespace ID | Join to `DBA_TABLESPACES`/`V$TABLESPACE` |
| `TABLESPACE_SIZE` | `NUMBER` | database blocks | Tablespace size | Capacity |
| `TABLESPACE_MAXSIZE` | `NUMBER` | database blocks | Maximum size | Ceiling |
| `TABLESPACE_USEDSIZE` | `NUMBER` | database blocks | Used size | Usage |
| `RTIME` | `VARCHAR2(25)` | — | Runtime | Timestamp string |
| `CON_DBID` | `NUMBER` | — | PDB database ID | Multitenant |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Tablespace growth over time (join to the historical tablespace catalog for the name):

```sql
SELECT s.begin_interval_time,
       t.name AS tablespace_name,
       u.tablespace_size,
       u.tablespace_usedsize,
       u.tablespace_maxsize,
       ROUND(100 * u.tablespace_usedsize / NULLIF(u.tablespace_size, 0), 2) AS used_pct
FROM   dba_hist_tbspc_space_usage u
JOIN   dba_hist_snapshot s
       ON s.snap_id = u.snap_id
      AND s.dbid = u.dbid
      AND s.instance_number = :inst
JOIN   dba_hist_tablespace t
       ON t.dbid = u.dbid
      AND t.ts# = u.tablespace_id
WHERE  u.dbid = :dbid
AND    t.name = :tablespace_name
ORDER  BY s.snap_id;
```

Growth between two snapshots:

```sql
SELECT t.name AS tablespace_name,
       MAX(CASE WHEN u.snap_id = :begin_snap THEN u.tablespace_usedsize END) AS used_begin,
       MAX(CASE WHEN u.snap_id = :end_snap   THEN u.tablespace_usedsize END) AS used_end,
       MAX(CASE WHEN u.snap_id = :end_snap   THEN u.tablespace_usedsize END) -
       MAX(CASE WHEN u.snap_id = :begin_snap THEN u.tablespace_usedsize END) AS blocks_grown
FROM   dba_hist_tbspc_space_usage u
JOIN   dba_hist_tablespace t
       ON t.dbid = u.dbid
      AND t.ts# = u.tablespace_id
WHERE  u.dbid = :dbid
AND    u.snap_id IN (:begin_snap, :end_snap)
GROUP  BY t.name
ORDER  BY blocks_grown DESC;
```

#### E. Interpretation and Analysis

- Sizes are in **database blocks**, not bytes; multiply by the tablespace block size.
- `TABLESPACE_MAXSIZE` accounts for autoextend; `TABLESPACE_SIZE` is the current size. Compare used/size and used/max.
- A steadily increasing `TABLESPACE_USEDSIZE` is a growth trend; project time to full.
- A sudden jump may indicate a large load or a new segment; correlate with `DBA_HIST_SEG_STAT`.
- `RTIME` is a string; use the snapshot's `END_INTERVAL_TIME` for time arithmetic.

#### F. Related Views

- `DBA_HIST_SNAPSHOT` — interval context.
- `DBA_HIST_TABLESPACE` — historical tablespace names/IDs.
- `DBA_TABLESPACES` / `DBA_DATA_FILES` — current metadata.
- `DBA_TABLESPACE_USAGE_METRICS` — current usage.
- `DBA_HIST_SEG_STAT` — segment growth attribution.

#### G. Limitations

- Diagnostics Pack license required.
- Values are blocks; conversion requires block size.
- Snapshot interval limits resolution.
- Tablespace ID/name mapping can change after drops/recreates; use historical mapping.
- PDB/RAC filtering may be required.

---

### 14.16 DBA_HIST_RESOURCE_LIMIT

#### A. Overview

- **Full name:** `DBA_HIST_RESOURCE_LIMIT`
- **Category:** Historical performance (AWR resource limits).
- **Purpose:** Historical snapshots of `V$RESOURCE_LIMIT`: current/max utilization, initial allocation, and limit value.
- **Type:** Historical AWR view.
- **Scope:** Instance/snapshot/resource.
- **Currency:** Historical.

**Licensing:** Diagnostics Pack.

#### B. What Information It Exposes

This view records resource utilization at each snapshot:

- resource name;
- current utilization;
- maximum utilization since startup;
- initial allocation and limit value (strings, possibly `UNLIMITED`);
- PDB/container identity.

It is used to see whether the instance approached resource limits during a past period.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SNAP_ID` | `NUMBER` | — | Snapshot ID | Join key |
| `DBID` | `NUMBER` | — | Database ID | Join key |
| `INSTANCE_NUMBER` | `NUMBER` | — | Instance number | Join key |
| `RESOURCE_NAME` | `VARCHAR2(30)` | — | Resource name | Filter/group |
| `CURRENT_UTILIZATION` | `NUMBER` | count | Current utilization | Usage |
| `MAX_UTILIZATION` | `NUMBER` | count | Max since startup | High-water |
| `INITIAL_ALLOCATION` | `VARCHAR2(10)` | — | Initial allocation | `UNLIMITED` possible |
| `LIMIT_VALUE` | `VARCHAR2(10)` | — | Limit value | `UNLIMITED` possible |
| `CON_DBID` | `NUMBER` | — | PDB database ID | Multitenant |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Historical sessions/processes utilization:

```sql
SELECT s.begin_interval_time,
       r.resource_name,
       r.current_utilization,
       r.max_utilization,
       r.limit_value
FROM   dba_hist_resource_limit r
JOIN   dba_hist_snapshot s
       ON s.snap_id = r.snap_id
      AND s.dbid = r.dbid
      AND s.instance_number = r.instance_number
WHERE  r.resource_name IN ('processes', 'sessions')
AND    r.dbid = :dbid
AND    r.instance_number = :inst
AND    s.end_interval_time > SYSTIMESTAMP - INTERVAL '1' DAY
ORDER  BY s.snap_id, r.resource_name;
```

Resource pressure ratio:

```sql
SELECT s.begin_interval_time,
       r.resource_name,
       r.current_utilization,
       r.limit_value,
       CASE
         WHEN r.limit_value = 'UNLIMITED' THEN NULL
         ELSE ROUND(100 * r.current_utilization / TO_NUMBER(r.limit_value), 2)
       END AS pct_of_limit
FROM   dba_hist_resource_limit r
JOIN   dba_hist_snapshot s
       ON s.snap_id = r.snap_id
      AND s.dbid = r.dbid
      AND s.instance_number = r.instance_number
WHERE  r.dbid = :dbid
AND    r.instance_number = :inst
ORDER  BY s.snap_id, pct_of_limit DESC;
```

#### E. Interpretation and Analysis

- A rising `CURRENT_UTILIZATION / LIMIT_VALUE` ratio indicates approaching a hard limit; new connections/processes may fail.
- `MAX_UTILIZATION` is cumulative since startup; it can stay high even if current usage is low.
- `LIMIT_VALUE = 'UNLIMITED'` requires special handling; do not convert to a number blindly.
- Correlate with `V$RESOURCE_LIMIT` for the current value and with connection/session growth.

#### F. Related Views

- `V$RESOURCE_LIMIT` — live values.
- `DBA_HIST_SNAPSHOT` — interval context.
- `DBA_HIST_SYSSTAT` — related workload counters.
- `V$LICENSE` — license limits/usage (not the same as resource limits).

#### G. Limitations

- Diagnostics Pack license required.
- `INITIAL_ALLOCATION`/`LIMIT_VALUE` are strings; `UNLIMITED` needs handling.
- `MAX_UTILIZATION` resets at startup.
- Snapshot interval limits resolution.
- PDB/RAC filtering may be required.

---

### 14.17 DBA_HIST_PARAMETER

#### A. Overview

- **Full name:** `DBA_HIST_PARAMETER`
- **Category:** Historical performance (AWR parameter history).
- **Purpose:** Initialization parameter values in effect at each snapshot (snapshots of `V$SYSTEM_PARAMETER`), with default/modified flags.
- **Type:** Historical AWR view.
- **Scope:** Instance/snapshot/parameter.
- **Currency:** Historical.

**Licensing:** Diagnostics Pack.

#### B. What Information It Exposes

This view lets you see parameter changes over time:

- parameter name/value;
- whether the value is default;
- whether it was modified (`ALTER SESSION` vs `ALTER SYSTEM`);
- PDB/container identity.

It is useful when a performance change coincides with a parameter change.

#### C. Important Columns (selective)

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `SNAP_ID` | `NUMBER` | — | Snapshot ID | Join key |
| `DBID` | `NUMBER` | — | Database ID | Join key |
| `INSTANCE_NUMBER` | `NUMBER` | — | Instance number | Join key |
| `PARAMETER_HASH` | `NUMBER` | — | Parameter hash | Internal |
| `PARAMETER_NAME` | `VARCHAR2(64)` | — | Parameter name | Filter/group |
| `VALUE` | `VARCHAR2(512)` | — | Parameter value | Value at snapshot |
| `ISDEFAULT` | `VARCHAR2(9)` | — | `TRUE`/`FALSE` | Default status |
| `ISMODIFIED` | `VARCHAR2(10)` | — | `MODIFIED`, `SYSTEM_MOD`, `FALSE` | Modification type |
| `CON_DBID` | `NUMBER` | — | PDB database ID | Multitenant |
| `CON_ID` | `NUMBER` | — | Container ID | `0` CDB-wide/non-CDB; `1` root; `n` PDB |

#### D. Example SQL Queries

Parameter changes over time:

```sql
SELECT s.begin_interval_time,
       p.parameter_name,
       p.value,
       p.isdefault,
       p.ismodified
FROM   dba_hist_parameter p
JOIN   dba_hist_snapshot s
       ON s.snap_id = p.snap_id
      AND s.dbid = p.dbid
      AND s.instance_number = p.instance_number
WHERE  p.parameter_name IN ('optimizer_mode', 'statistics_level',
                            'sga_target', 'pga_aggregate_target',
                            'control_management_pack_access')
AND    p.dbid = :dbid
AND    p.instance_number = :inst
ORDER  BY p.parameter_name, s.snap_id;
```

Detect changes in a parameter:

```sql
WITH p AS (
  SELECT s.begin_interval_time,
         h.parameter_name,
         h.value,
         LAG(h.value) OVER (PARTITION BY h.parameter_name ORDER BY h.snap_id) AS prev_value
  FROM   dba_hist_parameter h
  JOIN   dba_hist_snapshot s
         ON s.snap_id = h.snap_id
        AND s.dbid = h.dbid
        AND s.instance_number = h.instance_number
  WHERE  h.dbid = :dbid
  AND    h.instance_number = :inst
  AND    h.parameter_name = :parameter_name
)
SELECT begin_interval_time, parameter_name, prev_value, value
FROM   p
WHERE  prev_value IS NOT NULL
AND    value <> prev_value
ORDER  BY begin_interval_time;
```

#### E. Interpretation and Analysis

- `ISMODIFIED = 'SYSTEM_MOD'` means an `ALTER SYSTEM` change; `MODIFIED` means a session-level change (per docs); `FALSE` means unchanged since startup.
- A parameter change between snapshots can explain a performance change; correlate the change time with workload metrics.
- `ISDEFAULT` helps distinguish explicit settings from derived/default values.
- Some parameters are not captured or are PDB-specific; check `CON_ID`.

#### F. Related Views

- `V$PARAMETER` / `V$SYSTEM_PARAMETER` — live values.
- `V$SPPARAMETER` — spfile values.
- `DBA_HIST_SNAPSHOT` — interval context.
- `DBA_HIST_SYSSTAT` / `DBA_HIST_SYSTEM_EVENT` — performance impact.

#### G. Limitations

- Diagnostics Pack license required.
- Snapshot interval limits resolution; a parameter changed and reverted between snapshots may be missed.
- `VALUE` is a string; numeric conversion is required.
- PDB-specific parameters/`CON_ID` semantics need care.
- It does not store the user who changed the parameter or the exact timestamp within the interval.

---

### 14.18 DBA_ADVISOR_* and ADDM views

#### A. Overview

- **Family:** `DBA_ADVISOR_*` (generic advisor framework) and `DBA_ADDM_*` (ADDM-specific).
- **Purpose:** Advisor tasks, executions, findings, recommendations, and actions produced by ADDM, SQL Tuning Advisor, SQL Access Advisor, and other advisors.
- **Type:** Static/advisor repository views.
- **Scope:** Task/finding/recommendation.
- **Currency:** Historical until tasks are deleted/purged.

#### B. What Information They Expose

The advisor framework separates:

- **Task:** a unit of advisor work (`TASK_ID`, `TASK_NAME`, `ADVISOR_NAME`, `STATUS`, `CREATED`, execution times).
- **Execution:** a run of a task (`EXECUTION_NAME`, start/end, status).
- **Finding:** a problem/observation (`FINDING_ID`, `TYPE`, `MESSAGE`, `IMPACT`).
- **Recommendation:** a proposed fix (`REC_ID`, linked to findings).
- **Action:** a concrete action/command (`ACTION_ID`, `COMMAND`, attributes).

ADDM-specific views (`DBA_ADDM_TASKS`, `DBA_ADDM_FINDINGS`, `DBA_ADDM_INSTANCES`, `DBA_ADDM_FDG_BREAKDOWN`) organize the same data for ADDM analyses.

#### C. Important Columns (selective)

`DBA_ADVISOR_TASKS`:

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `TASK_ID` | `NUMBER` | — | Task ID | Join key |
| `TASK_NAME` | `VARCHAR2(128)` | — | Task name | Identity |
| `ADVISOR_NAME` | `VARCHAR2(30)` | — | Advisor name | `ADDM`, `SQL Tuning Advisor`, etc. |
| `STATUS` | `VARCHAR2(11)` | — | Task status | `INITIAL`, `RUNNING`, `COMPLETED`, `ERROR`, etc. |
| `CREATED` | `DATE` | date/time | Creation time | Age |
| `EXECUTION_START` | `TIMESTAMP` | date/time | Execution start | Run timing |
| `EXECUTION_END` | `TIMESTAMP` | date/time | Execution end | Run timing |
| `PARENT_TASK_ID` | `NUMBER` | — | Parent task | Hierarchy |

`DBA_ADVISOR_FINDINGS`:

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `TASK_ID` | `NUMBER` | — | Task ID | Join key |
| `FINDING_ID` | `NUMBER` | — | Finding ID | Identity |
| `TYPE` | `VARCHAR2(30)` | — | Finding type | Problem category |
| `MESSAGE` | `VARCHAR2(4000)` | — | Finding message | Description |
| `IMPACT` | `NUMBER` | — | Impact score | Severity |
| `PARENT_FINDING_ID` | `NUMBER` | — | Parent finding | Hierarchy |

`DBA_ADVISOR_RECOMMENDATIONS`:

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `TASK_ID` | `NUMBER` | — | Task ID | Join key |
| `REC_ID` | `NUMBER` | — | Recommendation ID | Identity |
| `FINDING_ID` | `NUMBER` | — | Related finding | Link |
| `BENEFIT_TYPE` | `VARCHAR2` | — | Benefit type | Scoring |
| `BENEFIT` | `NUMBER` | — | Estimated benefit | Prioritization |

`DBA_ADVISOR_ACTIONS`:

| Column | Data type | Unit | Description | Interpretation |
|---|---|---|---|---|
| `TASK_ID` | `NUMBER` | — | Task ID | Join key |
| `REC_ID` | `NUMBER` | — | Recommendation ID | Link |
| `ACTION_ID` | `NUMBER` | — | Action ID | Identity |
| `COMMAND` | `VARCHAR2(4000)` | — | Action command | Executable advice |
| `ATTR1`–`ATTR6` | `VARCHAR2` | — | Action attributes | Context |

Column sets and types vary by release; verify with `DBA_TAB_COLUMNS` for your version.

#### D. Example SQL Queries

Recent advisor tasks:

```sql
SELECT task_id,
       task_name,
       advisor_name,
       status,
       created,
       execution_start,
       execution_end
FROM   dba_advisor_tasks
WHERE  created > SYSDATE - 7
ORDER  BY created DESC;
```

ADDM findings for a task:

```sql
SELECT f.task_name,
       f.finding_id,
       f.type,
       f.message,
       f.impact
FROM   dba_advisor_findings f
WHERE  f.task_name = :task_name
ORDER  BY f.impact DESC;
```

Recommendations and actions:

```sql
SELECT r.task_name,
       r.rec_id,
       a.action_id,
       a.command
FROM   dba_advisor_recommendations r
JOIN   dba_advisor_actions a
       ON a.task_id = r.task_id
      AND a.rec_id = r.rec_id
WHERE  r.task_name = :task_name
ORDER  BY r.rec_id, a.action_id;
```

ADDM tasks:

```sql
SELECT task_id, task_name, status, execution_start, execution_end
FROM   dba_addm_tasks
ORDER  BY execution_start DESC
FETCH FIRST 20 ROWS ONLY;
```

#### E. Interpretation and Analysis

- `ADVISOR_NAME` determines the licensing context: ADDM rows require Diagnostics Pack; SQL Tuning/SQL Access rows require Tuning Pack.
- `IMPACT`/`BENEFIT` are advisor estimates, not guarantees.
- A `COMPLETED` task can still have findings; inspect them.
- Actions may contain executable SQL/DDL; review before running.
- ADDM findings describe workload-level problems; ASH gives per-session evidence.

#### F. Related Views

- `DBA_ADVISOR_EXECUTIONS` — task executions.
- `DBA_ADVISOR_LOG` — advisor log.
- `DBA_ADDM_*` — ADDM-specific views.
- `DBA_HIST_*` — underlying AWR data.
- `DBA_SQL_PROFILES` / `DBA_SQL_PLAN_BASELINES` — SQL management objects.

#### G. Limitations

- Licensing depends on the advisor/rows accessed.
- Advisor tasks are not automatically pruned forever; old tasks may need cleanup.
- Estimates can be wrong or workload-dependent.
- Actions can be destructive if applied blindly.
- Column/table availability varies by release.

---

### 14.19 Correlating snapshots, SQL, waits, and metrics

A practical AWR investigation follows a consistent chain:

1. **Find the interval.** Use `DBA_HIST_SNAPSHOT` to identify snapshot IDs around the problem time.
2. **Check restarts.** Compare `STARTUP_TIME`; do not compute deltas across a restart.
3. **Measure DB time.** Use `DBA_HIST_SYS_TIME_MODEL` (`DB time`, `DB CPU`) to see whether the interval was busier and whether it was CPU- or wait-bound.
4. **Find the dominant wait.** Use `DBA_HIST_SYSTEM_EVENT` deltas or `DBA_HIST_ACTIVE_SESS_HISTORY` samples.
5. **Find the SQL.** Use `DBA_HIST_SQLSTAT` deltas, `DBA_HIST_SQLTEXT`, and `DBA_HIST_SQL_PLAN`; cross-check with ASH `SQL_ID`.
6. **Find the object/segment.** Use `DBA_HIST_SEG_STAT` deltas and `DBA_HIST_TBSPC_SPACE_USAGE`.
7. **Check configuration changes.** Use `DBA_HIST_PARAMETER` for parameter changes in the interval.
8. **Verify with live data if the problem is ongoing.** Use `V$SESSION`, `V$SQL`, `V$SYSTEM_EVENT`, ASH.

Example: compare two periods by DB time, waits, and SQL:

```sql
-- DB time and AAS per snapshot
SELECT s.snap_id,
       s.begin_interval_time,
       s.end_interval_time,
       ROUND((t.value - LAG(t.value) OVER (PARTITION BY t.stat_name ORDER BY s.snap_id)) / 1000000, 2) AS db_time_seconds,
       ROUND((t.value - LAG(t.value) OVER (PARTITION BY t.stat_name ORDER BY s.snap_id)) / 1000000 /
             NULLIF((CAST(s.end_interval_time AS DATE) - CAST(s.begin_interval_time AS DATE)) * 86400, 0), 2) AS aas
FROM   dba_hist_sys_time_model t
JOIN   dba_hist_snapshot s
       ON s.snap_id = t.snap_id
      AND s.dbid = t.dbid
      AND s.instance_number = t.instance_number
WHERE  t.stat_name = 'DB time'
AND    t.dbid = :dbid
AND    t.instance_number = :inst
AND    s.snap_id BETWEEN :begin_snap AND :end_snap
ORDER  BY s.snap_id;
```

Example: top SQL for the interval, with plan and wait-time components:

```sql
SELECT q.sql_id,
       q.plan_hash_value,
       q.executions,
       q.elapsed_seconds,
       q.cpu_seconds,
       ROUND(q.iowait_seconds, 2) AS iowait_seconds,
       q.buffer_gets,
       q.disk_reads,
       SUBSTR(t.sql_text, 1, 120) AS sql_snippet
FROM (
  SELECT sql_id,
         plan_hash_value,
         SUM(executions_delta) AS executions,
         SUM(elapsed_time_delta) / 1000000 AS elapsed_seconds,
         SUM(cpu_time_delta) / 1000000 AS cpu_seconds,
         SUM(iowait_delta) / 1000000 AS iowait_seconds,
         SUM(buffer_gets_delta) AS buffer_gets,
         SUM(disk_reads_delta) AS disk_reads
  FROM   dba_hist_sqlstat
  WHERE  dbid = :dbid
  AND    instance_number = :inst
  AND    snap_id BETWEEN :begin_snap AND :end_snap
  GROUP  BY sql_id, plan_hash_value
) q
LEFT JOIN dba_hist_sqltext t
       ON t.dbid = :dbid
      AND t.sql_id = q.sql_id
ORDER  BY q.elapsed_seconds DESC
FETCH FIRST 20 ROWS ONLY;
```

Example: wait events for the interval, normalized by DB time:

```sql
WITH ev AS (
  SELECT event_name,
         wait_class,
         snap_id,
         time_waited_micro,
         LAG(time_waited_micro) OVER (PARTITION BY event_name ORDER BY snap_id) AS prev_time
  FROM   dba_hist_system_event
  WHERE  dbid = :dbid
  AND    instance_number = :inst
  AND    snap_id BETWEEN :begin_snap AND :end_snap
  AND    wait_class <> 'Idle'
),
dbt AS (
  SELECT snap_id,
         value - LAG(value) OVER (ORDER BY snap_id) AS db_time_micro
  FROM   dba_hist_sys_time_model
  WHERE  dbid = :dbid
  AND    instance_number = :inst
  AND    stat_name = 'DB time'
  AND    snap_id BETWEEN :begin_snap AND :end_snap
),
tot AS (
  SELECT SUM(db_time_micro) AS total_db_time_micro
  FROM   dbt
  WHERE  db_time_micro IS NOT NULL
)
SELECT e.event_name,
       e.wait_class,
       ROUND(SUM(e.time_waited_micro - e.prev_time) / 1000000, 2) AS wait_seconds,
       ROUND(100 * SUM(e.time_waited_micro - e.prev_time) /
             NULLIF((SELECT total_db_time_micro FROM tot), 0), 2) AS pct_of_db_time
FROM   ev e
WHERE  e.prev_time IS NOT NULL
GROUP  BY e.event_name, e.wait_class
ORDER  BY wait_seconds DESC
FETCH FIRST 20 ROWS ONLY;
```

#### Investigating performance changes between two periods

- Compare **rates**, not raw cumulative values.
- Normalize by elapsed time and by workload volume (executions, transactions, logical reads).
- Check for **restarts** (`STARTUP_TIME`), **parameter changes** (`DBA_HIST_PARAMETER`), **plan changes** (`PLAN_HASH_VALUE`), **schema/statistics changes** (DDL/`LAST_DDL_TIME`, `LAST_ANALYZED`), and **data growth** (`DBA_HIST_SEG_STAT`, `DBA_HIST_TBSPC_SPACE_USAGE`).
- Use **ASH** for the exact time window of the change; AWR snapshots may be too coarse.
- A statement with a new plan and higher elapsed time is a strong lead; a statement with the same plan but higher executions may simply reflect more workload.
- Do not compare `*_TOTAL` values across snapshots; use `*_DELTA` for SQL/segment statistics or difference `VALUE` for system statistics.

---

## 15. Important Relationships and Join Patterns

This section explains how the views connect. The goal is to make complex diagnostic SQL predictable: know the grain of each view, the key that joins it, and whether a join will multiply rows or change an aggregate.

### 15.1 Session relationships

The central session keys are:

| Key | View | Meaning |
|---|---|---|
| `SID` | `V$SESSION`, `V$SESSTAT`, `V$SESSION_EVENT`, `V$SESSION_WAIT`, `V$SESS_TIME_MODEL`, `V$SESSION_WAIT_CLASS`, `V$SESS_IO`, `V$OPEN_CURSOR` | Session identifier |
| `SERIAL#` | `V$SESSION`, `V$SESSION_CONNECT_INFO`, `V$SESSION_WAIT_CLASS`, `V$SESSION_LONGOPS` | Session serial number; disambiguates SID reuse |
| `PADDR` | `V$SESSION` | Address of the process state object |
| `ADDR` | `V$PROCESS`, `V$BGPROCESS` | Process address |
| `SADDR` | `V$SESSION` | Session state address |
| `SES_ADDR` | `V$TRANSACTION` | Owning session address |
| `SESSION_ID` | `V$LOCKED_OBJECT`, `V$ACTIVE_SESSION_HISTORY` | Session ID in those views |
| `SESSION_ADDR` | `V$TEMPSEG_USAGE` | Session address |

Key joins:

```sql
-- Session to process
SELECT s.sid, s.serial#, s.username, p.spid, p.pname, p.background
FROM   v$session s
JOIN   v$process p ON p.addr = s.paddr;

-- Session to transaction
SELECT s.sid, s.serial#, s.username, t.xid, t.status, t.used_ublk
FROM   v$session s
JOIN   v$transaction t ON t.ses_addr = s.saddr;

-- Session to temp usage (note: SESSION_ADDR -> SADDR, not SID)
SELECT s.sid, s.serial#, s.username, u.tablespace, u.segtype, u.blocks
FROM   v$tempseg_usage u
JOIN   v$session s ON s.saddr = u.session_addr;

-- Session to locked object
SELECT s.sid, s.serial#, s.username, o.owner, o.object_name, l.locked_mode
FROM   v$locked_object l
JOIN   v$session s ON s.sid = l.session_id
JOIN   dba_objects o ON o.object_id = l.object_id;
```

**Session statistics join:**

```sql
SELECT s.sid,
       s.serial#,
       s.username,
       MAX(CASE WHEN n.name = 'session logical reads' THEN st.value END) AS logical_reads,
       MAX(CASE WHEN n.name = 'physical reads' THEN st.value END)        AS physical_reads,
       MAX(CASE WHEN n.name = 'CPU used by this session' THEN st.value END) AS cpu_centiseconds
FROM   v$sesstat st
JOIN   v$statname n ON n.statistic# = st.statistic#
JOIN   v$session s  ON s.sid = st.sid
WHERE  n.name IN ('session logical reads', 'physical reads', 'CPU used by this session')
GROUP  BY s.sid, s.serial#, s.username
ORDER  BY logical_reads DESC;
```

Why the `MAX(CASE ...)` pivot? `V$SESSTAT` has one row per statistic per session. Joining it directly to `V$SESSION_EVENT` (which also has one row per event per session) would produce a Cartesian product per session. Pivot or aggregate each side separately before joining.

**Session wait profile:**

```sql
SELECT s.sid,
       s.serial#,
       s.username,
       se.event,
       se.wait_class,
       se.total_waits,
       ROUND(se.time_waited_micro / 1000000, 2) AS seconds
FROM   v$session s
JOIN   v$session_event se ON se.sid = s.sid
WHERE  se.wait_class <> 'Idle'
ORDER  BY se.time_waited_micro DESC;
```

**Pitfalls:**

- SIDs are reused. Store `SERIAL#` with `SID`; a later join on `SID` alone can attribute data to a different session.
- `V$SESSION_EVENT`, `V$SESSTAT`, `V$SESSION_WAIT_CLASS`, and `V$SESS_IO` are one-to-many relative to `V$SESSION`. Join them one at a time or aggregate before combining.
- `V$SESSION` in RAC is local; use `GV$SESSION` and include `INST_ID` in every join to other `GV$` views.
- `V$SESSION.BLOCKING_SESSION` is populated only when `BLOCKING_SESSION_STATUS = 'VALID'`; `GLOBAL` means another instance.

### 15.2 SQL relationships

| Key | View | Meaning |
|---|---|---|
| `SQL_ID` | `V$SQL`, `V$SQLAREA`, `V$SQLSTATS`, `V$SQL_PLAN`, `V$SQL_PLAN_STATISTICS`, `V$SQL_MONITOR`, `V$SQL_WORKAREA`, `V$OPEN_CURSOR` | SQL identifier |
| `CHILD_NUMBER` | `V$SQL`, `V$SQL_PLAN`, `V$SQL_PLAN_STATISTICS`, `V$SQL_WORKAREA` | Child cursor number |
| `PLAN_HASH_VALUE` | `V$SQL`, `V$SQL_PLAN`, `DBA_HIST_SQL_PLAN` | Plan identity |
| `SQL_EXEC_START`, `SQL_EXEC_ID` | `V$SQL_MONITOR`, `V$SESSION`, `V$SESSION_LONGOPS` | Execution identity |
| `KEY` | `V$SQL_MONITOR`, `V$SQL_PLAN_MONITOR` | Monitoring join key |
| `ADDRESS`, `HASH_VALUE` | `V$SQL`, `V$SQLAREA`, `V$SQL_PLAN` | Legacy cursor addresses |

Key joins:

```sql
-- SQL child cursor to its plan
SELECT q.sql_id,
       q.child_number,
       q.executions,
       q.elapsed_time,
       p.id,
       p.operation,
       p.options,
       p.object_name,
       p.cost,
       p.cardinality
FROM   v$sql q
JOIN   v$sql_plan p
       ON p.sql_id = q.sql_id
      AND p.child_number = q.child_number
WHERE  q.sql_id = :sql_id
ORDER  BY p.id;
```

```sql
-- SQL to row-source statistics
SELECT q.sql_id,
       q.child_number,
       s.id,
       s.operation,
       s.options,
       s.output_rows,
       s.cr_buffer_gets,
       s.disk_reads
FROM   v$sql q
JOIN   v$sql_plan_statistics_all s
       ON s.sql_id = q.sql_id
      AND s.child_number = q.child_number
WHERE  q.sql_id = :sql_id
ORDER  BY s.id;
```

```sql
-- SQL to work area
SELECT q.sql_id,
       q.child_number,
       w.operation_type,
       w.last_execution,
       w.last_memory_used,
       w.max_tempseg_size
FROM   v$sql q
JOIN   v$sql_workarea w
       ON w.sql_id = q.sql_id
      AND w.child_number = q.child_number
WHERE  q.sql_id = :sql_id;
```

**Pitfalls:**

- `V$SQL` is one row per **child cursor**; `V$SQLSTATS` is one row per **SQL ID**. Joining them on `SQL_ID` duplicates the `V$SQLSTATS` row for every child. Aggregate `V$SQL` first if you need a statement-level join.
- `V$SQLAREA` is one row per SQL string and aggregates child statistics. Its `PLAN_HASH_VALUE` is a single value even when children differ.
- `V$SQL_PLAN_STATISTICS` has one row per plan step; joining it to `V$SQL_PLAN` on `SQL_ID`/`CHILD_NUMBER` alone multiplies rows. Include `OPERATION_ID = ID`.
- `V$SQL_MONITOR` can have multiple rows per execution (coordinator + PX servers). Aggregate by `SQL_ID`/`SQL_EXEC_ID` or use `KEY` carefully.
- A statement can have multiple plans over time; `PLAN_HASH_VALUE` distinguishes them.
- `SQL_ID` is not a unique row identifier in `V$SQL`; include `CHILD_NUMBER`.

### 15.3 Statistics relationships

| Key | View | Meaning |
|---|---|---|
| `STATISTIC#` | `V$SESSTAT`, `V$SYSSTAT`, `V$STATNAME` | Statistic number (not stable across releases) |
| `NAME` | `V$STATNAME`, `V$SYSSTAT`, `DBA_HIST_SYSSTAT` | Stable statistic name |
| `STAT_ID` | `V$STATNAME`, `DBA_HIST_SYSSTAT`, time-model views | Statistic ID |
| `SNAP_ID`, `DBID`, `INSTANCE_NUMBER` | `DBA_HIST_*` | Snapshot/instance keys |

Key joins:

```sql
-- Session statistic name resolution
SELECT s.sid, n.name, st.value
FROM   v$sesstat st
JOIN   v$statname n ON n.statistic# = st.statistic#
WHERE  s.sid = :sid;
```

`V$SYSSTAT` already includes `NAME`, so no join is needed; but joining to `V$STATNAME` on `STATISTIC#` is still valid if you want the class/display name.

**Pitfalls:**

- `STATISTIC#` is not guaranteed stable across releases; filter/report by `NAME`.
- `V$SYSSTAT` is instance-level; `V$SESSTAT` is session-level. Do not join them directly to compare "this session vs the instance"; compute separate aggregates.
- `V$SESSTAT` has no serial number; capture `SERIAL#` from `V$SESSION` when storing samples.
- `DBA_HIST_SYSSTAT` stores cumulative values; difference them. It has no delta column.

### 15.4 Storage relationships

| Key | View | Meaning |
|---|---|---|
| `TABLESPACE_NAME` | `DBA_TABLESPACES`, `DBA_DATA_FILES`, `DBA_TEMP_FILES`, `DBA_FREE_SPACE`, `DBA_SEGMENTS`, `DBA_TABLES`, `DBA_INDEXES` | Tablespace name |
| `FILE_ID` / `FILE#` | `DBA_DATA_FILES`, `DBA_FREE_SPACE`, `V$DATAFILE`, `V$FILESTAT`, `V$IOSTAT_FILE.FILE_NO` | File number |
| `TS#` | `V$DATAFILE`, `V$TEMPFILE`, `V$TABLESPACE` | Tablespace number |
| `RELATIVE_FNO` / `RFNO` | `DBA_DATA_FILES`, `DBA_SEGMENTS`, `DBA_FREE_SPACE`, `V$FILESPACE_USAGE` | Relative file number |
| `OWNER`, `SEGMENT_NAME` | `DBA_SEGMENTS`, `DBA_EXTENTS`, `DBA_LOBS` | Segment identity |
| `OBJECT_ID` | `DBA_OBJECTS`, `DBA_SEGMENTS` (via data object) | Object ID |

Key joins:

```sql
-- Tablespace capacity (aggregate free space before joining to files)
SELECT d.tablespace_name,
       ROUND(SUM(d.bytes) / 1024 / 1024, 1) AS size_mb,
       ROUND(NVL(SUM(f.free_bytes), 0) / 1024 / 1024, 1) AS free_mb,
       ROUND(100 * (SUM(d.bytes) - NVL(SUM(f.free_bytes), 0)) / SUM(d.bytes), 2) AS used_pct
FROM   dba_data_files d
LEFT   JOIN (SELECT tablespace_name, SUM(bytes) AS free_bytes
             FROM   dba_free_space
             GROUP  BY tablespace_name) f
       ON f.tablespace_name = d.tablespace_name
GROUP  BY d.tablespace_name
ORDER  BY used_pct DESC;
```

```sql
-- Segment to data file/header location
SELECT s.owner,
       s.segment_name,
       s.segment_type,
       d.name AS file_name,
       s.header_block,
       s.bytes
FROM   dba_segments s
JOIN   v$datafile d
       ON d.file# = s.header_file
WHERE  s.owner = :owner
AND    s.segment_name = :segment_name;
```

```sql
-- LOB segment to tablespace
SELECT l.owner,
       l.table_name,
       l.column_name,
       l.tablespace_name,
       ROUND(s.bytes / 1024 / 1024, 1) AS lob_segment_mb
FROM   dba_lobs l
JOIN   dba_segments s
       ON s.owner = l.owner
      AND s.segment_name = l.segment_name;
```

**Pitfalls:**

- `DBA_DATA_FILES` has multiple rows per tablespace; `DBA_FREE_SPACE` has multiple free extents per file. Joining both directly multiplies rows. Aggregate each side by tablespace (or file) before joining.
- `DBA_FREE_SPACE` has no row for a file with zero free space; use an outer join.
- `DBA_SEGMENTS.BYTES` is allocated space, not used space.
- `DBA_EXTENTS` can have many rows per segment; aggregate before joining to segment-level views.
- `V$DATAFILE.FILE#` is the absolute file number; `DBA_DATA_FILES.FILE_ID` is the same concept but the column names differ.
- `DBA_TEMP_FILES`/`V$TEMPFILE` are separate from data files; do not include them in permanent free-space calculations.

### 15.5 Historical relationships

| Key | View | Meaning |
|---|---|---|
| `SNAP_ID`, `DBID`, `INSTANCE_NUMBER` | All `DBA_HIST_*` | Snapshot and instance |
| `DBID`, `SQL_ID` | `DBA_HIST_SQLSTAT`, `DBA_HIST_SQLTEXT`, `DBA_HIST_SQL_PLAN` | SQL identity |
| `PLAN_HASH_VALUE` | `DBA_HIST_SQLSTAT`, `DBA_HIST_SQL_PLAN` | Plan identity |
| `SAMPLE_TIME`, `SAMPLE_ID` | `DBA_HIST_ACTIVE_SESS_HISTORY` | ASH sample |
| `OBJ#`, `DATAOBJ#` | `DBA_HIST_SEG_STAT`, `DBA_HIST_SEG_STAT_OBJ` | Segment identity |
| `TABLESPACE_ID` | `DBA_HIST_TBSPC_SPACE_USAGE`, `DBA_HIST_TABLESPACE` | Tablespace identity |

Key joins:

```sql
-- Top SQL in an interval, with text
SELECT q.sql_id,
       q.plan_hash_value,
       q.executions,
       q.elapsed_seconds,
       SUBSTR(t.sql_text, 1, 120) AS sql_snippet
FROM (
  SELECT sql_id,
         plan_hash_value,
         SUM(executions_delta) AS executions,
         SUM(elapsed_time_delta) / 1000000 AS elapsed_seconds
  FROM   dba_hist_sqlstat
  WHERE  dbid = :dbid
  AND    instance_number = :inst
  AND    snap_id BETWEEN :begin_snap AND :end_snap
  GROUP  BY sql_id, plan_hash_value
) q
LEFT JOIN dba_hist_sqltext t
       ON t.dbid = :dbid
      AND t.sql_id = q.sql_id
ORDER  BY q.elapsed_seconds DESC
FETCH FIRST 20 ROWS ONLY;
```

```sql
-- ASH samples joined to SQL statistics by snapshot and SQL ID
SELECT a.snap_id,
       a.sql_id,
       COUNT(*) AS ash_samples,
       s.executions_delta,
       s.elapsed_time_delta / 1000000 AS elapsed_seconds
FROM   dba_hist_active_sess_history a
JOIN   dba_hist_sqlstat s
       ON s.dbid = a.dbid
      AND s.instance_number = a.instance_number
      AND s.snap_id = a.snap_id
      AND s.sql_id = a.sql_id
      AND s.plan_hash_value = a.sql_plan_hash_value
WHERE  a.dbid = :dbid
AND    a.instance_number = :inst
AND    a.snap_id BETWEEN :begin_snap AND :end_snap
AND    a.session_type = 'FOREGROUND'
AND    a.sql_id IS NOT NULL
GROUP  BY a.snap_id, a.sql_id, s.executions_delta, s.elapsed_time_delta
ORDER  BY ash_samples DESC;
```

**Pitfalls:**

- Every `DBA_HIST_*` join should include `DBID` and `INSTANCE_NUMBER` where those columns exist; omitting them can mix instances or databases.
- `DBA_HIST_SQLSTAT` is per SQL/plan/snapshot; `DBA_HIST_SQLTEXT` is per SQL; joining across a range multiplies text rows. Aggregate/select the snapshots first.
- `DBA_HIST_SQL_PLAN` can have multiple plans per SQL; join on `PLAN_HASH_VALUE` to avoid mixing plans.
- ASH joins should use `DBA_HIST_ASH_SNAPSHOT` for snapshot-level correlation per Oracle documentation; `DBA_HIST_SNAPSHOT` may not align exactly with ASH snapshot boundaries.
- `DBA_HIST_SEG_STAT` can have multiple rows per object (partitions); aggregate by object/data object before joining to object names.
- AWR data for a snapshot can be incomplete (`ERROR_COUNT`); check before relying on joins.

### 15.6 RAC and multitenant join keys

**RAC:**

- `GV$` views add `INST_ID`; include it in every join and `GROUP BY`.
- `V$` views are local; mixing a local `V$SESSION` with a global `GV$SESSTAT` is a common error.
- `BLOCKING_INSTANCE` + `BLOCKING_SESSION` identify a blocker on another instance; join to `GV$SESSION` on both.
- AWR `INSTANCE_NUMBER` distinguishes instances.

```sql
SELECT w.inst_id AS waiter_inst,
       w.sid AS waiter_sid,
       b.inst_id AS blocker_inst,
       b.sid AS blocker_sid
FROM   gv$session w
JOIN   gv$session b
       ON b.inst_id = w.blocking_instance
      AND b.sid = w.blocking_session
WHERE  w.blocking_session IS NOT NULL;
```

**Multitenant:**

- `CON_ID` identifies the container: `0` CDB-wide/non-CDB, `1` root, `n` PDB.
- `CON_DBID` identifies the PDB database in AWR views.
- `CDB_*` views show all containers; `DBA_*` views show the current container's scope.
- Common users and local users see different sets of objects; privileges may be container-specific.
- Some `V$` views return instance-wide data with `CON_ID = 0` when queried from the root.

```sql
SELECT con_id, name, open_mode
FROM   v$containers
WHERE  con_id > 1
ORDER  BY con_id;
```

### 15.7 Join cardinality and correctness checklist

Before running a diagnostic join, ask:

1. **What is the grain of each view?** (session, child cursor, snapshot, extent, plan step)
2. **Is the join key unique on the "one" side?**
3. **Will the join multiply rows?** If yes, aggregate one side first.
4. **Are cumulative values being mixed with interval values?**
5. **Are `NULL`s possible in the key?** (`NOT IN` with `NULL` returns no rows.)
6. **Is the instance/container key included?** (`INST_ID`, `CON_ID`, `CON_DBID`, `DBID`)
7. **Are `UNLIMITED`/string limits being converted to numbers?**
8. **Are addresses (`RAW`) compared correctly?** Do not compare `RAW` to `VARCHAR2` without conversion.
9. **Are time zones consistent?** `TIMESTAMP WITH TIME ZONE` vs `DATE` vs `TIMESTAMP`.
10. **Is the query reading a huge fixed view without a filter?** Filter by SID/SQL_ID/snapshot where possible.

---

## 16. Metric Calculation Patterns

Oracle exposes raw counters and state; meaningful metrics require arithmetic. This section explains the formulas, the pitfalls, and the SQL patterns.

### 16.1 Cumulative counters

The basic rate formula is:

```
Rate = (Current Counter - Previous Counter) / Elapsed Seconds
```

Important qualifications:

- **Instance restarts.** `V$` counters reset to zero at startup. Check `V$INSTANCE.STARTUP_TIME` (or `DBA_HIST_SNAPSHOT.STARTUP_TIME`) and discard deltas that cross a restart.
- **Counter resets.** Some statistics reset at other events (cursor reload, segment drop, etc.). A negative delta usually means a reset; treat it as missing data rather than a negative rate.
- **Negative deltas.** For `NUMBER` counters, negative deltas are almost always resets/invalid comparisons. Do not `ABS()` them.
- **Wraparound.** Oracle's 8-byte `NUMBER` counters are large enough that wraparound is not a practical concern; the more common issue is reset.
- **Collection intervals.** Use the actual elapsed time between samples, not an assumed 60 seconds. Snapshot intervals can vary; manual snapshots can be close together.
- **Sampling error.** A short interval can be dominated by a single operation; combine with longer windows for trends.

**Two-sample PL/SQL example:**

```sql
SET SERVEROUTPUT ON
DECLARE
  v_reads_1 NUMBER;
  v_reads_2 NUMBER;
  v_time_1  DATE;
  v_time_2  DATE;
  v_elapsed NUMBER;
BEGIN
  SELECT value INTO v_reads_1 FROM v$sysstat WHERE name = 'physical reads';
  v_time_1 := SYSDATE;

  DBMS_SESSION.SLEEP(10);

  SELECT value INTO v_reads_2 FROM v$sysstat WHERE name = 'physical reads';
  v_time_2 := SYSDATE;

  v_elapsed := (v_time_2 - v_time_1) * 86400;
  DBMS_OUTPUT.PUT_LINE('elapsed seconds: ' || ROUND(v_elapsed, 2));
  DBMS_OUTPUT.PUT_LINE('physical reads/sec: ' ||
                       ROUND((v_reads_2 - v_reads_1) / NULLIF(v_elapsed, 0), 2));
END;
/
```

**Rate from AWR snapshots (SQL):**

```sql
WITH x AS (
  SELECT h.snap_id,
         h.value,
         (CAST(s.end_interval_time AS DATE) - CAST(s.begin_interval_time AS DATE)) * 86400 AS elapsed_seconds
  FROM   dba_hist_sysstat h
  JOIN   dba_hist_snapshot s
         ON s.snap_id = h.snap_id
        AND s.dbid = h.dbid
        AND s.instance_number = h.instance_number
  WHERE  h.stat_name = 'physical reads'
  AND    h.dbid = :dbid
  AND    h.instance_number = :inst
)
SELECT snap_id,
       value - LAG(value) OVER (ORDER BY snap_id) AS delta,
       ROUND((value - LAG(value) OVER (ORDER BY snap_id)) /
             NULLIF(elapsed_seconds, 0), 2) AS per_second
FROM   x
ORDER  BY snap_id;
```

For counters that decrease, add a guard:

```sql
CASE
  WHEN value < prev_value THEN NULL   -- reset/restart: exclude
  ELSE value - prev_value
END AS delta
```

Do not silently treat a reset as zero activity; mark the interval invalid instead.

### 16.2 Time-based metrics

#### DB time and Average Active Sessions (AAS)

`DB time` is the cumulative time spent by foreground sessions in database calls, in microseconds. It is **not** wall-clock time and excludes background processes. The key derived metric is:

```
AAS (Average Active Sessions) = DB time delta (seconds) / elapsed wall-clock seconds
```

Compute it from `V$SYS_TIME_MODEL` (two samples) or AWR:

```sql
WITH x AS (
  SELECT s.snap_id,
         t.value AS db_time_micro,
         (CAST(s.end_interval_time AS DATE) - CAST(s.begin_interval_time AS DATE)) * 86400 AS elapsed_seconds
  FROM   dba_hist_sys_time_model t
  JOIN   dba_hist_snapshot s
         ON s.snap_id = t.snap_id
        AND s.dbid = t.dbid
        AND s.instance_number = t.instance_number
  WHERE  t.stat_name = 'DB time'
  AND    t.dbid = :dbid
  AND    t.instance_number = :inst
)
SELECT snap_id,
       ROUND((db_time_micro - LAG(db_time_micro) OVER (ORDER BY snap_id)) / 1000000, 2) AS db_time_seconds,
       ROUND(((db_time_micro - LAG(db_time_micro) OVER (ORDER BY snap_id)) / 1000000) /
             NULLIF(elapsed_seconds, 0), 2) AS aas
FROM   x
ORDER  BY snap_id;
```

AAS is useful because it converts an abstract time total into "how many sessions were active on average". AAS near the number of CPU cores suggests CPU saturation; AAS much lower than cores with high response time suggests a specific bottleneck.

#### DB CPU and CPU utilization of DB time

```
DB CPU % = DB CPU delta / DB time delta × 100
```

A high ratio means most database time was CPU; a low ratio means waiting.

#### DB time per transaction

```
DB time per transaction = DB time delta / (user commits + user rollbacks) delta
```

Transactions are not always a perfect unit (batch jobs, auto-commit, rollbacks), but the ratio is useful for trend comparison.

#### Average wait time

```
Average wait per event = TIME_WAITED_MICRO delta / TOTAL_WAITS delta
```

This is microseconds per wait; convert to milliseconds by dividing by 1,000.

#### Average response time (SQL)

```
Average elapsed per execution = ELAPSED_TIME delta / EXECUTIONS delta
Average CPU per execution     = CPU_TIME delta / EXECUTIONS delta
```

These are useful for comparing SQL performance, with the caveats in Section 16.5.

#### Wait-class percentages

```
Wait class % = TIME_WAITED_MICRO delta for class / DB time delta × 100
```

Use `V$SYSTEM_WAIT_CLASS`/`V$SESSION_WAIT_CLASS` for live data and `DBA_HIST_SYSTEM_EVENT` for historical; exclude `Idle`.

#### Time-model hierarchy

The time model is a containment hierarchy, not a partition:

- `DB CPU` is part of `DB time`.
- `hard parse elapsed time` is part of `parse time elapsed`.
- `parse time elapsed`, `SQL execute elapsed time`, `PL/SQL execution elapsed time`, etc. overlap and are contained within `DB time` in complex ways.

Do not sum parent and child values. Select the level you need:

- **Top level:** `DB time`, `background elapsed time`.
- **CPU vs wait:** `DB CPU` vs the remainder of `DB time`.
- **Subcomponents:** `parse time elapsed`, `hard parse elapsed time`, `SQL execute elapsed time`, `PL/SQL execution elapsed time`.

### 16.3 Resource utilization

#### CPU utilization

Oracle exposes CPU metrics in several ways:

- `V$OSSTAT` has `BUSY_TIME`, `IDLE_TIME`, `USER_TIME`, `SYSTEM_TIME` (typically in centiseconds) and `NUM_CPUS`/`NUM_CPU_CORES`/`NUM_CPU_SOCKETS`.
- `V$SYSMETRIC`/`V$SYSMETRIC_HISTORY`/`DBA_HIST_SYSMETRIC_SUMMARY` have `Host CPU Utilization (%)` and related metrics.
- `V$LICENSE` reports CPU/core/socket counts.

Formula from OS statistics:

```
CPU utilization % = (BUSY_TIME delta) / (BUSY_TIME delta + IDLE_TIME delta) × 100
```

or, if `USER_TIME`/`SYSTEM_TIME` are used:

```
CPU utilization % = (USER_TIME delta + SYSTEM_TIME delta) /
                    (USER_TIME delta + SYSTEM_TIME delta + IDLE_TIME delta) × 100
```

Always verify units (`V$OSSTAT` values are often centiseconds) and platform behavior. A directly exposed percentage metric (for example, `Host CPU Utilization (%)`) is easier and less error-prone; use it when available.

#### PGA usage

```
PGA usage % of target = total PGA allocated / PGA_AGGREGATE_TARGET × 100
```

From `V$PGASTAT`:

```sql
SELECT ROUND(100 * used.value / NULLIF(target.value, 0), 2) AS pga_pct_of_target
FROM   v$pgastat used
JOIN   v$pgastat target ON target.name = 'aggregate PGA target parameter'
WHERE  used.name = 'total PGA allocated';
```

Also inspect `over allocation count`, `cache hit percentage`, and `V$SQL_WORKAREA` multi-pass executions.

#### SGA component utilization

- Compare component sizes in `V$SGA`/`V$SGAINFO` with `SGA_TARGET`/`SGA_MAX_SIZE`.
- For the shared pool, compare `V$SGASTAT` `free memory` with the total shared-pool size; but free memory alone is not a complete health measure.
- For the buffer cache, compare `V$BUFFER_POOL_STATISTICS` buffer counts with pool targets (`V$BUFFER_POOL` where available).

#### Tablespace utilization

For permanent tablespaces:

```
Used bytes = SUM(DBA_DATA_FILES.BYTES) - SUM(DBA_FREE_SPACE.BYTES)
Used % = Used bytes / SUM(DBA_DATA_FILES.BYTES) × 100
```

For autoextend ceilings:

```
Max bytes = SUM(CASE WHEN AUTOEXTENSIBLE='YES' THEN MAXBYTES ELSE BYTES END)
Used % of max = Used bytes / Max bytes × 100
```

Use `DBA_TABLESPACE_USAGE_METRICS` for a quick used/total view (values in blocks).

#### Temporary tablespace utilization

```
Used % = ALLOCATED_SPACE / TABLESPACE_SIZE × 100
```

From `DBA_TEMP_FREE_SPACE`, or per-file from `V$TEMP_SPACE_HEADER`:

```
Used % = BYTES_USED / (BYTES_USED + BYTES_FREE) × 100
```

Temp usage is transient; a high value during a large sort is not necessarily a permanent capacity problem.

#### Undo utilization

From `V$UNDOSTAT`/`V$TRANSACTION`/`DBA_UNDO_EXTENTS`:

- `ACTIVEBLKS` cannot be reused; `UNEXPIREDBLKS` are retained; `EXPIREDBLKS` are reclaimable.
- Undo tablespace usage: `DBA_TABLESPACE_USAGE_METRICS`/`DBA_FREE_SPACE` for the undo tablespace.
- `TUNED_UNDORETENTION` estimates the retention needed to avoid `ORA-01555`; compare with `MAXQUERYLEN`.

#### Process/session utilization

```
Process utilization % = V$RESOURCE_LIMIT.CURRENT_UTILIZATION / LIMIT_VALUE × 100
```

Do this for `processes` and `sessions`; handle `UNLIMITED`. Compare with `V$LICENSE` for license limits separately.

### 16.4 I/O metrics

#### Throughput

```
Throughput (MB/s) = (SMALL_READ_MEGABYTES + LARGE_READ_MEGABYTES) delta / elapsed seconds
```

Similarly for writes. From `V$IOSTAT_FILE`/`V$IOSTAT_FUNCTION` by file/function.

#### IOPS

```
IOPS = (read requests + write requests) delta / elapsed seconds
```

`V$IOSTAT_FILE` gives small/large and sync read request counts; `V$FILESTAT` gives `PHYRDS`/`PHYWRTS`.

#### Average latency

```
Average latency (ms) = service time delta (ms) / request count delta
```

For `V$IOSTAT_FILE`, service times are already in milliseconds:

```
avg_read_ms = (SMALL_READ_SERVICETIME delta) / (SMALL_READ_REQS delta)
```

For `V$FILESTAT`, `READTIM`/`WRITETIM` are in hundredths of a second:

```
avg_read_ms_per_block = (READTIM delta × 10) / (PHYBLKRD delta)
```

For `V$SYSTEM_EVENT`, average wait:

```
avg_wait_ms = (TIME_WAITED_MICRO delta / 1000) / (TOTAL_WAITS delta)
```

#### Physical vs logical reads

- **Logical reads** = buffer gets (`session logical reads`, `db block gets` + `consistent gets`, `V$SES_IO.BLOCK_GETS + CONSISTENT_GETS`).
- **Physical reads** = blocks read from disk (`physical reads`, `V$SESS_IO.PHYSICAL_READS`, `V$FILESTAT.PHYRDS`).
- **Buffer cache hit ratio** is commonly computed as:

```
1 - physical reads / (db block gets + consistent gets)
```

This ratio can be misleading: it is high for a workload doing millions of logical reads even if performance is poor, and it does not account for direct reads. Use it as a rough indicator, not a tuning target.

#### Per-file vs database-wide

- Per-file: `V$IOSTAT_FILE`, `V$FILESTAT`.
- Per-function: `V$IOSTAT_FUNCTION`, `V$IOSTAT_FUNCTION_DETAIL`.
- Database-wide: sum file/function stats or use `V$SYSMETRIC` (`Physical Reads Per Sec`, `Physical Writes Per Sec`).
- A database-wide average can hide a single hot file with high latency; always drill down.

### 16.5 SQL performance metrics

From `V$SQL`/`V$SQLSTATS`/`DBA_HIST_SQLSTAT`:

| Metric | Formula | Interpretation |
|---|---|---|
| Executions | `EXECUTIONS` (delta) | Work volume |
| Elapsed time | `ELAPSED_TIME` (delta) | Total response time |
| CPU time | `CPU_TIME` (delta) | CPU cost |
| Buffer gets | `BUFFER_GETS` (delta) | Logical I/O |
| Disk reads | `DISK_READS` (delta) | Physical I/O |
| Rows processed | `ROWS_PROCESSED` (delta) | Result/work size |
| Parse calls | `PARSE_CALLS` (delta) | Parse overhead |
| Avg elapsed/exec | `ELAPSED_TIME / EXECUTIONS` | Per-call response |
| Avg CPU/exec | `CPU_TIME / EXECUTIONS` | Per-call CPU |
| Gets/exec | `BUFFER_GETS / EXECUTIONS` | Per-call logical I/O |
| Reads/exec | `DISK_READS / EXECUTIONS` | Per-call physical I/O |
| Rows/exec | `ROWS_PROCESSED / EXECUTIONS` | Result size |
| Parses/exec | `PARSE_CALLS / EXECUTIONS` | Parse efficiency |
| Gets/row | `BUFFER_GETS / NULLIF(ROWS_PROCESSED,0)` | Logical I/O per row |

**Why per-execution averages can mislead:**

- Execution counts differ by orders of magnitude. A statement with one 10-second execution and 1,000,000 fast executions has a small average but may still be the cause of a user complaint.
- A single execution can be slow because of bind peeking, a different plan, or a different data volume (for example, a month-end query).
- `ELAPSED_TIME` includes waits and can be dominated by a few executions; the average hides the distribution.
- Parallel execution can make elapsed/CPU time exceed wall-clock time and can double-count coordinator/worker time.
- `EXECUTIONS = 0` (parse-only cursors) makes division invalid; use `NULLIF(executions,0)`.
- Child cursors aggregate differently: `V$SQL` is per child, `V$SQLSTATS` per SQL ID; averages may mix plans.
- Parse/fetch time is included in `ELAPSED_TIME`; a statement with many fetches can have a high elapsed time even if execution is fast.

**Better comparison approach:**

- Compare statements **within the same workload class** (same module/action/schema, similar execution counts).
- Use **total time** to find impact and **per-execution time** to find efficiency; use both.
- Compare a statement against its **own baseline** and plan hash, not against arbitrary thresholds.
- Use `DBA_HIST_SQLSTAT` over multiple snapshots to see whether a change is sustained.
- Inspect plan changes (`PLAN_HASH_VALUE`) and row-source stats before concluding the SQL text is "bad".

---

## 17. Oracle Architecture Relevant to Performance Monitoring

This section connects the architecture to the views. It is not a complete Oracle internals guide; it explains the structures that produce the numbers in Sections 4–14.

### 17.1 Instance and database

- **Instance** = memory structures (SGA) + background processes. It starts, mounts the database, and opens it.
- **Database** = physical files: data files, control files, redo log files, temp files, parameter file, password file.
- `V$INSTANCE` describes the instance; `V$DATABASE` describes the database.
- A **RAC database** has multiple instances sharing one set of data files; each instance has its own SGA, background processes, redo thread, and undo tablespace (in typical configurations).
- A **CDB** has one instance (or RAC instances) and multiple containers (root + PDBs); each PDB has its own dictionary metadata and can have its own undo mode.

### 17.2 SGA

The SGA contains:

- **Buffer cache** (`DB_CACHE_SIZE`/`DB_nK_CACHE_SIZE`): caches data blocks. Views: `V$BUFFER_POOL_STATISTICS`, `V$DB_CACHE_ADVICE`, `V$SGASTAT`, `V$BH` (contents).
- **Shared pool** (`SHARED_POOL_SIZE`): library cache (parsed SQL/PL/SQL), data dictionary cache (row cache), result cache, and other shared memory. Views: `V$SGASTAT`, `V$LIBRARYCACHE`, `V$ROWCACHE`, `V$SQL`, `V$DB_OBJECT_CACHE`.
- **Large pool** (`LARGE_POOL_SIZE`): shared server sessions, parallel execution message buffers, RMAN I/O buffers, etc. Views: `V$SGASTAT` (pool = large pool), `V$PX_*`.
- **Java pool** (`JAVA_POOL_SIZE`): Java VM memory. Views: `V$SGASTAT`.
- **Streams pool** (`STREAMS_POOL_SIZE`): Oracle Streams/Advanced Queuing memory. Views: `V$SGASTAT`.
- **Redo log buffer** (`LOG_BUFFER`): buffers redo before LGWR writes it. Views: `V$SGA`/`V$SGAINFO`, `V$SYSTEM_EVENT` (`log buffer space`).
- **Fixed SGA**: internal structures, including fixed tables (`X$`). Views: `V$SGA`, `V$SGAINFO`.
- **In-Memory pool** (Database In-Memory option): column store memory. Views: `V$SGASTAT`, `V$IM_*`, `V$INMEMORY_AREA`.

`V$SGA` gives a summary; `V$SGAINFO` gives component sizes; `V$SGASTAT` gives allocation detail.

### 17.3 PGA

The PGA is private memory per server process. For a dedicated server, it contains the session's UGA (sort/hash work areas, cursor state, bind variables, etc.). For shared servers, the UGA is in the large pool/shared pool.

Important PGA structures:

- **Private SQL area / cursor state** — parsed statement, bind variables, runtime state.
- **Work areas** — sort, hash join, bitmap merge, etc.; can be optimal (in memory), one-pass, or multi-pass (spill to temp).
- **Session memory** — session-specific structures.

Views: `V$PGASTAT`, `V$PGA_TARGET_ADVICE`, `V$PROCESS` (PGA memory), `V$PROCESS_MEMORY`, `V$SQL_WORKAREA`, `V$SQL_WORKAREA_ACTIVE`.

### 17.4 Background processes

Key background processes and the views that expose them:

| Process | Role | Views |
|---|---|---|
| DBWn | Writes dirty buffers to data files | `V$BGPROCESS`, `V$PROCESS`, `V$IOSTAT_FUNCTION`, `V$SYSTEM_EVENT` (`db file parallel write`, `free buffer waits`) |
| LGWR | Writes redo to online logs | `V$BGPROCESS`, `V$IOSTAT_FUNCTION`, `V$SYSTEM_EVENT` (`log file sync`, `log file parallel write`) |
| CKPT | Checkpoint coordination | `V$BGPROCESS`, `V$DATAFILE` checkpoint fields, `V$SYSTEM_EVENT` |
| ARCn | Archives redo logs | `V$BGPROCESS`, `V$ARCHIVE_DEST`, `V$ARCHIVED_LOG`, `V$SYSTEM_EVENT` |
| MMON/MMNL | AWR/ASH/metrics management | `V$BGPROCESS`, `DBA_HIST_*`, `V$SYSMETRIC*` |
| SMON | Instance/transaction recovery, space cleanup | `V$BGPROCESS`, `V$FAST_START_TRANSACTIONS`, `V$RECOVERY_PROGRESS` |
| PMON | Process cleanup, registration | `V$BGPROCESS`, `V$PROCESS` |
| RECO | Distributed transaction recovery | `V$BGPROCESS`, `DBA_2PC_*` |
| CJQ0/Jnnn | Scheduler job queue | `V$BGPROCESS`, `DBA_SCHEDULER_*` |
| QMNn | Advanced Queuing | `V$BGPROCESS`, AQ views |
| LMSn/LMD0/LCK0 | RAC global cache/lock management | `V$BGPROCESS`, `GV$*` views, `V$CR_BLOCK_SERVER`/`V$CACHE` (where available) |
| RVWR | Flashback database writer | `V$BGPROCESS`, `V$FLASHBACK_DATABASE_STAT` |
| Dnnn | Dispatchers (shared server) | `V$DISPATCHER`, `V$SHARED_SERVER`, `V$QUEUE` |

`V$BGPROCESS` lists them; `V$PROCESS` gives OS PID/PGA; `V$SESSION` shows background sessions.

### 17.5 Sessions, processes, and transactions

- A **session** is a logical connection; a **process** is the server process executing it (dedicated or shared).
- A **transaction** is a unit of work with undo/redo; it belongs to a session but can outlive a statement.
- `V$SESSION` → `V$PROCESS` via `PADDR = ADDR`.
- `V$SESSION` → `V$TRANSACTION` via `SADDR = SES_ADDR`.
- `V$TRANSACTION` → undo usage; `V$LOCK`/`V$LOCKED_OBJECT` → locks.
- A session can have multiple open cursors (`V$OPEN_CURSOR`), one current SQL (`V$SESSION.SQL_ID`), and many child cursors (`V$SQL`).

### 17.6 Logical and physical I/O

- **Logical I/O** = buffer cache accesses: `db block gets` (current mode) + `consistent gets` (consistent mode). It consumes CPU and latches/mutexes.
- **Physical I/O** = reads/writes to storage: `physical reads`, `physical writes`, direct reads/writes. It consumes I/O bandwidth and adds latency.
- **Direct I/O** bypasses the buffer cache (parallel query, direct-path load, RMAN); it may not show up in buffer cache hit ratios.
- Views: `V$SYSSTAT`, `V$SESSTAT`, `V$SESS_IO`, `V$FILESTAT`, `V$IOSTAT_FILE`, `V$IOSTAT_FUNCTION`, `V$SYSTEM_EVENT`, `V$SQLSTATS`.

### 17.7 Undo and redo

- **Undo** supports rollback, read consistency, and flashback. It is stored in undo segments in an undo tablespace. Views: `V$UNDOSTAT`, `V$TRANSACTION`, `V$ROLLSTAT`, `DBA_UNDO_EXTENTS`, `DBA_ROLLBACK_SEGS`.
- **Redo** supports recovery and Data Guard. It is generated for changes, buffered in the redo log buffer, written by LGWR to online redo logs, and archived by ARCn (in archivelog mode). Views: `V$LOG`, `V$LOGFILE`, `V$LOG_HISTORY`, `V$ARCHIVED_LOG`, `V$ARCHIVE_DEST`, `V$SYSSTAT` (`redo size`).

Undo and redo are different: undo is for rollback/read consistency; redo is for recovery. A large transaction generates both; a `NOLOGGING` operation can generate undo but minimal redo.

### 17.8 Wait events and wait classes

- A session is either **on CPU** or **waiting** on a wait event.
- Wait events are grouped into classes: `User I/O`, `System I/O`, `Commit`, `Concurrency`, `Application`, `Cluster`, `Network`, `Configuration`, `Administrative`, `Scheduler`, `Other`, `Idle`.
- **Idle events** mean the session has no work (for example, waiting for a client message); they are not contention.
- Wait events are **symptoms**; the cause may be a plan, a lock, storage, or application design.
- Views: `V$SYSTEM_EVENT`, `V$SESSION_EVENT`, `V$SESSION_WAIT`, `V$SESSION_WAIT_HISTORY`, `V$ACTIVE_SESSION_HISTORY`, `V$SYSTEM_WAIT_CLASS`, `V$SESSION_WAIT_CLASS`, `V$EVENT_NAME`, `V$EVENT_HISTOGRAM`.

### 17.9 Architecture-to-view map

| Architecture component | Primary views |
|---|---|
| Instance identity/config | `V$INSTANCE`, `V$DATABASE`, `V$VERSION`, `V$PARAMETER`, `V$SPPARAMETER` |
| SGA | `V$SGA`, `V$SGAINFO`, `V$SGASTAT` |
| Buffer cache | `V$BUFFER_POOL_STATISTICS`, `V$DB_CACHE_ADVICE`, `V$BH` |
| Shared pool/library cache | `V$SGASTAT`, `V$LIBRARYCACHE`, `V$ROWCACHE`, `V$SQL`, `V$DB_OBJECT_CACHE` |
| PGA/work areas | `V$PGASTAT`, `V$PGA_TARGET_ADVICE`, `V$PROCESS`, `V$SQL_WORKAREA`, `V$SQL_WORKAREA_ACTIVE` |
| Sessions/processes | `V$SESSION`, `V$PROCESS`, `V$SESSION_CONNECT_INFO`, `V$SESSION_LONGOPS` |
| Transactions/locks | `V$TRANSACTION`, `V$LOCK`, `V$LOCKED_OBJECT`, `V$RESOURCE_LIMIT` |
| SQL/plans | `V$SQL`, `V$SQLSTATS`, `V$SQL_PLAN`, `V$SQL_PLAN_STATISTICS_ALL`, `V$SQL_MONITOR` |
| Wait events | `V$SYSTEM_EVENT`, `V$SESSION_EVENT`, `V$SESSION_WAIT`, `V$ACTIVE_SESSION_HISTORY` |
| Redo/archive | `V$LOG`, `V$LOGFILE`, `V$LOG_HISTORY`, `V$ARCHIVED_LOG`, `V$ARCHIVE_DEST` |
| Undo | `V$UNDOSTAT`, `V$TRANSACTION`, `V$ROLLSTAT`, `DBA_UNDO_EXTENTS` |
| Storage/tablespaces | `DBA_TABLESPACES`, `DBA_DATA_FILES`, `DBA_FREE_SPACE`, `DBA_SEGMENTS`, `V$DATAFILE`, `V$IOSTAT_FILE` |
| Historical | `DBA_HIST_*`, `V$ACTIVE_SESSION_HISTORY`, `DBA_HIST_ACTIVE_SESS_HISTORY` |
| RAC | `GV$*`, `V$INSTANCE.PARALLEL`, `V$ACTIVE_INSTANCES` |
| Multitenant | `V$CONTAINERS`, `V$PDBS`, `CDB_*`, `CON_ID`/`CON_DBID` |

---

## 18. Privileges and Access Requirements

### 18.1 Privileges are object grants, not view names

Oracle's data dictionary views are ordinary SYS-owned views; privileges are granted on the **underlying object**, not on a synonym. The important consequences:

- `V$SESSION` is a public synonym for `SYS.V_$SESSION`. `GRANT SELECT ON V$SESSION` is generally invalid; grant on `SYS.V_$SESSION`.
- `DBA_TABLES` is a view owned by `SYS`; grant `SELECT ON SYS.DBA_TABLES`.
- `DBA_HIST_SQLSTAT` is a view owned by `SYS`; grant `SELECT ON SYS.DBA_HIST_SQLSTAT`.
- A public synonym does not carry privileges. It only resolves a name.

Typical grant syntax:

```sql
GRANT SELECT ON sys.v_$session        TO monitor_user;
GRANT SELECT ON sys.v_$session_wait   TO monitor_user;
GRANT SELECT ON sys.v_$sql            TO monitor_user;
GRANT SELECT ON sys.v_$sqlstat        TO monitor_user;
GRANT SELECT ON sys.dba_tablespaces   TO monitor_user;
GRANT SELECT ON sys.dba_data_files    TO monitor_user;
```

### 18.2 Privilege families

| Privilege | Scope | Notes |
|---|---|---|
| `SELECT` on an individual view | Specific view | Least privilege; preferred for a dedicated monitor |
| `SELECT ANY DICTIONARY` | SYS-owned dictionary/fixed objects | Very broad; lets the grantee read the data dictionary and many dynamic views; does not grant access to user tables |
| `SELECT_CATALOG_ROLE` | Data dictionary views (and some packages) | Broader than most monitors need; contents vary by release; verify what it covers for your V$/DBA views |
| `SELECT ANY TABLE` | All tables/views | Almost never appropriate for monitoring; far too broad |
| `SYSDBA` / `SYSOPER` | Administrative | Not appropriate for a read-only monitoring account |
| `EXECUTE` on a package | Specific package | Needed for snapshot/advisor operations, not for reading views |

**`SELECT ANY DICTIONARY`** is the common shortcut for monitoring tools. It is powerful: it grants read access to SYS-owned dictionary objects, including many dynamic performance views. It should be granted only when the breadth is justified, and it does **not** grant a management-pack license.

**`SELECT_CATALOG_ROLE`** is a predefined role intended for users who need to query the data dictionary. Its exact contents can vary by release. It may not cover every `V$` view; a dedicated monitor often needs explicit grants on the `V_$` views it uses.

### 18.3 `V_$` and `GV_$` grants

Because `V$` is a synonym:

```sql
-- Correct
GRANT SELECT ON sys.v_$session       TO monitor_user;
GRANT SELECT ON sys.gv_$session      TO monitor_user;   -- RAC-wide
GRANT SELECT ON sys.v_$active_session_history TO monitor_user; -- also needs Diagnostics Pack license

-- Incorrect / usually fails
-- GRANT SELECT ON v$session TO monitor_user;
```

If the monitor needs cluster-wide data, grant on the `GV_$` object as well. A grant on `V_$SESSION` does not automatically grant `GV$SESSION`.

### 18.4 SYS ownership and container scope

- Data dictionary and dynamic performance views are owned by `SYS`.
- In a CDB, grants from the root to a **common user** apply across containers for common objects (subject to Oracle's container privilege rules). Grants to a **local user** apply only in that PDB.
- Some CDB-wide views require common-user privileges; local users may see only their container's data.
- `GRANT CONTAINER_DATA` can restrict or extend what a common user sees in certain CDB views; syntax and applicability vary by view/release. Verify in the Security Guide for your version.
- A monitor that connects to a PDB should be granted access in that PDB, or be a common user with the appropriate root grant.

### 18.5 AWR and ASH access

Reading AWR/ASH requires **both**:

1. **A privilege** — `SELECT` on the specific `DBA_HIST_*` view (or a broad dictionary privilege), and
2. **A license** — the Oracle Diagnostics Pack (with the six documented `DBA_HIST_*` exceptions).

Additional privileges may be needed for operations:

- `EXECUTE` on `DBMS_WORKLOAD_REPOSITORY` to create/drop/modify snapshots and baselines.
- `EXECUTE` on `DBMS_ADDM` to run ADDM analyses.
- `EXECUTE` on `DBMS_SQL_MONITOR`/`DBMS_SQLTUNE` for Tuning Pack features (licensed separately).

Granting `SELECT` on `DBA_HIST_*` does not make the use licensed. Granting `EXECUTE` on `DBMS_WORKLOAD_REPOSITORY` does not make AWR licensed. Licensing follows functionality, not privilege.

### 18.6 Example: least-privilege monitoring account

The following is a starting point, not a universal grant script. Add/remove views based on what the monitor actually queries, and only grant AWR/ASH views if the organization is licensed.

```sql
CREATE USER monitor IDENTIFIED BY "change_me";
GRANT CREATE SESSION TO monitor;

-- Session/process visibility
GRANT SELECT ON sys.v_$session              TO monitor;
GRANT SELECT ON sys.v_$session_wait         TO monitor;
GRANT SELECT ON sys.v_$session_event        TO monitor;
GRANT SELECT ON sys.v_$session_wait_class   TO monitor;
GRANT SELECT ON sys.v_$session_wait_history TO monitor;
GRANT SELECT ON sys.v_$session_longops      TO monitor;
GRANT SELECT ON sys.v_$process               TO monitor;
GRANT SELECT ON sys.v_$bgprocess             TO monitor;
GRANT SELECT ON sys.v_$lock                  TO monitor;
GRANT SELECT ON sys.v_$locked_object         TO monitor;
GRANT SELECT ON sys.v_$transaction           TO monitor;
GRANT SELECT ON sys.v_$resource_limit        TO monitor;
GRANT SELECT ON sys.v_$sesstat               TO monitor;
GRANT SELECT ON sys.v_$statname              TO monitor;
GRANT SELECT ON sys.v_$sess_io               TO monitor;

-- SQL/plan visibility
GRANT SELECT ON sys.v_$sql                   TO monitor;
GRANT SELECT ON sys.v_$sqlarea               TO monitor;
GRANT SELECT ON sys.v_$sqlstats              TO monitor;
GRANT SELECT ON sys.v_$sql_plan              TO monitor;
GRANT SELECT ON sys.v_$sql_plan_statistics   TO monitor;
GRANT SELECT ON sys.v_$sql_plan_statistics_all TO monitor;
GRANT SELECT ON sys.v_$sql_workarea          TO monitor;
GRANT SELECT ON sys.v_$sql_workarea_active   TO monitor;
GRANT SELECT ON sys.v_$open_cursor           TO monitor;
GRANT SELECT ON sys.v_$librarycache          TO monitor;

-- System/workload visibility
GRANT SELECT ON sys.v_$sysstat               TO monitor;
GRANT SELECT ON sys.v_$system_event          TO monitor;
GRANT SELECT ON sys.v_$event_name            TO monitor;
GRANT SELECT ON sys.v_$sys_time_model        TO monitor;
GRANT SELECT ON sys.v_$system_wait_class     TO monitor;

-- Instance/database
GRANT SELECT ON sys.v_$instance              TO monitor;
GRANT SELECT ON sys.v_$database              TO monitor;
GRANT SELECT ON sys.v_$version               TO monitor;
GRANT SELECT ON sys.v_$parameter             TO monitor;
GRANT SELECT ON sys.v_$system_parameter      TO monitor;
GRANT SELECT ON sys.v_$option                TO monitor;
GRANT SELECT ON sys.v_$license               TO monitor;

-- Memory
GRANT SELECT ON sys.v_$sga                   TO monitor;
GRANT SELECT ON sys.v_$sgainfo               TO monitor;
GRANT SELECT ON sys.v_$sgastat               TO monitor;
GRANT SELECT ON sys.v_$pgastat               TO monitor;
GRANT SELECT ON sys.v_$pga_target_advice     TO monitor;
GRANT SELECT ON sys.v_$memory_target_advice  TO monitor;
GRANT SELECT ON sys.v_$buffer_pool_statistics TO monitor;
GRANT SELECT ON sys.v_$db_cache_advice       TO monitor;
GRANT SELECT ON sys.v_$shared_pool_advice    TO monitor;

-- I/O and storage
GRANT SELECT ON sys.v_$iostat_file           TO monitor;
GRANT SELECT ON sys.v_$iostat_function       TO monitor;
GRANT SELECT ON sys.v_$iostat_function_detail TO monitor;
GRANT SELECT ON sys.v_$filestat              TO monitor;
GRANT SELECT ON sys.v_$datafile              TO monitor;
GRANT SELECT ON sys.v_$tempfile              TO monitor;
GRANT SELECT ON sys.v_$tempseg_usage         TO monitor;
GRANT SELECT ON sys.v_$temp_space_header     TO monitor;
GRANT SELECT ON sys.v_$filespace_usage       TO monitor;

-- Redo/undo
GRANT SELECT ON sys.v_$log                   TO monitor;
GRANT SELECT ON sys.v_$logfile               TO monitor;
GRANT SELECT ON sys.v_$log_history           TO monitor;
GRANT SELECT ON sys.v_$archived_log          TO monitor;
GRANT SELECT ON sys.v_$archive_dest          TO monitor;
GRANT SELECT ON sys.v_$archive_dest_status   TO monitor;
GRANT SELECT ON sys.v_$undostat              TO monitor;
GRANT SELECT ON sys.v_$rollstat              TO monitor;
GRANT SELECT ON sys.v_$fast_start_transactions TO monitor;

-- Static dictionary views
GRANT SELECT ON sys.dba_tablespaces          TO monitor;
GRANT SELECT ON sys.dba_data_files           TO monitor;
GRANT SELECT ON sys.dba_temp_files           TO monitor;
GRANT SELECT ON sys.dba_free_space           TO monitor;
GRANT SELECT ON sys.dba_segments             TO monitor;
GRANT SELECT ON sys.dba_extents              TO monitor;
GRANT SELECT ON sys.dba_tables               TO monitor;
GRANT SELECT ON sys.dba_indexes              TO monitor;
GRANT SELECT ON sys.dba_lobs                 TO monitor;
GRANT SELECT ON sys.dba_objects              TO monitor;
GRANT SELECT ON sys.dba_tab_statistics       TO monitor;
GRANT SELECT ON sys.dba_ind_statistics       TO monitor;
GRANT SELECT ON sys.dba_scheduler_jobs       TO monitor;
GRANT SELECT ON sys.dba_scheduler_running_jobs TO monitor;
GRANT SELECT ON sys.dba_jobs                 TO monitor;
GRANT SELECT ON sys.v_$dataguard_stats       TO monitor;
```

Review the list before use:

- The Data Guard statistics view is `V$DATAGUARD_STATS`; its underlying object is `SYS.V_$DATAGUARD_STATS`. There is no `DBA_DATAGUARD_STATS`.
- Review every object name in your database with `DBA_OBJECTS`/`DBA_TAB_COLUMNS`; do not run a grant script blindly.
- Do **not** grant AWR/ASH views unless the organization has the Diagnostics Pack license.
- Consider a role (`CREATE ROLE monitor_role; GRANT ... TO monitor_role; GRANT monitor_role TO monitor;`) to manage the grants.

### 18.7 Least-privilege principles

- Grant only the views the monitor queries. A monitor that only needs active sessions does not need `DBA_HIST_*`.
- Separate **live monitoring** (V$/DBA views) from **historical analysis** (AWR/ASH), because the latter is licensed.
- Avoid `SELECT ANY TABLE`, `SELECT ANY DICTIONARY`, `SYSDBA`, and `DBA` unless the breadth is required.
- Use a dedicated account with a password profile and no DDL privileges.
- If the monitor connects through an application, use a dedicated service and a read-only account.
- Audit grants and review them periodically.
- Remember the licensing distinction: **privilege ≠ license**.

---

## 19. Version and Configuration Compatibility

Oracle's view ecosystem evolves. The following are the compatibility considerations that matter most when building SQL or a monitoring tool.

### 19.1 Release timeline and baseline

| Release | Family | Notable view changes |
|---|---|---|
| 11g (11.2) | Legacy but still encountered | `V$SQLSTATS`, `V$SQL_MONITOR`, `V$SQL_PLAN_STATISTICS_ALL`, `V$IOSTAT_*`, `V$MUTEX_SLEEP` available; no multitenant `V$CONTAINERS`/`V$PDBS`; `V$ACTIVE_SESSION_HISTORY` available |
| 12c (12.1/12.2) | Multitenant introduced | `V$CONTAINERS`, `V$PDBS`, `CDB_*` views, `CON_ID` columns; 12.2 widens identifiers to 128 bytes in many views |
| 18c | 12.2-based | Minor view/column additions; `BANNER_FULL`/`BANNER_LEGACY` in `V$VERSION` (verify) |
| 19c | Long-term support | Baseline for this document; many views stable; `V$SQL_MONITOR`/AWR/ASH behavior largely as described |
| 21c | Innovation release | New columns/views in some areas; verify specific view definitions |
| 23ai | Current innovation | New AI-related features and view changes; verify before relying on any column not present in 19c |

**Do not assume** that every view/column in this document exists in every release. Use `DESCRIBE`/`DBA_TAB_COLUMNS` in the target database.

### 19.2 Availability and column changes

- Views can gain columns, and column data types/lengths can change (for example, identifier columns from `VARCHAR2(30)` to `VARCHAR2(128)` in 12.2+).
- Some columns are deprecated (for example, `V$SESSION_WAIT.WAIT_TIME`, `SECONDS_IN_WAIT`); the views remain for compatibility but the values may be less useful than the microsecond/state columns.
- New views appear for new features (multitenant, In-Memory, Data Guard, ASM, etc.).
- `V$LOGSTATS` is not a documented view in 19c/21c/23ai; verify any similarly named view in your environment.
- `DBA_HIST_*` view sets and the six licensing exceptions can change; verify against the licensing guide for your release.

### 19.3 RAC-specific behavior

- `V$` views are **instance-local**; `GV$` views include all instances with `INST_ID`.
- `V$INSTANCE.PARALLEL = 'YES'` indicates RAC.
- `V$ACTIVE_INSTANCES` maps instance names/numbers/hosts.
- `V$THREAD`/`V$LOG` show per-thread redo; `GV$LOG` shows all instances.
- `V$UNDOSTAT`/`V$ROLLSTAT` are per-instance; undo may be local or shared depending on configuration.
- `V$DATAGUARD_STATS` is relevant on standby targets.
- Cross-instance blocking requires `BLOCKING_INSTANCE` + `GV$SESSION`/`GV$LOCK`.
- AWR `INSTANCE_NUMBER` distinguishes instances; `DBA_HIST_DATABASE_INSTANCE` lists them.

### 19.4 CDB/PDB visibility

- `CDB_*` views exist only in a CDB and show all containers (subject to privileges).
- `DBA_*` views queried from the root show whole-CDB metadata; queried from a PDB, they show that PDB's metadata.
- `V$` views return instance-wide data with `CON_ID = 0` from the root for many views; from a PDB, they may be filtered to that container.
- `V$CONTAINERS` includes the root; `V$PDBS` focuses on PDBs (excluding the root).
- `CON_ID` and `CON_DBID` are essential join/filter keys.
- Common users vs local users change what is visible; `CONTAINER_DATA` can restrict common-user visibility in some views.

### 19.5 Enterprise Edition vs Standard Edition and management packs

- Per the 19c *Oracle Database Licensing Information User Manual*, Oracle Diagnostics Pack and Oracle Tuning Pack are **extra-cost EE/EE-ES** packs (and are included in certain EE cloud services). The licensing guide does not list them as SE2 options; confirm SE2 feature availability separately in Oracle's edition feature list and your contract.
- AWR, ASH, ADDM, SQL Monitoring, SQL Tuning Advisor, SQL Access Advisor, and related views/packages are described as pack functionality in the licensing guide. Do not enable or use them on an edition/installation without entitlement.
- Some `V$` views are available in all editions but are still licensed when used as part of a pack feature (for example, `V$ACTIVE_SESSION_HISTORY` is Diagnostics Pack functionality).
- Standard Edition environments may still expose some performance views; availability does not equal entitlement.
- Always verify edition, options, and pack access against the licensing guide and the organization's contract.

### 19.6 Configuration dependencies

| Configuration | Effect |
|---|---|
| `STATISTICS_LEVEL = BASIC` | Disables or reduces collection for many performance features; plan row-source stats, segment stats, and some advisories may be unavailable |
| `STATISTICS_LEVEL = TYPICAL` | Default; most performance data collected; `LAST_*` plan stats may require `ALL` |
| `STATISTICS_LEVEL = ALL` | Adds per-execution row-source stats (`LAST_*`) and more detail; small overhead |
| `CONTROL_MANAGEMENT_PACK_ACCESS` | `DIAGNOSTIC+TUNING`, `DIAGNOSTIC`, `NONE`; controls pack functionality, not entitlement |
| `DB_CACHE_ADVICE` | Enables/disables buffer cache advice; `V$DB_CACHE_ADVICE.ADVICE_STATUS` |
| `PGA_AGGREGATE_TARGET`/`PGA_AGGREGATE_LIMIT` | Affects PGA/work-area behavior and `V$PGASTAT`/advice |
| `MEMORY_TARGET` | Enables automatic memory management; affects `V$MEMORY_TARGET_ADVICE` |
| `TIMED_STATISTICS` | Some timing counters; modern releases use `STATISTICS_LEVEL` |
| `SGA_TARGET`/`SGA_MAX_SIZE` | SGA resizing/advice |
| `UNDO_MANAGEMENT = AUTO` | Required for meaningful `V$UNDOSTAT` values |
| `DB_BLOCK_SIZE`/tablespace block size | Unit conversion for block-based metrics |
| ASM configuration | `V$ASM_*` only meaningful with ASM |
| Data Guard configuration | `V$DATAGUARD_STATS`/archive destination views |

### 19.7 Practical compatibility checklist for monitoring SQL

1. Verify the view exists: `SELECT * FROM DBA_OBJECTS WHERE OBJECT_NAME = 'V_$SESSION'` (or use `V$FIXED_TABLE`).
2. Verify the columns: `DESCRIBE` or `DBA_TAB_COLUMNS` on the underlying `V_$`/`DBA_` object.
3. Verify the unit: read the Oracle Database Reference for that column; do not infer from the name.
4. Verify the licensing: is this view/feature part of Diagnostics/Tuning Pack?
5. Verify the edition/configuration: SE2 vs EE, CDB vs non-CDB, RAC vs single-instance.
6. Avoid `SELECT *` in monitoring code; column order/types can change.
7. Use stable names (`V$STATNAME.NAME`) rather than numeric IDs where possible.
8. Handle `NULL`/`UNLIMITED`/reset/restart cases explicitly.
9. Test on the oldest supported release, not only the newest.
10. Document version-specific branches and mark unverified behavior clearly.

---

## 20. Practical Monitoring and Diagnostic Scenarios

Each walkthrough follows the same structure: the problem, the views, executable SQL, how to read the result, likely causes, and the next investigation step. Thresholds in the SQL are illustrative starting points, not universal rules.

### 20.1 Finding currently active sessions

**Problem:** You need to know who is doing what right now.

**Views:** `V$SESSION`, `V$PROCESS`, `V$SQL`, `V$SESSION_WAIT`.

```sql
SELECT s.sid,
       s.serial#,
       s.username,
       s.schemaname,
       s.machine,
       s.program,
       s.module,
       s.action,
       s.status,
       s.event,
       s.wait_class,
       s.sql_id,
       s.last_call_et,
       TO_CHAR(s.logon_time, 'YYYY-MM-DD HH24:MI:SS') AS logon_time
FROM   v$session s
WHERE  s.status = 'ACTIVE'
AND    s.type = 'USER'
ORDER  BY s.last_call_et DESC;
```

**Reading the result:** Each row is an active user session. `EVENT`/`WAIT_CLASS` show what it is waiting on; `SQL_ID` identifies the current statement; `LAST_CALL_ET` is seconds since the last call (for an active session, a long value suggests a long-running call).

**Possible causes:** Normal workload, a long query, a blocked session, a session waiting on an idle event (for example, between calls), or a background job using a user session.

**Next steps:** Join to `V$SQL` for text/plan; join to `V$SESSION_WAIT` for parameters; use ASH for recent history; check `BLOCKING_SESSION`.

### 20.2 Identifying long-running queries

**Problem:** A query has been running longer than expected.

**Views:** `V$SESSION`, `V$SQL`, `V$SESSION_LONGOPS`, `V$SQL_PLAN`.

```sql
SELECT s.sid,
       s.serial#,
       s.username,
       s.sql_id,
       s.sql_child_number,
       s.sql_exec_start,
       s.last_call_et AS seconds_since_last_call,
       ROUND(q.elapsed_time / 1000000, 2) AS sql_elapsed_seconds,
       ROUND(q.cpu_time / 1000000, 2)     AS sql_cpu_seconds,
       q.executions,
       SUBSTR(q.sql_text, 1, 200) AS sql_text
FROM   v$session s
LEFT   JOIN v$sql q
       ON q.sql_id = s.sql_id
      AND q.child_number = s.sql_child_number
WHERE  s.status = 'ACTIVE'
AND    s.type = 'USER'
AND    s.last_call_et > 60
ORDER  BY s.last_call_et DESC;
```

Progress for long operations:

```sql
SELECT sid, serial#, opname, target,
       sofar, totalwork, units,
       ROUND(100 * sofar / NULLIF(totalwork, 0), 1) AS pct_done,
       time_remaining, elapsed_seconds, sql_id, message
FROM   v$session_longops
WHERE  totalwork > 0
ORDER  BY start_time DESC;
```

**Reading the result:** `LAST_CALL_ET` and `SQL_ELAPSED_SECONDS` show duration; `V$SESSION_LONGOPS` shows progress for operations longer than about six seconds. A query can be long because it is doing work or because it is waiting.

**Possible causes:** Large table scans, missing/unusable indexes, a bad plan, stale statistics, row-lock or enqueue waits, I/O latency, parallel execution skew, or a PL/SQL loop doing many statements.

**Next steps:** Inspect `V$SQL_PLAN`/`V$SQL_PLAN_STATISTICS_ALL`, `V$SESSION_WAIT`, ASH, and the blocking views. Use SQL Monitor (Tuning Pack) for a long parallel/expensive execution if licensed.

### 20.3 Finding blocking and blocked sessions

**Problem:** Sessions are hanging because another session holds a lock.

**Views:** `V$SESSION`, `V$LOCK`, `V$LOCKED_OBJECT`, `DBA_OBJECTS`, `V$WAIT_CHAINS`.

```sql
SELECT w.sid           AS waiter_sid,
       w.serial#       AS waiter_serial,
       w.username      AS waiter_user,
       w.event         AS waiter_event,
       w.wait_class    AS waiter_wait_class,
       w.last_call_et  AS waiter_seconds,
       b.sid           AS blocker_sid,
       b.serial#       AS blocker_serial,
       b.username      AS blocker_user,
       b.event         AS blocker_event,
       b.sql_id        AS blocker_sql,
       w.final_blocking_session
FROM   v$session w
JOIN   v$session b
       ON b.sid = w.blocking_session
WHERE  w.blocking_session IS NOT NULL
ORDER  BY w.last_call_et DESC;
```

Locks and objects:

```sql
SELECT l.sid,
       s.username,
       l.type,
       l.id1,
       l.id2,
       l.lmode,
       l.request,
       l.ctime,
       l.block
FROM   v$lock l
JOIN   v$session s ON s.sid = l.sid
WHERE  l.block = 1
OR     l.request > 0
ORDER  BY l.block DESC, l.ctime DESC;
```

```sql
SELECT lo.session_id,
       s.username,
       o.owner,
       o.object_name,
       o.object_type,
       lo.locked_mode
FROM   v$locked_object lo
JOIN   v$session s ON s.sid = lo.session_id
JOIN   dba_objects o ON o.object_id = lo.object_id
ORDER  BY lo.session_id, o.owner, o.object_name;
```

**Reading the result:** The waiter has `REQUEST > 0` and usually `LMODE = 0`; the blocker has `LMODE > 0` and `BLOCK = 1`. `V$LOCKED_OBJECT` identifies the table. `FINAL_BLOCKING_SESSION` follows the chain to the root blocker.

**Possible causes:** Uncommitted DML, an unindexed foreign key causing table-level locks, `LOCK TABLE`, DDL, a long transaction, or an application bug that never commits.

**Next steps:** Identify the blocker's transaction (`V$TRANSACTION` via `SADDR = SES_ADDR`), the object, and the application. Ask the owner to commit/rollback; kill a session only after review. Fix the application's transaction/locking design.

### 20.4 Investigating high CPU consumption

**Problem:** The host or database is CPU-bound.

**Views:** `V$SESSTAT`, `V$STATNAME`, `V$SESSION`, `V$SQLSTATS`, `V$SYS_TIME_MODEL`, `V$OSSTAT`, `V$SYSMETRIC_HISTORY`.

Top sessions by CPU:

```sql
SELECT s.sid,
       s.serial#,
       s.username,
       s.status,
       st.value AS cpu_centiseconds
FROM   v$sesstat st
JOIN   v$statname n ON n.statistic# = st.statistic#
JOIN   v$session s  ON s.sid = st.sid
WHERE  n.name = 'CPU used by this session'
AND    st.value > 0
ORDER  BY st.value DESC
FETCH FIRST 20 ROWS ONLY;
```

Top SQL by CPU:

```sql
SELECT sql_id,
       executions,
       ROUND(cpu_time / 1000000, 2) AS cpu_seconds,
       ROUND(cpu_time / NULLIF(executions, 0) / 1000, 2) AS avg_cpu_ms,
       buffer_gets,
       disk_reads,
       SUBSTR(sql_text, 1, 120) AS sql_snippet
FROM   v$sqlstats
WHERE  executions > 0
ORDER  BY cpu_time DESC
FETCH FIRST 20 ROWS ONLY;
```

DB CPU as a share of DB time:

```sql
SELECT ROUND(100 * cpu.value / NULLIF(dbtime.value, 0), 2) AS db_cpu_pct
FROM   v$sys_time_model dbtime
JOIN   v$sys_time_model cpu ON cpu.stat_name = 'DB CPU'
WHERE  dbtime.stat_name = 'DB time';
```

**Reading the result:** High `CPU used by this session` identifies the sessions; high `CPU_TIME` in `V$SQLSTATS` identifies the statements. A high `DB CPU / DB time` ratio indicates CPU-bound database work.

**Possible causes:** Inefficient SQL (high buffer gets per row), hard parsing/literal SQL, PL/SQL loops, parallel execution, high concurrency, compression/encryption, or a host-level CPU consumer outside Oracle.

**Next steps:** Inspect the top SQL plans and row-source stats; check `parse count (hard)`/`V$SQL_SHARED_CURSOR`; use ASH to see CPU vs wait; consider resource manager for prioritization. Do not assume a high CPU value is a database problem if the host is shared.

### 20.5 Identifying expensive SQL statements

**Problem:** You need the SQL that consumes the most time/resources.

**Views:** `V$SQLSTATS`, `V$SQL`, `V$SQL_PLAN`, `DBA_HIST_SQLSTAT`, `DBA_HIST_SQLTEXT`.

Top SQL by elapsed time:

```sql
SELECT sql_id,
       executions,
       ROUND(elapsed_time / 1000000, 2) AS elapsed_seconds,
       ROUND(cpu_time / 1000000, 2)     AS cpu_seconds,
       buffer_gets,
       disk_reads,
       rows_processed,
       ROUND(elapsed_time / NULLIF(executions, 0) / 1000, 2) AS avg_elapsed_ms,
       SUBSTR(sql_text, 1, 120) AS sql_snippet
FROM   v$sqlstats
WHERE  executions > 0
ORDER  BY elapsed_time DESC
FETCH FIRST 20 ROWS ONLY;
```

Top SQL by buffer gets (logical I/O):

```sql
SELECT sql_id,
       executions,
       buffer_gets,
       ROUND(buffer_gets / NULLIF(executions, 0)) AS gets_per_exec,
       disk_reads,
       rows_processed,
       SUBSTR(sql_text, 1, 120) AS sql_snippet
FROM   v$sqlstats
WHERE  executions > 0
ORDER  BY buffer_gets DESC
FETCH FIRST 20 ROWS ONLY;
```

Historical top SQL:

```sql
SELECT sql_id,
       plan_hash_value,
       SUM(executions_delta) AS executions,
       ROUND(SUM(elapsed_time_delta) / 1000000, 2) AS elapsed_seconds,
       ROUND(SUM(cpu_time_delta) / 1000000, 2)     AS cpu_seconds,
       SUM(buffer_gets_delta) AS buffer_gets
FROM   dba_hist_sqlstat
WHERE  dbid = :dbid
AND    instance_number = :inst
AND    snap_id BETWEEN :begin_snap AND :end_snap
GROUP  BY sql_id, plan_hash_value
ORDER  BY elapsed_seconds DESC
FETCH FIRST 20 ROWS ONLY;
```

**Reading the result:** Total elapsed/CPU identifies impact; buffer gets identifies logical I/O; per-execution averages identify efficiency. A statement can be expensive because it runs often (high total, low average) or because each run is slow (low total, high average).

**Possible causes:** Bad plan, missing/unusable index, stale statistics, literal SQL/hard parsing, bind peeking, parallel skew, I/O latency, row-lock contention, or a large result set.

**Next steps:** Inspect `V$SQL_PLAN`/`V$SQL_PLAN_STATISTICS_ALL`; check `LAST_ANALYZED`/`STALE_STATS`; compare plan hashes; use SQL Tuning Advisor (Tuning Pack) if licensed; consider SQL plan baselines for stability.

### 20.6 Investigating high physical I/O

**Problem:** Disk I/O is high or slow.

**Views:** `V$IOSTAT_FILE`, `V$FILESTAT`, `V$DATAFILE`, `V$SYSTEM_EVENT`, `V$SQLSTATS`, `V$SEGMENT_STATISTICS`.

Per-file latency:

```sql
SELECT d.name,
       i.small_read_reqs,
       i.large_read_reqs,
       ROUND(i.small_read_servicetime / NULLIF(i.small_read_reqs, 0), 2) AS avg_small_read_ms,
       i.small_sync_read_latency,
       i.access_method,
       i.asynch_io,
       i.retries_on_error
FROM   v$iostat_file i
JOIN   v$datafile d ON d.file# = i.file_no
WHERE  i.small_read_reqs > 0
ORDER  BY avg_small_read_ms DESC
FETCH FIRST 20 ROWS ONLY;
```

I/O waits:

```sql
SELECT event, wait_class, total_waits,
       ROUND(time_waited_micro / 1000000, 2) AS seconds,
       ROUND(time_waited_micro / NULLIF(total_waits, 0), 1) AS avg_microseconds
FROM   v$system_event
WHERE  wait_class IN ('User I/O', 'System I/O')
ORDER  BY time_waited_micro DESC
FETCH FIRST 20 ROWS ONLY;
```

Top SQL by disk reads:

```sql
SELECT sql_id, executions, disk_reads, buffer_gets,
       ROUND(elapsed_time / 1000000, 2) AS elapsed_seconds,
       SUBSTR(sql_text, 1, 120) AS sql_snippet
FROM   v$sqlstats
WHERE  executions > 0
ORDER  BY disk_reads DESC
FETCH FIRST 20 ROWS ONLY;
```

**Reading the result:** High request counts with high average latency identify hot/slow files. `V$SYSTEM_EVENT` shows whether I/O waits dominate. `V$SQLSTATS` links I/O volume to SQL.

**Possible causes:** Storage latency/queueing, full scans, a working set larger than the buffer cache, direct-path I/O, poorly placed files, or a noisy neighbor.

**Next steps:** Map files to segments (`DBA_SEGMENTS.HEADER_FILE`), inspect the SQL plans, check `V$DB_CACHE_ADVICE`, review storage metrics outside Oracle, and consider partitioning/indexing.

### 20.7 Diagnosing high wait-event activity

**Problem:** The database is slow and you need the dominant wait.

**Views:** `V$SYSTEM_EVENT`, `V$SESSION_WAIT`, `V$SESSION_EVENT`, `V$ACTIVE_SESSION_HISTORY`, `V$EVENT_NAME`.

Top non-idle waits:

```sql
SELECT event,
       wait_class,
       total_waits,
       ROUND(time_waited_micro / 1000000, 2) AS seconds,
       ROUND(time_waited_micro / NULLIF(total_waits, 0), 1) AS avg_microseconds
FROM   v$system_event
WHERE  wait_class <> 'Idle'
ORDER  BY time_waited_micro DESC
FETCH FIRST 25 ROWS ONLY;
```

Current wait details:

```sql
SELECT sid, event, wait_class, state,
       ROUND(wait_time_micro / 1000, 1) AS wait_ms,
       p1text, p1, p2text, p2, p3text, p3
FROM   v$session_wait
WHERE  wait_class <> 'Idle'
ORDER  BY wait_time_micro DESC;
```

ASH attribution (Diagnostics Pack):

```sql
SELECT NVL(wait_class, 'CPU') AS wait_class,
       event,
       COUNT(*) AS samples
FROM   v$active_session_history
WHERE  sample_time > SYSTIMESTAMP - INTERVAL '10' MINUTE
GROUP  BY NVL(wait_class, 'CPU'), event
ORDER  BY samples DESC
FETCH FIRST 20 ROWS ONLY;
```

**Reading the result:** The event/class with the most time is the lead. Average wait distinguishes frequent short waits from rare long waits. ASH shows which SQL/module/session contributed.

**Possible causes:** `User I/O`/`System I/O` → storage or scans; `Commit` → commit rate/LGWR; `Concurrency` → latches/mutexes/enqueues; `Application` → application locks/waits; `Cluster` → RAC interconnect; `Network` → client/dblink; `Configuration` → undersized logs/parameters.

**Next steps:** Join `V$SESSION_WAIT` to `V$SESSION`/`V$SQL`; use ASH for attribution; check blocking; inspect the relevant subsystem (storage, redo, shared pool).

### 20.8 Monitoring tablespace capacity

**Problem:** A tablespace may run out of space.

**Views:** `DBA_DATA_FILES`, `DBA_FREE_SPACE`, `DBA_TABLESPACES`, `DBA_TABLESPACE_USAGE_METRICS`, `DBA_SEGMENTS`.

```sql
SELECT d.tablespace_name,
       ROUND(SUM(d.bytes) / 1024 / 1024, 1) AS size_mb,
       ROUND(SUM(CASE WHEN d.autoextensible = 'YES' THEN d.maxbytes ELSE d.bytes END) / 1024 / 1024, 1) AS max_mb,
       ROUND(NVL(SUM(f.free_bytes), 0) / 1024 / 1024, 1) AS free_mb,
       ROUND(100 * (SUM(d.bytes) - NVL(SUM(f.free_bytes), 0)) / SUM(d.bytes), 2) AS used_pct
FROM   dba_data_files d
LEFT   JOIN (SELECT tablespace_name, SUM(bytes) AS free_bytes
             FROM   dba_free_space
             GROUP  BY tablespace_name) f
       ON f.tablespace_name = d.tablespace_name
GROUP  BY d.tablespace_name
ORDER  BY used_pct DESC;
```

Quick usage metric:

```sql
SELECT m.tablespace_name,
       ROUND(m.used_space * t.block_size / 1024 / 1024, 1) AS used_mb,
       ROUND(m.tablespace_size * t.block_size / 1024 / 1024, 1) AS total_mb,
       m.used_percent
FROM   dba_tablespace_usage_metrics m
JOIN   dba_tablespaces t ON t.tablespace_name = m.tablespace_name
ORDER  BY m.used_percent DESC;
```

Top segments in a tablespace:

```sql
SELECT owner, segment_name, segment_type,
       ROUND(bytes / 1024 / 1024, 1) AS size_mb,
       extents
FROM   dba_segments
WHERE  tablespace_name = :tablespace_name
ORDER  BY bytes DESC
FETCH FIRST 20 ROWS ONLY;
```

**Reading the result:** `USED_PCT` is the current pressure; `MAX_MB` accounts for autoextend; `FREE_MB`/largest free extent indicate whether a large allocation can succeed.

**Possible causes:** Data growth, an unexpected large load, missing purge/archiving, autoextend disabled or at max, OS filesystem full, or a temporary segment in the wrong tablespace.

**Next steps:** Add/resize data files, enable autoextend (with a max), purge/archive data, partition large tables, or move segments. Use `DBA_HIST_TBSPC_SPACE_USAGE` for growth trend.

### 20.9 Monitoring temporary tablespace usage

**Problem:** Temp tablespace is filling or a query fails with `ORA-01652`.

**Views:** `DBA_TEMP_FREE_SPACE`, `V$TEMP_SPACE_HEADER`, `V$TEMPSEG_USAGE`, `V$SQL_WORKAREA_ACTIVE`, `DBA_TEMP_FILES`.

```sql
SELECT tablespace_name,
       ROUND(tablespace_size / 1024 / 1024, 1) AS size_mb,
       ROUND(allocated_space / 1024 / 1024, 1) AS allocated_mb,
       ROUND(free_space / 1024 / 1024, 1) AS free_mb,
       ROUND(100 * allocated_space / NULLIF(tablespace_size, 0), 2) AS used_pct
FROM   dba_temp_free_space
ORDER  BY used_pct DESC;
```

Current temp consumers:

```sql
SELECT s.sid,
       s.serial#,
       s.username,
       u.tablespace,
       u.segtype,
       u.blocks,
       u.extents,
       u.sql_id
FROM   v$tempseg_usage u
JOIN   v$session s ON s.saddr = u.session_addr
ORDER  BY u.blocks DESC;
```

Active work areas spilling:

```sql
SELECT sid, sql_id, operation_type, number_passes,
       ROUND(actual_mem_used / 1024 / 1024, 1) AS actual_mb,
       ROUND(tempseg_size / 1024 / 1024, 1) AS temp_mb,
       tablespace
FROM   v$sql_workarea_active
WHERE  tempseg_size IS NOT NULL
ORDER  BY tempseg_size DESC;
```

**Reading the result:** `DBA_TEMP_FREE_SPACE` shows tablespace-level pressure; `V$TEMPSEG_USAGE` identifies sessions/SQL; `V$SQL_WORKAREA_ACTIVE` shows whether a work area is spilling and how many passes.

**Possible causes:** Large sorts/hash joins, PGA undersized, parallel execution, a rogue query, or temp files at max size. Temp usage is transient; a historical high-water mark is not necessarily a current problem.

**Next steps:** Tune the SQL (indexes, join method), increase PGA target if advised, add/resize temp files, or stop the rogue session. Use `V$SQL_WORKAREA` to find multi-pass operations.

### 20.10 Investigating undo pressure

**Problem:** Undo tablespace is growing, `ORA-01555` occurs, or transactions are failing with undo errors.

**Views:** `V$UNDOSTAT`, `V$TRANSACTION`, `V$ROLLSTAT`, `DBA_UNDO_EXTENTS`, `DBA_TABLESPACE_USAGE_METRICS`.

```sql
SELECT begin_time,
       end_time,
       undoblks,
       txncount,
       maxquerylen,
       maxqueryid,
       maxconcurrency,
       unxpstealcnt,
       ssolderrcnt,
       nospaceerrcnt,
       activeblks,
       unexpiredblks,
       expiredblks,
       tuned_undoretention
FROM   v$undostat
WHERE  begin_time > SYSDATE - 1
ORDER  BY begin_time DESC;
```

Long-running transactions:

```sql
SELECT s.sid,
       s.serial#,
       s.username,
       t.start_date,
       ROUND((SYSDATE - t.start_date) * 24, 2) AS hours_open,
       t.used_ublk,
       t.used_urec,
       t.status
FROM   v$transaction t
JOIN   v$session s ON s.saddr = t.ses_addr
ORDER  BY t.start_date;
```

**Reading the result:** `SSOLDERRCNT > 0` means `ORA-01555`; `NOSPACEERRCNT > 0` means undo space failures; `UNXPSTEALCNT`/`UNXPBLKREUCNT` indicate unexpired undo reuse; `MAXQUERYLEN` vs `TUNED_UNDORETENTION` indicates the retention requirement.

**Possible causes:** Undo tablespace too small, `UNDO_RETENTION` too low, long-running queries competing with DML, long transactions, `RETENTION GUARANTEE` with insufficient space, or a large batch operation.

**Next steps:** Increase undo tablespace/retention, shorten long queries/transactions, batch large DML, and monitor `V$UNDOSTAT` after changes. Do not shrink undo while it is active.

### 20.11 Monitoring redo generation and archival

**Problem:** Log switches are frequent, archiving is behind, or commits are slow.

**Views:** `V$LOG`, `V$LOGFILE`, `V$LOG_HISTORY`, `V$ARCHIVED_LOG`, `V$ARCHIVE_DEST_STATUS`, `V$SYSSTAT`, `V$SYSTEM_EVENT`.

```sql
SELECT group#, thread#, sequence#,
       ROUND(bytes / 1024 / 1024, 1) AS size_mb,
       members, archived, status,
       first_change#, next_change#
FROM   v$log
ORDER  BY thread#, group#;
```

Log switch interval:

```sql
SELECT thread#,
       sequence#,
       first_time,
       ROUND((first_time - LAG(first_time) OVER (PARTITION BY thread# ORDER BY sequence#)) * 24 * 60, 2) AS minutes_since_prev
FROM   v$log_history
WHERE  first_time > SYSDATE - 1
ORDER  BY thread#, sequence#;
```

Archive destination health:

```sql
SELECT dest_id, dest_name, status, destination,
       archived_thread#, archived_seq#, applied_thread#, applied_seq#, error
FROM   v$archive_dest_status
ORDER  BY dest_id;
```

Redo rate:

```sql
SELECT name, value
FROM   v$sysstat
WHERE  name IN ('redo size', 'redo writes', 'redo synch time', 'redo synch writes')
ORDER  BY name;
```

**Reading the result:** Frequent switches (short intervals) with small logs suggest undersized logs or high redo; `ARCHIVED = 'NO'` on active/current logs with archive errors suggests archiving is behind; destination `STATUS`/`ERROR` identifies failures.

**Possible causes:** High DML, large transactions, small log files, slow archive storage, Data Guard synchronous transport, or a full FRA.

**Next steps:** Resize/add redo log groups, fix the archive destination, reduce redo (batch commits, `NOLOGGING` where appropriate — with recovery implications), and check FRA space. Do not change log size during an active archive backlog without understanding the impact.

### 20.12 Identifying resource limit pressure

**Problem:** New connections/processes fail, or the database is near a hard limit.

**Views:** `V$RESOURCE_LIMIT`, `V$PARAMETER`, `V$LICENSE`, `V$SESSION`, `V$PROCESS`.

```sql
SELECT resource_name,
       current_utilization,
       max_utilization,
       initial_allocation,
       limit_value
FROM   v$resource_limit
ORDER  BY resource_name;
```

Sessions/processes pressure:

```sql
SELECT resource_name,
       current_utilization,
       max_utilization,
       limit_value,
       CASE
         WHEN limit_value = 'UNLIMITED' THEN NULL
         ELSE ROUND(100 * current_utilization / TO_NUMBER(limit_value), 2)
       END AS pct_used
FROM   v$resource_limit
WHERE  resource_name IN ('processes', 'sessions')
ORDER  BY resource_name;
```

**Reading the result:** A ratio near 100% means the next connection/process may fail. `MAX_UTILIZATION` shows the historical high-water since startup.

**Possible causes:** Connection leak, pool misconfiguration, a traffic spike, `processes`/`sessions` set too low, or DML/enqueue lock exhaustion.

**Next steps:** Increase `processes`/`sessions` (requires restart for `processes` in many cases), fix leaks, use connection pooling, and check `V$LICENSE` separately for license limits.

### 20.13 Investigating memory pressure

**Problem:** The SGA or PGA is under pressure, causing waits, spills, or ORA-04031.

**Views:** `V$SGA`, `V$SGAINFO`, `V$SGASTAT`, `V$PGASTAT`, `V$PGA_TARGET_ADVICE`, `V$DB_CACHE_ADVICE`, `V$SHARED_POOL_ADVICE`, `V$MEMORY_TARGET_ADVICE`, `V$SQL_WORKAREA`.

```sql
SELECT name, ROUND(value / 1024 / 1024, 1) AS size_mb
FROM   v$sga
ORDER  BY value DESC;
```

PGA pressure:

```sql
SELECT name, value, unit
FROM   v$pgastat
WHERE  name IN ('aggregate PGA target parameter', 'total PGA allocated',
                'total PGA in use', 'over allocation count',
                'cache hit percentage', 'total freeable PGA memory')
ORDER  BY name;
```

Shared pool free memory:

```sql
SELECT name, ROUND(bytes / 1024 / 1024, 1) AS mb
FROM   v$sgastat
WHERE  pool = 'shared pool'
AND    name IN ('free memory', 'permanent memory');
```

Work-area spills:

```sql
SELECT sql_id, operation_type, last_execution,
       last_memory_used, max_tempseg_size, multipasses_executions
FROM   v$sql_workarea
WHERE  multipasses_executions > 0
ORDER  BY multipasses_executions DESC;
```

**Reading the result:** Low shared-pool free memory plus reloads (`V$LIBRARYCACHE`) suggests shared-pool pressure; high PGA allocation relative to target plus over-allocation suggests PGA pressure; multi-pass work areas confirm spills.

**Possible causes:** Undersized SGA/PGA, shared-pool fragmentation, hard parsing/large SQL area, large sorts/hash joins, In-Memory allocation, or automatic memory management misallocation.

**Next steps:** Use the advice views (`V$DB_CACHE_ADVICE`, `V$SHARED_POOL_ADVICE`, `V$PGA_TARGET_ADVICE`, `V$MEMORY_TARGET_ADVICE`) to size components; tune the SQL causing spills; check OS memory and `MEMORY_MAX_TARGET`.

### 20.14 Analyzing database workload over time

**Problem:** You need to understand the workload pattern (when it is busy, what dominates).

**Views:** `DBA_HIST_SYSMETRIC_SUMMARY`, `DBA_HIST_SYS_TIME_MODEL`, `DBA_HIST_SYSTEM_EVENT`, `DBA_HIST_SQLSTAT`, `DBA_HIST_SNAPSHOT`.

Average Active Sessions trend:

```sql
SELECT s.begin_time,
       ROUND(m.average, 2) AS aas,
       ROUND(m.maxval, 2) AS max_aas
FROM   dba_hist_sysmetric_summary m
JOIN   dba_hist_snapshot s
       ON s.snap_id = m.snap_id
      AND s.dbid = m.dbid
      AND s.instance_number = m.instance_number
WHERE  m.metric_name = 'Average Active Sessions'
AND    m.dbid = :dbid
AND    m.instance_number = :inst
AND    s.end_interval_time > SYSTIMESTAMP - INTERVAL '7' DAY
ORDER  BY s.begin_time;
```

Top wait classes per day:

```sql
WITH e AS (
  SELECT TRUNC(s.begin_interval_time) AS day,
         e.wait_class,
         e.event_name,
         e.time_waited_micro,
         LAG(e.time_waited_micro) OVER (PARTITION BY e.event_name, e.wait_class
                                        ORDER BY e.snap_id) AS prev_time
  FROM   dba_hist_system_event e
  JOIN   dba_hist_snapshot s
         ON s.snap_id = e.snap_id
        AND s.dbid = e.dbid
        AND s.instance_number = e.instance_number
  WHERE  e.dbid = :dbid
  AND    e.instance_number = :inst
  AND    e.wait_class <> 'Idle'
  AND    s.end_interval_time > SYSTIMESTAMP - INTERVAL '7' DAY
)
SELECT day,
       wait_class,
       ROUND(SUM(time_waited_micro - prev_time) / 1000000, 1) AS wait_seconds
FROM   e
WHERE  prev_time IS NOT NULL
GROUP  BY day, wait_class
ORDER  BY day, wait_seconds DESC;
```

**Reading the result:** AAS shows concurrency; the wait-class trend shows what the workload waits on over time. Compare days/hours and correlate with batch windows.

**Possible causes:** Scheduled reports/batches, backups, month-end processing, data growth, plan changes, or user traffic patterns.

**Next steps:** Correlate with `DBA_SCHEDULER_JOBS`/job logs, RMAN schedules, and application release times. Use ASH for the busiest windows and `DBA_HIST_SQLSTAT` for the top SQL in those windows.

### 20.15 Comparing performance between two AWR snapshots

**Problem:** Performance changed between two periods; you need to compare them.

**Views:** `DBA_HIST_SNAPSHOT`, `DBA_HIST_SYS_TIME_MODEL`, `DBA_HIST_SYSTEM_EVENT`, `DBA_HIST_SQLSTAT`, `DBA_HIST_SQL_PLAN`, `DBA_HIST_PARAMETER`.

Step 1 — DB time and AAS:

```sql
SELECT s.snap_id,
       s.begin_interval_time,
       s.end_interval_time,
       ROUND((t.value - LAG(t.value) OVER (ORDER BY s.snap_id)) / 1000000, 2) AS db_time_seconds,
       ROUND(((t.value - LAG(t.value) OVER (ORDER BY s.snap_id)) / 1000000) /
             NULLIF((CAST(s.end_interval_time AS DATE) - CAST(s.begin_interval_time AS DATE)) * 86400, 0), 2) AS aas
FROM   dba_hist_sys_time_model t
JOIN   dba_hist_snapshot s
       ON s.snap_id = t.snap_id
      AND s.dbid = t.dbid
      AND s.instance_number = t.instance_number
WHERE  t.stat_name = 'DB time'
AND    t.dbid = :dbid
AND    t.instance_number = :inst
AND    s.snap_id BETWEEN :begin_snap AND :end_snap
ORDER  BY s.snap_id;
```

Step 2 — Top SQL delta:

```sql
SELECT sql_id,
       plan_hash_value,
       SUM(executions_delta) AS executions,
       ROUND(SUM(elapsed_time_delta) / 1000000, 2) AS elapsed_seconds,
       ROUND(SUM(cpu_time_delta) / 1000000, 2)     AS cpu_seconds,
       SUM(buffer_gets_delta) AS buffer_gets,
       SUM(disk_reads_delta) AS disk_reads,
       ROUND(SUM(elapsed_time_delta) / NULLIF(SUM(executions_delta), 0) / 1000, 2) AS avg_elapsed_ms
FROM   dba_hist_sqlstat
WHERE  dbid = :dbid
AND    instance_number = :inst
AND    snap_id BETWEEN :begin_snap AND :end_snap
GROUP  BY sql_id, plan_hash_value
ORDER  BY elapsed_seconds DESC
FETCH FIRST 20 ROWS ONLY;
```

Step 3 — Wait events delta:

```sql
WITH e AS (
  SELECT event_name,
         wait_class,
         snap_id,
         time_waited_micro,
         LAG(time_waited_micro) OVER (PARTITION BY event_name ORDER BY snap_id) AS prev_time
  FROM   dba_hist_system_event
  WHERE  dbid = :dbid
  AND    instance_number = :inst
  AND    snap_id BETWEEN :begin_snap AND :end_snap
  AND    wait_class <> 'Idle'
)
SELECT event_name,
       wait_class,
       ROUND(SUM(time_waited_micro - prev_time) / 1000000, 2) AS wait_seconds
FROM   e
WHERE  prev_time IS NOT NULL
GROUP  BY event_name, wait_class
ORDER  BY wait_seconds DESC
FETCH FIRST 20 ROWS ONLY;
```

Step 4 — Plan changes:

```sql
SELECT sql_id,
       COUNT(DISTINCT plan_hash_value) AS plans,
       MIN(snap_id) AS first_snap,
       MAX(snap_id) AS last_snap
FROM   dba_hist_sqlstat
WHERE  dbid = :dbid
AND    instance_number = :inst
AND    snap_id BETWEEN :begin_snap AND :end_snap
GROUP  BY sql_id
HAVING COUNT(DISTINCT plan_hash_value) > 1
ORDER  BY plans DESC;
```

**Reading the result:** If DB time/AAS increased and a wait class increased, the wait class is the lead. If a SQL statement's elapsed time increased with a new plan hash, the plan change is the lead. If the plan is unchanged but executions increased, the workload volume increased.

**Possible causes:** Plan regressions, statistics changes, parameter changes, data growth, new workload, storage changes, or application changes.

**Next steps:** Compare plans (`DBA_HIST_SQL_PLAN`) and parameters (`DBA_HIST_PARAMETER`); use ASH for the exact transition window; fix statistics/plan stability; validate with a new baseline after the change.

---

## 21. Additional Useful Views Worth Exploring

The views below are not documented with the full A–G template, but they are valuable in specific investigations. Availability and column sets vary by release; verify each in your database before relying on it.

### 21.1 Metrics, services, and workload

| View | What it adds |
|---|---|
| `V$SYSMETRIC` | Current system metric values (short/long duration groups) |
| `V$SYSMETRIC_HISTORY` | Recent system metric values at their sampling intervals |
| `V$SYSMETRIC_SUMMARY` | Summary (min/max/avg/stddev) of system metrics over the recent window |
| `V$CON_SYSMETRIC_SUMMARY` | PDB/container-level system metric summaries (where available) |
| `V$OSSTAT` | Operating-system statistics (CPU, load, memory, etc.) |
| `V$SERVICE_STATS` | Service-level statistics (calls, DB time, CPU, waits) |
| `V$SERVICEMETRIC` | Current service-level metrics (response time, throughput, errors) |
| `V$SERVICEMETRIC_HISTORY` | Historical service-level metrics |
| `V$SESSMETRIC` | Per-session metrics (CPU, I/O, wait time) |
| `V$EVENT_HISTOGRAM` / `V$EVENT_HISTOGRAM_MICRO` | Wait-time distributions by event |
| `V$FILE_HISTOGRAM` | I/O latency histograms for files |
| `V$TEMP_HISTOGRAM` | I/O latency histograms for temp files |
| `V$SEGMENT_STATISTICS` | Segment-level logical/physical I/O and contention (requires `STATISTICS_LEVEL` TYPICAL/ALL) |
| `V$SEGSTAT` / `V$SEGSTAT_NAME` | Raw segment statistics and statistic-name metadata |
| `V$PQ_SESSTAT` / `V$PQ_TQSTAT` / `V$PQ_SYSSTAT` | Parallel execution session/queue/system statistics |

### 21.2 SQL, cursors, and plans

| View | What it adds |
|---|---|
| `V$SQL_BIND_CAPTURE` | Captured bind values for a SQL cursor (when bind capture is enabled) |
| `V$SQL_BIND_METADATA` | Bind metadata (types/lengths) for a SQL cursor |
| `V$SQL_SHARED_CURSOR` | Reasons child cursors are not shared |
| `V$SQLTEXT` / `V$SQLTEXT_WITH_NEWLINES` | SQL text in pieces (legacy; prefer `V$SQL.SQL_FULLTEXT`) |
| `V$SQL_OPTIMIZER_ENV` | Optimizer environment for a cursor |
| `V$SQL_PLAN_MONITOR` | Per-plan-line real-time SQL monitoring (Tuning Pack) |
| `V$SQL_MONITOR_SESSTAT` / `V$SQL_MONITOR_STATNAME` | Session/statistic detail for monitored executions |
| `V$SQL_WORKAREA_ACTIVE` | Currently active work areas and temp spills |
| `V$SQL_WORKAREA` | Work-area execution history by cursor |
| `V$OPEN_CURSOR` | Currently open cursors per session |
| `V$DB_OBJECT_CACHE` | Objects cached in the library cache |

### 21.3 Memory and caching

| View | What it adds |
|---|---|
| `V$BH` | Buffer cache contents (block-level; advanced) |
| `V$BUFFER_POOL` | Buffer pool configuration (where available) |
| `V$DB_CACHE_ADVICE` | Buffer cache size advice |
| `V$SHARED_POOL_ADVICE` | Shared pool size advice |
| `V$ROWCACHE` | Data dictionary/row cache statistics |
| `V$RESULT_CACHE_STATISTICS` | Result cache hit/miss statistics |
| `V$RESULT_CACHE_MEMORY` | Result cache memory allocation |
| `V$RESULT_CACHE_OBJECTS` | Result cache objects |
| `V$RESULT_CACHE_DEPENDENCY` | Result cache dependencies |
| `V$PROCESS_MEMORY` | Detailed process memory breakdown (where available) |
| `V$MEMORY_DYNAMIC_COMPONENTS` | Dynamic memory component sizes/targets |
| `V$MEMORY_RESIZE_OPS` / `V$MEMORY_CURRENT_RESIZE_OPS` | Memory resize operations |
| `V$SGA_DYNAMIC_COMPONENTS` | SGA dynamic component sizes/targets |
| `V$SGA_RESIZE_OPS` | SGA resize operations |

### 21.4 Locks, contention, and sessions

| View | What it adds |
|---|---|
| `V$ENQUEUE_LOCK` | Enqueue lock details (where available) |
| `V$ENQUEUE_STAT` / `V$ENQUEUE_STATISTICS` | Enqueue statistics |
| `V$WAIT_CHAINS` | Blocking/waiting chains (where available) |
| `V$LATCHHOLDER` / `V$LATCH_PARENT` | Latch holders/parent detail |
| `V$SESS_IO` | Per-session block I/O counters |
| `V$SESSION_WAIT_HISTORY` | Last ten waits per session |
| `V$ACTIVE_SESSION_HISTORY` | Sampled active-session history (Diagnostics Pack) |
| `V$SESSION_CONNECT_INFO` | Client/network connection details |
| `V$SESSION_LONGOPS` | Long-running operation progress |
| `V$DBLINK` | Database links in use |

### 21.5 Storage, redo, undo, and recovery

| View | What it adds |
|---|---|
| `V$TABLESPACE` | Tablespace names/numbers |
| `V$DATAFILE_HEADER` | Data file header information (where available) |
| `V$TEMPFILE` | Temp file identity/status |
| `V$TEMP_EXTENT_MAP` / `V$TEMP_EXTENT_POOL` | Temp extent allocation/cache |
| `V$SORT_SEGMENT` | Sort segment usage (where available) |
| `V$ROLLNAME` | Undo/rollback segment name mapping |
| `DBA_UNDO_EXTENTS` | Undo extent status (active/unexpired/expired) |
| `DBA_ROLLBACK_SEGS` | Undo segment metadata |
| `DBA_TABLESPACE_USAGE_METRICS` | Tablespace used/total/percent |
| `DBA_TEMP_FREE_SPACE` | Temp tablespace size/allocated/free |
| `V$ARCHIVE_GAP` | Archive gap detection (standby) |
| `V$ARCHIVE_PROCESSES` | Archiver process state |
| `V$REDO_DEST_RESP_HISTOGRAM` | Redo destination response histogram (where available) |
| `V$RECOVERY_FILE_DEST` | Fast recovery area configuration |
| `V$FLASH_RECOVERY_AREA_USAGE` / `V$RECOVERY_AREA_USAGE` | FRA usage |
| `V$INSTANCE_RECOVERY` | Recovery-related parameter/estimate information |
| `V$RECOVERY_PROGRESS` | Recovery progress |
| `V$FAST_START_SERVERS` | Parallel recovery servers (where available) |

### 21.6 Backup, RMAN, and Data Guard

| View | What it adds |
|---|---|
| `V$BACKUP` | Backup status of files |
| `V$BACKUP_SET` / `V$BACKUP_DATAFILE` | Backup set/file details |
| `V$BACKUP_ASYNC_IO` / `V$BACKUP_SYNC_IO` | RMAN I/O detail |
| `V$RMAN_STATUS` / `V$RMAN_BACKUP_JOB_DETAILS` | RMAN job status/detail |
| `V$DATAGUARD_STATS` | Apply/transport lag and finish time |
| `V$DATAGUARD_CONFIG` | Data Guard configuration (where available) |
| `V$MANAGED_STANDBY` | Managed standby process state |
| `V$LOGSTDBY_STATS` | Logical standby statistics |
| `V$STANDBY_LOG` | Standby redo log information |

### 21.7 RAC, ASM, multitenant, and resource manager

| View | What it adds |
|---|---|
| `V$ACTIVE_INSTANCES` | Instance name/number/host mapping |
| `V$THREAD` | Redo thread information |
| `V$ASM_DISK_STAT` / `V$ASM_DISKGROUP_STAT` | Lightweight ASM disk/group stats (preferred for monitoring) |
| `V$ASM_DISK_IOSTAT` | ASM disk I/O statistics |
| `V$ASM_OPERATION` | ASM long-running operations |
| `V$ASM_FILE` / `V$ASM_ALIAS` | ASM file/alias information |
| `V$ASM_CLIENT` | Databases using ASM disk groups |
| `V$CONTAINERS` / `V$PDBS` | Container/PDB inventory |
| `CDB_TABLES` / `CDB_INDEXES` / `CDB_SEGMENTS` / `CDB_OBJECTS` | Whole-CDB metadata |
| `CDB_DATA_FILES` / `CDB_TABLESPACES` | Whole-CDB storage metadata |
| `CDB_USERS` / `CDB_SCHEDULER_JOBS` | Whole-CDB users/jobs |
| `V$RSRC_PLAN` / `V$RSRC_CONSUMER_GROUP` / `V$RSRC_SESSION_INFO` | Resource manager plan/group/session state |
| `V$RSRC_PLAN_HISTORY` | Resource plan changes |
| `DBA_RSRC_PLANS` / `DBA_RSRC_CONSUMER_GROUPS` / `DBA_RSRC_PLAN_DIRECTIVES` | Resource manager definitions |

### 21.8 Diagnostics and object usage

| View | What it adds |
|---|---|
| `V$DIAG_INFO` | Diagnostic destination/trace/alert paths |
| `V$DIAG_ALERT_EXT` | Structured alert-log entries (where available) |
| `V$OBJECT_USAGE` | Index usage monitoring (when enabled) |
| `DBA_INDEX_USAGE` | Index usage statistics (12c+, when enabled) |
| `V$FIXED_TABLE` | Fixed table/view inventory |
| `V$FIXED_VIEW_DEFINITION` | Definitions of fixed views |
| `V$DATABASE_INCARNATION` | Database incarnations/resetlogs history |
| `V$CONTROLFILE` | Control file names/status |
| `V$TIME_ZONE_NAMES` | Available time zone names (where available) |

### 21.9 Additional AWR/historical views

| View | What it adds |
|---|---|
| `DBA_HIST_SYS_TIME_MODEL` | Historical DB time/CPU/time-model statistics |
| `DBA_HIST_OSSTAT` | Historical OS statistics |
| `DBA_HIST_SERVICE_STAT` / `DBA_HIST_SERVICE_WAIT_CLASS` | Service-level history |
| `DBA_HIST_LATCH` / `DBA_HIST_LATCH_MISSES_SUMMARY` | Historical latch statistics |
| `DBA_HIST_MUTEX_SLEEP` | Historical mutex sleeps |
| `DBA_HIST_BG_EVENT_SUMMARY` | Background-process event summary |
| `DBA_HIST_FILEMETRIC_HISTORY` | Historical file metrics |
| `DBA_HIST_DATAFILE` / `DBA_HIST_TABLESPACE` | Historical file/tablespace metadata |
| `DBA_HIST_TEMPSEG_USAGE` | Historical temp segment usage |
| `DBA_HIST_UNDOSTAT` | Historical undo statistics (exempt from Diagnostics Pack per licensing guide) |
| `DBA_HIST_SQL_BIND_METADATA` | Historical bind metadata |
| `DBA_HIST_ASH_SNAPSHOT` | ASH snapshot helper for snapshot-level joins |
| `DBA_HIST_SNAP_ERROR` | AWR snapshot errors (exempt view) |
| `DBA_HIST_SEG_STAT_OBJ` | Historical segment object metadata (exempt view) |
| `DBA_HIST_BASELINE` / `DBA_HIST_WR_CONTROL` | Baseline/AWR settings |

**Notes:**

- Some views require specific initialization parameters (`STATISTICS_LEVEL`, `CONTROL_MANAGEMENT_PACK_ACCESS`, resource manager, ASM, Data Guard, etc.).
- Some are available only in RAC, ASM, CDB, or Data Guard configurations.
- Availability and column sets change across releases; use `DESCRIBE`/`DBA_TAB_COLUMNS`.
- Licensing still applies: `DBA_HIST_*` and ASH-related views are Diagnostics Pack except the documented exemptions.

---

## 22. References

### 22.1 Oracle documentation

- **Oracle Database Reference 19c** — the authoritative source for view purposes, columns, and data types:
  https://docs.oracle.com/en/database/oracle/oracle-database/19/refrn/
  Individual view pages follow the pattern `https://docs.oracle.com/en/database/oracle/oracle-database/19/refrn/V-SESSION.html` (for `V$SESSION`), `.../DBA_HIST_SQLSTAT.html`, etc.
- **Oracle Database Reference 21c:** https://docs.oracle.com/en/database/oracle/oracle-database/21/refrn/
- **Oracle Database Reference 23ai:** https://docs.oracle.com/en/database/oracle/oracle-database/23/refrn/
- **Oracle Database Performance Tuning Guide 19c:** https://docs.oracle.com/en/database/oracle/oracle-database/19/tgdba/
- **Oracle Database SQL Tuning Guide 19c:** https://docs.oracle.com/en/database/oracle/oracle-database/19/tgsql/
- **Oracle Database Administrator's Guide 19c:** https://docs.oracle.com/en/database/oracle/oracle-database/19/admin/
- **Oracle Database Concepts 19c:** https://docs.oracle.com/en/database/oracle/oracle-database/19/cncpt/
- **Oracle Multitenant Administrator's Guide 19c:** https://docs.oracle.com/en/database/oracle/oracle-database/19/multitenant-admin/
- **Oracle Real Application Clusters Administration and Deployment Guide 19c:** https://docs.oracle.com/en/database/oracle/oracle-database/19/racad/
- **Oracle Database Licensing Information User Manual 19c:** https://docs.oracle.com/en/database/oracle/oracle-database/19/dblic/
- **Oracle Database Security Guide 19c:** https://docs.oracle.com/en/database/oracle/oracle-database/19/dbseg/
- **Oracle Database PL/SQL Packages and Types Reference 19c:** https://docs.oracle.com/en/database/oracle/oracle-database/19/arpls/
  - `DBMS_WORKLOAD_REPOSITORY`: https://docs.oracle.com/en/database/oracle/oracle-database/19/arpls/DBMS_WORKLOAD_REPOSITORY.html
  - `DBMS_ADDM`: https://docs.oracle.com/en/database/oracle/oracle-database/19/arpls/DBMS_ADDM.html
  - `DBMS_STATS`: https://docs.oracle.com/en/database/oracle/oracle-database/19/arpls/DBMS_STATS.html
  - `DBMS_SQLTUNE`: https://docs.oracle.com/en/database/oracle/oracle-database/19/arpls/DBMS_SQLTUNE.html
  - `DBMS_SQL_MONITOR`: https://docs.oracle.com/en/database/oracle/oracle-database/19/arpls/DBMS_SQL_MONITOR.html
- **Oracle Data Guard Concepts and Administration 19c:** https://docs.oracle.com/en/database/oracle/oracle-database/19/sbydb/
- **Oracle Database Backup and Recovery User's Guide 19c:** https://docs.oracle.com/en/database/oracle/oracle-database/19/bradv/
- **Oracle Automatic Storage Management Administrator's Guide 19c:** https://docs.oracle.com/en/database/oracle/oracle-database/19/ostmg/
- **Oracle Database Upgrade Guide 19c:** https://docs.oracle.com/en/database/oracle/oracle-database/19/upgrd/

### 22.2 Specific documentation used for verification

The following facts were checked against Oracle 19c documentation while preparing this reference:

- `V$SESSION`, `V$SQL`, `V$SQLSTATS`, `V$SQLAREA`, `V$SQL_PLAN`, `V$SQL_PLAN_STATISTICS`, `V$SQL_PLAN_STATISTICS_ALL`, `V$SQL_MONITOR`, `V$SQL_WORKAREA`, `V$SQL_WORKAREA_ACTIVE`, `V$SQL_SHARED_CURSOR`, `V$LIBRARYCACHE` columns/types.
- `V$SYSTEM_EVENT`, `V$SESSION_EVENT`, `V$SYSTEM_WAIT_CLASS`, `V$SESSION_WAIT_CLASS`, `V$SYS_TIME_MODEL`, `V$SESS_TIME_MODEL`, `V$STATNAME`, `V$SESSTAT` columns/types and units.
- `V$SGA`, `V$SGAINFO`, `V$SGASTAT`, `V$PGASTAT`, `V$PGA_TARGET_ADVICE`, `V$MEMORY_TARGET_ADVICE`, `V$BUFFER_POOL_STATISTICS`, `V$DB_CACHE_ADVICE`, `V$SHARED_POOL_ADVICE`.
- `V$IOSTAT_FILE`, `V$IOSTAT_FUNCTION`, `V$IOSTAT_FUNCTION_DETAIL`, `V$FILESTAT`, `V$TEMPSEG_USAGE`, `V$TEMP_SPACE_HEADER`, `V$FILESPACE_USAGE`, `V$ASM_DISK`, `V$ASM_DISKGROUP`.
- `V$LOG`, `V$LOGFILE`, `V$LOG_HISTORY`, `V$ARCHIVED_LOG`, `V$ARCHIVE_DEST`, `V$UNDOSTAT`, `V$ROLLSTAT`, `V$TRANSACTION`, `V$FAST_START_TRANSACTIONS`.
- `V$LATCH`, `V$LATCH_MISSES`, `V$MUTEX_SLEEP`, `V$MUTEX_SLEEP_HISTORY`, `V$SESSION_WAIT`, `V$SESSION_WAIT_HISTORY`, `V$ACTIVE_SESSION_HISTORY`.
- `DBA_HIST_SNAPSHOT`, `DBA_HIST_DATABASE_INSTANCE`, `DBA_HIST_SYSSTAT`, `DBA_HIST_SYSTEM_EVENT`, `DBA_HIST_SYSMETRIC_SUMMARY`, `DBA_HIST_SYSMETRIC_HISTORY`, `DBA_HIST_ACTIVE_SESS_HISTORY`, `DBA_HIST_SQLSTAT`, `DBA_HIST_SQLTEXT`, `DBA_HIST_SQL_PLAN`, `DBA_HIST_SEG_STAT`, `DBA_HIST_TBSPC_SPACE_USAGE`, `DBA_HIST_RESOURCE_LIMIT`, `DBA_HIST_PARAMETER`.
- `DBA_TABLESPACES`, `DBA_DATA_FILES`, `DBA_FREE_SPACE`, `DBA_SEGMENTS`, `V$TEMP_SPACE_HEADER`, `V$FILESPACE_USAGE`.
- Oracle 19c *Licensing Information User Manual* rules for Diagnostics Pack/Tuning Pack, including the six exempt `DBA_HIST_*` views:
  `DBA_HIST_SNAPSHOT`, `DBA_HIST_DATABASE_INSTANCE`, `DBA_HIST_SNAP_ERROR`, `DBA_HIST_SEG_STAT`, `DBA_HIST_SEG_STAT_OBJ`, `DBA_HIST_UNDOSTAT`.

### 22.3 Documentation notes

- Oracle documentation is version-specific. A view or column documented for 19c may differ in 11g, 12c, 21c, or 23ai.
- Where this document marks behavior as "verify in your release" or "where available", the item is release/configuration-dependent and was not asserted as universal.
- `V$LOGSTATS` is not a documented Oracle dynamic performance view in 19c/21c/23ai; the redo-related alternatives are documented in Section 11.4.
- Column lists in this document are selective by design. The Oracle Database Reference remains the authoritative complete list.
- This document contains no application-specific schema, query, or implementation details.

---

*End of reference.*
