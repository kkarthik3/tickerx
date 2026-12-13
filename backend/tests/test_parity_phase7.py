"""Phase 7 parity: the alert texts and firing rules against the originals' own code.

- market-intelligence-terminal ``app/alerts.py`` (``Alerts`` with a stand-in settings store) is loaded from the
  original file and fed the same quote batches, news and results as the platform's engine. Not compared: a
  *repeating* price rule, which MIT fires on every batch while the price stays beyond the level and the
  platform fires once per crossing (a deliberate fix, tested in ``test_phase7_api``).
- options-strategy-radar ``maybeAlert`` is cut out of ``static/index.html`` and run with ``node`` (the
  browser's ``Notification`` replaced by a recorder) on the same sequence of radar results as the platform's
  ``view_texts``.

Holding signals (dalal ``holding_signal``) are enforced as an exact copy by ``test_parity_phase4``, and
market-lab's ``journal`` / ``paper_tick`` by the definition-by-definition test in ``test_parity_phase6_lab``.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import time

import pytest

from app.core.config import SOURCE_PROJECTS_DIR
from tests.conftest import hdr
from tests.test_parity import MIT, run_original
from tests.test_phase3_api import market  # noqa: F401 - fixture: a five-stock universe

RADAR_HTML = SOURCE_PROJECTS_DIR / "options-strategy-radar" / "static" / "index.html"
NODE = shutil.which("node")

RULES = [("RELIANCE", "price_above", 1300.0), ("TCS", "price_below", 3000.0), ("INFY", "move_pct", 2.0),
         ("RELIANCE", "news_strong", None), ("TCS", "results", None)]
# (symbol, ltp, prev_close) per batch
BATCHES = [
    [("RELIANCE", 1290.0, 1283.5), ("TCS", 3050.0, 3040.0), ("INFY", 1522.5, 1500.0)],
    [("RELIANCE", 1301.5, 1283.5), ("INFY", 1534.5, 1500.0)],
    [("RELIANCE", 1310.0, 1283.5), ("INFY", 1542.0, 1500.0), ("TCS", 2990.0, 3023.0)],
    [("INFY", 1440.0, 1500.0), ("TCS", 2900.0, 3023.0), ("RELIANCE", 1250.0, 1283.5)],
]
NEWS = [{"id": "a", "title": "Reliance wins a large order", "impact": "strong positive", "new": True, "url": "https://x/a"},
        {"id": "b", "title": "Reliance quarterly update", "impact": "positive", "new": True},
        {"id": "c", "title": "Old Reliance story", "impact": "strong negative", "new": False},
        {"id": "d", "title": "Reliance faces a penalty", "impact": "strong negative", "new": True}]

MIT_CODE = """
import importlib.util, time, types
spec = importlib.util.spec_from_file_location('mit_alerts', inp['file'])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

class Store:
    def __init__(self): self.d = {}
    def get_setting(self, k): return self.d.get(k)
    def set_setting(self, k, v): self.d[k] = v

al = m.Alerts(Store())
for s, k, v in inp['rules']:
    al.add(s, k, v)
out = {'batches': [], 'news': [], 'results': []}
for b in inp['batches']:
    qs = {s: types.SimpleNamespace(symbol=s, ltp=ltp, change_pct=(ltp - pc) / pc * 100.0) for s, ltp, pc in b}
    out['batches'].append(sorted([e['title'], e['message']] for e in al.check_quotes(qs)))
now = time.time()
items = [{**it, 'published_ts': now + 5 if it['new'] else 0} for it in inp['news']]
for _ in range(3):
    out['news'].append([[e['title'], e['message'], e.get('url')] for e in al.check_news('RELIANCE', items)])
out['results'] = [[e['title'], e['message'], e.get('url')] for e in al.check_results('TCS', 'Official results filed on NSE (12-Dec-2026).', 'https://nse/f.xml')]
out['active'] = {r['symbol'] + ':' + r['kind']: r['active'] for r in al.rules()}
"""


def test_mit_alert_rules_match_market_intelligence_terminal(client, admin, make_user, market):
    from app.alerts import engine
    from app.market_data.models import Quote
    orig = run_original(MIT, MIT_CODE, {"file": str(MIT / "app" / "alerts.py"), "rules": RULES,
                                        "batches": BATCHES, "news": NEWS})
    u = make_user("pam", "viewer")
    for s, k, v in RULES:
        assert client.post("/api/v1/alerts/rules", headers=hdr(u), json={"symbol": s, "kind": k, "value": v}).status_code == 201
    ours = {"batches": [], "news": [], "results": []}
    for b in BATCHES:
        fired = engine.check_quotes({s: Quote(s, ltp, pc, 0, time.time(), mode="demo") for s, ltp, pc in b})
        ours["batches"].append(sorted([e["title"], e["message"]] for e in fired))
    now = time.time()
    items = [{**it, "published_ts": now + 5 if it["new"] else 0} for it in NEWS]
    for _ in range(3):
        ours["news"].append([[e["title"], e["message"], e["url"]] for e in engine.check_news("RELIANCE", items)])
    ours["results"] = [[e["title"], e["message"], e["url"]]
                       for e in engine.check_results("TCS", "Official results filed on NSE (12-Dec-2026).", "https://nse/f.xml")]
    rules = client.get("/api/v1/alerts", headers=hdr(u)).json()["rules"]
    ours["active"] = {f"{r['symbol']}:{r['kind']}": r["active"] for r in rules}
    assert ours == orig
    # the scenario exercises every rule: both price levels, the daily move once, two news stories, results
    assert sum(len(b) for b in orig["batches"]) == 3 and [len(n) for n in orig["news"]] == [1, 1, 0]


def _maybe_alert_source() -> str:
    if not RADAR_HTML.exists():
        pytest.skip("options-strategy-radar not found")
    html = RADAR_HTML.read_text(encoding="utf-8")
    m = re.search(r"function maybeAlert\(d\)\{.*?\n\}\n", html, re.S)
    assert m, "maybeAlert not found in the radar's page"
    return m.group(0)


SEQ = [
    {"symbol": "NIFTY", "view": "bullish", "event": False, "confidence": 70, "atm_iv": 12.1, "dte": 18,
     "strategies": [{"name": "Bull Call Spread", "fit": "recommended"}, {"name": "Iron Condor", "fit": "viable"}]},
    {"symbol": "NIFTY", "view": "bullish", "event": False, "confidence": 72, "atm_iv": 12.0, "dte": 18, "strategies": []},
    {"symbol": "NIFTY", "view": "neutral", "event": False, "confidence": 55, "atm_iv": 12.4, "dte": 17,
     "strategies": [{"name": "Iron Condor", "fit": "recommended"}]},
    {"symbol": "NIFTY", "view": "neutral", "event": True, "confidence": 50, "atm_iv": 15.2, "dte": 2, "strategies": []},
    {"symbol": "NIFTY", "view": "bearish", "event": True, "confidence": 61, "atm_iv": 15.9, "dte": 2,
     "strategies": [{"name": "Bear Put Spread", "fit": "viable"}]},
    {"symbol": "NIFTY", "view": "bearish", "event": False, "confidence": 60, "atm_iv": 13.0, "dte": 30, "strategies": []},
    {"symbol": "NIFTY", "view": "bearish", "event": True, "confidence": 60, "atm_iv": 14.0, "dte": 1, "strategies": []},
    {"symbol": "BANKNIFTY", "view": "bullish", "event": True, "confidence": 66, "atm_iv": 14.0, "dte": 1, "strategies": []},
]


def test_view_change_alert_matches_options_strategy_radar():
    from app.alerts.engine import view_texts
    if not NODE:
        pytest.skip("node not available")
    prog = ("const out = []; let lastView = {}; const $ = () => ({ checked: true });\n"
            "function Notification(t, o) { out.push([t, o.body]); } Notification.permission = 'granted';\n"
            "const window = { Notification }; const alert = (x) => out.push(['alert', x]);\n"
            + _maybe_alert_source() +
            "\nconst seq = JSON.parse(require('fs').readFileSync(0, 'utf8'));\n"
            "const res = seq.map((d) => { const n = out.length; maybeAlert(d); return out.slice(n); });\n"
            "process.stdout.write(JSON.stringify(res));")
    r = subprocess.run([NODE, "-e", prog], input=json.dumps(SEQ), capture_output=True, text=True, timeout=60, encoding="utf-8")
    assert r.returncode == 0, r.stderr[-2000:]
    orig = json.loads(r.stdout)
    last: dict[str, dict] = {}
    ours = []
    for d in SEQ:
        t = view_texts(last.get(d["symbol"]), d)
        last[d["symbol"]] = {"view": d["view"], "event": d["event"]}
        ours.append([list(t)] if t else [])
    assert ours == orig
    assert sum(1 for x in orig if x) == 4     # two view changes and two new event risks in the sequence
