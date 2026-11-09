# Configuration

All settings are loaded by `orapulse.core.config.Settings` with the `ORAPULSE_` prefix. Values come
from process environment, then `backend/.env` (disabled in isolated tests). Run backend commands from
`backend/` so the `.env` file is found, or use `uv run --directory backend ...`. The complete
placeholder template is [`.env.example`](../../.env.example) and
[`backend/.env.example`](../../backend/.env.example); a test verifies every settings field is
documented.

## Application and security settings

| Variable | Default | Bounds / notes |
|---|---|---|
| `ORAPULSE_ENVIRONMENT` | `development` | `development`, `test`, `production`. Production requires central URL, encryption key, and secure cookies. |
| `ORAPULSE_DATABASE_URL` | — | Oracle SQLAlchemy URL for the central `orapulse` schema. Must include user, password, host, and service/SID; SYS is rejected. |
| `ORAPULSE_TARGET_ENCRYPTION_KEY` | — | Fernet key. Required when stored target credentials exist; validated at startup. |
| `ORAPULSE_BOOTSTRAP_ADMIN_USERNAME` / `..._PASSWORD` | — | Paired; only used while the user table is empty. Password 12–1024 characters. Remove after setup. |
| `ORAPULSE_SESSION_COOKIE_SECURE` | `false` | Must be `true` in production/HTTPS. |
| `ORAPULSE_SESSION_TTL_SECONDS` | `28800` | 300–604800 seconds. |
| `ORAPULSE_ALLOW_DEVELOPMENT_SYSDBA` | `false` | Development-only; rejected in production. |
| `ORAPULSE_LOG_LEVEL` | `INFO` | `DEBUG`…`CRITICAL`. |
| `ORAPULSE_CORS_ORIGINS` | local Vite origins | JSON array of absolute HTTP(S) origins with no path/query/fragment. Mutations require an exact Origin match. |
| `ORAPULSE_API_HOST` / `ORAPULSE_API_PORT` | `127.0.0.1` / `8000` | Uvicorn bind values. |
| `ORAPULSE_MAX_REQUEST_BODY_BYTES` | `65536` | 1,024–1,048,576. Oversized/chunked bodies rejected before parsing. |
| `ORAPULSE_DATABASE_CONNECT_TIMEOUT_SECONDS` | `15` | >0–60; central TCP connect bound. |
| `ORAPULSE_DATABASE_CALL_TIMEOUT_MS` | `30000` | 1,000–300,000; central query bound. |
| `ORAPULSE_LOGIN_MAX_FAILURES` / `..._WINDOW_SECONDS` | `10` / `900` | Process-local throttle per `(client, username)`. Use a reverse proxy for fleet-wide limits. |

## Collector settings

| Variable | Default | Bound / meaning |
|---|---:|---|
| `ORAPULSE_COLLECTOR_IDENTITY_INTERVAL_SECONDS` | 30 | 5–3,600 |
| `ORAPULSE_COLLECTOR_SESSIONS_INTERVAL_SECONDS` | 15 | 5–3,600 |
| `ORAPULSE_COLLECTOR_WORKLOAD_INTERVAL_SECONDS` | 20 | 5–3,600 |
| `ORAPULSE_COLLECTOR_WAITS_INTERVAL_SECONDS` | 45 | 5–3,600 |
| `ORAPULSE_COLLECTOR_MEMORY_INTERVAL_SECONDS` | 60 | 5–3,600 |
| `ORAPULSE_COLLECTOR_STORAGE_INTERVAL_SECONDS` | 300 | 10–86,400 |
| `ORAPULSE_COLLECTOR_TOP_SQL_INTERVAL_SECONDS` | 60 | 10–3,600 |
| `ORAPULSE_COLLECTOR_JITTER_SECONDS` | 3 | 0–60; random start jitter. |
| `ORAPULSE_COLLECTOR_FAILURE_BACKOFF_BASE_SECONDS` | 15 | 1–900 |
| `ORAPULSE_COLLECTOR_FAILURE_BACKOFF_MAX_SECONDS` | 900 | 1–3,600; capped exponential backoff. |
| `ORAPULSE_COLLECTOR_CONCURRENCY` | 12 | 1–16; worker pool and central pool sizing input. |
| `ORAPULSE_COLLECTOR_LEASE_SECONDS` | 60 | 15–3,600; renewed at one third of the lease. |
| `ORAPULSE_COLLECTOR_POLL_INTERVAL_SECONDS` | 1 | 1–30 |
| `ORAPULSE_COLLECTOR_MAX_ROWS` | 100 | 1–200; ordinary bounded lists. |
| `ORAPULSE_COLLECTOR_SQL_MAX_ROWS` | 50 | 1–100; top-SQL rows. |
| `ORAPULSE_COLLECTOR_SQL_TEXT_ENABLED` | `false` | Explicit opt-in; still bounded and never includes bind values. |
| `ORAPULSE_COLLECTOR_SQL_TEXT_MAX_CHARS` | 1000 | 50–1000; storage truncation. |

At most one collection group is active per target in a collector process. Groups on different
targets run concurrently within the pool. A failed group backs off independently; a target that is
down does not prevent other targets from collecting.

## Alert settings

| Variable | Default | Notes |
|---|---:|---|
| `ORAPULSE_COLLECTOR_ALERT_INTERVAL_SECONDS` | 30 | 5–3,600; evaluation runs only in the lease-holding collector. |
| `ORAPULSE_ALERT_COOLDOWN_SECONDS` | 300 | 0–86,400; suppress immediate reopen after resolution. |
| `ORAPULSE_ALERT_HYSTERESIS_PERCENT` | 5 | 0–20; threshold chatter suppression (5% of a second-based threshold). |
| `ORAPULSE_ALERT_TABLESPACE_WARNING_PERCENT` / `..._CRITICAL_PERCENT` | 80 / 90 | Warning must be below critical. |
| `ORAPULSE_ALERT_CPU_WARNING_PERCENT` / `..._CRITICAL_PERCENT` | 75 / 90 | Same rule. |
| `ORAPULSE_ALERT_SESSION_WARNING_PERCENT` / `..._CRITICAL_PERCENT` | 80 / 90 | Same rule. |
| `ORAPULSE_ALERT_BLOCKING_SECONDS` | 300 | 0–86,400; blocked-session duration threshold. |

Rule definitions are fixed in code; per-target overrides store only enablement and thresholds. See
[Monitoring metrics](../oracle/monitoring-metrics.md#alerts-and-rule-evaluation) for fingerprints,
lifecycle, and the paused-collector behavior.

## Retention settings

| Variable | Default | Notes |
|---|---:|---|
| `ORAPULSE_METRICS_RETENTION_DAYS` | 90 | 7–3,650 |
| `ORAPULSE_METRICS_RETENTION_BATCH_SIZE` | 1000 | 1–5,000 rows per sample table per call. |
| `ORAPULSE_ALERTS_RETENTION_DAYS` | 180 | 7–3,650 |

No cleanup is scheduled automatically. Admin/CSRF-protected endpoints perform one bounded batch per
call:

- `DELETE /api/v1/databases/metrics/expired` — metric/session/tablespace/top-SQL samples, then old
  empty collection runs.
- `DELETE /api/v1/alerts/expired` — alert events, then resolved alerts.

Repeat as needed to drain a backlog and review counts. See
[Monitoring metrics](../oracle/monitoring-metrics.md#history-api-and-retention).

## Target registration

Admins register targets through the UI or `POST /api/v1/databases`:

```json
{
  "display_name": "Example target",
  "host": "db.example.invalid",
  "port": 1521,
  "service_name": "example_service",
  "username": "monitor_user",
  "password": "<local secret>",
  "authentication_mode": "password",
  "enabled": true
}
```

- Passwords are encrypted with the external Fernet key before storage. Responses return only
  `has_credentials`; ciphertext and plaintext are never returned.
- `SYS` requires `authentication_mode: "sysdba"`, and SYSDBA is accepted only in `development` with
  `ORAPULSE_ALLOW_DEVELOPMENT_SYSDBA=true`. It is not a production recommendation.
- `PATCH` supplies all metadata fields; omitting `password` preserves the existing ciphertext.
- Deleting a target cascades to its collection history, diagnostics, capabilities, and alerts. This
  is a destructive removal of stored samples, not just an unregister.
- The Admin connection test runs only a fixed read-only identity query and returns a safe category.

### Development seed (optional)

`uv run orapulse-seed-targets --confirm-local-development` reads the fixed ignored path
`backend/.secrets/targets.json` in `development` only, refuses symlinks and files over 256 KiB,
requires an active Admin and encryption key, and never overwrites an existing display name. Normal
Admin registration remains the supported path. See [Privileges](../oracle/privileges.md#explicit-local-development-target-seed-optional).

## Encryption key operations

- Keep the Fernet key outside the database and back it up with the central schema.
- Losing the key makes stored target passwords unrecoverable.
- Rotating it requires a controlled decrypt/re-encrypt operation while both keys are available;
  replacing the environment variable alone will make existing ciphertext undecryptable.
- The API and collector fail or refuse target operations when the key is absent; there is no
  plaintext fallback.

## Related pages

- [Setup](setup.md)
- [Privileges and grants](../oracle/privileges.md)
- [Monitoring metrics](../oracle/monitoring-metrics.md)
- [Deployment](deployment.md)
- [Security](../security.md)
