# Phase 6 report: Strategies & backtesting

_Completed 2026-12-13. Status per feature: [FEATURE_MAP.md](../FEATURE_MAP.md)._

## Delivered

### Strategy lab (`backend/app/strategies/lab/`) — market-lab (L4–L7, L11)
- **The lab is market-lab's own code.** 13 modules are copied from `market-lab/lab`: engine, features, strategies, report, analyze, adaptive, gaps, regime, swing, swing_pf, swing_an, swing_live and live. A test compares them with the originals definition by definition. The only differences allowed are listed with their reason:
  - where market-lab globbed its own `data/bars` folder, the copy asks the bar store for symbols;
  - where it read `data/classification.json`, the copy reads the platform's sector file;
  - where it called Yahoo directly for chart trades, the copy goes through the candle service.
- **Bar adapter** (`lab/bars.py`): the lab now reads the platform's Parquet bar store instead of market-lab's pickles.
  - `load` builds the same frame market-lab built from Yahoo: IST index, the 09:15–15:30 session for intraday bars, de-duplicated. It picks the longest stored series across providers and never uses demo data.
  - `download` goes through the candle service, so the active provider is used and Yahoo is the fallback.
  - The bar store also holds series that other pages saved, such as sector indices. So once the lab has downloaded its history, only its own universe (`lab/universe.json`) and its indices count.
- **Jobs** (trader or admin):
  - **Download lab history**: daily (5 years) and 5-minute (60 days) bars, plus 1-hour bars (2 years) if asked, for Nifty 500 + F&O stocks and 16 indices.
  - **Swing backtest**: 23 strategies × 7 exits, the model portfolio against Nifty and an equal-weight universe, stock profile, leaderboard, then today's radar.
  - **Intraday research**: 39 strategies × 3 trend filters × 8 exits on 5-minute and 1-hour bars, then the Strategy Lab summary.
- **Swing radar**: buy-tomorrow signals, forming setups and open positions. It is scanned after a start and once after each close (scheduled task `lab.swing_scan`), following market-lab's `swing_live.run`.
- **Pages**:
  - **Strategy Library → Intraday lab**: verdict, candidate system (stats, equity curve, rules, years), all 39 strategies, and market-lab's written findings, labelled as market-lab's text.
  - **Strategy Library → Swing lab**: system vs Nifty vs equal weight, radar, strategies kept and removed, profile, leaderboard.
  - A lab data card shows coverage and when each piece of research was built.
- **Chart trade layers** (Chart page):
  - The swing system on stock daily charts; the intraday system on 1m–1H charts.
  - Any strategy, trend filter and exit can be chosen.
  - Drawn: entry arrows, exits marked with their R, and the live trade's stop and target.
  - A trade list sits under the chart.
  - With a layer on, the chart loads up to 3000 bars so older trades are in range.

### Order-block retest backtest (`backend/app/flow/ob_backtest.py`) — tredye-noti (T6), ported from Node
- tredye's `ob-backtest.js` and `scripts/backtest-ob.js` in Python. They cover:
  - causal order blocks and their first two retests;
  - wick/body zones × ATR/zone stops, and 1R / 1.5R / 2R targets;
  - first-hit, expectancy, MFE/MAE, 30-minute and end-of-day returns, VWAP side;
  - a random-entry control using tredye's own `mulberry32` RNG;
  - the 13 report tables, the halves split and the baseline.
- tredye printed the report to the console. The platform runs it as a job: symbols (default: the F&O universe), days and cost. The tables show on the Backtests page.

### PyneCore (`backend/app/strategies/pyne.py`) — pynecore-strategies (P1–P4)
- **Catalogue**: 449 strategies and 471 indicators, read in place. Nothing is imported or run to build it.
  - From the compiled script (`ast`): title, inputs with defaults, limits and options, overlay, the Pine libraries used, and `request.security`.
  - From the Pine source: bit-exact/verified, licence, author and Pine version, plus a TradingView link.
  - Indexed once at the first start (about 22 s), with an admin Re-index button.
- **Licences, as stated in each Pine source**: MPL-2.0 451, CC BY-NC-SA 4.0 128, GPL 7, not stated 334. They show per script and can be filtered.
- **Runner**:
  - PyneCore runs in its own runtime (`runtimes/pyne`, PyneCore 6.12.1 with the versions the corpus's `uv.lock` pins).
  - Data: platform candles, written as an NSE symbol (Asia/Kolkata 09:15–15:30, INR, tick 0.05).
  - Options: input overrides, strategy-setting overrides, and extra timeframes when a script calls `request.security`.
  - `pyne run` rewrites a `.toml` next to the script it runs, so each run copies the script into the platform's work folder (`UTP_DATA_DIR/pyne/workdir`). The corpus is never written; a test checks this.
- **Results**: trades (entry/exit pairs), strategy statistics (All/Long/Short) and plot series, with run time and log.
- **Indicator overlays**: any indicator can run on the chart's symbol and timeframe. Its plots are drawn on the price scale, or in a lower pane for indicators that are not overlays.
- **Pages**: Strategy Library → PyneCore library (search, filters, inputs form, run). The **Backtests** page shows every run with summary, trades, statistics, plots and log.

### Database, API, UI
- Migration `0006`:
  - `strategy_catalog`;
  - `backtest_runs`: every run, failures included, with parameters, summary and result.
  - The planned `backtest_trades` table was not needed: a PyneCore run's trades (capped at 5000) are part of its result. The lab's trade logs, millions of rows, stay as files as in market-lab.
- API: `/strategies/lab/*`, `/strategies/runs`, `/strategies/pyne/*`. Jobs: `lab.data`, `lab.swing`, `lab.intraday`, `orderflow.ob_backtest`, `pyne.run` (trader), `pyne.catalog` (admin). See [API.md](../API.md).
- Settings: `UTP_PYNE_PYTHON`, `UTP_PYNE_TIMEOUT`, `UTP_PYNE_CATALOG_ON_START` ([CONFIGURATION.md](../CONFIGURATION.md)). Runtime install: [SETUP.md](../SETUP.md).
- Navigation: Strategy Library and Backtests are live. **Edge Report** opens the Order Flow page on its Edge Report tab, where Phase 5 built it.

### Deliberate differences from the originals
- **market-lab's Windows process pool bug is fixed.** Under Windows' `spawn`, market-lab's workers lost the NIFTY context built in the parent, so every stock ran without index filters (ASSESSMENT §1.2). Each worker now builds that context itself.
- **The intraday research's memory use.** Workers return compact float32 frames instead of lists of dicts: market-lab's way ran out of memory at 4.3 million trades on this 16 GB machine. BLAS threads are capped at 1 per worker; OpenBLAS failed to allocate otherwise. Pool size is min(4, CPUs − 1).
- **The swing job checks for data first.** Without daily NIFTY history, `swing.run_all` crashed with `AttributeError`. It now says to download history first.
- **Order-block backtest data**: tredye used 3-minute bars from its broker. Without a live broker the platform uses Yahoo's 5-minute bars (60 days), and the page says the results are not directly comparable with tredye's. With a live broker, 3-minute bars are used.
- **PyneCore data files.** PyneCore's own converter guesses the timeframe from gaps between bars, and reads NSE hourly bars as 15-minute ones (the session ends with a 15-minute bar). The platform writes the `.ohlcv` with PyneCore's own writer and the period given. No tick grid is stamped in that file: with adjusted Yahoo prices, which are off the 0.05 grid, PyneCore 6.12.1 writes a file it then cannot read. The 0.05 tick still applies through the symbol settings, so fills are on NSE ticks.

## Validation

| Check | Result |
|---|---|
| Backend tests | **174 passed**, 9 skipped (live tests, opt-in) |
| Phase 6 lab parity (`tests/test_parity_phase6_lab.py`) | **15 passed**. 13 module checks: every copied lab module equals market-lab's except the declared patches, and every declared patch is still needed. Adapter and engines: the same candles go to market-lab's real `download`/`save`/`load` (Yahoo answered by a stub) and to the platform bar store. The frames, an intraday engine run (39 × 3 × 8 with the NIFTY context), a swing run, the intraday and index chart trades and the swing chart trades are identical. Also: the lab's universe filter |
| Phase 6 order-block parity (`tests/test_parity_phase6_ob.py`, Node) | **2 passed**. tredye's own JavaScript and the port agree on mulberry32's sequence, the blocks, retest events, `simulate`, the summaries, median and mean, and on the report tables and session split |
| Phase 6 API (`tests/test_phase6_api.py`) | **9 passed**. Covered: lab endpoints before any research; job roles; missing-data errors recorded as runs; run history and delete rights (owner or admin, audited); the order-block job on fake candles (13 tables, run recorded); the catalogue from a temporary corpus (inputs, licence, author, libraries, filters, re-index drops removed scripts); staging (the corpus never written, bad names and settings refused); PyneCore CSV parsing; **a real PyneCore run** of MACD ReLoaded through the job API, with an input override changing the trades and the corpus left unchanged |
| Migration 0006 | upgrade → downgrade → upgrade on a scratch database; `alembic check` finds no drift; applied on the verify server at startup |
| Live smoke (`UTP_LIVE_TESTS=1`) | **8 of 9 passed**, including the new Phase 6 test: order-block backtest on Yahoo 5-minute bars, the lab adapter on Yahoo daily and 5-minute history, and a PyneCore backtest on NIFTY 50. The failure is Phase 3's NSE announcements check: NSE's announcements RSS had no items at 00:08 IST on Sunday (808 bytes, channel header only; the feed resets overnight). Not caused by Phase 6 |
| Frontend | `npm run build` passes (type-check and production build) |
| Full-universe run (verify data, Yahoo) | History: 517 symbols, 1514 series in about 25 min, 21 errors (Yahoo 422 on 1-hour bars for recent listings). **Swing**: 466 stocks, 623,664 trades in 34 s. Model portfolio: CAGR 23.9 %, max drawdown −20.4 %, Sharpe 1.33. Nifty: 9.1 %. Equal-weight universe: 26.6 %. Radar: 29–30 forming, 69 open. **Intraday**: 95 s; 1,381,475 trades (5-minute, 513 stocks) and 2,939,924 (1-hour, 494 stocks); 39 strategies, 17,144 combinations. Candidate index ORB on 1-hour bars: 417 trades, 49.2 % wins, +0.027 R after costs, PF 1.11 |
| Browser walk-through (verify server, real data) | **Intraday lab**: verdict, candidate tiles and curve, 39-strategy table, findings. **Swing lab**: system vs benchmarks chart, radar (forming / open), strategies, profile, leaderboard. **PyneCore**: catalogue 449 / 471 with licences; MACD ReLoaded backtest on NIFTY 50 daily, 47 trades over 1235 bars, then its Backtests page (trades, statistics). **Chart**: NIFTY 5m with the index ORB trades (entry, −1.2R exit); RELIANCE daily with the swing system's trades and the SuperTrend indicator from PyneCore drawn on price. **Backtests**: order-block run on RELIANCE, HDFCBANK, SBIN (60 days): 120 sessions, 1249 retests, 13 tables, +0.069 R first-touch baseline before costs. No console errors |
| Originals unchanged | All six projects checked with `git status`: no changes. No bytecode in the PyneCore corpus (runs set `PYTHONDONTWRITEBYTECODE`) |

### Fixes made during validation
- The PyneCore job failed from the UI (`unexpected keyword argument 'script'`): the job sends `script`, the function took `script_id`. The parameter is now `script`; the API test drives the job the way the UI does.
- The swing radar listed an index ("NIFTY FINANCIAL SERVICES") as a stock. Four sector indices and a BSE stock that other pages had saved were in the lab's symbol list. The lab now keeps its own universe. The swing backtest went from 468 to 466 stocks; the model portfolio is unchanged, and the equal-weight universe moved from 26.1 % to 26.6 %.
- The radar was empty after a restart: market-lab keeps it in memory and scans at start. The scheduled task now does the same.
- Chart trade layers were out of view because the chart loaded only 600 bars; it now loads up to 3000 when a layer is on.
- An index chart showed a "0" volume price line; it is hidden. This was from Phase 2.
- Wording: the intraday table claimed "best filter and exit". It now says what the columns are: daily + intraday trend, the cost/timing fixes and a trailing exit, against "raw" (2R on every signal). The PyneCore licence note no longer claims MPL-2.0 for scripts that state no licence.

## Not done or not validated in Phase 6

- **No market-lab history to import (L11).** market-lab has no `data/` folder on this machine. The lab's history was downloaded fresh through the candle service.
  _Correction (Phase 7):_ market-lab's `data/` folder did exist by the end of Phase 6. It is git-ignored, so `git status` did not show it, and it was created at 22:42 IST on 12 Dec 2026, when market-lab was installed and run outside this work. It holds 1d and 5m bars for 516 symbols, downloaded from the same Yahoo windows. Phase 7 adds the admin job `lab.import`, which reads that folder in place and adds only the bars the store lacks.
- **1-hour history is missing for 21 recent listings**: Yahoo answers HTTP 422 (AADHARHFC, ABDL and others).
- **Order-block backtest on 3-minute bars** (tredye's setting) needs a live broker. Not validated here: no broker account is connected.
- **The lab's trade logs take about 700 MB** in `UTP_DATA_DIR/lab` (trades_60m.pkl 437 MB, trades_5m.pkl 205 MB, swing_trades.pkl 82 MB), as in market-lab.
- **market-lab's findings are fixed text.** They come from market-lab's own run, and one count is computed. The page labels them as market-lab's text; the tables show this platform's numbers.
- **Not every PyneCore script was run.** The corpus has 920 scripts; runs were validated for MACD ReLoaded (strategy), ICT Master Suite (strategy with daily `request.security`, 0 trades on RELIANCE 1h), and the SuperTrend CCI indicator (title "StudyName" in its own source). Scripts that need a symbol other than the chart's through `request.security` get no extra data; only the chart symbol's other timeframes are supplied.
- **PyneSys recompilation** stays excluded, as agreed.
- **The index ORB paper journal (L8)** is Phase 7, as planned. `live.journal` / `paper_tick` are copied but not wired.

## Next: Phase 7 (Portfolio & alerts)

- Holdings and portfolio (dalal), paper trading: options radar paper positions (O7) and market-lab's index ORB paper journal (L8).
- Alerts: MIT alert rules, options view-flip alerts (O6), order-flow desktop notifications.
