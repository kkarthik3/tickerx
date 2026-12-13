# Installation, setup and local development

## Requirements

| Tool | Version | Notes |
|---|---|---|
| Python | 3.12 | Use the **python.org** build (`winget install --id Python.Python.3.12 -e --scope user`). See the Smart App Control note below |
| uv | ≥ 0.4 | https://docs.astral.sh/uv/ |
| Node.js | ≥ 22 | Builds the UI |

### Windows Smart App Control

On machines with Smart App Control in enforce mode, unsigned native modules are blocked. Two were hit on the development machine:

- uv's standalone Python builds: `_sqlite3`, `_asyncio`, `_queue` and `_uuid` are unsigned, so `sqlite3` cannot load. The PSF-signed python.org build works, and `pyproject.toml` sets `python-preference = "system"` so uv picks it.
- SQLAlchemy's Cython extensions. `pyproject.toml` builds SQLAlchemy as pure Python (`no-binary-package`), which is functionally identical.

If a module fails with *"An Application Control policy has blocked this file"*, the same approach applies: use a signed build or a pure-Python package.

## Install and run

```powershell
cd D:\Projects\Trading\unified-trading-platform
.\scripts\run.ps1            # builds the UI if needed, syncs Python deps, starts on :8800
```

Manual steps:

```powershell
cd frontend; npm ci; npm run build; cd ..
cd backend; uv sync; uv run python -m app
```

First launch: open http://127.0.0.1:8800 and create the administrator (username plus a password of at least 10 characters). Add more users under **Settings → Users & Roles**.

## Local development

```powershell
.\scripts\dev.ps1
```

This starts the API with auto-reload on :8800 and the Vite dev server on http://localhost:5173, which proxies `/api` and `/ws` to the API.

Code layout:

- `backend/app/core/`: cross-cutting services
- `backend/app/modules.py`: registers each module
- `backend/app/api/v1/`: routers
- `frontend/src/app/nav.ts`: navigation
- `frontend/src/modules/<module>/`: pages

### Adding a module (pattern for every phase)
1. Implement services under `backend/app/<module>/` and routers under `backend/app/api/v1/`.
2. Give its `Module` entry in `modules.py` a `register` function. This mounts the routers and registers jobs and tasks.
3. Add any tables to `db/domain_models.py`, then autogenerate a migration.
4. Add pages under `frontend/src/modules/<module>/` and map their routes in `App.tsx` (`PAGES`).
5. Add tests and update `docs/FEATURE_MAP.md`.

## PyneCore runtime (strategies and indicators)

The PyneCore runner (Strategy Library → PyneCore, Backtests, chart indicators) uses its own Python environment, separate from the platform's, with the versions the `pynecore-strategies` corpus pins in its `uv.lock`:

```powershell
cd D:\Projects\Trading\unified-trading-platform\runtimes\pyne
uv venv --python 3.12 .venv
uv pip install --python .venv -r requirements.txt
```

The platform finds it at `runtimes/pyne/.venv` (override with `UTP_PYNE_PYTHON`) and the corpus at `UTP_PYNECORE_DIR`. Without the runtime, the catalogue still works and runs are refused with a message. Keep `typer` at the pinned 0.27.3: PyneCore 6.12.1's command line fails with newer typer (`No module named typer._types`).

## Throwaway test environment

To try the platform without touching your real data or keyring, create an env file:

```
UTP_DATA_DIR=C:/temp/utp-test
UTP_SECRETS_BACKEND=memory
UTP_JWT_SECRET=any-long-random-string
UTP_PORT=8899
```

Then run `uv run python -m app --env-file C:/temp/utp-test.env`.
