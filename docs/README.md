# OraPulse Documentation

OraPulse is being built incrementally. These operator/developer notes must reflect implemented behavior, not planned-but-unavailable monitoring features.

## Current status

- Phases 1–4 have offline implementation coverage: central schema settings, Fernet target credential encryption, Admin/Viewer sessions and CSRF checks, an Admin-protected registry, bounded read-only Oracle identity tests, and a separate standalone collector. Step 3 adds fixed-query collection, per-capability outcomes, central persistence for run/schedule/identity/metric/session/tablespace/top-SQL samples, counter baselines, leases, bounded concurrency, backoff and shutdown handling. Step 4 adds indexed, authenticated, bounded metric-history reads with stable pagination/null-preserving downsampling and an explicitly invoked bounded retention cleanup. Alerts and production dashboard metrics are not implemented yet.
- **Important privilege boundaries:** Collect read-only data only. Never change target configuration, create target objects, kill sessions, or execute target DDL/DML. Do not put actual passwords in source, tests, fixtures, docs, logs, API responses, screenshots, or commit history. Never return stored passwords; API responses contain only `has_credentials` and masked connection information. Do not install frontend packages; that action was blocked by environment policy. Do not request, repeat, inspect, or expose the bootstrap Admin password. Do not run migrations as SYS; if schema privileges are missing, report the requirement and do not grant or switch identities.
- The API exposes liveness/readiness, authentication/session, target-registry, and metric-history endpoints. Metric history requires an authenticated session; Admin and Viewer roles may read registered-target history. Readiness reports central schema status without exposing driver diagnostics. The standalone collector requires the central schema URL and target encryption key; FastAPI startup does not start it. See [metrics and collection](metrics.md) for current behavior and limitations.
- The operator previously reported reviewing and applying the Phase 2 security/registry migration (`0001_security_registry`). Step 4 adds history/retention indexes in `0003_history_retention`; neither the Step 3 collection migration (`0002_metric_collection`) nor the Step 4 history migration (`0003_history_retention`) was applied by this session or verified in the live schema. This environment has not queried Oracle or verified the current revision, connectivity, or privileges; no target database was contacted.
- Offline migration DDL assertions cover the Phase 2 security/registry tables, Step 3 collection tables, and Step 4 history/retention indexes, along with Oracle-compatible constrained integer booleans, 32-character UUID strings, indexes, and plain `TIMESTAMP` columns. These are source/dialect checks, not proof of live schema state.
- Authorized target endpoints may be registered through the Admin UI/API. For explicitly confirmed local development only, `uv run orapulse-seed-targets --confirm-local-development` imports entries from the ignored `backend/.secrets/targets.json` file into the central OraPulse registry. It does not write to monitored databases, and is not a production import path. See [Oracle connections and privileges](oracle-privileges.md) for format and safeguards.
- See [Oracle connections and privileges](oracle-privileges.md) for configuration, SYSDBA restrictions, key handling, collector source-view requirements, and migration commands. [Metrics and collection](metrics.md) describes current metric semantics, history queries and retention; [data model](data-model.md) describes Step 3 storage and Step 4 indexes. Detailed decisions, phase gates, risks, checks, and future subsystem documentation are tracked in [the implementation plan](implementation-plan.md). Review [architecture decisions](architecture-decisions.md) before changing cross-cutting design.

## Set up locally

Use the repository [README](../README.md) for current Windows PowerShell setup, separate API/collector process startup commands, and backend/frontend checks. Step 3 collection state and Step 4 history/retention APIs are implemented offline; dashboard integration remains unavailable.

## Current guides

- [Configuration, secrets and Oracle privileges](oracle-privileges.md) (security/registry setup and Step 3 collector view requirements; no grants are issued automatically).
- [Metrics, collection sources, history and capabilities](metrics.md) (bounded Step 3 collection and Step 4 history/retention implemented offline; live Oracle source/privilege compatibility remains unverified).
- [Data model and migrations](data-model.md) (security/registry, collection persistence, and Step 4 history/retention indexes; migrations remain unapplied by this session).
- [Architecture decisions](architecture-decisions.md).
- [Implementation plan and verified checks](implementation-plan.md).

## Future guides

Add focused documentation as these features are implemented: API contract (health, authentication/session, target registry and metrics/history routes), deployment hardening/security, central-store backup and retention operations, and additional troubleshooting. The current API route scope is described in the implementation plan, metrics/history/cleanup semantics in [metrics and collection](metrics.md), security and connection setup in [Oracle connections and privileges](oracle-privileges.md), and current runtime checks in [the root README](../README.md).

No real credentials belong in this tree. Never claim a target/database is reachable without an actual authorized read-only connection check.
