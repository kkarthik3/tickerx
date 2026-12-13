"""Phase 2 unit tests: value types, resampling, demo provider, universe, NSE parsers, bar store,
holiday calendar and the encrypted file secrets backend."""
from datetime import date, datetime

import numpy as np
import pytest

from app.core import market_hours
from app.core.market_hours import IST
from app.market_data import universe
from app.market_data.models import Candles, ProviderError, Quote
from app.market_data.resample import derive, resample_calendar, resample_daily, resample_intraday


def _minute_series(day: date, n: int = 375) -> Candles:
    start = int(datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST).timestamp())
    t = start + 60 * np.arange(n)
    c = 100 + np.arange(n, dtype=float)
    return Candles("X", "1m", t.astype(np.int64), c, c + 1, c - 1, c + 0.5, np.ones(n, dtype=np.int64), "t", "live")


def test_candles_from_rows_sorts_and_dedupes():
    c = Candles.from_rows("X", "1d", [(3, 1, 2, 0, 1, 5), (1, 1, 1, 1, 1, 1), (3, 9, 9, 9, 9, 9)], "s", "live")
    assert list(c.t) == [1, 3]
    assert c.c[-1] == 9  # last duplicate wins
    assert len(Candles.from_rows("X", "1d", [], "s", "live")) == 0


def test_quote_change_and_freshness():
    q = Quote("A", 110, 100, 5, exchange_ts=1000, mode="live")
    assert q.change == 10 and round(q.change_pct, 2) == 10.0
    assert q.freshness(now=1030, market_open=True) == "live"
    assert q.freshness(now=1100, market_open=True) == "stale"
    assert q.freshness(now=99999, market_open=False) == "live"
    j = Quote("A", 1, 1, 0, None, mode="demo", extra={"vwap": 2}).to_json()
    assert j["status"] == "demo" and j["vwap"] == 2


def test_resample_intraday_anchored_at_session_open():
    c = _minute_series(date(2026, 12, 11))
    five = resample_intraday(c, 5, "5m")
    assert len(five) == 75
    assert five.o[0] == c.o[0] and five.c[0] == c.c[4] and five.v[0] == 5
    assert five.h[0] == c.h[:5].max()
    hour = resample_intraday(c, 60, "1h")  # 09:15, 10:15 … 15:15 (last bucket is 15 minutes)
    assert len(hour) == 7 and hour.v[-1] == 15
    assert len(resample_daily(c)) == 1
    assert derive(c, "3m").tf == "3m" and len(derive(c, "3m")) == 125


def test_resample_calendar_weekly_monthly():
    days = [date(2026, 11, 30), date(2026, 12, 1), date(2026, 12, 7)]
    rows = [(int(datetime(d.year, d.month, d.day, 9, 15, tzinfo=IST).timestamp()), 1, 2, 0.5, 1.5, 10) for d in days]
    d = Candles.from_rows("X", "1d", rows, "s", "live")
    assert len(resample_calendar(d, "1w")) == 2
    assert len(resample_calendar(d, "1M")) == 2


async def test_demo_provider_is_deterministic_and_labelled():
    from app.market_data.providers.demo import DemoProvider
    a, b = DemoProvider(), DemoProvider()
    ca, cb = await a.candles("RELIANCE", "15m", 50), await b.candles("RELIANCE", "15m", 50)
    assert np.allclose(ca.c, cb.c) and ca.mode == "demo" and len(ca) == 50
    q = await a.quotes(["RELIANCE", "NIFTY 50"])
    assert q["NIFTY 50"].ltp > 1000 and q["RELIANCE"].mode == "demo"
    a.tick(["RELIANCE"])
    assert (await a.quotes(["RELIANCE"]))["RELIANCE"].ltp != q["RELIANCE"].ltp
    with pytest.raises(ProviderError):
        await a.candles("RELIANCE", "7m")


def test_market_hours_session_helpers():
    s = market_hours.last_sessions(5, until=date(2026, 12, 11))
    assert s[-1] == date(2026, 12, 11) and all(d.weekday() < 5 for d in s)
    assert market_hours.session_open_epoch(date(2026, 12, 11)) == int(
        datetime(2026, 12, 11, 9, 15, tzinfo=IST).timestamp())


# ---------------------------------------------------------------------- universe (dalal)
KITE_NSE = """instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange
738561,2885,RELIANCE,RELIANCE INDUSTRIES,0,,0,0.1,1,EQ,NSE,NSE
1,2,SGBAUG28-GB,SGB,0,,0,0.01,1,EQ,NSE,NSE
3,4,ABCD-BE,ABCD LTD,0,,0,0.05,1,EQ,NSE,NSE
5,6,NIFTYBEES,NIP IND ETF NIFTY BEES,0,,0,0.01,1,EQ,NSE,NSE
"""
KITE_BSE = """instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange
128083204,500325,RELIANCE,RELIANCE INDUSTRIES LTD.,0,,0,0.05,1,EQ,BSE,BSE
1000,500001,AMBALALSA,AMBALAL SARABHAI ENTERPRISES,0,,0,0.01,1,EQ,BSE,BSE
1001,700001,DEBT1,SOME DEBT,0,,0,0.01,1,EQ,BSE,BSE
"""
NSE_LIST = "SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING, PAID UP VALUE, MARKET LOT, ISIN NUMBER, FACE VALUE\n" \
           "RELIANCE,Reliance Industries Limited,EQ,29-NOV-1995,10,1,INE002A01018,10\n"


def _install_universe():
    b = universe.build(universe.parse_kite_dump(KITE_NSE, "NSE"), universe.parse_kite_dump(KITE_BSE, "BSE"),
                       universe.parse_nse_list(NSE_LIST))
    universe.set_universe(b["recs"])
    return b


def test_universe_parse_and_merge():
    nse_rows = universe.parse_kite_dump(KITE_NSE, "NSE")
    assert [r["symbol"] for r in nse_rows] == ["RELIANCE", "ABCD", "NIFTYBEES"]  # bond skipped
    assert nse_rows[1]["series"] == "BE" and nse_rows[2]["etf"]
    bse_rows = universe.parse_kite_dump(KITE_BSE, "BSE")
    assert [r["symbol"] for r in bse_rows] == ["RELIANCE", "AMBALALSA"]  # 7xxxxx debt skipped
    b = _install_universe()
    rel = b["recs"]["RELIANCE"]
    assert rel["bse_code"] == "500325" and rel["isin"] == "INE002A01018" and rel["name"].startswith("Reliance")
    assert b["recs"]["AMBALALSA"]["nse"] is None


def test_universe_lookup_search_stats():
    _install_universe()
    assert universe.lookup("500325")["key"] == "RELIANCE"
    assert universe.lookup("INE002A01018")["key"] == "RELIANCE"
    assert universe.lookup("BSE:AMBALALSA")["key"] == "AMBALALSA"
    assert universe.lookup("NSE:AMBALALSA") is None
    res = universe.search("relia")
    assert res[0]["symbol"] == "RELIANCE" and res[0]["exchanges"] == ["NSE", "BSE"]
    assert universe.search("nifty")[0]["kind"] == "index"
    st = universe.stats()
    assert st["both"] == 1 and st["bse_only"] == 1 and st["etfs"] == 1
    assert universe.listing("bse_only")["rows"][0]["symbol"] == "AMBALALSA"


# ---------------------------------------------------------------------- NSE parsers & cookie warm-up
def test_nse_parsers():
    from app.market_data import nse as n
    q = n.parse_quote({"equityResponse": [{"metaData": {"symbol": "TCS", "companyName": "TCS Ltd", "previousClose": "3,000",
                                                        "pChange": "1.5", "closePrice": "3045"},
                                           "tradeInfo": {"lastPrice": "3,045.5", "totalTradedVolume": "100"},
                                           "priceInfo": {"priceBand": "2740.5 - 3349.5"}, "secInfo": {"sector": " IT "}}]},
                      "TCS")
    assert q["price"] == 3045.5 and q["prev_close"] == 3000 and q["circuit_high"] == 3349.5 and q["sector"] == "IT"
    idx = n.parse_indices({"data": [{"index": "NIFTY 50", "last": "24,000", "percentChange": "0.5"},
                                    {"index": "UNWANTED", "last": "1"}]})
    assert [i["index"] for i in idx["indices"]] == ["NIFTY 50"] and idx["indices"][0]["last"] == 24000
    hol = n.parse_holidays({"CM": [{"tradingDate": "26-Jan-2027", "description": "Republic Day"}, {"bad": 1}]})
    assert hol == [{"date": "2027-01-26", "name": "Republic Day"}]
    ch = n.parse_symbol_changes("Company,OLD,NEW,01-JAN-2026\nTata Motors,TATAMOTORS,TMPV,14-OCT-2025\n")
    assert ch["TATAMOTORS"][0] == "TMPV"


def test_nse_client_warms_cookies_and_rewarms_on_403():
    import httpx

    from app.core.http import http
    from app.market_data.nse import NseClient
    calls = {"home": 0, "api": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/":
            calls["home"] += 1
            return httpx.Response(200, text="<html></html>", headers={"set-cookie": f"nsit=v{calls['home']}; Path=/"})
        calls["api"] += 1
        if req.headers.get("cookie") != "nsit=v2":  # only the second warm-up's cookie is accepted
            return httpx.Response(403, text="denied")
        return httpx.Response(200, json={"marketState": [{"market": "Capital Market", "marketStatus": "Closed"}]})

    http().clear_cache()
    c = NseClient(httpx.Client(transport=httpx.MockTransport(handler), base_url="https://www.nseindia.com"))
    assert c.market_status()["status"] == "Closed"
    assert calls == {"home": 2, "api": 2}


# ---------------------------------------------------------------------- bar store & candle service
def test_bar_store_merge_and_read(tmp_path):
    from app.market_data.bars import BarStore
    st = BarStore(tmp_path)
    a = Candles.from_rows("M&M", "1d", [(1, 1, 1, 1, 1, 1), (2, 2, 2, 2, 2, 2)], "yahoo", "delayed")
    b = Candles.from_rows("M&M", "1d", [(2, 9, 9, 9, 9, 9), (3, 3, 3, 3, 3, 3)], "yahoo", "delayed")
    st.merge("yahoo", a)
    merged = st.merge("yahoo", b)
    assert list(merged.t) == [1, 2, 3] and merged.c[1] == 9
    back = st.read("yahoo", "1d", "M&M")
    assert list(back.t) == [1, 2, 3] and back.mode == "cache"
    assert st.inventory()[0]["provider"] == "yahoo"


async def test_candle_service_falls_back_to_stored_bars(tmp_path, monkeypatch):
    from app.market_data import bars
    from app.market_data.providers.base import MarketDataProvider
    from app.market_data.registry import REGISTRY

    class Flaky(MarketDataProvider):
        name, mode = "flaky", "live"
        fail = False

        async def candles(self, symbol, tf, bars=500):
            if self.fail:
                raise ProviderError("down")
            return Candles.from_rows(symbol, tf, [(1, 1, 1, 1, 1, 1), (2, 2, 2, 2, 2, 2)], "flaky", "live")

        async def quotes(self, symbols):
            return {}

    prov = Flaky()
    monkeypatch.setattr(bars, "_store", bars.BarStore(tmp_path))
    monkeypatch.setattr(REGISTRY, "get", lambda: prov)
    monkeypatch.setattr(REGISTRY, "fallback", lambda: None)
    live = await bars.get_candles("ABC", "1d", 10)
    assert live.mode == "live" and len(live) == 2
    prov.fail = True
    cached = await bars.get_candles("ABC", "1d", 10)
    assert cached.mode == "cache" and "stored" in cached.source and len(cached) == 2
    with pytest.raises(ProviderError):
        await bars.get_candles("NOPE", "1d", 10)
    with pytest.raises(ProviderError):
        await bars.get_candles("ABC", "2d", 10)


# ---------------------------------------------------------------------- holiday calendar
def test_calendar_refresh_installs_nse_holidays(app, monkeypatch):
    from app.market_data import calendar

    class FakeNse:
        def holidays(self):
            return [{"date": "2026-12-14", "name": "Test Holiday"}]

    monkeypatch.setattr(calendar, "nse", lambda: FakeNse())
    try:
        out = calendar.refresh()
        assert out["count"] == 1
        assert not market_hours.is_trading_day(date(2026, 12, 14))
        assert market_hours.clock()["holiday_source"] == "nse"
        market_hours.set_holidays(market_hours.FALLBACK_HOLIDAYS_2026, "fallback")
        assert calendar.load_stored() and market_hours.holidays() == {"2026-12-14": "Test Holiday"}
    finally:
        market_hours.set_holidays(market_hours.FALLBACK_HOLIDAYS_2026, "fallback")


# ---------------------------------------------------------------------- encrypted file secrets
@pytest.mark.parametrize("key", ["a long passphrase for tests", ""])
def test_file_secrets_backend_roundtrip(tmp_path, key):
    from app.core.secrets import _FileBackend
    f = tmp_path / "secrets.enc"
    b = _FileBackend(f, key, tmp_path / "secrets.key")
    assert b.get("x") is None
    b.set("upstox_access_token", "tok-123")
    b.set("other", "v")
    b.delete("other")
    assert "tok-123" not in f.read_text()  # encrypted at rest
    again = _FileBackend(f, key, tmp_path / "secrets.key")
    assert again.get("upstox_access_token") == "tok-123" and again.get("other") is None
    if key:
        with pytest.raises(RuntimeError):
            _FileBackend(f, "wrong passphrase", tmp_path / "secrets.key").get("upstox_access_token")
