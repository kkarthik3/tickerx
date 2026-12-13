# Testing

```powershell
.\scripts\test.ps1                         # everything
cd backend; uv run python -m pytest -q     # backend only
cd frontend; npm test                      # frontend unit tests (vitest)
cd frontend; npm run build                 # type-check + production build
```

Tests run against an in-memory SQLite database, a memory secrets backend (the real keyring is never touched), a fixed JWT secret, and a disabled scheduler (see `backend/tests/conftest.py`).

## Test layers

| Layer | What it proves | Where |
|---|---|---|
| Unit | Pure logic: market clock, HTTP cache/retry, indicators and engines (later phases) | `tests/test_core_units.py`, … |
| API / integration | Endpoints end to end through FastAPI, including auth, roles, DB and WebSocket | `tests/test_auth.py`, `test_admin_rbac.py`, `test_jobs_scheduler.py`, `test_system_ws_db.py`, `test_market_api.py`, `test_phase3_api.py` … `test_phase6_api.py` (fake NSE, Screener, news and price sources, Demo provider, fake candles; a fake Claude CLI; the real PyneCore runtime when installed) |
| Parity (from Phase 2) | Ported logic gives the same results as the original project's own code on the same inputs. The original is run read-only in a subprocess (`python -B -I`, no bytecode written; Node for tredye) | `tests/test_parity.py` |
| Role matrix (Phase 8) | Every endpoint's and job's minimum role matches the reviewed list, and is enforced over HTTP (401 without a token, 403 below the role) | `tests/test_phase8_rbac.py`, `tests/fixtures/role_matrix.txt` |
| Live smoke (from Phase 2) | Real calls to Yahoo, NSE and the public stock lists; opt-in, needs network | `tests/test_live.py`; run with `$env:UTP_LIVE_TESTS = "1"` |
| Frontend unit (from Phase 9) | Pure UI logic: command-palette matching, ranking and role filtering, live-value flash direction, easing | `frontend/src/__tests__/` (`npm test`) |
| UI | Browser walk-through of each phase's workflows | Recorded in each phase report |

## Parity tests

They need the original projects in the folder that contains this project and are skipped when an original is missing. Covered in Phase 2: MIT resampling, Angel TOTP and SmartStream tick decoding, dalal universe build and NSE parsers, tredye Upstox JWT parsing (needs Node).

Covered in Phase 3 (`tests/test_parity_phase3.py`): MIT SMC analysis, MTF views and combination, scanner scoring, indicators, breadth and index contribution, news impact/mood/classification/de-duplication, company-name matching; market-lab session read and structure analysis, Sector Map member rules, statistics, sector series and news tags; dalal FII/DII, deals, announcements and IPO parsers, RSS parsing, tags and short names. market-lab's `sx/market.py` would create a `data` folder inside the original project when imported, so the test replaces it with a stub pointing at a temporary folder.

Covered in Phase 4 (`tests/test_parity_phase4.py`): 16 copied files compared line by line with their originals (only import lines may differ); MIT fundamentals report (default and custom weights), XBRL and Screener importers, 10-question summary in English and Hinglish; dalal technicals, rule score, decision checks, beta, period and calendar returns, worst fall, holding odds, outcome fan, hold simulation, intraday replay, Time Machine helpers and mutual-fund analysis; market-lab research note `build`.

Broker providers (Upstox, Angel One, Kite) are tested with recorded/mocked responses only; check a real account with **Data Sources → Test**.

Covered in Phase 5:
- `tests/test_parity_phase5.py`: options radar (market view, key levels, 12 strategies with payoff/Greeks/POP, OI ladder, screener row) against the original; dalal `plan_trade` / `size_trade` / `risk_check`; market-lab Smart Money replay frames, sector map, 5-minute bars, paths and session reads. market-lab's `sm/market.py` creates a `data` folder at import, so the test turns `Path.mkdir` into a no-op in that subprocess.
- `tests/test_parity_phase5_flow.py` (needs Node): tredye confluence and ranking, order blocks and the actionable OB, funnel and setup score with the three sorts, live tape / intraday path / aggressor, the signal engine over four polls, outcome tracking and the Edge Report. Outputs are compared as JSON with tredye's own engine run by `node`.
- `tests/test_phase5_api.py`: the four desks' endpoints, roles, validation, per-user data, audit, demo order flow, outcomes and the Edge Report from the database.
- `tests/test_live.py`: two Phase 5 smoke tests (NSE option chain, Yahoo 5-minute ORB, NSE F&O list and Yahoo spark; Tredye feed or saved snapshot).

Covered in Phase 6:
- `tests/test_parity_phase6_lab.py`: the 13 lab modules copied from market-lab compared definition by definition (AST); only the declared patches may differ, and each declared patch must still exist. The bar adapter and engines against market-lab itself: the same candles go to market-lab's real `download`/`save`/`load` (Yahoo answered by a stub) and to the platform bar store; frames, an intraday engine run (39 strategies × 3 filters × 8 exits with the NIFTY context), a swing run, intraday and index chart trades and the swing chart trades must be identical. Also: the lab's universe filter.
- `tests/test_parity_phase6_ob.py` (needs Node): tredye's order-block backtest (mulberry32, causal blocks, retest events, simulate, summaries) and the report tables / session split.
- `tests/test_phase6_api.py`: lab endpoints and jobs (roles, missing data), run history and delete rights, the order-block job on fake candles, the PyneCore catalogue from a temporary corpus (inputs, licence, author, libraries, filters, re-index), staging (the corpus is never written; bad names and settings refused), PyneCore CSV parsing, and a real PyneCore run (MACD ReLoaded, with an input override) when the runtime is installed.
- `tests/test_live.py`: one Phase 6 smoke test (order-block backtest on Yahoo 5-minute bars, the lab adapter on Yahoo daily and 5-minute history, a PyneCore backtest on NIFTY 50).

Covered in Phase 7:
- `tests/test_parity_phase7.py`: MIT's own `app/alerts.py` (loaded from the original file with a stand-in settings store) and the platform engine on the same quote batches, news and results: same alerts, texts and rule states. The radar's `maybeAlert`, cut from its `static/index.html` and run with Node, against `view_texts` on a sequence of radar results.
- `tests/test_phase7_api.py`: edit lock, save and valuation; the signals job per user; Kite peek/import (admin only, fake bridge); paper positions (track, price, close, delete, roles); rule validation; quote alerts fire once, re-arm, and reach only their owner's WebSocket; no quote checks while NSE is closed; news, results and radar view alerts; the ORB journal schedule; the market-lab import adding only missing bars; per-user jobs stay private (a forged `user_id` is ignored, another user's job is 404).
- `tests/test_live.py`: one Phase 7 smoke test (holdings at Yahoo prices, a strategy tracked from the live NSE chain and priced back, a price rule fired by real quotes, news rules on the real feed).

Covered in Phase 8:
- `tests/test_phase8_rbac.py`: the role matrix read from the routes equals `tests/fixtures/role_matrix.txt`; only the reviewed routes are public; every non-public route returns 401 without a token, 403 to a viewer when it needs trader or admin, and 403 to a trader when it needs admin; every trader and admin job refuses lower roles; malformed tokens are refused; production refuses a short JWT secret and the memory secrets backend. After a reviewed role change, regenerate the list with `python -m tests.test_phase8_rbac > tests/fixtures/role_matrix.txt` (from `backend/`).
- `tests/test_core_units.py`: the 5-second connect timeout of the shared and NSE HTTP clients.
- `tests/test_phase7_api.py`: the Paper listing names its price source (D19).
- Outside pytest (recorded in the Phase 8 report): a live request to every GET endpoint as viewer, trader and admin on a clean install, a browser walk-through of every page per role, a clean install from a copy, `npm audit`, and the Docker build.

## Results

- Phase 13: [reports/PHASE_13_REPORT.md](reports/PHASE_13_REPORT.md): 228 backend tests pass (8 new: IV round trip, NSE chart minutes, contract identifiers, builder maths, builder matches the radar, daily history and OI units from the bhavcopy, exchange lot sizes, endpoints and roles with a recorded sample); 28 frontend unit tests; all four tabs checked in the browser on live NSE data, in light and dark themes and on a phone.

- Phase 12: [reports/PHASE_12_REPORT.md](reports/PHASE_12_REPORT.md): 220 backend tests pass (9 new (daily statistics, volume profile, every spike rule at its edges, event firing, RSI with the live price, bhavcopy and basis, IV percentile, endpoints and roles, symbol escaping in the radar)); 20 frontend unit tests; radar and all three screeners checked in the browser on live NSE data, including a real 216-stock IV scan.

- Phase 11: [reports/PHASE_11_REPORT.md](reports/PHASE_11_REPORT.md): 211 backend tests pass (9 new: OI Spurts parsing, build-up classes vs options-strategy-radar's rule, mood arithmetic and limits, both endpoints, a failing source, the corrected previous close in Yahoo quotes and Smart Money); 13 frontend unit tests; both pages checked in the browser on live NSE data, desktop and phone.

- Phase 10: [reports/PHASE_10_REPORT.md](reports/PHASE_10_REPORT.md): 203 backend tests pass (6 new: market-lab blocks vs the original code, Tredye level geometry, the block switch and agreement, the funnel endpoint, the copied view files, the bundle); 9 frontend unit tests; the view checked in the browser on desktop and phone.

- Phase 9: [reports/PHASE_9_REPORT.md](reports/PHASE_9_REPORT.md): 9 frontend unit tests pass, frontend builds, every page opens with no console errors (admin, fresh install); backend unchanged (197 tests).

- Phase 8: [reports/PHASE_8_REPORT.md](reports/PHASE_8_REPORT.md): 197 backend tests pass (incl. 9 role-matrix tests), 10 live smoke tests pass (one failed once on an upstream error and passed on rerun), frontend builds with no chunk warning, browser walk-through per role passed.

- Phase 7: [reports/PHASE_7_REPORT.md](reports/PHASE_7_REPORT.md): 187 backend tests pass (incl. 2 Phase 7 parity, 11 Phase 7 API), 10 live smoke tests pass, frontend builds, browser walk-through passed.

- Phase 6: [reports/PHASE_6_REPORT.md](reports/PHASE_6_REPORT.md): 174 backend tests pass (incl. 17 Phase 6 parity, 9 Phase 6 API), 8 of 9 live smoke tests passed (NSE's announcements feed was empty that night; it passed again in Phase 7), frontend builds, browser walk-through passed.

- Phase 5: [reports/PHASE_5_REPORT.md](reports/PHASE_5_REPORT.md): 148 backend tests pass (incl. 9 Phase 5 parity), 8 live smoke tests pass, frontend builds, browser walk-through passed.


- Phase 4: [reports/PHASE_4_REPORT.md](reports/PHASE_4_REPORT.md): 134 backend tests pass (incl. 23 Phase 4 parity), 6 live smoke tests pass, frontend builds, browser walk-through passed.

- Phase 3: [reports/PHASE_3_REPORT.md](reports/PHASE_3_REPORT.md): 97 backend tests pass (incl. 12 parity), 5 live smoke tests pass, frontend builds, browser walk-through passed.

- Phase 2: [reports/PHASE_2_REPORT.md](reports/PHASE_2_REPORT.md): 79 backend tests pass (incl. 5 parity), 3 live smoke tests pass, frontend builds, browser walk-through passed.

## Phase 1 results

See [reports/PHASE_1_REPORT.md](reports/PHASE_1_REPORT.md): 38 backend tests pass, the frontend builds, and the browser walk-through passed.
- Phase 14: [reports/PHASE_14_REPORT.md](reports/PHASE_14_REPORT.md): 240 backend tests pass (12 new: lesson parsing, eight kinds of malformed lesson refused, duplicate IDs and broken related-lesson links refused, every navigation page has a lesson and every lesson points at a real page, endpoints, per-user progress and validation); 34 frontend unit tests (6 new: the lesson Markdown parser, raw HTML kept as text, link targets, quiz scoring, Learn in navigation); the Learn list, a lesson, its quiz, marking done and the page links checked in the browser in light and dark themes and on a phone.
