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

Do **not** commit either local environment file. Replace example placeholders with local values and percent-encode special characters in the SQLAlchemy URL password. Use the central `orapulse` schema identity for application storage, never SYS; do not use the development SYS target credentials as the application database login. The API's readiness check reports central database connectivity; it does not apply migrations. Review [Oracle connection/security guidance](docs/oracle-privileges.md) before configuring target secrets or applying the first migration. Oracle connectivity/privileges have not been verified in this environment.

In another terminal:

```powershell
Set-Location frontend
npm ci
npm run dev
```

The separate `orapulse-collector` command is intentionally an unimplemented skeleton and exits with an explanatory error; it must not be treated as collecting metrics yet. The first Oracle 19c-compatible Alembic migration is present. For a new environment, review the migration and [Oracle setup guidance](docs/oracle-privileges.md) before running it. The operator reports that this migration has already been applied to their central schema; do not rerun it solely to verify status. No live schema/connectivity verification was performed here.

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

Operator documentation: [docs/README.md](docs/README.md). See [docs/implementation-plan.md](docs/implementation-plan.md) for the phased implementation status and acceptance checks. Never infer target connectivity or production readiness from a successful local build.
