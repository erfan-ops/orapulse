# Security

## Threat boundaries

| Boundary | Protected asset | Controls |
|---|---|---|
| Browser ↔ API | Session, CSRF token, dashboard data | HttpOnly `SameSite=Strict` session cookie, session-bound CSRF + Origin checks, CORS allowlist, request-body limits, security headers, role checks. |
| API ↔ central Oracle | Users, sessions, target ciphertext, history, alert state | Dedicated `orapulse` schema identity, parameterized SQLAlchemy, bounded queries/timeouts, safe error mapping, JSON logs without exception text. |
| Collector ↔ monitored targets | Target credentials, target data | Fernet ciphertext decrypted in memory, explicit auth mode, read-only transaction, fixed SELECT-only SQL, bounded pools/rows/timeouts, per-target isolation, SYSDBA development-only. |
| Operator workstation / deployment | `.env`, encryption key, logs, backups | Git-ignored local secrets, external key, placeholder-only templates, redaction rules, backup and rotation guidance. |

## Credential handling

- **Target passwords** are encrypted with Fernet before storage (`core/secrets.py`). The key is
  supplied only through `ORAPULSE_TARGET_ENCRYPTION_KEY`, never stored in the database. API DTOs
  expose `has_credentials` and safe connection metadata only; there is no reveal/decrypt endpoint.
- Ciphertext is decrypted only inside the collector/connection manager at connection time. Driver
  arguments and URLs are never logged; SQLAlchemy hides passwords by default.
- **Central URL** is a `SecretStr` setting, validated as an Oracle URL with a non-empty password and
  rejected if the username is SYS.
- **Bootstrap Admin** credentials are paired, optional, used only while the user table is empty, and
  never overwrite an existing account. Remove them after first setup.
- **Encryption key loss** makes stored target passwords unrecoverable. Back up the key separately
  from the database with access restricted to authorized operators. Rotation requires decrypting and
  re-encrypting under a controlled procedure with both keys; changing the environment variable alone
  is not rotation.
- The API fails closed when targets exist and the key is absent. There is no plaintext fallback.

## Authentication and sessions

- Argon2id password hashing (`core/passwords.py`); passwords and hashes are never logged.
- Opaque random session tokens are stored only as SHA-256 digests in `op_sessions`, with expiry and
  revocation. The cookie is `HttpOnly`, `SameSite=Strict`, path `/api/v1`, and `Secure` when
  configured.
- Successful sign-in rehashes outdated Argon2 parameters and prunes that user's expired sessions.
- CSRF is required for every cookie-authenticated mutation: the header must match the double-submit
  cookie and the session's stored hash, and `Origin` must exactly match the configured CORS origin.
- Failed sign-ins are throttled per `(client address, normalized username)` with a bounded
  in-process record and `Retry-After`. The throttle is process-local; use reverse-proxy rate limiting
  for fleet-wide protection and multiple API workers.
- Roles: Admin and Viewer. Admin-only operations include target registry/test, fleet overview,
  persisted diagnostics, alert acknowledgement/rule writes, and retention cleanup. Viewer can read
  history and alerts.
- No MFA, SSO, user-management UI, or password-reset flow is implemented. The first Admin is
  bootstrapped from local configuration; additional users currently require database-level
  administration.

## Authorization and data exposure

- Authorization is enforced at the router dependency layer (`require_admin`, `require_csrf`,
  `require_admin_csrf`, authenticated session dependency) and service boundaries.
- Sensitive diagnostics are Admin-only. SQL text is disabled by default; when explicitly enabled it
  is bounded, stored truncated, API-escaped, and never includes bind values.
- Session metadata, SQL IDs, usernames, host/program values, and collected samples can still be
  operationally sensitive. Restrict central-schema and backup access accordingly.
- Target deletion cascades to stored history and alerts; treat it as destructive.

## SQL and target safety

- All target SQL is fixed in `oracle/metrics.py`/`oracle/collector.py`, parameter-bound for row limits
  where applicable, and executed through the connection manager in `SET TRANSACTION READ ONLY`.
- No endpoint accepts user-supplied SQL. There is no DDL/DML, grant, kill-session, or target-write
  path.
- The collector never reads AWR/ASH/`DBA_HIST_*` by default and does not require Diagnostics/Tuning
  Pack licenses. The opt-in SQL-text query is bounded `SUBSTR` capture only.
- SYSDBA is accepted only with `environment=development`, explicit
  `ORAPULSE_ALLOW_DEVELOPMENT_SYSDBA=true`, and the exact `SYS` username. It is rejected in
  production and is not the recommended production monitoring identity.

## Logging and redaction

- JSON structured logs include level, UTC timestamp, event name, and safe contextual fields such as
  request/target IDs, error class/type, group, and counts.
- The application does not call exception logging with raw exception text. Target errors are
  classified into safe categories (`authentication`, `insufficient_privileges`, `view_unavailable`,
  `unsupported_version`, `query_timeout`, `network`, `connection_lost`, `capacity`,
  `central_database`, `connection_failed`, `invalid_result`, `internal`).
- API validation errors redact messages for fields whose names look like password/token/secret/
  credential/key. Unhandled errors return only a generic message and request ID.
- Never add logging of connection URLs, passwords, ciphertext, encryption keys, session/cookie
  tokens, CSRF tokens, bind values, or raw SQL text.
- Logs are operationally sensitive; protect and retain them intentionally.

## Request and response hardening

- Body-size limit (default 64 KiB), rejection of chunked and ambiguous `Content-Length` bodies,
  and bounded pagination/time windows.
- Security headers: `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
  `Referrer-Policy: no-referrer`, a permissions policy, `frame-ancestors 'none'`, and `no-store`.
  HSTS is emitted when secure cookies are enabled.
- CORS uses an explicit origin allowlist with credentials; no wildcard origin is accepted by the
  settings validator.
- Frontend keeps auth state and CSRF tokens in memory; the only persisted browser value is the
  non-sensitive theme preference. SQL text and all user-controlled strings render as text, never
  `dangerouslySetInnerHTML`.

## Transport and deployment

- Use HTTPS in any remote deployment. Do not disable certificate verification to make a connection
  work.
- Set `ORAPULSE_SESSION_COOKIE_SECURE=true`, serve frontend and API from the same site, and preserve
  the browser `Origin` header through the proxy.
- Trust forwarded client headers only from known proxy addresses.
- Add fleet-wide rate limiting and body-size limits at the reverse proxy.
- See [Deployment](operations/deployment.md) for the operational checklist.

## Verification evidence (2026-11-09)

- A scan of 199 repository files/artifacts, including the production bundle, found 0 occurrences of
  the local credential values.
- `npm audit`/`npm audit --omit=dev` found 0 vulnerabilities; `pip-audit` found no known
  vulnerabilities (local package skipped).
- The full backend suite covers auth/CSRF/roles, encryption, URL/SYSDBA construction, request limits,
  throttling, session pruning, redaction, and safe error categories.
- Live smoke verified CSRF rejection (403) and authorized logout (204); logs contained no secret
  values. These checks do not replace a deployment-specific security review.

## Known security limitations

- Login throttling is in-process only; no distributed rate limiter is included.
- No MFA/SSO, user lifecycle UI, password reset, or fine-grained per-target authorization.
- No email/webhook delivery; alerts are in-app only.
- Acknowledgement records an actor but there is no comprehensive audit-log export.
- The reverse proxy, TLS termination, host hardening, Oracle network policy, and backup encryption
  remain deployment responsibilities and were not exercised in the verified environment.
