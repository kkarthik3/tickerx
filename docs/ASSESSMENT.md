# Unified Trading Platform: Assessment, Feature Inventory and Proposed Architecture

Status: **approved 2026-12-12.** Per-project deep dives are in [`analysis/`](analysis/).

Decisions confirmed by the owner:
- tredye-noti is **ported to Python** (engine + Upstox client), with its tests ported as parity tests.
- **Multi-user auth with roles** (admin / trader / viewer), JWT sessions.
- Delivery **phase by phase** (§4), with tests, feature-map update and a report after each phase.
- Exclusions in §5 accepted.

The six source projects stay untouched in `D:/Projects/Trading/<name>` as reference and fallback.

| # | Project | Stack | Port | Focus |
|---|---|---|---|---|
| 1 | dalal-street-dashboard | Python stdlib HTTP + vanilla SPA | 8766 | Investing & day-trade dashboard for NSE+BSE, MF, Kite MCP, Bull vs Bear |
| 2 | market-intelligence-terminal | FastAPI + React/Vite/TS (+ macOS PyObjC, Tauri) | 8765 | Provider abstraction, SMC, MTF, fundamentals scoring, news impact, alerts |
| 3 | market-lab | Python stdlib HTTP + pandas + HTML | 8810 | Smart Money tape, Sector Map, 39 intraday + 23 swing strategy backtests, research notes, Angel feed |
| 4 | options-strategy-radar | Flask + vanilla HTML | 8642 | Option chain view detection, 12 strategies, Greeks, F&O screener |
| 5 | pynecore-strategies | PyneCore corpus (uv) | CLI | 449 strategies / 471 indicators / 85 libs compiled from Pine |
| 6 | tredye-noti | Node 22 Express + node:sqlite | 4600 | Order-flow funnel, order-block detection, flow alerts, edge report, Upstox WS |

---

## 1. Cross-project findings

### 1.1 Overlaps to consolidate into one module

| Capability | Implementations found | Consolidated owner |
|---|---|---|
| HTTP fetch, throttle, cache | dalal `net.py`; lab ad-hoc urllib; radar `requests`; MIT `httpx`; tredye fetch | `core/http.py` (httpx, per-host throttle, TTL cache with size bound, provenance records) |
| NSE public API client | dalal `nse.py` (no cookie warm-up); lab `sx/universe.py`, `sm/market.py`; radar (wrong host `nseindia.in`); MIT `nse_feed.py` | `data/sources/nse.py` (one session with cookie warm-up, all endpoints) |
| Yahoo chart/spark | dalal `prices.py`; lab `bars.py` + two spark pollers; radar; MIT `providers/yahoo.py` | `data/providers/yahoo.py` |
| Angel One SmartAPI (TOTP, login, scrip master, SmartStream) | lab `angel.py`; MIT `providers/angel.py` (identical binary layout) | `data/providers/angel.py` (MIT version as base, lab's minute-bar hub merged in) |
| Kite | dalal MCP bridge (read-only, holdings/margins); MIT Kite Connect REST | `brokers/kite/` with both transports |
| Upstox | tredye only (OAuth, analytics token, protobuf WS V3, depth) | `data/providers/upstox.py` |
| Market clock & holidays | dalal (2026 fallback), lab (`holiday-master`, weekly cache), MIT (empty file), tredye (2026 list) | `core/market_hours.py` (NSE holiday-master, cached in DB, fallback list) |
| Indicators (SMA/EMA/RSI/ATR/MACD/BB…) | dalal analytics, lab features & swing, radar, MIT indicators | `analytics/indicators.py` (numpy, causal; parity tests against each original) |
| SMC (swings, BOS/CHoCH, OB, FVG, liquidity) | MIT `smc.py`; lab `sm/smc.py` (=`sx/smc.py`, byte-identical) + `structure.py`; tredye `orderblocks.js` | `analytics/smc/` with three named engines kept: `mit` (no-repaint, used for charts), `lab` (session events, liquidity read), `tredye` (actionable OB + quality). Different rules produce different results, so they are not merged into one heuristic |
| Universe / symbol master | dalal NSE+BSE universe (Kite dumps); lab Nifty 500 + F&O + 20 sectors; MIT Nifty 50 snapshot; tredye 218 F&O; Upstox/Angel instrument masters | `data/universe.py` + `instruments` table (NSE/BSE, ISIN, broker tokens) |
| News | dalal Google/ET/NSE filings + tags; lab sector news; MIT impact rating + mood | `news/` (sources + MIT impact rater + dalal tags) |
| Fundamentals | dalal Screener.in scrape + long-term score; lab research note (NSE filings); MIT XBRL/Screener xlsx/Yahoo + scoring | `fundamentals/` with all three scorers exposed |
| Charges/costs | dalal Zerodha charges; lab intraday & delivery cost model | `risk/charges.py` |
| Watchlists | dalal `watchlist.txt`; MIT DB watchlists; tredye config watchlist | `watchlists` table |
| Alerts | MIT rules (price/move/news/results); tredye flow signals; radar view-flip (client) | `alerts/` engine with pluggable rule kinds, one delivery path (WebSocket + in-app + Windows toast) |
| Background jobs | dalal job queue with dedupe/progress; lab daemon threads; MIT asyncio tasks; tredye poll loop | `jobs/` (job runner with dedupe + progress) and `scheduler/` (periodic tasks) |
| Secrets | lab plain-text JSON; MIT OS keyring; tredye `.env` + token file; dalal none | OS keyring only (`core/secrets.py`) |
| Paper trading | radar localStorage positions; lab index ORB paper journal; dalal day-trade log | `portfolio/paper.py` in DB |

### 1.2 Bugs found in the originals (fixed in the platform, logged in the feature map)
- radar: host `nseindia.in`; `resistance2` uses min; `PChange` key; SENSEX fetched from NSE; covered call / protective put payoff without stock leg; empty strike list crashes; playbook key mismatch.
- lab: Windows multiprocessing loses index context; VCP doc/code mismatch; plain-text credentials.
- dalal: no NSE cookie warm-up; caches never expire.
- MIT: `summary.py` KeyError on news `tone`; `/api/quotes` uncaught ProviderError; scanner news_reaction unwired.
- tredye: polls 24/7 by default; `side` filter ignored; unescaped OAuth error HTML.

### 1.3 Licensing
pynecore-strategies scripts carry per-script licences (~531 MPL-2.0, ~141 CC BY-NC-SA, 4 GPL, ~324 none). The platform **reads the corpus from its original folder** (configurable path), never copies it, and shows licence + author per script.

---

## 2. Feature inventory

Legend for **Target**: the module in the new platform. Status of every row is *Planned* until implemented and validated; the live checklist will be `docs/FEATURE_MAP.md`.

### dalal-street-dashboard (D)
| ID | Feature | Target |
|---|---|---|
| D1 | Market Today: NSE indices, BSE indices, breadth & valuation, global cues, FII/DII, sector view, board meetings, movers, market news | `markets` |
| D2 | NSE+BSE universe (~5k), search by symbol/BSE code/ISIN, renames | `data/universe` |
| D3 | Portfolio holdings with signals (Trim / Book partial / Review / Add on dips / Hold) | `portfolio` |
| D4 | Portfolio edit lock + audit log | `portfolio`, `core/audit` |
| D5 | Kite holdings peek / import, margins (MCP read-only) | `brokers/kite` |
| D6 | Watchlist | `watchlists` |
| D7 | Ideas by size: Nifty 100 / Midcap 150 / Smallcap 250 ranked by long-term rule score + watch list | `research/ideas` |
| D8 | Stock Analysis: decision summary, long-term score, technicals, levels, Screener fundamentals, derived ratios, Piotroski-style checks, P/E history, peers, shareholding, deals, corporate actions, news, links | `research/stock` |
| D9 | Bull vs Bear debate via local `claude` CLI | `research/debate` |
| D10 | Mutual funds: search, analysis, my funds | `mutual_funds` |
| D11 | Time Machine: lump sum, SIP + XIRR, period/calendar returns, drawdowns, hold odds, bootstrap fan, dividends | `research/timemachine` |
| D12 | Day-trade replay (Monte Carlo + history) | `daytrade/replay` |
| D13 | Big Players: FII/DII, bulk/block deals, ownership changes | `markets/flows` |
| D14 | IPOs: open/upcoming, subscription, listing performance | `markets/ipo` |
| D15 | News: watchlist/holdings news + NSE filings, tagged | `news` |
| D16 | Day Trade: ORB scan → plan → sizing with Zerodha charges → risk check → order ticket (display only) → day log | `daytrade` |
| D17 | Risk settings (budget, limits, entry window, leverage, blocked list) | `risk` |
| D18 | Background job tray with dedupe & progress | `jobs` |
| D19 | Source provenance on every number | `core/provenance` |

### market-intelligence-terminal (M)
| ID | Feature | Target |
|---|---|---|
| M1 | Provider abstraction (Angel, Kite, Yahoo, Demo), switch with test quote, credential fields | `data/providers` |
| M2 | Candles all TFs with fallbacks + SQLite candle cache | `data/candles` |
| M3 | QuoteHub + WebSocket quotes | `data/quotes`, `/ws` |
| M4 | Watchlists CRUD, custom instruments | `watchlists` |
| M5 | SMC analysis (no-repaint) + chart overlays | `analytics/smc/mit` |
| M6 | Multi-timeframe trend | `analytics/mtf` |
| M7 | Scanner (weighted conditions) | `scanners/mit` |
| M8 | Breadth, index contribution | `markets` |
| M9 | Fundamentals: Yahoo auto, JSON import, Screener xlsx import + Downloads watcher, NSE XBRL import + NSE feed watcher, description | `fundamentals` |
| M10 | Fundamental score /100 + weights, red flags, strategy fits, score history | `fundamentals/scoring` |
| M11 | Business Analysis /10 (English & Hinglish) | `fundamentals/simple` |
| M12 | 10-question stock summary | `research/summary` |
| M13 | News with impact rating, categories, price reaction, mood | `news` |
| M14 | Alerts: price above/below, move %, strong news, results | `alerts` |
| M15 | Ticker tape (canvas) | frontend `TickerTape` (in-app; desktop always-on-top window out of scope, see §5) |
| M16 | Light/dark theme, Hinglish/English | frontend |

### market-lab (L)
| ID | Feature | Target |
|---|---|---|
| L1 | Smart Money live tape: all F&O stocks, displacement ranking, sector chips, SMC reads, index expiries | `flow/smartmoney` |
| L2 | Session replay minute-by-minute | `flow/smartmoney/replay` |
| L3 | Sector Map: 20 sectors, horizons, rank trails, themes, climbing, sector & stock views, news pins | `markets/sectors` |
| L4 | Charts with structure/OB/FVG/VWAP/liquidity/trades layers | frontend `Chart` + `analytics/smc/lab` |
| L5 | 39 intraday strategies + backtest engine (8 exits, trend filters, cost model) | `backtest/intraday` |
| L6 | 23 swing strategies × 7 exits backtest + portfolio sim + working-strategy leaderboard | `backtest/swing` |
| L7 | Live strategy trades on charts; swing setup scan (VCP candidate) | `strategies/live` |
| L8 | Index ORB paper journal | `portfolio/paper` |
| L9 | Research note: 7 scores /100, SWOT, industry explainer, macro drivers, peers | `research/note` |
| L10 | Angel live prices (SSE ticks), free/Angel mode switch | `data/providers/angel` |
| L11 | Data store: daily/5m/60m bars for ~520 symbols, classification, history | `data/bars` (Parquet) |

### options-strategy-radar (O)
| ID | Feature | Target |
|---|---|---|
| O1 | Option chain fetch (NSE), expiries, lot sizes | `options/chain` |
| O2 | Market-view detection (PCR, OI walls, IV term structure, trend, event risk) | `options/view` |
| O3 | 12 strategies with strikes, payoff, max P/L, breakevens, POP, Greeks, ranking | `options/strategies` |
| O4 | OI chart with buildup labels | frontend |
| O5 | F&O screener (20 symbols) | `options/screener` (parallelised) |
| O6 | View-flip / event alerts | `alerts` (server-side rule kind) |
| O7 | Paper positions with live P&L | `portfolio/paper` (DB) |
| O8 | Print/PDF export | frontend print view |

### pynecore-strategies (P)
| ID | Feature | Target |
|---|---|---|
| P1 | Catalogue of 449 strategies / 471 indicators / 85 libs (AST metadata: title, inputs, licence, author, TV id, category) | `strategies/pyne/catalog` |
| P2 | Run backtest on any OHLCV (NSE bars from platform store or CCXT) with input overrides, `--security` TFs | `strategies/pyne/runner` (subprocess in the corpus's own uv env) |
| P3 | Trades / stats / plot outputs parsed into results | `backtest/results` |
| P4 | Indicator runs for chart overlays | `strategies/pyne/runner` |

### tredye-noti (T)
| ID | Feature | Target |
|---|---|---|
| T1 | 5-check confluence + strength score + ranking | `flow/orderflow` (port of `flow.js`) |
| T2 | Order block detection, quality, actionable status, reference plan | `analytics/smc/tredye` |
| T3 | Setup score, 3 sort modes, tile data | `flow/orderflow/ranking` |
| T4 | Signal engine (IN_ZONE, APPROACHING_OB, NEW_STRONG_FLOW, FLOW_FLIP) | `alerts/flow_signals` |
| T5 | Alert outcomes + Edge Report | `alerts/outcomes` |
| T6 | OB retest backtest | `backtest/orderblock` |
| T7 | Aggressor tracker, live 1-min tape, tape flow stats | `flow/tape` |
| T8 | Upstox analytics token + OAuth + quotes + candles + WS V3 protobuf depth | `data/providers/upstox` |
| T9 | Tredye orderflow feed (+ cookie login fallback) | `data/sources/tredye` |
| T10 | Order Block terminal UI (funnel, VAP tiles, inspector), Edge report UI | frontend `orderflow` pages |
| T11 | Demo/sample mode | `data/providers/demo` + fixtures |

---

## 3. Proposed architecture

### 3.1 Technology choices
| Layer | Choice | Why |
|---|---|---|
| Backend | **Python 3.12, FastAPI, uvicorn** | 4 of 6 projects are Python; MIT already FastAPI with the cleanest provider abstraction and the largest test suite |
| Numerics | numpy, pandas | used by MIT and market-lab |
| DB | **SQLAlchemy 2 + Alembic on SQLite** (WAL), Postgres-ready via `DATABASE_URL` | MIT and tredye both use SQLite; migrations required |
| Bar store | Parquet files (pyarrow) per symbol/TF | replaces lab's pandas-version-bound pickles |
| Frontend | **React 19 + Vite + TypeScript**, lightweight-charts, one SPA | reuses MIT components; one navigation for every module |
| Real time | One WebSocket `/ws` multiplexing quotes, ticks, alerts, job progress | replaces SSE (lab, tredye) + WS (MIT) |
| Auth | Local user accounts (argon2/bcrypt hashes), JWT access + refresh, roles `admin` / `trader` / `viewer` | the brief requires shared auth & authorization |
| Secrets | OS keyring (Windows Credential Manager) via `keyring` | MIT approach; removes lab's plain-text JSON and tredye's token files |
| Config | `pydantic-settings` + `.env` (non-secret) | one place for all env vars |
| Logging | structlog-style JSON logs + request ids; uniform error envelope | |
| Jobs | in-process job runner (dalal semantics: dedupe, progress, retention) + APScheduler-style periodic tasks | no Redis needed for single-node; interface allows swapping |
| Tests | pytest (backend, incl. ported tredye `node:test` cases), vitest (frontend) | |
| PyneCore | subprocess `uv run pyne run …` in the corpus folder's own venv | keeps licences/corpus in place; isolates heavy deps |
| Packaging | `uv` project; `run.ps1` / `run.sh`; Dockerfile + docker-compose | installable, runnable, deployable |

### 3.2 The Node project
tredye-noti's engine is pure JS with no I/O. **Proposal: port it to Python** (flow, orderblocks, ranking, signals, outcomes, ob-backtest, aggressor, live-path, tape-flow), and port its 56 tests as parity tests driven by the same fixtures. The Upstox protobuf feed uses the official `MarketDataFeedV3.proto` with the `protobuf` package. One runtime, one DB, one auth.

### 3.3 Folder structure
```
unified-trading-platform/
  backend/
    app/
      main.py                 # FastAPI app factory, routers, lifespan
      core/                   # config, logging, errors, security(auth/JWT/roles), secrets(keyring), http client, market_hours, audit, provenance
      db/                     # SQLAlchemy models, session, alembic migrations
      data/
        providers/            # base ABC + angel, kite, upstox, yahoo, demo, registry
        sources/              # nse, screener, niftyindices, mfapi, google_news, et_rss, tredye, kite_mcp
        universe.py  bars.py  candles.py  quotes.py (QuoteHub)
      analytics/              # indicators, resample, smc/{mit,lab,tredye}, mtf, structure, breadth
      markets/                # market today, sectors(map), flows(FII/DII, deals), ipo
      research/               # stock analysis, ideas, timemachine, note, summary, debate
      fundamentals/           # yahoo, screener(scrape+xlsx), xbrl, official, metrics, scoring, simple, redflags, strategies
      news/                   # sources, tagger, impact, mood
      options/                # chain, view, strategies, greeks, screener
      flow/                   # smartmoney(+replay), orderflow(confluence, ranking), tape(aggressor, live path)
      strategies/             # intraday(39), swing(23), live scans, pyne/{catalog,runner}
      backtest/               # engines: intraday, swing, portfolio sim, orderblock; results store
      portfolio/              # holdings, signals, paper trading, journal
      daytrade/               # ORB scan, plan, sizing, risk check, ticket, replay
      risk/                   # charges, limits, risk checks
      mutual_funds/
      alerts/                 # rules, flow signals, outcomes/edge report, delivery
      jobs/                   # runner + scheduler + registered periodic tasks
      api/v1/                 # routers per module
    tests/                    # unit, parity (vs originals), integration, API
    pyproject.toml
  frontend/
    src/
      app/ (layout, router, auth)  components/ (Chart, TickerTape, tables, cards)
      modules/ (dashboard, markets, portfolio, watchlists, research, fundamentals, news, options,
                orderflow, smartmoney, sectors, strategies, backtests, daytrade, mutualfunds, alerts, settings)
  docs/     (ARCHITECTURE, API, DATABASE, CONFIGURATION, SETUP, DEPLOYMENT, TESTING, FEATURE_MAP, INTEGRATION_REPORT, analysis/)
  deploy/   (Dockerfile, docker-compose.yml)
  scripts/  (run.ps1, run.sh, setup data, import legacy data)
```

### 3.4 Navigation (one SPA)
- **Dashboard**: market pulse, alerts, jobs, portfolio snapshot, top flow setups.
- **Markets**: Market Today · Sector Map · Breadth · Big Players · IPOs.
- **Research**: Stock Analysis (tabs: overview, chart+SMC, fundamentals, Business Analysis, research note, news, Bull vs Bear, summary) · Ideas · Time Machine · Screener/Scanner.
- **Trading**: Smart Money tape + replay · Order Flow terminal · Options Radar · Day Trade desk.
- **Strategies**: Library (built-in 39+23 + Pyne catalogue) · Backtests · Live setups · Edge report.
- **Portfolio**: Holdings & signals · Paper positions · Journal · Mutual funds · Watchlists.
- **Alerts**, **Settings** (brokers/data sources, risk limits, users & roles, scheduler, appearance).

### 3.5 Database (core tables)
users, roles, refresh_tokens, audit_log, settings, secrets_index (names only; values in keyring), instruments, watchlists, watchlist_items, candles (cache), fundamentals, official_filings, score_history, news_items, portfolios, holdings, mutual_fund_holdings, paper_positions, day_trades, alert_rules, alert_events, flow_alerts, alert_outcomes, flow_snapshots, backtest_runs, backtest_trades, jobs, scheduled_tasks.

---

## 4. Delivery plan (phased, each phase ends with tests + feature-map update)
1. **Foundation**: project skeleton, config, logging, errors, DB + migrations, auth/roles, keyring secrets, HTTP client, market hours, job runner, WebSocket hub, frontend shell with login/navigation.
2. **Market data**: providers (Yahoo, Demo, Angel, Kite, Upstox), NSE/BSE universe, candles + bar store, QuoteHub, watchlists.
3. **Analytics & markets**: indicators, SMC engines, MTF, scanner, breadth, Market Today, Sector Map, Big Players, IPOs, news.
4. **Research & fundamentals**: stock analysis, all fundamentals importers/scorers, Business Analysis, research note, ideas, Time Machine, summary, debate, mutual funds.
5. **Trading desks**: options radar, Smart Money tape + replay, order-flow engine + signals + edge report, day-trade desk, risk.
6. **Strategies & backtesting**: intraday & swing engines, portfolio sim, OB backtest, Pyne catalogue + runner.
7. **Portfolio & alerts**: holdings & signals, Kite import, paper trading, unified alerts and delivery.
8. **Validation & docs**: parity tests vs originals, live smoke tests, feature map, integration report, setup/deploy docs.

## 5. Proposed exclusions (to confirm)
- macOS-only always-on-top desktop ticker (PyObjC/NSPanel) and the uncompiled Tauri shell: the ticker tape is kept **inside the web app**; a native desktop window is out of scope on Windows.
- PyneSys cloud compilation of new Pine scripts (paid API key); running the existing compiled corpus is in scope.
- Order placement: none of the six projects places orders; the platform stays read-only (tickets are display-only).
