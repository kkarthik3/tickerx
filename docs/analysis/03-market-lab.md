# Analysis: market-lab

Source: `D:/Projects/Trading/market-lab` (read-only reference). No tests, no CI, never installed in this copy (no `data/`).

## Stack
- Python 3.10+ stdlib `ThreadingHTTPServer` (`app.py`), 127.0.0.1:8810 (`MARKETLAB_PORT`). Deps: numpy, pandas, tzdata, websocket-client.
- Frontend: plain HTML + lightweight-charts 4.2.0 (CDN). `web/index.html` shell mounts `smart.html`, `sector.html`, `lab.html` into shadow DOMs.
- `boot()` daemon threads: `sx.live.run` (sector tape), `sm.feed.run` (smart-money tape), `lab.live.run` (paper journal + evening history top-up), `lab.swing_live.run` (swing scan after 16:00), `lab.angel.run` (Angel WebSocket, ≤990 symbols), hourly classification/history rebuild, 10-min news warm-up.
- `install.*` → venv, pip, `python -m lab.setup` (Yahoo downloads 1d/5m[/60m], NSE classification, swing backtest → `swing_trades.pkl`, `swing_summary.json`; `--intraday` adds intraday backtests + `lab_summary.json`).

## Routes (all JSON, errors → 500 `{error}`)
Smart Money: `GET /api/sm/live?paths=`, `/api/sm/chart?sym&tf`, `/api/sm/quote?sym`, `/api/sm/replay/dates`, `/api/sm/replay?date&m`.
Live prices: `GET /api/rt/status`, `GET /api/rt/stream` (SSE, 250 ms tick deltas), `POST /api/rt/keys`, `/api/rt/mode`, `/api/rt/forget` (local-origin + `X-Requested-With: marketlab` guard).
Research/Lab: `GET /api/research?sym&fresh`, `/api/lab/trades?sym&tf&strat&trend&exit`, `/api/lab/swing`, `/api/lab/summary`, `/api/lab/journal`.
Sector Map: `GET /api/status`, `/api/horizon?range=today|w1|m1|m3`, `/api/sector?name&range`, `/api/stock?sym`, `/api/search?q`, `/api/chart?sym&tf`, `/api/tick?syms`.

## Modules
- `lab/bars.py` Yahoo v8 downloader (16 indices + Nifty 500 + F&O; 5m 60d, 60m 730d, 1d 5y), pickles merged to grow history, 429 back-off.
- `lab/features.py` no-look-ahead intraday features (ATR, EMAs, VWAP, RSI14/2, MACD, BB/KC squeeze, Supertrend, ADX, Donchian, HA, opening ranges, PDH/PDL, CPR, gap, daily context, RVOL, candle patterns, swings, index context/RS). `mirror()` for shorts.
- `lab/strategies.py` **39 intraday strategies** (ORB 15/30, gap&go, opening drive, PDH, CPR, R1, Donchian, Keltner, BB squeeze, NR7+ORB, bull flag, inside bar, afternoon HOD, VWAP pullback/reclaim, EMA 9/21, EMA20 pullback, Supertrend, MACD, RSI pullback, RSI2 dip, ADX, HA, VWAP+EMA+RSI, ORB+VWAP+RVOL, RS pullback, engulfing, hammer, 3 soldiers, morning star, marubozu, PDL sweep, OR-low sweep, BOS, order block, FVG retest, BOS 50% pullback, double bottom).
- `lab/engine.py` intraday backtester: entry next bar open, window to 14:30, exit by 15:15, 1 trade/day/combo, trend filters D/I/DI/DIX, exits rr1/rr15/rr2/rr3/eod/be2/scale/trail, MFE; Zerodha-style cost model (MIS stocks ≈0.094% RT, index futures ≈0.079%). Multiprocessing (Windows spawn bug: index context lost in workers).
- `lab/analyze.py`, `adaptive.py`, `panel.py`, `gaps.py`, `regime.py` offline research. `lab/report.py` builds lab summary (candidate: Index ORB 15m, trend I, rr3).
- `lab/live.py` `chart_trades()` live strategy trades on charts; paper journal (indices, every 60 s) → `paper_journal.json`; evening bar top-up.
- `lab/swing.py` **23 daily swing strategies** (20d/55d breakout, 52w high+vol, EMA20/SMA50 pullback, RSI2, 3 down days, lower BB, squeeze, NR7, inside day, bull flag, EMA/SMA cross, golden cross, MACD, Supertrend, ADX dip, engulfing, hammer, pocket pivot, gap&go, VCP, RS leader) × 7 exits (trail3, ema20, rr2_20, rr3_40, time5, time10, mr5); delivery costs ≈0.33% RT.
- `lab/swing_an.py`, `swing_pf.py` portfolio simulation (₹10 L, 10 slots, CAGR/maxDD/Sharpe), `swing_live.py` live VCP system scan + summary.
- `lab/research.py` company note: NSE quote, 8 quarters filings, balance ratios, Wikipedia, macro, peers, sector strength, technicals → 7 weighted scores /100 + grade + SWOT.
- `lab/industries.py` ~140 basic-industry explainers + macro drivers + margin norms.
- `lab/angel.py` Angel SmartAPI: plain-text `data/settings.json` keys (api_key, client_code, mpin, totp_secret), hand-rolled TOTP, loginByPassword, scrip master token map, SmartStream WebSocket (binary LE parse), tick HUB + minute bars, reconnect back-off.
- `sm/feed.py` live smart-money tape for all F&O stocks (displacement = from-open ÷ 20d ADR%), sector chips, SMC reads, index expiry calc. `sm/replay.py` minute-by-minute session replay from saved bars.
- `sm/smc.py`, `sm/structure.py`, `sm/market.py` **byte-identical** to `sx/` copies → one shared module.
- `sx/universe.py` 20 sectors, NSE classification, 1-year history. `sx/live.py` sector polling + 5-min snapshots. `sx/news.py` Google News RSS tagging.

## Data (no DB; `data/`)
`bars/{1d,5m,60m}/*.pkl`, `history/<date>.pkl`, `classification.json`, `days/<date>.json`, `holidays.json`, `angel/tokens.json`, `settings.json`, `research/<SYM>.json`, `swing_*`, `trades_*`, `lab_summary.json`, `paper_journal.json`.

## Known issues
Duplicated sm/sx modules and modal JS; two independent Yahoo spark pollers; Windows multiprocessing bug; VCP docstring 1.8 vs code 3.6 ATR; candidate risk rules not implemented; plain-text Angel credentials; unbounded caches; pickles tied to pandas version; survivorship bias.
