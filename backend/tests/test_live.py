"""Opt-in live smoke tests against real public data sources (no credentials needed).

Skipped unless ``UTP_LIVE_TESTS=1``. They need internet access and depend on NSE/Yahoo
being reachable, so they are kept out of the default run.

    $env:UTP_LIVE_TESTS = "1"; uv run python -m pytest tests/test_live.py -q

Broker providers (Upstox, Angel One, Kite) are not covered here: they need personal
credentials. Check them from Settings → Data Sources → Test after entering credentials.
"""
from __future__ import annotations

import os

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("UTP_LIVE_TESTS") != "1", reason="set UTP_LIVE_TESTS=1 to run live smoke tests")


async def test_yahoo_candles_and_quotes():
    from app.market_data.providers.yahoo import YahooProvider

    p = YahooProvider()
    try:
        c = await p.candles("RELIANCE", "1d", 30)
        assert len(c.t) >= 15 and all(x > 0 for x in c.c)
        q = await p.quotes(["RELIANCE", "NIFTY 50", "BSE:500325"])
        assert q["RELIANCE"].ltp > 0 and q["NIFTY 50"].ltp > 1000
        intraday = await p.candles("TCS", "5m", 20)
        assert len(intraday.t) > 0
    finally:
        await p.aclose()


def test_nse_endpoints():
    from app.market_data.nse import NseClient

    n = NseClient()
    assert n.market_status()["status"]
    idx = n.indices()["indices"]
    assert any(r["index"] == "NIFTY 50" for r in idx)
    assert n.quote("RELIANCE")["price"] > 0
    assert len(n.constituents("nifty50")["rows"]) == 50
    assert len(n.holidays()) > 5


def test_universe_build_from_public_lists():
    from app.market_data import universe

    universe.refresh_job()
    s = universe.stats()
    assert s["nse"] > 1500 and s["bse"] > 2000 and s["both"] > 1000
    assert universe.lookup("500325")["symbol"] == "RELIANCE"


def test_phase3_nse_endpoints():
    from app.market_data.nse import NseClient

    n = NseClient()
    assert {r["category"] for r in n.fii_dii()["rows"]} >= {"DII"}
    assert "rows" in n.deals_today() and "rows" in n.deals_history(30)
    assert len(n.all_indices()) > 50 and n.all_indices()["NIFTY 50"]["last"] > 1000
    assert len(n.index_watch("NIFTY BANK")) >= 10
    assert n.classification("M&M")["sector"]  # '&' must be URL-encoded
    ipo = n.ipos()
    assert "open_upcoming" in ipo and "listed" in ipo


def test_phase3_news_sources():
    from app.news import sources

    assert sources.market_news(5)
    assert sources.company_news("Reliance Industries Limited", "RELIANCE")
    assert sources.nse_announcements_feed()


def test_phase4_research_sources():
    """Yahoo fundamentals (with the Dec-2026 fallbacks), Screener.in, mfapi.in, NSE filings and the note's data."""
    from app.market_data.nse import nse
    from app.research import mf, note, prices, screener
    from app.research.yahoo_compat import PlatformYahooFundamentals, fill_valuation_from_nse
    p = PlatformYahooFundamentals().build("TCS", "Tata Consultancy Services", "Information Technology")
    assert p and p["annual"] and p["annual"][-1].get("revenue") and p["annual"][-1].get("net_profit")
    v = fill_valuation_from_nse(p, nse().classification("TCS"))
    assert v["valuation"]["pe"]
    f = screener.fetch_company("TCS")
    assert f["roce"] and f["quarters"] and f["shareholding"] and f["shareholding"][-1].get("fii") is not None
    assert prices.long_history("TCS", 20)["bars"][0]["d"] < "2010-01-01"
    hits = mf.search("parag parikh flexi")
    a = mf.analyse(mf.history(hits[0]["schemeCode"]))
    assert a["nav"] > 0 and a["returns"]["1y"] is not None
    assert note.quarters("TCS") and note.macro()
    assert nse().corporate_actions("TCS")["rows"]


def test_phase5_trading_desk_sources():
    """Options radar on NSE's live chain; Day Trade ORB on Yahoo 5-minute bars; Smart Money's F&O list and spark."""
    from app.daytrade import service as dt
    from app.options import radar
    from app.smartmoney import feed

    a = radar.analyze("NIFTY", None)
    assert a["spot"] > 1000 and len(a["strategies"]) >= 10 and a["oi_view"] and a["expiry_dates"]
    o = dt.orb(["RELIANCE", "TCS"], 15)
    assert o["rows"] and o["rows"][0]["or_high"] >= o["rows"][0]["or_low"] > 0
    fno = feed.fno_list()
    assert len(fno) > 150
    got = feed.spark(["RELIANCE.NS", "^NSEI"])
    assert got["^NSEI"]["ltp"] > 1000


def test_phase5_orderflow_feed_or_snapshot(tmp_path, monkeypatch):
    """Tredye's public feed (404 since 2026) falls back to tredye-noti's saved snapshot, read only."""
    from app.flow.service import TredyeFeed
    from app.core.config import get_settings
    if not get_settings().flow_snapshot_file.exists():
        pytest.skip("tredye-noti snapshot not present")
    of, origin = TredyeFeed().orderflow()
    assert origin in ("feed", "snapshot") and len(of["stocks"]) > 100


def test_phase6_strategies_on_live_candles(client, admin):
    """Order-block backtest on Yahoo 5-minute bars; a PyneCore backtest on Yahoo daily bars (runtime permitting);
    the lab's candle adapter on Yahoo history."""
    from app.core.config import get_settings
    from app.strategies.lab import bars as B
    from tests.conftest import hdr
    from tests.test_phase6_api import MACD, _start, _wait
    h = hdr(admin)
    assert client.put("/api/v1/market/providers/active", headers=h, json={"provider": "yahoo"}).status_code == 200
    j = _wait(client, h, _start(client, h, "orderflow.ob_backtest", {"symbols": ["RELIANCE", "HDFCBANK"], "days": 30}).json()["id"])
    assert j["state"] == "done", j["error"]
    assert j["result"]["tf"] == "5m" and j["result"]["sessions"] >= 15 and j["result"]["events"] > 0
    d = B.download("RELIANCE", "1d")
    assert len(d) > 1000 and d.index[0].year <= d.index[-1].year - 4 and str(d.index.tz) == "Asia/Kolkata"
    m = B.download("NIFTY", "5m")
    t = m.index.hour * 60 + m.index.minute
    assert len(m) > 2000 and t.min() >= 555 and t.max() < 930
    if not get_settings().pyne_python.exists() or not (get_settings().pynecore_dir / "scripts" / f"{MACD}.py").exists():
        pytest.skip("PyneCore runtime or corpus not installed")
    j = _wait(client, h, _start(client, h, "pyne.run", {"script": MACD, "symbol": "NIFTY 50", "tf": "1d", "bars": 1500}).json()["id"])
    assert j["state"] == "done", j["error"]
    assert j["result"]["summary"]["trades"] > 10 and j["result"]["data"]["source"].startswith("yahoo")


def test_phase7_portfolio_paper_and_alerts_on_live_data(client, admin, monkeypatch):
    """Holdings valued at Yahoo prices; an options strategy tracked from the live NSE chain and priced back;
    a price rule fired by real Yahoo quotes; news rules on the real news feed."""
    import asyncio

    from app.alerts import engine
    from app.market_data.registry import REGISTRY
    from tests.conftest import hdr
    h = hdr(admin)
    api = "/api/v1"
    assert client.put(f"{api}/market/providers/active", headers=h, json={"provider": "yahoo"}).status_code == 200
    assert client.put(f"{api}/portfolio/lock", headers=h, json={"allowed": True}).status_code == 200
    assert client.put(f"{api}/portfolio", headers=h, json={"positions": [{"symbol": "RELIANCE", "qty": 10, "avg": 1000},
                                                                        {"symbol": "TCS", "qty": 2, "avg": 3000}]}).status_code == 200
    p = client.get(f"{api}/portfolio", headers=h).json()
    assert p["total"] > 0 and all(r["price"] > 0 for r in p["rows"]), p.get("errors")
    radar = client.get(f"{api}/options/analyze", headers=h, params={"symbol": "NIFTY"}).json()
    s = radar["strategies"][0]
    r = client.post(f"{api}/portfolio/paper", headers=h, json={"symbol": "NIFTY", "expiry": radar["expiry"], "key": s["key"]})
    assert r.status_code == 201, r.text
    pos = client.get(f"{api}/portfolio/paper", headers=h).json()["open"][0]
    assert pos["pnl"] is not None and pos["spot_now"] > 1000
    assert client.post(f"{api}/alerts/rules", headers=h, json={"symbol": "RELIANCE", "kind": "price_above", "value": 1}).status_code == 201
    monkeypatch.setattr(engine, "_checking_quotes", lambda: True)          # NSE may be closed when this runs
    fired = engine.check_quotes(asyncio.run(REGISTRY.get().quotes(["RELIANCE"])))
    assert fired and fired[0]["title"] == "RELIANCE above 1.00" and "RELIANCE is at ₹" in fired[0]["message"]
    assert client.post(f"{api}/alerts/rules", headers=h, json={"symbol": "RELIANCE", "kind": "news_strong"}).status_code == 201
    engine.scheduled_news()                                               # real feed; a strong story may or may not be there
    ev = client.get(f"{api}/alerts/events", headers=h).json()["events"]
    assert "RELIANCE above 1.00" in [e["title"] for e in ev]
