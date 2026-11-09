# Architecture Invariants

These rules are not stylistic preferences. Changing one requires a documented decision, migration
review, and verification.

## Process separation

- API and collector are separate entrypoints: `orapulse-api` and `orapulse-collector`. The API must
  never start a collector, scheduler, or alert evaluator.
- The collector holds a singleton central lease; standby processes wait. Exactly one active
  collector owns scheduling at a time.
- A slow/unreachable target must not block other targets, the API, or the scheduler loop. Work is
  bounded, isolated by target/group, and backed off.
- Both processes read the same validated `Settings`. Production fails closed on missing central URL,
  encryption key, or secure cookies; the API also fails closed when targets exist without a key.

## Layering

- `api/` routes are thin: dependencies, authorization/CSRF composition, service calls, status
  mapping. No raw Oracle SQL or collector work in routes; the only route-level target call permitted
  is the Admin connection test delegating to the bounded manager's fixed read-only identity query.
- Business rules live in `services/`; bounded SQLAlchemy access lives in `repositories/`;
  persistence types live in `models/`; request/response contracts live in `schemas/`.
- `oracle/` owns all fixed target SQL, normalization, error/capability classification, delta math, and
  the target connection manager. No SQL is constructed from user input.
- Synchronous SQLAlchemy is used throughout. Route handlers are ordinary `def` functions; never do
  blocking DB work inside `async def`.
- No giant files, hidden global mutable state, circular imports, duplicate implementations, dead
  code, placeholder pages, fabricated success responses, or broad exception swallowing. Exceptions
  are either handled with a safe category or allowed to fail visibly.

## Data and time

- Application-owned state lives only in the central Oracle schema. Monitored targets never receive
  application tables, DDL, DML, grants, or kills.
- Persisted timestamps are plain Oracle `TIMESTAMP` via `sa.TIMESTAMP(timezone=False)`. Convert aware
  instants to UTC-naive immediately before persistence; interpret loaded values as UTC and attach a
  timezone only at API/display boundaries. Never use `datetime.utcnow()`.
- Timestamp columns must compile and exist as plain `TIMESTAMP`, not either time-zone variant.
- IDs are 32-character hexadecimal strings; booleans are constrained `INTEGER` 0/1 for Oracle 19c.
- Unique names/fingerprints, indexes, and cascades are explicit in models/migrations. Deleting a
  target is destructive to its stored samples and alerts.

## Metrics and capabilities

- Cumulative counters are stored raw; derived rates require positive elapsed time, a stable instance
  fingerprint, and a non-decreasing raw counter. First observations are baselines; resets/restarts
  invalidate rates. Never chart a cumulative counter as if it were a rate.
- Missing, unsupported, or denied data is reported as unavailable/absent, never as fabricated zero or
  success. A partial group keeps successful sibling observations and records the failing capability.
- SQL/session diagnostics are row-limited. SQL IDs, plan hashes, and numeric counters may be stored;
  SQL text is off by default and bounded when explicitly enabled; bind values are never collected.
- No default AWR, ASH, `DBA_HIST_*`, or Diagnostics/Tuning Pack dependency. RAC is not claimed.

## Security boundaries

- Never log or return passwords, connection URLs with credentials, encryption keys, session/CSRF
  tokens, binds, raw secrets, or unsafe Oracle diagnostics.
- Keep typed DTOs separate from ORM models; responses expose `has_credentials`, never ciphertext.
- Authorization is enforced at the API boundary; Admin/Viewer roles are meaningful.
- Preserve the Step 08 controls: body-size/chunked rejection, security headers, login throttle,
  password rehash, expired-session pruning, finite central-store timeouts, and the lazy route split.
- Both environment templates must document every `Settings` field; a test enforces this.

## Boundedness

- Bound target pools, collector concurrency, query duration, row counts, pagination, history
  windows, retention batches, request bodies, and alert-list offsets.
- History: ≤ 30 days, ≤ 24 keys, ≤ 2,000 rows/page. Diagnostics: ≤ 200 rows/page and offset ≤
  10,000. Alerts: ≤ 200/page and offset ≤ 100,000. Fleet overview: 64 enabled targets.
- Collector: at most one active group per target per process; global pool capped; jitter and capped
  exponential backoff; lease renewal; drain and dispose on shutdown.

## Verification honesty

- A phase is complete only after its checks actually run. Record pass, skip, and failure with the
  concrete reason and environment.
- Offline/SQLite/fake-adapter tests never prove live Oracle behavior. State live checks and their
  timestamps separately. Do not claim target connectivity, migration application, or visual review
  that did not happen.
