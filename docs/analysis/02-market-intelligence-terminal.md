# Analysis: market-intelligence-terminal

Source: `D:/Projects/Trading/market-intelligence-terminal` (read-only reference). Backend ≈4.6k lines Python, frontend ≈2.9k TS/TSX, Rust shell 314 lines (never compiled).

## Stack
- Backend: FastAPI + uvicorn, numpy, httpx, keyring, feedparser, python-dotenv, defusedxml, openpyxl, pytest. Python 3.11+. Port 8765 (`python -m app`); macOS native runner `desktop_app.py` (PyObjC NSPanel ticker + popup, port 8766).
- Frontend: React 19 + Vite + TypeScript, lightweight-charts v5. Entry pages: full terminal (`App.tsx`), canvas ticker tape, stock popup.
- Tauri 2 shell (uncompiled, missing icons/binaries). CI: pytest on 3.12 + `npm run build`.
- Auth: random bearer token on every REST route; WebSocket auth via subprotocol `token.<tok>`.

## Routes
Core: `GET /api/status`, `/api/universe`, `/api/search?q&all_nse`, `POST /api/universe/custom`, `GET /api/quotes?symbols`, `/api/candles/{symbol}?tf&bars` (provider → Yahoo → SQLite cache), `GET|PUT /api/watchlists`, `DELETE /api/watchlists/{id}`, `WS /ws/quotes`.
Provider: `GET /api/provider`, `POST /api/provider/credentials`, `DELETE /api/provider/credentials/{id}`, `PUT /api/provider`.
Analytics: `/api/smc/{sym}`, `/api/mtf/{sym}`, `/api/scanner`, `/api/breadth`, `/api/index/{sym}`, `/api/fundamentals/{sym}`, `POST /api/fundamentals/import`, `GET|PUT /api/settings/score-weights`, `/api/news?symbol`, `/api/summary/{sym}?lang`, `POST /api/fundamentals/{sym}/xbrl`, `PUT .../description`, `GET|DELETE .../official`, `GET /api/official/feed`, `POST /api/official/feed/check`, `POST /api/fundamentals/{sym}/screener` (xlsx), `GET /api/screener/watch`, `GET|POST /api/alerts`, `DELETE /api/alerts/{id}`.
Background: NSE announcements news loop (5 min), NSE XBRL feed watcher (15 min), Downloads Screener-xlsx watcher (10 s), news alert loop (5 min), QuoteHub.

## Providers (best abstraction of the six projects)
- `MarketDataProvider` ABC: `candles()`, `quotes()`, `stream()`, optional `ticks()`, `search()`; `Candles` (numpy arrays + source/mode/adjusted) and `Quote` (freshness/stale) dataclasses; TIMEFRAMES 1m…1M.
- Angel One SmartAPI (TOTP, loginByPassword, scrip master, historical getCandleData with 0.45 s spacing, FULL quotes, SmartStream WS binary parse), Kite Connect (api key + daily access token, REST polling), Yahoo (delayed, chart + spark), Demo (seeded random walk).
- Registry with credential field metadata; keyring service `market-intelligence-terminal`; switching provider test-quotes NIFTY 50 first.
- QuoteHub: one upstream for the union of client symbols, per-client bounded queues, stream→poll fallback, listeners for alerts.

## Analytics
- Causal indicators (SMA, EMA, RMA, ATR, RSI, ROC), session-anchored resampling.
- SMC (no-repaint): fractal swings (3/3), BOS/CHoCH on close, OB with displacement ≥1 ATR within 10 bars, FVG ≥0.1 ATR, sweeps, equal highs/lows, premium/discount, S/R clusters.
- MTF: per-TF score 0.5·structure + 0.3·EMA alignment + 0.2·momentum; weights 15m .15, 1h .20, 1d .35, 1w .30; conflict detection.
- Scanner: weighted conditions (unusual volume, breakout/breakdown, fresh OB proximity, sweep, MTF alignment, relative strength/weakness, news reaction).
- Breadth (A/D, near 52w high/low, leaders), index contribution (equal weights).

## Fundamentals
Precedence: official XBRL > user import (JSON / Screener xlsx) > Yahoo auto-fetch. Metrics (margins, ROE, ROCE, D/E, coverage, FCF, CFO/PAT, working-capital days, CAGRs). Scoring /100 with six weighted components (industrial vs financials rule sets), red flags, strategy fits (Coffee Can, Value, Growth, Quality, Dividend, GARP, Momentum), plain-language Business Analysis /10 (English + Hinglish), score history.

## News & alerts
NSE announcements RSS + Google News + optional authorised feeds; Jaccard dedupe; regex impact rating (±3 levels), categories, price reaction from 5-min candles, recency-weighted mood. Alerts: price_above, price_below, move_pct, news_strong, results → WebSocket + macOS notification.

## Persistence
SQLite `~/.market-terminal/cache.sqlite3` with forward-only migrations: candles, watchlists, watchlist_items, fundamentals, score_history, news, settings (provider, custom instruments, weights, official filings, alerts, feed state).

## Tests
≈92 pytest tests (alerts, analytics incl. no-repaint, API, fundamentals/news, Kite adapter, providers incl. TOTP vector & Angel WS parse, quote hub, Screener import, XBRL incl. entity attacks, Yahoo fundamentals).

## Mac-only (not portable to the Windows target)
`desktop_app.py` (PyObjC panels, osascript notifications, LaunchAgent), `.app` launcher, py2app build, install.sh.

## Known issues
Empty holiday file; unverified Nifty 50 snapshot; equal-weight index contribution; scanner `news_reaction` never evaluated; `summary.py` expects news `tone` (KeyError risk); `/api/quotes` doesn't catch ProviderError; Tauri shell never built.
