"""Phase 13: options tools (straddle and IV charts, multi-strike OI, strategy builder)."""
from __future__ import annotations

import math
from datetime import date, datetime

import pytest

from conftest import hdr

SPOT, IV, EXP, TODAY = 25900.0, 13.0, "15-Dec-2026", date(2026, 12, 11)
STRIKES = [25500 + 50 * i for i in range(17)]          # 25500 .. 26300


def _chain(spot=SPOT, iv=IV):
    """A synthetic NSE option-chain-v3 record priced with the radar's own Black-Scholes."""
    from app.options import radar
    t = 4 / 365
    data = []
    for k in STRIKES:
        row = {"strikePrice": k}
        for typ in ("CE", "PE"):
            px = radar.bs_greeks(spot, k, t, iv, typ)["bs_price"]
            row[typ] = {"strikePrice": k, "lastPrice": round(px, 2), "buyPrice1": round(max(px - 0.5, 0.05), 2),
                        "sellPrice1": round(px + 0.5, 2), "impliedVolatility": iv, "openInterest": 1000 + k % 1000,
                        "changeinOpenInterest": 100 if typ == "CE" else -50, "PChange": 1.0, "totalTradedVolume": 10,
                        "underlyingValue": spot}
        data.append(row)
    return {"data": data, "underlyingValue": spot, "timestamp": "11-Dec-2026 15:30:00"}


BHAV = """FinInstrmTp,TckrSymb,TradDt,XpryDt,StrkPric,OptnTp,ClsPric,SttlmPric,OpnIntrst,ChngInOpnIntrst,TtlTradgVol,UndrlygPric,NewBrdLotQty
IDF,NIFTY,{d},2026-12-29,,,26000,26000,1000,10,5,{und},65
IDO,NIFTY,{d},2026-12-15,25900,CE,{ce},{ce},650000,65000,9,{und},65
IDO,NIFTY,{d},2026-12-15,25900,PE,{pe},{pe},1300000,-65000,9,{und},65
IDO,NIFTY,{d},2026-12-15,26000,CE,60,60,130000,0,9,{und},65
IDO,NIFTY,{d},2026-12-15,26000,PE,150,150,65000,0,9,{und},65
STO,RELIANCE,{d},2026-12-29,1300,CE,20,20,500000,0,9,1290,500
"""


def _idx(d: str, und=25910.0, ce=120.0, pe=110.0):
    from app.market_data import fobhav
    return fobhav.parse_rows(BHAV.format(d=d, und=und, ce=ce, pe=pe))


@pytest.fixture
def tools_env(monkeypatch):
    from app.market_data import fobhav
    from app.options import radar, tools
    days = {date(2026, 12, 10): _idx("2026-12-10", 25800, 150, 160), date(2026, 12, 11): _idx("2026-12-11")}
    monkeypatch.setattr(radar, "today_ist", lambda: TODAY)
    monkeypatch.setattr(radar, "expiries", lambda s: [EXP, "22-Dec-2026"] if s in ("NIFTY", "M&M") else [])
    monkeypatch.setattr(radar, "chain", lambda s, e, ttl=30: _chain(SPOT, IV if e == EXP else 14.0))
    monkeypatch.setattr(fobhav, "sessions", lambda n, upto=None: sorted(days)[-n:])
    monkeypatch.setattr(fobhav, "index_for", lambda d: days.get(d))
    monkeypatch.setattr(fobhav, "latest", lambda fetch=True: (date(2026, 12, 11), days[date(2026, 12, 11)]))
    tools.REC.clear()
    yield days
    tools.REC.clear()


def test_implied_vol_round_trip():
    from app.options import radar, tools
    t = 10 / 365
    for typ in ("CE", "PE"):
        px = radar.bs_greeks(25900, 26000, t, 14.0, typ)["bs_price"]
        assert tools.implied_vol(px, 25900, 26000, t, typ) == pytest.approx(14.0, abs=0.01)
    st = sum(radar.bs_greeks(25900, 25900, t, 12.5, k)["bs_price"] for k in ("CE", "PE"))
    assert tools.implied_vol(st, 25900, 25900, t) == pytest.approx(12.5, abs=0.01)
    assert tools.implied_vol(50, 26000, 25900, t, "CE") is None          # below intrinsic (100)
    assert tools.implied_vol(0, 25900, 25900, t) is None


def test_minutes_from_nse_chart_points():
    from app.options import tools
    base = 1796980500                                  # 2026-12-11 09:15 IST, written by NSE as if UTC
    pts = [[(base - 60) * 1000, 1.0],                  # 09:14: before the open, dropped
           [base * 1000, 10.0], [(base + 30) * 1000, 11.0],   # same minute: the last price wins
           [(base + 120) * 1000, 12.0],
           [(base + 6 * 3600 + 16 * 60) * 1000, 99.0]]  # 15:31: after the close, dropped
    m = tools.by_minute(pts)
    assert m == {base: 11.0, base + 120: 12.0}
    rows = tools.merge_minutes({base: 11.0, base + 120: 12.0}, {base + 60: 5.0}, {base + 120: 26000.0})
    # the put first trades at 09:16; the call is carried forward; the future is back-filled
    assert rows == [(base + 60, 11.0, 5.0, 26000.0), (base + 120, 12.0, 5.0, 26000.0)]


def test_contract_ids_and_escaping(monkeypatch):
    from app.options import tools
    assert tools.contract_id("NIFTY", date(2026, 12, 15), "CE", 26000) == "OPTIDXNIFTY15-12-2026CE26000.00"
    assert tools.contract_id("RELIANCE", date(2026, 12, 29), "PE", 1280.5) == "OPTSTKRELIANCE29-12-2026PE1280.50"
    assert tools.contract_id("NIFTY", date(2026, 12, 29), "FUT") == "FUTIDXNIFTY29-12-2026XX0.00"
    seen = []

    class Fake:
        def get(self, path, ttl, referer):
            seen.append(path)
            return {"grapthData": []}
    monkeypatch.setattr(tools, "nse", lambda: Fake())
    tools._chart(tools.contract_id("M&M", date(2026, 12, 29), "CE", 3000))
    assert seen == ["/api/chart-databyindex?index=OPTSTKM%26M29-12-2026CE3000.00"]


def _leg(action, typ, strike, qty=1, price=0.0, iv=13.0):
    return {"action": action, "type": typ, "strike": strike, "qty": qty, "price": price, "iv": iv}


def test_builder_payoff_maths():
    from app.options import tools
    bull = [_leg("BUY", "CE", 26000, 65, 112.0), _leg("SELL", "CE", 26200, 65, 43.55)]
    assert tools.breakevens(bull, 25900) == [26068.45]
    ext = tools.extremes(bull, 25900)
    assert ext["max_profit"] == pytest.approx((200 - 68.45) * 65) and ext["max_loss"] == pytest.approx(-68.45 * 65)
    short_straddle = [_leg("SELL", "CE", 26000, 1, 100), _leg("SELL", "PE", 26000, 1, 90)]
    ext = tools.extremes(short_straddle, 26000)
    assert ext["max_profit"] == 190 and ext["max_loss"] is None and ext["max_loss_note"] == "Unlimited"
    assert tools.breakevens(short_straddle, 26000) == [25810, 26190]
    covered = [_leg("BUY", "UND", None, 1, 26000), _leg("SELL", "CE", 26200, 1, 50)]
    ext = tools.extremes(covered, 26000)
    assert ext["max_profit"] == 250 and ext["max_loss"] == -25950          # capped above; the shares can go to zero
    assert ext["max_loss_at_zero"] and not tools.extremes(bull, 25900)["max_loss_at_zero"]
    # POP: a long call is a coin-toss-minus-premium under a symmetric log move
    assert tools.pop([_leg("BUY", "CE", 26000, 1, 0.0001)], 26000, 0.02) == pytest.approx(50.0, abs=0.1)


def test_builder_matches_the_radar(tools_env, monkeypatch):
    """The same legs give the same breakeven, max profit / loss, POP and Greeks as the radar's strategy card."""
    from app.market_data import fobhav
    from app.options import radar, tools
    monkeypatch.setattr(fobhav, "lot_size", lambda s, fetch=True: None)
    r = radar.analyze("NIFTY", EXP, lite=True)
    checked = 0
    for st in r["strategies"]:
        if st["key"] not in ("bull_call_spread", "bear_put_spread", "iron_condor", "long_straddle"):
            continue
        b = tools.evaluate("NIFTY", EXP, [{**lg, "lots": 1} for lg in st["legs"]], lot=1)
        assert b["breakevens"] == pytest.approx(st["breakevens"], abs=0.01), st["key"]
        if st.get("maxProfit") is not None:
            assert b["max_profit"] == pytest.approx(st["maxProfit"], abs=0.01), st["key"]
        if st.get("maxLoss") is not None:
            assert -b["max_loss"] == pytest.approx(st["maxLoss"], abs=0.01), st["key"]
        if st.get("pop") is not None and st["key"] != "long_straddle":
            assert b["pop"] == pytest.approx(st["pop"], abs=0.5), st["key"]     # the radar rounds to a whole %
        elif st["key"] == "long_straddle":   # the radar doubles the upper tail; the builder adds both tails
            assert b["pop"] == pytest.approx(st["pop"], abs=2.0)
        assert b["greeks"]["delta"] == pytest.approx(st["greeks"]["delta"], abs=0.01), st["key"]
        checked += 1
    assert checked == 4


def test_daily_history_from_bhavcopy(tools_env):
    from app.market_data import fobhav
    from app.options import tools
    hist = [(d, tools_env[d]) for d in sorted(tools_env)]
    idx = tools_env[date(2026, 12, 11)]
    assert set(fobhav.options_of(idx, "NIFTY", "2026-12-15")) == {25900.0, 26000.0}
    assert fobhav.futures_of(idx, "NIFTY")[0]["expiry"] == "2026-12-29"
    st = tools.straddle_daily("NIFTY", date(2026, 12, 15), 25900, hist)
    assert [x["straddle"] for x in st] == [310.0, 230.0]
    exp_t = tools.years_to(date(2026, 12, 15), datetime(2026, 12, 11, 15, 30))
    assert exp_t == pytest.approx(4 / 365)
    assert st[1]["iv"] == pytest.approx(tools.implied_vol(230.0, 25910, 25900, exp_t), abs=0.01)
    atm = tools.atm_iv_daily("NIFTY", date(2026, 12, 15), hist)
    assert [x["strike"] for x in atm] == [25900.0, 25900.0]
    oi = tools.oi_daily("NIFTY", date(2026, 12, 15), [25900.0, 26000.0], hist)
    assert oi["dates"] == ["2026-12-10", "2026-12-11"]
    assert oi["strikes"]["25900"] == {"ce": [10000, 10000], "pe": [20000, 20000]}       # shares ÷ lot 65 = contracts


def test_lot_size_from_bhavcopy(tools_env):
    from app.market_data import fobhav
    assert fobhav.lot_size("NIFTY") == 65 and fobhav.lot_size("RELIANCE") == 500 and fobhav.lot_size("NOPE") is None


def test_tools_endpoints(client, make_user, tools_env, monkeypatch, tmp_path):
    from app.options import tools
    base = 1796980500
    charts = {"CE": [[base * 1000, 100.0], [(base + 60) * 1000, 104.0]],
              "PE": [[base * 1000, 90.0], [(base + 60) * 1000, 88.0]],
              "XX": [[base * 1000, 26000.0]]}
    monkeypatch.setattr(tools, "_chart", lambda ident: charts["XX" if "XX" in ident else ident[-10:-8]])
    viewer = hdr(make_user("tools-viewer", "viewer"))
    assert client.get("/api/v1/options/tools/chain").status_code == 401

    c = client.get("/api/v1/options/tools/chain?symbol=NIFTY", headers=viewer).json()
    assert c["atm"] == 25900 and c["lot"] == 65 and c["lot_source"].startswith("NSE F&O bhavcopy") and len(c["rows"]) == 17

    s = client.get("/api/v1/options/tools/straddle?symbol=NIFTY", headers=viewer).json()
    assert s["strike"] == 25900 and s["future_expiry"] == "2026-12-29" and s["session"] == "2026-12-11"
    assert [m["straddle"] for m in s["minutes"]] == [190.0, 192.0] and s["summary"]["chg"] == 2.0
    assert s["minutes"][0]["spot"] == pytest.approx(26000 * math.exp(-0.07 * tools.years_to(date(2026, 12, 29), datetime(2026, 12, 11, 9, 15))), abs=0.01)
    assert s["minutes"][0]["iv"] and [d["date"] for d in s["daily"]] == ["2026-12-10", "2026-12-11"]
    assert client.get("/api/v1/options/tools/straddle?symbol=NIFTY&strike=25901", headers=viewer).status_code == 400

    iv = client.get("/api/v1/options/tools/iv?symbol=NIFTY", headers=viewer).json()
    assert iv["atm_iv"] == 13.0 and [t["atm_iv"] for t in iv["term"]] == [13.0, 14.0] and len(iv["history"]) == 2
    assert all(r["otm_iv"] == 13.0 for r in iv["smile"])

    oi = client.get("/api/v1/options/tools/oi?symbol=NIFTY&strikes=25900,26000,99999", headers=viewer).json()
    assert oi["strikes"] == [25900, 26000] and oi["totals"]["ce_chg"] == 200 and oi["unit"] == "contracts"
    assert oi["daily"]["dates"] == ["2026-12-10", "2026-12-11"] and tools.REC["NIFTY|15-Dec-2026"]["used"] > 0
    monkeypatch.setattr(tools.mh, "is_open", lambda: True)
    monkeypatch.setattr(tools, "_rec_path", lambda key, day: tmp_path / "oi.json")
    assert tools.record_tick() == {"sampled": ["NIFTY|15-Dec-2026"]}
    oi = client.get("/api/v1/options/tools/oi?symbol=NIFTY&strikes=25900", headers=viewer).json()
    assert oi["intraday"][0]["oi"]["25900"] == [1900, 1900]

    body = {"symbol": "NIFTY", "legs": [{"action": "SELL", "type": "CE", "strike": 26000, "lots": 2},
                                        {"action": "SELL", "type": "PE", "strike": 25800, "lots": 2}]}
    b = client.post("/api/v1/options/tools/builder", json=body, headers=viewer).json()
    assert b["lot"] == 65 and b["legs"][0]["qty"] == 130 and b["legs"][0]["price_from"] == "bid"
    assert b["premium_kind"] == "credit" and b["max_loss_note"] == "Unlimited" and len(b["curve"]) == 161
    assert client.post("/api/v1/options/tools/builder", json={**body, "legs": body["legs"] * 5}, headers=viewer).status_code == 422
    bad = client.post("/api/v1/options/tools/builder", json={"symbol": "NIFTY", "legs": [{"action": "BUY", "type": "CE", "strike": 1}]}, headers=viewer)
    assert bad.status_code == 400 and "not a strike" in bad.json()["error"]["message"]
    assert client.get("/api/v1/options/tools/iv?symbol=ZZZZ", headers=viewer).status_code == 400
