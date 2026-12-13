# Phase 7 report: Portfolio & alerts

_Completed 2026-12-13. Status per feature: [FEATURE_MAP.md](../FEATURE_MAP.md)._

## Delivered

### Holdings (`backend/app/portfolio/holdings.py`): dalal-street-dashboard (D3, D4, D5)
- **Holdings page** (Portfolio → Holdings):
  - value, cost, P&L and today's change at current prices;
  - weight and cap bucket per holding;
  - an editor with dalal's validation: at most 150 rows, and a repeated symbol keeps the last row.
- **Signals**: a background job runs dalal's per-stock analysis and its `holding_signal`, unchanged and enforced by the Phase 4 copy test, for each holding. It adds trend, RSI, 6-month return, distance from the high, rule score and a review level. The position cap comes from the user's Day Trade risk settings.
- **Edit lock** (dalal's safety switch): saves and imports are refused (409 `portfolio_locked`) until the user turns edits on. Lock changes, saves and imports are audited.
- **Kite**: peek at Kite holdings and margins, and import them with cash from margins. Both go through the machine's one Kite MCP login, read only, so only admins can use them.
- Per user: dalal had one `portfolio.json` per machine.

### Paper trading: options-strategy-radar (O7) and market-lab (L8)
- **"＋ Track"** on any radar strategy card (traders and admins) keeps it as a paper position on the server; the radar kept them in the browser's localStorage.
  - Entry prices are the radar's: ask to buy, bid to sell.
  - Live P&L uses the chain's mid prices, as the radar did, and includes the stock leg for covered calls and protective puts.
  - Closing keeps the row with its P&L at close.
- **Index ORB journal**: market-lab's own `paper_tick` and journal (copied in Phase 6) are now wired.
  - It runs every minute from 09:15 to 15:35 IST on NSE trading days.
  - The journal tab on Paper Trading shows win rate, average R and total R.
  - market-lab's daily history extension also runs, once after 16:00 on trading days.

### Alerts (`backend/app/alerts/engine.py`): market-intelligence-terminal (M14) and the radar (O6)
- **Rule kinds**:
  - MIT's five: price above, price below, move ±% today, strongly positive/negative news, and new official results;
  - the radar's "view changes or event risk appears". SENSEX and BANKEX are refused for this kind, because NSE has no chain for them.
- **Texts are the originals'.** A parity test runs MIT's own `alerts.py` and the radar's `maybeAlert`.
- **Checked on the server, with no window open**:
  - every quote batch the platform receives;
  - a 30-second task that fetches prices for rule symbols no window is watching;
  - news every 5 minutes;
  - results from the NSE filings poll;
  - radar views every 2 minutes while NSE trades.
- **Delivery** (per user):
  - a header bell with the unread count;
  - pop-ups in every open window;
  - optionally, browser desktop notifications.
  The Alerts page holds the rules (repeat, on/off, delete) and the alerts (mark read, clear).
- **Order-flow notifications (T4)**: tredye's alerts can also show as pop-ups and desktop notifications. This is opt-in on the Alerts page.
- **Radar button**: "🔔 Alert on view change" on the Options Radar sets up the watch for the shown symbol.

### market-lab history import (L11)
- The admin job **Import market-lab's saved bars** (`lab.import`) reads `market-lab/data/bars/{1d,60m,5m}/*.pkl` in place.
- It adds only the bars the platform's store does not already hold, so the store's own bars win wherever both have one. A series the store lacks is added whole.

### Platform
- **Per-user real-time messages**: `HUB.publish(…, user_id=)` sends only to that user's connections.
- **Per-user jobs**: the job runner has a `per_user` flag (see the fixes below).
- **Database**: migration `0007` adds `portfolios`, `holdings`, `paper_positions`, `alert_rules` and `alert_events` ([DATABASE.md](../DATABASE.md)). The planned `journal_entries` table was not needed: the ORB journal stays market-lab's own JSON file.
- **API**: `/portfolio`, `/portfolio/kite/*`, `/portfolio/paper`, `/alerts`, `/strategies/lab/journal`. Jobs: `portfolio.signals` and `lab.import`. Scheduled tasks: `alerts.quotes`, `alerts.news`, `alerts.options`, `lab.paper` and `lab.extend` ([API.md](../API.md)).
- **Settings**: `UTP_MARKETLAB_DIR` and `UTP_LAB_EXTEND_DAILY` ([CONFIGURATION.md](../CONFIGURATION.md)).
- **Navigation**: Portfolio → Holdings, Paper Trading and Alerts are live.

### Deliberate differences from the originals
- **Alerts no longer need an open window.** MIT checked rules only while a page streamed quotes, and the radar only while its tab was open and refreshing.
- **A repeating price rule fires once per crossing.** It re-arms when the price goes back across the level. MIT fired it on every quote batch, every few seconds, while the price stayed beyond the level.
- **Price rules are checked only while NSE trades** (or on the Demo provider), so stale prices after the close never fire alerts.
- **The ORB journal skips NSE holidays.** market-lab ran it on every weekday.
- **Desktop notifications use the browser's Notification API**, so no native toast dependency was added.
- **tredye's sound settings are not used.** tredye-noti defines `soundOn*` options but never plays a sound.
- **Kite import is admin only**, because the platform uses one Kite login per machine.

## Validation

| Check | Result |
|---|---|
| Backend tests | **187 passed**, 10 skipped (live tests, opt-in) |
| Phase 7 parity (`tests/test_parity_phase7.py`) | **2 passed**. MIT's own `app/alerts.py`, loaded from the original file with a stand-in settings store, and the platform engine on the same 4 quote batches, 4 news items × 3 polls and a results filing: identical alerts (title and message), URLs and rule states. The radar's `maybeAlert`, cut from its `static/index.html` and run with Node: identical notifications over 8 radar results (2 view changes, 2 new event risks) |
| Phase 7 API (`tests/test_phase7_api.py`) | **11 passed**. Covered: lock, save and valuation; the signals job per user; Kite peek/import, admin only, with a fake bridge; paper track/price/close/delete and roles; rule validation; quote alerts fire once, re-arm, and reach only their owner's WebSocket (two users connected); no quote checks while NSE is closed; news, results and radar view alerts; the ORB journal schedule (holidays, hours); the market-lab import adding only missing bars; per-user jobs stay private |
| Migration 0007 | upgrade → downgrade 0006 → upgrade on a scratch database; `alembic check` finds no drift; applied on the verify server at startup |
| Live smoke (`UTP_LIVE_TESTS=1`) | **10 of 10 passed**, including the new Phase 7 test: holdings at Yahoo prices; a strategy tracked from the live NSE NIFTY chain and priced back; a price rule fired by real Yahoo quotes; news rules on the real news feed. Phase 3's NSE announcements check, which failed in Phase 6 on an empty overnight feed, passes again |
| Frontend | `npm run build` passes (type-check and production build) |
| Browser walk-through (verify server, real data, Saturday night) | **Holdings**: RELIANCE, TCS and HDFCBANK entered after turning edits on, valued at Yahoo prices (₹84,621, −16.7 %); signals job 3/3 with "trim (too big)" against the 15 % cap, review levels and scores. **Options Radar**: NIFTY from the live chain; "＋ Track" on Bull Call Spread → Paper Trading showed it (lot 75, entry −₹6,825, live −₹59 at mid); Close moved it to Closed with its P&L. "Alert on view change" made the NIFTY rule. **ORB journal tab**: empty, as expected on a weekend. **Alerts**: rules added through the symbol search. On the Demo provider (NSE closed) "RELIANCE above 1,000" fired within 30 s with no Alerts window watching RELIANCE: "RELIANCE is at ₹1,782.09 (+0.44% today)". The bell counted 1, then 2; the pop-up for "TCS above 100.00" appeared; the alerts list and "last fired" updated live; Mark all read cleared the bell. The page correctly reported that this browser blocks notifications. **Jobs**: `lab.import` on the real market-lab folder: 1,032 files, 0 errors, 2 series extended by 6,226 bars (this verify store already held most of the same Yahoo history from Phase 6). No console errors from this server run |
| Originals unchanged | All six projects checked with `git status`: no changes. market-lab's `data/` folder (1,033 files) has the same names, sizes and times before and after the import. No bytecode written in MIT (parity runs use `python -B -I`) |

### Fixes made during validation
- **One user's job result could reach another user.** This affected `portfolio.signals` and Phase 4's fund analysis:
  - The job runner reused a finished identical job for 20 s regardless of who asked, so a second user received the first user's portfolio signals.
  - Fund analysis took `user_id` from the job request, so `POST /jobs` could read someone else's funds.
  - Every job's progress went to every window, and `GET /jobs/{id}` returned any job's result.
  The runner now has **per-user jobs**: the caller's own id is passed (a `user_id` in the request is ignored), the reuse key includes the user, progress goes to the caller only, and anyone else gets 404. A test covers all of this.
- **Radar view alerts printed `IV 14.0`** where the radar prints `IV 14`, because JavaScript drops `.0`. Found by the parity test and fixed.
- **SENSEX view alerts** were accepted, but the radar cannot read a BSE chain. They are now refused with the radar's own message.
- **The Alerts page did not refresh when a rule fired** (the bell did). It now reloads on each alert.

## Not done or not validated in Phase 7

- **Kite holdings peek/import is not validated against a live Kite login.** There is none on this PC. It is tested with a fake MCP bridge only.
- **Desktop notifications were not seen on screen.** The app's browser pane blocks notifications, and the page reports that correctly. In a normal browser, allow notifications for the platform's address and turn the option on in Alerts.
- **Order-flow pop-ups were not seen live.** The Tredye feed is unavailable (Phase 5), so the desk runs on its saved snapshot with alerts paused.
- **Not observed running on a weekend** (each is covered by tests):
  - radar view alerts (checked every 2 minutes while NSE trades);
  - the ORB journal filling (09:15–15:35 IST);
  - the daily lab history extension (after 16:00 on trading days).
- **A strong-news alert was not seen live.** The live test runs the news rule on the real feed, but whether a strongly positive or negative RELIANCE story exists at that moment varies.
- **Phone or e-mail delivery is not offered.** None of the originals had it, and it would need an outside service (organisation approval).

## Next: Phase 8 (Validation & final docs)

- An end-to-end pass across all modules with every role, and a final check of every Feature Map row and its stated gaps.
- Items that need the user: a live Kite login (D5), broker credentials for 3-minute order-block bars, Tredye credentials for the live order-flow feed.
- Final documentation and handover. Smaller items noted along the way: the frontend bundle is over 500 kB (the build warns about it).
