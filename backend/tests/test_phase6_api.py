"""Phase 6 API: strategies and backtesting through FastAPI (roles, validation, run history), the PyneCore
catalogue and output parsing, and a real PyneCore run when the runtime is installed. Candles come from fakes
(no network)."""
from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from tests.conftest import hdr

API = "/api/v1"


def _wait(client, h, jid, timeout=120.0):
    end = time.time() + timeout
    while time.time() < end:
        j = client.get(f"{API}/jobs/{jid}", headers=h).json()
        if j["state"] != "running":
            return j
        time.sleep(0.2)
    raise AssertionError("job did not finish")


def _start(client, h, name, params=None):
    return client.post(f"{API}/jobs", headers=h, json={"name": name, "params": params or {}})


def _fake_candles(monkeypatch, tf_bars: dict[str, int] | None = None):
    """The candle service answers with synthetic NSE sessions (5-minute from 09:15, daily at 09:15 IST)."""
    from app.market_data import bars as barstore
    from app.market_data.models import Candles

    async def get_candles(symbol, tf, bars=500):
        rng = np.random.default_rng(abs(hash((symbol, tf))) % 2**32)
        if tf == "1d":
            days = pd.bdate_range(end="2026-12-11", periods=min(bars, 900), tz="Asia/Kolkata") + pd.Timedelta(hours=9, minutes=15)
            t = np.array([int(d.timestamp()) for d in days])
            step = 0.015
        else:
            mins = int(tf[:-1])
            per = 375 // mins
            t = []
            for d in pd.bdate_range(end="2026-12-11", periods=40, tz="Asia/Kolkata"):
                s = d + pd.Timedelta(hours=9, minutes=15)
                t += [int((s + pd.Timedelta(minutes=mins * i)).timestamp()) for i in range(per)]
            t = np.array(t[-bars:])
            step = 0.002
        n = len(t)
        c = 1000 * np.exp(np.cumsum(rng.normal(0.0003, step, n)))
        o = np.r_[c[0], c[:-1]]
        h = np.maximum(o, c) * (1 + rng.uniform(0, step / 2, n))
        lo = np.minimum(o, c) * (1 - rng.uniform(0, step / 2, n))
        # an impulse every session so the order-block backtest finds blocks
        return Candles(symbol, tf, t, o.round(2), h.round(2), lo.round(2), c.round(2), rng.integers(1000, 90000, n).astype(float),
                       "fake", "delayed")
    monkeypatch.setattr(barstore, "get_candles", get_candles)


# ---------------------------------------------------------------------- strategy lab
def test_lab_endpoints_before_any_research(client, admin, make_user):
    v = make_user("viewer6", "viewer")
    st = client.get(f"{API}/strategies/lab/status", headers=hdr(v)).json()
    assert st["running"] is False and st["files"] == {}
    lists = client.get(f"{API}/strategies/lab/lists", headers=hdr(v)).json()
    assert len(lists["intraday"]) == 39 and len(lists["swing"]) == 23 and "NIFTY" in lists["indices"]
    s = client.get(f"{API}/strategies/lab/summary", headers=hdr(v)).json()
    assert "No intraday research yet" in s["error"] and len(s["list"]) == 39
    sw = client.get(f"{API}/strategies/lab/swing", headers=hdr(v)).json()
    assert "No swing research yet" in sw["error"]
    r = client.get(f"{API}/strategies/lab/trades", headers=hdr(v), params={"symbol": "NIFTY 50", "tf": "1d"})
    assert "intraday system" in r.json()["note"]                    # platform name mapped to market-lab's NIFTY
    assert client.get(f"{API}/strategies/lab/trades", headers=hdr(v),
                      params={"symbol": "RELIANCE", "strat": "Nope"}).status_code == 404
    assert client.get(f"{API}/strategies/lab/trades", headers=hdr(v),
                      params={"symbol": "RELIANCE", "system": "other"}).status_code == 400
    assert client.get(f"{API}/strategies/lab/trades", headers=hdr(v),
                      params={"symbol": "<script>"}).status_code == 400


def test_lab_runs_need_a_trader_and_data(client, admin, make_user):
    v, t = make_user("viewer6b", "viewer"), make_user("trader6b", "trader")
    assert _start(client, hdr(v), "lab.swing").status_code == 403
    assert _start(client, hdr(v), "pyne.run", {"script": "x", "symbol": "Y"}).status_code == 403
    assert _start(client, hdr(t), "pyne.catalog").status_code == 403          # indexing is for admins
    j = _wait(client, hdr(t), _start(client, hdr(t), "lab.swing").json()["id"])
    assert j["state"] == "error" and "Download lab history" in j["error"]
    runs = client.get(f"{API}/strategies/runs", headers=hdr(t), params={"kind": "lab_swing"}).json()["runs"]
    assert runs[0]["status"] == "error" and runs[0]["user_id"] == t["_id"]   # failures are recorded too


# ---------------------------------------------------------------------- run history
def test_run_history_and_delete_rights(client, admin, make_user):
    from app.strategies import runs
    t1, t2 = make_user("trader6c", "trader"), make_user("trader6d", "trader")
    a = runs.record("pyne", "A", {"script": "s"}, "done", {"trades": 3}, {"trades": []}, None, 1.0, t1["_id"])
    b = runs.record("orderblock", "B", {}, "done", {"events": 9}, {"tables": []}, None, 2.0, t2["_id"])
    lst = client.get(f"{API}/strategies/runs", headers=hdr(t1)).json()["runs"]
    assert [r["id"] for r in lst[:2]] == [b, a] and "result" not in lst[0]
    assert [r["id"] for r in client.get(f"{API}/strategies/runs", headers=hdr(t1), params={"kind": "pyne"}).json()["runs"]] == [a]
    assert client.get(f"{API}/strategies/runs", headers=hdr(t1), params={"kind": "bad"}).status_code == 400
    assert client.get(f"{API}/strategies/runs/{a}", headers=hdr(t2)).json()["result"] == {"trades": []}
    assert client.delete(f"{API}/strategies/runs/{a}", headers=hdr(t2)).status_code == 403
    assert client.delete(f"{API}/strategies/runs/{a}", headers=hdr(t1)).status_code == 204
    assert client.delete(f"{API}/strategies/runs/{b}", headers=hdr(admin)).status_code == 204
    assert client.get(f"{API}/strategies/runs/{b}", headers=hdr(admin)).status_code == 404
    log = client.get(f"{API}/audit", headers=hdr(admin)).json()
    assert any(e["action"] == "strategies.run_delete" for e in (log["items"] if isinstance(log, dict) else log))


def test_order_block_backtest_job(client, admin, make_user, monkeypatch):
    t = make_user("trader6e", "trader")
    j = _wait(client, hdr(t), _start(client, hdr(t), "orderflow.ob_backtest", {"symbols": ["RELIANCE"], "days": 0}).json()["id"])
    assert j["state"] == "error" and "days" in j["error"]
    _fake_candles(monkeypatch)
    j = _wait(client, hdr(t), _start(client, hdr(t), "orderflow.ob_backtest",
                                     {"symbols": ["reliance", "SBIN"], "days": 60, "cost": 0.05}).json()["id"])
    assert j["state"] == "done", j["error"]
    res = j["result"]
    assert res["tf"] == "5m" and res["symbols"] == 2 and res["sessions"] > 0 and "not directly comparable" in res["note"]
    assert len(res["tables"]) == 13
    run = client.get(f"{API}/strategies/runs/{res['id']}", headers=hdr(t)).json()
    assert run["kind"] == "orderblock" and run["params"]["symbols"] == ["RELIANCE", "SBIN"]
    assert run["summary"]["events"] == res["events"] and run["result"]["tables"] == res["tables"]


# ---------------------------------------------------------------------- PyneCore catalogue
FAKE_SCRIPT = '''"""
@pyne
"""
from pynecore.lib import close, input, script, strategy, ta
import lib.PineCoders.Tools.v1 as T


@script.strategy('Test Cross', 'TC', overlay=True, initial_capital=100000)
def main(
    src=input(close, title='Source'),
    fast=input.int(9, 'Fast', minval=1),
    mode=input.string(title='Mode', defval='EMA', options=('EMA', 'SMA')),
    on=input.bool(True, 'Enabled'),
):
    v = request.security(None, '1D', close)
    if ta.crossover(ta.ema(src, fast), ta.ema(src, 21)):
        strategy.entry('L', strategy.long)
'''


@pytest.fixture
def fake_corpus(tmp_path, monkeypatch):
    from app.core.config import get_settings
    c = tmp_path / "corpus"
    (c / "scripts").mkdir(parents=True)
    (c / "scripts" / "strategy_test_cross_AbCdEf12.py").write_text(FAKE_SCRIPT, encoding="utf-8")
    (c / "scripts" / "indicator_plain_line_ZyXwVu98.py").write_text(
        "from pynecore.lib import close, plot, script\n\n\n@script.indicator('Plain Line')\ndef main():\n    plot(close)\n",
        encoding="utf-8")
    (c / "scripts" / "notes.py").write_text("x = 1\n", encoding="utf-8")
    pine = c / "assets" / "strategy" / "verified"
    pine.mkdir(parents=True)
    (pine / "test_cross_AbCdEf12.pine").write_text(
        "//@version=5\n// This source code is subject to the terms of the Mozilla Public License 2.0 at https://mozilla.org/MPL/2.0/\n"
        "// © someone\nstrategy('Test Cross')\n", encoding="utf-8")
    monkeypatch.setattr(get_settings(), "pynecore_dir", c)
    return c


def test_pyne_catalogue_from_corpus(client, admin, make_user, fake_corpus, monkeypatch):
    from app.jobs import runner
    monkeypatch.setattr(runner, "REUSE_SECONDS", 0)     # re-index at once (the runner folds double clicks)
    v = make_user("viewer6f", "viewer")
    j = _wait(client, hdr(admin), _start(client, hdr(admin), "pyne.catalog").json()["id"])
    assert j["state"] == "done" and j["result"] == {"scripts": 2, "strategy": 1, "indicator": 1}
    st = client.get(f"{API}/strategies/pyne/status", headers=hdr(v)).json()
    assert st["corpus_found"] and st["catalog"] == {"strategy": 1, "indicator": 1}
    s = client.get(f"{API}/strategies/pyne/catalog/strategy_test_cross_AbCdEf12", headers=hdr(v)).json()
    assert s["title"] == "Test Cross" and s["shorttitle"] == "TC" and s["overlay"] is True
    assert (s["category"], s["licence"], s["author"], s["pine_version"]) == ("verified", "MPL-2.0", "someone", 5)
    assert s["tv_id"] == "AbCdEf12" and s["tv_url"] == "https://www.tradingview.com/script/AbCdEf12/"
    assert s["libraries"] == ["PineCoders.Tools.v1"] and s["uses_security"] is True
    assert [(i["name"], i["type"], i["default"]) for i in s["inputs"]] == [
        ("src", "auto", "close"), ("fast", "int", 9), ("mode", "string", "EMA"), ("on", "bool", True)]
    assert s["inputs"][2]["options"] == ["EMA", "SMA"] and s["inputs"][1]["minval"] == 1
    ind = client.get(f"{API}/strategies/pyne/catalog/indicator_plain_line_ZyXwVu98", headers=hdr(v)).json()
    assert ind["licence"] is None and ind["category"] is None and ind["overlay"] is False
    q = lambda **p: client.get(f"{API}/strategies/pyne/catalog", headers=hdr(v), params=p).json()  # noqa: E731
    assert q(kind="indicator")["total"] == 1 and q(q="someone")["total"] == 1 and q(licence="none")["total"] == 1
    assert q(category="verified")["items"][0]["id"] == "strategy_test_cross_AbCdEf12"
    assert client.get(f"{API}/strategies/pyne/catalog/nope", headers=hdr(v)).status_code == 404
    # re-indexing drops scripts that left the corpus
    (fake_corpus / "scripts" / "indicator_plain_line_ZyXwVu98.py").unlink()
    assert _wait(client, hdr(admin), _start(client, hdr(admin), "pyne.catalog").json()["id"])["result"]["scripts"] == 1
    assert q(kind="indicator")["total"] == 0


def test_pyne_stage_never_writes_the_corpus(client, fake_corpus):
    from app.core.errors import AppError, NotFound
    from app.strategies import pyne
    before = sorted(p.name for p in (fake_corpus / "scripts").iterdir())
    dst = pyne.stage("strategy_test_cross_AbCdEf12", {"fast": 5, "mode": "SMA", "on": False}, {"initial_capital": 50000})
    assert dst.parent == pyne.workdir() / "scripts" and (pyne.workdir() / ".pyne").exists()
    assert dst.with_suffix(".toml").read_text(encoding="utf-8") == (
        "[script]\ninitial_capital = 50000\n[inputs.fast]\nvalue = 5\n[inputs.mode]\nvalue = \"SMA\"\n[inputs.on]\nvalue = false\n")
    assert sorted(p.name for p in (fake_corpus / "scripts").iterdir()) == before
    for bad in ("../x", "strategy_a/b", "notes"):
        with pytest.raises(NotFound):
            pyne.stage(bad)
    with pytest.raises(AppError):
        pyne.stage("strategy_test_cross_AbCdEf12", settings={"api_key": "x"})
    with pytest.raises(AppError):
        pyne.stage("strategy_test_cross_AbCdEf12", inputs={"a]\n[script": 1})


# ---------------------------------------------------------------------- PyneCore output parsing
TRADE_CSV = """Trade #,Bar Index,Type,Signal,Date/Time,Price INR,Contracts,Profit INR,Profit %,Cumulative profit INR,Cumulative profit %,Run-up INR,Run-up %,Drawdown INR,Drawdown %
1,9,Entry long,MacdLong,2021-12-24T09:15:00+0530,1093.75,1,-13.4,-1.23,-13.4,-0.00,91.06,8.33,29.99,2.74
1,38,Exit long,MacdShort,2022-02-04T09:15:00+0530,1080.35,1,-13.4,-1.23,-13.4,-0.00,91.06,8.33,29.99,2.74
2,38,Entry short,MacdShort,2022-02-04T09:15:00+0530,1080.35,1,12.0,1.1,-1.4,0.0,1,1,1,1
"""
STRAT_CSV = """Metric,All INR,All %,Long INR,Long %,Short INR,Short %
Net profit,-647.89,-0.0648,-210.52,-0.021,-437.37,-0.0437
Commission paid,0,,0,,0,
,,,,,,
Percent profitable,,34.88,,27.27,,42.86
Profit factor,0.64,,0.64,,0,
"""
PLOT_CSV = """time,open,high,low,close,volume,SuperTrend,Signal
2021-12-13T03:45:00+00:00,1141.52,1141.8,1109.45,1112.05,12901733,NaN,
2021-12-14T03:45:00+00:00,1110,1120,1100,1115,100,1101.5,1
"""


def test_pyne_output_parsing(tmp_path):
    from app.strategies import pyne
    (tmp_path / "t.csv").write_text(TRADE_CSV, encoding="utf-8")
    tr = pyne.parse_trades(tmp_path / "t.csv")
    assert tr[0] == {"n": 1, "side": "long", "entry_time": "2021-12-24T09:15:00+0530", "entry_price": 1093.75,
                     "entry_signal": "MacdLong", "qty": 1.0, "entry_bar": 9, "profit": -13.4, "profit_pct": -1.23,
                     "exit_time": "2022-02-04T09:15:00+0530", "exit_price": 1080.35, "exit_signal": "MacdShort", "exit_bar": 38}
    assert tr[1]["side"] == "short" and "exit_time" not in tr[1]           # still open
    (tmp_path / "s.csv").write_text(STRAT_CSV, encoding="utf-8")
    st = pyne.parse_stats(tmp_path / "s.csv")
    assert st["Net profit"]["All INR"] == -647.89 and "All %" not in st["Commission paid"]
    assert pyne._stat(st, "Net profit") == -647.89 and pyne._stat(st, "Net profit", "%") == -0.0648
    assert pyne._stat(st, "Percent profitable", "%") == 34.88 and pyne._stat(st, "Sharpe ratio") is None
    (tmp_path / "p.csv").write_text(PLOT_CSV, encoding="utf-8")
    p = pyne.parse_plot(tmp_path / "p.csv")
    assert p == {"time": [1639367100, 1639453500], "series": {"SuperTrend": [None, 1101.5], "Signal": [None, 1.0]}}
    assert pyne.parse_trades(tmp_path / "missing.csv") == [] and pyne.parse_plot(tmp_path / "missing.csv") == {"time": [], "series": {}}


# ---------------------------------------------------------------------- a real PyneCore run
MACD = "strategy_macd_reloaded_strategy_VO6DY8s1"


def test_pyne_run_end_to_end(client, admin, make_user, monkeypatch):
    from app.core.config import get_settings
    from app.strategies import pyne
    corpus = get_settings().pynecore_dir
    if not get_settings().pyne_python.exists() or not (corpus / "scripts" / f"{MACD}.py").exists():
        pytest.skip("PyneCore runtime or corpus not installed")
    before = {p.name: p.stat().st_mtime for p in (corpus / "scripts").iterdir() if p.is_file()}
    _fake_candles(monkeypatch)
    t = make_user("trader6g", "trader")
    j = _wait(client, hdr(t), _start(client, hdr(t), "pyne.run", {"script": MACD, "symbol": "reliance", "tf": "1d", "bars": 800}).json()["id"])
    assert j["state"] == "done", j["error"]
    r = j["result"]
    assert r["symbol"] == "RELIANCE" and r["data"]["bars"] == 800 and r["data"]["source"] == "fake"
    assert r["summary"]["trades"] == len(r["trades"]) > 5 and "net_profit_pct" in r["summary"] and "Net profit" in r["stats"]
    assert all(x["entry_time"].endswith("+0530") for x in r["trades"])     # NSE symbol settings: Asia/Kolkata
    # the input override reaches the script
    j2 = _wait(client, hdr(t), _start(client, hdr(t), "pyne.run", {"script": MACD, "symbol": "RELIANCE", "tf": "1d", "bars": 800,
                                                                   "inputs": {"length": 5, "length1": 50}}).json()["id"])
    assert j2["state"] == "done" and j2["result"]["trades"] != r["trades"]
    run = client.get(f"{API}/strategies/runs/{j2['result']['id']}", headers=hdr(t)).json()
    assert run["kind"] == "pyne" and run["params"]["inputs"] == {"length": 5, "length1": 50} and run["user_id"] == t["_id"]
    # the corpus is never written (pyne run writes a .toml next to the script it runs: the staged copy)
    assert {p.name: p.stat().st_mtime for p in (corpus / "scripts").iterdir() if p.is_file()} == before
    assert (pyne.workdir() / "scripts" / f"{MACD}.toml").exists()
    # an unknown script and demo data are refused
    assert _wait(client, hdr(t), _start(client, hdr(t), "pyne.run", {"script": "strategy_nope", "symbol": "X"}).json()["id"])["state"] == "error"


def test_pyne_ohlcv_helper_is_platform_free():
    """pyne_ohlcv.py runs in the PyneCore runtime, which has no platform packages."""
    src = (Path(__file__).resolve().parent.parent / "app" / "strategies" / "pyne_ohlcv.py").read_text(encoding="utf-8")
    assert "from app" not in src and "import app" not in src
