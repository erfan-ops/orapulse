# Oracle Connections, Security, and Privileges

## Connection roles

OraPulse uses two intentionally separate Oracle roles:

- **Central application schema:** `ORAPULSE_DATABASE_URL` connects as a dedicated `orapulse` application-schema identity. It owns OraPulse users, revocable sessions, encrypted target definitions, collection runs/schedules, sampled metrics, alert state and rule overrides, and capability/identity state. The API readiness check executes a read-only `SELECT 1 FROM dual`. Alembic uses this identity only; migrations must never run as SYS.
- **Monitored target:** per-target endpoints and authentication mode are stored in the central schema. Target passwords are encrypted with `ORAPULSE_TARGET_ENCRYPTION_KEY`; API responses return only safe connection metadata and `has_credentials`. Target access is bounded, timed, and opens transactions in Oracle read-only mode. There is no arbitrary SQL or target DDL/DML route.

The central service and a DWH monitoring target may share a host/service but must use separate connection records, users, passwords, and privileges.

## Environment configuration

Copy `backend/.env.example` to the ignored `backend/.env` and configure values through a protected local secret store or deployment secret manager. Required/optional variables:

| Variable | Purpose |
|---|---|
| `ORAPULSE_DATABASE_URL` | Oracle SQLAlchemy URL for the central `orapulse` schema; percent-encode URL-special characters or build with SQLAlchemy `URL.create()` in deployment tooling. Never use SYS. |
| `ORAPULSE_TARGET_ENCRYPTION_KEY` | Fernet-compatible 32-byte URL-safe Base64 key. Generate once using `uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`, store outside the database, back it up securely, and do not regenerate when ciphertext exists. |
| `ORAPULSE_BOOTSTRAP_ADMIN_USERNAME` / `ORAPULSE_BOOTSTRAP_ADMIN_PASSWORD` | Optional, paired local bootstrap inputs. A first Admin is inserted only when the user table is empty; the password is Argon2id-hashed. Remove bootstrap values after initial setup. |
| `ORAPULSE_SESSION_COOKIE_SECURE` | Must be `true` in production behind HTTPS; set `false` only for local HTTP development. |
| `ORAPULSE_SESSION_TTL_SECONDS` | Bounded session lifetime (default 8 hours; accepted range 5 minutes–7 days). |
| `ORAPULSE_ALLOW_DEVELOPMENT_SYSDBA` | Defaults to `false`; only set `true` in local development when explicitly managing SYSDBA test targets. Production rejects this mode. |
| `ORAPULSE_ENVIRONMENT` | `development`, `test`, or `production`. Production requires the central DB, target encryption key, and secure cookies; bootstrap credentials are needed only while the user table is empty. |
| `ORAPULSE_CORS_ORIGINS` | JSON array of trusted browser origins, no paths, queries, or fragments. |

On startup with a configured central database, the API creates the first Admin from the paired bootstrap variables only if the user table is empty. If the table is empty and no bootstrap credentials are configured, startup fails closed; after an Admin exists, remove both bootstrap variables before production restarts. Credentials are never used to reset or overwrite an existing account. Password updates through the Admin UI/API are optional: omitting a password preserves the existing ciphertext.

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

Alert evaluation does not require additional target privileges: the collector evaluates fixed rules against its own persisted central-store samples and never connects to a target for alerting. If the collector is stopped, evaluation stops; the API does not compensate.

The collector runs fixed `SELECT` statements over manager-controlled read-only transactions. Each query is isolated: a missing grant or unsupported view is recorded as a capability state without discarding successful sibling data. Review [Metrics and Collection](metrics.md) for interval defaults, units, derivations, bounds, and limitations. Do not run migrations as SYS; do not switch to SYS or grant privileges as a fallback when a monitored view is unavailable.

## Applying schema migrations

Back up the central schema before applying DDL. Confirm explicitly that the environment grants schema-owner DDL required for the `orapulse` application identity. Review the migration source and offline Oracle DDL first:

```powershell
Set-Location backend
uv run alembic upgrade head --sql
uv run alembic upgrade head
```

The first command compiles SQL only; it does not connect. The second applies pending migrations to the central `ORAPULSE_DATABASE_URL` only. The operator previously reported reviewing and applying the Phase 2 security/registry migration (`0001_security_registry`). This environment did not apply `0002_metric_collection`, `0003_history_retention`, `0004_alerts`, or `0005_top_sql_details`. On 2026-11-03 an operator-authorized local run connected to the central schema (readiness reported `central_database: ok`) and the read-only collector persisted runs and samples there; that shows the schema accepts the expected writes but does not prove the current Alembic revision, schema contents, or every privilege. Do not rerun migrations merely for verification, switch identities, or grant privileges if deployment checks fail. The migrations target Oracle 19c: boolean application values use `INTEGER` columns constrained to `0` or `1`, UUIDs use 32-character hexadecimal strings, and persisted timestamps use plain Oracle `TIMESTAMP` without time zone. The collection revision adds central lease, run, schedule, metric sample, bounded session/tablespace/top-SQL sample, capability, and latest identity tables. The history/retention revision adds target/metric/time, sample/run and retention-time indexes; it does not add application tables. If downsampling is requested but the matching history exceeds one page, the API rejects the request rather than returning misleading page-local extrema. Offline SQL is generated and tested by the repository; that is not proof of live schema state. Subsequent migration work should remain reviewable and reversible where data semantics allow.

## Encryption backup and rotation

Fernet ciphertext requires the same external key for future decryption. Keep a protected backup of the key coordinated with central database backups, restricted to authorized operators. Losing the key makes registered target passwords unusable. Rotating the key requires an explicit controlled decrypt/re-encrypt migration while both old and new keys are available; it cannot be done by replacing the environment variable alone. Do not export key material into database backups, logs, documentation, or browser bundles.

## Troubleshooting

Readiness returns `not_configured` if the central URL is absent and `unavailable` for a failed read-only central check; driver diagnostics and credential-bearing URLs are intentionally not returned. Target connection tests report bounded latency, available database/service/instance names, and coarse categories such as `authentication`, `service_unavailable`, `insufficient_privileges`, `network`, or `connection_failed`. Verify host/service configuration, network policy, wallet/TLS settings, and the target identity's least-privilege access in the operator's trusted environment. OraPulse does not disable TLS verification or probe alternate endpoints when a check is denied.

Do not paste environment-file contents, passwords, URL strings, encryption keys, raw Oracle errors, or SQL text into tickets/logs. Local `.env` files remain ignored by Git.
