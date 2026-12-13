"""PyneCore strategies and indicators (pynecore-strategies): catalogue, runner, results.

The corpus (449 strategies, 471 indicators, 85 libraries compiled from TradingView Pine Script) is read in
place from ``settings.pynecore_dir`` and never changed or vendored (licences differ per script, see
ASSESSMENT §1.3).

- **Catalogue** (P1): each compiled script's decorator and ``input`` calls are read with ``ast`` (title, short
  title, overlay, inputs with defaults and limits, libraries, ``request.security``); the Pine source next to
  it in ``assets/`` gives the category (bit-exact / verified), licence, author and Pine version; the file
  name ends in the TradingView script id.
- **Runner** (P2, P4): ``pyne run`` in the separate PyneCore runtime (``runtimes/pyne``, versions pinned to the
  corpus's ``uv.lock``) on candles from the platform's candle service, written as an NSE data file
  (Asia/Kolkata, 09:15–15:30, INR, tick 0.05). ``pyne run`` writes a ``.toml`` of every input next to the
  script, so the script being run is copied into the platform's own work folder
  (``<data_dir>/pyne/workdir``) with the caller's input overrides; libraries (``import lib.<Publisher>…``) are
  imported from the corpus's ``scripts`` folder (``PYTHONPATH``, with no bytecode written there). Scripts that call ``request.security`` get the extra timeframes
  ``pyne run --list-data`` asks for, when the platform can serve them.
- **Results** (P3): the trade list, strategy statistics and per-bar plot values that PyneCore writes as CSV.
"""
from __future__ import annotations

import ast
import csv
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.core.errors import AppError, NotFound
from app.core.logging import get_logger

log = get_logger("app.strategies.pyne")
TV_TF = {"1m": "1", "3m": "3", "5m": "5", "15m": "15", "1h": "60", "4h": "240", "1d": "1D", "1w": "1W", "1M": "1M"}
FROM_TV = {v: k for k, v in TV_TF.items()} | {"D": "1d", "W": "1w", "M": "1M", "1": "1m", "60": "1h"}
MAX_PLOT_ROWS = 3000
MAX_TRADES = 5000


def corpus() -> Path:
    return get_settings().pynecore_dir


def workdir() -> Path:
    w = get_settings().data_dir / "pyne" / "workdir"
    for d in ("scripts", "data", "output", "config"):
        (w / d).mkdir(parents=True, exist_ok=True)
    marker = w / ".pyne"
    if not marker.exists():
        marker.write_text('# PyneCore workdir marker\nworkdir_version = "1.0"\n', encoding="utf-8")
    return w


def pyne_exe() -> Path:
    py = get_settings().pyne_python
    return py.with_name("pyne.exe" if os.name == "nt" else "pyne")


def runtime_status() -> dict:
    c, py = corpus(), get_settings().pyne_python
    out = {"corpus": str(c), "corpus_found": (c / "scripts").is_dir(), "python": str(py), "runtime_found": py.exists(),
           "version": None}
    if py.exists():
        try:
            r = subprocess.run([str(py), "-c", "import importlib.metadata as m; print(m.version('pynesys-pynecore'))"],
                               capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
            out["version"] = r.stdout.strip() or None
        except (OSError, subprocess.TimeoutExpired):
            pass
    return out


# ---------------------------------------------------------------------- catalogue (P1)
LICENCES = [("Mozilla Public License 2.0", "MPL-2.0"), ("Creative Commons Attribution-NonCommercial-ShareAlike", "CC BY-NC-SA 4.0"),
            ("CC BY-NC-SA", "CC BY-NC-SA 4.0"), ("GNU General Public License", "GPL"), ("GPL", "GPL")]


def _lit(node: ast.AST) -> Any:
    try:
        return ast.literal_eval(node)
    except (ValueError, SyntaxError, TypeError):
        try:
            return ast.unparse(node)
        except Exception:  # noqa: BLE001
            return None


def _input(name: str, call: ast.Call) -> dict:
    """``input.int(12, 'Title', minval=1)`` → {name, type, default, title, minval, …}."""
    f = call.func
    typ = f.attr if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "input" else "auto"
    kw = {k.arg: _lit(k.value) for k in call.keywords if k.arg}
    args = [_lit(a) for a in call.args]
    d = {"name": name, "type": typ, "default": kw.pop("defval", args[0] if args else None),
         "title": kw.pop("title", args[1] if len(args) > 1 and isinstance(args[1], str) else name)}
    for k in ("minval", "maxval", "step", "options", "tooltip", "group"):
        if k in kw:
            d[k] = list(kw[k]) if k == "options" and isinstance(kw[k], tuple) else kw[k]
    return d


def parse_script(path: Path) -> dict | None:
    """Metadata of one compiled script, from its source alone (nothing is imported or run)."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeDecodeError):
        return None
    info: dict[str, Any] = {"title": None, "shorttitle": None, "overlay": False, "inputs": [], "libraries": []}
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            mod = node.module if isinstance(node, ast.ImportFrom) else node.names[0].name
            if mod and mod.startswith("lib."):   # compiled Pine libraries: ``import lib.<Publisher>.<Name>.v1``
                info["libraries"].append(mod[4:])
        if isinstance(node, ast.FunctionDef) and node.name == "main":
            for dec in node.decorator_list:
                if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute) and dec.func.attr in ("strategy", "indicator", "library"):
                    kw = {k.arg: _lit(k.value) for k in dec.keywords if k.arg}
                    pos = [_lit(a) for a in dec.args]
                    info["title"] = kw.get("title", pos[0] if pos else None)
                    info["shorttitle"] = kw.get("shorttitle", pos[1] if len(pos) > 1 else None)
                    info["overlay"] = bool(kw.get("overlay", False))
            a = node.args
            defaults = a.defaults
            names = [x.arg for x in a.args][len(a.args) - len(defaults):]
            for name, dv in zip(names, defaults):
                if isinstance(dv, ast.Call):
                    info["inputs"].append(_input(name, dv))
    src = path.read_text(encoding="utf-8", errors="replace")
    info["uses_security"] = "request.security" in src
    return info


def _pine_meta(kind: str, stem: str) -> dict:
    base = corpus() / "assets" / kind
    for cat in ("bit-exact", "verified"):
        p = base / cat / f"{stem}.pine"
        if p.exists():
            head = p.read_text(encoding="utf-8", errors="replace")[:4000]
            lic = next((short for text, short in LICENCES if text in head), None)
            m = re.search(r"©\s*([^\r\n]+)", head)
            v = re.search(r"//@version=(\d+)", head)
            return {"category": cat, "licence": lic, "author": m.group(1).strip()[:120] if m else None,
                    "pine_version": int(v.group(1)) if v else None}
    return {"category": None, "licence": None, "author": None, "pine_version": None}


def scan_corpus(job: Any = None) -> list[dict]:
    scripts = corpus() / "scripts"
    if not scripts.is_dir():
        raise AppError(f"PyneCore corpus not found at {corpus()} (setting UTP_PYNECORE_DIR)", status=409, code="pyne_missing")
    files = sorted(p for p in scripts.glob("*.py") if p.name.startswith(("strategy_", "indicator_")))
    out = []
    for i, p in enumerate(files):
        kind, _, stem = p.stem.partition("_")
        info = parse_script(p)
        if info is None:
            continue
        tv = stem.rsplit("_", 1)[-1] if "_" in stem else None
        out.append({"id": p.stem, "kind": kind, "title": (info["title"] or stem)[:200], "shorttitle": info["shorttitle"],
                    "tv_id": tv if tv and len(tv) == 8 else None, "overlay": info["overlay"], "inputs": info["inputs"],
                    "libraries": info["libraries"], "uses_security": info["uses_security"],
                    "path": p.relative_to(corpus()).as_posix(), **_pine_meta(kind, stem)})
        if job is not None and i % 50 == 0:
            job.progress(i, len(files), p.stem)
    return out


def build_catalog(job: Any = None) -> dict:
    from app.db.base import session_scope
    from app.db.domain_models import StrategyCatalog
    rows = scan_corpus(job)
    with session_scope() as db:
        seen = set()
        for r in rows:
            seen.add(r["id"])
            obj = db.get(StrategyCatalog, r["id"])
            if obj is None:
                db.add(StrategyCatalog(**r))
            else:
                for k, v in r.items():
                    setattr(obj, k, v)
        for obj in db.query(StrategyCatalog).all():
            if obj.id not in seen:
                db.delete(obj)
    kinds: dict[str, int] = {}
    for r in rows:
        kinds[r["kind"]] = kinds.get(r["kind"], 0) + 1
    return {"scripts": len(rows), **kinds}


def startup_catalog() -> None:
    """Index the corpus in the background the first time the platform starts with it present."""
    from app.db.base import session_scope
    from app.db.domain_models import StrategyCatalog
    from app.jobs.runner import runner
    if not get_settings().pyne_catalog_on_start or not (corpus() / "scripts").is_dir():
        return
    with session_scope() as db:
        if db.query(StrategyCatalog.id).first() is not None:
            return
    runner().start("pyne.catalog", {})


def catalog_row(o) -> dict:
    return {"id": o.id, "kind": o.kind, "title": o.title, "shorttitle": o.shorttitle, "category": o.category,
            "tv_id": o.tv_id, "tv_url": f"https://www.tradingview.com/script/{o.tv_id}/" if o.tv_id else None,
            "author": o.author, "licence": o.licence, "pine_version": o.pine_version, "overlay": o.overlay,
            "inputs": o.inputs, "libraries": o.libraries, "uses_security": o.uses_security}


# ---------------------------------------------------------------------- data files
def _symbol_toml(name: str, symbol: str, tf: str) -> str:
    days = "\n".join(f'[[opening_hours]]\nday = {d}\nstart = "09:15:00"\nend = "15:30:00"\n' for d in range(5))
    starts = "\n".join(f'[[session_starts]]\nday = {d}\ntime = "09:15:00"\n' for d in range(5))
    ends = "\n".join(f'[[session_ends]]\nday = {d}\ntime = "15:30:00"\n' for d in range(5))
    sym = symbol.replace('"', "")
    return (f'[symbol]\nprefix = "NSE"\ndescription = "{sym}"\nticker = "{sym}"\ncurrency = "INR"\nbasecurrency = "INR"\n'
            f'period = "{TV_TF[tf]}"\ntype = "stock"\nmintick = 0.05\npricescale = 20\nminmove = 1\npointvalue = 1.0\n'
            f'mincontract = 1.0\ntimezone = "Asia/Kolkata"\nsession = "regular"\nvolumetype = "base"\n\n'
            f"{days}\n{starts}\n{ends}")


def data_name(symbol: str, tf: str) -> str:
    return "NSE_" + re.sub(r"[^A-Za-z0-9]+", "_", symbol).strip("_") + "_" + TV_TF[tf]


def write_data(symbol: str, tf: str, bars: int = 5000) -> dict:
    """Candles from the platform candle service → ``<workdir>/data/<name>.csv`` + NSE symbol settings."""
    from app.core import aio
    from app.market_data import bars as barstore
    from app.market_data.models import ProviderError
    if tf not in TV_TF:
        raise AppError(f"unsupported timeframe {tf}", code="bad_timeframe")
    try:
        c = aio.run(barstore.get_candles(symbol, tf, bars), timeout=120)
    except ProviderError as e:
        raise AppError(f"No {tf} candles for {symbol}: {e}", status=502, code="no_candles") from e
    if c.mode == "demo":
        raise AppError("The demo provider has no real history; choose a real data source first.", status=409, code="demo_data")
    w = workdir() / "data"
    name = data_name(symbol, tf)
    for ext in (".ohlcv", ".toml", ".csv"):
        (w / (name + ext)).unlink(missing_ok=True)
    with open(w / f"{name}.csv", "w", newline="", encoding="utf-8") as fh:
        wr = csv.writer(fh)
        wr.writerow(["time", "open", "high", "low", "close", "volume"])
        for row in zip(c.t, c.o, c.h, c.l, c.c, c.v):
            wr.writerow([int(row[0]), float(row[1]), float(row[2]), float(row[3]), float(row[4]), int(row[5])])
    # PyneCore's binary format, written by its own writer with the period given (pyne_ohlcv.py says why)
    r = _runtime([str(Path(__file__).with_name("pyne_ohlcv.py")), str(w / f"{name}.csv"), str(w / f"{name}.ohlcv"),
                  TV_TF[tf]], 120)
    if r.returncode != 0 or not (w / f"{name}.ohlcv").exists():
        raise AppError(f"PyneCore could not convert the candles: {(r.stderr or r.stdout).strip()[-300:]}", status=500,
                       code="pyne_convert")
    (w / f"{name}.toml").write_text(_symbol_toml(name, symbol, tf), encoding="utf-8")
    return {"name": name, "bars": len(c), "source": c.source, "mode": c.mode,
            "from": int(c.t[0]) if len(c) else None, "to": int(c.t[-1]) if len(c) else None}


# ---------------------------------------------------------------------- runner (P2)
def _env() -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("UTP_", "PYNESYS_"))}
    env.update(PYNE_NO_LOGO="1", NO_COLOR="1", PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8",
               PYTHONPATH=str(corpus() / "scripts"), COLUMNS="200", TERM="dumb")
    env.pop("VIRTUAL_ENV", None)
    return env


def _exec(cmd: list[str], timeout: float) -> subprocess.CompletedProcess:
    if not Path(cmd[0]).exists():
        raise AppError("The PyneCore runtime is not installed: see docs/SETUP.md (runtimes/pyne).", status=409,
                       code="pyne_runtime_missing")
    try:
        return subprocess.run(cmd, cwd=workdir(), env=_env(), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired as e:
        raise AppError(f"The script did not finish within {int(timeout)} s.", status=504, code="pyne_timeout") from e


def _pyne(args: list[str], timeout: float) -> subprocess.CompletedProcess:
    """The ``pyne`` command line of the runtime, in the platform's work folder."""
    return _exec([str(pyne_exe()), *args], timeout)


def _runtime(args: list[str], timeout: float) -> subprocess.CompletedProcess:
    """The runtime's Python (for pyne_ohlcv.py)."""
    return _exec([str(get_settings().pyne_python), *args], timeout)


def _toml_value(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'


SETTINGS_KEYS = {"initial_capital", "default_qty_type", "default_qty_value", "commission_type", "commission_value",
                 "slippage", "pyramiding", "margin_long", "margin_short", "process_orders_on_close"}


def stage(script_id: str, inputs: dict | None = None, settings: dict | None = None) -> Path:
    """Copy the script into the work folder with an overrides ``.toml`` (the corpus is never written)."""
    if not re.fullmatch(r"(strategy|indicator)_[A-Za-z0-9_]+", script_id):
        raise NotFound(f"unknown script {script_id}")
    src = corpus() / "scripts" / f"{script_id}.py"
    if not src.exists():
        raise NotFound(f"unknown script {script_id}")
    dst = workdir() / "scripts" / src.name
    shutil.copyfile(src, dst)
    lines = []
    bad = set(settings or {}) - SETTINGS_KEYS
    if bad:
        raise AppError(f"unknown strategy settings: {', '.join(sorted(bad))}", code="bad_settings")
    lines.append("[script]")      # PyneCore requires the section even with no overrides
    lines += [f"{k} = {_toml_value(v)}" for k, v in (settings or {}).items()]
    for k, v in (inputs or {}).items():
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k):
            raise AppError(f"bad input name {k}", code="bad_input")
        lines += [f"[inputs.{k}]", f"value = {_toml_value(v)}"]
    dst.with_suffix(".toml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return dst


def needed_timeframes(script_id: str, data: str, tf: str) -> list[str]:
    """Extra timeframes a script requests (``pyne run --list-data``), as platform timeframes."""
    r = _pyne(["run", f"{script_id}.py", f"{data}.ohlcv", "--list-data"], 120)
    out = set()
    for m in re.finditer(r"@\s*(\d*[SDWM]?)\b", r.stdout):   # "->  NSE:X @ 1D (from library)"
        t = FROM_TV.get(m.group(1).upper())
        if t and t != tf:
            out.add(t)
    return sorted(out)


def _num(x: str) -> float | None:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def parse_trades(path: Path) -> list[dict]:
    """PyneCore's ``*_trade.csv`` (one row per entry and per exit) → one record per trade."""
    if not path.exists():
        return []
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    if not rows:
        return []
    price_col = next((k for k in rows[0] if k.startswith("Price")), "Price")
    profit_col = next((k for k in rows[0] if k.startswith("Profit") and "%" not in k), "Profit")
    trades: dict[str, dict] = {}
    for r in rows:
        t = trades.setdefault(r["Trade #"], {"n": int(r["Trade #"])})
        typ = r.get("Type", "")
        side = "long" if "long" in typ.lower() else "short"
        if typ.lower().startswith("entry"):
            t.update(side=side, entry_time=r["Date/Time"], entry_price=_num(r[price_col]), entry_signal=r.get("Signal"),
                     qty=_num(r.get("Contracts")), entry_bar=int(r["Bar Index"]))
        else:
            t.update(exit_time=r["Date/Time"], exit_price=_num(r[price_col]), exit_signal=r.get("Signal"),
                     exit_bar=int(r["Bar Index"]))
        t.update(profit=_num(r[profit_col]), profit_pct=_num(r.get("Profit %")))
    return sorted(trades.values(), key=lambda x: x["n"])[:MAX_TRADES]


def parse_stats(path: Path) -> dict:
    if not path.exists():
        return {}
    out = {}
    with path.open(encoding="utf-8") as fh:
        rd = csv.reader(fh)
        head = next(rd, None)
        if not head:
            return {}
        cols = head[1:]
        for r in rd:
            if not r or not r[0]:
                continue
            out[r[0]] = {c: _num(v) for c, v in zip(cols, r[1:]) if v != ""}
    return out


def _epoch(x: str) -> int | None:
    from datetime import datetime
    try:
        return int(datetime.fromisoformat(x.replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


def parse_plot(path: Path) -> dict:
    """Per-bar ``plot()`` values (``<script>.csv``) as chart series: ``{"time": [epoch s], "series": {name: [v]}}``,
    the last ``MAX_PLOT_ROWS`` bars, NaN as null. The OHLCV columns PyneCore repeats there are dropped."""
    if not path.exists() or path.stat().st_size == 0:
        return {"time": [], "series": {}}
    with path.open(encoding="utf-8") as fh:
        rd = csv.reader(fh)
        head = next(rd, None) or []
        data = list(rd)[-MAX_PLOT_ROWS:]
    skip = {"time", "open", "high", "low", "close", "volume"}
    cols = [(i, h) for i, h in enumerate(head) if h.lower() not in skip]
    series: dict[str, list] = {}
    for i, h in cols:
        vals = []
        for r in data:
            v = _num(r[i]) if i < len(r) else None
            vals.append(None if v is None or v != v or v in (float("inf"), float("-inf")) else round(v, 6))
        if any(v is not None for v in vals):
            series[h] = vals
    return {"time": [_epoch(r[0]) for r in data], "series": series}


def _stat(stats: dict, metric: str, unit: str = "") -> float | None:
    """The "All" column of a statistic: ``All %`` or the money column (``All INR``, ``All USD`` …)."""
    row = stats.get(metric) or {}
    for col, v in row.items():
        if col.startswith("All") and (col.endswith("%") if unit == "%" else not col.endswith("%")):
            return v
    return None


def run(script: str, symbol: str, tf: str = "1d", bars: int = 5000, inputs: dict | None = None,
        settings: dict | None = None, job: Any = None) -> dict:
    """Backtest a strategy (or run an indicator) on NSE candles; the run is stored in ``backtest_runs``.
    ``script`` is the compiled script's name (catalogue id), e.g. ``strategy_macd_reloaded_strategy_VO6DY8s1``."""
    script_id = script
    from app.db.base import session_scope
    from app.db.domain_models import StrategyCatalog

    from . import runs
    symbol = symbol.strip().upper()
    if not (1 <= int(bars) <= 20000):
        raise AppError("bars must be between 1 and 20000", code="bad_bars")
    if tf not in TV_TF:
        raise AppError(f"unsupported timeframe {tf}", code="bad_timeframe")
    with session_scope() as db:
        cat = db.get(StrategyCatalog, script_id)
        title = cat.title if cat else script_id
        uses_security = bool(cat.uses_security) if cat else True
    params = {"script": script_id, "symbol": symbol, "tf": tf, "bars": bars, "inputs": inputs or {},
              "settings": settings or {}}
    with runs.recorded("pyne", f"{title} · {symbol} {tf}", params, job) as rec:
        t0 = time.time()
        if job is not None:
            job.progress(0, 3, f"candles {symbol} {tf}")
        main = write_data(symbol, tf, bars)
        stage(script_id, inputs, settings)
        security_args, security = [], []
        if uses_security:
            for t in needed_timeframes(script_id, main["name"], tf):
                extra = write_data(symbol, t, bars)
                security.append({"tf": t, **extra})
                security_args += ["--security", f"{TV_TF[t]}={extra['name']}"]
        out = workdir() / "output"
        for p in out.glob(f"{script_id}*"):
            p.unlink(missing_ok=True)
        if job is not None:
            job.progress(1, 3, "running the script")
        r = _pyne(["run", f"{script_id}.py", f"{main['name']}.ohlcv", *security_args], get_settings().pyne_timeout)
        log_tail = "\n".join((r.stdout + "\n" + r.stderr).strip().splitlines()[-30:])
        if r.returncode != 0:
            msg = next((ln for ln in reversed((r.stderr or r.stdout).splitlines()) if ln.strip()), "PyneCore failed")
            raise AppError(f"The script stopped: {msg.strip()[:300]}", status=422, code="pyne_failed")
        if job is not None:
            job.progress(2, 3, "reading results")
        trades = parse_trades(out / f"{script_id}_trade.csv")
        stats = parse_stats(out / f"{script_id}_strat.csv")
        plot = parse_plot(out / f"{script_id}.csv")
        rec["summary"] = {"trades": len(trades), **{k: v for k, v in {
            "net_profit": _stat(stats, "Net profit"), "net_profit_pct": _stat(stats, "Net profit", "%"),
            "win_pct": _stat(stats, "Percent profitable", "%"), "profit_factor": _stat(stats, "Profit factor"),
            "max_drawdown": _stat(stats, "Max equity drawdown"),
            "max_drawdown_pct": _stat(stats, "Max equity drawdown", "%"),
            "sharpe": _stat(stats, "Sharpe ratio"), "buy_hold_pct": _stat(stats, "Buy & hold return", "%")}.items()
            if v is not None}}
        rec["result"] = {"data": main, "security": security, "trades": trades, "stats": stats, "plot": plot,
                         "log": log_tail, "kind": script_id.split("_", 1)[0]}
        seconds = round(time.time() - t0, 1)
    return {"id": rec["id"], "script": script_id, "title": title, "symbol": symbol, "tf": tf,
            "summary": rec["summary"], **rec["result"], "seconds": seconds}
