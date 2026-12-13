# Phase 8 report: Validation & final docs

_Completed 2026-12-13. Status per feature: [FEATURE_MAP.md](../FEATURE_MAP.md). Overall summary and handover: [FINAL_REPORT.md](FINAL_REPORT.md)._

## What was validated

| Check | Result |
|---|---|
| Backend test suite (unit, API, parity with the originals, role matrix) | **197 passed**, 10 skipped (the live tests, which run only on request) |
| Live smoke tests against NSE, Yahoo, Screener, mfapi, Google News, the PyneCore runtime | 9 of 10 passed in the full run. The news-sources test failed once with an upstream fetch error and passed when rerun |
| Role matrix: every endpoint and job | 163 endpoints and 22 jobs. No token → 401; a lower role → 403, for every route over HTTP (`tests/test_phase8_rbac.py`) |
| Live API pass per role | 213 real requests (every GET endpoint as viewer, trader and admin) on a fresh install. Each role was allowed or refused exactly as the matrix says. The one server error was Kite's "no login" (502), expected on this PC |
| Browser walk-through per role | Every page as viewer (27 in the menu), trader (28) and admin (32), plus the hidden pages opened by address: no console errors, no error notes on allowed pages |
| Clean install from a copy without environments or data | `npm ci`, `npm run build`, `uv sync`, start, first-run setup, users: all worked. Pages that need the original projects (PyneCore corpus, market-lab data, tredye snapshot) say what is missing instead of failing |
| Frontend | `tsc` and `vite build` pass, with no chunk-size warning; `npm audit`: 0 vulnerabilities |
| Database | Migrations 0001–0007 apply from empty on every start of a fresh install; no model changes in Phase 8 |
| Docker | Every build step passes. **The image was not run.** Docker Desktop's virtual machine on this PC restarted each time it saved the built image (three attempts), and again when the app's packages were installed in a plain Python container |
| Original projects | `git status` clean in all six (each is a git repository); market-lab's git-ignored `data/` folder unchanged (same file list, sizes and times as before Phase 7: 1,033 files) |

## Fixes from validation

1. **Docker build would have broken.** There was no `.dockerignore`, so `COPY backend/` and `COPY frontend/` would have put this PC's Windows `.venv` and `node_modules` over the Linux ones installed in the image. Added `.dockerignore` (also keeps `data/`, `.env` and docs out of the image).
2. **Slow first option chain after a start (the open issue since Phase 5).** Root cause found: NSE's edge sometimes ignores a new TCP connection, and Windows only resends the handshake after about 20 seconds. With a 20-second timeout for everything, one ignored connection cost 20 seconds, and two cost 40 or more (28 s and 43.6 s measured). The platform's HTTP clients now give up on a connection after 5 seconds and retry with a fresh one, reads still get 20 seconds. Three cold starts: 7.5 s (one stall, recovered), 2.5 s, 2.5 s. It was not the request throttle: no request waited more than a second for its turn.
3. **Pages above the user's role.** Typing the address of an admin page as a viewer showed the page with a raw "Requires role 'admin'" error. It now says which role the page needs (the server refused the data before and still does).
4. **Production settings guard.** `UTP_ENV=production` now refuses a JWT secret under 32 characters and the memory secrets backend.
5. **D19, sources on every number.** Options Radar, the Day Trade ORB scan and Paper Trading had the data but did not show where the prices came from. They now show the source and fetch time like the other pages (the Paper listing gained a `source` field). D19 is now Integrated.
6. **Frontend bundle.** One 500 kB+ file became per-page chunks loaded on demand (largest 288 kB).

## Found, nothing to fix

- **NSE now redirects its API from `www.nseindia.com` to `www.nseindia.in`.** The platform follows redirects, so every NSE feature kept working (checked live). NSE's home page still refuses the cookie warm-up (403), and the API answers without the cookies.
- **Viewers can keep their own watchlists, holdings and alert rules**, and run read-only analyses. This was the Phase 1 design (personal data is per user, actions that touch shared resources or heavy jobs need trader). The role matrix now makes it explicit, see [SECURITY.md](../SECURITY.md).

## Not validated (needs the user or another machine)

- **Live broker and Kite accounts**: D5 Kite holdings, L10 Angel One, T8 Upstox, and the live order-flow tape T7. No credentials exist on this PC. Each provider is tested with recorded or fake responses. Check a real account from **Data Sources → Test**.
- **Tredye signed-in feed (T9)**: the public feed is gone (404). The desk runs on tredye-noti's saved snapshot until an admin stores the Tredye credentials.
- **Docker image running**: try `docker compose -f deploy/docker-compose.yml up -d --build` on a machine where Docker Desktop is stable.
- **Bull vs Bear (D9)** stays off until organisational approval for the local `claude` CLI.
- **Python dependency audit**: no scanner is installed, and adding one would be a new dependency. `npm audit` is clean.
- **Market-hours behaviour** was covered by tests, not watched live, because this phase ran on a weekend (live quotes and order-flow tape, radar view alerts, the ORB journal).

## Documentation

- New: [SECURITY.md](../SECURITY.md) (roles, role matrix, credentials, production checks) and [FINAL_REPORT.md](FINAL_REPORT.md) (what was consolidated, how it was validated, and what is left for you).
- Updated: FEATURE_MAP (final pass, D19, Docker, roles, HTTP client, UI), TESTING (Phase 8 coverage and results), DEPLOYMENT (Docker status, `.dockerignore`, production checks), CONFIGURATION (`UTP_ENV=production` rules), ARCHITECTURE (Phase 8), API (Paper `source`), README (status and links).
