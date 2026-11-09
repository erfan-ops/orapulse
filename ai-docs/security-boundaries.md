# Security Boundaries (Maintainer View)

Operator-facing threat model and deployment guidance: [`../docs/security.md`](../docs/security.md).
This file is the change checklist and code-location map for future agents.

## Never do

- Never add a password, encryption key, token, credential-bearing URL, bind value, or raw Oracle
  error to source, tests, fixtures, docs, logs, screenshots, API responses, or commit messages.
- Never add an endpoint that runs user-supplied SQL, target DDL/DML, grants, or session kills.
- Never return target ciphertext or plaintext; expose only `has_credentials` and safe metadata.
- Never use `datetime.utcnow()` or a time-zone-bearing timestamp column.
- Never disable TLS/certificate verification, CORS restrictions, CSRF, or the login throttle to make
  a local test pass.
- Never apply migrations as SYS or broaden grants to fix a failing view.
- Never persist auth/CSRF tokens in browser storage or render SQL text with
  `dangerouslySetInnerHTML`.
- Never log exception messages/stack traces containing driver or SQL details; use safe categories.

## Code locations

| Control | Location |
|---|---|
| Settings validation, production fail-closed, key format | `backend/src/orapulse/core/config.py` |
| Fernet encryption/decryption | `backend/src/orapulse/core/secrets.py` |
| Argon2id hash/verify/rehash | `backend/src/orapulse/core/passwords.py` |
| Login throttle | `backend/src/orapulse/core/rate_limit.py` |
| Session/CSRF/role dependencies, login/logout | `backend/src/orapulse/api/auth.py` |
| Request body limit, security headers, request ID, error handlers | `backend/src/orapulse/main.py` |
| Central engine timeouts/pool | `backend/src/orapulse/db/session.py` |
| Target auth modes, read-only transaction, pools/timeouts, categories | `backend/src/orapulse/oracle/connections.py` |
| Safe Oracle error classification | `backend/src/orapulse/oracle/errors.py` |
| Fixed target SQL | `backend/src/orapulse/oracle/metrics.py` |
| Safe DTOs/secret masking | `backend/src/orapulse/schemas/`, `services/targets.py` |
| Redacted JSON logging | `backend/src/orapulse/core/logging.py` |
| Frontend token handling, error redaction, origin validation | `frontend/src/api/client.ts` |
| In-memory auth/CSRF state | `frontend/src/features/auth/AuthProvider.tsx` |

## Authentication checklist

- Session token: random opaque value, stored as SHA-256 hash, expiry enforced, revocable on logout.
- Cookie: `HttpOnly`, `SameSite=Strict`, path `/api/v1`, `Secure` when configured; no auth data in
  JavaScript storage.
- CSRF: session-bound hash, header + double-submit cookie equality, exact Origin match; required on
  every cookie-authenticated mutation.
- Roles: Admin-only target/config/diagnostics/ack/rule/retention operations; Viewer can read history
  and alerts. Add tests for both roles and unauthenticated requests.
- Login: dummy hash verification for unknown users, identical error text, throttle before DB lookup,
  rehash outdated hashes, prune expired sessions.
- Bootstrap: paired env values only when the user table is empty; no hardcoded defaults; no overwrite
  of an existing account.

## Secret handling checklist

- Every target password is encrypted with the external key before persistence.
- The API/collector refuse to run with stored credentials when the key is absent; no plaintext
  fallback.
- Connection URLs are built with `URL.create(...)`; SQLAlchemy hides passwords; never log URLs.
- Validation/error messages for fields named password/token/secret/credential/key say `Invalid value`.
- Structured logs contain event names, IDs, counts, and error types only.
- Environment templates contain placeholders only; `backend/.env`, `backend/.secrets/`, and
  `AI-credentials.txt` are Git-ignored.
- Key rotation requires decrypt/re-encrypt with both keys; replacing the env var is not rotation.

## Read-only target checklist

- Fixed SQL only in `oracle/`; no user input becomes SQL; row limits are bound.
- `SET TRANSACTION READ ONLY` before target queries; no DDL/DML/grants/kills anywhere.
- Capability failures are per-query and safe; one failure does not discard siblings.
- SQL text off by default; when enabled, bounded `SUBSTR`, storage truncation, React text rendering;
  binds never collected.
- No AWR/ASH/`DBA_HIST_*`/Diagnostics/Tuning Pack dependency; no RAC claim.

## Request and response checklist

- Body-size/chunked/ambiguous length rejection remains in `main.py`.
- Security headers remain on all responses; HSTS only when secure cookies are configured.
- CORS origins are validated absolute HTTP(S) origins; no wildcard with credentials.
- Pagination/time-range/offset limits remain in schemas/repositories.
- Generic 500s with request IDs; no stack traces or driver text to clients.
- Frontend never logs secrets; only the theme preference is persisted.

## Before handoff

Run a secret scan that includes the built frontend bundle and logs, run dependency audits, and
record results. If a credential leaks into a tracked artifact or shared transcript, stop, remove it
from the artifact/commit history as appropriate, and recommend rotation. Do not merely delete the
line and claim the exposure did not happen.
