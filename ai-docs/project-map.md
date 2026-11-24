# Project Map

## Repository layout

```text
.
├── backend/
│   ├── pyproject.toml, uv.lock, alembic.ini
│   ├── alembic/
│   │   ├── env.py
│   │   └── versions/0001_security_registry.py … 0005_top_sql_details.py
│   ├── src/orapulse/
│   │   ├── main.py, cli.py
│   │   ├── api/            health, auth, targets, metrics, overview, alerts, diagnostics, dependencies
│   │   ├── core/           config, time, logging, passwords, secrets, freshness, rate_limit
│   │   ├── db/             base, session, OracleBoolean type
│   │   ├── models/         user, session, target, collection, alerts
│   │   ├── schemas/        auth, targets, metrics, overview, diagnostics, alerts
│   │   ├── repositories/   metrics, overview, diagnostics, alerts
│   │   ├── services/       targets, metrics, overview, diagnostics, alerts
│   │   ├── oracle/         metrics, collector, connections, deltas, errors, capabilities
│   │   └── worker/         scheduler, service, repository, alerts
│   └── tests/              unit/offline API tests; opt-in live Oracle test
├── frontend/
│   ├── package.json, package-lock.json, vite.config.ts, tsconfig*.json
│   └── src/
│       ├── app/            App shell/routes/navigation
│       ├── api/            typed client + DTO contracts
│       ├── components/     reusable accessible components/charts
│       ├── features/       auth, theme, databases, overview, metrics, alerts, targets
│       ├── pages/          overview, sign-in
│       ├── styles/         global.css tokens
│       └── test/           RTL render helpers/setup
├── deploy/                 server env template and deployment guide (README.md)
├── deploy.ps1              Windows PowerShell upload/build/restart for the Linux server
├── scripts/server/         Linux setup/migrate/run/static-server/systemd helpers
├── docs/                   operator/developer documentation (see docs/README.md)
├── ai-docs/                this maintainer context
├── STEP_06/07/08_PROGRESS  phase verification records (root)
├── README.md, .env.example
└── orapulse-agent-prompt/  Git-ignored phase prompt package (do not copy secrets)
```

## Entrypoints

| Entry | Implementation | Notes |
|---|---|---|
| `orapulse-api` | `cli.py:run_api` → `uvicorn orapulse.main:app` | API only; never starts a collector. |
| `orapulse-collector` | `cli.py:run_collector` | Lease-held collector; requires central URL + key. |
| `orapulse-seed-targets` | `local_seed.py:main` | Development-only explicit registry seed from `backend/.secrets/targets.json`. |
| Frontend dev | `npm run dev` (Vite, 127.0.0.1:5173) | Calls `VITE_API_BASE_URL`. |
| Frontend build | `npm run build` → `dist/` | Lazy dashboard/alerts/target chunks. |

## Backend module map

- **App boundary:** `main.py` — app factory, CORS, request ID, body-size/security middleware,
  validation/error handlers, lifespan (central engine, bootstrap admin, key fail-closed check, target
  manager disposal).
- **Settings/security primitives:** `core/config.py` (all `ORAPULSE_*` fields and production
  validation), `core/passwords.py` (Argon2id), `core/secrets.py` (Fernet), `core/rate_limit.py`
  (login throttle), `core/time.py` (UTC-naive helpers), `core/logging.py` (structured JSON),
  `core/freshness.py` (shared cadence threshold).
- **Auth:** `api/auth.py` (login/me/logout, `require_admin`, `require_csrf`,
  `require_admin_csrf`), `models/user.py`, `models/session.py`.
- **Targets:** `api/targets.py`, `schemas/targets.py`, `services/targets.py`,
  `models/target.py`, `oracle/connections.py`.
- **Collection:** `oracle/metrics.py` (fixed SQL/catalog), `oracle/collector.py` (execution/normalize),
  `oracle/deltas.py`, `oracle/errors.py`, `oracle/capabilities.py`, `worker/scheduler.py`,
  `worker/service.py`, `worker/repository.py`, `models/collection.py`.
- **History/retention:** `api/metrics.py`, `schemas/metrics.py`, `services/metrics.py`,
  `repositories/metrics.py`, migration `0003_history_retention`.
- **Overview:** `api/overview.py`, `services/overview.py`, `repositories/overview.py`,
  `schemas/overview.py`.
- **Diagnostics:** `api/diagnostics.py`, `services/diagnostics.py`, `repositories/diagnostics.py`,
  `schemas/diagnostics.py`.
- **Alerts:** `worker/alerts.py` (thin entry), `services/alerts.py` (rules/lifecycle),
  `repositories/alerts.py`, `api/alerts.py`, `schemas/alerts.py`, `models/alerts.py`,
  migrations `0004_alerts` / `0005_top_sql_details`.

## Frontend map

- Shell/routes/scope/lazy splitting: `src/app/App.tsx`, `src/main.tsx`, `src/app/*.test.tsx`.
- Auth: `features/auth/AuthProvider.tsx`, `useAuthenticationExpiry.ts`, `redirect.ts`,
  `RequireAuth.tsx`, `RequireRole.tsx`, `useAuth.ts`.
- Typed HTTP and DTOs: `src/api/client.ts`, `errors.ts`, `overview.ts`,
  `metricHistory.test.ts`, `client.test.ts`.
- Overview: `features/overview/useOverview.ts`, `useHealth.ts`, `usePageVisibility.ts`,
  `OverviewTargetsTable.tsx`, `pages/OverviewPage.tsx`, `features/alerts/AlertSummaryCard.tsx`.
- Dashboard/history: `features/metrics/DatabaseDashboardPage.tsx`, `useMetricHistory.ts`,
  `metricHistory.ts`, `MetricHistoryChart.tsx`, `RankedMetricChart.tsx`, `chartOptions.ts`,
  `OperationalInsights.tsx`, `features/databases/DatabaseScope.tsx`.
- Alerts: `features/alerts/AlertsPage.tsx`, `AlertSummaryCard.tsx`.
- Admin targets: `features/targets/TargetsPage.tsx`.
- Shared components: `src/components/` (Panel, ChartPanel, MetricCard, DataFreshness,
  DatabaseStatus, SeverityBadge, SortableTable, StatusState, TimeRangeSelector, ConfirmDialog).
- Tokens/theme: `src/styles/global.css`, `features/theme/ThemeProvider.tsx`.

## Test and migration maps

- Backend tests live in `backend/tests/` only. `testpaths = ["tests"]`; application code must not
  carry tests in `src/`.
- SQLite/fake-adapter tests must never reach Oracle. The only live Oracle test is opt-in
  `tests/test_oracle_live.py` (skips without `ORAPULSE_LIVE_ORACLE_DSN/USER/PASSWORD`).
- Migration revisions: `0001_security_registry` (users/auth/targets), `0002_metric_collection`
  (lease/runs/schedules/samples/capabilities/identity), `0003_history_retention` (indexes),
  `0004_alerts` (alert state/events/rules), `0005_top_sql_details` (plan hash/optional text).
- Verified live revision on 2026-11-09: `0005_top_sql_details (head)`; no drift. Do not infer live
  state from offline tests for another deployment.

## Documentation map

- Operator/developer: [`../docs/README.md`](../docs/README.md).
- Architecture: [`../docs/architecture/`](../docs/architecture/overview.md).
- Oracle: [`../docs/oracle/`](../docs/oracle/monitoring-metrics.md).
- Operations: [`../docs/operations/`](../docs/operations/setup.md).
- API: [`../docs/api/README.md`](../docs/api/README.md).
- Security: [`../docs/security.md`](../docs/security.md).
- Phase history: `../STEP_06_PROGRESS.md`, `../STEP_07_PROGRESS.md`, `../STEP_08_PROGRESS.md`.
