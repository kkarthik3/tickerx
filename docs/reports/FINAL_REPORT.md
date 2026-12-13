# Final report: Unified Trading Platform

_2026-12-13, after Phase 8. Detailed status of every feature: [FEATURE_MAP.md](../FEATURE_MAP.md). Phase reports: [1](PHASE_1_REPORT.md) · [2](PHASE_2_REPORT.md) · [3](PHASE_3_REPORT.md) · [4](PHASE_4_REPORT.md) · [5](PHASE_5_REPORT.md) · [6](PHASE_6_REPORT.md) · [7](PHASE_7_REPORT.md) · [8](PHASE_8_REPORT.md)._

## What was built

The six projects in `D:\Projects\Trading` now run as one application in `unified-trading-platform`: one FastAPI backend, one React UI, one SQLite database (Alembic migrations 0001–0007), one login with roles, one credential store, one job runner and scheduler, and one WebSocket for live updates. The originals were only read, never changed. They stay where they are as references, and some are read in place (the PyneCore corpus, market-lab's saved bars and tredye-noti's last snapshot).

| Original | Features | Integrated | Partial | Excluded |
|---|---|---|---|---|
| dalal-street-dashboard | 19 | 18 | 1 (D5 Kite, needs a Kite login) | – |
| market-intelligence-terminal | 16 | 16 | – | the macOS desktop window of M15 (the ticker itself is in the web app) |
| market-lab | 11 | 10 | 1 (L10 Angel, needs an account) | – |
| options-strategy-radar | 8 | 8 | – | – |
| pynecore-strategies | 4 | 4 | – | recompiling Pine through the paid PyneSys cloud |
| tredye-noti (ported from Node to Python) | 11 | 9 | 2 (T8 Upstox, T9 Tredye feed, both need credentials) | – |
| **Total** | **69** | **65** | **4** | |

Also excluded across all projects, by decision: live order placement (none of the originals placed orders), and the Tauri shell, py2app and LaunchAgent (Mac-only, or never built).

**The four Partial rows are not missing code.** Each is fully ported and tested with recorded or fake responses. Each needs an account that doesn't exist on this PC before it can be validated live.

## How it was validated

- **197 backend tests** (from 38 after Phase 1):
  - unit tests;
  - API tests through FastAPI with a real database;
  - **parity tests** that run each original project's own code (Python read-only in a subprocess, Node for tredye-noti and the radar's page script) and the platform's port on the same inputs, and require identical output;
  - a copy test that checks files reused verbatim still match their originals line by line;
  - a **role matrix** test covering every endpoint and job.
- **10 live smoke tests** against NSE, Yahoo, Screener.in, mfapi.in, Google News and the PyneCore runtime, run in every phase from Phase 2.
- **A browser walk-through every phase**, and in Phase 8 every page as viewer, trader and admin on a clean install.
- **Clean install** from a copy with no environments or data: `npm ci`, build, `uv sync`, start, first-run setup.

## Bugs in the originals fixed in the platform (originals left untouched)

dalal counted today's bulk/block deals twice in a stock's totals (D13). MIT crashed on news items in the stock summary (M12) and fired repeating price alerts on every quote (M14). MIT weighted index contribution equally instead of by free-float market cap (M8). market-lab failed on symbols containing `&`, double-counted the day's move in "sector since" (L3), lost its NIFTY context in Windows worker processes (L5) and ran the ORB journal on NSE holidays (L8). The options radar used the wrong second resistance, crashed on an empty strike filter, priced the protective put without the stock, and drew payoffs without the stock leg (O3). The phase reports list each fix with its test.

## Upstream limits that affect the originals too

- Screener.in's peer table answers 405, so NSE peers are shown instead (D8).
- Wikipedia refuses automated clients, so the research note has no Wikipedia blurb (L9).
- Yahoo omits the current day's daily bar until it finalises it (M2), and has no 1-hour history for 21 recent listings (L11).
- NSE's lot-size endpoint answers 404, so the radar's own lot table is used and labelled (O3). NSE's home page refuses the cookie warm-up, and its API now redirects to `nseindia.in`; both are handled.
- Tredye's public feed is gone (404), so Order Flow runs on the saved snapshot (T9).
- Without a broker, the order-block backtest uses Yahoo 5-minute bars instead of tredye's 3-minute bars (T6).

## What is left for you

| # | Action | Where | Unlocks |
|---|---|---|---|
| 1 | Store broker credentials and press **Test**: Upstox (token or daily OAuth), Angel One (API key, client code, PIN, TOTP secret), Kite Connect | Settings → Credentials, then Data Sources | live quotes and ticks (M1, L10, T8), live order-flow tape (T7), 3-minute bars for the order-block backtest (T6) |
| 2 | Sign in to Kite through the Kite MCP bridge on this PC | Holdings → Kite (admin) | D5 holdings peek and import |
| 3 | Store the Tredye session (`tredye_*` credentials) | Settings → Credentials | T9 live order-flow feed and its alerts |
| 4 | Decide on Bull vs Bear: it sends public facts about a stock to the local `claude` CLI. Only with organisational approval, then set `UTP_DEBATE_ENABLED=true` | `.env` | D9 |
| 5 | Create accounts for other users with the lowest role they need | Settings → Users & Roles | |
| 6 | For anything beyond this PC: `UTP_ENV=production`, a TLS reverse proxy, backups of `data/` | [DEPLOYMENT.md](../DEPLOYMENT.md) | |
| 7 | Try the Docker image on a machine where Docker Desktop is stable (the build steps pass here; the image was never run) | `deploy/` | containers |
| 8 | Optionally scan the Python dependencies with a tool your organisation approves (`npm audit` is clean) | | |

No credential of any kind was entered by me during this work. Every secret listed above is yours to store.

## Where things are

| Topic | Document |
|---|---|
| Install, run, develop | [SETUP.md](../SETUP.md) |
| Deploy, back up, upgrade | [DEPLOYMENT.md](../DEPLOYMENT.md) |
| Settings (`UTP_*`) | [CONFIGURATION.md](../CONFIGURATION.md) |
| Roles, credentials, production checks | [SECURITY.md](../SECURITY.md) |
| Architecture and module map | [ARCHITECTURE.md](../ARCHITECTURE.md) |
| API (live docs at `/api/v1/docs`) | [API.md](../API.md) |
| Database and migrations | [DATABASE.md](../DATABASE.md) |
| Tests and how to run them | [TESTING.md](../TESTING.md) |
| Original → platform, feature by feature | [FEATURE_MAP.md](../FEATURE_MAP.md) |
