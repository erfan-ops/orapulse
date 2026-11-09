# Troubleshooting

Use this page with [Setup](setup.md), [Configuration](configuration.md), and
[Deployment](deployment.md). Never paste passwords, encryption keys, connection URLs, session
cookies, CSRF tokens, raw Oracle errors, or SQL text into tickets or logs.

## API readiness

| Result | Meaning | First checks |
|---|---|---|
| `503 {"status":"not_ready","checks":{"central_database":"not_configured"}}` | No central URL configured. | Set `ORAPULSE_DATABASE_URL`; restart the API. |
| `503 ... "unavailable"` | Central connection/query failed. | Network/service name, central account state, listener, schema privileges. Raw errors are deliberately not returned; inspect redacted server logs. |
| `200 {"status":"ready"}` | API can query the central schema. | This does not prove targets or the collector are healthy. |

Readiness is a `SELECT 1 FROM dual` against the central schema. It does not apply migrations and does
not contact monitored targets.

## Sign-in, sessions, and CSRF

- **401 on every request:** no/expired session cookie, revoked session, or inactive user. Sign in
  again. If it repeats, check the cookie path (`/api/v1`), HTTPS, and browser cookie settings.
- **Cookie not sent:** session cookies are `SameSite=Strict` and may be `Secure`. Serve the frontend
  and API from the same site; use HTTPS when `ORAPULSE_SESSION_COOKIE_SECURE=true`.
- **403 `Request origin rejected`:** the request `Origin` does not exactly match an entry in
  `ORAPULSE_CORS_ORIGINS`. Include scheme, host, and port; no trailing path.
- **403 `CSRF token required`:** the frontend must send the session's CSRF token in `X-CSRF-Token`
  and carry the double-submit cookie. Reload `/api/v1/auth/me` to renew it if the cookie was lost.
- **429 `Too many failed sign-in attempts`:** wait for `Retry-After`, or restart the API process to
  clear the in-process throttle. Fix the credentials; do not disable throttling. Multiple API
  workers require reverse-proxy rate limiting.
- **413/411 request rejected:** the JSON body exceeds `ORAPULSE_MAX_REQUEST_BODY_BYTES`, or a client
  sent a chunked body. Send a smaller JSON body with `Content-Length`.
- **Startup fails with `TARGET_ENCRYPTION_KEY is required`:** targets exist in the registry but the
  key is absent. Restore the key from the protected backup; do not delete targets to bypass it.

## Target connection test categories

The Admin test and collector classify failures without returning Oracle text:

| Category | Typical cause |
|---|---|
| `authentication` | Wrong username/password; expired account; wrong authentication mode. |
| `insufficient_privileges` | Account can log in but lacks a required view grant. |
| `service_resolution` | Bad service name/SID or naming configuration. |
| `service_unavailable` / `listener_unavailable` | Database/service not registered or listener down. |
| `network` | DNS/firewall/port/TCP timeout. |
| `connection_lost` | Connection dropped mid-operation/query. |
| `connection_failed` | Other driver/connection failure. |
| `capacity` | Bounded manager slots unavailable; reduce concurrency or investigate stuck work. |
| `configuration_changed` | Target was edited/deleted while a collection was in flight. |

Verify host/port/service and the monitoring identity's grants. Do not disable certificate
verification, switch to SYS, or grant broad roles as a troubleshooting shortcut.

## Collection problems

- **`view_unavailable` / `insufficient_privileges`:** inspect the target's capability state in the
  overview/diagnostics and run the read-only checks in
  [target collection queries](../oracle/target-collection-queries.sql). Grant only the specific
  required `V_$`/`DBA_` objects.
- **`unsupported_version`:** a view/column or SQL form differs on that release. Do not fabricate a
  value; record the Oracle version and the failing capability.
- **One group missing, others healthy:** this is expected partial behavior. The target shows
  `degraded`, not `healthy`, because groups are aggregated without masking.
- **Collection stale after startup or a pause:** freshness is cadence-based. After a pause, a burst
  of `collection_stale` warnings can open and then resolve as the scheduler catches up; this is
  normal. Keep the collector continuously running to avoid churn.
- **Lease held elsewhere:** a standby collector logs that it is waiting. If no collector is running,
  the lease expires after `ORAPULSE_COLLECTOR_LEASE_SECONDS`. Do not edit lease rows manually.
- **Collector stopped:** alert state is frozen because evaluation runs only in the collector. Start
  it again; the API will not evaluate alerts.
- **High central load / pool waits:** lower `ORAPULSE_COLLECTOR_CONCURRENCY` or increase central
  connection capacity; the central pool follows collector concurrency. Retention cleanup is manual.

## History, diagnostics, and charts

- **422 on history:** keys must come from the fixed catalog; `from`/`to` must be offset-aware
  ISO-8601, the window ≤ 30 days, at most 24 keys, and cursor fields must be supplied together.
- **422 about interval downsampling:** the raw result exceeds one page (2,000 rows). Narrow the
  range, raise `limit` within bounds, or use `interval=0` with cursor pagination.
- **Empty history:** check the target/time window, retention cutoff, and whether the collector
  produced samples. Missing data is shown as empty/stale, not zero.
- **404 `snapshot changed or expired`:** a diagnostics continuation referenced a collection run whose
  rows were deleted by retention. Refetch the first page.
- **403 on diagnostics/overview:** fleet overview and persisted session/tablespace/top-SQL snapshots
  are Admin-only. Metric history is available to Admin and Viewer roles for a known target ID.
- **Capability notice instead of rows:** the source query was denied/missing. This is not an empty
  successful result; use the category to fix grants or version/config.
- **Stale chart despite data:** freshness is derived from the group cadence and the selected
  series. A selected target with no sample in the window is stale; a fresh series cannot hide a
  missing one.
- **Comparison limited:** the UI supports one selected database plus up to two comparisons, and
  comparisons must be enabled palette-eligible targets.
- **History cap error:** the dashboard limits merges to five pages / 10,000 samples and reports an
  error rather than partial history. Use a shorter window.

## Migrations

- **`ORA-01031`/insufficient privileges:** the `orapulse` identity lacks schema-owner DDL. Report the
  exact requirement; do not run as SYS and do not grant automatically.
- **`alembic current` differs from expected:** review `alembic history`, back up, and apply reviewed
  `upgrade head`. Do not edit the version table.
- **`alembic check` reports drift:** inspect the generated operations and reconcile the model or a
  new migration. Do not hand-edit deployed tables.
- **Timestamp type unexpectedly has a time zone:** stop and inspect the generated/actual DDL. All
  application timestamps must be plain `TIMESTAMP`; see
  [Data model](../architecture/data-model.md).

## Frontend and API origin

- **Browser cannot reach the API:** confirm `VITE_API_BASE_URL`, API bind host/port, CORS origin
  list, and TLS certificate trust. Rebuild the frontend after changing `VITE_*` values.
- **Login succeeds but subsequent requests are unauthenticated:** cookies are not being sent
  (same-site/HTTPS/domain/path issue), or a proxy strips `Set-Cookie`/`Cookie`.
- **Large initial bundle:** the dashboard ECharts chunk is lazy-loaded; the build warning for that
  chunk is expected. Do not import dashboard-only modules into the overview route.
- **No console logging of secrets:** the frontend intentionally keeps auth/CSRF tokens in memory and
  only persists the theme preference. Report any leak you find rather than adding workarounds.

## Where to look

- Structured JSON logs at the configured level; request IDs correlate API errors.
- `GET /health/ready` for central-store status.
- Admin fleet overview for persisted per-group status/failure categories.
- `uv run alembic current`/`check` for schema state.
- [`../../STEP_08_PROGRESS.md`](../../STEP_08_PROGRESS.md) and the
  [implementation plan](../implementation-plan.md) for the latest verified results and known skips.
