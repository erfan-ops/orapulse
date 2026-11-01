# OraPulse Documentation

OraPulse is being built incrementally. These operator/developer notes must reflect implemented behavior, not planned-but-unavailable monitoring features.

## Current status

- Foundation API plus an initial security baseline are present: central schema settings, target credential encryption, Admin/Viewer sessions and CSRF checks, a protected target registry, per-target bounded read-only connection tests, and a first Alembic migration. Metric collectors, collection persistence/history, and production dashboard metrics are not implemented yet.
- The API exposes `GET /health/live` and `GET /health/ready`; readiness reports central schema status without exposing driver diagnostics. The collector command intentionally exits until its worker is implemented.
- The Phase 1 live health smoke passed with `ORAPULSE_DATABASE_URL` absent: liveness was HTTP 200 and readiness was HTTP 503 `not_configured`. No Oracle target or central schema was contacted, and no migration was applied. The earlier current-environment Oracle network probe was denied; connectivity, credentials, and privileges remain unverified.
- The initial schema has been compiled through SQLAlchemy's offline Oracle dialect: `op_users`, `op_targets`, `op_sessions`, and `op_alembic_version`, using plain `TIMESTAMP` columns. This confirms generated type rendering only, not application to a database.
- See [Oracle connections and privileges](oracle-privileges.md) for configuration, SYSDBA restrictions, key handling, and the gated migration command. Detailed decisions, phase gates, risks, checks, and future subsystem documentation are tracked in [the implementation plan](implementation-plan.md). Review [architecture decisions](architecture-decisions.md) before changing cross-cutting design.

## Set up locally

Use the repository [README](../README.md) for current Windows PowerShell setup, process startup commands, and checks. It will be expanded as features become available.

## Planned operator guidance

As the corresponding implementations land, add focused guides and link them here:

- [Configuration, secrets and Oracle privileges](oracle-privileges.md) (implemented for the current security/registry baseline; expand alongside future collectors).
- [Metrics, collection sources and capabilities](metrics.md) (not implemented yet).
- [API contract](api.md) (only health endpoints exist at this phase).
- [Data model, migrations and retention](data-model.md) (no application tables/migrations yet).
- [Security and deployment](security.md) (authentication primitives are in the API baseline; deployment hardening guidance remains future work).
- [Backups and key rotation](backups.md) (not implemented yet).
- [Troubleshooting](troubleshooting.md) (expand with verified behaviors as implementation proceeds).

No real credentials belong in this tree. Never claim a target/database is reachable without an actual authorized read-only connection check.
