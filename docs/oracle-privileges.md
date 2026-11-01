# Oracle Connections, Security, and Privileges

## Connection roles

OraPulse uses two intentionally separate Oracle roles:

- **Central application schema:** `ORAPULSE_DATABASE_URL` connects as a dedicated `orapulse` application-schema identity. It owns OraPulse users, revocable sessions, encrypted target definitions, and future metrics. The API readiness check executes a read-only `SELECT 1 FROM dual`. Alembic uses this identity only; migrations must never run as SYS.
- **Monitored target:** per-target endpoints and authentication mode are stored in the central schema. Target passwords are encrypted with `ORAPULSE_TARGET_ENCRYPTION_KEY`; API responses return only safe connection metadata and `has_credentials`. Target access is bounded, timed, and opens transactions in Oracle read-only mode. There is no arbitrary SQL or target DDL/DML route.

The central service and a DWH monitoring target may share a host/service but must use separate connection records, users, passwords, and privileges.

## Environment configuration

Copy `backend/.env.example` to the ignored `backend/.env` and configure values through a protected local secret store or deployment secret manager. Required/optional variables:

| Variable | Purpose |
|---|---|
| `ORAPULSE_DATABASE_URL` | Oracle SQLAlchemy URL for the central `orapulse` schema; percent-encode URL-special characters or build with SQLAlchemy `URL.create()` in deployment tooling. Never use SYS. |
| `ORAPULSE_TARGET_ENCRYPTION_KEY` | Fernet-compatible 32-byte URL-safe Base64 key. Generate once using `uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`, store outside the database, back it up securely, and do not regenerate when ciphertext exists. |
| `ORAPULSE_BOOTSTRAP_ADMIN_USERNAME` / `ORAPULSE_BOOTSTRAP_ADMIN_PASSWORD` | Optional, paired local bootstrap inputs. A first Admin is inserted only when the user table is empty; the password is Argon2id-hashed. Remove bootstrap values after initial setup. |
| `ORAPULSE_SESSION_COOKIE_SECURE` | Must be `true` in production behind HTTPS; set `false` only for local HTTP development. |
| `ORAPULSE_SESSION_TTL_SECONDS` | Bounded session lifetime (default 8 hours; accepted range 5 minutes–7 days). |
| `ORAPULSE_ALLOW_DEVELOPMENT_SYSDBA` | Defaults to `false`; only set `true` in local development when explicitly managing SYSDBA test targets. Production rejects this mode. |
| `ORAPULSE_ENVIRONMENT` | `development`, `test`, or `production`. Production requires central DB, target encryption key, bootstrap Admin, and secure cookies. |
| `ORAPULSE_CORS_ORIGINS` | JSON array of trusted browser origins, no paths, queries, or fragments. |

The API does not read local target credentials from source files or automatically seed databases. Register targets through authenticated Admin endpoints. Password updates are optional: omitting a password preserves the existing ciphertext.

## SYSDBA development policy

The SYS account is not a deployment recommendation. It is accepted only when all of these are true: environment is explicitly `development`, `ORAPULSE_ALLOW_DEVELOPMENT_SYSDBA=true`, username is exactly `SYS` case-insensitively, and authentication mode is explicitly `sysdba`. `python-oracledb` receives `AUTH_MODE_SYSDBA`; ordinary SYS/password authentication is rejected. The target manager additionally issues only fixed read-only diagnostic queries and starts read-only transactions. Never place a SYS URL in the central application database setting.

For production, create a dedicated least-privilege monitoring user and grant only the read access needed for separately implemented collector capabilities. No grants are issued by OraPulse. Exact minimum view grants will be documented per collector when those collectors land; currently only a fixed, read-only identity test is implemented.

## Applying the first schema migration

Back up the central schema before applying DDL. Confirm explicitly that the environment grants schema-owner DDL required for the `orapulse` application identity. Review the migration source and offline Oracle DDL first:

```powershell
Set-Location backend
uv run alembic upgrade head --sql
uv run alembic upgrade head
```

The first command compiles SQL only; it does not connect. The second applies the migration to the central `ORAPULSE_DATABASE_URL` only. It is **not** run here: network access and actual privileges have not been verified. Do not switch identities or grant privileges if it fails. The migration uses plain Oracle `TIMESTAMP` columns without time zone and creates only `op_users`, `op_targets`, `op_sessions`, and `op_alembic_version` in the central schema. Subsequent migration work should remain reviewable and reversible where data semantics allow.

## Encryption backup and rotation

Fernet ciphertext requires the same external key for future decryption. Keep a protected backup of the key coordinated with central database backups, restricted to authorized operators. Losing the key makes registered target passwords unusable. Rotating the key requires an explicit controlled decrypt/re-encrypt migration while both old and new keys are available; it cannot be done by replacing the environment variable alone. Do not export key material into database backups, logs, documentation, or browser bundles.

## Troubleshooting

Readiness returns `not_configured` if the central URL is absent and `unavailable` for a failed read-only central check; driver diagnostics and credential-bearing URLs are intentionally not returned. Target connection tests report bounded latency, available database/service/instance names, and coarse categories such as `authentication`, `service_unavailable`, `insufficient_privileges`, `network`, or `connection_failed`. Verify host/service configuration, network policy, wallet/TLS settings, and the target identity's least-privilege access in the operator's trusted environment. OraPulse does not disable TLS verification or probe alternate endpoints when a check is denied.

Do not paste environment-file contents, passwords, URL strings, encryption keys, raw Oracle errors, or SQL text into tickets/logs. Local `.env` files remain ignored by Git.
