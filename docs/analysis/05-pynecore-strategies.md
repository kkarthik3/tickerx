# Analysis: pynecore-strategies

Source: `D:/Projects/Trading/pynecore-strategies` (read-only reference).

## What it is
A corpus of TradingView open-source Pine scripts compiled to PyneCore (Pine-semantics bar-by-bar runtime in Python):

| | Bit-exact | Verified | Total | Location |
|---|---|---|---|---|
| Strategies | 384 | 65 | 449 | `scripts/strategy_<name>_<tvid>.py` |
| Indicators | 458 | 13 | 471 | `scripts/indicator_<name>_<tvid>.py` |
| Libraries | | | 85 | `scripts/lib/<Publisher>/<Name>/v<N>.py` |

Original Pine sources: `assets/<type>/<bit-exact|verified>/<stem>.pine` (1,005 files), `assets/lib/index.tsv`, `unavailable.txt` (25 removed).

## Stack
- `pyproject.toml`: `pynesys-pynecore[cli,ccxt]>=6.12` (lock: 6.12.1, ccxt 4.5.92), Python ≥3.11 (`.python-version` 3.13), uv non-package project. No `.venv` present; not installed.
- `tools/compile_assets.py`: recompiles Pine → PyneCore via the paid PyneSys cloud compiler (`config/api.toml`). Not needed at runtime.
- `data/`: 9 SymInfo `.toml` files (Gate BTC/ETH, various TFs); `.ohlcv` caches are gitignored.

## Running
- `pyne data download ccxt:GATE:BTC/USDT@60 --from 2025-09-25` → `data/<name>.ohlcv` + `.toml`.
- `pyne run <script_stem> <data_stem> [--from --to] [--security "1D=<data_stem>"] [--viz] [--list-data]` with `PYNE_NO_LOGO=1`.
- `scripts/lib` is put on the import path automatically. 205 scripts call `request.security`; 55 use libraries.
- Outputs: `output/<script>_trade.csv` (trades), `_strat.csv` (stats), `<script>.csv` (per-bar plots), `_viz.ndjson` (drawings).
- Settings `scripts/<script>.toml` generated on first run; `[script]` strategy settings and `[inputs.<param>]` overrides (`value = ...`).
- Upstream test: 418/449 strategies complete on BTC 15m/1h/4h; 18 need 1–5m data; 10 need other TFs; 2 raise IndexError.

## Programmatic metadata (no execution needed)
Every script has `@script.strategy|indicator|library(...)` on `def main(...)`; inputs are keyword defaults calling `input` / `input.int|float|bool|string|source|timeframe|color(...)`. Python `ast` can extract: type, title, shorttitle, decorator settings, inputs (defval/title/min/max/options/group/tooltip), library imports, `request.security` usage, TV id (last `_` chunk), category (from assets path), licence and author (from `.pine` header).

## Non-crypto data
The engine needs only `<name>.ohlcv` + SymInfo `<name>.toml`. For NSE: `type="stock"`, `currency="INR"`, `timezone="Asia/Kolkata"`, mintick 0.05, sessions 09:15–15:30 Mon–Fri. CSV → `.ohlcv` via `pyne data convert-from` or `OHLCVWriter` (verify after install).

## Licences (important)
Repo is MIT, but per-script sources carry: ~531 MPL-2.0, ~141 CC BY-NC-SA 4.0 (non-commercial), 4 GPL, ~324 none. Compiled `.py` files lost licence headers. The platform must surface licence + author per script and must not redistribute/re-license the corpus; it references the original folder rather than copying it.
