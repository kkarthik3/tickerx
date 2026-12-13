"""Phase 4 parity: the ported research code gives the same answers as the originals.

- MIT fundamentals (score /100, red flags, strategy fits, Business Analysis /10, score history),
  XBRL parser and Screener export importer, 10-question summary.
- dalal rule score, decision checks, technicals, Time Machine (lump sum, SIP XIRR, odds, drawdowns,
  outcome fan, day-trade replay) and the mutual-fund analysis.
- market-lab research note (7 scores, total, grade, SWOT, economy, summary).
- Modules copied verbatim are checked line by line against the originals (only the import line that
  points at the platform may differ).
"""
from __future__ import annotations

import ast
import io
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from app.core.config import SOURCE_PROJECTS_DIR
from tests.test_parity import DALAL, MIT, run_original
from tests.test_parity_phase3 import LAB, LAB_STUB, _norm

FIXTURES = Path(__file__).parent / "fixtures"
PLATFORM = Path(__file__).resolve().parent.parent / "app"


def _payload() -> dict:
    return json.loads((FIXTURES / "demo_fundamentals.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------------- verbatim copies
VERBATIM = [
    (MIT / "app" / "fundamentals" / f, PLATFORM / "fundamentals" / f)
    for f in ("metrics.py", "nse_feed.py", "official.py", "redflags.py", "scoring.py", "screener_export.py",
              "service.py", "simple.py", "strategies.py", "xbrl.py", "yahoo_fund.py")
] + [
    (DALAL / "core" / f, PLATFORM / "research" / f) for f in ("screener.py", "mf.py", "prices.py", "analytics.py")
] + [(LAB / "lab" / "industries.py", PLATFORM / "research" / "industries.py")]
ALLOWED = {"from . import net": "from . import _net as net",
           "from ..providers.base import Candles": "from app.market_data.models import Candles",
           "from ..providers.yahoo import ysym": "from app.market_data.providers.yahoo import ysym"}


@pytest.mark.parametrize("orig,mine", VERBATIM, ids=[p[1].name for p in VERBATIM])
def test_ported_modules_are_verbatim(orig: Path, mine: Path):
    if not orig.exists():
        pytest.skip(f"original not found: {orig}")
    a = orig.read_text(encoding="utf-8").splitlines()
    b = mine.read_text(encoding="utf-8").splitlines()
    a = [ALLOWED.get(x, x) for x in a]
    assert a == b


# ---------------------------------------------------------------------- MIT fundamentals
def test_fundamentals_report_matches_mit():
    from app.fundamentals import service
    p = _payload()
    w = {"business_quality": 30, "financial_strength": 10, "growth_consistency": 15, "cash_flow_quality": 15,
         "valuation": 20, "risk_governance": 10}
    orig = run_original(MIT, """
from app.fundamentals import service
out = {'default': service.build(inp['p'], '2026-12-01T00:00:00+00:00', None, None, None),
       'weighted': service.build(inp['p'], '2026-12-01T00:00:00+00:00', None, None, inp['w'])}
""", {"p": p, "w": w})
    mine = _norm({"default": service.build(p, "2026-12-01T00:00:00+00:00", None, None, None),
                  "weighted": service.build(p, "2026-12-01T00:00:00+00:00", None, None, w)})
    assert mine["default"]["score"]["score"] is not None and mine["default"]["simple"]["cards"]
    assert mine["default"]["red_flags"] is not None and mine["default"]["strategies"]
    assert mine == _norm(orig)


XBRL = """<?xml version="1.0" encoding="UTF-8"?>
<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:in-bse-fin="http://www.bseindia.com/xbrl/fin/2020-03-31/in-bse-fin"
  xmlns:iso4217="http://www.xbrl.org/2003/iso4217">
  <xbrli:context id="D"><xbrli:entity><xbrli:identifier scheme="x">X</xbrli:identifier></xbrli:entity>
    <xbrli:period><xbrli:startDate>2026-04-01</xbrli:startDate><xbrli:endDate>2026-09-30</xbrli:endDate></xbrli:period></xbrli:context>
  <xbrli:context id="I"><xbrli:entity><xbrli:identifier scheme="x">X</xbrli:identifier></xbrli:entity>
    <xbrli:period><xbrli:instant>2026-09-30</xbrli:instant></xbrli:period></xbrli:context>
  <xbrli:unit id="INR"><xbrli:measure>iso4217:INR</xbrli:measure></xbrli:unit>
  <in-bse-fin:Symbol contextRef="D">TESTCO</in-bse-fin:Symbol>
  <in-bse-fin:NameOfTheCompany contextRef="D">Test Company Limited</in-bse-fin:NameOfTheCompany>
  <in-bse-fin:NatureOfReportStandaloneConsolidated contextRef="D">Consolidated</in-bse-fin:NatureOfReportStandaloneConsolidated>
  <in-bse-fin:RevenueFromOperations contextRef="D" unitRef="INR" decimals="-5">125000000000</in-bse-fin:RevenueFromOperations>
  <in-bse-fin:ProfitLossForPeriod contextRef="D" unitRef="INR" decimals="-5">21000000000</in-bse-fin:ProfitLossForPeriod>
  <in-bse-fin:FinanceCosts contextRef="D" unitRef="INR" decimals="-5">900000000</in-bse-fin:FinanceCosts>
  <in-bse-fin:Equity contextRef="I" unitRef="INR" decimals="-5">300000000000</in-bse-fin:Equity>
</xbrli:xbrl>"""


def _screener_xlsx() -> bytes:
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Data Sheet"
    rows = [["COMPANY NAME", "TEST COMPANY LTD"], ["META"], ["Number of shares", 100], ["Face Value", 1],
            ["Current Price", 1500], ["Market Capitalization", 150000], [],
            ["PROFIT & LOSS"], ["Report Date", "2022-03-31", "2023-03-31", "2024-03-31", "2025-03-31", "2026-03-31"],
            ["Sales", 40000, 46000, 52000, 58000, 65000], ["Net profit", 6000, 7000, 8100, 9000, 10500],
            ["Interest", 200, 210, 220, 230, 240], ["Depreciation", 900, 1000, 1100, 1200, 1300],
            ["Profit before tax", 8000, 9300, 10800, 12000, 14000], ["Tax", 2000, 2300, 2700, 3000, 3500],
            ["Dividend Amount", 1500, 1800, 2000, 2200, 2500], [],
            ["BALANCE SHEET"], ["Report Date", "2022-03-31", "2023-03-31", "2024-03-31", "2025-03-31", "2026-03-31"],
            ["Equity Share Capital", 100, 100, 100, 100, 100], ["Reserves", 30000, 35000, 41000, 47000, 54000],
            ["Borrowings", 3000, 2800, 2500, 2200, 2000], ["Receivables", 7000, 7600, 8200, 9000, 9800],
            ["Inventory", 0, 0, 0, 0, 0], ["Cash & Bank", 5000, 6000, 7000, 8000, 9500], [],
            ["CASH FLOW:"], ["Report Date", "2022-03-31", "2023-03-31", "2024-03-31", "2025-03-31", "2026-03-31"],
            ["Cash from Operating Activity", 7000, 7900, 9000, 9800, 11200],
            ["Cash from Investing Activity", -2000, -2100, -2300, -2500, -2600]]
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_xbrl_and_screener_importers_match_mit():
    from app.fundamentals import official, screener_export, xbrl
    data = _screener_xlsx()
    orig = run_original(MIT, """
import base64
from app.fundamentals import xbrl, screener_export, official
parsed = xbrl.parse(inp['x'].encode())
store, summary = official.add_filing(None, parsed, 'f.xml')
for f in store['filings']:
    f.pop('imported_at')
sheet = screener_export.read_data_sheet(base64.b64decode(inp['xlsx']))
pay = screener_export.build_payload(sheet, 'TESTCO', 'Test Company', 'IT', 'industrial', '2026-12-01')
out = {'parsed': parsed, 'store': store, 'summary': summary, 'sheet_company': sheet.get('company'), 'payload': pay}
""", {"x": XBRL, "xlsx": __import__("base64").b64encode(data).decode()})
    parsed = xbrl.parse(XBRL.encode())
    store, summary = official.add_filing(None, parsed, "f.xml")
    for f in store["filings"]:
        f.pop("imported_at")
    sheet = screener_export.read_data_sheet(data)
    pay = screener_export.build_payload(sheet, "TESTCO", "Test Company", "IT", "industrial", "2026-12-01")
    mine = _norm({"parsed": parsed, "store": store, "summary": summary, "sheet_company": sheet.get("company"), "payload": pay})
    assert mine["parsed"]["periods"] and mine["payload"]["annual"]
    assert mine == _norm(orig)


def test_summary_matches_mit():
    from app.fundamentals import service
    from app.research import summary
    p = _payload()
    rep = service.build(p, "2026-12-01T00:00:00+00:00", None, None, None)
    mtf = {"combined": {"status": "bullish (conflicted)", "conflicted": True}, "timeframes": []}
    news = [{"title": "Q2 profit rises 12%", "tone": "positive", "impact": "positive", "category": "results",
             "source": "NSE", "url": "https://x/1", "published_at": "2026-12-01T10:00:00Z"}]
    orig = run_original(MIT, """
from app import summary
out = {l: summary.build('DEMOCO', 'Demo Co', 'equity', inp['f'], inp['m'], inp['n'], l, 'delayed') for l in ('en', 'hinglish')}
""", {"f": json.loads(json.dumps(rep, default=str)), "m": mtf, "n": news})
    rep = json.loads(json.dumps(rep, default=str))
    mine = {lang: summary.build("DEMOCO", "Demo Co", "equity", rep, mtf, news, lang, "delayed") for lang in ("en", "hinglish")}
    assert len(mine["en"]["lines"]) >= 8
    assert _norm(mine) == _norm(orig)


# ---------------------------------------------------------------------- dalal
def _daily_bars(n=1600, seed=5, start="2020-01-01", drift=0.0004):
    rng = np.random.default_rng(seed)
    days = pd.bdate_range(start, periods=n)
    c = 100 * np.exp(np.cumsum(rng.normal(drift, 0.015, n)))
    o = c * (1 + rng.normal(0, 0.003, n))
    h = np.maximum(o, c) * (1 + abs(rng.normal(0, 0.006, n)))
    lo = np.minimum(o, c) * (1 - abs(rng.normal(0, 0.006, n)))
    return [{"d": d.strftime("%Y-%m-%d"), "t": d.strftime("%Y-%m-%dT09:15:00+05:30"), "o": round(float(a), 2),
             "h": round(float(b), 2), "l": round(float(x), 2), "c": round(float(y), 2), "a": round(float(y) * 0.97, 2),
             "v": int(1e5 + i)} for i, (d, a, b, x, y) in enumerate(zip(days, o, h, lo, c))]


def _fund() -> dict:
    return {"name": "Test Co", "pe": 24.0, "median_pe": 28.0, "roce": 22.0, "roe": 19.0, "debt_to_equity": 0.3,
            "dividend_yield": 1.2, "market_cap_cr": 52000, "pb": 4.1, "promoter_holding": 55.0,
            "growth": {"sales": {"3y": 14, "5y": 12}, "profit": {"3y": 18, "5y": 15}},
            "derived": {"peg": 1.3, "fcf_positive_years": 4, "opm_trend": "up"},
            "quarters": [{"q": f"Q{i}", "sales": 1000 + 40 * i, "profit": 120 + 6 * i} for i in range(8)],
            "shareholding": [{"quarter": f"Q{i}", "promoters": 55, "fii": 20 + i * 0.1, "dii": 12, "public": 13}
                             for i in range(6)],
            "pros": ["good ROCE"], "cons": [], "source": {"name": "Screener.in", "url": "https://s/x"}}


def test_dalal_scores_and_simulations_match():
    from app.research import analytics as A
    bars = _daily_bars()
    bench = _daily_bars(seed=9)
    q = {"price": bars[-1]["c"], "high_52w": max(b["h"] for b in bars[-250:]), "low_52w": min(b["l"] for b in bars[-250:])}
    code = """
from core import analytics as A
bars, bench, f, q = inp['bars'], inp['bench'], inp['f'], inp['q']
t = A.technicals(bars)
d = [b['d'] for b in bars]; v = [b['c'] for b in bars]; bm = {b['d']: b['c'] for b in bench}
ses = {}
for b in inp['intra']:
    ses.setdefault(b['d'], []).append(b)
plan = A.plan_trade(100.0, 99.0, 2.0)
out = {'tech': t, 'score': A.long_term_score(f, q, t), 'decision': A.decision_summary(f, q, t), 'beta': A.beta(bars, bench),
       'periods': A.period_returns(d, v, {'N': bm}), 'calendar': A.calendar_returns(d, v, {'N': bm}),
       'dd': A.drawdown_stats(d, v), 'odds': A.hold_odds(d, v, 252, bm), 'fan': A.fan(v, 126, 500),
       'hold': A.hold_simulation(bars, 60, 2000), 'replay': A.intraday_replay(ses, plan, '09:45', '15:10', 2000)}
"""
    rng = np.random.default_rng(3)
    intra = []
    for day in pd.bdate_range("2026-11-02", periods=12):
        px = 100.0
        for i in range(75):
            ts = pd.Timestamp(day.strftime("%Y-%m-%d") + " 09:15", tz="Asia/Kolkata") + pd.Timedelta(minutes=5 * i)
            nxt = px * (1 + rng.normal(0, 0.002))
            intra.append({"d": day.strftime("%Y-%m-%d"), "t": ts.isoformat(), "o": round(px, 2), "h": round(max(px, nxt) * 1.001, 2),
                          "l": round(min(px, nxt) * 0.999, 2), "c": round(nxt, 2), "v": 1000})
            px = nxt
    orig = run_original(DALAL, code, {"bars": bars, "bench": bench, "f": _fund(), "q": q, "intra": intra})
    ns: dict = {"inp": {"bars": bars, "bench": bench, "f": _fund(), "q": q, "intra": intra}}
    exec(code.replace("from core import analytics as A", ""), {"A": A, **ns}, ns)
    mine = _norm(ns["out"])
    assert mine["score"]["score"] is not None and mine["replay"]["history"]["sessions"] >= 10
    assert mine == _norm(orig)


def _dalal_function(name: str) -> str:
    src = (DALAL / "server.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.Assign)) and (
                getattr(node, "name", None) == name or any(getattr(t, "id", None) == name for t in getattr(node, "targets", []))):
            return ast.get_source_segment(src, node)
    raise LookupError(name)


def test_time_machine_matches_dalal(monkeypatch):
    """dalal's own ``time_machine`` (extracted from server.py, run with the same price data) vs the platform's."""
    if not (DALAL / "server.py").exists():
        pytest.skip("dalal-street-dashboard not found")
    from app.research import stock
    stock_bars, nifty, sensex = _daily_bars(1800, 5, "2019-01-01"), _daily_bars(1900, 7, "2018-09-01"), _daily_bars(1900, 8, "2018-09-01")
    hist = {"STK": stock_bars, "NIFTY 50": nifty, "SENSEX": sensex}
    body = {"symbol": "STK", "amount": 50000, "sip": 2000, "period": "6m", "start": "2021-06-01"}
    defs = "\n\n".join(_dalal_function(n) for n in ("HOLD_PERIODS", "_ffill", "_thin", "_xirr", "time_machine"))
    orig = run_original(DALAL, """
import re
from datetime import datetime, timedelta
from core import analytics as A, net
class UserError(Exception): pass
class _F:
    def __init__(self, v): self.v = v
    def result(self): return self.v
class POOL:
    submit = staticmethod(lambda fn, *a, **k: _F(fn(*a, **k)))
def safe(fn, *a, **k):
    try:
        return fn(*a, **k), None
    except Exception as e:
        return None, str(e)
def progress(*a): pass
def sym(v): return v
def num(v, name, lo=None, hi=None): return float(v)
def price_args(rv): return rv['symbol'], None
src = lambda n: {'name': n, 'url': 'https://x', 'fetched_at': 'T'}
class prices:
    long_history = staticmethod(lambda s, y, ex=None: {'bars': inp['hist'][s], 'source': src('Yahoo ' + s), 'dividends': [{'d': '2026-06-01', 'amount': 4.0}]})
net.now_ist = lambda: datetime(2026, 12, 12, 10, 0)
def resolve(s): return {'symbol': s, 'notes': [], 'screener_id': None, 'name': 'Stock'}
""" + defs + """
out = time_machine(inp['body'])
""", {"hist": hist, "body": body})

    from datetime import datetime

    def src(n):
        return {"name": n, "url": "https://x", "fetched_at": "T"}
    monkeypatch.setattr(stock, "resolve", lambda s: {"symbol": s, "notes": [], "screener_id": None, "name": "Stock"})
    monkeypatch.setattr(stock.prices, "long_history", lambda s, y, ex=None: {
        "bars": hist[s], "source": src("Yahoo " + s), "dividends": [{"d": "2026-06-01", "amount": 4.0}]})
    monkeypatch.setattr(stock.net, "now_ist", lambda: datetime(2026, 12, 12, 10, 0))
    mine = stock.time_machine(dict(body))
    assert mine["sip"]["xirr"] is not None and mine["odds"] and mine["fan"]
    assert _norm(mine) == _norm(orig)


def test_mutual_fund_analysis_matches_dalal(monkeypatch):
    from app.research import mf
    rng = np.random.default_rng(4)
    days = pd.bdate_range("2014-01-01", "2026-12-11")
    nav = 10 * np.exp(np.cumsum(rng.normal(0.0004, 0.009, len(days))))
    d = {"meta": {"scheme_code": 123456, "scheme_name": "Test Flexi Cap Fund - Direct Plan - Growth",
                  "fund_house": "Test AMC", "scheme_category": "Equity Scheme - Flexi Cap Fund"},
         "data": [{"date": x.strftime("%d-%m-%Y"), "nav": f"{v:.4f}"} for x, v in zip(days[::-1], nav[::-1])]}
    orig = run_original(DALAL, """
from core import mf
a = mf.analyse(inp)
a['source'].pop('fetched_at', None)
out = a
""", d)
    a = mf.analyse(d)
    a["source"].pop("fetched_at", None)
    assert a["returns"]["5y"] is not None and a["signal"]
    assert _norm(a) == _norm(orig)


# ---------------------------------------------------------------------- market-lab research note
def _lab_daily(n, seed, drift):
    rng = np.random.default_rng(seed)
    days = pd.bdate_range("2025-03-03", periods=n)
    t = [int(pd.Timestamp(x.strftime("%Y-%m-%d") + " 09:15", tz="Asia/Kolkata").timestamp()) for x in days]
    c = 1000 * np.exp(np.cumsum(rng.normal(drift, 0.012, n)))
    o = c * (1 + rng.normal(0, 0.002, n))
    h = np.maximum(o, c) * 1.004
    lo = np.minimum(o, c) * 0.996
    return {"t": t, "o": o.round(2).tolist(), "h": h.round(2).tolist(), "l": lo.round(2).tolist(), "c": c.round(2).tolist(),
            "v": [1e5] * n}


def test_research_note_matches_market_lab(monkeypatch):
    if not LAB.exists():
        pytest.skip("market-lab not found")
    from app.market_data.models import Candles
    from app.research import note
    series = {"TCS": _lab_daily(420, 1, 0.0008), "NIFTY": _lab_daily(420, 2, 0.0004),
              "INFY": _lab_daily(300, 3, 0.0002), "WIPRO": _lab_daily(300, 4, -0.0003)}
    q = {"macro": "Information Technology", "sector": "Information Technology", "industry": "IT - Software",
         "basic": "Computers - Software & Consulting", "index": "NIFTY 50", "pe": 22.0, "sector_pe": 28.5,
         "mcap": 9.5e12, "delivery": 55.0, "high52": 3300, "low52": 2400, "name": "Tata Consultancy Services Limited",
         "ltp": 2650, "pct": -0.8}
    cls = {"TCS": q, "INFY": dict(q, name="Infosys", mcap=6e12, pe=24.0), "WIPRO": dict(q, name="Wipro", mcap=2.5e12, pe=19.0),
           "HDFCBANK": dict(q, sector="Financial Services", macro="Financial Services", basic="Private Sector Bank")}
    fin = [{"q": f"Q{i}", "kind": "Consolidated", "income": 60000 + 1500 * i, "pbt": 15000 + 300 * i, "profit": 11000 + 250 * i,
            "eps": 30 + i, "date": str((pd.Timestamp("2024-12-31") + pd.DateOffset(months=3 * i)).date()),
            "label": "x"} for i in range(8)]
    bal = {"de": 0.1, "icr": 40.0, "as_of": "31-Mar-2025", "interest": 500, "dep": 4000}
    mac = {"oil": {"now": 72.0, "chg3m": -6.0}, "inr": {"now": 88.5, "chg3m": 2.1}, "metals": {"now": 4.5, "chg3m": 1.0},
           "us": {"now": 6900, "chg3m": 4.0}}
    payload = {"series": series, "q": q, "cls": cls, "fin": fin, "bal": bal, "mac": mac}
    stub = LAB_STUB.replace("m = types.ModuleType('sx.market')", """sm_m = types.ModuleType('sm.market')
sm_m.DATA = Path(tempfile.mkdtemp())
sm_m.IST = ZoneInfo('Asia/Kolkata')
sm_m.get = sm_m.get_json = lambda *a, **k: (_ for _ in ()).throw(RuntimeError('network disabled in parity test'))
import sm
sys.modules['sm.market'] = sm_m
sm.market = sm_m
m = types.ModuleType('sx.market')""")
    orig = run_original(LAB, stub + """
import json as _j
from lab import research as R
frames = {k: frame(v).tz_convert('Asia/Kolkata') for k, v in inp['series'].items()}
(R.M.DATA / 'classification.json').write_text(_j.dumps(inp['cls']))
R.U.quote = lambda s: dict(inp['q'])
R.quarters = lambda s: inp['fin']
R.balance = lambda s: inp['bal']
R.wiki = lambda n: None
R.macro = lambda: inp['mac']
R.B.load = lambda s, tf: frames.get(s)
r = R.build('TCS')
r.pop('built')
out = r
""", payload)

    def candles(d):
        return Candles("X", "1d", np.array(d["t"]), np.array(d["o"]), np.array(d["h"]), np.array(d["l"]), np.array(d["c"]),
                       np.array(d["v"]), "t", "delayed")
    frames = {k: note._frame(candles(v)) for k, v in series.items()}
    monkeypatch.setattr(note, "_quote", lambda s: dict(q))
    monkeypatch.setattr(note, "_cls", lambda: dict(cls))
    monkeypatch.setattr(note, "quarters", lambda s: fin)
    monkeypatch.setattr(note, "balance", lambda s: bal)
    monkeypatch.setattr(note, "wiki", lambda n: None)
    monkeypatch.setattr(note, "macro", lambda: mac)
    monkeypatch.setattr(note, "_stored", lambda s: frames.get(s))
    mine = note.build("TCS", {"TCS": frames["TCS"], "NIFTY": frames["NIFTY"]})
    mine.pop("built")
    assert mine["tech"] and mine["total"] is not None and mine["sector_strength"]["n"] == 3
    assert _norm(mine) == _norm(orig)
