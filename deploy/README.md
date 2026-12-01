# OraPulse server deployment (Oracle Linux 9.6)

Target topology:

| Component | Location on server | Address |
|---|---|---|
| Backend source + venv | `/home/ek-bi/orapulse/backend` | API on `0.0.0.0:8000` |
| Frontend build (`frontend/dist`) | `/home/ek-bi/orapulse/frontend/dist` | Static UI on `0.0.0.0:5173` |
| Collector (separate process) | `/home/ek-bi/orapulse/backend` | No listening port |
| Runtime files | `/home/ek-bi/orapulse/{run,logs}` | PID files and logs |

The server only hosts the built application; it does not run tests, lint, `uv`, `npm`, or a frontend
build. `deploy.ps1` runs on your Windows workstation, builds the UI there, and drives the server over
SSH/SCP. By default all three components are started; use `-Start api,frontend` if the collector runs
on another host.

## Prerequisites

On the workstation:

- Windows 10/11 with the built-in OpenSSH client (`ssh`, `scp`) and `tar`.
- Node.js **22.12+** with npm, used to build `frontend/dist` locally.
- SSH access as `oracle@172.29.32.39`. Key-based authentication is strongly recommended
  (`-SshKey C:\Users\you\.ssh\id_ed25519`); otherwise SSH prompts for the password repeatedly.
- If script execution is blocked by policy, run
  `powershell -ExecutionPolicy Bypass -File .\deploy.ps1 -Start none` (script switches follow the
  script path).

On the server:

- Node.js **22.12+** (used only to serve the uploaded `frontend/dist`). The server scripts
  discover it from `PATH`, common install locations, or the login shell; set
  `ORAPULSE_NODE_BIN` to an absolute path if it is installed somewhere unusual.
- A pre-provisioned `backend/.venv` with the backend dependencies installed for the server OS.
- No outbound internet access is required. The deployment does not run `uv`, `npm`, or any package
  installation on the server.
- Write access to `/home/ek-bi/orapulse`.
- Network access to the central Oracle schema (and, for the collector, the monitored targets).
- Ports 8000 and 5173 reachable from your browser network.

## 1. Prepare the backend environment locally

```powershell
Copy-Item deploy/.env.server.example deploy/.env.server
notepad deploy/.env.server
```

Fill in at least:

- `ORAPULSE_DATABASE_URL` — central `orapulse` application schema, never SYS. Percent-encode
  URL-special password characters.
- `ORAPULSE_TARGET_ENCRYPTION_KEY` — generate once and back it up outside the database:

  ```powershell
  Set-Location backend
  uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
  Set-Location ..
  ```

- `ORAPULSE_BOOTSTRAP_ADMIN_USERNAME` / `ORAPULSE_BOOTSTRAP_ADMIN_PASSWORD` — uncomment and set
  both only while the user table is empty; remove both after the first Admin exists.
- `ORAPULSE_CORS_ORIGINS` — must contain the exact browser origin of the frontend, including port
  `5173`. The template contains `http://172.29.32.39:5173` and localhost variants. Add every
  hostname/IP users will browse.

`deploy/.env.server` is Git-ignored, is never part of the tar archive, and is uploaded separately to
`backend/.env` with mode `600`.

### Plain HTTP vs HTTPS

This deployment is direct HTTP on an internal network, so the template uses
`ORAPULSE_ENVIRONMENT=development` and `ORAPULSE_SESSION_COOKIE_SECURE=false`. The server run
scripts start uvicorn with auto-reload disabled, so it is not a development server, but the
application's `production` mode is intentionally unavailable without HTTPS: production requires
`Secure` cookies, which browsers do not send over plain HTTP.

If you put TLS in front of both services, switch the environment file to:

```dotenv
ORAPULSE_ENVIRONMENT=production
ORAPULSE_SESSION_COOKIE_SECURE=true
ORAPULSE_CORS_ORIGINS=["https://your-frontend-host:5173"]
```

and redeploy with `-ApiBaseUrl https://your-api-host:8000` to rebuild the bundle locally.

OpenAPI docs (`/docs`, `/redoc`, `/openapi.json`) are enabled outside `production`, so they are
reachable on this plain-HTTP deployment. Keep the ports on a trusted network or add an HTTPS reverse
proxy that only exposes the required paths.

## 2. First deployment

Recommended first pass — build locally, upload, verify, but do not start:

```powershell
.\deploy.ps1 -Start none
```

Then inspect and apply migrations explicitly (this is intentionally not automatic):

```powershell
ssh oracle@172.29.32.39 "bash /home/ek-bi/orapulse/scripts/server/migrate.sh --check"
ssh oracle@172.29.32.39 "bash /home/ek-bi/orapulse/scripts/server/migrate.sh --apply"
```

Back up the central schema and the Fernet key before `--apply`. Migration identity must be
`orapulse`, never SYS.

Start the processes:

```powershell
ssh oracle@172.29.32.39 "bash /home/ek-bi/orapulse/scripts/server/orapulse.sh restart all"
ssh oracle@172.29.32.39 "bash /home/ek-bi/orapulse/scripts/server/orapulse.sh status"
```

Or, after migrations already exist, do everything in one pass:

```powershell
.\deploy.ps1 -ApplyMigrations
```

## 3. Later deployments

```powershell
.\deploy.ps1
```

This stops the selected components, builds `frontend/dist` on the workstation, uploads the backend
sources plus only the built frontend files, verifies the existing server `backend/.venv`, keeps the
existing `backend/.env` (use `-ForceEnv` to replace it), and restarts them. Useful switches:

| Switch | Effect |
|---|---|
| `-Start api,frontend` | Restart only the listed components (default `all` = api + frontend + collector). |
| `-Start api` / `-Start frontend` / `-Start collector` | Restart only one component. |
| `-Start none` | Build/upload/verify only; leave running services untouched (restart them yourself). |
| `-SkipSetup` | Skip server-side verification of the existing venv and uploaded `frontend/dist`. |
| `-SkipFrontendBuild` | Upload the existing `frontend/dist` unchanged; `-ApiBaseUrl` only applies when rebuilding. |
| `-SkipEnvUpload` | Never touch the server `backend/.env`. |
| `-ForceEnv` | Overwrite the server `backend/.env` with `deploy/.env.server`. |
| `-ApplyMigrations` | Stop services, run `alembic upgrade head` and `alembic check`, then restart. |
| `-SshKey <path>` | Use a specific private key. |
| `-NodeBin <path>` | Absolute server Node.js path passed as `ORAPULSE_NODE_BIN` when automatic discovery fails. |
| `-ApiBaseUrl <origin>` | API origin compiled into the frontend (default `http://172.29.32.39:8000`). |

## 4. Server run scripts

All paths are relative to `/home/ek-bi/orapulse`:

```bash
bash scripts/server/setup.sh                  # verify existing venv + uploaded frontend/dist (offline)
bash scripts/server/migrate.sh --check        # read-only Alembic status/history
bash scripts/server/migrate.sh --apply        # apply pending migrations
bash scripts/server/orapulse.sh start all     # api, frontend, collector
bash scripts/server/orapulse.sh stop all
bash scripts/server/orapulse.sh restart api frontend
bash scripts/server/orapulse.sh status
```

Individual foreground processes (for debugging, Ctrl+C to stop):

```bash
scripts/server/run-api.sh
scripts/server/run-collector.sh
scripts/server/run-frontend.sh
```

Logs and PID files:

```bash
tail -f logs/api.log
tail -f logs/collector.log
tail -f logs/frontend.log
```

The nohup logs append indefinitely; add a `logrotate` rule or truncate them periodically. The
systemd units log to journald (`journalctl --user -u orapulse-api -f`).

### Optional: systemd user services

The nohup-based `orapulse.sh` needs no privileges and survives SSH logout. For automatic restart at
boot, install the provided `systemd --user` units from an interactive SSH session:

```bash
bash scripts/server/install-systemd-user.sh
```

It stops the nohup processes first, installs `orapulse-{api,collector,frontend}.service` into
`~/.config/systemd/user`, enables them, and attempts `loginctl enable-linger` so they start at boot.
If linger cannot be enabled, run as root:

```bash
loginctl enable-linger oracle
```

After switching to systemd, manage the processes with `systemctl --user` (not `orapulse.sh`, which
does not share PID files). For later code deployments, use `.\deploy.ps1 -Start none` and then
restart the units over SSH:

```bash
systemctl --user restart orapulse-api orapulse-frontend orapulse-collector
```

## 5. Firewall and access

On Oracle Linux with firewalld (run as root/sudo):

```bash
sudo firewall-cmd --permanent --add-port=8000/tcp
sudo firewall-cmd --permanent --add-port=5173/tcp
sudo firewall-cmd --reload
```

Check the API from the server or the network:

```bash
curl -fsS http://172.29.32.39:8000/health/live
curl -fsS http://172.29.32.39:8000/health/ready
```

Then open `http://172.29.32.39:5173/` in a browser and sign in with the bootstrap Admin. Open the
UI through the same host that was compiled into the bundle (`-ApiBaseUrl`); using a different
hostname/IP or `localhost` changes the cookie site and breaks the session. If you need another
hostname, add its origin to `ORAPULSE_CORS_ORIGINS` and redeploy with the matching `-ApiBaseUrl`.

Remove `ORAPULSE_BOOTSTRAP_ADMIN_*` from `deploy/.env.server` and `backend/.env` after the first
Admin exists (a redeploy with `-ForceEnv` would otherwise reintroduce it; it is ignored once the
user table is non-empty).

## 6. Troubleshooting

| Symptom | Check |
|---|---|
| Deploy fails the write check | The SSH user cannot write `/home/ek-bi/orapulse`; fix ownership/permissions on the server. |
| Local frontend build fails | Run `npm ci` and `npm run build` in `frontend/` on the workstation; the server cannot install or build frontend dependencies. |
| `setup.sh` fails on Node | `node -v` must be >= 22.12.0. If non-interactive SSH cannot see it, the scripts also check common locations and the login shell; otherwise redeploy with `-NodeBin /absolute/path/to/node`. npm is not needed on the server. |
| `setup.sh` reports a missing backend venv/dependency | This deployment is offline and does not install packages. Provision `backend/.venv` on the server, then rerun. |
| `setup.sh` reports missing `frontend/dist` | Build locally or rerun without `-SkipFrontendBuild`; the server does not build the UI. |
| API exits immediately | `tail -n 50 logs/api.log`; usually `backend/.env` is missing/invalid, the central DB is unreachable, or migrations were never applied. |
| Collector exits immediately | It requires both `ORAPULSE_DATABASE_URL` and `ORAPULSE_TARGET_ENCRYPTION_KEY`. |
| Login succeeds but every request is 401 | Use the same host in the browser origin as listed in `ORAPULSE_CORS_ORIGINS`; cookies are host-scoped. Plain HTTP requires `ORAPULSE_SESSION_COOKIE_SECURE=false`. |
| Mutations return 403 `Request origin rejected` | `ORAPULSE_CORS_ORIGINS` must contain the exact frontend origin (`http://172.29.32.39:5173`), then restart the API. |
| Frontend shows "Cannot reach the OraPulse API" | Rebuild after changing `-ApiBaseUrl`; the value is compiled into the bundle. Check the API port/firewall. |
| Port already in use | `ss -ltnp \| grep -E ':(8000\|5173)'`; stop the conflicting process or the old nohup/systemd instance. |
| systemd frontend cannot find `node` | The frontend wrapper tries common locations and the login/interactive shell, but systemd may still miss an nvm-managed Node. Add `Environment=ORAPULSE_NODE_BIN=/absolute/path/to/node` under `[Service]` in `~/.config/systemd/user/orapulse-frontend.service`, then `systemctl --user daemon-reload` and restart. |

Do not expose `backend/.env`, `deploy/.env.server`, logs, or backups. The encryption key is not in
the database: losing it makes stored target passwords unrecoverable.
