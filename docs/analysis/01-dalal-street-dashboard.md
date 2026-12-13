# Analysis: dalal-street-dashboard ("India Trader dashboard")

Source: `D:/Projects/Trading/dalal-street-dashboard` (read-only reference). No tests in repo (README mentions 43 offline tests, git-ignored/absent).

## Stack
- Python 3.9+ stdlib only. `app/server.py` (`ThreadingHTTPServer`), `app/core/*.py`, single-file SPA `app/index.html` (hand-made SVG charts).
- 127.0.0.1:8766 (tries 8766–8775). `TRADER_DATA_DIR` overrides data dir (`<repo>/trader`).
- Optional: `npx -y mcp-remote https://mcp.kite.trade/mcp` (Kite MCP, read-only allow-list), `claude -p --tools=` CLI for Bull vs Bear.
- Security: Host allow-list, POST requires `X-Dashboard: 1`. Responses `{ok,data|error}`.

## Routes
`GET /`, `/api/ping`. `POST /api/<name>` for: state, config, watchlist, portfolio(deep), portfolio_save, kite_status, kite_peek, kite_import, market, universe, stock, ideas, players, ipo, news, mf_search, mf_analyse, mf_save, mf_portfolio, timemachine (hold | day replay), orb, daytrade_plan, daytrade_log, debate, quotes, job.
Job-capable: portfolio, market, universe, stock, ideas, players, ipo, news, mf_portfolio, timemachine, orb, debate.

## Core modules
- `net.py` urllib fetch with per-host throttles (NSE 0.35 s, Screener 1.2 s, Yahoo 0.25–0.5 s…), URL-keyed TTL cache, 429/503 retry, `src()` provenance records.
- `nse.py` quote (GetQuoteApi), renames, market status, allIndices (16 wanted incl. VIX), movers, holidays, FII/DII, deals today/history, event calendar, corporate actions, announcements, shareholding, IPOs + subscription, niftyindices constituent CSVs.
- `prices.py` Yahoo v8 chart (query2→query1, `.NS`→`.BO`), long history (20y, adjusted), Screener price chart fallback, intraday 5m, sessions, global cues (^GSPC, ^IXIC, ^N225, ^HSI, INR=X, BZ=F, GC=F, ^TNX).
- `screener.py` company page parse (ratios, 8 quarters, growth tables, shareholding, pros/cons, 12-year P&L/BS/CF/ratios), `derive()` (EPS TTM, PE, EY, PB, interest cover, D/E, CAGRs 3/5/10y, PEG, FCF, cash conversion, Piotroski-style checks), search, peers, 5y P/E history.
- `universe.py` all NSE+BSE equities from Kite public instrument dumps + NSE EQUITY_L/SME lists, NSE↔BSE matching, ETF flagging, lookup by ISIN/BSE code/symbol, search scoring, daily disk cache.
- `kite.py` long-lived MCP stdio bridge (JSON-RPC), read-only allow-list (holdings, positions, margins, profile, quote, ltp, ohlc, search, historical, mf holdings, session status), 300 s back-off, batched quotes.
- `mf.py` mfapi.in search/history/analysis (returns 1m–10y, CAGR, max DD, rolling 1y negative %, Review signal, Direct vs Regular).
- `news.py` Google News RSS (en-IN), ET Markets RSS, NSE filings; regex tags (results, dividend, deal, rating, regulatory, promoter, ipo, macro).
- `analytics.py` indicators (SMA, Wilder RSI, ATR incl. close-only proxy, EMA, MACD, Bollinger %B, beta), `technicals()`, long-term score, decision summary, holding signal, Zerodha charges, ORB, trade plan, sizing, risk check, Time Machine helpers, intraday Monte-Carlo replay.

## Business rules (preserve verbatim)
- **Long-term score** rules (good/bad/points): ROCE ≥15/<10/12; ROE ≥15/<10/10; Sales 5y CAGR ≥12/<5/10; Profit 5y CAGR ≥12/<5/12; D/E ≤0.5/>1.5/10; latest-quarter profit YoY ≥10%/<−10%/10; PE÷sector PE ≤0.9/>1.5/8; promoter change 4q ≥0/fall/6; FII+DII 4q >+0.5/<−0.5/6; interest cover ≥4/<1.5/6; cash conversion ≥0.8/<0.5/8; PEG ≤1.2/>2.5/6; above 200 DMA/8. Score = clamp(round(50+50·got/max),0,100); verdict <4 rules "Not enough data", ≥70 Strong candidate, ≥55 Worth a closer look, ≥40 Mixed, else Weak.
- **Ideas watch**: score ≥55 and (20d breakout or RSI<40 or ≥15% off high).
- **Decision summary**: Valuation, Quality, Growth, Financial health, Price trend (good/mixed/weak rules as in source).
- **Holding signal**: weight > max_position_pct → Trim; RSI≥75 & gain>25% → Book partial profit; below 200 DMA and (score<40 or 6m<−20%) → Review/consider exit; score≥65 & ≥15% off high → Add on dips; else Hold. `review_below = max(price−3·ATR, 0.97·SMA200)`.
- **Zerodha charges**: MIS brokerage min(₹20,0.03%), STT 0.025% sell, stamp 0.003% buy; CNC brokerage 0, STT 0.1% both, stamp 0.015% buy; exchange 0.00297%, SEBI 0.0001%, GST 18%.
- **ORB**: first `minutes/5` 5-min bars; trigger = first later close > OR high.
- **Plan/size/risk**: long only; target = entry + R·target_r (tick 0.05); qty = min(max_loss/risk, max_order/entry, cash·(1−buffer)·lev/entry, CNC cap budget·max_pos/entry), reduced until loss incl. charges ≤ max_loss. Risk check: market open, entry window, qty>0, loss ≤1.05·limit, R:R ≥ min, daily loss limit, max trades/day, blocked list, target ≤ upper circuit. Ticket is display-only.
- **Time Machine**: lump sum + SIP (XIRR bisection), period returns, calendar returns, drawdowns, hold odds, block-bootstrap fan (3000 paths, seed 7), dividends, verdict by win%.
- **Day replay**: 10,000-path Monte Carlo by time-of-day slot + historical rerun; verdict by avg R.

## Background jobs
In-memory `JOBS`, 4 workers, dedupe by `name+json(body)` (join running, reuse <20 s finished), progress reporting, purge after 1 h; client polls 700 ms → 1500 ms; sidebar "Running in background" tray.

## Persistence (`trader/`)
`config.json` (risk limits & flags, defaults: budget 5 L, buffer 10%, max pos 15%, max order 1 L, max loss/trade 1000, daily 3000, 3 trades/day, R:R 1.5, entries 09:30–14:45, flat by 15:10), `portfolio.json`, `watchlist.txt`, `mutual_funds.json`, `state/day_trades.json`, `state/audit.log`, `cache/universe.json`. Portfolio-edit lock gates portfolio_save, kite_import, mf_save.

## Frontend pages
Market Today, My Portfolio, Watchlist, All Stocks, Ideas by Size, Stock Analysis, Bull vs Bear, Mutual Funds, Time Machine, Big Players, IPOs, News, Day Trade, Settings. Each number carries a source link.

## Known issues
No NSE cookie warm-up; Kite historical not permitted; 2026-only holiday fallback; unbounded caches; `day_trades.json` never pruned; long-only plans; dead code (hold_simulation, kite.positions/historical/search).
