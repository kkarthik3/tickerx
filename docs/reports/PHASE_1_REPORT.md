# Phase 1 report: Foundation

Date: 2026-12-12. Scope from [ASSESSMENT.md §4](../ASSESSMENT.md): the project skeleton and every cross-cutting service the later modules build on.

## Delivered

- **Backend** (`backend/`, FastAPI, Python 3.12):
  - config, structured logging and the error envelope
  - SQLAlchemy models and Alembic migration `0001`, applied on startup
  - argon2 users, JWT and rotating refresh tokens, login throttling, roles admin/trader/viewer, first-run setup
  - OS-keyring credentials (write-only API), audit log, settings store
  - job runner with dalal semantics (dedupe, join, progress, history), scheduler with DB-backed control
  - one WebSocket hub with topics
  - NSE market clock, shared HTTP client
  - module registry that reports honest integration status
- **Frontend** (`frontend/`, React 19 + Vite + TS):
  - login and first-run setup
  - one sidebar navigation covering every planned module (planned entries are marked with their phase and show an honest placeholder)
  - dashboard with the module status table
  - market clock pill, live-link indicator, background-job tray, light/dark theme
  - admin pages: Users & Roles, Credentials, Background Jobs, Scheduler, Audit Log, My Profile
- **Ops**: `scripts/run.ps1`, `run.sh`, `dev.ps1`, `test.ps1`; `deploy/Dockerfile` and `docker-compose.yml`; `.env.example`.
- **Docs**: README, ARCHITECTURE, API, DATABASE, CONFIGURATION, SETUP, DEPLOYMENT, TESTING, FEATURE_MAP, plus the assessment and six per-project analyses.

## Validation

| Check | Result |
|---|---|
| Backend tests (`uv run python -m pytest -q`) | **38 passed** |
| Covered by those tests | setup once; weak password; login, me, throttling; refresh rotation and replay rejection; logout; password change; preferences; error envelope & request id; role enforcement; user CRUD + audit; last-admin protection; secrets write-only & reserved names; settings; job dedupe/join/reuse/progress/error/history/role; scheduler describe/update/run/role; token pruning; market phases, holidays, session day; HTTP cache bound/TTL/retry/errors; migrations match models; WebSocket auth, subscribe, job push, ping; module status honesty |
| Frontend type-check + production build | Passed |
| Browser walk-through (served by the API on a throwaway env) | First-run setup → dashboard; live WebSocket link; job "Run now" → result in table; scheduler status; planned page placeholder; no console errors; no server errors |
| Bug found and fixed in walk-through | Two WebSocket connections per tab (`realtime.start()` not idempotent) → fixed, verified one connection |

## Environment findings

- Windows **Smart App Control** (enforce mode) blocks unsigned native modules:
  - uv's standalone CPython: `_sqlite3`, `_asyncio`, `_queue` and `_uuid` are blocked.
  - SQLAlchemy's Cython `.pyd` files are blocked.
- Fixes applied:
  - Python 3.12.10 from python.org (PSF-signed) was installed via winget with the owner's approval. uv now prefers system Python.
  - SQLAlchemy is built as pure Python.
  - Both fixes are documented in SETUP.md.
- The `.exe` console launchers inside the venv (e.g. `alembic.exe`) are also blocked. Every documented command therefore uses `python -m <tool>`.

## Not done or not validated in Phase 1

- **Docker image**: written but not built (Docker is not installed here). Containers also need a file-based secrets backend before broker credentials can be stored; this is planned with the broker work in Phase 2.
- **Live NSE holiday calendar**: the fallback 2026 list is in use until the NSE client lands in Phase 2.
- **Frontend unit tests**: vitest is configured but there are no UI unit tests yet. The UI was validated by the browser walk-through.

## Next: Phase 2 (Market data)

1. Provider abstraction with Yahoo, Demo, Angel One, Kite (Connect REST + MCP bridge) and Upstox.
2. Encrypted file secrets backend for containers.
3. NSE client with cookie warm-up and the holiday calendar.
4. NSE+BSE universe.
5. Candles with a Parquet bar store.
6. QuoteHub on the WebSocket.
7. Watchlists.
8. In-app ticker tape.
9. Parity tests against the originals, plus opt-in live smoke tests.
