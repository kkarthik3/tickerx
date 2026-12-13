# Feature map: original projects → unified platform

Status values:

- **Integrated**: implemented and validated by tests or a browser walk-through.
- **Partial**: part of the feature works; the gap is stated.
- **Planned (Pn)**: scheduled for phase n.
- **Excluded**: will not be integrated; the reason is given.

Nothing is marked Integrated without validation. Feature IDs match [ASSESSMENT.md §2](ASSESSMENT.md).

_Last updated: Phase 14, 2026-12-13._

## Platform foundation (consolidated cross-cutting capabilities)

| Capability | Came from | Platform location | Status |
|---|---|---|---|
| Central configuration (`UTP_*`, `.env`, `--env-file`) | dalal `TRADER_DATA_DIR`, MIT `MIT_*` env, tredye `.env`/config.json, lab `MARKETLAB_PORT` | `core/config.py` | Integrated |
| Structured logging with request ids | (none consistent) | `core/logging.py` | Integrated |
| Uniform error envelope + HTTP statuses | dalal/radar returned HTTP 200 `ok:false`; MIT/tredye ad hoc | `core/errors.py` | Integrated |
| Database + migrations | MIT SQLite + forward migrations; tredye node:sqlite | `db/`, Alembic `0001` | Integrated |
| Multi-user auth, JWT, refresh rotation, login throttling | MIT single bearer token; others localhost/header checks only | `core/security.py`, `/auth/*` | Integrated |
| Roles admin / trader / viewer | (new, required by brief) | `require_role`, nav filtering | Integrated. Phase 8: the role of all 163 endpoints and 22 jobs is checked over HTTP against a reviewed matrix (`tests/test_phase8_rbac.py`, [SECURITY.md](SECURITY.md)); pages above the user's role explain which role they need; walk-through of every page as viewer, trader and admin |
| Credentials in OS keyring, write-only API | MIT keyring; lab plain-text JSON; tredye `.env` + token file | `core/secrets.py`, `/secrets` | Integrated |
| Audit log | dalal `state/audit.log` | `core/audit.py`, `/audit`, UI | Integrated |
| Settings store (global and per user) | dalal config.json, MIT/tredye settings tables | `core/settings_store.py`, `/settings/{scope}`, `/auth/me/preferences` | Integrated |
| Background jobs: dedupe, join, progress, tray (**D18**) | dalal JOBS | `jobs/runner.py`, `/jobs`, sidebar tray | Integrated. Phase 7: per-user jobs (portfolio signals, fund analysis) run for the caller only and their progress and results reach only the caller |
| Scheduled tasks with admin control | lab daemon threads, MIT asyncio loops, tredye setInterval | `jobs/scheduler.py`, `/scheduler` | Integrated |
| Real-time hub (one socket, topics) | lab SSE, tredye SSE, MIT `/ws/quotes` | `realtime/hub.py`, `/ws` | Integrated |
| NSE market clock & holidays | dalal clock, lab market.py, tredye hours.js | `core/market_hours.py`, `market_data/calendar.py`, `/market/clock` | Integrated: NSE holiday-master fetched daily, stored in the DB and reloaded at start (validated live); the 2026 list is only the offline fallback |
| Shared HTTP client (throttle, bounded cache, retry, provenance) | dalal net.py, lab urllib, radar requests, MIT httpx | `core/http.py` | Integrated (used by the NSE client and universe; validated live). Phase 8: 5-second connect timeout (NSE's edge sometimes ignores a new connection; the first option chain after a start took 28–81 s, now 2.5–7.5 s) |
| Encrypted file secrets backend (containers/headless) | (new; tredye kept tokens in plain files) | `core/secrets.py` `_FileBackend`, `UTP_SECRETS_BACKEND=file` | Integrated (unit-tested) |
| Docker image | (new) | `deploy/Dockerfile`, `deploy/docker-compose.yml`, `.dockerignore` | Partial: every build step passes (UI build, `uv sync --frozen`, copies; Phase 8 added the missing `.dockerignore`, without which the host's Windows `.venv` and `node_modules` replaced the Linux ones). **The image was not run**: Docker Desktop's virtual machine on this PC restarts while saving the built image |
| Production settings guard | (new) | `main.check_production_settings` | Integrated: with `UTP_ENV=production`, a JWT secret under 32 characters or the memory secrets backend stops the start (tested) |
| Module lifecycle hooks, subscribe hooks | (new) | `modules.STARTUP/SHUTDOWN`, `Hub.on_subscribe` | Integrated |
| Unified UI shell, navigation, themes, login, setup | each app's own UI | `frontend/` | Integrated. Phase 8: pages load on demand (largest chunk 288 kB, was over 500 kB). Phase 9: design system v2, page transitions, live price flashes, loading placeholders, animations on/off, slide-out menu on narrow screens (browser-checked) |
| Options Tools (Phase 13) | options-strategy-radar Black-Scholes, Greeks, leg pricing and expected move (reused); NSE option chain, contract charts and F&O bhavcopy | `options/tools.py`, `market_data/fobhav.py`, Options Tools page | Integrated: intraday straddle with IV (minute by minute) and 10 sessions at the close; IV smile, term structure and ATM IV history; OI by strike live, recorded intraday (every 3 min while open and in use) and over 10 sessions; strategy builder (8 legs, templates, exact max profit / loss and breakevens, POP, Greeks, payoff at expiry and today), opened from each radar card; builder matches the radar's figures (test and live); browser-checked on live NSE data (intraday recording not yet seen: market closed) |
| Learn (Phase 14) | (new: no original project had lessons) | `learn/catalog.py`, `learn/lessons/*.md`, `/learn`, Learn page, link under every page title | Integrated: 34 original lessons in 7 tracks, each with a short quiz; every navigation page links to at least one lesson and every lesson to real pages (tested); per-user progress and quiz scores; numbers in the lessons checked against the code; browser-checked in light and dark themes and on a phone |
| Spike Radar (Phase 12) | market-lab relative volume and "busy" 1.5×, dalal-street-dashboard `vol20` (ideas); NSE market watch + OI Spurts | `scan/spikes.py`, `scan/daily.py`, Spike Radar page | Integrated: sudden move (5 min), big day, heavy volume (time-of-day profile), breakout (20-day, 52-week), OI jump (15 min, vs yesterday); 30-s sampling while open and in use; events pushed on `scan:spikes`; rules unit-tested at their edges; browser-checked on live NSE data (live intraday spikes not yet seen: market closed) |
| Screeners (Phase 12) | options-strategy-radar lite analysis (unchanged), platform RSI (MIT port), NSE F&O bhavcopy | `scan/screens.py`, Screeners page | Integrated: RSI(14) now and last session with band crosses; IV scan of every F&O stock (trader job, IV ÷ realised, IV percentile after 20 recorded days); futures basis from the official bhavcopy with live overlay for the most active contracts; browser-checked, including a real 216-stock IV scan |
| Pulse (Phase 11) | (new, inspired by tredye.com) | `markets/pulse.py`, Pulse page | Integrated: mood 0–100 from five documented readings (Nifty 500 breadth, Nifty, Sector Map's 20 sectors, India VIX, F&O build-up), each linking to its page; index strip, sector heat map, build-up classes, F&O movers, FII/DII and global cues for context; unit-tested on fixed inputs, browser-checked on live NSE data |
| OI Flow (Phase 11) | options-strategy-radar `build_label` (unchanged) + NSE OI Spurts | `markets/oiflow.py`, OI Flow page | Integrated: build-up class of every F&O stock and index (OI across futures and options, as NSE gives it, against the previous day); map of price vs OI change, class filters, indices, searchable table; class parity with the radar's function tested; browser-checked on live NSE data |
| Command palette (Ctrl K) | (new, inspired by tredye.com) | `app/CommandPalette.tsx`, `app/palette.ts` | Integrated: pages by role, actions, stock search to chart or analysis; unit-tested and browser-checked |

## dalal-street-dashboard

| ID | Feature | Status |
|---|---|---|
| D1 | Market Today | **Integrated**: `markets/today.py`, Market Today page: indices, BSE SENSEX, breadth + valuation, FII/DII, global cues, movers, corporate events (watchlist stocks first), headlines; validated live. NSE parsers identical to dalal (parity test) |
| D2 | NSE+BSE universe & search | **Integrated**: `market_data/universe.py`, All Stocks page; validated live (3,654 NSE, 5,005 BSE, 2,533 on both); output identical to dalal (parity test) |
| D3 | Portfolio with signals | **Integrated**: Holdings page and `/portfolio`: value, cost, today's change, weight and cap bucket at current prices (dalal `api_portfolio`), a per-holding signal job (dalal `holding_signal`, exact copy enforced by the Phase 4 copy test) with the position cap from the Day Trade risk settings. Per user. Browser walk-through on Yahoo prices |
| D4 | Portfolio edit lock + audit log | **Integrated**: dalal's safety switch per user (edits and imports refused with 409 until it is on); lock changes, saves and imports are audited |
| D5 | Kite holdings peek/import, margins (MCP) | Partial: MCP bridge ported with the same read-only allow-list and back-off (`providers/kite_mcp.py`, usable as a quote provider); tested with a fake bridge, **not validated against a live Kite login** (none on this PC). Phase 7: holdings peek and import (with margins cash) on the Holdings page, admin only (one Kite login per machine), behind the edit lock; tested with a fake bridge, **not validated against a live Kite login** |
| D6 | Watchlist | **Integrated**: per-user watchlists; `watchlist.txt` importer (read-only) tested with a sample file; no dalal list exists on this PC |
| D7 | Ideas by size | **Integrated**: `research/stock.py` `ideas` job, Ideas page (large / mid / small = NIFTY 100 / MIDCAP 150 / SMALLCAP 250, paged, "worth watching" triggers); rule score identical to dalal (parity test); validated live (10 mid caps) |
| D8 | Stock Analysis | **Integrated**: `stock` job and Stock Analysis page: quote, rule score with reasons and source links, decision checks, technicals, levels, Screener pros/cons, shareholding (Screener and NSE), bulk/block deals, corporate actions, news and filings, links; analytics identical to dalal (parity test); validated live (TCS). Gap: Screener's peer table endpoint now returns HTTP 405 (upstream; dalal is affected too). NSE peers are shown in the research note instead |
| D9 | Bull vs Bear (claude CLI) | **Integrated, off by default**: same prompt, CLI flags and JSON contract as dalal; trader-only background job; returns 403 `feature_disabled` until an admin sets `UTP_DEBATE_ENABLED=true` **after organisational approval** (it sends public facts to an AI tool). Tested with a fake CLI; not run against the real CLI |
| D10 | Mutual funds | **Integrated**: search, fund analysis (returns, worst fall, keep/review signal, NAV chart), per-user holdings (table `mf_holdings`) and a portfolio check job; `mf.analyse` identical to dalal (parity test); validated live |
| D11 | Time Machine | **Integrated**: lump sum with dividends vs Nifty 50 and Sensex, SIP XIRR, holding-period odds, worst fall, calendar years, outcome fan, dividends; dalal's functions identical (parity test); validated live (INFY) |
| D12 | Day-trade replay | **Integrated** (moved forward from P5; it is part of dalal's Time Machine): history + simulation over 60 days of 5-minute bars, square-off at 15:10; identical to dalal (parity test); validated live. The Day Trade desk's settings still arrive in P5 |
| D13 | Big Players | **Integrated**: FII/DII, today's and historical bulk/block deals (watchlist stocks flagged), per-stock deals + NSE shareholding with QoQ/YoY; validated live. Fixed a dalal bug that counted today's deals twice in a stock's totals. Phase 4: promoters / FIIs / DIIs / retail split from Screener.in with QoQ/YoY (falls back to NSE's promoter/public pattern, labelled), validated live (HDFCBANK, TCS) |
| D14 | IPOs | **Integrated**: open/upcoming issues with NSE live subscription by category, recent mainboard listings vs issue price; validated live |
| D15 | News (tagged) | **Integrated**: watchlist news feed with dalal's tags and current moves, market headlines (ET, Google fallback); validated live; RSS parsing and tagging identical to dalal (parity test) |
| D16 | Day Trade desk | Integrated: clock, ORB scan on watchlists, long plan → sizing (incl. charges) → risk checks + circuit check → order ticket to copy, per-user day log (`day_trades`); dalal's `plan_trade`/`size_trade`/`risk_check` identical (parity test); display only, no orders |
| D17 | Risk settings | Integrated: dalal's defaults and validation ranges, per user on top of admin defaults (`/settings/risk`), edited on the Day Trade page |
| D18 | Background job tray | **Integrated** |
| D19 | Source provenance on every number | **Integrated**: every quote and candle, every market and research page (source name, link and fetch time per block; fundamentals list their sources and data gaps), Smart Money, Order Flow (feed / saved snapshot / signed-in API), Holdings, the backtests' data sources, and (Phase 8) Options Radar, the Day Trade ORB scan and Paper Trading, checked in the browser |

## market-intelligence-terminal

| ID | Feature | Status |
|---|---|---|
| M1 | Provider abstraction & switching | **Integrated**: 6 providers (Upstox, Angel, Kite Connect, Kite MCP, Yahoo, Demo), admin switching on Data Sources; validated live with Yahoo and Demo. Broker adapters are mock-tested only (no broker credentials on this PC) |
| M2 | Candles all TFs + cache | **Integrated**: 1m–1M, Parquet bar store with stored-bar fallback; validated live (Yahoo). Yahoo omits the current day's daily bar until it finalises it (upstream behaviour, same in MIT) |
| M3 | QuoteHub + WebSocket quotes | **Integrated**: one upstream feed, `quotes:<SYM>` topics, stream→poll fallback, slower polling when closed; validated live |
| M4 | Watchlists, custom instruments | **Integrated**: watchlists + read-only importer for MIT's SQLite lists (tested with a sample DB; MIT's DB is not on this PC). Custom instruments are superseded by the full NSE+BSE universe |
| M5 | SMC (no-repaint) | **Integrated**: `analytics/smc.py` (MIT engine unchanged), `/analytics/smc`, chart overlay (OB/FVG boxes, BOS/CHoCH/sweep markers, levels) and analysis panel; output identical to MIT (parity test); validated live |
| M6 | Multi-timeframe trend | **Integrated**: 15m/1h/1d/1w views + weighted combination beside the chart; identical to MIT (parity test); validated live |
| M7 | Scanner | **Integrated**: background job over NIFTY 50 / Next 50 / 100 / Midcap 150 / Smallcap 250 or a watchlist, with reasons and conditions not evaluated; identical scoring to MIT (parity test); validated live (50 stocks). `news_reaction` is evaluated on the News page, as in MIT |
| M8 | Breadth, index contribution | **Integrated**: Breadth & Indices page; breadth and contribution identical to MIT (parity test). Contribution now weights by NSE free-float market cap (MIT always used equal weights); validated live (estimate 206 vs actual 202 points on NIFTY 50) |
| M9 | Fundamentals importers & feeds | **Integrated**: automatic Yahoo fundamentals (with fallbacks for Yahoo's changed revenue/EPS fields and NSE valuation), JSON import, Screener.in xlsx upload + Downloads-folder watcher, NSE/BSE XBRL upload, NSE results-filing feed (15 min), business description; tables `fundamentals`, `official_filings`; importers identical to MIT (parity test); validated live (TCS, HDFCBANK) |
| M10 | Fundamental score, red flags, strategy fits | **Integrated**: score /100 with admin-editable weights (settings scope `research`), sector rule sets, red flags, 7 strategy fits, metric table, quality-only and stored score history (table `score_history`); identical to MIT (parity test); validated live |
| M11 | Business Analysis /10 (EN/Hinglish) | **Integrated**: 8 area cards, verdict, warnings and suitability in English and Hinglish; identical to MIT (parity test); validated live |
| M12 | Stock summary | **Integrated**: 10-question summary (EN/Hinglish) with fact / calculated / interpretation labels and sources; identical to MIT except a fixed MIT crash (news items carry `impact`, MIT read `tone`); validated live |
| M13 | News impact & mood | **Integrated**: per-stock news from stored NSE announcements (5-minute poller, table `news_items`), Google News and admin-authorised RSS feeds; impact, category, de-duplication, 5-minute price reaction, mood; identical to MIT (parity test); validated live |
| M14 | Alerts | **Integrated**: price above/below, move % today, strong news and new results rules with MIT's texts (parity test runs MIT's own `alerts.py`). Checked on the server with no window open (quote listener plus a 30-second task for symbols no window watches; news every 5 minutes; results from the NSE filings poll). Delivered per user over the `alerts` WebSocket topic: header bell, pop-up, optional desktop notification. Change from MIT: a repeating price rule fires once per crossing instead of on every quote |
| M15 | Ticker tape | **Integrated** in-app (validated live) · native macOS always-on-top window **Excluded** (Mac-only PyObjC; uncompiled Tauri shell) |
| M16 | Light/dark theme, Hinglish | **Integrated**: light/dark; Hinglish for Business Analysis and the summary (validated live) |

## market-lab

| ID | Feature | Status |
|---|---|---|
| L1 | Smart Money live tape | Integrated (Phase 11: index change now from the last daily close, fixing Yahoo's one-session-stale previous close for indices, a market-lab issue): F&O tape from Yahoo spark + NSE market-watch, displacement ranking, sectors, structure/OB/FVG reads, PDH/PDL sweeps, index expiries; live broker quotes overlay the prices. Angel tick-built closes (market-lab `_angel_closes`) not ported: the platform quote hub supplies live prices instead |
| L2 | Session replay | Integrated: minute-by-minute replay of saved sessions from the bar store; bars saved each evening after 16:00 IST or on demand (job); frames identical to market-lab (parity test) |
| L3 | Sector Map | **Integrated**: 20 sectors × today/week/month/3 months, sector view (industries, breadth inside, rank history, movers, relative chart, headlines), stock view (peers, vs sector vs Nifty); member rules, statistics and news tags identical to market-lab (parity test); validated live with the full Nifty 500 build (492 classified, 514 histories, ~70 s). Fixed: symbols with `&` failed classification; headline "sector since" counted the day's move twice after the close (both also in market-lab). Not ported: the 5-second Yahoo spark poll (NSE market-watch every 15 s covers it) and the session replay of sector snapshots (snapshots are recorded; replay UI with L2 in P5) |
| L4 | Charts with SMC/trade layers | **Integrated**: market-lab's session read (bias, BOS/CHoCH, OB/FVG, PDH/PDL/PDC, opening range, VWAP, buyers %, the day's events) as a chart overlay and panel (P3), and strategy trade layers (P6): entry arrows, exits marked with their R, the live trade's stop and target, a trade list; swing system on stock daily charts, intraday system on 1m–1H, any strategy / trend filter / exit; chart trades identical to market-lab (parity test); validated in the browser (NIFTY 5m, RELIANCE 1d) |
| L5 | 39 intraday strategies + engine | **Integrated**: `engine`, `features`, `strategies`, `report` and the research modules copied from market-lab (only the declared patches differ, AST test); 39 strategies × 3 trend filters × 8 exits on 5-minute and 1-hour bars as a job (4 processes, ~95 s for 513 + 494 stocks, 4.3 million trades); per-symbol trades identical to market-lab on the same candles (parity test); Strategy Lab page (verdict, candidate, all 39 strategies, findings). Fixed: market-lab's Windows process pool lost the NIFTY context in its workers (ASSESSMENT §1.2) |
| L6 | 23 swing strategies + portfolio sim | **Integrated**: `swing`, `swing_pf`, `swing_an`, `swing_live` (declared patches only); 23 strategies × 7 exits on 5 years of daily bars for 466 stocks (~34 s), model portfolio vs Nifty and the equal-weight universe, stock profile, leaderboard; Swing Lab page; swing trades identical to market-lab (parity test) |
| L7 | Live strategy trades / swing scan | **Integrated**: chart trades on fresh candles (`live.chart_trades`, the candle service replacing the direct Yahoo call) and the swing radar (buy tomorrow, forming, open positions), scanned after a start and once after each close (`lab.swing_scan`, market-lab's `swing_live.run`); validated (30 forming, 69 open) |
| L8 | Index ORB paper journal | **Integrated**: market-lab's `paper_tick` runs every minute from 09:15 to 15:35 IST on NSE trading days (market-lab ran it on every weekday, holidays included) and the daily 5m/1h/1d extension after 16:00; journal tab on Paper Trading with win rate and R totals |
| L9 | Research note | **Integrated**: `research/note.py` (market-lab's `build` spliced verbatim): plain-English summary, 7 weighted scores, SWOT, economy drivers, NSE quarterly results, sector strength and NSE peers; 12-hour cache; identical to market-lab (parity test); validated live (TCS 68/100). Gap: Wikipedia refuses the platform's HTTP client (403), so the Wikipedia blurb is omitted |
| L10 | Angel live prices | Partial: Angel One SmartAPI provider (login/TOTP, quotes, candles, SmartStream ticks) ported; TOTP and tick decoding identical to MIT (parity test); **not validated against a live Angel account** |
| L11 | Bar store | **Integrated**: Parquet bar store; the lab reads it through `strategies/lab/bars.py` (frames identical to market-lab's Yahoo frames, parity test) and fills it with a download job (517 symbols, 1514 series, ~25 min). market-lab history import (Phase 7): market-lab's `data/bars` (created 12 Dec 2026 when market-lab was run outside this work; 1d and 5m, 516 symbols each) is read in place by the admin job `lab.import`, which adds only bars the store lacks (validated on the real folder: 1,032 files, 0 errors, folder unchanged). 21 recent listings have no 1-hour history (Yahoo answers 422) |

## options-strategy-radar

| ID | Feature | Status |
|---|---|---|
| O1 | Option chain | Integrated: NSE option-chain-v3 + contract info through the platform NSE client (Phase 12: symbols escaped, so M&M and GVT&D work); BSE-only symbols (SENSEX, BANKEX) refused with a reason |
| O2 | Market-view detection | Integrated: PCR, OI walls, IV term structure, expected move, EMA/RSI trend, confidence; identical to the original (parity test) |
| O3 | 12 strategies, payoff, Greeks, POP, ranking | Integrated, with fixes (Phase 13: exchange lot size from NSE's F&O bhavcopy when on disk; the table said NIFTY 75, NSE says 65): 2nd resistance (min→max), empty strike filter no longer crashes, protective put priced as stock + put, payoff charts include the stock leg; lot sizes from the original's table with `lot_source` (NSE's lot endpoint returns 404) |
| O4 | OI chart with buildup | Integrated |
| O5 | F&O screener | Integrated (job, 5-minute cache) |
| O6 | View-flip alerts | **Integrated**: "Alert on view change" on the radar makes a server-side rule, checked every 2 minutes while NSE trades, with the radar's texts (parity test runs `maybeAlert` from the radar's page with Node). SENSEX/BANKEX refused (no NSE chain) |
| O7 | Paper positions | **Integrated**: "＋ Track" on a strategy card keeps it server-side per user (was browser localStorage); Paper Trading lists open positions at live mid prices (stock leg included) and closed ones with P&L at close. Browser walk-through on the live NSE chain |
| O8 | Print/PDF export | Integrated: Print button with a print stylesheet (browser print → PDF) |

## pynecore-strategies

| ID | Feature | Status |
|---|---|---|
| P1 | Catalogue with metadata & licences | **Integrated**: 449 strategies + 471 indicators read in place with `ast` (title, inputs with defaults/limits/options, overlay, Pine libraries, `request.security`) and the Pine source (bit-exact/verified, licence, author, Pine version), TradingView link; table `strategy_catalog`, indexed at first start (~22 s); search and filters on the PyneCore page. Licences: 451 MPL-2.0, 128 CC BY-NC-SA 4.0, 7 GPL, 334 not stated in the source |
| P2 | Backtest runner on platform data | **Integrated**: `pyne run` in a separate runtime pinned to the corpus's `uv.lock` (`runtimes/pyne`, PyneCore 6.12.1) on platform candles written as NSE data (Asia/Kolkata session, INR, tick 0.05), input and strategy-setting overrides, extra timeframes for `request.security`; scripts are staged into the platform's work folder (the corpus is never written, tested); validated (MACD ReLoaded on NIFTY 50 / RELIANCE, ICT Master Suite with daily security data) |
| P3 | Results parsing | **Integrated**: trade list (entry/exit pairs), strategy statistics (All/Long/Short) and plot series parsed from PyneCore's CSVs; runs kept in `backtest_runs`; Backtests page (summary, trades, statistics, plots, log) |
| P4 | Indicator overlays | **Integrated**: any indicator run on the chart's symbol and timeframe, its plots drawn on the price scale (overlay scripts) or in a lower pane; validated in the browser (SuperTrend on RELIANCE 1d) |
| – | Recompiling Pine via PyneSys cloud | **Excluded**: needs a paid PyneSys API key; the compiled corpus is used as is |

## tredye-noti

| ID | Feature | Status |
|---|---|---|
| T1 | Confluence & strength ranking | Integrated: `app/flow/confluence.py`, identical to tredye `flow.js` on generated universes (Node parity test) |
| T2 | Order blocks & actionable status | Integrated: `app/flow/orderblocks.py`, identical to `orderblocks.js` (Node parity test) |
| T3 | Setup score & sort modes | Integrated: `app/flow/ranking.py`, funnel payload, setup score and the three sorts identical to `orderblock-ranking.js` (Node parity test) |
| T4 | Signal engine | Integrated: IN_ZONE / APPROACHING_OB / NEW_STRONG_FLOW / FLOW_FLIP with cooldowns, identical texts (Node parity test); alerts stored in `flow_alerts` and pushed on the `orderflow:alert` WebSocket topic. Reminders and tracker verdicts are not ported: tredye-noti never calls them. Desktop notifications (Phase 7): order-flow alerts as pop-ups and, if allowed, browser desktop notifications, opt-in on the Alerts page |
| T5 | Outcomes & Edge Report | Integrated: outcome tracking and report identical to `outcomes.js` (Node parity test); tables `flow_alert_outcomes`, `flow_snapshots` |
| T6 | OB retest backtest | **Integrated**: `flow/ob_backtest.py` (tredye `ob-backtest.js` + `scripts/backtest-ob.js`): causal blocks, first two retests, 3 stop variants × 3 targets, random-entry control (tredye's mulberry32), 13 report tables, halves split; identical to tredye (Node parity test); job and Backtests page; runs kept. Gap: without a live broker it uses Yahoo 5-minute bars (60 days) instead of tredye's 3-minute bars, so results are not directly comparable (stated on the page) |
| T7 | Aggressor / live tape / tape flow | Integrated (engine identical to tredye, Node parity test): 1-minute tape seeded from the broker's intraday candles and fed by quote-hub ticks, saved per day. **Not validated against a live broker feed** (no broker account connected here; the market was closed) |
| T8 | Upstox auth, quotes, candles, WS V3 | Partial: token paste + daily OAuth, extended-token fallback, quotes, v3 candles and the V3 protobuf feed ported (dependency-free decoder); mock-tested, JWT parsing identical to tredye (parity test); **not validated against a live Upstox account** |
| T9 | Tredye orderflow feed | Partial: the public feed (`data.tredye.com`) returns HTTP 404, so the desk runs on tredye-noti's last saved snapshot (read in place, 218 stocks, alerts paused as stale); the signed-in API path (admin-stored `tredye_*` secrets) is ported but **not validated** (no credentials) |
| T10 | Order Block terminal & Edge UI | Integrated: Order Flow page (desk, alerts, universe, funnel with lanes and setup score, stock chart with OB zones, Edge Report, settings). Phase 10: **Live view** is tredye-noti's own animated order-block view (its code byte-identical, test-checked; assembled at `/orderflow-view/` with a platform data feed), following the platform's theme and Animations setting; browser-checked on desktop and phone |
| T10b | Order blocks: Tredye / market-lab / Both, and agreement (Phase 10) | (new) | `flow/lab_blocks.py`, `flow/ui/platform-overlay.js`, Order Flow page | Integrated: market-lab's detector (unchanged port) on the same 5-minute candles; switch for whose block the charts draw, a dashed LAB box in Both, ✓ AGREE tag, "Both agree only" filter, Blocks column in the Funnel tab; parity with the original market-lab code and with Tredye's level geometry tested; setup score, ranking and alerts stay Tredye's. Real charts need a live broker feed, as in tredye-noti |
| T11 | Demo/sample mode | Integrated: synthetic Demo provider (P2) and tredye's sample fixture (Demo button; demo alerts are never outcome-tracked) |

## Excluded across all projects

| Item | Reason |
|---|---|
| Live order placement | None of the originals place orders; all tickets are display-only. Kept read-only by decision (2026-12-12) |
| macOS native ticker window (PyObjC), Tauri shell, py2app/LaunchAgent | Mac-only or never compiled; the target machine is Windows. The ticker is provided inside the web app |
| PyneSys cloud recompilation | Paid API key, not part of runtime functionality |
