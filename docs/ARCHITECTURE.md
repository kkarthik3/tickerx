# Architecture

## Overview

```
 Browser (React SPA, one navigation)
   │  REST /api/v1/*  (JWT bearer)          WebSocket /ws (topics: jobs, alerts, quotes:*, …)
   ▼                                          ▲
 FastAPI app (backend/app/main.py) ───────────┘
   ├─ core/        config · logging · errors · security (auth/roles) · secrets (OS keyring)
   │               audit · settings store · http client · market hours
   ├─ db/          SQLAlchemy models · Alembic migrations (SQLite WAL; Postgres-ready)
   ├─ jobs/        job runner (dedupe, progress, history) · scheduler (periodic tasks)
   ├─ realtime/    hub: one socket per tab, topic fan-out, thread-safe publish
   ├─ modules.py   module registry: each capability registers routers, jobs, tasks
   └─ <modules>    market data · analytics · markets · research · options · flow ·
                   daytrade · strategies · portfolio · alerts   (added phase by phase)
```

One process serves the API, the WebSocket and the built UI. Slow work never blocks a request: it runs as a **job** (on demand) or a **scheduled task** (periodic), and progress/results are pushed over the WebSocket.

## Module registry

`backend/app/modules.py` lists every capability with its delivery phase and source projects. A module contributes code by providing a `register(app, api)` function that mounts its routers and registers its jobs and scheduled tasks. `/api/v1/system/status` reports each module as `integrated` (registered) or `planned`. The UI uses this to show an honest placeholder for anything not yet integrated.

| Module | Responsibility | Phase |
|---|---|---|
| core | Auth, roles, users, settings, credentials, audit, jobs, scheduler, realtime, market clock | 1 ✅ |
| market_data | Provider abstraction (Upstox, Angel One, Kite Connect, Kite MCP, Yahoo, Demo), NSE client, NSE/BSE universe, candles & bar store, QuoteHub, watchlists | 2 ✅ |
| analytics | Indicators, SMC engines (MIT no-repaint, market-lab session read), MTF, scanner, breadth & index contribution | 3 ✅ |
| markets | Market Today, Sector Map, Big Players, IPOs, news (impact tagging, NSE announcements) | 3 ✅ |
| research | Stock analysis, fundamentals (Screener, XBRL, Yahoo), scoring, research notes, ideas, Time Machine, debate, mutual funds | 4 ✅ |
| options | Option chain, market view, 12 strategies, Greeks, screener | 5 ✅ |
| flow | Smart Money tape & replay, order-flow confluence, order blocks (tredye engine), flow signals, edge report | 5 ✅ |
| daytrade | ORB scan, trade plan, sizing with charges, risk checks, display-only ticket, replay | 5 ✅ |
| strategies | Intraday (39) & swing (23) strategies, backtest engines, OB backtest, PyneCore catalogue & runner | 6 |
| portfolio | Holdings & signals, broker import, paper trading, journal | 7 |
| alerts | Unified alert rules, flow signals, outcomes, delivery | 7 |

## Cross-cutting design

**Authentication & authorisation.** Users have argon2 password hashes. Login returns a short-lived JWT access token (30 min) and a rotating refresh token (14 days, stored hashed, single use). Roles: `viewer` (read), `trader` (trading desks, jobs), `admin` (users, credentials, settings, scheduler, audit). FastAPI dependencies `CurrentUser`, `TraderUser`, `AdminUser` enforce them. The first run exposes `/auth/setup` once to create the administrator. Logins are throttled (5 failures per 5 min per IP+user).

**Secrets.** Broker and data-source credentials live only in the OS credential store (`keyring`). The DB table `secrets_index` records which names are set, never values. The API is write-only for values.

**Errors.** Every error returns `{"error": {"code", "message", "details", "request_id"}}` with a real HTTP status. Every response carries `x-request-id`, and logs include it.

**Logging.** JSON lines (or text with `UTP_LOG_JSON=false`) to stdout, with logger, level, request id and extra fields.

**Outbound HTTP.** `core/http.py` is the only HTTP client: per-host throttling (rates from dalal-street-dashboard), a bounded TTL cache, 429/503 retry, and a `source()` provenance record attached to every number shown.

**Background work.** The job runner keeps dalal-street-dashboard's semantics: deduplication by name and params, joining a running job, reuse within 20 s, progress, and 1-hour retention. Finished jobs are also recorded in the `jobs` table. The scheduler replaces the originals' daemon threads, asyncio loops and `setInterval`. Each task has a DB row (enabled, interval, last status) that admins can edit, plus optional market-hours-only gating.

**Real time.** One WebSocket per tab. It authenticates with the subprotocol `token.<jwt>`, so the token never appears in URLs or logs. Clients subscribe to topics (wildcards like `quotes:*` supported). Publishing is thread-safe, and slow clients drop their oldest messages. This replaces two SSE streams and one WebSocket from the originals.

**Market clock.** `core/market_hours.py` provides NSE phases, trading days, the session day and minutes since open. Holidays come from NSE (loaded from Phase 2), falling back to the 2026 list.

## Frontend

React 19 + Vite + TypeScript, one SPA. `src/app/nav.ts` is the single navigation tree (Overview, Markets, Research, Trading, Strategies, Portfolio, Settings). `src/components/ui.tsx` holds the shared primitives (Card, Badge, PageHeader, tables, async hook), and `styles.css` is one design system with light and dark themes. `src/api/client.ts` handles bearer auth with transparent refresh rotation. `src/api/realtime.ts` is the single multiplexed socket.

## Decisions

| Decision | Rationale |
|---|---|
| Python/FastAPI backend | 4 of 6 sources are Python; MIT already FastAPI with the best provider abstraction and tests |
| Port tredye-noti from Node to Python | Pure, I/O-free engine; one runtime/DB/auth (approved 2026-12-12) |
| SQLite (WAL) + Alembic | Single-node local deployment; `UTP_DATABASE_URL` switches to Postgres |
| Parquet bar store (Phase 2) | Replaces market-lab pickles that are tied to a pandas version |
| PyneCore corpus referenced in place | Per-script licences (MPL / CC BY-NC-SA / GPL / none) forbid blind copying |
| Pure-Python SQLAlchemy | Windows Smart App Control blocks SQLAlchemy's unsigned Cython `.pyd` on the dev machine |
| Read-only trading | None of the originals place orders; tickets remain display-only |

## Market data (Phase 2)

```
 providers (one active, chosen by admin)      NSE client (cookie warm-up)
   upstox · angel · kite · kite_mcp            status · indices · movers · quote
   yahoo (fallback) · demo                      holidays → market clock
          │                                          │
   bars.get_candles ── Parquet bar store      universe (Kite dumps + NSE lists, daily)
          │              (fallback on failure)       │
   QuoteHub ── one upstream feed ── HUB topics quotes:<SYM> ── /ws ── UI (ticker, watchlists, chart)
```

- **One upstream feed.** The QuoteHub follows the hub's subscriptions: it requests only symbols some client watches. It streams ticks where the provider supports it (Upstox V3, Angel SmartStream) while the market is open, and polls otherwise (at most every 30 s when the market is closed). If a stream fails it polls for a minute, then retries.
- **Fallbacks are labelled.** Candles come from the active provider, then Yahoo, then stored bars. The response's `source` and `mode` say which. Demo data is marked `demo` everywhere and never written to the bar store.
- **Credentials.** Providers read credentials from the secrets store when built. Saving a credential rebuilds the active provider (`on_secret_change`). Nothing is ever echoed back.
- **Read-only brokers.** The Kite MCP bridge keeps dalal's allow-list of read-only tools. No provider has an order method.

## Analytics, markets and news (Phase 3)

```
 bars.get_candles ─┬─ analytics/smc.py, mtf.py, scanner.py, breadth.py   (MIT engines, unchanged)
                   ├─ analytics/lab/smc.py, structure.py                 (market-lab engines, unchanged)
                   └─ analytics/service.py: cache (keyed by provider generation), scan job, index members
 NSE client ─────── markets/today.py   (dalal: Market Today, Big Players, IPOs)
                    markets/sectors.py (market-lab: Sector Map state, build job, live task)
 news/sources.py ── news/engine.py + impact.py (MIT) ── news/service.py ── news_items (NSE announcements)
```

- **Engines are ported unchanged.** Only imports were changed (the platform's `Candles` has MIT's shape, and market-lab's engines take a pandas frame). Parity tests run each original against the same inputs.
- **Analysis is cached per provider.** Candle and MTF caches are keyed by `REGISTRY.generation`, so switching provider never serves another provider's analysis.
- **Long work runs as jobs.** Scans (`analytics.scan`) and the Sector Map build (`markets.sector_build`) report progress to the job tray. Jobs run in worker threads; async code runs on the main event loop through `core/aio.run`.
- **Sector Map live data** comes from NSE market-watch (15 s while open, 5 minutes closed), only while someone uses the map or the market is open. A real-time broker feed (QuoteHub quotes in `live` mode) overrides NSE prices; delayed quotes never do.
- **News** is fetched per request (Google News, RSS) as in the originals, except NSE announcements, which a 5-minute task stores in `news_items` so that a stock's filings are kept.

## Research and fundamentals (Phase 4)

```
 fundamentals/*  (MIT engine, unchanged) ── research/fundamentals.py ── fundamentals, official_filings, score_history
                                             ├─ yahoo_compat.py (Yahoo field fallbacks, NSE valuation)
                                             └─ summary.py (MIT 10-question summary) ── news, analytics.mtf
 research/analytics.py, screener.py, mf.py, prices.py  (dalal, unchanged) ── research/stock.py: stock, ideas,
                                             Time Machine, replay, mutual funds (mf_holdings), Bull vs Bear
 research/note.py  (market-lab research build, spliced verbatim) ── NSE filings, sector data, Yahoo macro
```

- **Originals reused as files.** dalal's `analytics`, `screener`, `mf` and `prices` and MIT's eleven `fundamentals` modules are copied unchanged except imports; dalal's networking goes through `research/_net.py`, a thin adapter over the platform HTTP client. Parity tests compare the files line by line and run the originals on the same inputs.
- **Source order for fundamentals:** official filings (XBRL) override imports (JSON / Screener), which override the automatic Yahoo figures. Each report lists its sources and data gaps.
- **Upstream changes handled outside the copied code.** Yahoo no longer returns total revenue, EPS or valuation for Indian stocks; `yahoo_compat.py` subclasses MIT's client to use operating revenue and derived EPS, and fills P/E, sector P/E, P/B and market cap from NSE.
- **Bull vs Bear** is the only feature that calls an AI tool. It is off unless `UTP_DEBATE_ENABLED` is set, trader-only, and runs the local CLI with tools disabled, as dalal did.

## Trading desks (Phase 5)

```
 options/      radar.py (option-radar engine) ── service.py (60 s cache, screener job)
 smartmoney/   feed.py  (market-lab run loop as scheduler steps: Yahoo spark + NSE + live quote overlay)
               replay.py (saved sessions from the bar store)
 flow/         js.py (JS number/sum/rounding helpers) · confluence · orderblocks · ranking · tape
               signals · outcomes  ← tredye engine, ported line by line (Node parity tests)
               service.py (flow-service.js: feed → tape flow → OB → rank → signals → outcomes)
 daytrade/     service.py (dalal plan/size/risk-check, ORB scan, per-user log)
```

- **Order flow polling** (`orderflow.poll`, every 15 s) does work only while NSE is open or someone used the desk in the last 10 minutes, and polls at most once a minute. Inputs come in this order: the Tredye data feed, then tredye-noti's saved snapshot (read in place), then the signed-in Tredye API when an admin stored credentials. When the feed fails, it is retried after 10 minutes, not on every poll.
- **Snapshot data is labelled.** In SNAPSHOT mode alerts are paused (`STALE_SNAPSHOT`), and so they are after the close (`MARKET_CLOSED`). Outcomes are tracked only for live alerts made while the market is open. Demo alerts are tagged `source_mode=DEMO_*` and never tracked.
- **Live tape.** `FlowService.on_quotes` listens to the quote hub: every tick updates the 1-minute candles, the aggressor estimate and the pending flow. `orderflow.tape` seeds missing candles from the broker once a minute.
- **Alerts** are stored in `flow_alerts` and published on the WebSocket topic `orderflow:alert`; the desk state goes out on `orderflow:state`. From Phase 7 they also show as pop-ups and, if the user allows it, desktop notifications.

## Strategies and backtesting (Phase 6)

```
 strategies/lab/      market-lab's lab package: engine · features · strategies · report · analyze · adaptive ·
                      gaps · regime · swing · swing_pf · swing_an · swing_live · live  ← copied; only declared
                      patches differ (AST test)
                      bars.py (adapter: bar store ⇄ market-lab frames) · _market.py (IST, sector file)
 strategies/lab_service.py   jobs (data, swing, intraday), chart trades, swing radar task, summaries
 strategies/pyne.py          PyneCore catalogue (ast), data files, staging, runner, CSV parsing
 strategies/pyne_ohlcv.py    runs inside the PyneCore runtime: writes .ohlcv with the period given
 strategies/runs.py          backtest_runs: every run recorded with its result
 flow/ob_backtest.py         tredye ob-backtest.js + scripts/backtest-ob.js (Node parity test)
 runtimes/pyne/              separate Python venv: PyneCore 6.12.1 + CLI, pinned to the corpus's uv.lock
```

- **The lab reads the platform bar store.** `strategies/lab/bars.py` replaces market-lab's `bars.py`: `load` picks the longest stored series across providers (never demo) and builds market-lab's frame (IST index, regular session 09:15–15:30 for intraday, de-duplicated); `download` goes through the candle service, which merges into the store. Only the lab's universe (`lab/universe.json`, written by the download job) and its indices count, because other pages store other series there.
- **Windows process pool.** The intraday research runs `engine` per symbol in 4 spawned processes. Each worker gets the bar-store path and builds the NIFTY context itself (`_pool_init`); market-lab's workers lost that context under `spawn` and ran without index filters. Workers return float32 frames; returning millions of dicts ran out of memory. BLAS threads are capped at 1 per worker (OpenBLAS failed to allocate otherwise).
- **PyneCore runs in its own runtime**, so the platform's dependencies and PyneCore's pinned ones never meet. A run: candles from the candle service → CSV → `.ohlcv` (`pyne_ohlcv.py`, period given explicitly; PyneCore's converter reads 60m NSE sessions as 15m because of the 15:15–15:30 stub) + NSE symbol settings (Asia/Kolkata, 09:15–15:30, INR, tick 0.05) → the script is copied into `UTP_DATA_DIR/pyne/workdir/scripts` with an overrides `.toml` (`pyne run` rewrites that file, so the corpus is never the working copy) → `pyne run --list-data` for `request.security` timeframes → `pyne run` → trades, statistics and plots parsed from the CSVs → `backtest_runs`. The environment passed to the runtime drops every `UTP_*` and `PYNESYS_*` variable.
- **Runs are kept.** `backtest_runs` stores each run's parameters, summary and result, including failures; large outputs stay where the originals kept them (lab trade logs, PyneCore CSVs).

## Portfolio and alerts (Phase 7)

```
 portfolio/holdings.py   dalal portfolio: validation, edit lock, valuation, signals job, Kite peek/import
 portfolio/paper.py      radar paper positions: track at the radar's prices, live P&L from the chain, close
 alerts/engine.py        rules (MIT kinds + radar view), checks, firing, per-user delivery
 strategies/lab_service.py   + ORB paper journal task, daily history extension, market-lab import
 frontend app/Notifications.tsx   bell, pop-ups, desktop notifications (alerts and order-flow topics)
```

- **Alerts are checked on the server.** MIT checked rules only while a page streamed quotes, and the radar only while its tab was open. Here the quote hub calls the engine on every batch; a 30-second task fetches prices for rule symbols no window is watching; news is read every 5 minutes; results come from the NSE filings poll; radar views are recomputed every 2 minutes while NSE trades. Quote rules are checked only while NSE trades (or on the Demo provider), so stale prices never fire alerts.
- **Per-user delivery.** `HUB.publish(topic, data, user_id=…)` sends to that user's connections only; alert events and per-user job progress use it. The header bell counts unread alerts; pop-ups show in every open window; desktop notifications use the browser's Notification API (no native dependency), opt-in per user.
- **Repeating price rules fire once per crossing** (re-armed when the price goes back across the level). MIT fired them on every quote batch while the price stayed beyond the level.
- **Paper positions moved to the server** (were browser localStorage), priced in one chain read per symbol and expiry. Closing keeps the row with its P&L.
- **The ORB journal runs on NSE trading days only** (market-lab ran it on every weekday); the journal file and `paper_tick` are market-lab's own.

## Validation and hardening (Phase 8)

- **Role matrix.** Roles are FastAPI dependencies (`CurrentUser`, `TraderUser`, `AdminUser`) plus each job's `min_role`. `tests/test_phase8_rbac.py` reads them from the route tree, compares them with the reviewed `tests/fixtures/role_matrix.txt`, and checks them over HTTP. See [SECURITY.md](SECURITY.md).
- **Frontend.** Pages are loaded on demand (`React.lazy` per route, one shared chunk for charts). `RoleGate` explains the needed role when a page above the user's role is opened by address.
- **HTTP connect timeout.** The shared and NSE clients use `timeouts(total)`: a 5-second connect limit inside the read budget. A connection that NSE's edge ignores fails fast and the normal retry opens a new one, instead of waiting out Windows' ~20-second handshake retry.
- **Startup guard.** `check_production_settings` stops a `UTP_ENV=production` start with a short JWT secret or the memory secrets backend.

## UI/UX and motion (Phase 9)

```
 frontend/src/app/motion.ts          animation preference (on / off, follows the OS until chosen), data-motion on <html>
 frontend/src/components/fx.tsx      Flash (live value tint), AnimatedNumber (count-up), Skeleton, Loading
 frontend/src/app/palette.ts         command palette matching and ranking (pure, unit-tested)
 frontend/src/app/CommandPalette.tsx Ctrl K dialog: pages by role, actions, stock search
 frontend/src/styles.css             design tokens v2, motion tokens, page transitions, palette, slide-out menu
```

- **Motion is CSS first.** Durations are tokens (`--d-1..3`); `[data-motion="reduced"]` sets them and every animation to 0 s. JavaScript animation (count-up) checks `motionOn()`. No animation library is used.
- **Page transitions** key the route wrapper on the path, so each page plays its enter animation once. Enter animations start at 40% opacity, so a page in a background tab, where browsers pause animations, is still readable.
- **The palette never shows a page above the user's role** (the same `minRole` as the menu), and the server still checks every request.

## Order Flow upgrade (Phase 10)

```
 Order Flow page (React)                     /orderflow-view/ (iframe, same origin)
  Live view tab ── window.__utpOrderFlow ──▶  platform-feed.js   (window.OBF_FEED, tredye-noti's interface)
   · funnel(params) → api('/orderflow/funnel')  tredye-noti's 6 stage modules (byte-identical copies)
   · subscribe → realtime 'orderflow:state'     platform-overlay.js (inside their scope: wraps drawChartCanvas)
   · motion() → Animations setting              tredye-noti's CSS + platform.css
  block switch / agree filter → reloads the frame with ?blocks= / ?agree=1

 /api/v1/orderflow/funnel ─ FlowService.funnel ─ build_order_block_real_data (Tredye's chart payload)
                                               └ lab_blocks.attach: market-lab's block (app.analytics.lab) on the
                                                 same candles, agreement, and the drawn block per mode
```

- **Original code runs as-is.** `flow/view.py` assembles the bundle in tredye-noti's order (theme, feed, then the stage modules in one function scope). The platform's two scripts take the feed's place and sit at the end of that scope. So the overlay can wrap a function of the view without any edit to it.
- **The switch is decided on the server.** The view draws whatever block `x` describes, so market-lab mode only changes `x` (zone, block candle, gap, levels). Levels use Tredye's geometry (`levels_for_zone`, tested equal to Tredye's for Tredye's own zone).
- **The view redraws only when its data digest changes,** and the digest leaves out block zones. So a mode change reloads the frame instead of pushing new data.

## Pulse and OI Flow (Phase 11)

```
 NSE OI Spurts (1 request) ─┐
 NSE market watch, F&O ─────┼─ markets/oiflow.classify ── options.radar.build_label ──▶ /markets/oi-flow
 NSE all indices ───────────┤                                                          │
                            └─ markets/pulse.mood (5 readings, −1…+1, mean → 0–100) ◀──┘ ──▶ /markets/pulse
 NSE FII/DII, Yahoo global cues ── shown on Pulse for context, not in the mood
```

- **No new data source.** Both read NSE through the shared cookie-warmed client and its cache (indices 15 s, OI Spurts 60 s). The fetches run in parallel on Market Today's thread pool, and a failing source is listed in `errors` instead of failing the page.
- **Reuse over rewrite.** The build-up class is options-strategy-radar's function, unchanged. Pulse's sectors are the Sector Map's list, and its global cues are Market Today's.
- **Previous close.** `YahooProvider.quotes` asks for 5 days of daily bars and takes the last close before the quote's own day (`prev_close_from_daily`). Yahoo's own previous close for indices is a session behind. Smart Money does the same from the daily index bars it already loads (`index_prev_close`).

## Spike radar and screeners (Phase 12)

```
 scan.daily job (daily, on first use) ── bar store: daily candles of 218 F&O stocks ─▶ RSI, 20-day volume/high/low, realised vol
                                     └─ 5-minute candles of 20 bellwethers ─────────▶ intraday volume profile   (data/scan/daily.json)
 scheduler scan.spikes (30 s, open + used) ── NSE market watch + OI Spurts ─▶ 20-minute ring ─▶ evaluate ─▶ events ─▶ WS scan:spikes
 /scan/rsi    ── daily stats + live NSE price
 /scan/iv     ── scan.iv job (trader): options.radar.analyze(lite) per stock ─▶ data/scan/iv.json + iv_history.json (by day)
 /scan/basis  ── NSE F&O bhavcopy (latest published, cached per day on disk) + NSE live futures (most active) in market hours
```

- **New module `scan`** (Phase 12, nav group Trading), registered like the others: router, two jobs, two scheduler tasks.
- **Session-aware statistics.** They cover the sessions before `market_hours.session_day()`, so the "current" price is never inside its own baseline. That holds on a weekend, where Friday is the current session, and is rebuilt when the session changes.
- **Polite on NSE.** The radar samples only while the market is open and someone has used it in the last 30 minutes. The IV scan is paced and limited to once every 30 minutes. The bhavcopy is fetched once per day and kept on disk.

## Options tools (Phase 13)

```
 NSE option chain (radar.chain; 30 s open / 10 min closed) ─▶ context(): strikes, spot, ATM, ATM IV, expected move
 NSE contract charts (call, put, future) ─▶ by_minute ─▶ merge ─▶ straddle + IV per minute (spot = future discounted at 7%)
 NSE F&O bhavcopy (market_data/fobhav: one zip a day on disk, 45 days kept, parsed index of the last 14 days)
     ├─▶ straddle and ATM IV at each session's close
     ├─▶ OI per strike and session (shares ÷ lot = contracts)
     ├─▶ exchange lot size (tools always; the radar when the file is on disk)
     └─▶ futures basis screener (Phase 12)
 scheduler optools.oi (3 min, open, chain used in 30 min) ─▶ per-strike OI samples ─▶ data/optools/oi_<sym>_<expiry>_<day>.json
 scheduler optools.history (hourly, once used) ─▶ keeps the last 10 sessions' files on disk
 builder ─▶ radar.leg prices, radar.bs_greeks; exact piecewise-linear payoff; POP with the radar's expected move
```

- **New module `optools`** (Phase 13, nav group Trading), registered like the others: router and two scheduler tasks.
- **Shared daily file.** The F&O bhavcopy download moved to `market_data/fobhav.py` and serves both the basis screener and the tools: one download per day.

## Learn (Phase 14)

```
 app/learn/lessons/NN-id.md  (header block: id, title, track, order, pages, related, summary; body; "## Check yourself" quiz)
     └─▶ catalog.parse / load: validated at start-up (unique ids, known tracks, app paths, related lessons exist,
         one right answer per question, under 650 words); reading time from the word count
 GET /learn ─▶ tracks + page index (path → lessons) + the caller's progress
 settings table, scope "learn", key "progress", per user ─▶ {lesson id: {done_at, quiz}}  (no new table)
 frontend: LearnChip in PageHeader (one cached GET /learn) ─▶ "📘 Learn: <lesson> · n min" under every page title
           LearnPage: list by track, lesson view, quiz, mark done; own small Markdown parser (no HTML injected)
```

- **New module `learn`** (Phase 14, nav group Overview). It is new in the platform, not consolidated: none of the six original projects had lessons, so its source list is empty.
- **Content is data.** Lessons are Markdown files in the repository, reviewed like code. A broken lesson stops start-up and fails the tests, rather than failing when someone opens it.
- **Coverage is tested.** A backend test reads `frontend/src/app/nav.ts` and fails if any page lacks a lesson or any lesson points at a page that does not exist.
