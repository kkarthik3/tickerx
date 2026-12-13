import time

import pytest
from sqlalchemy import inspect
from starlette.websockets import WebSocketDisconnect

from tests.conftest import hdr


def test_health_public(client):
    assert client.get("/api/v1/health").json()["status"] == "ok"


def test_status_lists_modules_honestly(client, admin):
    st = client.get("/api/v1/system/status", headers=hdr(admin)).json()
    mods = {m["key"]: m for m in st["modules"]}
    assert mods["core"]["status"] == "integrated"
    for key in ("market_data", "analytics", "markets", "research", "options", "flow", "daytrade", "strategies",
                "portfolio", "alerts", "scan", "optools", "learn"):
        assert mods[key]["status"] == "integrated", key
    # nothing beyond the current phase (14: Learn, the last roadmap phase) may claim to be integrated yet
    assert all(m["status"] == "planned" for k, m in mods.items() if m["phase"] > 14)
    assert st["clock"]["phase"]


def test_migrations_match_models(app):
    from app.db.base import Base, get_engine
    tables = set(inspect(get_engine()).get_table_names())
    assert set(Base.metadata.tables) <= tables
    assert "alembic_version" in tables


def test_ws_requires_token(client):
    with pytest.raises(WebSocketDisconnect) as e:
        with client.websocket_connect("/ws") as ws:
            ws.receive_text()
    assert e.value.code == 4401


def test_ws_subscribe_and_receive_job_updates(client, admin):
    from app.jobs.runner import runner
    runner().register("test.quick", lambda: 42, "Quick")
    token = admin["Authorization"].split()[1]
    with client.websocket_connect("/ws", subprotocols=["utp.v1", f"token.{token}"]) as ws:
        ws.send_json({"op": "subscribe", "topics": ["quotes:RELIANCE"]})
        ack = ws.receive_json()
        assert ack["topic"] == "_ack" and "quotes:RELIANCE" in ack["data"] and "jobs" in ack["data"]
        client.post("/api/v1/jobs", headers=hdr(admin), json={"name": "test.quick"})
        states = set()
        end = time.time() + 5
        while time.time() < end and "done" not in states:
            msg = ws.receive_json()
            if msg["topic"] == "jobs":
                states.add(msg["data"]["state"])
        assert "done" in states
        ws.send_json({"op": "ping"})
        assert ws.receive_json()["topic"] == "_pong"


def test_hub_wildcard_topics():
    from app.realtime.hub import Client
    c = Client(user_id=1, role="viewer", topics={"quotes:*"})
    assert c.wants("quotes:TCS") and not c.wants("alerts")
