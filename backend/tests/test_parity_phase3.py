"""Phase 3 parity: analytics, news and markets code gives the same answers as the original projects.

Same harness as ``test_parity.py`` (original code runs read-only in a separate ``python -B -I``).
market-lab's ``sx/market.py`` creates a ``data`` folder inside the project when imported, so the
tests replace that module with a stub pointing at a temporary folder; the original stays untouched.
"""
import json

import numpy as np
import pandas as pd
import pytest

from tests.test_parity import DALAL, MIT, run_original
from app.core.config import SOURCE_PROJECTS_DIR

LAB = SOURCE_PROJECTS_DIR / "market-lab"


def _norm(x):
    return json.loads(json.dumps(x, default=lambda o: o.item() if hasattr(o, "item") else str(o)))


def series(n, seed, step, start=1_700_000_000, vol=True):
    rng = np.random.default_rng(seed)
    c = 1000 + rng.normal(0, 8, n).cumsum()
    o = np.r_[c[0], c[:-1]] + rng.normal(0, 2, n)
    h = np.maximum(o, c) + rng.uniform(0, 6, n)
    lo = np.minimum(o, c) - rng.uniform(0, 6, n)
    v = rng.integers(1_000, 50_000, n) if vol else np.zeros(n, dtype=int)
    v[-1] = v[-1] * 3  # unusual volume on the last bar
    t = start + step * np.arange(n)
    return {"t": t.tolist(), "o": o.round(2).tolist(), "h": h.round(2).tolist(), "l": lo.round(2).tolist(),
            "c": c.round(2).tolist(), "v": v.tolist()}


MIT_CANDLES = """
import numpy as np
from app.providers.base import Candles
def C(sym, tf, d):
    return Candles(sym, tf, np.array(d['t']), np.array(d['o']), np.array(d['h']), np.array(d['l']), np.array(d['c']), np.array(d['v']), 'test', 'live')
def J(x):
    import json
    return json.loads(json.dumps(x, default=lambda o: o.item() if hasattr(o, 'item') else str(o)))
"""


def ours(sym, tf, d):
    from app.market_data.models import Candles
    return Candles(sym, tf, np.array(d["t"]), np.array(d["o"]), np.array(d["h"]), np.array(d["l"]), np.array(d["c"]),
                   np.array(d["v"]), "test", "live")


def test_smc_mtf_scanner_indicators_match_market_intelligence_terminal():
    from app.analytics import indicators, mtf, scanner, smc
    data = {"1d": series(420, 1, 86400), "15m": series(400, 2, 900), "1h": series(400, 3, 3600),
            "1w": series(300, 4, 7 * 86400), "bench": series(420, 5, 86400)}
    orig = run_original(MIT, MIT_CANDLES + """
from app.analytics.smc import analyze
from app.analytics.mtf import timeframe_view, combine
from app.analytics.scanner import scan_symbol
from app.analytics import indicators as I
d = C('X', '1d', inp['1d'])
views = [timeframe_view(C('X', tf, inp[tf])) for tf in ('15m', '1h', '1d', '1w')]
m = {'timeframes': views, 'combined': combine(views)}
c = np.array(inp['1d']['c']); h = np.array(inp['1d']['h']); l = np.array(inp['1d']['l'])
out = J({'smc': analyze(d), 'mtf': m, 'scan': scan_symbol(d, C('NIFTY 50', '1d', inp['bench']), m, None),
         'ind': {'sma': I.sma(c, 20)[-50:].tolist(), 'ema': I.ema(c, 20)[-50:].tolist(), 'rsi': I.rsi(c, 14)[-50:].tolist(),
                 'atr': I.atr(h, l, c, 14)[-50:].tolist(), 'roc': I.roc(c, 10)[-50:].tolist()}})
""", data)
    d = ours("X", "1d", data["1d"])
    views = [mtf.timeframe_view(ours("X", tf, data[tf])) for tf in ("15m", "1h", "1d", "1w")]
    m = {"timeframes": views, "combined": mtf.combine(views)}
    c, h, lo = np.array(data["1d"]["c"]), np.array(data["1d"]["h"]), np.array(data["1d"]["l"])
    mine = _norm({"smc": smc.analyze(d), "mtf": m,
                  "scan": scanner.scan_symbol(d, ours("NIFTY 50", "1d", data["bench"]), m, None),
                  "ind": {"sma": indicators.sma(c, 20)[-50:].tolist(), "ema": indicators.ema(c, 20)[-50:].tolist(),
                          "rsi": indicators.rsi(c, 14)[-50:].tolist(), "atr": indicators.atr(h, lo, c, 14)[-50:].tolist(),
                          "roc": indicators.roc(c, 10)[-50:].tolist()}})
    assert mine["smc"]["structure_events"], "fixture should produce structure events"
    assert mine["smc"]["order_blocks"], "fixture should produce order blocks"
    for k in ("smc", "mtf", "scan", "ind"):
        assert mine[k] == orig[k], k


def test_breadth_and_contribution_match_market_intelligence_terminal():
    from app.analytics.breadth import breadth, contribution
    from app.market_data.models import Quote
    rng = np.random.default_rng(9)
    qs = {f"S{i}": {"ltp": float(100 + i), "prev": float(100 + i + rng.normal(0, 2)), "vol": int(rng.integers(1, 10**6))} for i in range(30)}
    daily = {f"S{i}": series(260, 10 + i, 86400) for i in range(30)}
    payload = {"q": qs, "d": daily, "idx": {"ltp": 25000.0, "prev": 24800.0}}
    orig = run_original(MIT, MIT_CANDLES + """
from app.providers.base import Quote
from app.analytics.breadth import breadth, contribution
qs = {s: Quote(s, x['ltp'], x['prev'], x['vol'], None) for s, x in inp['q'].items()}
d = {s: C(s, '1d', x) for s, x in inp['d'].items()}
iq = Quote('NIFTY 50', inp['idx']['ltp'], inp['idx']['prev'], 0, None)
w = {s: (i + 1) / 465 for i, s in enumerate(qs)}
out = J({'b': breadth(qs, d), 'c_eq': contribution(iq, qs, None), 'c_w': contribution(iq, qs, w)})
""", payload)
    q = {s: Quote(s, x["ltp"], x["prev"], x["vol"], None) for s, x in qs.items()}
    d = {s: ours(s, "1d", x) for s, x in daily.items()}
    iq = Quote("NIFTY 50", 25000.0, 24800.0, 0, None)
    w = {s: (i + 1) / 465 for i, s in enumerate(q)}
    assert _norm({"b": breadth(q, d), "c_eq": contribution(iq, q, None), "c_w": contribution(iq, q, w)}) == orig


HEADLINES = [
    ("Reliance Industries Q2 net profit jumps 25%, beats street estimates", "news"),
    ("Infosys bags $1.5 billion order from European bank", "news"),
    ("SEBI penalty on promoter; CFO resigns amid probe", "news"),
    ("Sensex, Nifty fall; Tata Steel down 3% among top losers", "news"),
    ("Outcome of board meeting - Regulation 30 intimation", "exchange_filing"),
    ("HDFC Bank shares surge 6% after record quarter", "news"),
    ("Brokerage downgrades Wipro, cuts target price", "news"),
    ("Company announces interim dividend and bonus issue", "news"),
    ("Open interest data: Nifty futures see long build-up", "news"),
    ("Trading window closure intimation", "exchange_filing"),
]


def test_news_impact_and_classification_match_market_intelligence_terminal():
    from app.news import engine, impact
    payload = {"h": HEADLINES, "now": 1_765_500_000}
    stub = "import sys, types\nsys.modules['feedparser'] = types.ModuleType('feedparser')\n"
    orig = run_original(MIT, stub + """
from app.news.impact import rate, mood
from app.news import engine as E
rated = [dict(rate(t, '', k, 'Reliance Industries Limited'), published_ts=inp['now'] - i * 7200) for i, (t, k) in enumerate(inp['h'])]
items = [E.NewsItem(str(i), t, 'https://x/' + str(i), 's', k, None, inp['now'] - i * 3600, []) for i, (t, k) in enumerate(inp['h'])]
cls = [E.classify(it, {'RELIANCE': 'Reliance Industries Limited', 'INFY': 'Infosys Limited'}, {}) for it in items]
out = {'rated': rated, 'mood': mood(rated, inp['now']), 'cls': E.to_json(E.dedupe(cls))}
""", payload)
    rated = [dict(impact.rate(t, "", k, "Reliance Industries Limited"), published_ts=payload["now"] - i * 7200)
             for i, (t, k) in enumerate(HEADLINES)]
    items = [engine.NewsItem(str(i), t, "https://x/" + str(i), "s", k, None, payload["now"] - i * 3600, [])
             for i, (t, k) in enumerate(HEADLINES)]
    cls = [engine.classify(it, {"RELIANCE": "Reliance Industries Limited", "INFY": "Infosys Limited"}, {}) for it in items]
    mine = _norm({"rated": rated, "mood": impact.mood(rated, payload["now"]), "cls": engine.to_json(engine.dedupe(cls))})
    assert mine == orig


RSS = """<?xml version="1.0"?><rss><channel>
<item><title><![CDATA[Infosys Q3 results: profit rises 8% - Mint]]></title><link>https://example.com/a</link>
<pubDate>Thu, 10 Dec 2026 10:00:00 GMT</pubDate><description><![CDATA[<p>Infosys &amp; peers</p>]]></description>
<source url="https://mint">Mint</source></item>
<item><title>SEBI notice to promoter over pledge</title><link>https://example.com/b</link>
<pubDate>Fri, 11 Dec 2026 06:30:00 GMT</pubDate><description>Regulator</description></item>
<item><title>No link item</title><link>ftp://x</link></item>
</channel></rss>"""

DALAL_PAYLOADS = {
    "fii": [{"category": "FII/FPI *", "date": "11-Dec-2026", "buyValue": "13,120.61", "sellValue": "13565.06", "netValue": "-444.45"},
            {"category": "DII", "date": "11-Dec-2026", "buyValue": "15314.1", "sellValue": "14041.78", "netValue": "1272.32"}],
    "today": {"as_on_date": "11-Dec-2026", "BULK_DEALS_DATA": [{"date": "11-Dec-2026", "symbol": "ABC", "name": "Abc Ltd",
              "clientName": "Fund X", "buySell": "buy", "qty": "100000", "watp": "12.5"}],
              "BLOCK_DEALS_DATA": [{"date": "11-Dec-2026", "symbol": "XYZ", "name": "Xyz", "clientName": "Y", "buySell": "SELL", "qty": "5", "watp": "-"}]},
    "hist": {"data": [{"BD_DT_DATE": "10-Dec-2026", "BD_SYMBOL": "ABC", "BD_SCRIP_NAME": "Abc", "BD_CLIENT_NAME": "Z",
                       "BD_BUY_SELL": "sell", "BD_QTY_TRD": "2,000", "BD_TP_WATP": "11.1"}]},
    "ann": [{"an_dt": "11-Dec-2026 12:09:25", "symbol": "RELIANCE", "desc": "Press Release", "attchmntText": "t",
             "attchmntFile": "https://f"}, {"sort_date": "bad", "symbol": "X", "desc": "d"}],
    "ipo_cur": [{"symbol": "NEWCO", "companyName": "New Co", "securityType": "EQ", "issueStartDate": "10-Dec-2026",
                 "issueEndDate": "12-Dec-2026", "issuePrice": "Rs.100 to Rs.105", "noOfTime": "3.5", "issueSize": "1000"}],
    "ipo_up": [{"symbol": "UPCO", "companyName": "Up Co", "issueStartDate": "15-Dec-2026", "issueEndDate": "17-Dec-2026"}],
    "ipo_past": [{"symbol": "OLDCO", "company": "Old Co", "securityType": "EQUITY", "ipoStartDate": "01-Dec-2026",
                  "ipoEndDate": "03-Dec-2026", "issuePrice": "250", "priceRange": "240-250", "listingDate": "08-Dec-2026"},
                 {"symbol": "RIGHTS", "company": "Rights Co", "ipoEndDate": "01-Jan-2026", "listingDate": "08-Dec-2026"},
                 {"symbol": "BAD", "listingDate": "n/a"}],
}


def test_nse_flow_parsers_and_news_rss_match_dalal():
    from app.market_data import nse
    from app.news import sources
    orig = run_original(DALAL, """
from core import nse, news
p = inp['p']
out = {'fii': nse.parse_fii_dii(p['fii']), 'today': nse.parse_deals_today(p['today']),
       'hist': nse.parse_deals_history(p['hist'], 'block'), 'ann': nse.parse_announcements(p['ann']),
       'ipos': nse.parse_ipos(p['ipo_cur'], p['ipo_up'], p['ipo_past']),
       'rss': news._rss(inp['rss'], 'Google News'), 'rss_et': news._rss(inp['rss'], 'Economic Times'),
       'tags': [news.tag(t) for t in inp['titles']], 'short': [news.short_name(n) for n in inp['names']]}
""", {"p": DALAL_PAYLOADS, "rss": RSS, "titles": [h for h, _ in HEADLINES],
      "names": ["Tata Consultancy Services Limited", "Reliance Industries Ltd.", "India Cements"]})
    p = DALAL_PAYLOADS
    strip = lambda d: {k: v for k, v in d.items() if k != "source"}  # noqa: E731  (provenance record differs by design)
    assert strip(nse.parse_fii_dii(p["fii"])) == strip(orig["fii"])
    assert strip(nse.parse_deals_today(p["today"])) == strip(orig["today"])
    assert strip(nse.parse_deals_history(p["hist"], "block")) == strip(orig["hist"])
    assert nse.parse_announcements(p["ann"]) == orig["ann"]
    assert strip(nse.parse_ipos(p["ipo_cur"], p["ipo_up"], p["ipo_past"])) == strip(orig["ipos"])
    assert sources.parse_rss(RSS, "Google News") == orig["rss"]
    assert sources.parse_rss(RSS, "Economic Times") == orig["rss_et"]
    assert [sources.tag(h) for h, _ in HEADLINES] == orig["tags"]
    assert [sources.short_name(n) for n in ["Tata Consultancy Services Limited", "Reliance Industries Ltd.", "India Cements"]] == orig["short"]


LAB_STUB = """
import sys, types, tempfile
from pathlib import Path
from zoneinfo import ZoneInfo
m = types.ModuleType('sx.market')
m.IST = ZoneInfo('Asia/Kolkata')
m.DATA = Path(tempfile.mkdtemp())   # the real sx/market.py would create market-lab/data
m.get = m.get_json = lambda *a, **k: (_ for _ in ()).throw(RuntimeError('network disabled in parity test'))
import sx
sys.modules['sx.market'] = m
sx.market = m
import pandas as pd, numpy as np
def frame(d):
    return pd.DataFrame({'open': d['o'], 'high': d['h'], 'low': d['l'], 'close': d['c'], 'volume': d['v']},
                        index=pd.to_datetime(d['t'], unit='s', utc=True)).astype(float)
"""


def _intraday(days=4, seed=11):
    """5-minute bars for several IST sessions (09:15-15:30)."""
    rng = np.random.default_rng(seed)
    ts = []
    day0 = pd.Timestamp("2026-12-07 09:15", tz="Asia/Kolkata")
    for d in range(days):
        start = day0 + pd.Timedelta(days=d)
        ts += [int((start + pd.Timedelta(minutes=5 * i)).timestamp()) for i in range(75)]
    n = len(ts)
    c = 500 + rng.normal(0, 1.2, n).cumsum()
    o = np.r_[c[0], c[:-1]] + rng.normal(0, 0.3, n)
    h = np.maximum(o, c) + rng.uniform(0, 1, n)
    lo = np.minimum(o, c) - rng.uniform(0, 1, n)
    return {"t": ts, "o": o.round(2).tolist(), "h": h.round(2).tolist(), "l": lo.round(2).tolist(), "c": c.round(2).tolist(),
            "v": rng.integers(100, 9000, n).tolist()}


def test_lab_session_read_matches_market_lab():
    from app.analytics.lab import smc as lab_smc
    from app.analytics.lab import structure
    from app.analytics.service import to_frame
    d = _intraday()
    orig = run_original(LAB, LAB_STUB + """
from sx import smc, structure
df = frame(inp['d'])
a = structure.analyse(df, 3)
out = {'read2': smc.read(df, 2), 'read3': smc.read(df, 3),
       'analyse': {k: a[k] for k in ('bias', 'zones', 'regime', 'price', 'atr', 'rsi')},
       'events': [[str(r['time']), r['type'], r['dir'], float(r['level'])] for _, r in a['events'].iterrows()]}
""", {"d": d})
    from app.market_data.models import Candles
    c = Candles("X", "5m", np.array(d["t"]), np.array(d["o"]), np.array(d["h"]), np.array(d["l"]), np.array(d["c"]),
                np.array(d["v"]), "t", "live")
    df = to_frame(c)
    a = structure.analyse(df, 3)
    mine = _norm({"read2": lab_smc.read(df, 2), "read3": lab_smc.read(df, 3),
                  "analyse": {k: a[k] for k in ("bias", "zones", "regime", "price", "atr", "rsi")},
                  "events": [[str(r["time"]), r["type"], r["dir"], float(r["level"])] for _, r in a["events"].iterrows()]})
    assert mine["read2"]["chart"]["events"], "fixture should produce structure breaks"
    assert mine == orig


def test_sector_members_stats_and_news_tags_match_market_lab():
    from app.markets import sectors
    from app.news import sources
    rng = np.random.default_rng(3)
    cls = {"TCS": {"sector": "Information Technology", "industry": "IT - Software", "basic": "Computers - Software & Consulting"},
           "SBIN": {"sector": "Financial Services", "industry": "Banks", "basic": "Public Sector Bank"},
           "BAJFIN": {"sector": "Financial Services", "industry": "Finance", "basic": "Non Banking Financial Company (NBFC)"},
           "SUNPHARMA": {"sector": "Healthcare", "industry": "Pharmaceuticals & Biotechnology", "basic": "Pharmaceuticals"},
           "APOLLO": {"sector": "Healthcare", "industry": "Healthcare Services", "basic": "Hospital"},
           "IRCTC": {"sector": "Consumer Services", "industry": "Leisure Services", "basic": "Tour, Travel Related Services"}}
    lst = {s: {"name": s} for s in cls}
    hist = {}
    for i, s in enumerate(cls):
        n = 120 + i * 10
        hist[s] = {"d": [str(x.date()) for x in pd.bdate_range("2026-03-02", periods=n)],
                   "c": (100 + rng.normal(0, 1, n).cumsum()).round(2).tolist(), "h": (103 + rng.normal(0, 1, n).cumsum()).round(2).tolist(),
                   "v": rng.integers(1000, 9000, n).tolist()}
    titles = ["Q3 results: profit up", "RBI policy on banks", "Stock hits record", "Government cuts duty on steel"]
    orig = run_original(LAB, LAB_STUB + """
from sx import universe as U
from sx import news as N
U.U['list'] = inp['list']; U.U['cls'] = inp['cls']
U.U['hist'] = {s: pd.DataFrame({'close': h['c'], 'high': h['h'], 'volume': h['v']}, index=pd.to_datetime(h['d'])) for s, h in inp['hist'].items()}
ser = U.sector_series(list(inp['cls']), 70)
out = {'members': {s['name']: U.members(s, ['TCS', 'NOTLISTED']) for s in U.SECTORS},
       'stats': {s: U.stats(s) for s in inp['cls']},
       'series': [round(float(x), 6) for x in ser], 'tags': [N.tag(t) for t in inp['titles']],
       'sectors': U.SECTORS, 'groups': U.GROUPS, 'queries': N.QUERY}
""", {"list": lst, "cls": cls, "hist": hist, "titles": titles})
    sectors.reset()
    sectors.U["list"], sectors.U["cls"] = lst, cls
    sectors.U["hist"] = {s: pd.DataFrame({"close": h["c"], "high": h["h"], "volume": h["v"]}, index=pd.to_datetime(h["d"]))
                         for s, h in hist.items()}
    ser = sectors.sector_series(list(cls), 70)
    mine = _norm({"members": {s["name"]: sectors.members(s, ["TCS", "NOTLISTED"]) for s in sectors.SECTORS},
                  "stats": {s: sectors.stats(s) for s in cls}, "series": [round(float(x), 6) for x in ser],
                  "tags": [sources.lab_tag(t) for t in titles], "sectors": sectors.SECTORS, "groups": sectors.GROUPS,
                  "queries": sources.SECTOR_QUERY})
    sectors.reset()
    assert mine == orig


def test_company_matcher_matches_market_intelligence_terminal():
    from app.news import sources
    names = {"HDFCBANK": "HDFC Bank Limited", "M&M": "Mahindra & Mahindra Limited", "TCS": "Tata Consultancy Services Limited"}
    feed = ["HDFC Bank Ltd", "Mahindra and Mahindra Limited", "Tata Consultancy Services", "Unknown Co", "HDFC"]
    stub = "import sys, types\nd = types.ModuleType('defusedxml'); d.ElementTree = types.ModuleType('defusedxml.ElementTree')\n" \
           "sys.modules['defusedxml'] = d; sys.modules['defusedxml.ElementTree'] = d.ElementTree\n"
    orig = run_original(MIT, stub + """
from app.fundamentals.nse_feed import match_company, norm
out = {'m': [match_company(f, inp['names']) for f in inp['feed']], 'n': [norm(f) for f in inp['feed']]}
""", {"names": names, "feed": feed})
    assert [sources.match_company(f, names) for f in feed] == orig["m"]
    assert [sources.norm(f) for f in feed] == orig["n"]
