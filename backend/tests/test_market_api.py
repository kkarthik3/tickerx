"""Phase 2 API tests (demo provider, no network): data sources, candles, quotes, live quote feed
over the WebSocket, universe endpoints, watchlists (CRUD, isolation, import) and Upstox OAuth."""
import sqlite3

from conftest import hdr


def test_providers_listing_and_admin_only_switch(client, admin, make_user):
    r = client.get("/api/v1/market/providers", headers=hdr(admin)).json()
    ids = {p["id"] for p in r["providers"]}
    assert ids == {"upstox", "angel", "kite", "fyers", "kite_mcp", "yahoo", "demo"} and r["active"] == "demo"
    angel = next(p for p in r["providers"] if p["id"] == "angel")
    assert not angel["configured"] and all("value" not in f for f in angel["fields"])
    trader = make_user("ted", "trader")
    assert client.put("/api/v1/market/providers/active", headers=hdr(trader), json={"provider": "yahoo"}).status_code == 403
    # a provider without credentials cannot become active; the old one stays
    bad = client.put("/api/v1/market/providers/active", headers=hdr(admin), json={"provider": "angel"})
    assert bad.status_code == 502 and bad.json()["error"]["code"] == "provider_error"
    ok = client.put("/api/v1/market/providers/active", headers=hdr(admin), json={"provider": "yahoo"})
    assert ok.status_code == 200 and ok.json()["active"] == "yahoo"
    client.put("/api/v1/market/providers/active", headers=hdr(admin), json={"provider": "demo"})


def test_credentials_are_write_only_and_scoped(client, admin):
    r = client.put("/api/v1/market/providers/kite/credentials", headers=hdr(admin),
                   json={"values": {"angel_pin": "1"}})
    assert r.status_code == 400
    r = client.put("/api/v1/market/providers/kite/credentials", headers=hdr(admin),
                   json={"values": {"kite_api_key": "k", "kite_access_token": "t"}})
    assert r.status_code == 200 and r.json()["provider"]["configured"]
    assert "t" not in [f.get("value") for f in r.json()["provider"]["fields"]]
    names = {s["name"] for s in client.get("/api/v1/secrets", headers=hdr(admin)).json()}
    assert {"kite_api_key", "kite_access_token"} <= names
    audit = client.get("/api/v1/audit", headers=hdr(admin)).json()
    assert any(a["action"] == "secret.set" for a in (audit["items"] if isinstance(audit, dict) else audit))


def test_candles_and_quotes_demo(client, admin, make_user):
    viewer = make_user("val", "viewer")
    c = client.get("/api/v1/market/candles/RELIANCE?tf=5m&bars=20", headers=hdr(viewer))
    assert c.status_code == 200, c.text
    body = c.json()
    assert body["mode"] == "demo" and len(body["bars"]) == 20 and body["tf"] == "5m"
    assert client.get("/api/v1/market/candles/RELIANCE?tf=7m", headers=hdr(viewer)).status_code == 400
    assert client.get("/api/v1/market/candles/bad$sym", headers=hdr(viewer)).status_code == 400
    q = client.get("/api/v1/market/quotes?symbols=RELIANCE,nifty%2050,tcs.ns,$$", headers=hdr(viewer)).json()
    assert set(q["quotes"]) == {"RELIANCE", "NIFTY 50", "TCS"} and q["invalid"] == ["$$"]
    assert q["quotes"]["TCS"]["status"] == "demo"


def test_live_quotes_over_websocket(client, admin):
    tok = admin["Authorization"].split()[1]
    with client.websocket_connect("/ws", subprotocols=["utp.v1", f"token.{tok}"]) as ws:
        ws.send_json({"op": "subscribe", "topics": ["quotes:INFY"]})
        got = None
        for _ in range(20):
            msg = ws.receive_json()
            if msg["topic"] == "quotes:INFY":
                got = msg["data"]
                break
        assert got and got["symbol"] == "INFY" and got["mode"] == "demo" and got["ltp"] > 0
    feed = client.get("/api/v1/market/feed", headers=hdr(admin)).json()
    assert feed["provider"] == "demo" and feed["running"]


def test_universe_endpoints(client, admin):
    from test_market_units import _install_universe
    _install_universe()
    r = client.get("/api/v1/market/universe/search?q=relia", headers=hdr(admin)).json()
    assert r["results"][0]["symbol"] == "RELIANCE"
    assert client.get("/api/v1/market/universe/lookup/500325", headers=hdr(admin)).json()["result"]["key"] == "RELIANCE"
    assert client.get("/api/v1/market/universe/lookup/NIFTY%2050", headers=hdr(admin)).json()["result"]["kind"] == "index"
    assert client.get("/api/v1/market/universe/lookup/ZZZZ", headers=hdr(admin)).status_code == 404
    assert client.get("/api/v1/market/universe/stats", headers=hdr(admin)).json()["both"] == 1
    assert client.get("/api/v1/market/universe/list?where=bse_only", headers=hdr(admin)).json()["total"] == 1
    assert len(client.get("/api/v1/market/indices", headers=hdr(admin)).json()["indices"]) == 14


def test_watchlist_crud_and_isolation(client, admin, make_user):
    a = make_user("tom", "trader")
    b = make_user("xavier", "viewer")
    r = client.post("/api/v1/watchlists", headers=hdr(a), json={"name": "Core", "symbols": ["reliance", "TCS.NS", "BSE:AMBALALSA", "NIFTY 50"]})
    assert r.status_code == 201, r.text
    w = r.json()
    assert w["symbols"] == ["RELIANCE", "TCS", "BSE:AMBALALSA", "NIFTY 50"]
    assert client.post("/api/v1/watchlists", headers=hdr(a), json={"name": "Core"}).status_code == 409
    bad = client.post("/api/v1/watchlists", headers=hdr(a), json={"name": "X", "symbols": ["ok", "no way!"]})
    assert bad.status_code == 400 and bad.json()["error"]["details"]["invalid"] == ["no way!"]
    wid = w["id"]
    assert client.post(f"/api/v1/watchlists/{wid}/symbols", headers=hdr(a), json={"symbol": "INFY"}).json()["symbols"][-1] == "INFY"
    assert "TCS" not in client.delete(f"/api/v1/watchlists/{wid}/symbols/TCS", headers=hdr(a)).json()["symbols"]
    p = client.patch(f"/api/v1/watchlists/{wid}", headers=hdr(a), json={"name": "Core 2", "notes": {"RELIANCE": "watch 1500"}})
    assert p.json()["name"] == "Core 2" and p.json()["items"][0]["note"] == "watch 1500"
    # another user can neither see nor change it
    assert client.get("/api/v1/watchlists", headers=hdr(b)).json()["watchlists"] == []
    assert client.patch(f"/api/v1/watchlists/{wid}", headers=hdr(b), json={"name": "mine"}).status_code == 404
    assert client.delete(f"/api/v1/watchlists/{wid}", headers=hdr(b)).status_code == 404
    second = client.post("/api/v1/watchlists", headers=hdr(a), json={"name": "Second"}).json()
    order = client.put("/api/v1/watchlists/order", headers=hdr(a), json={"ids": [second["id"], wid]}).json()
    assert [x["name"] for x in order["watchlists"]] == ["Second", "Core 2"]
    assert client.delete(f"/api/v1/watchlists/{wid}", headers=hdr(a)).status_code == 200
    assert len(client.get("/api/v1/watchlists", headers=hdr(a)).json()["watchlists"]) == 1


def test_watchlist_import_from_originals(client, admin, tmp_path, monkeypatch):
    dalal = tmp_path / "trader"
    dalal.mkdir()
    (dalal / "watchlist.txt").write_text("RELIANCE, TCS\nINFY\nbad!sym\n", encoding="utf-8")
    monkeypatch.setenv("TRADER_DATA_DIR", str(dalal))
    mit = tmp_path / "cache.sqlite3"
    con = sqlite3.connect(mit)
    con.executescript("CREATE TABLE watchlists(id INTEGER PRIMARY KEY, name TEXT, kind TEXT);"
                      "CREATE TABLE watchlist_items(watchlist_id INT, symbol TEXT, position INT);"
                      "INSERT INTO watchlists VALUES (1,'Banks','custom');"
                      "INSERT INTO watchlist_items VALUES (1,'HDFCBANK',0),(1,'ICICIBANK',1);")
    con.commit()
    con.close()
    monkeypatch.setenv("MIT_DB_PATH", str(mit))
    src = {s["source"]: s for s in client.get("/api/v1/watchlists/import/sources", headers=hdr(admin)).json()["sources"]}
    assert src["dalal"]["lists"][0]["count"] == 4 and src["mit"]["lists"][0]["name"] == "MIT: Banks"
    r = client.post("/api/v1/watchlists/import", headers=hdr(admin), json={"source": "dalal"}).json()
    assert r["imported"][0]["count"] == 3 and r["skipped"] == ["bad!sym"]
    client.post("/api/v1/watchlists/import", headers=hdr(admin), json={"source": "dalal"})  # idempotent
    client.post("/api/v1/watchlists/import", headers=hdr(admin), json={"source": "mit"})
    t = client.post("/api/v1/watchlists/import", headers=hdr(admin),
                    json={"source": "text", "name": "Pasted", "text": "SBIN; ITC\nLT"}).json()
    assert t["imported"][0]["count"] == 3
    lists = {w["name"]: w["symbols"] for w in client.get("/api/v1/watchlists", headers=hdr(admin)).json()["watchlists"]}
    assert lists == {"Dalal watchlist": ["RELIANCE", "TCS", "INFY"], "MIT: Banks": ["HDFCBANK", "ICICIBANK"],
                     "Pasted": ["SBIN", "ITC", "LT"]}


def test_upstox_oauth_state_is_required(client, admin):
    r = client.get("/api/v1/market/upstox/callback?code=abc&state=forged")
    assert r.status_code == 400 and "expired" in r.text
    r = client.get("/api/v1/market/upstox/callback?error=%3Cscript%3E")
    assert r.status_code == 400 and "<script>" not in r.text and "&lt;script&gt;" in r.text
    assert client.get("/api/v1/market/upstox/login", headers=hdr(admin)).status_code == 400  # no key yet
    st = client.get("/api/v1/market/upstox", headers=hdr(admin)).json()
    assert st["redirect_uri"].endswith("/api/v1/market/upstox/callback") and not st["token"]["has_token"]
    client.put("/api/v1/market/providers/upstox/credentials", headers=hdr(admin),
               json={"values": {"upstox_api_key": "K", "upstox_api_secret": "S"}})
    url = client.get("/api/v1/market/upstox/login", headers=hdr(admin)).json()["url"]
    assert url.startswith("https://api.upstox.com/v2/login/authorization/dialog?") and "client_id=K" in url


def test_broker_login_callback_connects_and_activates(client, admin, monkeypatch):
    from app.core.secrets import set_secret
    h = hdr(admin)
    assert client.get("/api/v1/market/fyers/login", headers=h).status_code >= 400  # keys not saved yet
    set_secret("fyers_app_id", "APP-100")
    set_secret("fyers_secret_key", "SEC")
    url = client.get("/api/v1/market/fyers/login", headers=h).json()["url"]
    state = url.split("state=")[1]

    async def fake_exchange(code):
        assert code == "AC"
        set_secret("fyers_access_token", "FT")
        return {"ok": True}
    monkeypatch.setattr("app.market_data.providers.fyers.exchange_auth_code", fake_exchange)
    assert "redirect_uri=http%3A%2F%2Ftestserver%2Ffyers%2Fcallback" in url  # OpenAlgo-style path
    r = client.get(f"/fyers/callback?s=ok&auth_code=AC&state={state}")
    assert r.status_code == 200 and "Connected to Fyers" in r.text
    assert client.get("/api/v1/market/providers", headers=h).json()["active"] == "fyers"
    again = client.get(f"/api/v1/market/fyers/callback?s=ok&auth_code=AC&state={state}")
    assert again.status_code == 400  # a state works once
