# Phase 12 report: spike radar and screeners

_Completed 2026-12-13. Fourth step of the UI and feature roadmap agreed after Phase 8. Next: Phase 13, options tools._

## Delivered

### Spike Radar (Trading → Spike Radar)
Sudden moves, heavy volume, breakouts and open-interest jumps across all 218 F&O stocks.

**The page:**
- **Live feed of today's spikes.** New ones are pushed to open windows as they are found (WebSocket topic `scan:spikes`) and slide in.
- **Board of stocks showing a spike now:** price, day change, 5-minute change, relative volume, OI against yesterday, OI over 15 minutes, and the spikes as tags.
- **Filters:** one box per spike kind, which filters both the feed and the board, plus search and "only with spikes".
- **The rules,** written out on the page:

| Spike | Rule |
|---|---|
| Sudden move | 1% or more within 5 minutes (may repeat after 15 minutes) |
| Big day | the day's change reaches 3% |
| Heavy volume | 2× normal or more, after 09:30. Normal = 20-day average volume × the share of a day's volume usually traded by this time. market-lab calls 1.5× "busy" |
| Breakout | above the 20-day high or below the 20-day low (sessions before today), or at a 52-week high / low |
| OI jump | open interest up 3% within 15 minutes, or 10% against the previous day |

**How it works:**
- **Data:** NSE market watch (price, volume, 52-week range) and NSE OI Spurts, through the shared NSE client.
- **Live sampling:** while the market is open and someone has opened the radar in the last 30 minutes, a scheduler task samples every 30 seconds and keeps 20 minutes in memory. That is what makes 5-minute moves and 15-minute OI jumps possible.
- **Events:** each spike is an event once a day per stock and direction.
- **Outside market hours:** the page shows the last session's day-level spikes and says so.

**Normal volume by time of day:** the volume "profile" comes from the last 10 sessions of 5-minute candles for 20 heavily traded F&O stocks. As measured: 4% of a day's volume by 09:30, 16% by 10:15, 45% by midday. The idea is market-lab's relative volume (today against past days at the same time). If 5-minute candles are unavailable, a straight line is used and the page says so.

### Screeners (Research → Screeners)
Three tabs, all F&O stocks.
- **RSI**
  - RSI(14) on daily closes, Wilder's smoothing (the platform's indicator, a port of market-intelligence-terminal's).
  - "Now" counts today's live price as today's close, and the session before is shown beside it.
  - Shows overbought (≥ 70) and oversold (≤ 30) counts, the stocks that crossed a band today, and a 0–100 track per stock.
- **Implied volatility**
  - **Source:** options-strategy-radar's own lite analysis (unchanged) of each stock's nearest-expiry option chain: ATM IV, put-call ratio, expected move and the radar's view.
  - **Compared with:** the stock's 20-day realised volatility (IV ÷ realised).
  - **Running a scan:** about two NSE requests per stock, so it is a job that a trader or admin starts. It takes about 4 minutes with polite pacing, at most once every 30 minutes.
  - **IV percentile:** each scan's IV is kept by day, and the percentile appears once 20 days are recorded. The page shows how many days it has.
- **Futures basis**
  - **Source:** NSE's official F&O bhavcopy (every stock and index future, all three expiries).
  - **Shows:** futures against the underlying (basis, basis %, annualised to expiry), the next months, and futures-only OI change.
  - **During market hours:** NSE's live list replaces the closing figures for the most active contracts, marked "live".
  - **Views:** biggest premium, biggest discount, indices.

**Daily statistics** (RSI, 20-day volume, high and low, realised volatility, and the volume profile) are built by a background job:
- it takes about 30 s for the 218 stocks from the platform's candle store, and is kept on disk;
- they cover the sessions before the one today's prices belong to, so on a weekend Friday is compared with the 20 sessions before it;
- they rebuild when the session changes.

### Fixed on the way
- **Options Radar couldn't analyse M&M or GVT&D.** The radar put the symbol into NSE's address unescaped, so the "&" broke the request. The live IV scan found it (216 of 218 succeeded), and both now work. A regression test covers it.
- **Statistics double-counted the last session outside market hours.** Before the fix above, RSI on a weekend counted Friday's close twice, and breakouts were measured against a 20-day high that already included Friday. Fixed before release; tested live (24 breakouts now found, against 3).

## Validation

| Check | Result |
|---|---|
| New backend tests (`tests/test_phase12_scan.py`) | **9 passed**, listed below |
| Full backend suite | **220 passed**, 10 skipped (live tests, need `UTP_LIVE_TESTS=1`); the module-status guard now allows modules up to Phase 12 (`scan` is integrated) |
| Role matrix | 5 new endpoints (4 viewer, IV scan start: trader) and 2 jobs (`scan.daily` admin/system, `scan.iv` trader); 175 endpoints, 24 jobs |
| Frontend | **20 unit tests** pass (7 new: board filter, live event merge, spike colours, RSI / IV / basis views, both pages in navigation); `tsc` and the production build pass |
| Browser, live NSE data, desktop and phone | listed below |
| Original projects | git status clean in all six |

**The nine new backend tests:**
- the daily statistics;
- the volume profile;
- every spike rule at its edges;
- events firing once, with sudden moves repeating;
- RSI with the live price;
- bhavcopy parsing and the basis arithmetic with the live overlay;
- IV percentile only after 20 days;
- the endpoints and roles;
- the "&" escaping.

**Browser checks** (11 December's close; it is the weekend):
- **Radar:** 38 stocks with spikes (15 big days, 11 on heavy volume, 24 breakouts, 7 OI jumps); the kind filter left the 11 heavy-volume stocks; the daily statistics built in the background, and the page refreshed itself when they were done.
- **RSI:** 13 overbought, 6 oversold, 8 crossed a band.
- **IV:** a real full scan of 216 stocks, in about 4 minutes.
- **Basis:** 224 futures (top premium PATANJALI +27.9% annualised, deepest discount KAYNES −12.8%; index futures +4.5% to +10.4%).
- **Phone:** no sideways scrolling once one overflow was fixed (the radar's cards were wider than the screen).
- **Console:** no errors on this phase's page loads.

**Not covered:** the market is closed, so these have not been seen live in the browser:
- sudden moves and 15-minute OI jumps, which need samples taken during market hours;
- the live push of new spikes;
- the live futures overlay.

The sampling, event and push code is covered by the API test, which takes a sample and gets the events, and by the unit tests. Another caveat: the radar's ATM IV for thinly traded chains can look extreme (MAHABANK 96.7%). That is options-strategy-radar's method, unchanged; it reads the nearest strike's IV from NSE.

## Next phases (roadmap)

| Phase | Scope |
|---|---|
| 13 | Options tools: straddle and IV charts, multi-strike OI, strategy builder |
| 14 | Learn: short lessons linked from each page |
