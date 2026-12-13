"""Phase 7 API: holdings with the edit lock and signals, the Kite import, options paper positions, alert rules and
their firing and delivery, market-lab's index ORB journal and the market-lab history import. Prices, NSE and
Kite are fakes (no network)."""
from __future__ import annotations

import time
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

from tests.conftest import hdr
from tests.test_phase3_api import market  # noqa: F401 - fixture: a five-stock universe and a fake NSE
from tests.test_phase5_api import radar_fake  # noqa: F401 - fixture: the option chain from the radar parity test

API = "/api/v1"
IST = ZoneInfo("Asia/Kolkata")


def _wait(client, h, jid, timeout=60.0):
    end = time.time() + timeout
    while time.time() < end:
        j = client.get(f"{API}/jobs/{jid}", headers=h).json()
        if j["state"] != "running":
            return j
        time.sleep(0.1)
    raise AssertionError("job did not finish")


@pytest.fixture
def prices(monkeypatch):
    from app.portfolio import holdings
    from app.research import stock
    book = {"RELIANCE": (1300.0, 1287.0), "TCS": (3000.0, 3030.0), "INFY": (1500.0, 1500.0)}

    def quotes(symbols):
        out = {s: {"symbol": s, "price": book[s][0], "prev_close": book[s][1],
                   "change_pct": round((book[s][0] / book[s][1] - 1) * 100, 2), "source": {"name": "fake"}}
               for s in symbols if s in book}
        return out, [f"No price for {s}" for s in symbols if s not in book]
    monkeypatch.setattr(holdings, "quotes", quotes)
    monkeypatch.setattr(stock, "cap_bucket", lambda s, q=None: "large")
    return book


# ---------------------------------------------------------------------- holdings (dalal)
def test_portfolio_lock_save_and_value(client, admin, make_user, prices):
    a, b = make_user("ann", "viewer"), make_user("bob", "trader")
    r = client.get(f"{API}/portfolio", headers=hdr(a)).json()
    assert r["rows"] == [] and r["portfolio"]["edits_allowed"] is False
    body = {"cash": 5000, "positions": [{"symbol": "reliance", "qty": 10, "avg": 1200},
                                        {"symbol": "TCS.NS", "qty": "5", "avg": "3200"}, {"symbol": "", "qty": 1, "avg": 1}]}
    # dalal's lock: edits refused until the user turns them on
    r = client.put(f"{API}/portfolio", headers=hdr(a), json=body)
    assert r.status_code == 409 and r.json()["error"]["code"] == "portfolio_locked"
    assert client.put(f"{API}/portfolio/lock", headers=hdr(a), json={"allowed": True}).json()["portfolio"]["edits_allowed"]
    bad = client.put(f"{API}/portfolio", headers=hdr(a), json={"positions": [{"symbol": "RELIANCE", "qty": -1, "avg": 10}]})
    assert bad.status_code == 400 and "Quantity for RELIANCE" in bad.json()["error"]["message"]
    assert client.put(f"{API}/portfolio", headers=hdr(a), json={"positions": [{"symbol": "??", "qty": 1, "avg": 1}]}).status_code == 400
    saved = client.put(f"{API}/portfolio", headers=hdr(a), json=body).json()["portfolio"]
    assert [p["symbol"] for p in saved["positions"]] == ["RELIANCE", "TCS"] and saved["cash"] == 5000
    assert saved["source"] == "manual" and saved["updated_at"]
    v = client.get(f"{API}/portfolio", headers=hdr(a)).json()
    total = 10 * 1300 + 5 * 3000
    rel = next(x for x in v["rows"] if x["symbol"] == "RELIANCE")
    assert v["total"] == total and rel["value"] == 13000 and rel["cost"] == 12000
    assert rel["weight_pct"] == pytest.approx(13000 / total * 100) and rel["cap"] == "large" and rel["change_pct"] == 1.01
    # each user has their own portfolio
    assert client.get(f"{API}/portfolio", headers=hdr(b)).json()["portfolio"]["positions"] == []
    audit = client.get(f"{API}/audit", headers=hdr(admin)).json()
    actions = [x["action"] for x in (audit["items"] if isinstance(audit, dict) else audit)]
    assert "portfolio.saved" in actions and "portfolio.edits_allowed" in actions


def test_portfolio_signals_job(client, admin, make_user, prices, monkeypatch):
    from app.research import stock
    analyses = {
        "RELIANCE": {"tech": {"rsi14": 78, "above_200": True, "sma200": 1100, "atr14": 25, "from_high_pct": -2, "ret_6m": 12},
                     "score": {"score": 70, "rules_checked": 6}, "errors": []},
        "TCS": {"tech": {"rsi14": 40, "above_200": False, "sma200": 3400, "atr14": 50, "from_high_pct": -30, "ret_6m": -25},
                "score": {"score": 35, "rules_checked": 6}, "errors": []},
        "INFY": {"tech": {"rsi14": 50, "above_200": True, "sma200": 1400, "atr14": 20, "from_high_pct": -20, "ret_6m": 5},
                 "score": {"score": 72, "rules_checked": 6}, "errors": []},
    }
    monkeypatch.setattr(stock, "analyse_symbol", lambda s, need_fund=True: analyses[s])
    u = make_user("sid", "viewer")
    client.put(f"{API}/portfolio/lock", headers=hdr(u), json={"allowed": True})
    client.put(f"{API}/portfolio", headers=hdr(u), json={"positions": [
        {"symbol": "RELIANCE", "qty": 100, "avg": 1000}, {"symbol": "TCS", "qty": 2, "avg": 3500}, {"symbol": "INFY", "qty": 3, "avg": 1600}]})
    j = client.post(f"{API}/jobs", headers=hdr(u), json={"name": "portfolio.signals"}).json()
    res = _wait(client, hdr(u), j["id"])
    assert res["state"] == "done", res
    rows = {r["symbol"]: r for r in res["result"]["rows"]}
    # RELIANCE is ~92 % of the portfolio, above the 15 % cap of the Day Trade risk defaults
    assert rows["RELIANCE"]["signal"]["action"] == "Trim (too big)" and res["result"]["max_position_pct"] == 15
    assert rows["TCS"]["signal"]["action"] == "Review / consider exit"
    assert rows["INFY"]["signal"]["action"] == "Add on dips"
    assert rows["RELIANCE"]["signal"]["review_below"] == round(max(1300 - 75, 1100 * 0.97), 2)
    # another user's job reads that user's portfolio, not this one
    other = make_user("tom", "viewer")
    j2 = client.post(f"{API}/jobs", headers=hdr(other), json={"name": "portfolio.signals"}).json()
    assert _wait(client, hdr(other), j2["id"])["result"]["rows"] == []


def test_kite_peek_and_import_admin_only(client, admin, make_user, monkeypatch):
    from app.market_data.providers import kite_mcp

    class FakeKite:
        def available(self):
            return True

        def holdings(self):
            return [{"symbol": "INFY", "exchange": "NSE", "qty": 4, "avg": 1450.123, "price": 1500, "pnl": 199, "day_change_pct": 0.5}]

        def mf_holdings(self):
            return [{"fund": "Some Fund", "units": 10, "nav": 50, "pnl": 20}]

        def margins(self):
            return {"equity": {"available": {"live_balance": 12345.5}}}
    monkeypatch.setattr(kite_mcp, "client", lambda: FakeKite())
    t = make_user("kim", "trader")
    assert client.get(f"{API}/portfolio/kite/peek", headers=hdr(t)).status_code == 403
    assert client.post(f"{API}/portfolio/kite/import", headers=hdr(t)).status_code == 403
    peek = client.get(f"{API}/portfolio/kite/peek", headers=hdr(admin)).json()
    assert peek["holdings"][0]["symbol"] == "INFY" and peek["mf_holdings"][0]["fund"] == "Some Fund"
    assert client.post(f"{API}/portfolio/kite/import", headers=hdr(admin)).status_code == 409   # locked
    client.put(f"{API}/portfolio/lock", headers=hdr(admin), json={"allowed": True})
    pf = client.post(f"{API}/portfolio/kite/import", headers=hdr(admin)).json()["portfolio"]
    assert pf["positions"] == [{"symbol": "INFY", "qty": 4, "avg": 1450.12}]
    assert pf["cash"] == 12345.5 and pf["source"] == "kite (read-only import)"


# ---------------------------------------------------------------------- options paper positions (radar)
def test_paper_positions(client, admin, make_user, radar_fake):
    from app.options import service
    from app.portfolio import paper
    t, v = make_user("pat", "trader"), make_user("vee", "viewer")
    a = client.get(f"{API}/options/analyze", params={"symbol": "NIFTY"}, headers=hdr(t)).json()
    st = next(s for s in a["strategies"] if s["key"] == "bull_call_spread")
    assert client.post(f"{API}/portfolio/paper", headers=hdr(v), json={"symbol": "NIFTY", "key": st["key"]}).status_code == 403
    assert client.post(f"{API}/portfolio/paper", headers=hdr(t), json={"symbol": "NIFTY", "key": "nope"}).status_code == 404
    r = client.post(f"{API}/portfolio/paper", headers=hdr(t), json={"symbol": "NIFTY", "key": st["key"], "lot": 65})
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["expiry"] == a["expiry"] and p["net"] == st["net"] and p["lot"] == 65 and p["unit"] == st["unit"]
    assert [(l["action"], l["strike"], l["type"], l["price"]) for l in p["legs"]] == \
           [(l["action"], l["strike"], l["type"], l["price"]) for l in st["legs"]]
    pp = client.post(f"{API}/portfolio/paper", headers=hdr(t), json={"symbol": "NIFTY", "key": "protective_put", "lot": 65}).json()
    assert pp["stock_leg"] is True
    # live P&L: the radar's renderPos (mid now − entry for BUY, entry − mid now for SELL) × lot
    lst = client.get(f"{API}/portfolio/paper", headers=hdr(t)).json()
    assert lst["source"]["name"] == "NSE option chain" and lst["source"]["fetched_at"]  # D19 (Phase 8)
    mine = next(x for x in lst["open"] if x["id"] == p["id"])
    expect = 0.0
    for leg in p["legs"]:
        cur = paper.price_of(a, leg["strike"], leg["type"])
        expect += (cur - leg["price"]) if leg["action"] == "BUY" else (leg["price"] - cur)
    assert mine["pnl"] == round(expect * 65, 2) and mine["pnl"] < 0          # entry at ask/bid, valued at mid
    assert lst["open_pnl"] == pytest.approx(sum(x["pnl"] for x in lst["open"]))
    # stock leg counted for the protective put: spot now − spot then is 0 here
    assert next(x for x in lst["open"] if x["id"] == pp["id"])["pnl"] is not None
    # other users see nothing and cannot touch it
    assert client.get(f"{API}/portfolio/paper", headers=hdr(v)).json()["open"] == []
    other = make_user("ola", "trader")
    assert client.post(f"{API}/portfolio/paper/{p['id']}/close", headers=hdr(other)).status_code == 404
    c = client.post(f"{API}/portfolio/paper/{p['id']}/close", headers=hdr(t)).json()
    assert c["status"] == "closed" and c["close_pnl"] == mine["pnl"]
    assert client.post(f"{API}/portfolio/paper/{p['id']}/close", headers=hdr(t)).status_code == 400
    lst = client.get(f"{API}/portfolio/paper", headers=hdr(t)).json()
    assert [x["id"] for x in lst["closed"]] == [p["id"]] and lst["closed_pnl"] == c["close_pnl"]
    assert client.delete(f"{API}/portfolio/paper/{p['id']}", headers=hdr(t)).json() == {"ok": True}
    # a position whose expiry has left the chain shows no P&L, with a reason
    service._cache.clear()
    pos = paper.pnl({"symbol": "NIFTY", "expiry": "01-Jan-2020", "legs": [], "lot": 1, "spot": 1}, a)
    assert pos is None


# ---------------------------------------------------------------------- alerts (MIT + radar)
def _q(sym, ltp, prev):
    from app.market_data.models import Quote
    return Quote(sym, ltp, prev, 1000, time.time(), mode="demo", source="test")


def test_alert_rules_api_and_validation(client, admin, make_user, market):
    u, other = make_user("amy", "viewer"), make_user("odo", "viewer")
    add = lambda h, **b: client.post(f"{API}/alerts/rules", headers=hdr(h), json=b)  # noqa: E731
    assert add(u, symbol="RELIANCE", kind="nope").status_code == 400
    assert add(u, symbol="RELIANCE", kind="price_above").status_code == 400            # needs a value
    assert add(u, symbol="RELIANCE", kind="move_pct", value=-2).status_code == 400
    assert add(u, symbol="NOSUCH", kind="price_above", value=10).status_code == 404
    assert add(u, symbol="SENSEX", kind="options_view").status_code == 400             # BSE-only for the radar
    r = add(u, symbol="reliance", kind="price_above", value=1300)
    assert r.status_code == 201 and r.json()["symbol"] == "RELIANCE" and r.json()["state"] == {"armed": True}
    n = add(u, symbol="TCS", kind="news_strong", value=5).json()
    assert n["value"] is None                                                           # news rules take no value
    assert add(u, symbol="NIFTY", kind="options_view").status_code == 201
    ov = client.get(f"{API}/alerts", headers=hdr(u)).json()
    assert len(ov["rules"]) == 3 and "options_view" in ov["kinds"] and ov["unread"] == 0
    assert client.get(f"{API}/alerts", headers=hdr(other)).json()["rules"] == []
    rid = r.json()["id"]
    assert client.patch(f"{API}/alerts/rules/{rid}", headers=hdr(other), json={"active": False}).status_code == 404
    p = client.patch(f"{API}/alerts/rules/{rid}", headers=hdr(u), json={"value": 1350, "repeat": True}).json()
    assert p["value"] == 1350 and p["repeat"] is True
    assert client.patch(f"{API}/alerts/rules/{n['id']}", headers=hdr(u), json={"value": 3}).status_code == 400
    assert client.delete(f"{API}/alerts/rules/{n['id']}", headers=hdr(u)).json() == {"ok": True}
    assert len(client.get(f"{API}/alerts", headers=hdr(u)).json()["rules"]) == 2


def test_quote_alerts_fire_once_rearm_and_reach_only_the_owner(client, admin, make_user, market):
    from app.alerts import engine
    u, other = make_user("una", "viewer"), make_user("oli", "viewer")
    add = lambda h, **b: client.post(f"{API}/alerts/rules", headers=hdr(h), json=b).json()  # noqa: E731
    once = add(u, symbol="RELIANCE", kind="price_above", value=1300)
    rep = add(u, symbol="TCS", kind="price_below", value=3000, repeat=True)
    move = add(u, symbol="INFY", kind="move_pct", value=2)
    tok = lambda h: h["Authorization"].split()[1]  # noqa: E731
    with client.websocket_connect("/ws", subprotocols=["utp.v1", f"token.{tok(u)}"]) as ws_u, \
            client.websocket_connect("/ws", subprotocols=["utp.v1", f"token.{tok(other)}"]) as ws_o:
        ws_u.send_json({"op": "ping"}); ws_u.receive_json()
        ws_o.send_json({"op": "ping"}); ws_o.receive_json()
        assert engine.check_quotes({"RELIANCE": _q("RELIANCE", 1299, 1290), "TCS": _q("TCS", 3010, 3000),
                                    "INFY": _q("INFY", 1515, 1500)}) == []
        f = engine.check_quotes({"RELIANCE": _q("RELIANCE", 1301.5, 1290), "TCS": _q("TCS", 2990, 3000),
                                 "INFY": _q("INFY", 1533, 1500)})
        assert sorted(e["title"] for e in f) == ["INFY up 2.2% today", "RELIANCE above 1,300.00", "TCS below 3,000.00"]
        assert next(e for e in f if e["symbol"] == "RELIANCE")["message"] == "RELIANCE is at ₹1,301.50 (+0.89% today)"
        got = []
        end = time.time() + 5
        while len(got) < 3 and time.time() < end:
            m = ws_u.receive_json()
            if m["topic"] == "alerts":
                got.append(m["data"]["title"])
        assert sorted(got) == sorted(e["title"] for e in f)
        ws_o.send_json({"op": "ping"})
        assert ws_o.receive_json()["topic"] == "_pong"            # nothing for the other user before the pong
    # one-shot rule is now off; the repeating rule waits for the price to come back; the move fired today
    assert engine.check_quotes({"RELIANCE": _q("RELIANCE", 1320, 1290), "TCS": _q("TCS", 2980, 3000),
                                "INFY": _q("INFY", 1550, 1500)}) == []
    assert engine.check_quotes({"TCS": _q("TCS", 3005, 3000)}) == []         # back above: re-armed
    again = engine.check_quotes({"TCS": _q("TCS", 2995, 3000)})
    assert [e["title"] for e in again] == ["TCS below 3,000.00"]
    ov = client.get(f"{API}/alerts", headers=hdr(u)).json()
    rules = {r["id"]: r for r in ov["rules"]}
    assert rules[once["id"]]["active"] is False and rules[rep["id"]]["active"] is True and rules[move["id"]]["last_fired"]
    assert ov["unread"] == 4 and len(ov["events"]) == 4
    assert client.get(f"{API}/alerts", headers=hdr(other)).json()["events"] == []
    one = ov["events"][0]["id"]
    assert client.post(f"{API}/alerts/events/read", headers=hdr(u), json={"ids": [one]}).json()["unread"] == 3
    assert client.post(f"{API}/alerts/events/read", headers=hdr(u), json={}).json()["unread"] == 0
    assert client.delete(f"{API}/alerts/events", headers=hdr(u)).json()["deleted"] == 4


def test_quotes_are_not_checked_while_nse_is_closed(client, admin, make_user, market, monkeypatch):
    from app.alerts import engine
    from app.market_data.registry import REGISTRY
    u = make_user("cal", "viewer")
    client.post(f"{API}/alerts/rules", headers=hdr(u), json={"symbol": "INFY", "kind": "move_pct", "value": 1})
    monkeypatch.setattr(type(REGISTRY), "active_id", property(lambda self: "yahoo"))
    monkeypatch.setattr(engine.market_hours, "is_open", lambda now=None: False)
    assert engine.check_quotes({"INFY": _q("INFY", 1600, 1500)}) == []
    monkeypatch.setattr(engine.market_hours, "is_open", lambda now=None: True)
    assert len(engine.check_quotes({"INFY": _q("INFY", 1600, 1500)})) == 1


def test_news_results_and_options_view_alerts(client, admin, make_user, market):
    from app.alerts import engine
    from app.research import fundamentals
    u = make_user("nia", "viewer")
    for b in ({"symbol": "TCS", "kind": "news_strong"}, {"symbol": "TCS", "kind": "results"},
              {"symbol": "NIFTY", "kind": "options_view"}):
        assert client.post(f"{API}/alerts/rules", headers=hdr(u), json=b).status_code == 201
    now = time.time()
    items = [{"id": "a", "title": "TCS wins a large deal", "impact": "strong positive", "published_ts": now + 5, "url": "https://x/a"},
             {"id": "b", "title": "TCS quarterly update", "impact": "positive", "published_ts": now + 5},
             {"id": "c", "title": "Old TCS story", "impact": "strong negative", "published_ts": now - 86400}]
    f = engine.check_news("TCS", items)
    assert [(e["title"], e["message"], e["url"]) for e in f] == [("TCS: strong positive news", "TCS wins a large deal", "https://x/a")]
    assert engine.check_news("TCS", items) == []                                   # never the same story twice
    # the NSE filings feed calls its result listeners after an import
    assert engine.on_results in fundamentals.RESULT_LISTENERS
    for fn in fundamentals.RESULT_LISTENERS:
        fn("TCS", "Official results filed on NSE (13-Dec-2026).", "https://nse/x.xml")
    ev = client.get(f"{API}/alerts/events", headers=hdr(u)).json()["events"]
    assert ev[0]["title"] == "TCS: new results filed" and ev[0]["url"] == "https://nse/x.xml"
    # options view: the first read sets the baseline, a change fires, then new event risk fires
    d = {"symbol": "NIFTY", "view": "bullish", "event": False, "confidence": 70, "expiry": "29-Dec-2026",
         "strategies": [{"name": "Bull Call Spread", "fit": "recommended"}], "atm_iv": 12.5, "dte": 16}
    assert engine.check_options("NIFTY", d) == []
    assert engine.check_options("NIFTY", d) == []
    f = engine.check_options("NIFTY", {**d, "view": "neutral", "confidence": 55})
    assert [(e["title"], e["message"]) for e in f] == [("NIFTY view changed: bullish → neutral", "Confidence 55% · top: Bull Call Spread")]
    f = engine.check_options("NIFTY", {**d, "view": "neutral", "event": True})
    assert [(e["title"], e["message"]) for e in f] == [("NIFTY: event/expiry risk detected", "IV 12.5 · DTE 16")]


# ---------------------------------------------------------------------- market-lab: ORB journal and history import
def test_orb_journal_schedule(client, admin, make_user, monkeypatch):
    from app.strategies import lab_service as lab
    from app.strategies.lab import live as LV
    v = make_user("joe", "viewer")
    j = client.get(f"{API}/strategies/lab/journal", headers=hdr(v)).json()
    assert j["trades"] == [] and j["symbols"] == ["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX"]
    calls = []
    monkeypatch.setattr(LV, "paper_tick", lambda: calls.append(1))
    for when, expect in ((datetime(2026, 12, 12, 10, 0, tzinfo=IST), 0),     # Saturday
                         (datetime(2026, 12, 14, 9, 10, tzinfo=IST), 0),     # before 09:15
                         (datetime(2026, 12, 14, 10, 0, tzinfo=IST), 1),
                         (datetime(2026, 12, 14, 15, 36, tzinfo=IST), 1)):   # after 15:35
        monkeypatch.setattr(lab.mh, "now_ist", lambda w=when: w)
        lab.scheduled_paper()
        assert len(calls) == expect, when
    # the journal's summary counts closed trades only (market-lab chart_trades summary)
    LV.JOURNAL.parent.mkdir(parents=True, exist_ok=True)
    LV.JOURNAL.write_text('{"trades": [{"sym": "NIFTY", "side": 1, "t_in": 1, "status": "CLOSED", "R": 1.5}, '
                          '{"sym": "NIFTY", "side": -1, "t_in": 2, "status": "CLOSED", "R": -1.0}, '
                          '{"sym": "SENSEX", "side": 1, "t_in": 3, "status": "OPEN", "R": 0.4}]}')
    try:
        s = client.get(f"{API}/strategies/lab/journal", headers=hdr(v)).json()["summary"]
        assert s == {"n": 2, "win": 50.0, "avgR": 0.25, "totR": 0.5}
    finally:
        LV.JOURNAL.unlink()


def test_marketlab_import_adds_only_missing_bars(client, admin, make_user, tmp_path, monkeypatch):
    from app.core.config import get_settings
    from app.market_data import bars as barstore
    from app.market_data.models import Candles
    days = pd.bdate_range(end="2026-12-11", periods=30, tz="Asia/Kolkata") + pd.Timedelta(hours=9, minutes=15)
    t = np.array([int(d.timestamp()) for d in days])
    # the store already has the last 10 days; market-lab has all 30, with different prices on the overlap
    st = barstore.store()
    st.merge("yahoo", Candles("RELIANCE", "1d", t[-10:], *[np.full(10, 100.0)] * 4, np.full(10, 5, dtype=np.int64), "yahoo", "cache"))
    ml = tmp_path / "market-lab" / "data" / "bars"
    (ml / "1d").mkdir(parents=True)
    (ml / "5m").mkdir()
    pd.DataFrame({"open": 50.0, "high": 51.0, "low": 49.0, "close": 50.5, "volume": 7.0}, index=days).to_pickle(ml / "1d" / "RELIANCE.pkl")
    five = pd.date_range("2026-12-11 09:15", periods=75, freq="5min", tz="Asia/Kolkata")
    pd.DataFrame({"open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "volume": 3.0}, index=five).to_pickle(ml / "5m" / "NIFTY.pkl")
    (ml / "1d" / "BROKEN.pkl").write_text("not a pickle")
    monkeypatch.setattr(get_settings(), "marketlab_dir", tmp_path / "market-lab")
    from app.jobs import runner as runner_mod
    monkeypatch.setattr(runner_mod, "REUSE_SECONDS", 0)       # the second run must really run
    t_user = make_user("tim", "trader")
    assert client.post(f"{API}/jobs", headers=hdr(t_user), json={"name": "lab.import"}).status_code == 403
    j = client.post(f"{API}/jobs", headers=hdr(admin), json={"name": "lab.import"}).json()
    res = _wait(client, hdr(admin), j["id"])
    assert res["state"] == "done", res
    r = res["result"]
    assert r["files"] == 3 and r["series_extended"] == 2 and r["bars_added"] == 20 + 75 and r["error_count"] == 1
    c = st.read("yahoo", "1d", "RELIANCE")
    assert len(c) == 30 and list(c.c[:20]) == [50.5] * 20 and list(c.c[-10:]) == [100.0] * 10   # store's bars kept
    n = st.read("yahoo", "5m", "NIFTY 50")                                     # market-lab's name → platform symbol
    assert n is not None and len(n) == 75 and n.t[0] == int(five[0].timestamp())
    again = _wait(client, hdr(admin), client.post(f"{API}/jobs", headers=hdr(admin), json={"name": "lab.import"}).json()["id"])
    assert again["result"]["bars_added"] == 0


def test_per_user_jobs_stay_private(client, admin, make_user, prices, monkeypatch):
    """Phase 4's fund analysis took ``user_id`` from the job request, so anyone could read another user's funds,
    and every job id went to every window, where ``GET /jobs/{id}`` returned the result. Per-user jobs now run
    for the caller only and only the caller sees them."""
    from app.research import stock
    seen = []
    monkeypatch.setattr(stock, "mf_list", lambda uid: seen.append(uid) or [])
    a, b = make_user("ali", "viewer"), make_user("bea", "viewer")
    forged = client.post(f"{API}/jobs", headers=hdr(b), json={"name": "research.mf_portfolio", "params": {"user_id": a["_id"]}}).json()
    _wait(client, hdr(b), forged["id"])
    assert seen == [b["_id"]] and "user_id" not in forged["params"]
    ja = client.post(f"{API}/jobs", headers=hdr(a), json={"name": "portfolio.signals"}).json()
    jb = client.post(f"{API}/jobs", headers=hdr(b), json={"name": "portfolio.signals"}).json()
    assert ja["id"] != jb["id"]                                     # never one user's job handed to another
    _wait(client, hdr(a), ja["id"])
    assert client.get(f"{API}/jobs/{ja['id']}", headers=hdr(b)).status_code == 404
    assert ja["id"] not in [j["id"] for j in client.get(f"{API}/jobs", headers=hdr(b)).json()["jobs"]]
    assert client.get(f"{API}/jobs/{ja['id']}", headers=hdr(a)).json()["state"] == "done"
