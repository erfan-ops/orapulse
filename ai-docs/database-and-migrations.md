# Database and Migrations

## Persistence stack

- SQLAlchemy 2.x synchronous ORM/Core against the central Oracle schema via python-oracledb.
- `db/base.py` defines `Base` and shared metadata; `db/session.py` creates the central engine and
  session factory (`expire_on_commit=False`); `api/dependencies.py` owns the request-scoped session
  dependency. Do not reintroduce duplicate session dependencies in `db/session.py`.
- Models live in `models/user.py`, `session.py`, `target.py`, `collection.py`, `alerts.py`. API DTOs
  are separate Pydantic classes in `schemas/`.
- The central engine uses finite `tcp_connect_timeout`/`call_timeout`, `pool_pre_ping`, a pool sized
  from `collector_concurrency`, and disposal on shutdown. Alembic uses the same central URL and the
  same `orapulse` identity.

## Oracle 19c portability rules

- Booleans: `db/types.OracleBoolean` (an `Integer` `TypeDecorator` mapping True/False to 1/0) with
  check constraints. Never use native `BOOLEAN` in application DDL.
- Identifiers: 32-character hexadecimal strings (`uuid4().hex`), `String(32)` primary/foreign keys.
- Timestamps: always `sa.TIMESTAMP(timezone=False)`, displayed as plain Oracle `TIMESTAMP`. Never use
  `TIMESTAMP WITH TIME ZONE` or `WITH LOCAL TIME ZONE`.
- `ENABLED_TARGET = MonitoredTarget.enabled == True` exists because Oracle 19c rejects `IS 1`
  (`ORA-00908`); use the shared predicate for enabled-target filters and keep an Oracle-dialect
  compile test.
- Bounded list queries use explicit limits; SQLAlchemy renders `FETCH FIRST n ROWS ONLY` on Oracle.
  Do not hand-roll SQL in repositories; keep fixed target SQL in `oracle/`.
- Check constraint expressions with quoted uppercase column names are intentional Oracle dialect
  output; do not "simplify" them without compiling the DDL.

## UTC-naive timestamp rule

1. Create aware UTC instants: `datetime.now(UTC)` or an aware conversion.
2. Convert explicitly to naive UTC before persistence (`core/time.utc_naive` or
   `astimezone(UTC).replace(tzinfo=None)`).
3. Treat loaded naive values as UTC; attach UTC only when serializing (`core/time.utc_iso`) or
   displaying.
4. Never use deprecated `datetime.utcnow()`.
5. API timestamp inputs must be offset-aware ISO-8601; reject naive values and normalize to naive UTC
   for indexed filters.

## Migration chain

| Revision | Purpose |
|---|---|
| `0001_security_registry` | Users, sessions, target registry. |
| `0002_metric_collection` | Lease, collection runs/schedules, metric/session/tablespace/top-SQL samples, capabilities, latest identity. |
| `0003_history_retention` | History/retention access-path indexes; does not re-create `ix_op_metric_samples_run` (owned by 0002). |
| `0004_alerts` | Alert state, bounded events, per-target rule overrides. |
| `0005_top_sql_details` | `plan_hash_value` and optional bounded `sql_text` on top-SQL samples. |

`alembic/env.py` uses the central URL from `Settings`, the version table `op_alembic_version`,
`compare_type=True`, and `compare_server_default=True`. Offline mode compiles SQL with literal binds;
online mode connects only with the configured application identity (injected connections are supported
for tests).

## Change workflow

1. Change the model first, then create a migration (`uv run alembic revision ...`). Do not hand-edit
   deployed tables or the version table.
2. Review the generated revision source and the Oracle DDL:
   `uv run alembic upgrade head --sql`.
3. Add/extend assertions in `tests/test_migrations.py` for table/index/revision/timestamp/boolean
   expectations, including an Oracle-dialect compile test for any new predicate.
4. Run the backend suite and `uv run alembic check` against an authorized environment.
5. Back up the schema and key; apply with `uv run alembic upgrade head`; verify `current`/`check`.
6. Update [`../docs/architecture/data-model.md`](../docs/architecture/data-model.md) and the
   implementation plan only with checks that actually ran.

Never apply migrations as SYS, never switch identities to bypass a privilege failure, and never
auto-grant. Downgrades are not assumed data-preserving; require a reviewed backup/rollback plan.

## Data access and retention rules

- History reads use the fixed catalog, target/time indexes, and a deterministic
  `(sampled_at, sample_id)` cursor. Positive-interval downsampling is allowed only when the full
  result fits one page; reject partial-range extrema.
- Diagnostics pages are pinned to one run plus `snapshot_count`; a changed/expired run returns 404.
- Retention is explicit and bounded: one batch per sample table per call, then only empty old runs.
  Alert retention is a separate endpoint/batch. There is no automatic cleanup scheduler.
- Deletes/updates must be bounded and ordered; do not add unbounded bulk operations.
- Cascades from target deletion remove collection, diagnostics, capability, and alert rows. Tests
  should account for that when asserting counts.
- SQLite is used for fast tests but does not reproduce Oracle DDL/constraint/type behavior. Always
  pair SQLite tests with Oracle-dialect DDL assertions when changing schema.

## Common pitfalls

- A `TIMESTAMP` type may silently compile differently if a dialect/type is changed; assert the
  compiled string and inspect live `USER_TAB_COLUMNS`.
- Oracle treats empty strings as NULL; do not rely on `""` round-trips.
- Oracle identifier length is 128 on 19c, but keep new names reasonably short and unique.
- `rowcount` behavior and `RETURNING`/identity semantics differ; tests use SQLite, so verify new
  write patterns with an Oracle-dialect compile test.
- Alembic `check` may be affected by dialect-specific reflection; inspect any reported diff instead
  of auto-generating blindly.
