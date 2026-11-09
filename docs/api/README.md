# API Overview

Base path: `/api/v1` (health endpoints are outside it). Responses are JSON. OpenAPI/Swagger is
available at `/docs` and `/openapi.json` outside `production`. This page summarizes implemented
contracts; the running OpenAPI schema is authoritative for exact field definitions.

## Authentication and authorization

- `POST /api/v1/auth/login` with `{"username": "...", "password": "..."}`.
- On success the API sets an opaque `orapulse_session` cookie (`HttpOnly`, `SameSite=Strict`,
  `Secure` when configured, path `/api/v1`) and a non-HttpOnly `orapulse_csrf` cookie. The response
  body contains `username`, `role`, and `csrf_token`; the token is kept in browser memory.
- `GET /api/v1/auth/me` returns the current principal and renews the CSRF cookie if needed.
- `POST /api/v1/auth/logout` revokes the server session and expires both cookies; it requires CSRF.
- State-changing requests require the `X-CSRF-Token` header equal to both the CSRF cookie and the
  session's stored token, plus an `Origin` exactly matching the configured CORS allowlist.
- Roles: **Admin** can manage targets, test connections, acknowledge alerts, edit alert rules, run
  retention cleanup, read the fleet overview, and read persisted diagnostics. **Viewer** and Admin
  can read metric history and alerts. Unauthenticated requests receive `401`.

Cookies are `SameSite=Strict`: frontend and API must be same-site (production should be same-origin
behind one HTTPS site). Failed sign-ins return `401`, then `429` with `Retry-After` after the
per-client/username throttle limit.

## Endpoint groups

### Health

| Method | Path | Access | Notes |
|---|---|---|---|
| GET | `/health/live` | Public | Process liveness; no external I/O. |
| GET | `/health/ready` | Public | Central schema `SELECT 1 FROM dual`; 503 when not configured/unavailable. |

```json
{"status": "ready", "checks": {"central_database": "ok"}}
```

### Authentication

| Method | Path | Access |
|---|---|---|
| POST | `/api/v1/auth/login` | Public |
| GET | `/api/v1/auth/me` | Authenticated |
| POST | `/api/v1/auth/logout` | Authenticated + CSRF |

```json
{
  "authenticated": true,
  "username": "operator",
  "role": "admin",
  "csrf_token": "<redacted>"
}
```

### Target registry (Admin)

| Method | Path | Notes |
|---|---|---|
| GET | `/api/v1/databases` | Safe metadata only; no passwords. |
| POST | `/api/v1/databases` | Create; password is one-way encrypted. |
| PATCH | `/api/v1/databases/{id}` | Update metadata; omitted password preserves ciphertext. |
| DELETE | `/api/v1/databases/{id}` | Cascades to stored samples/alerts for that target. |
| POST | `/api/v1/databases/{id}/test` | Fixed read-only identity test; returns a safe category. |

```json
{
  "id": "0123456789abcdef0123456789abcdef",
  "display_name": "Example target",
  "host": "db.example.invalid",
  "port": 1521,
  "service_name": "example_service",
  "username": "monitor_user",
  "authentication_mode": "password",
  "enabled": true,
  "has_credentials": true
}
```

### Metric history

`GET /api/v1/databases/{database_id}/metrics` — Admin or Viewer.

| Query | Rule |
|---|---|
| `keys` (repeatable) | 1–24 distinct keys from the fixed catalog. |
| `from`, `to` | Offset-aware ISO-8601; inclusive; window ≤ 30 days. |
| `interval` | 0–86,400 seconds; positive interval requires the full result to fit one page. |
| `limit` | 1–2,000; default 2,000. |
| `before` + `before_id` | Cursor pair; supply both unchanged from the previous page. Not combinable with positive `interval`. |

Each returned series contains `key`, `dimension`, `unit`, `kind` (`gauge`/`counter`),
`expected_interval_seconds`, and chronologically ordered `points`. A point preserves null
`value`/`raw_value` for baseline/reset/unavailable samples; clients must not plot them as zero.

```json
{
  "database_id": "0123456789abcdef0123456789abcdef",
  "start": "2026-11-09T00:00:00.000000Z",
  "end": "2026-11-09T06:00:00.000000Z",
  "interval_seconds": 0,
  "max_points_per_series": 2000,
  "next_before": null,
  "next_before_id": null,
  "has_more": false,
  "series": [
    {
      "key": "sessions.active",
      "dimension": null,
      "unit": "sessions",
      "kind": "gauge",
      "expected_interval_seconds": 15,
      "points": [
        {"sampled_at": "2026-11-09T05:59:45.000000Z", "value": "12", "raw_value": null,
         "unit": "sessions", "raw_unit": "sessions", "kind": "gauge",
         "quality": "observed", "dimension": null}
      ]
    }
  ]
}
```

### Fleet overview (Admin)

`GET /api/v1/overview` returns persisted fleet state, never live target contact. It reports
`registered_targets`, `enabled_targets`, `included_targets`, `has_more_targets`, per-status counts
summing to the included cohort, per-target `collection_groups` with cadence-based freshness,
identity, latest metrics, and bounded recent failures. See
[Monitoring metrics](../oracle/monitoring-metrics.md#fleet-overview-api).

### Persisted diagnostics (Admin)

| Method | Path | Notes |
|---|---|---|
| GET | `/api/v1/databases/{id}/sessions` | Run-pinned bounded session page + blocker pairs + capability state. |
| GET | `/api/v1/databases/{id}/tablespaces` | Run-pinned bounded tablespace page. |
| GET | `/api/v1/databases/{id}/tablespaces/history` | One tablespace, ≤ 30 days, ≤ 2,000 points, `after`/`after_id` cursor. |
| GET | `/api/v1/databases/{id}/top-sql` | Allowlisted `sort_by`; continuation requires the opaque `sort_token`. |

Snapshot continuation requires `sampled_at`, `run_id`, and `snapshot_count` from the first page plus
`offset` (≤ 10,000). These endpoints read only persisted rows and return `404` when the target or
pinned run no longer exists. Top-SQL text is null unless the collector opt-in captured it.

### Alerts

| Method | Path | Access |
|---|---|---|
| GET | `/api/v1/alerts` | Authenticated; filters `status`, `severity`, `target_id`, `rule_key`; `limit` ≤ 200, `offset` ≤ 100,000. |
| GET | `/api/v1/alerts/summary` | Authenticated |
| GET | `/api/v1/alerts/{alert_id}` | Authenticated (bounded event history) |
| GET | `/api/v1/alert-rules` | Authenticated (fixed catalog) |
| GET | `/api/v1/databases/{target_id}/alert-rules` | Authenticated (effective thresholds) |
| POST | `/api/v1/alerts/{alert_id}/acknowledge` | Admin + CSRF |
| PATCH | `/api/v1/databases/{target_id}/alert-rules/{rule_key}` | Admin + CSRF |
| DELETE | `/api/v1/databases/{target_id}/alert-rules/{rule_key}` | Admin + CSRF (reset override) |
| DELETE | `/api/v1/alerts/expired` | Admin + CSRF (one retention batch) |

Alert rows are deduplicated by `(target, rule_key, dimension)`. Acknowledgement records an audit
actor and does not suppress the condition. No endpoint performs remediation.

### Retention cleanup (Admin + CSRF)

| Method | Path | Removes |
|---|---|---|
| DELETE | `/api/v1/databases/metrics/expired` | One batch from metric/session/tablespace/top-SQL samples, then old empty collection runs. |
| DELETE | `/api/v1/alerts/expired` | One batch of old alert events, then resolved alerts. |

```json
{
  "retention_days": 90,
  "deleted_metric_samples": 1000,
  "deleted_session_samples": 1000,
  "deleted_tablespace_samples": 1000,
  "deleted_top_sql_samples": 1000,
  "deleted_collection_runs": 1000
}
```

## Error format

- HTTP errors use `{"detail": "message"}`. Validation errors use
  `{"detail": [{"loc": [...], "msg": "...", "type": "..."}], "request_id": "..."}`. Fields whose
  names look secret-bearing use `"Invalid value"` rather than echoing input.
- Unhandled errors return `500 {"detail": "Internal server error", "request_id": "..."}`.
  Driver diagnostics and stack traces are not returned.
- `X-Request-ID` is present on responses; a valid UUID supplied by the client is reused.
- Common statuses: `401` unauthenticated, `403` role/CSRF/Origin rejected, `404` target/alert/entity
  not found, `409` name/lifecycle conflict, `411` chunked body rejected, `413` body too large, `422`
  validation/bounds, `429` login throttle, `503` central store unavailable.

## Limits summary

| Area | Bound |
|---|---|
| History window / keys / page | 30 days / 24 / 2,000 |
| Tablespace history | 30 days / 2,000 points |
| Diagnostic snapshot rows | 200 per page; offset ≤ 10,000 |
| Alert list | 200 per page; offset ≤ 100,000; event history ≤ 200 |
| Fleet overview | 64 enabled targets |
| Request body | 64 KiB default |
| Target/collector row limits | 200 ordinary / 100 top SQL, hard maxima |
| Login throttle | 10 failures / 15 minutes per client+username by default |

## Security notes

- No arbitrary SQL execution, target DDL/DML, grant, or kill-session endpoint exists.
- Target passwords and ciphertext are never returned; only `has_credentials` is exposed.
- SQL text is absent by default and bounded/escaped when explicitly enabled; bind values are never
  collected or returned.
- See [Security](../security.md) for threat boundaries and deployment requirements.
