# Phase 3 report: Analytics & markets

_Completed 2026-12-12. Status per feature: [FEATURE_MAP.md](../FEATURE_MAP.md)._

## Delivered

### Analytics (`backend/app/analytics/`)
- **Engines ported unchanged** from market-intelligence-terminal: indicators, no-repaint SMC (swings, BOS/CHoCH, order blocks, FVGs, liquidity pools, sweeps, premium/discount, levels), multi-timeframe view and combination, scanner, breadth and index contribution. Only the `Candles` import changed.
- **market-lab's session read** (`analytics/lab/`): structure analysis and the intraday read (bias, last break, OB/FVG with distance, PDH/PDL/PDC, opening range, VWAP, buyers %, the day's events).
- `analytics/service.py`:
  - candle and MTF caches, keyed by the active provider;
  - the scan as a background job (progress, at most 6 stocks at a time, optional MTF);
  - breadth with 52-week proximity;
  - index contribution weighted by NSE free-float market cap. MIT always used equal weights. The result is labelled as an approximation.

### Markets (`backend/app/markets/`)
- `today.py` (dalal-street-dashboard):
  - **Market Today**: indices, BSE SENSEX (Kite MCP when active, else Yahoo), breadth and valuation, FII/DII, global cues, movers, corporate events with your watchlist stocks first, headlines, clock.
  - **Big Players**: FII/DII; bulk and block deals, with your stocks flagged; NSE shareholding with QoQ/YoY changes.
  - **IPOs**: subscription by category; listings against their issue price.
- `sectors.py` (market-lab Sector Map):
  - 20 sectors and their groups, member rules, statistics, ranks;
  - climbers, themes, rank history, sector view and stock view, relative charts;
  - headlines with how far the sector moved since each one.
  - The Nifty 500 list, NSE classification (weekly) and a year of daily history are built by a background job. A scheduler task keeps live data fresh: every 15 s while open, every 5 minutes when closed, and only while the map is in use or the market is open.

### News (`backend/app/news/`)
- MIT's classification and impact rules, unchanged: categories, impact with reasons, routine and market-wide flags, de-duplication, mood, and the 5-minute price reaction.
- Sources:
  - NSE announcements RSS, stored by a 5-minute task in the new table `news_items` (migration `0003`);
  - Google News per company;
  - RSS feeds an admin authorises (https only);
  - dalal's tagged per-stock feed and market headlines (ET, then Google);
  - market-lab's sector headline searches and tags.

### API and UI
- **22 endpoints** (6 analytics, 10 markets, 6 news): see [API.md](../API.md#phase-3-endpoints-analytics-markets-news).
- **Jobs**: `analytics.scan` (trader role), `markets.sector_build`, `news.nse_announcements`.
- **Scheduled tasks**: `markets.sector_live`, `markets.sector_news`, `markets.sector_build` (daily), `news.nse_announcements`.
- **Pages**: Market Today, Sector Map (overview, sector, stock), Breadth & Indices, Big Players, IPOs, News (my watchlists / one stock / market), Scanner.
- **Chart overlays**:
  - MIT SMC: order-block and FVG boxes, BOS/CHoCH/sweep markers, levels;
  - market-lab session read: OB/FVG boxes, structure markers, PDH/PDL/PDC and opening-range lines, VWAP;
  - SMC and multi-timeframe panels beside the chart.

### Fixes found during validation
Fixes 1–5 have regression tests; fix 6 was checked in the browser.

1. **Big Players counted today's deals twice** in a stock's buy/sell totals. NSE's history and today's feeds write dates in different case (`11-DEC-2026` vs `11-Dec-2026`), so de-duplication missed them. Same bug in dalal-street-dashboard.
2. **Symbols containing `&`** (M&M, J&KBANK, M&MFIN and others) were sent to NSE without URL encoding.
   - Sector Map classification failed for them.
   - The Phase 2 `/market/nse/quote` endpoint failed for them too.
3. **"Sector since \<headline\>" counted the day's move twice** after the close and at weekends. Same bug in market-lab.
4. **Delayed Yahoo quotes were labelled "live" on the Sector Map** and replaced NSE's prices. Only real-time broker quotes override NSE now, as Angel ticks did in market-lab.
5. **NSE's home page stalls for about 20 s** before refusing the cookie warm-up. That delayed the first NSE call after every restart by 20 s. The warm-up now gives up after 6 s and is not retried.
   - First Sector Map request after a restart: 23.6 s before, 3.5 s after.
6. **UI fixes**:
   - IPO subscription now shows only the categories that have a figure, rounded.
   - The Scanner no longer offers a generic "watchlist" entry that would fail; each watchlist is listed by name.
   - Sector headline tags render as text: market-lab's `tag` is a string.

## Validation

| Check | Result |
|---|---|
| Backend tests | **97 passed**, 5 skipped (live tests, opt-in) |
| Parity tests (Phase 3) | **7 passed**, 12 in total with Phase 2. Phase 3 covers: MIT SMC/MTF/scanner/indicators, breadth/contribution, news impact/classification, company matching; market-lab session read and structure, Sector Map rules/statistics/tags; dalal NSE flow parsers, RSS, tags |
| API tests (Phase 3) | 11 tests: every new endpoint, roles (viewer cannot scan or rebuild the Sector Map, trader cannot read or edit news feeds), validation, fixes 1–5 above |
| Live smoke tests | **5 passed** (`UTP_LIVE_TESTS=1`): Phase 3 NSE endpoints (FII/DII, deals, all indices, index watch, classification of M&M, IPOs) and news sources |
| Frontend | `npm run build` passes (one bundle-size warning, >500 kB; code-splitting deferred) |
| Original projects | `git status` shows 0 changes in all six. market-lab's `data/` folder was not created |

**Browser walk-through** on the verify instance (real NSE, Yahoo, ET and Google News data; Saturday, market closed):

- **Market Today**: indices, breadth, FII/DII, global cues, movers, events and 15 headlines all loaded, with each source named.
- **Breadth & Indices (NIFTY 50)**:
  - 34 advances / 16 declines; 50 of 50 members quoted (Yahoo, marked delayed).
  - Free-float contribution estimate **206 points vs the actual 202**.
- **Big Players**: today's deals; for HIKAL, NSE shareholding and 30-day deals. This is where the double count was found.
- **IPOs**: 4+ open issues with category subscription; recent listings against their issue price.
- **News**:
  - RELIANCE: 34 items with impact, reasons and the 5-minute reaction.
  - Watchlist feed: 5 stocks with their current moves.
  - Market headlines.
- **Scanner**: NIFTY 50, daily. 50 stocks scored with reasons, e.g. ONGC breakdown + sell-side sweep, AXISBANK breakout + relative strength.
- **Chart**:
  - AXISBANK daily with MIT overlays;
  - AXISBANK 5-minute with market-lab's session read (bullish, 7 breaks, VWAP 1,453, sweep of PDH);
  - MTF panel: 4 of 4 timeframes, strong bullish.
- **Sector Map**:
  - Full live build: 500 stocks, 492 classified, 514 histories, about 70 s.
  - The 8 not classified are REITs/InvITs (no equity quote) plus `&` symbols; the `&` symbols work after fix 2.
  - Overview, all four ranges, the IT sector view (25 stocks in 2 industries, rank history, movers, headlines) and the M&M stock view (peers, vs sector vs Nifty, 3-month lines).
  - After a restart, history reloads from the bar store without re-fetching.

## Not done or not validated in Phase 3

- **tredye-noti's order-block engine (T2)** is not part of this phase. It is tied to tredye's order-flow alerts and moves with them to Phase 5. The chart's OB overlays come from the MIT and market-lab engines.
- **FII/DII/retail split of a stock's public holding** needs Screener data (Phase 4). NSE's pattern gives promoter vs public only, and the page says so.
- **Sector session replay**: 5-minute sector snapshots are recorded (`sectors/days/`), but the replay UI comes with the Smart Money replay (L2, Phase 5).
- **market-lab's 5-second Yahoo "spark" poll** for the open sector was not ported. NSE market-watch every 15 s covers the same stocks without a second unofficial source.
- **Not validated during market hours.** The walk-through ran on a Saturday, so these were not seen running:
  - the 15-second live refresh;
  - the intraday 5-minute snapshots and the "30 minutes ago" trail;
  - rank at the open.
  
  They are covered by unit and API tests only.
- **Real-time broker override on the Sector Map** is unit-tested only; there are no broker credentials on this PC.
- **Admin RSS feeds** are tested through the API with a fake feed. There is no UI for editing them yet (`PUT /news/feeds`).
- **Google News matching is loose**, as in dalal: a stock's feed can include a page about another bank. This behaviour was inherited and not changed.
- **NSE throttling**: the first build makes about 500 classification calls (0.25 s apart, as in market-lab). NSE answered all of them during validation; heavier use may hit rate limits. Failed stocks are retried on the next weekly run.

## Next: Phase 4 (Research & fundamentals)

Stock Analysis, fundamentals importers (Screener, XBRL, Yahoo), score, red flags and strategy fits, Business Analysis /10 (EN/Hinglish), stock summary, Ideas by size, Time Machine, Bull vs Bear, mutual funds, research notes. Phase 4 also brings the Screener-based FII/DII/retail holding split to Big Players.
