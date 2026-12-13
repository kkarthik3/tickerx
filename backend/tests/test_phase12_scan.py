"""Phase 12: spike radar (daily statistics, volume profile, spike rules, events) and the RSI, futures-basis and IV
screeners, on fixed inputs; the API with a fake NSE."""
import json
import time

import numpy as np
import pandas as pd
import pytest

from conftest import hdr


def _daily(n=40, start=100.0, step=1.0):
    idx = pd.date_range("2026-10-01 03:45", periods=n, freq="B", tz="UTC")
    c = start + np.arange(n) * step + np.sin(np.arange(n)) * 2
    return pd.DataFrame({"high": c + 1, "low": c - 1, "close": c, "volume": np.arange(n) * 10.0 + 1000}, index=idx)


def test_daily_statistics():
    from app.analytics.indicators import rsi
    from app.scan.daily import stats
    df = _daily()
    st = stats(df)
    c = df["close"].to_numpy()
    assert st["rsi"] == round(float(rsi(c, 14)[-1]), 2)
    assert st["avg_vol20"] == float(df["volume"].iloc[-20:].mean())
    assert st["hi20"] == float(df["high"].iloc[-20:].max()) and st["lo20"] == float(df["low"].iloc[-20:].min())
    lr = np.diff(np.log(c[-21:]))
    assert st["hv20"] == round(float(lr.std(ddof=1) * np.sqrt(252) * 100), 2)
    assert st["closes"] == [round(float(x), 2) for x in c] and st["last_date"] == "2026-11-25"
    assert stats(df.iloc[:20]) is None                       # needs 21 sessions


def test_volume_profile_and_share():
    from datetime import date
    from app.scan.daily import SLOTS, profile_from, share_at
    frames = []
    for k in range(2):
        rows, idx = [], []
        for d in range(6):                                   # 6 sessions; a U-shaped day: heavy first and last slots
            day = pd.Timestamp("2026-12-01 03:45", tz="UTC") + pd.Timedelta(days=d)
            for s in range(SLOTS):
                idx.append(day + pd.Timedelta(minutes=5 * s))
                rows.append(30.0 if s in (0, SLOTS - 1) else 1.0)
        frames.append(pd.DataFrame({"volume": rows}, index=pd.DatetimeIndex(idx)))
    prof = profile_from(frames, date(2026, 12, 6))           # the session on 6 Dec is "today": left out
    tot = 30 * 2 + (SLOTS - 2)
    assert len(prof) == SLOTS and prof[0] == round(30 / tot, 4) and prof[-1] == 1.0
    assert profile_from(frames, date(2026, 12, 3)) is None   # fewer than 5 sessions
    assert share_at(prof, 5) == prof[0] and share_at(prof, 2.5) == pytest.approx(prof[0] / 2)
    assert share_at(None, 187.5) == 0.5 and share_at(prof, 0) == 0.0 and share_at(prof, 400) == 1.0


STATS = {"UP": {"avg_vol20": 1000.0, "hi20": 105.0, "lo20": 90.0}, "DOWN": {"avg_vol20": 1000.0, "hi20": 120.0, "lo20": 101.0},
         "QUIET": {"avg_vol20": 1000.0, "hi20": 120.0, "lo20": 80.0}, "HIGH52": {"avg_vol20": 1000.0, "hi20": 99.0, "lo20": 80.0}}
CUR = {"UP": {"ltp": 106.0, "pct": 3.0, "volume": 1000, "high52": 150, "low52": 50, "name": "Up Ltd"},
       "DOWN": {"ltp": 100.0, "pct": -1.2, "volume": 400, "high52": 150, "low52": 50},
       "QUIET": {"ltp": 100.0, "pct": 0.2, "volume": 500, "high52": 150, "low52": 50},
       "HIGH52": {"ltp": 150.0, "pct": 2.99, "volume": 100, "high52": 150, "low52": 50}}


def test_spike_rules():
    from app.scan.spikes import evaluate
    oi = {"UP": {"oi": 1100, "oi_pct": 10.0}, "DOWN": {"oi": 1029, "oi_pct": 2.0}, "QUIET": {"oi": 1000, "oi_pct": 9.99}}
    past5 = {"UP": {"ltp": 104.95}, "DOWN": {"ltp": 101.01}, "QUIET": {"ltp": 99.0}}
    past15 = {"DOWN": {"oi": 999}, "QUIET": {"oi": 1000}}
    rows = {r["sym"]: r for r in evaluate(CUR, oi, STATS, 0.5, 187.5, past5, past15)}
    kinds = {s: sorted((x["kind"], x["dir"]) for x in r["spikes"]) for s, r in rows.items()}
    assert kinds["UP"] == [("breakout", "up"), ("day", "up"), ("move", "up"), ("oi", "day"), ("volume", "up")]
    assert rows["UP"]["rvol"] == 2.0 and rows["UP"]["breakout"] == "20-day high" and rows["UP"]["m5"] == 1.0
    assert kinds["DOWN"] == [("breakout", "down"), ("move", "down"), ("oi", "15m")]   # -1.0% in 5 min, OI +3.0% in 15
    assert kinds["QUIET"] == [("move", "up")] and rows["QUIET"]["oi_15m"] == 0.0     # OI 9.99% < 10%
    assert rows["HIGH52"]["breakout"] == "52-week high"                              # 52-week wins over 20-day
    assert ("day", "up") not in kinds["HIGH52"]                                       # 2.99% < 3%
    early = {r["sym"]: r for r in evaluate(CUR, oi, STATS, 0.1, 10)}
    assert early["UP"]["rvol"] == 10.0 and not any(x["kind"] == "volume" for x in early["UP"]["spikes"])  # before 09:30
    assert early["UP"]["m5"] is None                                                  # no samples: no 5-minute move
    assert list(rows)[0] == "UP"                                                      # most spikes first


def test_events_fire_once_and_sudden_moves_repeat():
    from app.scan.spikes import evaluate, new_events
    rows = evaluate(CUR, {}, STATS, 0.5, 187.5, {"UP": {"ltp": 104.0}})
    fired = {}
    first = new_events(rows, fired, 1000.0)
    assert {(e["sym"], e["kind"]) for e in first} >= {("UP", "move"), ("UP", "day"), ("UP", "breakout"), ("UP", "volume")}
    assert new_events(rows, fired, 1500.0) == []                                     # nothing new within 15 minutes
    again = new_events(rows, fired, 1000.0 + 901)
    assert [(e["sym"], e["kind"]) for e in again] == [("UP", "move")]                 # only the sudden move repeats
    assert first[0]["label"] and first[0]["text"]


def test_rsi_screener():
    from app.analytics.indicators import rsi
    from app.scan.screens import rsi_now, rsi_rows, zone
    closes = list(_daily()["close"].round(2))
    assert rsi_now(closes, 200.0) == round(float(rsi(np.array(closes + [200.0]), 14)[-1]), 2)
    assert rsi_now([], 1.0) is None and rsi_now(closes, None) is None
    assert [zone(x) for x in (70, 69.99, 30, 30.01, None)] == ["overbought", "neutral", "oversold", "neutral", None]
    up = [100.0 + i for i in range(30)]
    rows = {r["sym"]: r for r in rsi_rows({"A": {"closes": up, "rsi": 65.0}, "B": {"closes": up[::-1], "rsi": 35.0}},
                                          {"A": {"ltp": 140.0}, "B": {"ltp": 60.0}})}
    assert rows["A"]["zone"] == "overbought" and rows["A"]["cross"] == "into overbought"
    assert rows["B"]["zone"] == "oversold" and rows["B"]["cross"] == "into oversold"


BHAV = """TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,FininstrmActlXpryDt,StrkPric,OptnTp,FinInstrmNm,OpnPric,HghPric,LwPric,ClsPric,LastPric,PrvsClsgPric,UndrlygPric,SttlmPric,OpnIntrst,ChngInOpnIntrst,TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd,SsnId,NewBrdLotQty,Rmks,Rsvd1,Rsvd2,Rsvd3,Rsvd4
2026-12-11,2026-12-11,FO,NSE,STF,1,,RELIANCE,,2027-01-25,,,,R,0,0,0,1300.70,1300.10,0,1284.70,1300.70,67815000,668000,10,0,0,F1,500,,,,,
2026-12-11,2026-12-11,FO,NSE,STF,2,,RELIANCE,,2026-12-29,,,,R,0,0,0,1291.00,1290.30,0,1284.70,1291.00,154922500,-2241000,10,0,0,F1,500,,,,,
2026-12-11,2026-12-11,FO,NSE,STO,3,,RELIANCE,,2026-12-29,,1300,CE,R,0,0,0,10,10,0,1284.70,10,5,1,10,0,0,F1,500,,,,,
2026-12-11,2026-12-11,FO,NSE,STF,4,,DISC,,2026-12-29,,,,D,0,0,0,99.00,99.00,0,100.00,99.00,1000,100,10,0,0,F1,100,,,,,
2026-12-11,2026-12-11,FO,NSE,IDF,5,,NIFTY,,2026-12-29,,,,N,0,0,0,26016.70,26014,0,25921.80,26016.70,180555,0,10,0,0,F1,65,,,,,
"""


def test_futures_basis():
    from app.scan.screens import basis_of, basis_rows, parse_bhav, parse_live_futures
    b = parse_bhav(BHAV)
    assert b["date"] == "2026-12-11" and set(b["rows"]) == {"RELIANCE", "DISC", "NIFTY"}      # options left out
    rel = b["rows"]["RELIANCE"]["futures"]
    assert [f["expiry"] for f in rel] == ["2026-12-29", "2027-01-25"] and rel[0]["close"] == 1291.0
    x = basis_of(1291.0, 1284.7, "2026-12-11", "2026-12-29")
    assert x == {"basis": 6.3, "basis_pct": round((1291 / 1284.7 - 1) * 100, 3), "dte": 18,
                 "ann_pct": round((1291 / 1284.7 - 1) * 100 * 365 / 18, 2)}
    rows = {r["sym"]: r for r in basis_rows(b, {})}
    assert rows["RELIANCE"]["when"] == "close" and rows["RELIANCE"]["next"][0]["expiry"] == "2027-01-25"
    assert rows["RELIANCE"]["fut_oi"] == 67815000 + 154922500 and rows["RELIANCE"]["fut_oi_chg"] == 668000 - 2241000
    assert rows["DISC"]["basis_pct"] == -1.0 and rows["NIFTY"]["kind"] == "index"
    assert [r["sym"] for r in basis_rows(b, {})][-1] == "DISC"                                # biggest premium first
    live = parse_live_futures({"data": [{"underlying": "DISC", "expiryDate": "29-Dec-2026", "lastPrice": 101.0,
                                         "underlyingValue": 100.0, "openInterest": 9}]})
    d = {r["sym"]: r for r in basis_rows(b, live)}["DISC"]
    assert d["when"] == "live" and d["basis_pct"] == 1.0 and d["fut"] == 101.0


def test_iv_percentile_needs_twenty_days():
    from app.scan.screens import iv_percentile, iv_rows
    hist = {f"2026-11-{d:02d}": {"A": float(d)} for d in range(1, 20)}       # 19 days
    assert iv_percentile(hist, "A", 10.5, "2026-12-11") == (None, 19)
    hist["2026-11-20"] = {"A": 20.0}
    assert iv_percentile(hist, "A", 10.5, "2026-12-11") == (50.0, 20)        # 10 of 20 days lower
    hist["2026-12-11"] = {"A": 99.0}                                          # today's own value is not compared
    rows = iv_rows({"day": "2026-12-11", "rows": [{"sym": "A", "atm_iv": 10.5}, {"sym": "B", "atm_iv": 30.0}]}, hist,
                   {"A": {"hv20": 21.0}})
    assert rows[0]["sym"] == "B" and rows[1]["iv_hv"] == 0.5 and rows[1]["iv_pctl"] == 50.0 and rows[0]["iv_hv"] is None


# ---------------------------------------------------------------------- API
@pytest.fixture
def scan_env(monkeypatch):
    from app.market_data.nse import parse_oi_spurts
    from app.scan import daily, screens, spikes

    class FakeNse:
        def index_watch(self, index):
            return CUR

        def oi_spurts(self):
            return parse_oi_spurts({"timestamp": "t", "data": [{"symbol": "UP", "latestOI": 1100, "prevOI": 1000}]})

    fake = FakeNse()
    for mod in ("app.scan.spikes", "app.scan.screens", "app.scan.daily"):
        monkeypatch.setattr(f"{mod}.nse", lambda: fake)
    stats = {k: {**v, "closes": [100.0 + i for i in range(30)], "rsi": 60.0, "hv20": 20.0} for k, v in STATS.items()}
    monkeypatch.setitem(daily.S, "stats", stats)
    monkeypatch.setitem(daily.S, "built_at", "2099-01-01T00:00:00")
    monkeypatch.setattr(daily, "ensure", lambda start=True: None)
    monkeypatch.setattr(screens, "latest_bhav", lambda: screens.parse_bhav(BHAV))
    spikes.R.update(ring=__import__("collections").deque(), events=[], fired={}, day=None, last=None)
    yield
    for f in (screens._iv_file(), screens._hist_file()):
        f.unlink(missing_ok=True)


def test_scan_endpoints(client, admin, make_user, scan_env):
    from app.scan import screens, spikes
    viewer = hdr(make_user("scan-viewer", "viewer"))
    assert client.get("/api/v1/scan/spikes").status_code == 401
    b = client.get("/api/v1/scan/spikes", headers=viewer).json()
    assert len(b["rows"]) == 4 and b["counts"]["breakout"] == 3 and b["kinds"]["oi"] == "OI jump"
    assert b["thresholds"]["move_5m"] == 1.0 and b["sampling"] is False and b["events"] == []
    evs = spikes.tick()                                       # a live sample: day-level spikes become events
    assert {(e["sym"], e["kind"]) for e in evs} >= {("UP", "day"), ("UP", "oi"), ("HIGH52", "breakout")}
    assert len(client.get("/api/v1/scan/spikes", headers=viewer).json()["events"]) == len(evs)
    r = client.get("/api/v1/scan/rsi", headers=viewer).json()
    assert len(r["rows"]) == 4 and r["bands"] == {"overbought": 70.0, "oversold": 30.0}
    bs = client.get("/api/v1/scan/basis", headers=viewer).json()
    assert bs["date"] == "2026-12-11" and len(bs["rows"]) == 3 and bs["sources"][0]["name"].startswith("NSE F&O bhavcopy")
    iv = client.get("/api/v1/scan/iv", headers=viewer).json()
    assert iv["rows"] == [] and iv["scanned_at"] is None and iv["min_days"] == 20
    assert client.post("/api/v1/scan/iv", headers=viewer).status_code == 403       # starting a scan: trader and up
    screens._iv_file().write_text(json.dumps({"rows": [{"sym": "UP", "atm_iv": 30.0}], "day": "2026-12-11",
                                              "scanned_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "of": 4}), encoding="utf-8")
    too = client.post("/api/v1/scan/iv", headers=hdr(admin))
    assert too.status_code == 400 and too.json()["error"]["code"] == "too_soon"
    iv = client.get("/api/v1/scan/iv", headers=viewer).json()
    assert iv["rows"][0]["iv_hv"] == 1.5 and iv["can_rescan_in_s"] > 0


def test_radar_escapes_symbols_with_ampersand(monkeypatch):
    """M&M and GVT&D failed the IV scan: the radar put the symbol into NSE's query string unescaped."""
    from app.options import radar
    seen = []
    monkeypatch.setattr(radar, "nse_get", lambda path, ttl=30: seen.append(path) or {"expiryDates": [], "records": {}})
    radar.expiries("M&M")
    radar.chain("GVT&D", "29-Dec-2026")
    assert seen == ["/api/option-chain-contract-info?symbol=M%26M",
                    "/api/option-chain-v3?type=equities&symbol=GVT%26D&expiry=29-Dec-2026"]
