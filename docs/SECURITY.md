# Security

_Phase 8, 2026-12-13._

## Roles

| Role | Can |
|---|---|
| **viewer** | Read every market, research and strategy page; run read-only analyses (stock analysis, ideas, Time Machine, fund checks, options screener, portfolio signals); keep their own watchlists, holdings, mutual funds and alert rules |
| **trader** | Everything a viewer can, plus the trading desks' saved actions (day-trade log, risk settings, paper positions), heavy jobs (scanner, lab downloads and backtests, order-block backtest, PyneCore runs, Smart Money bar history) and Bull vs Bear (when enabled) |
| **admin** | Everything, plus users, credentials, data sources and providers, global settings, the scheduler, the audit log, Kite holdings, and system jobs (holiday and announcement refresh, sector build, PyneCore index, market-lab import, housekeeping) |

A user's own data (holdings, watchlists, alert rules and events, paper positions, mutual-fund holdings, day log, preferences) is visible only to that user. Jobs that read it run as **per-user jobs**: the runner passes the caller's id (a `user_id` sent by the client is ignored), and only the caller sees their progress and result.

## Role matrix

The minimum role of every endpoint and every job is kept in [`backend/tests/fixtures/role_matrix.txt`](../backend/tests/fixtures/role_matrix.txt). `tests/test_phase8_rbac.py`:

- reads each route's FastAPI dependencies and compares the result with that file, so any change to a role must be made on purpose (regenerate the file and review the diff);
- sends a real request to every endpoint with no token (401), as a viewer to every trader and admin endpoint (403), and as a trader to every admin endpoint (403);
- starts every trader or admin job as a lower role (403);
- refuses malformed tokens.

At Phase 14 there are 183 endpoints: 13 public, 120 viewer, 18 trader, 32 admin. Phase 14 added three viewer endpoints for Learn; lesson progress is stored per user, and a user can read and change only their own. The options tools' strategy builder is a POST open to viewers because it only calculates: nothing is placed or stored. There are 24 jobs: 6 viewer, 10 trader, 8 admin. The IV scan (about two NSE requests per F&O stock) is trader-only and limited to once every 30 minutes.

**Public endpoints, by design:**

| Endpoint | Why it is public |
|---|---|
| `GET /health`, `GET /auth/status` | Liveness, and whether first-run setup is needed |
| `POST /auth/login`, `/auth/refresh`, `/auth/logout` | Sign-in. Five failures per 5 minutes per IP and user lock the login |
| `POST /auth/setup` | Creates the first administrator. Refused once any user exists |
| `GET /market/upstox/callback` | OAuth redirect from Upstox. Accepted only with a fresh one-time state that an admin started |
| `WS /ws` | Authenticates with the access token in the WebSocket subprotocol. Refused without a valid token |
| `GET /orderflow-view/…` (5 routes, Phase 10) | tredye-noti's order-block view: a static page, script and styles, like the built frontend. No data: the view asks the host page, which calls `/api/v1/orderflow/funnel` with the user's token. Same origin only (the host page's bridge object is not reachable from other sites) |

The UI hides pages above the user's role. A page opened by typing its address explains which role it needs, and the server refuses its data anyway.

## Credentials

- Broker keys and tokens, the Tredye session and the JWT secret are stored in the OS keyring (Windows Credential Manager), or in an encrypted file (`UTP_SECRETS_BACKEND=file`, Fernet) where no keyring exists. They never go in `.env`, the database or logs.
- The `/secrets` API is write-only and admin-only. Listing shows names and providers, never values.
- The PyneCore runtime gets an environment without any `UTP_*` or `PYNESYS_*` variable.
- `.gitignore` and `.dockerignore` exclude `data/`, `.env` and local environments.

## Production checks

With `UTP_ENV=production` the platform refuses to start if:

- `UTP_JWT_SECRET` is set but shorter than 32 characters (leave it empty to use a generated secret kept in the keyring);
- `UTP_SECRETS_BACKEND=memory` (stored credentials would be lost at every restart).

It always binds `127.0.0.1` unless `UTP_HOST` says otherwise. Put a TLS reverse proxy in front for LAN use (see [DEPLOYMENT.md](DEPLOYMENT.md)).

## Other protections

- Passwords: argon2 hashes, at least 10 characters. Access tokens last 30 minutes. Refresh tokens last 14 days, are stored hashed and work once (rotated on use).
- Every API response carries `cache-control: no-store` and `x-content-type-options: nosniff`. CORS allows only the Vite dev server origins and no credentials.
- The audit log records sign-ins, user and role changes, credential changes, settings, provider switches, portfolio edits and imports, paper trades, alert rules and scheduler changes.
- No endpoint places an order. Order tickets are text to copy.
- External AI: Bull vs Bear (dalal's local `claude` CLI) is off until an admin sets `UTP_DEBATE_ENABLED=true` after organisational approval.
- Dependency check (Phase 8): `npm audit` reports 0 vulnerabilities. The Python dependencies were not scanned, because no scanner is installed and adding one would be a new dependency.
