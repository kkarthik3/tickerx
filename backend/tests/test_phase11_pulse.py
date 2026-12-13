"""Phase 11: OI Flow (NSE OI Spurts + options-strategy-radar's build-up rule), Pulse (mood from today's tape), and
the fix for Yahoo's stale previous close on indices."""
import httpx
import pytest

from conftest import hdr

# NSE OI Spurts (underlyings), shaped as NSE serves it
SPURTS = {"timestamp": "11-Dec-2026 15:45:12", "currTradingDate": "11-Dec-2026", "prevTradingDate": "10-Dec-2026", "data": [
    {"symbol": "LONGUP", "latestOI": 1200, "prevOI": 1000, "volume": 50, "futValue": 2e9, "optValue": 9e9, "premValue": 1e8, "underlyingValue": 101},
    {"symbol": "SHORTUP", "latestOI": 1300, "prevOI": 1000, "volume": 50, "futValue": 1e9, "optValue": 1e9, "premValue": 1e7, "underlyingValue": 95},
    {"symbol": "COVER", "latestOI": 800, "prevOI": 1000, "volume": 50, "futValue": 1e9, "optValue": 1e9, "premValue": 1e7, "underlyingValue": 104},
    {"symbol": "UNWIND", "latestOI": 900, "prevOI": 1000, "volume": 50, "futValue": 1e9, "optValue": 1e9, "premValue": 1e7, "underlyingValue": 98},
    {"symbol": "FLAT", "latestOI": 10100, "prevOI": 10000, "volume": 50, "futValue": 1e9, "optValue": 1e9, "premValue": 1e7, "underlyingValue": 100},
    {"symbol": "NIFTY", "latestOI": 110000, "prevOI": 100000, "volume": 900, "futValue": 1e10, "optValue": 1e12, "premValue": 1e9, "underlyingValue": 25921.8},
    {"symbol": "NIFTYFPI", "latestOI": 27, "prevOI": 28, "volume": 1, "futValue": 0, "optValue": 0, "premValue": 0, "underlyingValue": 1626},
    {"symbol": "BROKEN", "latestOI": None, "prevOI": 5},
]}
PCT = {"LONGUP": 1.2, "SHORTUP": -2.5, "COVER": 3.1, "UNWIND": -0.8, "FLAT": 0.4}
WATCH = {s: {"sym": s, "ltp": 100.0, "pct": p, "prev": 99.0, "volume": 1, "value_cr": 2.5, "name": s.title()} for s, p in PCT.items()}


def _indices():
    from app.markets.sectors import SECTORS
    ix = {"NIFTY 50": {"name": "NIFTY 50", "last": 25921.8, "pct": 0.5, "chg": 129.0},
          "NIFTY 500": {"name": "NIFTY 500", "last": 23000.0, "pct": 0.3, "adv": 300.0, "dec": 200.0},
          "INDIA VIX": {"name": "INDIA VIX", "last": 14.85, "pct": 2.5}}
    for i, s in enumerate(SECTORS):  # 12 up, 6 down, 2 unchanged
        ix[s["index"]] = {"name": s["index"], "last": 1000.0, "pct": 1.0 if i < 12 else (-1.0 if i < 18 else 0.0), "adv": 5.0, "dec": 3.0}
    return ix


def test_oi_spurts_parsing():
    from app.market_data.nse import parse_oi_spurts
    d = parse_oi_spurts(SPURTS)
    assert "BROKEN" not in d["rows"] and len(d["rows"]) == 7
    r = d["rows"]["LONGUP"]
    assert (r["oi"], r["prev_oi"], r["oi_chg"], r["oi_pct"]) == (1200, 1000, 200, 20.0)
    assert (r["fut_value_cr"], r["opt_value_cr"], r["premium_cr"]) == (200.0, 900.0, 10.0)
    assert d["as_of"] == "11-Dec-2026 15:45:12" and d["prev_date"] == "10-Dec-2026"
    assert d["source"]["url"].endswith("/market-data/oi-spurts")


def test_build_up_classes_are_options_radars_rule():
    from app.market_data.nse import parse_oi_spurts
    from app.markets.oiflow import classify, summary
    from app.options.radar import build_label
    rows = {r["sym"]: r for r in classify(parse_oi_spurts(SPURTS)["rows"], WATCH, _indices())}
    assert {s: rows[s]["cls"] for s in PCT} == {"LONGUP": "Long Buildup", "SHORTUP": "Short Buildup", "COVER": "Short Covering",
                                                "UNWIND": "Long Unwinding", "FLAT": "—"}   # +1% OI is under the 2% bar
    for r in rows.values():  # every class is exactly the radar's function on (OI, OI change, price change)
        assert r["cls"] == (build_label(r["oi"], r["oi_chg"], r["pct"]) if r["pct"] is not None else "—")
    assert rows["NIFTY"]["kind"] == "index" and rows["NIFTY"]["pct"] == 0.5 and rows["NIFTY"]["cls"] == "Long Buildup"
    assert rows["NIFTYFPI"]["kind"] == "index" and rows["NIFTYFPI"]["pct"] is None and rows["NIFTYFPI"]["cls"] == "—"
    assert rows["LONGUP"]["name"] == "Longup" and rows["LONGUP"]["value_cr"] == 2.5
    s = summary(list(rows.values()))   # indices are left out of the counts
    assert s["stocks"] == 5 and s["bullish"] == 2 and s["bearish"] == 2 and s["lean"] == 0.0 and s["counts"]["—"] == 1


def test_mood_is_the_average_of_its_parts():
    from app.markets.pulse import label, mood
    m = mood(_indices(), {"bullish": 30, "bearish": 10, "lean": 0.5})
    p = {x["key"]: x["score"] for x in m["parts"]}
    assert p == {"breadth": 0.2, "nifty": 0.5, "sectors": 0.3, "vix": -0.5, "fno": 0.5}
    assert m["used"] == 5 and m["score"] == round(((0.2 + 0.5 + 0.3 - 0.5 + 0.5) / 5 + 1) * 50) == 60
    assert m["label"] == "Positive"
    assert all(x["path"].startswith("/") for x in m["parts"])
    big = _indices()
    big["NIFTY 50"]["pct"], big["INDIA VIX"]["pct"] = -3.0, 12.0          # beyond the scale: counts in full, no more
    assert {x["key"]: x["score"] for x in mood(big, None)["parts"]}["nifty"] == -1.0
    two = mood({"NIFTY 50": {"pct": 1.0}, "INDIA VIX": {"pct": -1.0}}, None)
    assert two["score"] is None and two["used"] == 2                      # fewer than three readings: no mood
    assert [label(x) for x in (0, 19, 20, 40, 59, 60, 80, 100)] == [
        "Strongly negative", "Strongly negative", "Negative", "Mixed", "Mixed", "Positive", "Strongly positive", "Strongly positive"]


@pytest.fixture
def fake_nse(monkeypatch):
    from app.market_data.nse import parse_oi_spurts

    class FakeNse:
        def oi_spurts(self):
            return parse_oi_spurts(SPURTS)

        def index_watch(self, index):
            assert index == "SECURITIES IN F&O"
            return WATCH

        def all_indices(self):
            return _indices()

        def fii_dii(self):
            from app.core.http import source
            return {"rows": [{"category": "FII/FPI", "date": "11-Dec-2026", "net_cr": -444.45}], "unit": "Rs crore",
                    "source": source("NSE FII/DII trading activity", "https://www.nseindia.com/reports/fii-dii")}

    fake = FakeNse()
    for mod in ("app.markets.oiflow", "app.markets.pulse"):
        monkeypatch.setattr(f"{mod}.nse", lambda: fake)
    monkeypatch.setattr("app.markets.pulse.global_cues", lambda: {"rows": [], "errors": []})


def test_oi_flow_and_pulse_endpoints(client, admin, make_user, fake_nse):
    viewer = hdr(make_user("pulse-viewer", "viewer"))
    assert client.get("/api/v1/markets/pulse").status_code == 401
    d = client.get("/api/v1/markets/oi-flow", headers=viewer).json()
    assert len(d["rows"]) == 7 and d["summary"]["bullish"] == 2 and d["as_of"] == "11-Dec-2026 15:45:12"
    assert [s["name"] for s in d["sources"]] == ["NSE OI Spurts (underlyings)", "NSE market watch: securities in F&O"]
    assert d["rows"][0]["sym"] == "SHORTUP"   # biggest OI change first
    p = client.get("/api/v1/markets/pulse", headers=viewer).json()
    assert p["mood"]["score"] == round(((0.2 + 0.5 + 0.3 - 0.5 + 0.0) / 5 + 1) * 50) and p["errors"] == []
    assert [x["name"] for x in p["strip"]] == ["NIFTY 50", "NIFTY BANK", "INDIA VIX"] and len(p["sectors"]) == 20
    assert p["sectors"][0]["pct"] == 1.0 and p["sectors"][-1]["pct"] == -1.0
    assert p["movers"]["up"][0]["sym"] == "COVER" and p["movers"]["down"][0]["sym"] == "SHORTUP"
    assert [r["sym"] for r in p["oi"]["top"]["Long Buildup"]] == ["LONGUP"]
    assert p["fiidii"]["rows"][0]["net_cr"] == -444.45 and len(p["sources"]) == 4


def test_pulse_survives_a_failing_source(client, admin, fake_nse, monkeypatch):
    from app.core.http import FetchError

    def down():
        raise FetchError("www.nseindia.com returned HTTP 503")
    from app.markets import oiflow, pulse
    monkeypatch.setattr(pulse.nse(), "oi_spurts", down)
    p = client.get("/api/v1/markets/pulse", headers=hdr(admin)).json()
    assert p["mood"]["used"] == 4 and p["mood"]["score"] is not None            # four readings still make a mood
    assert any("HTTP 503" in e for e in p["errors"]) and p["oi"]["summary"]["stocks"] == 0
    assert oiflow.oi_flow()["rows"] == []


# ---------------------------------------------------------------------- previous close (ticker vs Market Today)
def _spark(meta, ts, closes, vols=None):
    return {"spark": {"result": [{"symbol": "^NSEI", "response": [{"meta": meta, "timestamp": ts, "indicators": {
        "quote": [{"close": closes, "volume": vols or [0] * len(ts)}]}}]}]}}


# 9, 10 and 11 Dec 2026 at 09:15 IST (03:45 UTC); the quote is from 11 Dec 15:30 IST
DAYS = [1796960700 - 2 * 86400, 1796960700 - 86400, 1796960700]
AT = 1796983200


def test_index_previous_close_comes_from_the_daily_bars():
    from app.market_data.providers.yahoo import prev_close_from_daily
    stale = {"regularMarketPrice": 25921.8, "chartPreviousClose": 25963.3, "regularMarketTime": AT}
    resp = _spark(stale, DAYS, [25963.35, 25719.45, 25921.8], [1, 2, 3])["spark"]["result"][0]["response"][0]
    assert prev_close_from_daily(resp) == (25719.45, 3)                      # NSE's previous close, not Yahoo's
    early = dict(resp, timestamp=DAYS[:2], indicators={"quote": [{"close": [25963.35, 25719.45], "volume": [1, 2]}]})
    assert prev_close_from_daily(early) == (25719.45, None)                  # today's daily bar not made yet
    assert prev_close_from_daily({"meta": stale}) == (None, None)


async def test_yahoo_quotes_use_the_corrected_previous_close():
    from app.market_data.providers.yahoo import YahooProvider
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen.update(req.url.params)
        return httpx.Response(200, json=_spark({"regularMarketPrice": 25921.8, "chartPreviousClose": 25963.3,
                                                "regularMarketTime": AT}, DAYS, [25963.35, 25719.45, 25921.8], [5, 6, 7]))
    y = YahooProvider(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://query1.finance.yahoo.com"))
    q = (await y.quotes(["NIFTY 50"]))["NIFTY 50"]
    assert (seen["range"], seen["interval"]) == ("5d", "1d")
    assert q.prev_close == 25719.45 and q.volume == 7 and round((q.ltp / q.prev_close - 1) * 100, 2) == 0.79


def test_smart_money_index_change_uses_the_daily_close():
    import pandas as pd
    from app.smartmoney.feed import index_prev_close
    daily = pd.DataFrame({"close": [25963.35, 25719.45, 25921.8]}, index=pd.to_datetime(DAYS, unit="s", utc=True))
    assert index_prev_close(daily, AT) == 25719.45
    assert index_prev_close(None, AT) is None and index_prev_close(daily, None) is None
