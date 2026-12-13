# API

Base path `/api/v1`. Interactive OpenAPI docs: `http://127.0.0.1:8800/api/v1/docs` (schema: `/api/v1/openapi.json`).

Auth: `Authorization: Bearer <access_token>` on every route except those marked *public*. Errors: `{"error": {"code", "message", "details", "request_id"}}`.

Roles: **V** = viewer or higher, **T** = trader or higher, **A** = admin.

## Phase 1 endpoints

### Auth
| Method | Path | Role | Body / params | Returns |
|---|---|---|---|---|
| GET | `/auth/status` | public | – | `{setup_required}` |
| POST | `/auth/setup` | public, once | `{username, password (≥10), display_name}` | tokens + user (role admin); 409 `setup_done` afterwards |
| POST | `/auth/login` | public | `{username, password}` | `{access_token, refresh_token, token_type, user}`; 401 `invalid_credentials`; 429 `login_throttled` |
| POST | `/auth/refresh` | public | `{refresh_token}` | new token pair (old refresh token revoked) |
| POST | `/auth/logout` | public | `{refresh_token}` | `{ok}` |
| GET | `/auth/me` | V | – | user |
| PUT | `/auth/me/password` | V | `{current_password, new_password}` | `{ok}` |
| PUT | `/auth/me/preferences` | V | JSON object (merged) | user |

### Administration
| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/users` | A | list users |
| POST | `/users` | A | `{username, password, display_name, role}` → 201 |
| PATCH | `/users/{id}` | A | `{display_name?, role?, is_active?, password?}`; 409 `last_admin` protects the last active admin |
| DELETE | `/users/{id}` | A | cannot delete yourself or the last admin |
| GET | `/secrets` | A | names, provider, updated_at/by (never values) |
| PUT | `/secrets/{name}` | A | `{value, provider}`; name `^[a-z0-9_]{3,64}$`, `jwt_secret` reserved |
| DELETE | `/secrets/{name}` | A | |
| GET | `/settings/{scope}` | A | global key/value settings for a scope |
| PUT | `/settings/{scope}` | A | merge keys into scope |
| GET | `/audit` | A | `limit` (≤1000), `action` prefix filter |

### System, jobs, scheduler
| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/health` | public | `{status, version}` (checks DB) |
| GET | `/system/status` | V | version, market clock, live socket count, module registry with `integrated`/`planned` |
| GET | `/market/clock` | V | `{now_ist, phase, is_open, minutes_since_open, next_open, holiday, holiday_source}` |
| GET | `/market/holidays` | V | holiday table and its source |
| GET | `/jobs` | V | recent jobs (admins see all, others their own + system) |
| GET | `/jobs/specs` | V | registered job types and minimum role |
| POST | `/jobs` | per job | `{name, params}` → 202 job view (joins an identical running job) |
| GET | `/jobs/{id}` | V | job view with `result` when done; 404 `job_expired` after retention |
| GET | `/scheduler` | V | periodic tasks with status |
| PATCH | `/scheduler/{name}` | A | `{enabled?, interval_seconds? (≥5)}` |
| POST | `/scheduler/{name}/run` | A | run now → `{status}` |

### WebSocket `/ws`
- Connect with subprotocols `["utp.v1", "token.<access_token>"]` (or `?token=` for non-browser clients). Close code `4401` = unauthorised.
- Client → server: `{"op":"subscribe","topics":[…]}`, `{"op":"unsubscribe","topics":[…]}`, `{"op":"ping"}`.
- Server → client: `{"topic": "...", "data": …}`. Default topics: `jobs`, `alerts`, `scheduler`. Wildcards: `quotes:*`.

## Phase 2 endpoints: market data

Symbols: NSE symbols as plain text (`RELIANCE`), BSE as `BSE:SYMBOL`, indices by name (`NIFTY 50`, `SENSEX`). Inputs also accept `.NS`/`.BO` suffixes, `NSE:` prefixes and 6-digit BSE codes. Every quote and candle response carries `source` and `mode` (`live`, `delayed`, `demo`, `stored`); quotes also carry a freshness `status`.

### Providers and connections
| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/market/providers` | V | providers with fields (`is_set` only, never values), active id, feed status |
| PUT | `/market/providers/active` | A | `{provider}`; 409 if its credentials are missing |
| PUT | `/market/providers/{id}/credentials` | A | `{values:{field:value}}`; only that provider's fields; audited |
| POST | `/market/providers/{id}/check` | A | live test call → `{ok, latency_ms}`; 502 `provider_error` with the reason |
| GET | `/market/feed` | V | QuoteHub mode (`stream`/`poll`/`idle`), symbols, updates per minute, last error |
| GET | `/market/upstox` | A | redirect URI, key/secret set, token expiry info |
| PUT | `/market/upstox/config` | A | `{redirect_uri}` |
| POST | `/market/upstox/token` | A | `{token}`: verified against Upstox before it is stored |
| GET | `/market/upstox/login` | A | `{url}` for the Upstox OAuth page (state valid 10 min) |
| GET | `/market/upstox/callback` | public (state-checked) | OAuth redirect target; stores the token, then links back to Data Sources |
| POST | `/market/kite-mcp/check` | A | checks the `npx mcp-remote` Kite session |

### Universe, candles, quotes
| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/market/universe/search` | V | `q`, `limit` ≤50; indices first |
| GET | `/market/universe/lookup/{text}` | V | one stock card; 404 if unknown |
| GET | `/market/universe/stats` | V | NSE/BSE/both counts, list date, errors |
| GET | `/market/universe/list` | V | `where`=all/both/nse_only/bse_only, `etfs`, `q`, `offset`, `limit` ≤200 |
| POST | `/market/universe/refresh` | T | 202 job `market_data.universe_refresh` |
| GET | `/market/indices` | V | known indices and sector mapping |
| GET | `/market/candles/{symbol}` | V | `tf` 1m,3m,5m,15m,1h,4h,1d,1w,1M; `bars` ≤5000 → `{bars:[{time,open,high,low,close,volume}]}`. Active provider → Yahoo fallback → stored bars |
| GET | `/market/quotes` | V | `symbols` comma-separated, ≤100 → `{quotes, invalid}` |
| GET | `/market/ticker/default` | V | default ticker-tape symbols (users override with preference `ticker`) |
| GET | `/market/bars/inventory` | A | Parquet bar-store files, rows, ranges |

### NSE
| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/market/nse/status` | V | market status + NIFTY |
| GET | `/market/nse/indices` | V | all NSE indices with breadth, PE/PB/DY |
| GET | `/market/nse/movers` | V | `kind`=gainers/losers (NIFTY 50) |
| GET | `/market/nse/quote/{symbol}` | V | NSE quote incl. delivery %, circuit limits; renamed symbols resolved |
| GET | `/market/nse/constituents/{bucket}` | V | nifty50, next50, midcap150, smallcap250, … |
| POST | `/market/holidays/refresh` | A | fetch the NSE holiday master now (also daily) |

### Watchlists (per user)
| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/watchlists` | V | own lists with items |
| POST | `/watchlists` | V | `{name, symbols[]}` → 201; 409 duplicate name; ≤50 lists, ≤300 symbols each |
| PATCH | `/watchlists/{id}` | V | `{name?, symbols? (replace, keeps order), notes?{symbol:note}}` |
| DELETE | `/watchlists/{id}` | V | |
| POST | `/watchlists/{id}/symbols` | V | `{symbol, note?}`; normalised via the universe; 422 `invalid_symbol` |
| DELETE | `/watchlists/{id}/symbols/{symbol}` | V | |
| PUT | `/watchlists/order` | V | `{ids:[…]}` |
| GET | `/watchlists/import/sources` | V | lists found in the original projects (read-only) |
| POST | `/watchlists/import` | V | `{source: dalal|mit|tredye|text, text?, name?}` → imported + skipped; re-import updates the same list |

### WebSocket topics added
- `quotes:<SYMBOL>`: quote updates; a snapshot is sent right after subscribing. The QuoteHub feeds only symbols someone is subscribed to.
- `quotes_status`: feed errors.

## Phase 3 endpoints: analytics, markets, news

Symbols accept any form the universe resolves (`RELIANCE`, `NSE:RELIANCE`, BSE codes, index names). `tf` is one of 1m, 3m, 5m, 15m, 1h, 4h, 1d, 1w, 1M; an unknown value returns 400 `validation_error`.

### Analytics (market-intelligence-terminal, market-lab)
| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/analytics/smc/{symbol}` | V | `tf`, `bars` (50–3000), `engine`=`mit` (default: no-repaint SMC: swings, BOS/CHoCH, order blocks, FVGs, liquidity pools, sweeps, premium/discount, levels, `chart_zones`, `chart_markers`, `range52`) or `lab` (market-lab session read: bias, last break, OB/FVG with distance, PDH/PDL/PDC, opening range, VWAP, buyers %, the day's events, `chart` overlay data) |
| GET | `/analytics/mtf/{symbol}` | V | 15m / 1h / 1d / 1w views and the weighted combination (cached 60 s); an unavailable timeframe is reported, not guessed |
| GET | `/analytics/scan/options` | V | universes, timeframes, condition weights |
| POST | `/analytics/scan` | T | `{universe: nifty50|next50|large|mid|small|watchlist, watchlist_id?, tf, with_mtf}` → 202 job `analytics.scan`; result: scored rows with reasons and conditions not evaluated |
| GET | `/analytics/breadth` | V | `index` (NSE index, default NIFTY 50): advances/declines, 52-week proximity, leaders; SENSEX → 404 |
| GET | `/analytics/index/{index}` | V | constituents and point contribution, weighted by NSE free-float market cap (labelled as an approximation) |

### Markets (dalal-street-dashboard, market-lab)
| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/markets/today` | V | indices, BSE SENSEX, breadth + valuation, FII/DII, global cues, movers, corporate events (with the caller's watchlist stocks under `mine`), headlines, clock; failed sources are listed in `errors` |
| GET | `/markets/pulse` | V | Phase 11: `mood` (score 0–100 or null, label, the five readings with value, −1…+1 score, how and page path), index `strip`, Nifty 500 `breadth`, 20 `sectors`, F&O build-up `oi` (summary and leaders by class), F&O `movers`, `fiidii`, `global`, `sources`, `errors`, clock |
| GET | `/markets/oi-flow` | V | Phase 11: every F&O underlying (`rows`: price, change, OI now and previous day, OI change and %, build-up class `cls`, futures / options value in ₹ cr; `kind` stock or index), class `summary`, NSE `as_of` and dates, `sources`, `errors`, `rule` |
| GET | `/markets/big-players` | V | `symbol?`, `days` (1–365): FII/DII; without a symbol today's deals and recent bulk deals (caller's stocks flagged `mine`); with a symbol its deals, buy/sell totals and NSE shareholding with QoQ/YoY changes |
| GET | `/markets/ipos` | V | open/upcoming issues with subscription, recent listings with price vs issue |
| GET | `/markets/sectors/status` | V | readiness of the Sector Map; starts the build job `markets.sector_build` when data is missing |
| GET | `/markets/sectors` | V | `range`=today|w1|m1|m3: 20 sectors with move, rank, rank at the open, 30-minute trail, climbers, themes, headlines, Nifty chart |
| GET | `/markets/sectors/view/{name}` | V | one sector: index vs Nifty, member stocks by industry, breadth inside, rank history, movers, laggards, headlines, relative chart; 404 for an unknown sector |
| GET | `/markets/sectors/stock/{symbol}` | V | one Nifty 500 stock: peers, stock vs sector vs Nifty, rank in sector, 3-month lines, volume vs normal, headlines |
| GET | `/markets/sectors/search` | V | `q`: sectors and stocks |
| GET | `/markets/sectors/tick` | V | `symbols`: latest prices for what is on screen, sector moves, Nifty |
| POST | `/markets/sectors/rebuild` | A | rebuild list, classification and history now |

### News (dalal-street-dashboard, market-intelligence-terminal, market-lab)
| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/news/stock/{symbol}` | V | stored NSE announcements + Google News + admin-authorised feeds, classified (category, impact with reasons, routine, market-wide), de-duplicated, 5-minute price reaction, mood |
| GET | `/news/feed` | V | `symbols?` (default: the caller's watchlist stocks), `hours` (1–336): tagged headlines per stock with current moves |
| GET | `/news/market` | V | `limit`: market headlines (Economic Times, Google News fallback) |
| POST | `/news/nse-announcements/poll` | A | fetch NSE's announcements RSS now (also every 5 minutes) → `{fetched, matched, new}` |
| GET / PUT | `/news/feeds` | A | RSS feeds authorised for per-stock news: `{feeds:[{name, url (https only), kind: news|exchange_filing, symbols[]}]}` (≤20) |

### Jobs and scheduled tasks added
- Jobs: `analytics.scan` (trader), `markets.sector_build` (admin), `news.nse_announcements` (admin).
- Scheduled: `markets.sector_live` (15 s; NSE indices and Nifty 500 prices every 15 s while open, every 5 minutes when closed, sector members hourly; idle unless the map was used in the last 10 minutes or the market is open), `markets.sector_news` (15 min, only while the map is in use), `markets.sector_build` (daily, once the map has been used), `news.nse_announcements` (5 min).

## Phase 4 endpoints: research and fundamentals

Long work runs as background jobs (202 with a job; poll `/jobs/{id}`). Symbols are resolved like elsewhere; an index or a BSE-only company returns 400 where only NSE equities apply.

### Stock research (dalal-street-dashboard, market-lab)
| Method | Path | Role | Notes |
|---|---|---|---|
| POST | `/research/stock` | V | `{symbol}` → job `research.stock`: quote, rule score with reasons, decision checks, technicals, levels, Screener fundamentals and shareholding, NSE shareholding, deals, corporate actions, peers, news, links; failed sources listed in `errors` |
| POST | `/research/ideas` | V | `{bucket: large|mid|small, limit 5–120, offset}` → job `research.ideas`: index members ranked by rule score, `watch` list |
| POST | `/research/time-machine` | V | `{symbol, mode: hold, amount, sip, since: 1y|3y|5y|10y|max, start?, period}` or `{symbol, mode: replay, entry?, stop_pct, target_r, entry_time}` → job `research.time_machine` |
| GET | `/research/note` | V | `symbol`, `fresh`: market-lab research note (cached 12 h) |
| GET | `/research/summary/{symbol}` | V | `lang=en|hinglish`: 10-question summary with fact / calculated / interpretation labels and sources |
| GET | `/research/debate/status` | V | whether Bull vs Bear is enabled and the CLI found |
| POST | `/research/debate` | T | `{symbol}` → job `research.debate`; 403 `feature_disabled` unless `UTP_DEBATE_ENABLED=true` |

### Mutual funds (dalal-street-dashboard)
| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/research/mf/search` | V | `q` (≥3 chars): AMFI schemes via mfapi.in |
| GET | `/research/mf/fund/{code}` | V | returns, worst fall, keep/review signal, NAV series |
| GET / PUT | `/research/mf/holdings` | V | the caller's own funds `{funds:[{code, name, units, invested}]}` (≤100) |
| POST | `/research/mf/portfolio` | V | → job `research.mf_portfolio`: every holding analysed and valued |

### Fundamentals (market-intelligence-terminal)
| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/fundamentals/{symbol}` | V | score /100, components, red flags, strategy fits, metric table, valuation, score history, Business Analysis (`simple`), sources, data gaps. Fetched from Yahoo automatically when nothing is imported (NSE equities, `UTP_AUTO_FUNDAMENTALS`) |
| POST | `/fundamentals/import` | T | MIT fundamentals JSON |
| POST | `/fundamentals/{symbol}/xbrl` | T | raw XBRL body, header `x-filename`; 409 when the filing is for another company unless `force=true` |
| POST | `/fundamentals/{symbol}/screener` | T | raw Screener.in xlsx body, header `x-filename` |
| PUT | `/fundamentals/{symbol}/description` | T | `{text, source}` |
| GET / DELETE | `/fundamentals/{symbol}/official` | V / A | imported filings and description; delete removes them |
| GET / PUT | `/research/score-weights` | V / A | the six component weights (sum normalised) |
| GET | `/research/feeds/nse-filings` | V | NSE results-feed status and recent events |
| POST | `/research/feeds/nse-filings/check` | A | → job `research.nse_filings` |
| GET | `/research/feeds/screener-watch` | V | Downloads watcher status and recent files |
| POST | `/research/feeds/screener-watch/scan` | A | scan the folder now |

`GET /markets/big-players?symbol=` now returns `changes` for promoters / FIIs / DIIs / retail from Screener.in with `shareholding_split: "screener"` (falls back to NSE's promoter / public with `"nse"`), plus `shareholding_source`.

### Jobs and scheduled tasks added
- Jobs: `research.stock`, `research.ideas`, `research.time_machine`, `research.mf_portfolio` (viewer), `research.debate` (trader), `research.nse_filings` (admin).
- Scheduled: `research.nse_filings` (15 min), `research.screener_watch` (10 s; looks only at new `.xlsx` files in the folder).

## Phase 5: trading desks

### Options radar (options-strategy-radar)
| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/options/symbols` | V | `{symbols, screener}`: the radar's F&O list and the last screener result |
| GET | `/options/analyze` | V | `symbol`, `expiry` (DD-Mon-YYYY), `lot`: chain, market view, key levels, 12 ranked strategies with payoff/Greeks/POP, OI ladder. 60 s cache. 400 for a bad expiry or a BSE-only index |
| POST | `/options/screener` | V | → job `options.screener` (`{force}`): F&O screener rows `symbol, spot, view, conf, pcr, atm_iv, em_pct, dte, support, resistance, top_strategy, event, expiry` |

### Smart Money (market-lab)
| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/smartmoney/live` | V | indices, bull/bear leaders with paths and reads, sectors, `status` (`starting`/`loading`/`ready`/`idle`); marks the tape in use |
| GET | `/smartmoney/chart` | V | `sym`, `tf`: session candles with the market-lab read |
| GET | `/smartmoney/quote` | V | `sym` |
| GET | `/smartmoney/replay/dates` | V | `{dates}` with saved sessions |
| GET | `/smartmoney/replay` | V | `date` (YYYY-MM-DD), `m` (0–375): the frame at minute `m` |
| POST | `/smartmoney/bars` | T | → job `smartmoney.bars`: save today's 1-minute bars to the bar store |

### Order flow (tredye-noti)
| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/orderflow/state` | V | mode, source, alerts, top bull/bear, universe, config, errors; marks the desk in use |
| GET | `/orderflow/funnel` | V | `sector`, `side` (ALL/UP/DOWN), `sort` (MAX_GAINS, SETUP_SCORE, FLOW_SCORE; else 400). Phase 10: `blocks` (tredye, lab = market-lab, both; else 400) picks whose order block each real chart (`x`) draws; every real chart also carries `lab` (market-lab's block or null) and `agree`; `agree=true` keeps the stocks where both overlap; `meta.blocks` gives the counts. Setup score and ranking stay Tredye's |
| GET | `/orderflow/stock/{symbol}` | V | candles, order blocks, actionable OB, plan, tape; 404 when unknown |
| POST | `/orderflow/poll` | T | `{demo}`: poll now (demo uses tredye's sample fixture); audited |
| PUT | `/orderflow/config` | T | tredye settings (cooldowns, confirm polls, OB thresholds, …), clamped to tredye's ranges; audited |
| GET | `/orderflow/edge-report` | V | `days` (1–365), `demo`: hit rates by type, strength, time bucket and horizon |

WebSocket topics: `orderflow:alert` (each new alert), `orderflow:state` (after each poll).

### Day Trade desk (dalal-street-dashboard)
| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/daytrade/state` | V | clock, the caller's risk settings, today's count and risk taken |
| PUT | `/daytrade/config` | T | the caller's risk settings (dalal ranges); audited |
| POST | `/daytrade/orb` | V | `{symbols?, minutes}` (default: the caller's watchlists): opening range, breakout time and price |
| POST | `/daytrade/plan` | V | `{symbol, entry, stop_mode, stop, target_r, product}` → `plan`, `sized`, `risk.checks`, display-only `ticket` |
| GET / POST | `/daytrade/log` | V / T | the caller's trades for today / add one |
| DELETE | `/daytrade/log/{id}` | T | own entries only |

### Scheduled tasks added
`smartmoney.tape` (4 s, only while the page is in use), `smartmoney.bars` (30 min; saves the day's bars after 16:00 IST), `orderflow.poll` (15 s tick, ≤1 poll/min, only while the market is open or the desk is in use), `orderflow.tape` (60 s; broker candles for the tape).

## Phase 6: strategies and backtesting

### Strategy lab (market-lab)
| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/strategies/lab/status` | V | history coverage per timeframe (`1d`, `5m`, `60m`), research files and when they were built, `running` |
| GET | `/strategies/lab/lists` | V | intraday strategies, trend filters and exits; swing strategies and exits; the lab's indices |
| GET | `/strategies/lab/summary` | V | the intraday research (`lab_summary.json`, market-lab `/api/lab/summary`), or `{error}` before the first run |
| GET | `/strategies/lab/swing` | V | the swing research and today's radar (`live`) (market-lab `/api/lab/swing`) |
| GET | `/strategies/lab/trades` | V | `symbol` (platform or market-lab name), `tf`, `strat` (or `candidate`), `trend` (D/I/DI), `exit`, `system` (`auto` / `swing` / `intraday`): trades for a chart (market-lab `/api/lab/trades`); 404 for an unknown strategy, 400 for bad input |

### Backtest runs
| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/strategies/runs` | V | `kind` (`pyne`, `orderblock`, `lab_swing`, `lab_intraday`), `limit` ≤ 200: newest first, without results |
| GET | `/strategies/runs/{id}` | V | one run with its `result` |
| DELETE | `/strategies/runs/{id}` | T | the person who ran it or an admin (else 403); audited |

### PyneCore (pynecore-strategies)
| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/strategies/pyne/status` | V | corpus and runtime found, PyneCore version, catalogue counts |
| GET | `/strategies/pyne/catalog` | V | `kind`, `q` (title/author/id), `category` (bit-exact/verified), `licence` (`none` = not stated), `overlay`, `limit` ≤ 1000, `offset` → `{total, items}` |
| GET | `/strategies/pyne/catalog/{id}` | V | one script: title, inputs (name, type, default, title, limits, options), licence, author, Pine version, TradingView link, libraries, `uses_security` |

### Jobs added (`POST /jobs`)
| Job | Role | Params | Result |
|---|---|---|---|
| `lab.data` | T | `intraday` (also 1-hour), `symbols` | `{symbols, series, errors, error_count}`; the lab's history into the bar store |
| `lab.swing` | T | – | `{id, trades, stocks, seconds, signals, forming, open}`; recorded in `backtest_runs` |
| `lab.intraday` | T | – | `{id, 5m: {trades, symbols}, 60m: {…}, seconds}`; recorded |
| `orderflow.ob_backtest` | T | `symbols` (default: F&O universe), `days` 1–730, `cost` 0–2 (% round trip) | tredye's report as data: `{id, symbols, sessions, events, tf, tables[13], dates, split, baseline, note, …}`; recorded |
| `pyne.run` | T | `script`, `symbol`, `tf` (1m…1M), `bars` ≤ 20000, `inputs` {name: value}, `settings` (initial_capital, default_qty_type/value, commission_type/value, slippage, pyramiding, margin_long/short, process_orders_on_close) | `{id, title, summary, trades, stats, plot {time, series}, data, security, log}`; recorded |
| `pyne.catalog` | A | – | `{scripts, strategy, indicator}`; also run once at the first start that finds the corpus |

### Scheduled tasks added
`lab.swing_scan` (5 min; scans the swing radar after a start and once after each close, once the swing lab has been run).

## Phase 7: portfolio and alerts

Everything here is per user: each person sees and changes only their own holdings, paper positions, rules and alerts.

### Portfolio (dalal-street-dashboard)
| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/portfolio` | V | `quotes` (default true): `{portfolio, rows, errors, total, …}` valued at current prices (dalal `api_portfolio`); `quotes=false` returns the saved holdings only |
| PUT | `/portfolio` | V | `{positions: [{symbol, qty, avg}], cash}`: replaces the holdings (dalal's validation; at most 150; a repeated symbol keeps the last row). 409 `portfolio_locked` while edits are off; audited |
| PUT | `/portfolio/lock` | V | `{allowed}`: dalal's safety switch; audited |
| GET | `/portfolio/kite/peek` | A | holdings and margins from the machine's Kite MCP login, read only |
| POST | `/portfolio/kite/import` | A | replaces the admin's holdings with Kite's (cash from margins); needs edits on; audited |

### Paper positions (options-strategy-radar)
| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/portfolio/paper` | V | `priced` (default true): `{open: [… pnl, spot_now, note], closed, open_pnl, closed_pnl, source}` at the chain's mid prices; `source` names the chain and its fetch time (Phase 8) |
| POST | `/portfolio/paper` | T | `{symbol, expiry, key, lot}`: tracks a radar strategy at the radar's entry prices (201). At most 50 open; lot 1–100000; audited |
| POST | `/portfolio/paper/{id}/close` | T | keeps the row with its P&L at close; audited |
| DELETE | `/portfolio/paper/{id}` | T | removes it; audited |

### Alerts (market-intelligence-terminal, options radar)
| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/alerts` | V | `symbol` (optional): `{rules, events, unread, kinds}` |
| GET | `/alerts/events` | V | `limit` ≤ 500, `unread` |
| POST | `/alerts/rules` | V | `{symbol, kind, value, repeat}` (201). Kinds: `price_above`, `price_below`, `move_pct` (≤ 100), `news_strong`, `results`, `options_view` (F&O symbols; SENSEX/BANKEX refused). At most 200 rules; audited |
| PATCH | `/alerts/rules/{id}` | V | `active`, `value`, `repeat` |
| DELETE | `/alerts/rules/{id}` | V | audited |
| POST | `/alerts/events/read` | V | `{ids}` (none = all) |
| DELETE | `/alerts/events` | V | clears the user's alerts |

A rule that fires stores an alert and sends `{type: "rule", id, symbol, kind, title, message, url, …}` on the WebSocket topic `alerts`, to that user's connections only. At most 500 alerts are kept per user.

### Strategy lab
| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/strategies/lab/journal` | V | market-lab's index ORB paper journal: `{open, closed, symbols, summary {n, win, avgR, totR}}` |

### Jobs added (`POST /jobs`)
| Job | Role | Params | Result |
|---|---|---|---|
| `portfolio.signals` | V | – (per user) | the `/portfolio` answer plus a signal per holding (dalal `holding_signal`) and `max_position_pct` |
| `lab.import` | A | – | `{files, series_extended, bars_added, errors, error_count, source}`: market-lab's saved bars into the bar store (missing bars only); 409 `no_marketlab_data` when market-lab has none |

**Per-user jobs** (`portfolio.signals`, and from Phase 7 also `research.mf_portfolio`): the runner passes the caller's own id (a `user_id` in `params` is ignored), never hands one user's job to another, sends progress only to the caller, and `GET /jobs/{id}` answers 404 to anyone else.

### Scheduled tasks added
`alerts.quotes` (30 s; prices for rule symbols no open window watches, while NSE trades or on Demo), `alerts.news` (5 min), `alerts.options` (2 min, while NSE trades), `lab.paper` (1 min; ORB journal 09:15–15:35 IST on trading days), `lab.extend` (10 min; once a day after 16:00 on trading days: the lab's 5m/1h/1d history).

## tredye-noti's order-block view (Phase 10)

Served outside `/api/v1`, public (static page, script and styles, no data):

| Method | Path | Notes |
|---|---|---|
| GET | `/orderflow-view/` | the view's page, embedded by Order Flow → Live view; `?blocks=tredye\|lab\|both`, `?agree=1` |
| GET | `/orderflow-view/orderblock.js` | tredye-noti's modules assembled as tredye-noti does, with the platform's data feed and overlay |
| GET | `/orderflow-view/orderblock.css`, `/orderflow-view/orderblock-light.css` | tredye-noti's styles, then the platform's |
| GET | `/orderflow-view/market-hours.js` | tredye-noti's `src/market/hours.js` |

The view gets its data from `/orderflow/funnel` through the host page, with the signed-in user's token.

## Spike radar and screeners (Phase 12)

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/scan/spikes` | V | every F&O stock's readings (`rows`: price, day %, 5-min %, relative volume, 20-day high/low, 52-week range, breakout, OI vs yesterday, OI 15-min, `spikes`), today's `events`, `counts` by kind, `thresholds`, whether live sampling is on, daily-statistics status (starts today's build job when missing), `sources`, `errors`. New events are also pushed on the WebSocket topic `scan:spikes` |
| GET | `/scan/rsi` | V | RSI(14) now (live price as today's close) and at the last session, zone, band cross, 20-day realised volatility |
| GET | `/scan/basis` | V | per underlying: near-month future, underlying, basis, basis %, annualised %, days, next months, futures OI change; NSE bhavcopy `date`, how many rows are `live` |
| GET | `/scan/iv` | V | last IV scan: ATM IV, realised 20d, IV ÷ realised, IV percentile (after 20 recorded days), PCR, expected move, days, radar view; `can_rescan_in_s` |
| POST | `/scan/iv` | T | start the IV scan job (`scan.iv`); 400 `too_soon` within 30 minutes of the last scan |

## Options tools (Phase 13)

All take `symbol` (index or F&O stock, default NIFTY) and `expiry` (`29-Dec-2026`; default the nearest). Read-only.

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/options/tools/chain` | V | 41 strikes around the money: bid, ask, last, NSE IV, OI, OI change, volume per side; spot, ATM, ATM IV, expected move, step, exchange `lot` and `lot_source` |
| GET | `/options/tools/straddle` | V | `strike` (default ATM), `days` (2–30, default 10). `minutes`: call, put, straddle, future, spot (future discounted at 7%), IV per minute of the session; `summary`; `daily`: straddle and IV at each session's close (bhavcopy) |
| GET | `/options/tools/iv` | V | `smile` (call, put and out-of-the-money IV by strike), `term` (ATM IV of the next five expiries), `history` (ATM IV at each session's close) |
| GET | `/options/tools/oi` | V | `strikes=25900,26000,…` (up to 12; default 7 around the money). `live` OI and change per strike (contracts), `totals` with PCR, `intraday` recorded samples, `daily` OI per strike and session; marks the chain for recording |
| POST | `/options/tools/builder` | V | body `{symbol, expiry, lot?, legs: [{action BUY/SELL, type CE/PE/UND, strike, lots 1–100, price?}]}` (1–8 legs). Priced legs, premium, breakevens, max profit / loss (or "Unlimited"; `max_loss_at_zero`), POP, reward/risk, Greeks, P&L now, payoff `curve` at expiry and today. Nothing is placed |

## Learn (Phase 14)

Every signed-in user (viewer and up). Lessons are files in `backend/app/learn/lessons`; progress is stored per user.

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/learn` | V | `tracks` (each with its lessons: id, title, summary, minutes, pages, `done`, `quiz_score`), `pages` (app path → the lessons that explain it, used by the link under each page title), `progress` {done, total}, `next` (first lesson not done) |
| GET | `/learn/lessons/{id}` | V | The lesson: `body` (Markdown), `quiz` [{q, options, answer, why}], `pages`, `related`, `prev`, `next`, `done`. 404 for an unknown id |
| PUT | `/learn/lessons/{id}/progress` | V | body `{done: bool, quiz?: [right, total]}`. Marks the lesson done or not done for the caller only; returns the new progress. 404 for an unknown id, 422 for an impossible score |
