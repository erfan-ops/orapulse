# Oracle Connections, Security, and Privileges

## Connection roles

OraPulse uses two intentionally separate Oracle roles:

- **Central application schema:** `ORAPULSE_DATABASE_URL` connects as a dedicated `orapulse` application-schema identity. It owns OraPulse users, revocable sessions, encrypted target definitions, collection runs/schedules, sampled metrics, alert state and rule overrides, and capability/identity state. The API readiness check executes a read-only `SELECT 1 FROM dual`. Alembic uses this identity only; migrations must never run as SYS.
- **Monitored target:** per-target endpoints and authentication mode are stored in the central schema. Target passwords are encrypted with `ORAPULSE_TARGET_ENCRYPTION_KEY`; API responses return only safe connection metadata and `has_credentials`. Target access is bounded, timed, and opens transactions in Oracle read-only mode. There is no arbitrary SQL or target DDL/DML route.

The central service and a DWH monitoring target may share a host/service but must use separate connection records, users, passwords, and privileges.

## Configuration and secrets

Configure the central URL, encryption key, bootstrap account, secure-cookie policy, CORS origins,
login/request bounds, collector cadence, and retention through the placeholder template documented
in [Configuration](../operations/configuration.md). Privilege-relevant rules:

- The central `ORAPULSE_DATABASE_URL` must use the dedicated `orapulse` application-schema identity,
  never SYS. Alembic uses that same identity.
- Target passwords are encrypted with the external `ORAPULSE_TARGET_ENCRYPTION_KEY`; the key is never
  stored in the database. Back it up separately. Losing it makes stored passwords unrecoverable.
- Bootstrap Admin values are optional, paired, and used only while the user table is empty. Remove
  them after setup. The API fails closed if targets exist without the encryption key.
- SYSDBA target access requires `ORAPULSE_ENVIRONMENT=development`,
  `ORAPULSE_ALLOW_DEVELOPMENT_SYSDBA=true`, and the exact `SYS` username. It is rejected in
  production and is not a production monitoring recommendation.
- Session cookies are `SameSite=Strict`; serve the frontend and API same-site over HTTPS when
  `ORAPULSE_SESSION_COOKIE_SECURE=true`.

### Explicit local-development target seed (optional)

The one-shot `orapulse-seed-targets` command is restricted to `ORAPULSE_ENVIRONMENT=development`; it is not a deployment or production provisioning mechanism. Use it only when explicitly choosing to add local development definitions into a non-production central OraPulse registry. Before running, verify that `ORAPULSE_DATABASE_URL` points to the intended development schema: the command cannot determine whether a remote central database is production. It makes no connection to monitored target databases and does not validate their connectivity. The command requires an already bootstrapped active Admin and a configured target encryption key. New target passwords are encrypted before storage; records with existing display names are skipped and never overwritten. Normal Admin UI/API registration remains available.

Create the ignored `backend/.secrets/targets.json` locally, with owner-only permissions on POSIX systems, as a non-empty JSON array. Use the `TargetCreate` fields illustrated with synthetic placeholders below; never copy real secrets into tracked files, documentation, tests, or logs:

```json
[
  {
    "display_name": "Development target",
    "host": "db.example.invalid",
    "port": 1521,
    "service_name": "devpdb",
    "username": "monitor_user",
    "password": "<local secret>",
    "authentication_mode": "password",
    "enabled": true
  }
]
```

Run from `backend` with the explicit confirmation flag:

```powershell
uv run orapulse-seed-targets --confirm-local-development
```

The importer accepts only the fixed `.secrets/targets.json` path, refuses symbolic links, limits the file to 256 KiB, rejects invalid/duplicate entries without echoing submitted values, and reports only aggregate added/skipped counts. Keep the file and any local secret store protected. `.secrets/` is Git-ignored; verify local Git status before sharing or committing.

## SYSDBA development policy

The SYS account is not a deployment recommendation. It is accepted only when all of these are true: environment is explicitly `development`, `ORAPULSE_ALLOW_DEVELOPMENT_SYSDBA=true`, username is exactly `SYS` case-insensitively, and authentication mode is explicitly `sysdba`. `python-oracledb` receives `AUTH_MODE_SYSDBA`; ordinary SYS/password authentication is rejected. The target manager additionally issues only fixed read-only diagnostic queries and starts read-only transactions. Never place a SYS URL in the central application database setting.

For production, create a dedicated least-privilege monitoring user and grant only the read access needed for the collector capabilities you intend to enable. No grants are issued by OraPulse. The Step 3 collector uses these fixed source views/contracts; actual grant syntax and whether direct grants are required depends on your Oracle configuration and must be reviewed with its administrator:

| Capability | Fixed read-only source | Operational note |
|---|---|---|
| Identity | `V$DATABASE`, `V$INSTANCE`, `V$VERSION` | Readable identity is used for fingerprinting and rate-baseline validity. |
| Session summary/diagnostics | `V$SESSION` | Aggregate counts and a row-limited list of active or blocked user sessions; no SQL text/binds. |
| Session/process limits | `V$RESOURCE_LIMIT` | Two fixed resource rows used by the session-utilization alert rule; `UNLIMITED` limits are skipped. |
| Workload counters | `V$SYSSTAT` | Explicit allowlist of five system-stat counters. |
| Host CPU | `V$OSSTAT` | Reads `BUSY_TIME` and `IDLE_TIME`; CPU percent is derived only from two valid counter rates. |
| Wait counters | `V$SYSTEM_WAIT_CLASS` | Non-idle wait classes; no AWR/ASH history. |
| Memory | `V$SGA`, `V$PGASTAT` | Selected SGA/PGA byte observations. |
| Tablespace usage | `DBA_TABLESPACE_USAGE_METRICS`, `DBA_TABLESPACES` | This data-dictionary capability may require additional explicit review/grants; do not broaden privileges automatically. |
| Temporary usage | `V$TEMP_SPACE_HEADER` | Collected independently; can degrade if view/columns are unavailable. |
| Top SQL counters | `V$SQLSTATS` | Row-limited shared-pool SQL ID, plan hash, and counters. SQL text is excluded by default; enabling `ORAPULSE_COLLECTOR_SQL_TEXT_ENABLED` selects a bounded `SUBSTR(sql_text, 1, 1000)` and may require the same view/column grants. Bind values are never collected. |

The exact statements, grouped by collection group with their binds and row limits, are listed in [`target-collection-queries.sql`](target-collection-queries.sql) together with read-only grant checks the target administrator can run.

### Least-privilege grant template (review only)

The following is a **reviewable template**, not something OraPulse executes. Adjust names, tablespace,
and password handling for your environment; run it only as an authorized Oracle administrator after
reviewing the exact SQL and grant policy. `V$` names are public synonyms; direct grants must target
the underlying `V_$` objects. Never store the password in this file or in application configuration.

Target monitoring account:

```sql
-- Run as an authorized target DBA. Replace placeholders; do not commit real values.
CREATE USER orapulse_monitor IDENTIFIED BY "<local secret>";
GRANT CREATE SESSION TO orapulse_monitor;

GRANT SELECT ON v_$database TO orapulse_monitor;
GRANT SELECT ON v_$instance TO orapulse_monitor;
GRANT SELECT ON v_$version TO orapulse_monitor;
GRANT SELECT ON v_$session TO orapulse_monitor;
GRANT SELECT ON v_$resource_limit TO orapulse_monitor;
GRANT SELECT ON v_$sysstat TO orapulse_monitor;
GRANT SELECT ON v_$osstat TO orapulse_monitor;
GRANT SELECT ON v_$system_wait_class TO orapulse_monitor;
GRANT SELECT ON v_$sga TO orapulse_monitor;
GRANT SELECT ON v_$pgastat TO orapulse_monitor;
GRANT SELECT ON v_$temp_space_header TO orapulse_monitor;
GRANT SELECT ON v_$sqlstats TO orapulse_monitor;
GRANT SELECT ON dba_tablespace_usage_metrics TO orapulse_monitor;
GRANT SELECT ON dba_tablespaces TO orapulse_monitor;
```

- `DBA_TABLESPACE_USAGE_METRICS` / `DBA_TABLESPACES` are data-dictionary views and may be exposed
  through `SELECT_CATALOG_ROLE` in some deployments. Prefer the narrowest direct grants that satisfy
  your policy.
- The top-SQL SQL-text opt-in uses the same `V_$SQLSTATS` grant plus a bounded `SUBSTR`; no extra
  bind-value access is needed.
- Unavailable views/columns remain capability states; do not add broad roles or use SYS as a
  shortcut.

Central application schema (migration identity, never SYS):

```sql
-- Run as an authorized DBA. Adjust quota/tablespace to your policy.
GRANT CREATE SESSION, CREATE TABLE, CREATE INDEX TO orapulse;
ALTER USER orapulse QUOTA UNLIMITED ON USERS;  -- replace USERS/limit as appropriate
```

Alembic needs schema-owner DDL for its own objects. If any statement fails, report the exact
requirement and stop; do not switch identities or grant privileges automatically.

Alert evaluation does not require additional target privileges: the collector evaluates fixed rules against its own persisted central-store samples and never connects to a target for alerting. If the collector is stopped, evaluation stops; the API does not compensate.

The collector runs fixed `SELECT` statements over manager-controlled read-only transactions. Each query is isolated: a missing grant or unsupported view is recorded as a capability state without discarding successful sibling data. Review [Monitoring Metrics and Collection](monitoring-metrics.md) for interval defaults, units, derivations, bounds, and limitations. Do not run migrations as SYS; do not switch to SYS or grant privileges as a fallback when a monitored view is unavailable.

## Applying schema migrations

Back up the central schema before applying DDL. Confirm explicitly that the environment grants schema-owner DDL required for the `orapulse` application identity. Review the migration source and offline Oracle DDL first (see [Deployment](../operations/deployment.md#migrations-backups-and-rollback)):

```powershell
Set-Location backend
uv run alembic upgrade head --sql
uv run alembic upgrade head
```

The first command compiles SQL only; it does not connect. The second applies pending migrations to the central `ORAPULSE_DATABASE_URL` only. On 2026-11-09 a read-only `uv run alembic current` reported `0005_top_sql_details (head)`, `uv run alembic check` reported no metadata drift, and a live data-dictionary query found 21 plain `TIMESTAMP(6)` columns with no time-zone variant; no migration was applied by that verification pass. The operator previously reported applying the earlier migrations; on 2026-11-03 an authorized local run connected to the central schema (readiness reported `central_database: ok`) and the read-only collector persisted runs and samples there. These checks do not prove every deployment privilege or that a restore will succeed. Do not rerun migrations merely for verification, switch identities, or grant privileges if deployment checks fail. The migrations target Oracle 19c: boolean application values use `INTEGER` columns constrained to `0` or `1`, UUIDs use 32-character hexadecimal strings, and persisted timestamps use plain Oracle `TIMESTAMP` without time zone. The collection revision adds central lease, run, schedule, metric sample, bounded session/tablespace/top-SQL sample, capability, and latest identity tables. The history/retention revision adds target/metric/time, sample/run and retention-time indexes; it does not add application tables. If downsampling is requested but the matching history exceeds one page, the API rejects the request rather than returning misleading page-local extrema. Offline SQL is generated and tested by the repository; that is not proof of live schema state. Subsequent migration work should remain reviewable and reversible where data semantics allow.

## Encryption backup and rotation

Fernet ciphertext requires the same external key for future decryption. Keep a protected backup of the key coordinated with central database backups, restricted to authorized operators. Losing the key makes registered target passwords unusable. Rotating the key requires an explicit controlled decrypt/re-encrypt migration while both old and new keys are available; it cannot be done by replacing the environment variable alone. Do not export key material into database backups, logs, documentation, or browser bundles.

## Troubleshooting

Readiness returns `not_configured` if the central URL is absent and `unavailable` for a failed read-only central check; driver diagnostics and credential-bearing URLs are intentionally not returned. Target connection tests report bounded latency, available database/service/instance names, and coarse categories such as `authentication`, `service_unavailable`, `insufficient_privileges`, `network`, or `connection_failed`. Verify host/service configuration, network policy, wallet/TLS settings, and the target identity's least-privilege access in the operator's trusted environment. OraPulse does not disable TLS verification or probe alternate endpoints when a check is denied. See [Operations troubleshooting](../operations/troubleshooting.md) for the full checklist.

Do not paste environment-file contents, passwords, URL strings, encryption keys, raw Oracle errors, or SQL text into tickets/logs. Local `.env` files remain ignored by Git.
