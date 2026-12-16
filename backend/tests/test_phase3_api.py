"""Phase 3 API: analytics, markets, Sector Map and news, end to end through FastAPI.

The Demo provider supplies candles and quotes; NSE, Yahoo and Google News are replaced by fakes so
the tests never touch the network.
"""
import shutil
import time
from datetime import datetime, timedelta, timezone

import pytest

from tests.conftest import hdr

KITE = """instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange
1,1,RELIANCE,RELIANCE INDUSTRIES,0,,0,0.1,1,EQ,NSE,NSE
2,2,TCS,TATA CONSULTANCY SERV LT,0,,0,0.1,1,EQ,NSE,NSE
3,3,INFY,INFOSYS,0,,0,0.1,1,EQ,NSE,NSE
4,4,SBIN,STATE BANK OF INDIA,0,,0,0.05,1,EQ,NSE,NSE
5,5,HDFCBANK,HDFC BANK,0,,0,0.05,1,EQ,NSE,NSE
"""
IST = timezone(timedelta(hours=5, minutes=30))


def ago(days: float) -> str:
    """An IST timestamp this many days before now, so fixtures stay inside the feeds' look-back windows."""
    return (datetime.now(IST) - timedelta(days=days)).isoformat(timespec="seconds")


NSE_LIST = "SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING, PAID UP VALUE, MARKET LOT, ISIN NUMBER, FACE VALUE\n" \
           "RELIANCE,Reliance Industries Limited,EQ,29-NOV-1995,10,1,INE002A01018,10\n" \
           "TCS,Tata Consultancy Services Limited,EQ,25-AUG-2004,1,1,INE467B01029,1\n" \
           "INFY,Infosys Limited,EQ,08-FEB-1995,5,1,INE009A01021,5\n" \
           "SBIN,State Bank of India,EQ,01-MAR-1995,1,1,INE062A01020,1\n" \
           "HDFCBANK,HDFC Bank Limited,EQ,08-NOV-1995,1,1,INE040A01034,1\n"
STOCKS = ["RELIANCE", "TCS", "INFY", "SBIN", "HDFCBANK"]
CLS = {"RELIANCE": {"sector": "Oil Gas & Consumable Fuels", "industry": "Petroleum Products", "basic": "Refineries & Marketing"},
       "TCS": {"sector": "Information Technology", "industry": "IT - Software", "basic": "Computers - Software & Consulting"},
       "INFY": {"sector": "Information Technology", "industry": "IT - Software", "basic": "Computers - Software & Consulting"},
       "SBIN": {"sector": "Financial Services", "industry": "Banks", "basic": "Public Sector Bank"},
       "HDFCBANK": {"sector": "Financial Services", "industry": "Banks", "basic": "Private Sector Bank"}}


@pytest.fixture
def market(monkeypatch):
    """A five-stock universe and a fake NSE."""
    from app.analytics import service
    from app.market_data import nse as nse_mod
    from app.market_data import universe
    from app.markets import sectors
    from app.news import sources
    b = universe.build(universe.parse_kite_dump(KITE, "NSE"), [], universe.parse_nse_list(NSE_LIST))
    universe.set_universe(b["recs"])
    service.clear_cache()
    sectors.reset()
    shutil.rmtree(sectors._data_dir(), ignore_errors=True)

    class FakeNse:
        calls: list = []

        def constituents(self, bucket):
            return {"index": "NIFTY 50", "rows": [{"symbol": s, "name": s, "industry": "", "isin": ""} for s in STOCKS]}

        def index_watch(self, index):
            self.calls.append(("watch", index))
            members = {"NIFTY BANK": ["SBIN", "HDFCBANK"], "NIFTY IT": ["TCS", "INFY"], "NIFTY 50": STOCKS, "NIFTY 500": STOCKS}.get(index, [])
            return {s: {"sym": s, "ltp": 100.0 + i, "pct": 1.0 - i, "prev": 99.0, "volume": 1000 * (i + 1), "value_cr": 1.0,
                        "ffmc": 1e12 * (i + 1), "high52": 150.0, "low52": 80.0, "name": s.title()} for i, s in enumerate(members)}

        def all_indices(self):
            names = ["NIFTY 50", "NIFTY IT", "NIFTY BANK", "NIFTY ENERGY", "NIFTY PSU BANK", "NIFTY FINANCIAL SERVICES"]
            return {n: {"name": n, "last": 1000.0 + i, "pct": 0.5 - i * 0.3, "w1": 1.0 - i, "m1": 2.0 - i, "y1": 5.0,
                        "pe": 20.0, "adv": 3.0, "dec": 2.0} for i, n in enumerate(names)}

        def classification(self, sym):
            return {**CLS[sym], "name": sym.title(), "mcap": 1e12, "pe": 20.0, "fetched": time.time(), "volume": 5000}

        def indices(self):
            return {"indices": [{"index": "NIFTY 50", "last": 25000.0, "change_pct": 0.5, "advances": 30, "declines": 20, "pe": 21.0, "pb": 3.0, "dy": 1.3},
                                {"index": "NIFTY 500", "last": 23000.0, "change_pct": 0.3, "advances": 300, "declines": 200, "pe": 23.0, "pb": 3.5, "dy": 1.1}]}

        def fii_dii(self):
            return {"rows": [{"category": "FII/FPI", "net_cr": -100.0}], "unit": "Rs crore"}

        def movers(self, kind, group="NIFTY"):
            return {"rows": [{"symbol": "TCS", "change_pct": 2.0 if kind == "gainers" else -2.0}]}

        def market_status(self):
            return {"status": "Close"}

        def events(self, days=14):
            return {"rows": [{"symbol": "TCS", "purpose": "Results", "date": "15-Dec-2026"},
                             {"symbol": "ZZZ", "purpose": "Dividend", "date": "16-Dec-2026"}]}

        def deals_today(self):
            return {"as_of": "11-Dec-2026", "rows": [{"kind": "bulk", "date": "11-Dec-2026", "symbol": "TCS", "client": "Fund A",
                                                      "side": "BUY", "qty": 1000.0, "price": 3000.0}]}

        def deals_history(self, days=30, symbol=None, kind="bulk_deals"):
            rows = [{"kind": kind[:4], "date": "10-Dec-2026", "symbol": "TCS", "client": "Fund B", "side": "SELL", "qty": 500.0, "price": 2900.0}]
            return {"rows": rows if kind == "bulk_deals" else [], "source": {"name": "NSE"}}

        def get(self, path, ttl=60, referer=None):
            if "share-holdings" in path:
                return [{"date": f"Q{i}", "pr_and_prgrp": 72 - i * 0.5, "public_val": 28 + i * 0.5} for i in range(5)]
            raise AssertionError(path)

        def ipos(self):
            return {"open_upcoming": [{"status": "open", "symbol": "NEWCO"}, {"status": "upcoming", "symbol": "UPCO"}],
                    "listed": [{"status": "listed", "symbol": "TCS", "type": "EQUITY", "issue_price": 100.0}]}

        def ipo_subscription(self, sym):
            return {"rows": [{"category": "QIB", "times": 3.2}]}

        def announcements(self, symbol, days=30):
            return []

    fake = FakeNse()
    for mod in ("app.market_data.nse", "app.analytics.service", "app.markets.sectors", "app.markets.today"):
        monkeypatch.setattr(f"{mod}.nse", lambda: fake)
    def no_screener(s):
        from app.core.http import FetchError
        raise FetchError("screener.in returned HTTP 404")
    monkeypatch.setattr("app.markets.today._screener_company", no_screener)  # Phase 4: Screener split (tested there)
    monkeypatch.setattr("app.markets.today.global_cues", lambda: {"rows": [{"name": "S&P 500", "change_pct": 0.3}], "errors": []})
    monkeypatch.setattr("app.markets.today.bse_indices", lambda: {"rows": [{"index": "BSE SENSEX", "last": 84000.0}]})
    monkeypatch.setattr(sources, "market_news", lambda limit=20: [{"title": "Markets close higher", "link": "https://e/1"}])
    monkeypatch.setattr(sources, "sector_search", lambda q, days=30, limit=20: [
        {"time": ago(2), "title": f"{q[:20]} results beat", "source": "Mint", "link": "https://m/1", "tag": "RESULTS"}])
    monkeypatch.setattr(sources, "company_news", lambda name, sym, days=14: [
        {"id": "g1", "url": "https://g/1", "company": name, "title": f"{name} net profit jumps 30%, beats estimates",
         "description": "", "source": "Mint", "source_kind": "news", "published_ts": time.time() - 86400}])
    monkeypatch.setattr(sources, "google_news", lambda q, limit=12, days=7: [
        {"time": ago(1), "title": "TCS bags large order", "link": "https://g/2", "source": "ET", "summary": "", "tags": ["deal"]}])
    monkeypatch.setattr(sources, "nse_announcements_feed", lambda: [
        {"id": "n1", "url": "https://nse/1", "company": "Tata Consultancy Services Limited", "title": "Outcome of board meeting",
         "description": "Regulation 30", "source": "NSE announcement", "source_kind": "exchange_filing", "published_ts": time.time() - 3600},
        {"id": "n2", "url": "https://nse/2", "company": "Unlisted Co Ltd", "title": "x", "description": "",
         "source": "NSE announcement", "source_kind": "exchange_filing", "published_ts": time.time()}])
    yield fake
    sectors.reset()
    shutil.rmtree(sectors._data_dir(), ignore_errors=True)


def _wait(client, headers, jid, timeout=60.0):
    end = time.time() + timeout
    while time.time() < end:
        j = client.get(f"/api/v1/jobs/{jid}", headers=headers).json()
        if j["state"] != "running":
            return j
        time.sleep(0.05)
    raise AssertionError("job did not finish")


# ---------------------------------------------------------------------- analytics
def test_smc_both_engines_and_mtf(client, admin, market):
    h = hdr(admin)
    r = client.get("/api/v1/analytics/smc/RELIANCE?tf=1d&bars=400", headers=h).json()
    assert r["engine"] == "mit" and r["mode"] == "demo" and r["trend"] in ("bullish", "bearish", "undefined")
    assert {"structure_events", "order_blocks", "fvgs", "chart_zones", "chart_markers", "levels"} <= set(r)
    assert r["range52"]["sessions"] == 250
    lab = client.get("/api/v1/analytics/smc/RELIANCE?tf=5m&engine=lab", headers=h).json()
    assert lab["engine"] == "lab" and lab["read"]["bias"] in ("bullish", "bearish", "neutral")
    assert "liquidity" in lab["read"] and "events" in lab["read"]
    m = client.get("/api/v1/analytics/mtf/RELIANCE", headers=h).json()
    assert [v["tf"] for v in m["timeframes"]] == ["15m", "1h", "1d", "1w"]
    assert m["combined"]["status"] and m["combined"]["weights"]["1d"] == 0.35
    assert client.get("/api/v1/analytics/smc/RELIANCE?tf=2d", headers=h).status_code in (400, 422)
    assert client.get("/api/v1/analytics/smc/bad!sym", headers=h).status_code in (400, 422)


def test_scanner_job_roles_and_results(client, admin, make_user, market):
    viewer = make_user("vic", "viewer")
    assert client.post("/api/v1/analytics/scan", headers=hdr(viewer), json={}).status_code == 403
    w = client.post("/api/v1/watchlists", headers=hdr(admin), json={"name": "Scan me", "symbols": ["TCS", "INFY", "SBIN"]}).json()
    j = client.post("/api/v1/analytics/scan", headers=hdr(admin),
                    json={"universe": "watchlist", "watchlist_id": w["id"], "with_mtf": False}).json()
    done = _wait(client, hdr(admin), j["id"])
    assert done["state"] == "done", done
    res = done["result"]
    assert res["universe"] == "watchlist Scan me" and len(res["results"]) == 3
    assert all(0 <= r["score"] <= 100 for r in res["results"])
    assert res["results"] == sorted(res["results"], key=lambda r: (-r["score"], r["symbol"]))
    j2 = client.post("/api/v1/analytics/scan", headers=hdr(admin), json={"universe": "nifty50", "tf": "1d", "with_mtf": True}).json()
    done2 = _wait(client, hdr(admin), j2["id"], 120)
    assert done2["state"] == "done" and len(done2["result"]["results"]) == 5
    assert any(r["matched"] or r["reasons"] is not None for r in done2["result"]["results"])


def test_breadth_and_index_contribution(client, admin, market):
    h = hdr(admin)
    b = client.get("/api/v1/analytics/breadth?index=NIFTY%2050", headers=h).json()
    assert b["members"] == 5 and b["advances"] + b["declines"] + b["unchanged"] == 5
    assert "near_52w_high" in b and b["mode"] == "demo"
    assert client.get("/api/v1/analytics/breadth?index=SENSEX", headers=h).status_code == 404
    ix = client.get("/api/v1/analytics/index/NIFTY%20BANK", headers=h).json()
    assert ix["available"] and ix["constituent_count"] == 2
    assert ix["contribution"]["method"].startswith("FREE-FLOAT")
    weights = {r["symbol"]: r["weight"] for r in ix["contribution"]["all"]}
    assert weights == {"SBIN": pytest.approx(33.33, abs=0.01), "HDFCBANK": pytest.approx(66.67, abs=0.01)}
    assert client.get("/api/v1/analytics/index/SENSEX", headers=h).json()["available"] is False


# ---------------------------------------------------------------------- markets (dalal)
def test_market_today_big_players_ipos(client, admin, market):
    h = hdr(admin)
    client.post("/api/v1/watchlists", headers=h, json={"name": "Mine", "symbols": ["TCS"]})
    t = client.get("/api/v1/markets/today", headers=h).json()
    assert t["errors"] == [] and t["breadth"][0] == {"index": "NIFTY 50", "advances": 30, "declines": 20, "ratio": 1.5,
                                                      "pe": 21.0, "pb": 3.0, "dy": 1.3}
    assert [e["symbol"] for e in t["events"]["mine"]] == ["TCS"] and t["clock"]["phase"]
    assert t["news"][0]["title"] == "Markets close higher"
    bp = client.get("/api/v1/markets/big-players", headers=h).json()
    assert bp["today"]["rows"][0]["mine"] is True and bp["fiidii"]["rows"]
    one = client.get("/api/v1/markets/big-players?symbol=TCS&days=30", headers=h).json()
    assert one["symbol"] == "TCS" and one["deals_summary"] == {"buy_value": 3_000_000.0, "sell_value": 1_450_000.0, "count": 2}
    assert one["changes"][0] == {"who": "Promoters", "now": 72, "qoq": 0.5, "yoy": 2.0, "since": "Q4", "last": "Q1", "quarter": "Q0"}
    ipo = client.get("/api/v1/markets/ipos", headers=h).json()
    assert ipo["open_upcoming"][0]["subscription"][0]["times"] == 3.2
    assert ipo["recent_mainboard"][0]["price"] > 0 and "vs_issue_pct" in ipo["recent_mainboard"][0]


# ---------------------------------------------------------------------- Sector Map (market-lab)
def test_sector_map_build_horizon_sector_and_stock(client, admin, make_user, market, monkeypatch):
    from app.markets import sectors
    monkeypatch.setattr(sectors.time, "sleep", lambda s: None)
    h = hdr(admin)
    st = client.get("/api/v1/markets/sectors/status", headers=h).json()
    assert st["ready"] is False and st["build_job"]
    done = _wait(client, h, st["build_job"], 120)
    assert done["state"] == "done", done
    assert done["result"]["stocks"] == 5 and done["result"]["classified"] == 5 and done["result"]["history"] >= 5
    sectors.watch_members()
    hz = client.get("/api/v1/markets/sectors?range=today", headers=h).json()
    assert hz["status"]["ready"] and len(hz["sectors"]) == 20 and hz["groups"][0] == "Tech & media"
    it = next(s for s in hz["sectors"] if s["name"] == "IT")
    assert it["rank"] == 1 and it["n"] == 2 and it["v"] == pytest.approx(0.2)
    hm = client.get("/api/v1/markets/sectors?range=m3", headers=h).json()
    assert hm["range"] == "m3" and hm["chart"] and hm["chart"]["dates"]
    v = client.get("/api/v1/markets/sectors/view/IT", headers=h).json()
    assert v["name"] == "IT" and v["n"] == 2 and {r["sym"] for g in v["groups"] for r in g["stocks"]} == {"TCS", "INFY"}
    assert v["news"][0]["tag"] == "RESULTS" and v["rank_hist"]
    s = client.get("/api/v1/markets/sectors/stock/TCS", headers=h).json()
    assert s["sector"]["name"] == "IT" and [p["sym"] for p in s["peers"]] and s["lines"]["stock"]
    assert client.get("/api/v1/markets/sectors/view/Nope", headers=h).status_code == 404
    assert client.get("/api/v1/markets/sectors/search?q=IT", headers=h).json()["results"][0] == {"type": "sector", "name": "IT"}
    tk = client.get("/api/v1/markets/sectors/tick?symbols=TCS,INFY", headers=h).json()
    assert tk["stocks"]["TCS"]["ltp"] == 101.0 and tk["nifty"]["last"] == 1000.0
    viewer = make_user("viv", "viewer")
    assert client.post("/api/v1/markets/sectors/rebuild", headers=hdr(viewer)).status_code == 403


# ---------------------------------------------------------------------- news
def test_news_stock_feed_poll_and_feeds(client, admin, make_user, market):
    h = hdr(admin)
    p = client.post("/api/v1/news/nse-announcements/poll", headers=h).json()
    assert p == {"fetched": 2, "matched": 1, "new": 1}
    assert client.post("/api/v1/news/nse-announcements/poll", headers=h).json()["new"] == 0
    n = client.get("/api/v1/news/stock/TCS", headers=h).json()
    kinds = {i["source_kind"] for i in n["items"]}
    assert kinds == {"news", "exchange_filing"}
    news_item = next(i for i in n["items"] if i["source_kind"] == "news")
    assert news_item["impact"] in ("positive", "strong positive") and news_item["category"] == "results"
    assert news_item["reaction"] is None or "return_pct" in news_item["reaction"]
    assert n["mood"]["considered"] >= 1 and "not price predictions" in n["method"]
    client.post("/api/v1/watchlists", headers=h, json={"name": "News", "symbols": ["TCS"]})
    f = client.get("/api/v1/news/feed?hours=72", headers=h).json()
    assert f["symbols"] == ["TCS"] and f["items"][0]["tags"] == ["deal"] and f["moves"][0]["symbol"] == "TCS"
    assert client.get("/api/v1/news/market", headers=h).json()["items"][0]["title"] == "Markets close higher"
    trader = make_user("tia", "trader")
    assert client.get("/api/v1/news/feeds", headers=hdr(trader)).status_code == 403
    bad = client.put("/api/v1/news/feeds", headers=h, json={"feeds": [{"name": "x", "url": "http://insecure"}]})
    assert bad.status_code in (400, 422)
    ok = client.put("/api/v1/news/feeds", headers=h, json={"feeds": [{"name": "My feed", "url": "https://feed.example/rss"}]})
    assert ok.json()["feeds"][0]["kind"] == "news"
    assert client.get("/api/v1/news/feeds", headers=h).json()["feeds"][0]["name"] == "My feed"


def test_sector_prices_only_take_real_time_quotes(market):
    """Delayed quotes (Yahoo) must not override NSE or be labelled live; broker ticks do."""
    from app.market_data.models import Quote
    from app.market_data.quote_hub import QUOTES
    from app.markets import sectors
    sectors.S["stocks"] = {"TCS": {"sym": "TCS", "ltp": 100.0, "pct": 1.0, "prev": 99.0}}
    sectors.S["indices"] = {"NIFTY IT": {"name": "NIFTY IT", "last": 1000.0, "pct": 0.5}}
    now = time.time()
    try:
        QUOTES.latest["TCS"] = Quote("TCS", 110.0, 99.0, 0, now, received_ts=now, mode="delayed", delay_seconds=900)
        QUOTES.latest["NIFTY IT"] = Quote("NIFTY IT", 1100.0, 990.0, 0, now, received_ts=now, mode="delayed", delay_seconds=900)
        assert sectors.price("TCS")["ltp"] == 100.0 and "live" not in sectors.price("TCS")
        assert sectors.index_value("NIFTY IT")["last"] == 1000.0
        QUOTES.latest["TCS"] = Quote("TCS", 110.0, 99.0, 0, now, received_ts=now, mode="live")
        p = sectors.price("TCS")
        assert p["ltp"] == 110.0 and p["live"] and p["pct"] == pytest.approx(11.11, abs=0.01)
    finally:
        QUOTES.latest.pop("TCS", None)
        QUOTES.latest.pop("NIFTY IT", None)
        sectors.reset()


def test_big_players_does_not_double_count_todays_deals(client, admin, market, monkeypatch):
    """NSE history says 11-DEC-2026, today's feed 11-Dec-2026: the same deal must count once."""
    hist = {"kind": "bulk", "date": "11-DEC-2026", "symbol": "TCS", "client": "Fund A", "side": "BUY", "qty": 1000.0, "price": 3000.0}
    monkeypatch.setattr(type(market), "deals_history",
                        lambda self, days=30, symbol=None, kind="bulk_deals": {"rows": [hist] if kind == "bulk_deals" else [], "source": {"name": "NSE"}})
    one = client.get("/api/v1/markets/big-players?symbol=TCS", headers=hdr(admin)).json()
    assert one["deals_summary"] == {"buy_value": 3_000_000.0, "sell_value": 0, "count": 1}


def test_nse_symbols_with_ampersand_are_url_encoded(monkeypatch):
    """M&M, J&KBANK: an unencoded '&' would cut the query string (Phase 2 quote and the Sector Map both use it)."""
    from app.market_data.nse import NseClient
    seen = []
    c = NseClient()
    monkeypatch.setattr(c, "get", lambda url, ttl=60, referer=None: seen.append(url) or {})
    for fn in (c.classification, c.quote):
        try:
            fn("M&M")
        except Exception:  # noqa: BLE001  (the empty fake response does not parse; only the URL matters)
            pass
    assert all(u.endswith("symbol=M%26M") for u in seen) and len(seen) == 2


def test_sector_since_does_not_double_count_the_day(monkeypatch):
    """When the daily history already ends with today's session, NSE's day move is not added again."""
    from datetime import datetime
    import pandas as pd
    from app.core.market_hours import IST
    from app.markets import sectors
    sectors.reset()
    sectors.U["hist"]["IDX:NIFTY IT"] = pd.DataFrame({"close": [100.0] * 69 + [100.0, 99.12],
                                                      "high": [1.0] * 71, "volume": [1.0] * 71},
                                                     index=pd.bdate_range(end="2026-12-11", periods=71))
    sectors.S["indices"] = {"NIFTY IT": {"last": 99.12, "pct": -0.88}}
    try:
        monkeypatch.setattr(sectors.market_hours, "now_ist", lambda: datetime(2026, 12, 12, 14, 0, tzinfo=IST))  # Saturday
        assert sectors.since("IT", "2026-12-11T10:00:00+05:30") == -0.88
        sectors._C.clear()
        monkeypatch.setattr(sectors.market_hours, "now_ist", lambda: datetime(2026, 12, 14, 11, 0, tzinfo=IST))  # Monday, open
        monkeypatch.setattr(sectors.market_hours, "is_trading_day", lambda d: True)
        assert sectors.since("IT", "2026-12-11T10:00:00+05:30") == pytest.approx(-1.75, abs=0.01)
    finally:
        sectors.reset()


def test_nse_cookie_warm_up_gives_up_quickly(monkeypatch):
    """NSE's home page can stall ~20 s before refusing: the warm-up uses a short timeout and no retry."""
    from app.market_data import nse as nse_mod
    calls = []

    class FakeHttp:
        def request(self, method, url, **kw):
            calls.append(kw)
            raise nse_mod.FetchError("www.nseindia.com returned HTTP 403")

    monkeypatch.setattr(nse_mod, "http", lambda: FakeHttp())
    c = nse_mod.NseClient()
    c.warm()
    c.warm()  # a refused warm-up is not retried on the next call
    assert len(calls) == 1 and calls[0]["timeout"] == nse_mod.WARM_TIMEOUT <= 6 and calls[0]["retries"] == 0
