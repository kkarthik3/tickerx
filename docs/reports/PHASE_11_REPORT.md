# Phase 11 report: Pulse and OI Flow

_Completed 2026-12-13. Third step of the UI and feature roadmap agreed after Phase 8. Next: Phase 12, spike radar and screeners._

## Delivered

### Pulse (Markets → Pulse)
The market today on one screen. Every number comes from a feed the platform already used, and every block links to the page it comes from.

- **Mood, 0 to 100,** with an animated gauge. It is the average of five readings of today's tape. Each reading is scaled from −1 to +1 and shown as a bar that links to its own page:

| Reading | How it is worked out | Opens |
|---|---|---|
| Breadth | (advances − declines) ÷ (advances + declines), Nifty 500 | Breadth & Indices |
| Nifty 50 | today's change; ±1% or more counts in full | Nifty chart |
| Sectors | (sector indices up − down) ÷ sectors, over the Sector Map's 20 | Sector Map |
| Volatility | India VIX's change, reversed; a 5% rise counts in full as negative | India VIX chart |
| F&O positioning | (long build-up + short covering − short build-up − long unwinding) ÷ their total | OI Flow |

  - **Labels:** Strongly negative (under 20), Negative, Mixed (40–59), Positive, Strongly positive (80 and over).
  - **Missing data:** the mood needs at least three of the five readings. A failed source leaves its reading out, and the page lists the failure.
  - **Caveat:** the page says what the mood is (a read of today so far, not a forecast or advice).
- **The rest of the page:**
  - six index cards: Nifty 50, Bank, Next 50, Midcap 100, Smallcap 100, India VIX;
  - a sector heat map (20 tiles, each opening that sector in Sector Map);
  - the four F&O build-up classes with counts and leading names (each opens OI Flow filtered to that class);
  - F&O gainers and losers, each with its build-up class;
  - FII/DII cash flows and global cues, shown for context but left out of the mood, since they cover a different day or market.
- **Refresh:** every 30 seconds while the market is open, paused while the tab is hidden.
- **Sources:** listed with fetch times.

### OI Flow (Trading → OI Flow)
The build-up class of every F&O stock (218) and index, live from NSE.

**How it is worked out:**
- **Open interest:** from NSE "OI Spurts" (underlyings), one request for every F&O underlying: OI now against the previous trading day's close.
- **What the OI covers:** all of the underlying's futures and options. I checked RELIANCE: its option OI across three expiries plus its futures OI make up NSE's total. The page says so, and that classic build-up reads use futures OI alone. NSE gives futures-only OI for every stock only in its end-of-day F&O file.
- **Price change:** NSE market watch for stocks, and NSE's index feed for indices.
- **Class:** options-strategy-radar's own build-up rule (`options.radar.build_label`, unchanged), applied to each underlying instead of each strike. An OI change under 2% (or 100 contracts) counts as no build-up.

**The page:**
- five class boxes that filter the page (also reachable from Pulse through `?cls=`);
- a map of price change against OI change, with one dot per stock in its class colour; pointing at a dot shows the stock, and clicking it opens the chart;
- the indices, with their own classes;
- a table you can search and sort (by OI change %, price change %, OI change in contracts, or F&O value), with futures and options value in ₹ crore;
- refreshes every minute while the market is open.

### Ticker vs Market Today: previous close fixed
This was noted in the Phase 9 report.

**Cause:** for indices, Yahoo's quote gives a previous close that is one session old. On 11 December NIFTY's "previous close" was 9 December's (25,963.30) instead of 10 December's (25,719.45). So the ticker showed NIFTY at −0.16% while NSE and Market Today showed +0.79%. Stocks were not affected.

**Fixes:**
- The Yahoo quote provider now takes the last daily close before the quote's own day (one request per 20 symbols, as before).
- Smart Money's index change had the same issue, inherited from market-lab. It now uses the daily index bars it already loads.

**Checked in the browser:** the ticker now shows NIFTY +0.79% and Bank Nifty +1.07%, as NSE does, and India VIX +2.24% (NSE: +2.23%, a rounding difference between the two feeds).

### Also
- **Navigation:** Pulse is the first page under Markets; OI Flow sits under Trading after Order Flow. Both are in the command palette for every role.
- **Phone layout:** the gauge and readings stack, the class boxes go two per row, and wide tables scroll inside their card.

## Validation

| Check | Result |
|---|---|
| New backend tests (`tests/test_phase11_pulse.py`) | **9 passed**, listed below |
| Full backend suite | **211 passed**, 10 skipped (live tests, need `UTP_LIVE_TESTS=1`) |
| Role matrix | 2 new viewer endpoints recorded in `tests/fixtures/role_matrix.txt` |
| Frontend | **13 unit tests** pass (4 new: table filter and sort, gauge tone and needle, centre bars, both pages in navigation); `tsc` and the production build pass |
| Browser, live NSE data, desktop and phone | listed below |
| Original projects | git status clean in all six |

**The nine new backend tests:**
- parsing of NSE's OI Spurts;
- every class equals options-strategy-radar's function on the same numbers, including the indices;
- the mood equals the average of its parts, with the limits and labels;
- both endpoints, signed-in only;
- Pulse still works with a failed source;
- the corrected previous close: three tests, for Yahoo quotes, the daily-bar helper and Smart Money.

**Browser checks** (11 December's close; it is the weekend):
- Pulse: mood 54 (Mixed) from all five readings; 20 sectors, the build-up boxes, movers, flows, global cues and sources;
- each reading and sector tile opens its page (Sector Map opened on Auto);
- Pulse's Short Covering box opened OI Flow filtered to those 6 stocks, and the map highlighted the same 6;
- a dot opened its chart; searching "bank" listed 22 stocks;
- light theme; Animations Off stops the needle animating;
- phone layout with no sideways scrolling;
- no console errors.

**Not covered:** the market is closed, so the 30-second and 1-minute refreshes during market hours have not been seen running live. They use the same timers as other pages and stop when the market is closed.

## Next phases (roadmap)

| Phase | Scope |
|---|---|
| 12 | Spike radar (price, volume, breakout, OI jumps) and IV / RSI / futures-basis screeners |
| 13 | Options tools: straddle and IV charts, multi-strike OI, strategy builder |
| 14 | Learn: short lessons linked from each page |
