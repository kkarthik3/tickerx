# Phase 10 report: Order Flow upgrade

_Completed 2026-12-13. Second step of the UI and feature roadmap agreed after Phase 8. Next: Phase 11, Pulse and OI Flow._

## Delivered

### tredye-noti's own animated view, inside the platform
**Order Flow → Live view** (now the first tab) is tredye-noti's order-block view: the 5-stage funnel, sector rail, picks, tiles, ticket charts, inspector, search and its phone layout. It isn't a rebuild.
- **Its code, unchanged.** Its 7 script modules, 4 stylesheets and market-hours script are byte-for-byte copies in `backend/app/flow/ui/tredye/`. A test compares them with tredye-noti's files.
- **Assembled the way tredye-noti does it** (`src/client/orderblock/index.js`), at `/orderflow-view/`. The platform swaps in one file of its own, `platform-feed.js`, for tredye-noti's `live-feed.js`, and adds an overlay and a stylesheet after tredye-noti's.
- **Data:**
  - the view reads the platform's `/api/v1/orderflow/funnel`, which is the same payload as tredye-noti's snapshot (parity-tested since Phase 5);
  - the request goes through the Order Flow page with the signed-in user's token;
  - each poll's push on the platform's WebSocket refreshes it, as tredye-noti's server events did.
- **Follows the platform:** the theme toggle (dark/light, live) and **Animations: Off**, which the view treats as "reduce motion".
- **Left out:** tredye-noti's own sidebar and theme buttons (the platform's are used), and its fonts and GSAP (not installed; the code falls back to system fonts and plain animation; no new dependency).

### Tredye / market-lab / Both block switch
Above the view: **Order blocks: Tredye | market-lab | Both**, remembered on this device.

| Mode | The charts draw |
|---|---|
| Tredye | Tredye's block, as before |
| market-lab | market-lab's block, with the reference levels (zone band, S / R lines) drawn around it by Tredye's level geometry. Tagged **LAB BLOCK**. Where market-lab finds no block on that side, Tredye's stays, tagged **NO LAB BLOCK · TREDYE**, and the note under the view counts them |
| Both | Tredye's block solid, market-lab's as a dashed violet box labelled **LAB** |

- **How market-lab's block is found:** market-lab's own detector (`app.analytics.lab`, an unchanged port: a structure break, then the last opposite-colour candle before the move, kept until a close goes through it). It runs on the same 5-minute session candles the chart draws, with market-lab's 5-minute setting (2-bar swings). Of the unbroken blocks on the stock's side, the one nearest the price is used (market-lab's own rule). New module: `flow/lab_blocks.py`.
- **What stays Tredye's:** setup score, ranking, counts and alerts, in every mode.
- **Charts and levels:** charts keep their candles, VWAP and ATR. As in tredye-noti, levels are chart analysis (zone, support, resistance), not a trade plan.

### "Both agree" badge and filter
- **✓ AGREE** on a chart when Tredye's and market-lab's blocks overlap in price.
- **Both agree only** keeps just those stocks; the view's own counters follow.
- **Funnel tab:** a new **Blocks** column showing *both agree*, *differ* or *lab: none*, with both zones in the tooltip.
- **API:** `GET /orderflow/funnel?blocks=tredye|lab|both&agree=true`. The response says how many charts were compared, where market-lab found a block, and how many agree.

### Fixes found on the way
- **Leftover phone layout:** tredye-noti's view left its phone layout on screen after widening past the phone breakpoint, so it overlapped the desktop stage. The platform's stylesheet now hides it outside phone mode.
- **Grey sector buttons:** in tredye-noti's phone layout (dark theme), the sector buttons showed the browser's grey button under white text; they now use the dark chip style of its desktop sector chips.
  - Both fixes are in `ui/platform.css`. tredye-noti's files are unchanged, so tredye-noti's own page still has both issues.
- **Page headers on phones:** the title now sits on its own line with the buttons wrapping under it, on every page (previously squeezed beside the buttons).

## Validation

| Check | Result |
|---|---|
| New backend tests (`tests/test_phase10_blocks.py`) | **6 passed**, listed below |
| Full backend suite | **203 passed**, 10 skipped (live tests, need `UTP_LIVE_TESTS=1`) |
| Role matrix | the 5 new routes are public by review (static page, script and styles; no data) and recorded in `tests/fixtures/role_matrix.txt` |
| Frontend | 9 unit tests pass; `tsc` and the production build pass |
| Browser, desktop and phone | listed below |
| Original projects | git status clean in all six |

**The six new backend tests:**
- market-lab's block equals the original market-lab code's own result on 16 candle sets (run from `market-lab/sx`);
- the level geometry reproduces Tredye's levels exactly for Tredye's own zone (40 candle sets);
- the switch, the agreement and the fallback work;
- the funnel endpoint in each mode and with the filter works (10 charts: market-lab found 6 blocks, 3 agree);
- the copied view files are byte-identical to tredye-noti's;
- the bundle is assembled in tredye-noti's order and the page has every element the view's code looks up.

**Browser checks (desktop and phone):**
- the view runs inside Order Flow on 218 F&O stocks (the saved Tredye snapshot);
- Both: 40 charts compared; market-lab found a block on 24, and the two agree on 8; the dashed LAB boxes and ✓ AGREE tags were checked enlarged;
- market-lab: 24 charts draw market-lab's block (each matches its zone and candle), and 16 keep Tredye's with the tag;
- Both agree only: 8 stocks, and the view's own counter shows 8;
- the light theme followed live; Animations Off reached the view;
- a new poll refreshed the view without reloading;
- the phone layout works;
- no console errors on this page load.

**What the browser check could not cover:** it is the weekend and no broker is signed in, so the real 5-minute charts came from a verification-only script outside the project. It fed generated candles, ending at each stock's real price, into the funnel, as the API test does. Real charts need a live broker feed (Upstox or Kite), as in tredye-noti. Without one, the view draws tredye-noti's own illustrative model, and the platform now says so under the view.

## Next phases (roadmap)

| Phase | Scope |
|---|---|
| 11 | Pulse (one-screen market read with mood and drill-down) and OI Flow (build-up classes for all F&O stocks). Also look at the ticker and Market Today taking the previous close from different sources outside market hours (noted in Phase 9) |
| 12 | Spike radar (price, volume, breakout, OI jumps) and IV / RSI / futures-basis screeners |
| 13 | Options tools: straddle and IV charts, multi-strike OI, strategy builder |
| 14 | Learn: short lessons linked from each page |
