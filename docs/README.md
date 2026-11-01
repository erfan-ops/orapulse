# OraPulse Documentation

OraPulse is being built incrementally. These operator/developer notes must reflect implemented behavior, not planned-but-unavailable monitoring features.

## Current status

- Phase 2 offline implementation is in place: central schema settings, Fernet target credential encryption, Admin/Viewer sessions and CSRF checks, an Admin-protected registry, and bounded read-only Oracle identity tests. The React UI now supports sign-in/session hydration and Admin target management. Metrics collectors, collection persistence/history, alerts and production dashboard metrics are not implemented yet.
- The API exposes liveness/readiness, authentication/session and target-registry endpoints. Readiness reports central schema status without exposing driver diagnostics. The separate collector command intentionally exits until its worker is implemented.
- The operator reports reviewing and applying the Oracle 19c-compatible migration. This environment has not queried the schema, checked its current revision, or verified connectivity or privileges. No target database was contacted. The migration was not applied by this session.
- Offline migration DDL assertions check `op_users`, `op_targets`, `op_sessions`, and `op_alembic_version`, integer-backed 0/1 booleans, 32-character UUID strings and plain `TIMESTAMP` columns. These are source/dialect checks, not proof of live schema state.
- Authorized target endpoints may be registered through the Admin UI/API. For explicitly confirmed local development only, `uv run orapulse-seed-targets --confirm-local-development` imports entries from the ignored `backend/.secrets/targets.json` file into the central OraPulse registry. It does not write to monitored databases, and is not a production import path. See [Oracle connections and privileges](oracle-privileges.md) for format and safeguards.
- See [Oracle connections and privileges](oracle-privileges.md) for configuration, SYSDBA restrictions, key handling, and the migration command. Detailed decisions, phase gates, risks, checks, and future subsystem documentation are tracked in [the implementation plan](implementation-plan.md). Review [architecture decisions](architecture-decisions.md) before changing cross-cutting design.

## Set up locally

Use the repository [README](../README.md) for current Windows PowerShell setup, process startup commands, and checks. It will be expanded as features become available.

## Planned operator guidance

As the corresponding implementations land, add focused guides and link them here:

- [Configuration, secrets and Oracle privileges](oracle-privileges.md) (implemented for the current security/registry baseline; expand alongside future collectors).
- [Metrics, collection sources and capabilities](metrics.md) (not implemented yet).
- [API contract](api.md) (health, authentication/session and target registry endpoints are implemented; metrics/history endpoints remain future work).
- [Data model, migrations and retention](data-model.md) (initial security and target-registry tables/migration are implemented; metrics/history storage and retention remain future work).
- [Security and deployment](security.md) (session authentication, CSRF, role checks and target credential protection are implemented; deployment hardening remains future work).
- [Backups and key rotation](backups.md) (not implemented yet).
- [Troubleshooting](troubleshooting.md) (expand with verified behaviors as implementation proceeds).

No real credentials belong in this tree. Never claim a target/database is reachable without an actual authorized read-only connection check.
