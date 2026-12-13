"""Phase 5 parity: options-strategy-radar ``analyze`` and dalal's day-trade planning give the same
answers as the originals on the same inputs (the originals run in a separate interpreter; see
``test_parity.run_original``). The tredye-noti order-flow engine is compared in
``test_parity_phase5_flow.py``."""
from __future__ import annotations

import copy
import json
from datetime import date, datetime

import numpy as np

from app.core.config import SOURCE_PROJECTS_DIR

from tests.test_parity import DALAL, run_original

RADAR = SOURCE_PROJECTS_DIR / "options-strategy-radar"
EXPIRIES = ["15-Dec-2026", "22-Dec-2026", "29-Dec-2026", "26-Jan-2027"]
TODAY = "2026-12-11"


def make_chain(seed: int, spot: float, step: int = 50, n: int = 60) -> dict:
    """A synthetic NSE option-chain-v3 ``records`` per expiry (OI walls, IVs, prices, buildup)."""
    rng = np.random.default_rng(seed)
    out = {}
    for j, exp in enumerate(EXPIRIES):
        base = round(spot / step) * step - step * (n // 2)
        rows = []
        for i in range(n):
            k = base + i * step
            iv = round(13 + j * 0.8 + abs(k - spot) / spot * 40 + rng.normal(0, 0.3), 2)
            ce_px = max(0.05, round(max(spot - k, 0) + spot * iv / 100 * 0.04 * np.exp(-abs(k - spot) / (spot * 0.02)), 2))
            pe_px = max(0.05, round(max(k - spot, 0) + spot * iv / 100 * 0.04 * np.exp(-abs(k - spot) / (spot * 0.02)), 2))

            def side(px: float, oi_bias: float) -> dict:
                oi = int(rng.integers(1000, 60000) * oi_bias)
                return {"openInterest": oi, "changeinOpenInterest": int(rng.integers(-oi // 3, oi // 2 + 1)),
                        "impliedVolatility": iv, "lastPrice": px, "buyPrice1": round(px * 0.99, 2),
                        "sellPrice1": round(px * 1.01, 2), "PChange": round(float(rng.normal(0, 20)), 2),
                        "underlyingValue": spot}
            rows.append({"strikePrice": k, "CE": side(ce_px, 3 if k == base + step * (n // 2 + 8) else 1),
                         "PE": side(pe_px, 3 if k == base + step * (n // 2 - 6) else 1)})
        out[exp] = {"data": rows, "timestamp": "11-Dec-2026 15:30:00", "underlyingValue": spot}
    return out


def closes(seed: int, spot: float) -> list[float]:
    rng = np.random.default_rng(seed)
    c = spot * np.exp(np.cumsum(rng.normal(0.0008, 0.01, 125)))
    return [round(float(x), 2) for x in (c / c[-1] * spot * 0.992)]


ORIGINAL = """
import types, datetime as _dt
for name in ('flask', 'requests'):
    m = types.ModuleType(name)
    sys.modules[name] = m
class _F:
    def __init__(self, *a, **k): pass
    def route(self, *a, **k): return lambda f: f
    def run(self, *a, **k): pass
sys.modules['flask'].Flask = _F
for n in ('jsonify', 'request', 'send_from_directory'):
    setattr(sys.modules['flask'], n, None)
class _RE(Exception): pass
sys.modules['requests'].RequestException = _RE
sys.modules['requests'].Session = object
import app
class D(_dt.date):
    @classmethod
    def today(cls): return _dt.date.fromisoformat(inp['today'])
app.date = D
def nse_get(url, params=None):
    if url.endswith('option-chain-contract-info'):
        return {'expiryDates': inp['expiries']}
    return {'records': inp['chains'][params.get('expiry') or inp['expiries'][0]]}
app.nse_get = nse_get
app.yahoo_closes = lambda s: inp['closes']
out = [app.analyze(inp['symbol'], e, lite=inp['lite']) for e in inp['ask']]
"""


def ours(payload: dict, monkeypatch) -> list[dict]:
    from app.options import radar

    def nse_get(path: str, ttl: float = 30):
        if "option-chain-contract-info" in path:
            return {"expiryDates": payload["expiries"]}
        exp = path.split("expiry=")[1] if "expiry=" in path else payload["expiries"][0]
        return {"records": copy.deepcopy(payload["chains"][exp])}
    monkeypatch.setattr(radar, "nse_get", nse_get)
    monkeypatch.setattr(radar, "yahoo_closes", lambda s: list(payload["closes"]))
    monkeypatch.setattr(radar, "today_ist", lambda: date.fromisoformat(payload["today"]))
    return [radar.analyze(payload["symbol"], e, lite=payload["lite"]) for e in payload["ask"]]


FIXED_STRATEGY_FIELDS = ("breakevens", "maxLoss", "pop")


def compare(o: dict, m: dict) -> None:
    assert set(m) - set(o) == {"lot_source", "stock_leg"}
    for k in o:
        if k in ("strategies", "resistance2"):
            continue
        assert m[k] == o[k], k
    assert [s["key"] for s in m["strategies"]] == [s["key"] for s in o["strategies"]]
    for so, sm in zip(o["strategies"], m["strategies"]):
        for k in so:
            if sm["key"] == "protective_put" and k in FIXED_STRATEGY_FIELDS:
                continue
            assert sm[k] == so[k], (sm["key"], k)


def test_radar_analyze_matches_original(monkeypatch):
    for seed, sym, spot, lite in ((1, "NIFTY", 25921.8, False), (2, "BANKNIFTY", 58750.0, False),
                                  (3, "RELIANCE", 1284.7, True)):
        step = 10 if sym == "RELIANCE" else (100 if sym == "BANKNIFTY" else 50)
        payload = {"symbol": sym, "lite": lite, "today": TODAY, "expiries": EXPIRIES,
                   "chains": make_chain(seed, spot, step), "closes": closes(seed, spot),
                   "ask": [None, "22-Dec-2026"]}
        orig = run_original(RADAR, ORIGINAL, payload)
        mine = ours(payload, monkeypatch)
        for o, m in zip(orig, mine):
            compare(o, m)
            # FIX: the second resistance is the biggest call-OI strike above the wall
            grid = {r["strikePrice"]: r for r in payload["chains"][m["expiry"]]["data"]}
            upper = [k for k in grid if k > m["resistance"]]
            assert m["resistance2"] == max(upper, key=lambda k: grid[k]["CE"]["openInterest"])
            pp = next(s for s in m["strategies"] if s["key"] == "protective_put")
            assert pp["breakevens"] == [round(m["spot"] + pp["net"], 2)]
            assert pp["maxLoss"] == round(max(0.0, m["spot"] - pp["legs"][0]["strike"]) + pp["net"], 2)


def test_radar_spot_beyond_strikes_does_not_crash(monkeypatch):
    """The original crashed when a strike filter matched nothing (spot above every listed strike)."""
    from app.options import radar
    payload = {"symbol": "NIFTY", "lite": True, "today": TODAY, "expiries": EXPIRIES,
               "chains": make_chain(4, 25000.0, 50, 20), "closes": [], "ask": [None]}
    for c in payload["chains"].values():
        c["underlyingValue"] = 27000.0
    out = ours(payload, monkeypatch)[0]
    assert len(out["strategies"]) == 12
    monkeypatch.setattr(radar, "nse_get", lambda *a, **k: {})
    try:
        radar.analyze("SENSEX")
    except radar.RadarError as e:
        assert "BSE" in str(e)
    else:
        raise AssertionError("SENSEX should be refused")


# ---------------------------------------------------------------------- dalal day-trade plan
def test_daytrade_plan_size_risk_match_dalal():
    from app.research import analytics as A
    cfg = {"budget": 500000, "cash_buffer_pct": 10, "max_position_pct": 15, "max_order_value": 100000,
           "max_loss_per_trade": 1000, "max_daily_loss": 3000, "max_trades_per_day": 3, "min_reward_risk": 1.5,
           "no_entries_before": "09:30", "no_entries_after": "14:45", "flat_by": "15:10",
           "allow_leverage": False, "blocked": ["YESBANK"]}
    cases = [(2928.4, 2899.1, 2.0, "MIS", []), (1284.7, 1270.0, 1.2, "CNC", [{"max_loss": 900}]),
             (99.5, 98.0, 3.0, "MIS", [{"max_loss": 1}, {"max_loss": 2}, {"max_loss": 3}])]
    payload = {"cfg": cfg, "cases": cases}
    orig = run_original(DALAL, """
from core import analytics as A
out = []
for e, s, r, prod, log in inp['cases']:
    p = A.plan_trade(e, s, r); p['symbol'] = 'X'
    z = A.size_trade(p, inp['cfg'], inp['cfg']['budget'], prod)
    out.append([p, z, A.risk_check(p, z, inp['cfg'], log, '10:05', True)])
""", payload)
    mine = []
    for e, s, r, prod, log in cases:
        p = A.plan_trade(e, s, r)
        p["symbol"] = "X"
        z = A.size_trade(p, cfg, cfg["budget"], prod)
        mine.append([p, z, A.risk_check(p, z, cfg, log, "10:05", True)])
    assert mine == orig


# ---------------------------------------------------------------------- Smart Money (market-lab sm/)
MARKETLAB = SOURCE_PROJECTS_DIR / "market-lab"
# market-lab's sm/market.py creates <market-lab>/data at import; the original must stay untouched, so the
# subprocess turns Path.mkdir into a no-op before importing it (nothing is read from or written there).
ML_PRELUDE = """
import pathlib
pathlib.Path.mkdir = lambda self, *a, **k: None
import pandas as pd
from sm import feed as F, replay as R
def frames(inp):
    out = {}
    for key, rows in inp['bars'].items():
        s, tf = key.split('|')
        idx = pd.to_datetime([r[0] for r in rows], unit='s', utc=True)
        out[(s, tf)] = pd.DataFrame([r[1:] for r in rows], index=idx, columns=['open', 'high', 'low', 'close', 'volume'])
    return out
"""


def sm_bars(seed: int = 9) -> dict:
    """5-minute bars for three sessions and 40 daily bars for 30 stocks and the three indices."""
    rng = np.random.default_rng(seed)
    out = {}
    days = ["2026-12-09", "2026-12-10", "2026-12-11"]
    for i, s in enumerate([f"STK{i:02d}" for i in range(30)] + ["NIFTY", "BANKNIFTY", "SENSEX"]):
        px = float(rng.uniform(100, 3000))
        d1, d5 = [], []
        t = 1793000000 - 40 * 86400
        for k in range(40):
            o = px
            px = max(10.0, px * (1 + rng.normal(0, 0.012)))
            d1.append([t + k * 86400 - 3600 * 5, round(o, 2), round(max(o, px) * 1.006, 2), round(min(o, px) * 0.994, 2), round(px, 2), 0.0])
        for day in days:
            t0 = int(datetime.fromisoformat(f"{day}T09:15:00+05:30").timestamp())
            drift = rng.normal(0, 0.0012)
            for k in range(75):
                o = px
                px = max(10.0, px * (1 + drift + rng.normal(0, 0.002)))
                d5.append([t0 + 300 * k, round(o, 2), round(max(o, px) * 1.001, 2), round(min(o, px) * 0.999, 2), round(px, 2), 0.0])
            d1.append([t0, d5[-75][1], max(r[2] for r in d5[-75:]), min(r[3] for r in d5[-75:]), d5[-1][4], 0.0])
        out[f"{s}|5m"] = d5
        out[f"{s}|1d"] = d1
    return out


def test_smartmoney_replay_frame_and_reads_match_market_lab(monkeypatch):
    import pandas as pd

    from app.smartmoney import feed, replay
    bars = sm_bars()
    meta = {f"STK{i:02d}": {"name": f"Stock {i}", "value_cr": round(10.0 + i, 1), "ffmc": 1e10 * (i + 1)} for i in range(30)}
    industry = {f"STK{i:02d}": ["Banks", "IT - Software", "Pharmaceuticals", "Automobiles", "Oil Gas & Consumable Fuels", ""][i % 6]
                for i in range(30)}
    syms = ["SBIN", "HAL", "SWIGGY", "SUNPHARMA", "BSE", "XYZ", "TCS", "INDIGO"]
    asks = [("2026-12-11", 5), ("2026-12-11", 63), ("2026-12-10", 200), ("2026-12-11", 375)]
    payload = {"bars": bars, "meta": meta, "industry": industry, "syms": syms, "asks": asks,
               "inds": ["Banks", "Pharmaceuticals", "Aerospace & Defense", "Capital Markets", "", "IT - Software"]}
    orig = run_original(MARKETLAB, ML_PRELUDE + """
fr = frames(inp)
R._load = lambda s, tf: fr.get((s, tf))
F.STATE['meta'], F.STATE['industry'] = inp['meta'], inp['industry']
out = {'sec': [F.sector_of(s, i) for s in inp['syms'] for i in inp['inds']],
       'frames': [R.frame(d, m) for d, m in inp['asks']]}
c = fr[('STK03', '5m')]['close']
out['bars5'] = F.bars5(c.iloc[-75:], 1234.5).round(4).reset_index().astype(str).values.tolist()
out['path'] = F.path(c.iloc[-75:], float(c.iloc[-76]))
out['read'] = F._read(fr[('STK05', '5m')].iloc[-75:])
""", payload)
    fr = {}
    for key, rows in bars.items():
        s, tf = key.split("|")
        fr[(s, tf)] = pd.DataFrame([r[1:] for r in rows], index=pd.to_datetime([r[0] for r in rows], unit="s", utc=True),
                                   columns=["open", "high", "low", "close", "volume"])
    monkeypatch.setattr(replay, "_load", lambda s, tf: fr.get((s, tf)))
    monkeypatch.setitem(feed.STATE, "meta", meta)
    monkeypatch.setitem(feed.STATE, "industry", industry)
    replay.clear_cache()
    try:
        c = fr[("STK03", "5m")]["close"]
        mine = {"sec": [feed.sector_of(s, i) for s in syms for i in payload["inds"]],
                "frames": [replay.frame(d, m) for d, m in asks],
                "bars5": feed.bars5(c.iloc[-75:], 1234.5).round(4).reset_index().astype(str).values.tolist(),
                "path": feed.path(c.iloc[-75:], float(c.iloc[-76])),
                "read": feed._read(fr[("STK05", "5m")].iloc[-75:])}
    finally:
        replay.clear_cache()
    assert any(r["read"] for f in mine["frames"] for r in f["stocks"])
    assert json.loads(json.dumps(mine)) == orig
