# Phase 2 report: Market data

Date: 2026-12-12. Scope from [ASSESSMENT.md §4](../ASSESSMENT.md): one market-data layer for all later modules (providers, NSE, universe, candles, live quotes, watchlists).

## Delivered

**Backend: `backend/app/market_data/`**

- **Six providers behind one interface** (`providers/`), chosen by an admin on Data Sources:

  | Provider | Ported from |
  |---|---|
  | Upstox | tredye-noti (Node → Python): token paste + daily OAuth, extended-token fallback, quotes, v3 candles, V3 WebSocket feed. The protobuf decoder is hand-written, so no new dependency |
  | Angel One SmartAPI | MIT / market-lab: TOTP login, quotes, candles, SmartStream ticks |
  | Kite Connect REST | MIT |
  | Kite MCP | dalal: `npx mcp-remote` bridge with the same read-only tool allow-list, cache and back-off |
  | Yahoo | MIT / dalal |
  | Demo | MIT: synthetic, always labelled |

- **NSE client** (`nse.py`, from dalal). It warms cookies and serves:
  - market status, all indices, gainers/losers
  - stock quotes (delivery %, circuit limits)
  - index constituents and symbol renames
  - the **holiday master**. Holidays are fetched daily, stored in the DB and used by the market clock; this replaces the hard-coded 2026 list.
- **NSE + BSE universe** (`universe.py`, dalal's build logic unchanged), refreshed daily by job and scheduler, with search and listing.
- **Candles** for 1m–1M, resampled where a provider lacks a timeframe (MIT logic). Fallback order: active provider → Yahoo → **Parquet bar store** (`bars.py`, replaces market-lab pickles).
- **QuoteHub** (`quote_hub.py`): one upstream feed for all users, driven by WebSocket subscriptions.
  - Streams where possible, polls otherwise, and slows down when the market is closed.
  - Sends a snapshot to each new subscriber.
- **Watchlists** (`watchlists.py`, DB migration `0002`): per user.
  - Symbols are normalised (`.NS`, `.BO`, `NSE:`, BSE codes).
  - Read-only importers for dalal `watchlist.txt`, the MIT SQLite DB, tredye `config.json` and pasted text.
- **Encrypted file secrets backend** (Fernet; key from `UTP_SECRETS_KEY` or a generated key file) for containers/headless servers. The Docker compose file now uses it.
- **Credential change hook**: saving a provider credential rebuilds the active provider immediately.
- **API**: 36 endpoints under `/market/*` and `/watchlists*`, listed in [API.md](../API.md).

**Frontend**

- **Chart**: candles + volume (lightweight-charts), 9 timeframes, live quote strip, symbol search.
- **All Stocks**: NSE/BSE counts, filtered and paged listing, refresh.
- **Watchlists**: lists, add by search, live prices, notes, rename/delete, import panel.
- **Data Sources** (admin):
  - choose the provider; write-only credential forms; Test button
  - Upstox token/OAuth panel
  - holiday, universe and Kite MCP actions
- **Ticker tape** under the top bar, on every page (per-user symbols via preference `ticker`).

## Validation

| Check | Result |
|---|---|
| Backend tests | **79 passed** (Phase 1: 38) |
| New unit/API tests cover | resampling, candle merge, quotes/freshness, Yahoo/Angel/Kite/Kite MCP/Upstox adapters (mocked transports), Upstox protobuf decode/encode round trip, JWT/token info, NSE parsers and cookie re-warm, universe build/search, bar store merge/fallback, provider switching and credential rules, file secrets backend (encryption, passphrase, wrong key), QuoteHub subscription → publish, watchlist CRUD/limits/normalisation/import, role enforcement, OAuth state check |
| Parity with the originals (run read-only in a subprocess) | **5/5 identical**: MIT resample; Angel TOTP + tick decode; dalal universe build; dalal NSE parsers; tredye `jwt.js` (via Node) |
| Live smoke tests (`UTP_LIVE_TESTS=1`) | **3/3 passed**: Yahoo candles + quotes (NSE, index, BSE); NSE status, indices, quote, constituents, holidays; universe built from the public lists |
| Frontend type-check + build | Passed |
| Browser walk-through (throwaway env, Yahoo provider) | Ticker shows real index prices. Chart for RELIANCE 1d draws ~2 years of candles and volume; prices match Yahoo's raw data. All Stocks lists 3,654 NSE / 5,005 BSE / 2,533 on both. Pasting `RELIANCE, TCS INFY 500325 HDFCBANK.NS bad!` creates a 4-stock list: the `.NS` suffix is resolved, and BSE code 500325 resolves to RELIANCE and is de-duplicated. Skipping invalid input is covered by the API tests. Add-by-search (“state bank” → SBIN) works. Live prices show in the table. Data Sources: Yahoo Test OK in 94 ms, Angel Test names each missing credential. Holiday and universe jobs ran from the scheduler. Restart reloads the stored holidays and cached universe instantly |
| Originals unchanged | `git status` clean in dalal, MIT, market-lab, tredye; no files newer than the project start in radar/pynecore |

**Bugs found and fixed in the walk-through:**

- NSE's home page returns 403 to the cookie warm-up from this network. The client logged a warning and retried on every call. Now it continues without cookies (the API endpoints still answer) and re-warms on the normal schedule.
- `minutes_since_open` reported 279 on a Saturday. It is now 0 on non-trading days.
- The watchlist import panel closed after an import, hiding the skipped-symbol message. It now stays open.

## Not done or not validated in Phase 2

- **Broker accounts were not tested live.** Upstox, Angel One, Kite Connect and Kite MCP are covered by mocked transports and parity checks only; no broker credentials exist on this PC. Validate each by entering credentials on Data Sources and pressing **Test**. Tick streaming (Upstox V3, Angel SmartStream) is untested against real sockets.
- **Market-hours streaming** was not observed: the walk-through ran on a Saturday, so the QuoteHub was in its closed-market polling mode.
- **Import of real original watchlists** was tested with sample files only. No dalal `watchlist.txt`, MIT database or tredye `config.json` watchlist exists on this PC ("no list found" on the import panel).
- **market-lab `bars/*.pkl` history** is not imported into the bar store. Planned with backtesting (P6), which needs it.
- **Docker image** is still not built (no Docker here). The compose file now configures the file secrets backend.
- **Yahoo omits today's daily bar** until it finalises it (seen for 11 Dec). This is upstream behaviour, same in MIT; the live quote strip shows the latest price.

## Next: Phase 3 (Analytics & markets)

1. Indicators and SMC engines: MIT no-repaint, market-lab and tredye variants with parity tests.
2. Multi-timeframe trend.
3. Scanner.
4. Breadth and index contribution.
5. Market Today, Sector Map, Big Players, IPOs, News with impact tagging.
6. Chart overlays: SMC and trade layers.
