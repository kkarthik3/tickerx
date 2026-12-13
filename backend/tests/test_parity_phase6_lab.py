"""Phase 6 parity: market-lab's strategy lab.

- The lab modules copied from ``market-lab/lab`` are the originals, definition by definition. Only the
  definitions listed in ``PATCHED`` differ (where market-lab globbed its own ``data/bars`` folder or called
  Yahoo directly), and every listed patch must still be needed (the list cannot go stale).
- The bar adapter (``app/strategies/lab/bars.py``) gives the engines the same frames market-lab's ``bars.py``
  built from Yahoo: the same candles go to market-lab's real ``download``/``save``/``load`` (Yahoo answered by a
  stub) and to the platform bar store; the frames, an intraday engine run (39 strategies × 3 trend filters ×
  8 exits, NIFTY context included), a swing run (23 strategies), and the chart trades of both systems must match.
"""
from __future__ import annotations

import ast
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from tests.test_parity import run_original
from tests.test_parity_phase3 import LAB, _norm

PLATFORM_LAB = Path(__file__).resolve().parent.parent / "app" / "strategies" / "lab"
COPIED = ["engine.py", "features.py", "strategies.py", "analyze.py", "adaptive.py", "gaps.py", "regime.py", "report.py",
          "swing.py", "swing_pf.py", "swing_an.py", "swing_live.py", "live.py"]
# top-level definitions (or import lines) that differ from market-lab, and why
PATCHED = {
    "swing.py": {"run_all"},                 # symbols from the bar store, not glob('data/bars/1d/*.pkl')
    "swing_pf.py": {"panels"},               # same
    "swing_an.py": {"import:from . import bars as B", "ew_index"},   # same; market-lab imported bars by path
    "swing_live.py": {"import:from . import _market as M", "scan",          # same, and the platform's sector file
                      "build_summary", "stock_profile", "summary"},     # (M.CLASSIFICATION) for data/classification.json
    "live.py": {"import:from . import _market as M", "bars"},        # candle service instead of a direct Yahoo call
}


def _defs(path: Path) -> dict[str, str]:
    out = {}
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out[node.name] = ast.dump(node)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            out["import:" + ast.unparse(node)] = ""
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            tg = node.targets[0] if isinstance(node, ast.Assign) else node.target
            out["assign:" + ast.unparse(tg)] = ast.dump(node)
        elif isinstance(node, ast.Expr) and isinstance(getattr(node, "value", None), ast.Constant):
            out["docstring"] = ast.dump(node)
        else:
            out[f"stmt:{ast.unparse(node)[:60]}"] = ast.dump(node)
    return out


@pytest.mark.parametrize("name", COPIED)
def test_lab_modules_are_market_labs(name: str):
    orig = LAB / "lab" / name
    if not orig.exists():
        pytest.skip(f"original not found: {orig}")
    a, b = _defs(orig), _defs(PLATFORM_LAB / name)
    changed = {k for k in set(a) | set(b) if a.get(k) != b.get(k)}
    # an import line that was replaced shows up twice (old and new); count the new one
    changed = {k for k in changed if not (k.startswith("import:") and k in a and k not in b)}
    assert changed == PATCHED.get(name, set()), f"{name}: unexpected differences {sorted(changed ^ PATCHED.get(name, set()))}"


# ---------------------------------------------------------------------- data adapter and engines
IST = "Asia/Kolkata"


def _intraday(seed: int, days: int, base: float, drift: float) -> dict:
    """5-minute bars for ``days`` weekday sessions, plus a 09:10 and a 15:30 bar a day that the lab must drop."""
    rng = np.random.default_rng(seed)
    t: list[int] = []
    day = pd.Timestamp("2026-10-01 09:15", tz=IST)
    while len(t) < days * 77:
        if day.weekday() < 5:
            t.append(int((day - pd.Timedelta(minutes=5)).timestamp()))
            t += [int((day + pd.Timedelta(minutes=5 * i)).timestamp()) for i in range(75)]
            t.append(int((day + pd.Timedelta(minutes=375)).timestamp()))
        day += pd.Timedelta(days=1)
    n = len(t)
    c = base * np.exp(np.cumsum(rng.normal(drift, 0.0022, n)))
    o = np.r_[c[0], c[:-1]] * (1 + rng.normal(0, 0.0006, n))
    h = np.maximum(o, c) * (1 + rng.uniform(0, 0.0015, n))
    lo = np.minimum(o, c) * (1 - rng.uniform(0, 0.0015, n))
    v = rng.integers(1_000, 90_000, n).astype(float)
    return {"t": t, "o": o.round(2).tolist(), "h": h.round(2).tolist(), "l": lo.round(2).tolist(), "c": c.round(2).tolist(),
            "v": v.tolist()}


def _daily(seed: int, n: int, base: float, drift: float) -> dict:
    rng = np.random.default_rng(seed)
    days = pd.bdate_range(end="2026-10-30", periods=n, tz=IST) + pd.Timedelta(hours=9, minutes=15)
    t = [int(d.timestamp()) for d in days]
    c = base * np.exp(np.cumsum(rng.normal(drift, 0.016, n)))
    o = np.r_[c[0], c[:-1]] * (1 + rng.normal(0, 0.004, n))
    h = np.maximum(o, c) * (1 + rng.uniform(0, 0.012, n))
    lo = np.minimum(o, c) * (1 - rng.uniform(0, 0.012, n))
    v = rng.integers(100_000, 5_000_000, n).astype(float)
    return {"t": t, "o": o.round(2).tolist(), "h": h.round(2).tolist(), "l": lo.round(2).tolist(), "c": c.round(2).tolist(),
            "v": v.tolist()}


SERIES = {
    "NIFTY": {"5m": _intraday(1, 10, 24000, 0.00004), "1d": _daily(2, 620, 15000, 0.0006)},
    "RELIANCE": {"5m": _intraday(3, 10, 1300, 0.00002), "1d": _daily(4, 620, 900, 0.0009)},
}
YAHOO = {"NIFTY": "^NSEI", "RELIANCE": "RELIANCE.NS"}

ORIGINAL = """
import sys, types, tempfile, urllib.parse
from pathlib import Path
from zoneinfo import ZoneInfo
m = types.ModuleType('sm.market')
m.IST = ZoneInfo('Asia/Kolkata')
m.DATA = Path(tempfile.mkdtemp())          # the real sm/market.py would write into market-lab/data
def get_json(url, *a, **k):                 # Yahoo's chart API, answered from the test's candles
    y = urllib.parse.unquote(url.split('/chart/')[1].split('?')[0])
    tf = url.split('interval=')[1].split('&')[0]
    d = inp['yahoo'][y][tf]
    return {'chart': {'result': [{'timestamp': d['t'], 'indicators': {'quote': [
        {'open': d['o'], 'high': d['h'], 'low': d['l'], 'close': d['c'], 'volume': d['v']}]}}]}}
m.get_json = get_json
m.get = lambda *a, **k: (_ for _ in ()).throw(RuntimeError('network disabled in parity test'))
import sm
sys.modules['sm.market'] = m
sm.market = m
import json
import pandas as pd
from lab import bars as B, engine as E, swing as S, live as LV, swing_live as SW
for sym in inp['series']:
    for tf in ('5m', '1d'):
        B.save(sym, tf, B.download(sym, tf))
def rec(df):
    return json.loads(df.assign(t=df.index.astype('int64') // 10**9).to_json(orient='records'))
frames = {f'{s}|{tf}': rec(B.load(s, tf)) for s in inp['series'] for tf in ('5m', '1d')}
E.set_index('5m')
rows = json.loads(pd.DataFrame(E._work(('RELIANCE', '5m', ('D', 'I', 'DI')))).to_json(orient='records'))
swing = S.run_symbol('RELIANCE', S.nifty_table())
ct = LV.chart_trades('RELIANCE', '5m', 'ORB 15m', 'DI', 'rr2')
ct2 = LV.chart_trades('NIFTY', '5m')
st = SW.trades_for('RELIANCE', 'Pullback to 20 EMA', 'trail3')
out = json.loads(json.dumps({'frames': frames, 'rows': rows, 'swing': swing, 'chart': ct, 'chart_index': ct2, 'swing_chart': st},
                           default=lambda o: o.item() if hasattr(o, 'item') else str(o)))
"""


def test_lab_engines_on_platform_bars_match_market_lab(tmp_path, monkeypatch):
    from app.market_data.bars import BarStore
    from app.market_data.models import Candles
    from app.strategies.lab import bars as B
    from app.strategies.lab import engine as E
    from app.strategies.lab import live as LV
    from app.strategies.lab import swing as S
    from app.strategies.lab import swing_live as SW

    payload = {"series": list(SERIES), "yahoo": {YAHOO[s]: v for s, v in SERIES.items()}}
    orig = run_original(LAB, ORIGINAL, payload)

    store = BarStore(tmp_path / "bars")
    for sym, tfs in SERIES.items():
        for tf, d in tfs.items():
            store.merge("yahoo", Candles(B.platform_symbol(sym), tf, np.array(d["t"]), np.array(d["o"]), np.array(d["h"]),
                                         np.array(d["l"]), np.array(d["c"]), np.array(d["v"]), "yahoo", "delayed"))
    monkeypatch.setattr(B, "STORE_ROOT", tmp_path / "bars")
    monkeypatch.setattr(B, "download", lambda sym, tf: (_ for _ in ()).throw(RuntimeError("no network in tests")))
    monkeypatch.setattr(LV, "_CACHE", {})

    def rec(df):
        import json
        return json.loads(df.assign(t=df.index.astype("int64") // 10**9).to_json(orient="records"))

    frames = {f"{s}|{tf}": rec(B.load(s, tf)) for s in SERIES for tf in ("5m", "1d")}
    assert frames == orig["frames"]
    assert len(frames["RELIANCE|5m"]) == 10 * 75            # the 09:10 and 15:30 bars are gone

    E.set_index("5m")
    import json
    rows = json.loads(pd.DataFrame(E._work(("RELIANCE", "5m", ("D", "I", "DI")))).to_json(orient="records"))
    assert len(rows) > 50
    assert rows == orig["rows"]
    assert _norm(S.run_symbol("RELIANCE", S.nifty_table())) == orig["swing"]
    assert _norm(LV.chart_trades("RELIANCE", "5m", "ORB 15m", "DI", "rr2")) == orig["chart"]
    assert _norm(LV.chart_trades("NIFTY", "5m")) == orig["chart_index"]
    monkeypatch.setattr(SW, "_load", lambda sym: (lambda d: d[d.volume > 0])(B.load(sym, "1d")))
    assert _norm(SW.trades_for("RELIANCE", "Pullback to 20 EMA", "trail3")) == orig["swing_chart"]


def test_lab_symbols_follow_the_labs_universe(tmp_path, monkeypatch):
    """The bar store holds series other pages saved; once the lab has downloaded, only its universe counts."""
    import json

    from app.market_data.bars import BarStore
    from app.market_data.models import Candles
    from app.strategies.lab import bars as B
    store = BarStore(tmp_path / "bars")
    for s in ("RELIANCE", "NIFTY 50", "NIFTY MEDIA"):
        store.merge("yahoo", Candles(s, "1d", np.array([1_700_000_000]), *([np.array([1.0])] * 4), np.array([1.0]), "yahoo", "delayed"))
    store.merge("demo", Candles("TCS", "1d", np.array([1_700_000_000]), *([np.array([1.0])] * 4), np.array([1.0]), "demo", "demo"))
    monkeypatch.setattr(B, "STORE_ROOT", tmp_path / "bars")
    monkeypatch.setattr(B, "_lab_dir", lambda: tmp_path / "lab")
    assert B.symbols("1d") == ["NIFTY", "NIFTY MEDIA", "RELIANCE"]        # demo data never counts
    (tmp_path / "lab").mkdir()
    (tmp_path / "lab" / "universe.json").write_text(json.dumps(["RELIANCE"]), encoding="utf-8")
    assert B.symbols("1d") == ["NIFTY", "RELIANCE"]                       # lab indices + its universe
