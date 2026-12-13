# Configuration

All settings come from environment variables prefixed `UTP_`, from `backend/.env` (template: `backend/.env.example`), or from a file passed with `python -m app --env-file PATH`. Real environment variables win over files.

Secrets are **not** configured here. Broker and data-source credentials are entered under **Settings → Data Sources** (or **Credentials**) and stored in the OS keyring, or in the encrypted file backend on machines without a keyring.

| Variable | Default | Meaning |
|---|---|---|
| `UTP_ENV` | `development` | `development`, `production` or `test`. `production` refuses a `UTP_JWT_SECRET` under 32 characters and `UTP_SECRETS_BACKEND=memory` |
| `UTP_HOST` | `127.0.0.1` | Bind address (`0.0.0.0` only behind a reverse proxy / in a container) |
| `UTP_PORT` | `8800` | HTTP port |
| `UTP_DATA_DIR` | `<project>/data` | Database, bar store and caches |
| `UTP_DATABASE_URL` | `sqlite:///<data_dir>/utp.db` | Any SQLAlchemy URL |
| `UTP_LOG_LEVEL` | `INFO` | Root log level |
| `UTP_LOG_JSON` | `true` | JSON log lines (`false` = human-readable) |
| `UTP_JWT_SECRET` | *(empty)* | Empty: a random secret is generated once and kept in the keyring. Set it explicitly in containers |
| `UTP_ACCESS_TOKEN_MINUTES` | `30` | Access-token lifetime |
| `UTP_REFRESH_TOKEN_DAYS` | `14` | Refresh-token lifetime |
| `UTP_CORS_ORIGINS` | `["http://localhost:5173","http://127.0.0.1:5173"]` | JSON list of allowed browser origins (dev server) |
| `UTP_SECRETS_BACKEND` | `keyring` | `keyring` (OS credential store), `file` (Fernet-encrypted file; for containers and headless servers) or `memory` (tests only; lost on restart) |
| `UTP_SECRETS_FILE` | `<data_dir>/secrets.enc` | Encrypted secrets file (`file` backend) |
| `UTP_SECRETS_KEY` | *(empty)* | `file` backend key: a Fernet key or a passphrase (stretched with scrypt). Empty: a key is generated once in `<data_dir>/secrets.key`, which then must be protected and backed up with the data |
| `UTP_KEYRING_SERVICE` | `unified-trading-platform` | Keyring service name |
| `UTP_JOB_WORKERS` | `4` | Background job threads |
| `UTP_JOB_RETENTION_SECONDS` | `3600` | How long finished jobs stay queryable in memory |
| `UTP_SCHEDULER_ENABLED` | `true` | Run periodic tasks |
| `UTP_MARKET_DEFAULT_PROVIDER` | `yahoo` | Provider used until an admin picks one: `upstox`, `angel`, `kite`, `kite_mcp`, `yahoo`, `demo` |
| `UTP_QUOTE_HUB_ENABLED` | `true` | Run the shared live-quote feed |
| `UTP_NSE_HOLIDAYS_ON_START` | `true` | Fetch the NSE holiday list at start when none is stored |
| `UTP_FRONTEND_DIST` | `<project>/frontend/dist` | Built UI served at `/` |
| `UTP_AUTO_FUNDAMENTALS` | `true` | Fetch Yahoo fundamentals for an NSE stock that has none imported |
| `UTP_NSE_FILINGS_FEED` | `true` | Import new results from NSE's XBRL filings feed every 15 minutes (only for companies already in the DB) |
| `UTP_SCREENER_WATCH` | `true` | Import Screener.in Excel exports saved to the folder below |
| `UTP_SCREENER_IMPORT_DIR` | `~/Downloads` | Folder watched for Screener.in exports |
| `UTP_DEBATE_ENABLED` | `false` | Bull vs Bear through the local Claude CLI. **Needs organisational approval before it is turned on** (it sends a stock's public facts to an AI tool) |
| `UTP_CLAUDE_CLI` | `claude` | Path or name of the Claude CLI used by Bull vs Bear |

Runtime settings that admins change in the UI (risk limits, provider choice, scheduler intervals, and later module options) live in the database `settings` / `scheduled_tasks` tables, not in environment variables.

## Data-source credentials (secret names)

Entered on **Settings → Data Sources**; each provider's form accepts only its own names. Values are write-only.

| Provider | Secret names | Notes |
|---|---|---|
| Upstox | `upstox_api_key`, `upstox_api_secret`, `upstox_access_token` (`upstox_extended_token` is set by OAuth) | Paste a 1-year Analytics token, or log in daily via OAuth. Add the redirect URI shown on the page to your Upstox app |
| Angel One | `angel_api_key`, `angel_client_code`, `angel_pin`, `angel_totp_secret` | TOTP is generated locally from the base32 secret |
| Kite Connect | `kite_api_key`, `kite_access_token` | The access token expires daily |
| Kite MCP | none | Uses `npx mcp-remote https://mcp.kite.trade/mcp`; login happens in mcp-remote's browser flow |
| Yahoo, Demo | none | |
| Tredye (order flow) | `tredye_email`, `tredye_password` **or** `tredye_cookie` | Optional; only needed if the public Tredye data feed stays down. Stored by an admin under **Settings → Secrets** (`PUT /admin/secrets/{name}`) |

Watchlist import reads the original projects from the folder that contains this project, and honours the originals' own variables: `TRADER_DATA_DIR` (dalal) and `MIT_DB_PATH` (MIT).

## Phase 5 settings

| Variable | Default | Purpose |
|---|---|---|
| `UTP_FLOW_SNAPSHOT_FILE` | `<originals>/tredye-noti/data/last-live-snapshot.json` | tredye-noti's last saved order-flow snapshot, used when the Tredye feed is unavailable. Read only; never copied or changed |

Order-flow options (cooldowns, confirm polls, order-block thresholds, approach distance, alert types) are edited on **Order Flow → Settings** and stored in the settings table (scope `orderflow`). Day Trade risk limits are per user (**Day Trade → Edit risk settings**).

## Phase 6 settings

| Variable | Default | Purpose |
|---|---|---|
| `UTP_PYNECORE_DIR` | `<originals>/pynecore-strategies` | The PyneCore corpus. Read in place; never copied or changed (scripts are staged into `UTP_DATA_DIR/pyne/workdir`) |
| `UTP_PYNE_PYTHON` | `<project>/runtimes/pyne/.venv/Scripts/python.exe` (`bin/python` elsewhere) | Python of the separate PyneCore runtime (see [SETUP.md](SETUP.md)); its `pyne` command is next to it |
| `UTP_PYNE_TIMEOUT` | `600` | Longest a single PyneCore run may take, in seconds |
| `UTP_PYNE_CATALOG_ON_START` | `true` | Index the corpus at the first start that finds it (~20 s, in the background) |

## Phase 7 settings

| Variable | Default | Purpose |
|---|---|---|
| `UTP_MARKETLAB_DIR` | `<originals>/market-lab` | market-lab, for the `lab.import` job, which reads its `data/bars` in place (never written) |
| `UTP_LAB_EXTEND_DAILY` | `true` | Extend the lab's 5m/1h/1d history once a day after the close (market-lab's `bars.extend`), once the lab universe exists |

Notification preferences (desktop notifications, order-flow pop-ups) are per user and stored in the user's preferences (**Alerts → How alerts reach you**).
