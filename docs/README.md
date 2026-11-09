# OraPulse Documentation

OraPulse is a centralized monitoring console for multiple Oracle databases. It registers targets,
collects read-only performance data on a bounded schedule into a central Oracle application schema,
and serves current and historical health, performance, storage, session, SQL, and alert views through
a React dashboard and typed HTTP API.

This page is the orientation layer. Start here, then follow the links for the subsystem you need.
The documentation is delivered through Step 09 (the final documentation/handoff pass); application
behavior and verification are those recorded through Step 08. Unimplemented or unverified items are
marked as such. Never infer production readiness from a successful build.

## Reading paths

- **Operator / evaluator:** [Operations setup](operations/setup.md) → [Configuration](operations/configuration.md) → [Deployment](operations/deployment.md) → [Troubleshooting](operations/troubleshooting.md) → [Security](security.md).
- **Oracle administrator:** [Monitoring metrics](oracle/monitoring-metrics.md) → [Privileges and grants](oracle/privileges.md) → [Version compatibility](oracle/version-compatibility.md).
- **API consumer:** [API overview](api/README.md) → [Architecture overview](architecture/overview.md).
- **Maintainer:** [Architecture overview](architecture/overview.md) → [Backend](architecture/backend.md) → [Frontend](architecture/frontend.md) → [Data model](architecture/data-model.md) → [Architecture decisions](architecture-decisions.md) → [Implementation plan](implementation-plan.md).
- **AI coding agent:** start with [`../ai-docs/README.md`](../ai-docs/README.md).

## Architecture

- [System overview](architecture/overview.md) — context, process boundaries, collection and read data flow, deployment topology, and Mermaid diagrams.
- [Backend architecture](architecture/backend.md) — FastAPI routers, services, repositories, persistence, collector, connection manager, and startup lifecycle.
- [Frontend architecture](architecture/frontend.md) — routes, auth/session state, TanStack Query, typed client, ECharts, components, and design tokens.
- [Data model](architecture/data-model.md) — tables, relationships, retention, indexes, counter/time semantics, and migration verification.
- [Architecture decisions](architecture-decisions.md) — ADRs and open compatibility questions.

## Oracle

- [Monitoring metrics](oracle/monitoring-metrics.md) — implemented metric catalog, source views, units, cadences, derivations, history/retention API, fleet overview, alerts, diagnostics, and the metric glossary.
- [Privileges and grants](oracle/privileges.md) — central/target connection roles, least-privilege monitoring grants, SYSDBA development-only policy, migration identity, and encryption-key handling.
- [Version compatibility](oracle/version-compatibility.md) — verified Oracle/driver versions, capability detection, unsupported features, RAC scope, and licensing exclusions.
- Deep references (large appendices; use for SQL-level review):
  - [Oracle metrics query reference](oracle/metrics-reference.md) — every target SQL statement, semantics, units, derivations, and limitations.
  - [Oracle metrics query reference (Persian)](oracle/metrics-reference-fa.md) — the same reference in Persian.
  - [Target collection queries](oracle/target-collection-queries.sql) — grouped SQL and read-only grant checks.
  - [Oracle dictionary and performance views](oracle-dictionary-and-performance-views.md) — local reference notes; not a claim of verified version behavior.

## Operations

- [Setup](operations/setup.md) — prerequisites, environment templates, dependency installation, migrations, and starting the API, collector, and frontend.
- [Configuration](operations/configuration.md) — full settings catalog, target registration, encryption key, intervals, thresholds, and retention.
- [Deployment](operations/deployment.md) — process topology, TLS/reverse proxy, health checks, graceful shutdown, backups/rollback, and the security operations checklist.
- [Troubleshooting](operations/troubleshooting.md) — readiness, connection categories, collection capabilities, migration privileges, auth/CSRF/throttle errors, and chart freshness issues.

## API and security

- [API overview](api/README.md) — endpoint groups, authentication/authorization, pagination/cursors, error format, limits, and redacted response examples.
- [Security](security.md) — threat boundaries, credential storage, authentication/session/CSRF, logging/redaction, request limits, and operational security.

## Project tracking

- [Implementation plan](implementation-plan.md) — baseline, phased scope, verification matrix, risks, and current pass/skip status.
- [Step 08 progress](../STEP_08_PROGRESS.md) — the latest hardening and release-verification record.
- [Architecture decisions](architecture-decisions.md) — decision log.

## Documentation rules

- Use fake or redacted example values only. Never put real passwords, encryption keys, tokens, or
  credential-bearing connection strings in this tree.
- Mark planned or unverified behavior explicitly. Do not document a feature as implemented if only
  its code path or test scaffold exists.
- Prefer links to the single authoritative page over copying paragraphs. The deep metric/query
  references are intentionally large appendices; the layered pages summarize and link to them.
- Keep operator guidance separate from AI-maintainer instructions in [`../ai-docs/`](../ai-docs/README.md).
