# Database

SQLAlchemy 2 models in `backend/app/db/models.py` (core) and `domain_models.py` (added per phase). Migrations in `backend/app/db/migrations/versions/`, applied automatically on startup (`upgrade_head()`), or manually:

```powershell
cd backend; uv run python -m app.db.migrate
```

Default engine: SQLite file `data/utp.db` (WAL, foreign keys on). Set `UTP_DATABASE_URL` for another engine (e.g. Postgres).

Create a new migration after changing models:

```powershell
cd backend; uv run python -m alembic revision --autogenerate -m "describe change" --rev-id 0002
```

## Phase 1 schema (migration `0001`)

| Table | Columns | Purpose |
|---|---|---|
| `users` | id, username (unique), display_name, password_hash (argon2), role (admin/trader/viewer), is_active, created_at, last_login_at, preferences (JSON) | Accounts |
| `refresh_tokens` | id, user_id → users (cascade), token_hash (sha256, unique), expires_at, revoked, created_at | Rotating refresh tokens |
| `audit_log` | id, ts, user_id, username, action, target, details (JSON) | State-change trail (replaces dalal `state/audit.log`) |
| `settings` | id, scope, key, user_id (NULL = global), value (JSON), updated_at | Key/value settings (replaces dalal `config.json`, tredye `settings`, MIT `settings`) |
| `secrets_index` | name (PK), provider, updated_at, updated_by | Which credentials exist in the OS keyring (values are never stored) |
| `jobs` | id, name, label, state, params (JSON), error, user_id, started_at, ended_at | History of finished background jobs (30-day retention) |
| `scheduled_tasks` | name (PK), enabled, interval_seconds, last_run_at, last_status, last_error, run_count | Scheduler state |
| `alembic_version` | version_num | Migration head |

Timestamps are stored as UTC and returned tz-aware.

## Phase 2 schema (migration `0002`)

| Table | Columns | Purpose |
|---|---|---|
| `watchlists` | id, user_id → users (cascade), name (unique per user), kind, position, created_at, updated_at | Per-user lists (replaces dalal `watchlist.txt`, MIT `watchlists`, tredye `config.json` watchlist) |
| `watchlist_items` | id, watchlist_id → watchlists (cascade), symbol (unique per list), position, note, added_at | List members in order |

Settings keys used by market data (table `settings`, global): `market_data/provider` (active provider), `market/holidays` (NSE holiday master), `market_data/upstox_redirect_uri`. Upstox OAuth `state` values are kept in memory only (10 minutes). Per-user preference `ticker` (list of symbols) in `users.preferences`.

### Files under `UTP_DATA_DIR`
| Path | Content |
|---|---|
| `bars/<provider>/<tf>/<symbol>.parquet` | Bar store (zstd Parquet; columns t,o,h,l,c,v). Written on every successful candle fetch; served when the live fetch fails. Demo data is never stored. Replaces market-lab `bars/*.pkl` and MIT's candle cache |
| `cache/universe.json` | NSE+BSE universe (rebuilt daily; stale copy used if a rebuild fails) |
| `cache/upstox-nse.json` | Upstox instrument keys (18 h) |
| `secrets.enc`, `secrets.key` | Only with `UTP_SECRETS_BACKEND=file`: Fernet-encrypted credentials, and the auto-generated key when `UTP_SECRETS_KEY` is not set |

## Phase 3 schema (migration `0003`)

| Table | Columns | Purpose |
|---|---|---|
| `news_items` | id (hash of the URL, PK), url, title, description, source, source_kind (`news` / `exchange_filing`), company, symbols (JSON), symbol (indexed), published_ts (indexed), first_seen | NSE announcements saved by the 5-minute poller (MIT `news_items`). Google News and RSS results are fetched per request and not stored, as in the originals |

Settings keys: `news/feeds` (admin-authorised RSS feeds).

### Files added under `UTP_DATA_DIR`
| Path | Content |
|---|---|
| `sectors/list.json` | Nifty 500 list (symbol, name, industry) |
| `sectors/classification.json` | NSE classification per stock (macro/sector/industry/basic industry, PE, market cap, 52-week range), refreshed weekly |
| `sectors/days/<date>.json` | 5-minute sector snapshots for the replay and 30-minute trails (market-lab `data/days`) |

Daily history for the Sector Map is read from and written to the Parquet bar store (`bars/<provider>/1d/`).

## Phase 4 schema (migration `0004`)

| Table | Columns | Purpose |
|---|---|---|
| `fundamentals` | symbol (PK), payload (JSON, MIT schema), imported_at, note | Fundamentals per company: imported JSON / Screener / Yahoo (MIT `fundamentals`) |
| `official_filings` | symbol (PK), store (JSON: XBRL filings, description), updated_at | Official NSE/BSE filings that override the other sources (MIT `official`) |
| `score_history` | symbol + as_of (PK), score, confidence, breakdown (JSON) | Full score each day it is viewed (MIT `score_history`) |
| `mf_holdings` | id, user_id (indexed, FK), code, name, units, invested, position; unique (user_id, code) | Each user's mutual funds (dalal `mutual_funds.json`, now per user) |

Settings keys (scope `research`): `score_weights`, `nse_feed_seen`, `nse_feed_status`, `screener_watch`.

### Files added under `UTP_DATA_DIR`
| Path | Content |
|---|---|
| `research/<SYMBOL>.json` | Cached research notes, 12 h (market-lab `data/research`) |

## Phase 5 schema (migration `0005`)

| Table | Columns | Purpose |
|---|---|---|
| `flow_alerts` | id, symbol, type, priority, side, action, title, message, ltp, chg_pct, agree, total_checks, strength_score, ob_bot/ob_top/ob_dist_pct/ob_str/ob_status, invalidation, target1, target2, reviewed, sector, source_mode, created_at (ms, indexed); index (symbol, type, created_at) | Order-flow alerts (tredye `alerts`) |
| `flow_alert_outcomes` | alert_id (PK, FK → flow_alerts, cascade), the tredye outcome columns (entry, horizon prices and returns, MFE/MAE, hit flags, times in ms) | Alert outcomes for the Edge Report (tredye `alert_outcomes`) |
| `flow_snapshots` | ts (ms, PK), session_date (indexed), data (JSON) | One order-flow snapshot per poll, kept 60 days (tredye `snapshots`) |
| `day_trades` | id, user_id (FK, cascade, indexed), date (IST, indexed), time (IST HH:MM), symbol, qty, entry, max_loss, created_at | Each user's day-trade log (dalal `day_trades.json`, now per user) |

Settings keys: scope `orderflow` → `config` (tredye settings); scope `risk` → per-user Day Trade limits (dalal defaults).

### Files added under `UTP_DATA_DIR`
| Path | Content |
|---|---|
| `flow/live-candles/<YYYY-MM-DD>.json` | The order-flow 1-minute tape per day (tredye `data/live-candles`) |

## Phase 6 schema (migration `0006`)

| Table | Columns | Purpose |
|---|---|---|
| `strategy_catalog` | id (script name, PK), kind (strategy/indicator, indexed), title (indexed), shorttitle, category (bit-exact/verified), tv_id, author, licence, pine_version, overlay, inputs (JSON), libraries (JSON), uses_security, path (relative to the corpus), updated_at | The PyneCore corpus, indexed in place |
| `backtest_runs` | id, kind (`pyne`/`orderblock`/`lab_swing`/`lab_intraday`, indexed), title, params (JSON), status (done/error), summary (JSON), result (JSON), error, seconds, user_id (FK → users, set null, indexed), created_at (indexed) | Every run with what its page shows (the originals kept none: tredye printed to the console, market-lab overwrote its summaries) |

The planned `backtest_trades` table was not needed: a PyneCore run's trades (at most 5000) are part of its `result`, and the lab's trade logs (millions of rows) stay as files, as in market-lab.

### Files added under `UTP_DATA_DIR`
| Path | Content |
|---|---|
| `lab/swing_trades.pkl`, `lab/swing_summary.json` | Swing backtest trades and summary (market-lab `data/lab/…`) |
| `lab/trades_5m.pkl`, `lab/trades_60m.pkl`, `lab/lab_summary.json` | Intraday research trades and the Strategy Lab summary (~650 MB for the full universe) |
| `lab/universe.json` | Every symbol a lab download has fetched (the lab's universe) |
| `pyne/workdir/` | PyneCore's work folder: staged scripts with their input `.toml`, NSE data files (`data/NSE_<SYMBOL>_<TF>.csv/.ohlcv/.toml`), last outputs |

## Phase 7 schema (migration `0007`)

| Table | Columns | Purpose |
|---|---|---|
| `portfolios` | user_id (PK, FK → users, cascade), cash, source (manual/kite), edits_allowed, updated_at | One per user (dalal `portfolio.json` and its edit lock) |
| `holdings` | id, user_id (FK, cascade), symbol, qty, avg, position; unique (user_id, symbol) | The user's holdings |
| `paper_positions` | id, user_id (FK, cascade), symbol, expiry, key, name, unit, net, lot, legs (JSON), spot, stock_leg, status (open/closed, indexed), close_pnl, opened_at, closed_at | Radar paper positions (were in the browser's localStorage) |
| `alert_rules` | id, user_id (FK, cascade), symbol (indexed), kind, value, repeat, active, state (JSON: armed / seen news / last view), fired_day, last_fired, created_at | MIT alert rules and radar view watches (MIT kept rules in one settings row) |
| `alert_events` | id, user_id (FK, cascade), rule_id (FK, set null), symbol, kind, title, message, url, data (JSON), read, created_at (indexed) | Alerts raised; at most 500 kept per user |

The planned `journal_entries` table was not needed: market-lab's ORB paper journal stays its own JSON file (`UTP_DATA_DIR/lab/paper_journal.json`), written by its unchanged `paper_tick`.

## Planned tables (by phase)

| Phase | Tables | Replaces |
|---|---|---|
