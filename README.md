# OraPulse

OraPulse is an Oracle database monitoring console under phased development. See the [implementation plan](docs/implementation-plan.md), [architecture decisions](docs/architecture-decisions.md), and [AI maintainer guide](ai-docs/README.md) for the implemented scope and remaining work.

## Local development (Windows PowerShell)

Use a current Python interpreter managed by uv (Python 3.12 is supported), Node/npm, and uv. Start in the repository root:

```powershell
Copy-Item backend/.env.example backend/.env
Copy-Item frontend/.env.example frontend/.env.local
# Edit backend/.env with an authorized application-schema connection string.
# Edit frontend/.env.local only if the API is not on its local default origin.
Set-Location backend
uv sync --locked
uv run orapulse-api
```

Do **not** commit either local environment file. Replace example placeholders with local values and percent-encode special characters in the SQLAlchemy URL password. Use the central `orapulse` schema identity for application storage, never SYS; do not use the development SYS target credentials as the application database login. The API's readiness check reports central database connectivity; it does not apply migrations. Review [Oracle connection/security guidance](docs/oracle-privileges.md) before configuring target secrets or applying any migration. Oracle connectivity/privileges have not been verified in this environment.

In another terminal:

```powershell
Set-Location frontend
npm ci
npm run dev
```

The `orapulse-collector` is a separate process; it requires the central `ORAPULSE_DATABASE_URL` and `ORAPULSE_TARGET_ENCRYPTION_KEY`. It discovers enabled targets and runs bounded, read-only collection groups under a database lease. It does not start with the API. Step 3 collection persists runs, schedules, latest capabilities and identity, scalar metric samples, and bounded session/tablespace/top-SQL summaries to the central schema. Step 4 adds authenticated bounded history reads at `GET /api/v1/databases/{database_id}/metrics` and an Admin/CSRF-protected, explicitly invoked retention pass at `DELETE /api/v1/databases/metrics/expired`; no frontend dashboards or automatic cleanup scheduler are implemented yet. See [metrics and collection](docs/metrics.md) for the API bounds, pagination/downsampling semantics, retention settings and operator responsibilities.

The Oracle 19c-compatible collection migration is `0002_metric_collection`; Step 4 adds history/retention indexes in `0003_history_retention`. For a new environment, review the full migration chain and [Oracle setup guidance](docs/oracle-privileges.md) before running it. The operator previously reported reviewing and applying the Phase 2 security/registry migration (`0001_security_registry`); this environment did not connect to Oracle, apply either later migration, or independently verify the live revision/schema. Do not rerun migrations solely to verify status.

## Checks

```powershell
Set-Location backend
uv run ruff check .
uv run ruff format --check .
uv run ty check src tests
uv run pytest
```

```powershell
Set-Location frontend
npm run lint
npm run typecheck
npm run test
npm run build
```

Operator documentation: [docs/README.md](docs/README.md). See [docs/metrics.md](docs/metrics.md) for collector behavior and limits, [docs/data-model.md](docs/data-model.md) for persistence, and [docs/implementation-plan.md](docs/implementation-plan.md) for phased implementation status and acceptance checks. Never infer target connectivity or production readiness from a successful local build.
