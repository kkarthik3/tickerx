"""Phase 5 API: the trading desks end to end through FastAPI (roles, validation, audit), with NSE and
the option chain replaced by fakes and the order-flow desk on tredye-noti's demo fixture (no network)."""
from __future__ import annotations

import copy
from datetime import date

import pytest

from tests.conftest import hdr
from tests.test_parity_phase5 import EXPIRIES, closes, make_chain


@pytest.fixture
def radar_fake(monkeypatch):
    from app.options import radar, service
    service._CACHE.clear() if hasattr(service, "_CACHE") else None
    exps = list(EXPIRIES)
    chains = make_chain(1, 25900.0)

    def nse_get(path: str, ttl: float = 30):
        if "option-chain-contract-info" in path:
            return {"expiryDates": exps}
        exp = path.split("expiry=")[1].split("&")[0] if "expiry=" in path else exps[0]
        return {"records": copy.deepcopy(chains.get(exp, chains[exps[0]]))}
    monkeypatch.setattr(radar, "nse_get", nse_get)
    monkeypatch.setattr(radar, "yahoo_closes", lambda s: closes(3, 25900.0))
    monkeypatch.setattr(radar, "today_ist", lambda: date(2026, 12, 12))
    return exps


def test_options_radar_api(client, admin, make_user, radar_fake):
    viewer = hdr(make_user("vic", "viewer"))
    syms = client.get("/api/v1/options/symbols", headers=viewer).json()
    assert "NIFTY" in syms["indices"] if isinstance(syms, dict) and "indices" in syms else syms
    r = client.get("/api/v1/options/analyze", params={"symbol": "NIFTY"}, headers=viewer)
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["symbol"] == "NIFTY" and a["expiry"] == radar_fake[0] and len(a["strategies"]) >= 10
    pp = next(s for s in a["strategies"] if s["key"] == "protective_put")
    assert a["stock_leg"]["protective_put"] == 1 and pp["maxLoss"] > 0
    assert client.get("/api/v1/options/analyze", params={"symbol": "NIFTY", "expiry": "2026-12-18"},
                      headers=viewer).status_code == 400
    assert client.get("/api/v1/options/analyze", params={"symbol": "SENSEX"}, headers=viewer).status_code == 400
    assert client.get("/api/v1/options/analyze", params={"symbol": "../x"}, headers=viewer).status_code in (400, 422)


def test_daytrade_api(client, admin, make_user, monkeypatch):
    from app.daytrade import service as dt
    monkeypatch.setattr(dt, "provider_quote", lambda s: None)

    class FakeNse:
        def quote(self, s):
            return {"symbol": s, "price": 1000.0, "prev_close": 990.0, "circuit_high": 1089.0, "circuit_low": 891.0}
    monkeypatch.setattr(dt, "nse", lambda: FakeNse())
    trader, viewer = make_user("tia", "trader"), make_user("vic", "viewer")
    st = client.get("/api/v1/daytrade/state", headers=hdr(trader)).json()
    assert st["config"]["max_loss_per_trade"] == 1000 and st["clock"]["hm"] and st["today"] == []
    # viewers may look but not change risk settings or the log
    assert client.put("/api/v1/daytrade/config", headers=hdr(viewer), json={"fields": {"max_trades_per_day": 2}}).status_code == 403
    r = client.put("/api/v1/daytrade/config", headers=hdr(trader), json={"fields": {"max_trades_per_day": 2, "blocked": "yesbank, idea"}})
    assert r.status_code == 200, r.text
    assert r.json()["config"]["max_trades_per_day"] == 2 and r.json()["config"]["blocked"] == ["YESBANK", "IDEA"]
    bad = client.put("/api/v1/daytrade/config", headers=hdr(trader), json={"fields": {"no_entries_before": "15:00", "no_entries_after": "10:00"}})
    assert bad.status_code == 400
    assert client.put("/api/v1/daytrade/config", headers=hdr(trader), json={"fields": {"nonsense": 1}}).status_code == 400
    # settings are per user: the viewer still sees the defaults
    assert client.get("/api/v1/daytrade/state", headers=hdr(viewer)).json()["config"]["max_trades_per_day"] == 3
    p = client.post("/api/v1/daytrade/plan", headers=hdr(trader), json={"symbol": "RELIANCE", "entry": 1000, "stop_value": 1})
    assert p.status_code == 200, p.text
    body = p.json()
    assert body["plan"]["stop"] == 990 and body["sized"]["qty"] > 0 and "does not place orders" in body["note"]
    assert client.post("/api/v1/daytrade/log", headers=hdr(viewer), json={"symbol": "RELIANCE", "qty": 10, "entry": 1000, "max_loss": 100}).status_code == 403
    r = client.post("/api/v1/daytrade/log", headers=hdr(trader), json={"symbol": "reliance", "qty": 10, "entry": 1000, "max_loss": 100})
    assert r.status_code == 201 and r.json()["today"][0]["symbol"] == "RELIANCE"
    tid = r.json()["today"][0]["id"]
    assert client.get("/api/v1/daytrade/log", headers=hdr(viewer)).json()["today"] == []  # per user
    assert client.delete(f"/api/v1/daytrade/log/{tid}", headers=hdr(viewer)).status_code == 403
    assert client.delete(f"/api/v1/daytrade/log/{tid}", headers=hdr(trader)).json()["today"] == []
    assert client.delete(f"/api/v1/daytrade/log/{tid}", headers=hdr(trader)).status_code == 404
    audit = client.get("/api/v1/audit", headers=hdr(admin)).json()
    acts = {e["action"] for e in (audit["rows"] if isinstance(audit, dict) else audit)}
    assert {"daytrade.config", "daytrade.log", "daytrade.log_delete"} <= acts


def test_smartmoney_api_validation(client, admin):
    h = hdr(admin)
    assert client.get("/api/v1/smartmoney/chart", params={"sym": "RELIANCE", "tf": "7m"}, headers=h).status_code == 400
    assert client.get("/api/v1/smartmoney/chart", params={"sym": "../../x", "tf": "5m"}, headers=h).status_code == 400
    d = client.get("/api/v1/smartmoney/replay/dates", headers=h)
    assert d.status_code == 200
    live = client.get("/api/v1/smartmoney/live", params={"paths": False}, headers=h).json()
    assert "status" in live


def test_orderflow_desk_on_demo_data(client, admin, make_user):
    from app.flow.service import SERVICE
    SERVICE.reset_state()
    trader, viewer = make_user("tia", "trader"), make_user("vic", "viewer")
    assert client.post("/api/v1/orderflow/poll", headers=hdr(viewer), json={"demo": True}).status_code == 403
    r = client.post("/api/v1/orderflow/poll", headers=hdr(trader), json={"demo": True})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["sourceMode"] == "DEMO_REPLAY" and body["alertsTriggered"] >= 1
    st = client.get("/api/v1/orderflow/state", headers=hdr(viewer)).json()
    assert len(st["universe"]) == 10 and st["topBull"] and st["topBear"] and st["noOrders"] is True
    assert st["alerts"] and all(a["sourceMode"] == "DEMO_REPLAY" for a in st["alerts"])
    titles = " ".join(a["title"] for a in st["alerts"])
    assert "ORDER BLOCK" in titles or "Flow" in titles or "OB" in titles
    f = client.get("/api/v1/orderflow/funnel", params={"sort": "SETUP_SCORE"}, headers=hdr(viewer)).json()
    assert f["meta"]["counts"]["universeTotal"] == 10 and len(f["stocks"]) == 10
    assert all(0 <= s["setupScore"] <= 100 for s in f["stocks"])
    assert client.get("/api/v1/orderflow/funnel", params={"sort": "BOGUS"}, headers=hdr(viewer)).status_code == 400
    sym = st["topBull"][0]["symbol"]
    d = client.get(f"/api/v1/orderflow/stock/{sym}", headers=hdr(viewer)).json()
    assert d["symbol"] == sym and d["candles"] and d["obInfo"]["allOBs"] is not None
    assert client.get("/api/v1/orderflow/stock/NOPE", headers=hdr(viewer)).status_code == 404
    # settings: tredye's ranges are enforced (clamped), viewers cannot change them
    assert client.put("/api/v1/orderflow/config", headers=hdr(viewer), json={"topN": 3}).status_code == 403
    c = client.put("/api/v1/orderflow/config", headers=hdr(trader), json={"topN": 99, "pollIntervalSec": 5, "watchlist": [" sbin ", ""]})
    assert c.status_code == 200 and c.json()["config"]["topN"] == 15 and c.json()["config"]["pollIntervalSec"] == 15
    assert c.json()["config"]["watchlist"] == ["SBIN"]
    # demo alerts are not outcome-tracked, so the Edge Report stays empty (as in tredye-noti)
    e = client.get("/api/v1/orderflow/edge-report", params={"days": 7, "demo": True}, headers=hdr(viewer)).json()
    assert e["days"] == 7 and e["overall"]["n"] == 0
    # a second demo poll inside the cooldown raises nothing new
    again = client.post("/api/v1/orderflow/poll", headers=hdr(trader), json={"demo": True}).json()
    assert again["alertsTriggered"] == 0


def test_orderflow_outcomes_and_edge_report_from_db(client, admin):
    """Live alerts get outcome rows; the Edge Report reads them back (tredye listOutcomeRows + buildEdgeReport)."""
    from app.db.base import session_scope
    from app.db.domain_models import FlowAlert, FlowAlertOutcome
    from app.flow.outcomes import create_outcome_seed
    from app.flow.service import OUTCOME_COLS, SERVICE
    t0 = 1796961300 * 1000 + 30 * 60000  # 2026-12-11 09:45 IST
    alert = {"symbol": "SBIN", "type": "IN_ZONE", "priority": "HIGH", "side": "BULL", "action": "BUY", "title": "t",
             "message": "m", "ltp": 800.0, "agree": 5, "totalChecks": 5, "strengthScore": 82, "invalidation": 790.0,
             "target1": 810.0, "target2": 820.0, "createdAt": t0, "sourceMode": "LIVE_QUOTES", "sector": "Bank"}
    aid = SERVICE.store.insert_alert(alert)
    seed = create_outcome_seed(aid, alert, "LIVE_QUOTES")
    seed.update(status="DONE", ret_close=1.25, ret_15m=0.4, first_hit="T1", t1_hit_at=t0 + 600000, mfe_pct=1.5, mae_pct=0.2)
    with session_scope() as db:
        db.add(FlowAlertOutcome(**{c: seed.get(c) for c in OUTCOME_COLS}))
    e = client.get("/api/v1/orderflow/edge-report", params={"days": 365}, headers=hdr(admin)).json()
    assert e["overall"]["n"] == 1 and e["overall"]["winRatePct"] == 100 and e["overall"]["t1FirstPct"] == 100
    assert e["byAgree"][0]["key"] == "5/5" and e["bySector"][0]["key"] == "Bank" and e["recent"][0]["symbol"] == "SBIN"
    with session_scope() as db:
        assert db.get(FlowAlert, aid).sector == "Bank"
