# Phase 5 report: Trading desks

_Completed 2026-12-12. Status per feature: [FEATURE_MAP.md](../FEATURE_MAP.md)._

## Delivered

### Options Radar (`backend/app/options/`) — options-strategy-radar (O1–O5, O8)
- The radar engine is ported with its logic unchanged. It reads the NSE option chain (v3) and contract info through the platform NSE client, and Yahoo closes for the trend.
- **Market view**: PCR and its change, OI walls (support and resistance with 2nd levels), ATM IV and the next-month IV, expected move, EMA 20/50 and RSI-14, intraday move, confidence and volatility score, with the reasons listed.
- **12 strategies** are ranked for the view (recommended / viable / avoid). Each shows its legs with OI and IV, net debit or credit, max profit and loss, breakevens, POP, Greeks in ₹ and a payoff chart.
- **OI ladder** with buildup, and the **F&O screener** (job, 5-minute cache).
- **Print**: a print stylesheet hides the navigation, so the browser's Print → PDF gives a clean page.
- SENSEX and BANKEX are refused with a reason (their chains are on BSE, which the original did not read either).

### Smart Money (`backend/app/smartmoney/`) — market-lab (L1, L2)
- **Live tape**: market-lab's `run` loop now runs as scheduler steps, and only while someone has the page open.
  - Every F&O stock's move from the open is scaled by its normal range (displacement) and ranked: 20 bulls and 20 bears.
  - Each leader shows a path sparkline, its sector, the traded value, the structure break with its order block, and PDH/PDL liquidity sweeps.
  - Also shown: sector strength, and NIFTY / BANKNIFTY / SENSEX cards with their next expiry.
  - Prices come from Yahoo spark and NSE market-watch, as in market-lab. When a live broker is connected, its quotes from the platform quote hub overlay them.
- **Replay**: any saved session, minute by minute, with a slider and play button. Today's 1-minute bars are saved to the bar store each evening after 16:00 IST, or on demand (Save today's bars, trader).
- Links open the Chart page with the market-lab read (`smc=lab`).

### Order Flow (`backend/app/flow/`) — tredye-noti (T1–T5, T7, T9–T11), ported from Node to Python
- **Engine**: seven tredye modules are ported line by line:
  - confluence and strength ranking;
  - order blocks and the actionable OB;
  - setup score and the funnel's three sorts;
  - the 1-minute live tape, intraday path and aggressor estimate;
  - the signal engine (IN_ZONE, APPROACHING_OB, NEW_STRONG_FLOW, FLOW_FLIP, with cooldowns and the same alert texts);
  - outcome tracking;
  - the Edge Report.

  `flow/js.py` reproduces JavaScript's number formatting, rounding and left-to-right sums. Python's `sum` rounds differently, which changed results in the last digits.
- **Service** (port of `flow-service.js`): load the feed, merge the tape flow, find the order blocks, rank, raise signals, track outcomes, save a snapshot.
  - It runs every minute while NSE is open, or while someone has used the desk in the last 10 minutes. It can also run on demand with **Poll now**.
  - Modes are shown on the page: LIVE, LIVE_QUOTES, SNAPSHOT, DEMO.
- **Storage**: alerts, outcomes and snapshots are in the database (tables below). The tape is saved per day under `data/flow/live-candles/`.
- **Alerts** go to the Order Flow page live over the WebSocket (`orderflow:alert`).
- **Page** (Order Flow), with four tabs:
  - **Desk**: top bull and bear flow cards with their order-block plan, a candle chart with the OB zones and plan lines, alerts, and the universe table;
  - **Funnel**: sector filter, the three sorts and sparkline lanes;
  - **Edge report**;
  - **Settings** (tredye's options, clamped to tredye's ranges).

  **Demo** runs tredye's own sample fixture.

### Day Trade desk (`backend/app/daytrade/`) — dalal-street-dashboard (D16, D17)
- Market clock with the entry window (09:30–14:45) and square-off time (15:10).
- **Opening-range breakout scan** over the user's watchlists (5, 15, 30 or 60 minutes), on 5-minute bars.
- **Trade plan** (long): entry; stop as a percentage, a price, the OR low or the OR mid; target in R.
  - dalal's sizing (by max loss incl. charges, capital and leverage) and risk checks: market open, entry window, loss at stop, reward:risk, daily loss limit, trades per day, blocked list, price band.
  - A **display-only order ticket** to copy into the broker. Nothing is ever sent.
- **Today's log** per user (`day_trades`, replacing dalal's single `day_trades.json`).
- **Risk settings** per user, with dalal's defaults and validation ranges.

### Database, API, UI
- Migration `0005`: `flow_alerts`, `flow_alert_outcomes`, `flow_snapshots`, `day_trades` ([DATABASE.md](../DATABASE.md)).
- 23 endpoints, 3 jobs and 4 scheduled tasks ([API.md](../API.md)).
- One new setting, `UTP_FLOW_SNAPSHOT_FILE`, and optional Tredye secrets ([CONFIGURATION.md](../CONFIGURATION.md)).
- Four pages under **Trading**: Smart Money, Order Flow, Options Radar, Day Trade.
- No new dependencies.

### Deliberate differences from the originals
- **Stale data is labelled.** When the live Tredye feed is down, the desk uses tredye-noti's last saved snapshot. It is labelled "saved tredye snapshot (stale)" and raises no alerts. The original showed the snapshot as if it were current.
- **No polling when nobody needs it.** tredye-noti polled around the clock. The platform polls only while NSE is open or the desk is in use.
- **A dead feed is retried every 10 minutes**, not on every poll. Found in the walk-through: each failed try added up to 30 s to a poll.
- **Alerts go to the page over the WebSocket.** Desktop, Telegram and similar notifications arrive with unified alerts in Phase 7.
- **Radar fixes** (the original is unchanged):
  - the 2nd resistance used `min` instead of `max`;
  - an empty strike filter crashed the radar;
  - the protective put was priced without its stock leg;
  - payoff charts now include the stock leg of covered calls and protective puts;
  - the playbook used the wrong keys for some strategies.
- **Demo alerts are never outcome-tracked**, so sample data cannot enter the Edge Report.

## Validation

| Check | Result |
|---|---|
| Backend tests | **148 passed**, 8 skipped (live tests, opt-in) |
| Phase 5 parity, Python originals (`tests/test_parity_phase5.py`) | **4 passed**. The originals run read-only on the same inputs and agree on: the options radar (market view, key levels, 12 strategies with payoff, Greeks and POP, OI ladder, screener row); dalal `plan_trade` / `size_trade` / `risk_check`; market-lab Smart Money replay frames, sector map, 5-minute bars, paths and reads |
| Phase 5 parity, tredye's Node engine (`tests/test_parity_phase5_flow.py`) | **5 passed**. tredye's own JavaScript is run with `node` on the same inputs, and the JSON is identical for: confluence and ranking; order blocks and the actionable OB; funnel, setup score and three sorts; tape, intraday path and aggressor; four polls of the signal engine; 30 outcome seeds over 3 steps; the Edge Report |
| Phase 5 API (`tests/test_phase5_api.py`) | **5 passed**: roles, validation, per-user config and log, audit, demo order flow (funnel, detail 404, config clamping, cooldown), outcomes and the Edge Report from the database |
| Migration 0005 | upgrade → downgrade → upgrade on a scratch database; `alembic check` finds no drift; applied on the verify server at startup |
| Live smoke (`UTP_LIVE_TESTS=1`) | **8 passed**, including two new Phase 5 tests (NSE option chain, Yahoo 5-minute ORB, NSE F&O list and Yahoo spark; the Tredye feed or saved snapshot). Phase 4's mfapi.in check timed out once and passed on retry |
| Frontend | `npm run build` passes (type-check and production build) |
| Browser walk-through (Saturday evening, market closed, real data) | **Options Radar** NIFTY: bullish view at 100 % confidence, OI walls 25,000 / 27,000, ATM IV 12.73, 12 strategies with payoffs, OI ladder. **Order Flow**: Poll now → SNAPSHOT mode, 218 stocks, alerts paused; top bulls BANKBARODA, UNIONBANK, TVSMOTOR; funnel 139 up / 79 down across 22 sectors. **Smart Money**: about 200 F&O stocks loaded; SWIGGY +12.9 % from the open led the bulls, PATANJALI −15.4 % led the bears. **Day Trade**: ORB scan on five watchlist stocks, 3 breakouts on Friday's bars; RELIANCE plan → 63 shares, ₹992 at the stop incl. charges, R:R 1.99, with "market open" and "entry window" failing correctly at 20:20 |
| Originals unchanged | All six projects checked with `git status` after the work: no changes. `market-lab/data` still does not exist (the parity test stops market-lab from creating it) |

### Fixes made during the walk-through
- Order Flow: a poll took 31 s while the Tredye feed was unreachable. The feed timeout is now 8 s and a failed feed is retried after 10 minutes. The next poll had no slow-request warning.
- Smart Money: the index cards read the wrong field names, so they always said "no structure break yet". After the close they also showed an "x min old" age. Both fixed.
- Number tiles on the four pages had no style and rendered as one long line. Negative rupee amounts showed as "₹-6,825"; they now read "−₹6,825".

## Not done or not validated in Phase 5

- **The Tredye live feed is gone.** `data.tredye.com` returns HTTP 404 (or is unreachable), so the Order Flow desk runs on tredye-noti's last saved snapshot (10 Nov 2026) and raises no alerts. tredye-noti itself has the same problem.
  - The signed-in Tredye API path is ported. An admin can store `tredye_email` / `tredye_password` or `tredye_cookie` as secrets.
  - It is **not validated**: I may not enter credentials.
  - Without the feed or a broker, live alerts cannot occur.
- **Live tape not seen with a broker** (T7): no Upstox / Angel / Kite account is connected here, and the market was closed. The tape engine is identical to tredye's (Node parity test), and the quote-hub wiring is covered by the API test, but real ticks were never seen.
- **Options Radar: the first request after startup took 81 s once.** NSE refused the platform's cookie warm-up (HTTP 403) and the NSE client from Phase 2 then retried. The same calls from a script take about 2 s, and later requests are fast (60 s cache). I did not isolate the cause. It needs a look at the NSE client's warm-up and retry path.
- **Lot sizes** come from the radar's own table and are labelled "radar fallback table". NSE's contract-size endpoint returns 404.
- **Angel tick-built closes** (market-lab `_angel_closes`) are not ported. Smart Money uses the platform's live quote hub for live prices instead.
- **Not ported: tredye reminders, snoozes and tracker verdicts.** tredye-noti has code for them but never calls it, and has no route for it.
- **Out of scope for Phase 5**, as agreed: O6 view-flip alerts and O7 paper positions (Phase 7), T6 order-block retest backtest (Phase 6), desktop notifications (Phase 7).
- **Animations**: the Order Flow page is a React rebuild of tredye's pages; tredye's GSAP animations are not copied.

## Next: Phase 6 (Strategies & backtesting)

- market-lab's intraday (39) and swing (23) strategies with their backtest engines.
- tredye's order-block retest backtest (T6).
- The PyneCore strategy catalogue and runner (without PyneSys recompilation, as agreed).
- Importing market-lab's saved bar history into the bar store.
