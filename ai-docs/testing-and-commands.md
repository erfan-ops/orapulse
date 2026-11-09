# Testing and Commands

Run commands from the stated directory. On Windows PowerShell, `uv` and `npm` work as shown; POSIX
shells use the same command names.

## Backend

```powershell
Set-Location backend
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run ty check src tests
uv run pytest
uv lock --offline --check
```

- `uv run pytest` uses `testpaths = ["tests"]` and `--strict-config --strict-markers`.
- `tests/conftest.py` sets `ORAPULSE_TEST_ISOLATED=1` and clears Oracle/bootstrap env variables, so
  offline tests never load `backend/.env` or reach Oracle.
- The suite currently reports **113 passed, 2 skipped** in this environment. Skips are the Windows
  symlink-safety test and the opt-in live-Oracle test, each with a concrete reason.
- Opt-in read-only live Oracle test:

```powershell
$env:ORAPULSE_LIVE_ORACLE_DSN = "host:port/service"
$env:ORAPULSE_LIVE_ORACLE_USER = "monitoring_user"
$env:ORAPULSE_LIVE_ORACLE_PASSWORD = "local secret"
uv run pytest tests/test_oracle_live.py -q
```

## Migrations

```powershell
Set-Location backend
uv run alembic history
uv run alembic current          # read-only; requires the central connection
uv run alembic upgrade head --sql   # compile-only; no connection
uv run alembic check            # read-only drift check
uv run alembic upgrade head     # applies pending migrations; back up first
```

Never apply migrations without authorization, a reviewed backup/rollback plan, and the `orapulse`
identity. Use `--sql` for offline DDL review; it must contain plain `TIMESTAMP` and no time-zone
variant.

## Runtime

```powershell
Set-Location backend
uv run orapulse-api          # API only
uv run orapulse-collector    # separate collector process
```

Optional development seed:

```powershell
uv run orapulse-seed-targets --confirm-local-development
```

Health checks: `GET /health/live`, `GET /health/ready`. OpenAPI: `/docs` outside production.
Stop the collector with Ctrl+C, `SIGTERM`, or Windows `CTRL_BREAK`; it drains and releases the lease.

## Frontend

```powershell
Set-Location frontend
npm ci
npm run typecheck
npm run lint
npm run test
npm run build
npm audit --omit=dev
```

- `npm run test` is `vitest run`. Avoid appending extra flags through npm if the npm version rejects
  them; invoke `npx vitest run` directly if needed.
- Current result: **18 files / 81 tests passed**; lint has 0 errors and three known
  `react-refresh/only-export-components` warnings (`TimeRangeSelector.tsx`,
  `OverviewTargetsTable.tsx`, `ThemeProvider.tsx`). Do not add new lint warnings.
- Build: initial bundle 316.25 kB minified / 97.81 kB gzip plus a lazy dashboard chunk (ECharts)
  1,195.05 kB / 393.79 kB gzip. The lazy chunk triggers the Vite >500 kB warning; keep the split.
- ECharts is mocked in tests; page tests assert accessible roles/labels.

## Optional dependency audits

```powershell
Set-Location frontend
npm audit
npm audit --omit=dev
```

```powershell
Set-Location backend
uv run --with pip-audit pip-audit --progress-spinner off
```

`pip-audit` skips the local `orapulse` package because it is not on PyPI. Report the result honestly;
do not add a scanner dependency to the project solely for a one-off audit.

## Test map

| Area | Tests |
|---|---|
| Settings/config | `test_settings.py` |
| Health/startup | `test_health.py` |
| Auth/CSRF/roles/targets | `test_auth_targets_api.py` |
| Encryption/URL/SYSDBA/manager | `test_connection_security.py` |
| Hardening (throttle, limits, headers, rehash, pruning, engine args, env coverage) | `test_hardening.py` |
| Fixed queries/normalization/deltas | `test_oracle_metrics.py`, `test_oracle_collection.py` |
| Scheduler/lease/isolation/shutdown | `test_worker_collection.py` |
| History/paging/downsampling/retention | `test_metric_history.py` |
| Overview contract | `test_overview_api.py` |
| Diagnostics snapshots/capabilities | `test_diagnostics_api.py` |
| Alerts lifecycle/API | `test_alerts.py` |
| Migrations/DDL/timezone/index assertions | `test_migrations.py` |
| Local seed safeguards | `test_local_seed.py` |
| Opt-in live read-only Oracle | `test_oracle_live.py` |
| Frontend auth/nav/roles | `src/app/*.test.tsx`, `features/auth/*.test.tsx` |
| API contracts/history normalization | `src/api/*.test.ts` |
| Components/charts/overview/dashboard/alerts | `src/components/components.test.tsx`, `features/**/*.test.tsx`, `pages/OverviewPage.test.tsx` |

## Verification order for a change

1. Focused tests for the touched area.
2. Full backend: Ruff, format, `ty`, pytest, lock check.
3. Full frontend: typecheck, lint, Vitest, build.
4. Migration checks if schema changed: history/current/check and offline `--sql` inspection.
5. `git diff --check`.
6. Secret scan of changed files and the built bundle against local credential values (never print the
   values). Check logs and test artifacts too.
7. Record actual results (passed/failed/skipped with reasons) in the implementation plan or phase
   progress file. Do not claim live/visual checks that did not run.

## Git and commits

Do not commit unless the user asks. If you do commit, ensure `.env`, `.secrets/`, `AI-credentials.txt`,
logs, and build artifacts are ignored; never commit credentials or generated keys. Keep unrelated
working-tree changes intact.
