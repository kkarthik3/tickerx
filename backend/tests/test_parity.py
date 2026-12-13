"""Parity tests: the ported code must give the same answers as the original projects.

Each original function runs in a separate interpreter (``python -B``: no bytecode is written into
the original folders, which stay untouched) with the original project on ``sys.path``; its JSON
output is compared with the platform's. Skipped when an original project is not present.
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from app.core.config import SOURCE_PROJECTS_DIR

MIT = SOURCE_PROJECTS_DIR / "market-intelligence-terminal" / "backend"
DALAL = SOURCE_PROJECTS_DIR / "dalal-street-dashboard" / "app"
TREDYE = SOURCE_PROJECTS_DIR / "tredye-noti"


def run_original(root: Path, code: str, payload: dict) -> dict:
    if not root.exists():
        pytest.skip(f"original project not found: {root}")
    prog = f"import sys, json\nsys.dont_write_bytecode = True\nsys.path.insert(0, {str(root)!r})\n" \
           f"inp = json.loads(sys.stdin.read())\n{code}\nprint(json.dumps(out))"
    r = subprocess.run([sys.executable, "-B", "-I", "-c", prog], input=json.dumps(payload), capture_output=True,
                       text=True, timeout=60, cwd=str(Path(__file__).parent))
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_resample_matches_market_intelligence_terminal():
    from app.market_data.models import Candles
    from app.market_data.resample import resample_calendar, resample_intraday
    rng = np.random.default_rng(7)
    start = 1765424700  # 2025-12-11 09:15 IST
    t = [start + 60 * i for i in range(375)] + [start + 86400 + 60 * i for i in range(375)]
    c = (100 + rng.normal(0, 1, len(t)).cumsum()).round(2).tolist()
    v = rng.integers(1, 1000, len(t)).tolist()
    payload = {"t": t, "c": c, "v": v}
    orig = run_original(MIT, """
import numpy as np
from app.providers.base import Candles
from app.analytics.resample import resample_intraday, resample_calendar, resample_daily
a = np.array(inp['c'])
c1 = Candles('X', '1m', np.array(inp['t']), a, a + 1, a - 1, a, np.array(inp['v']), 'p', 'live')
out = {tf: resample_intraday(c1, m, tf).to_json()['bars'] for tf, m in (('5m', 5), ('15m', 15), ('1h', 60), ('4h', 240))}
out['1w'] = resample_calendar(resample_daily(c1), '1w').to_json()['bars']
""", payload)
    a = np.array(c)
    ours_1m = Candles("X", "1m", np.array(t), a, a + 1, a - 1, a, np.array(v), "p", "live")
    for tf, m in (("5m", 5), ("15m", 15), ("1h", 60), ("4h", 240)):
        assert resample_intraday(ours_1m, m, tf).to_json()["bars"] == orig[tf], tf
    from app.market_data.resample import resample_daily
    assert resample_calendar(resample_daily(ours_1m), "1w").to_json()["bars"] == orig["1w"]


def test_angel_totp_and_tick_match_market_intelligence_terminal():
    import struct

    from app.market_data.providers.angel import parse_tick, totp
    msg = bytearray(123)
    msg[0], msg[1], msg[2:7] = 2, 1, b"1594\x00"
    struct.pack_into("<qq", msg, 35, 1_765_500_000_123, 152345)
    struct.pack_into("<q", msg, 67, 999)
    struct.pack_into("<q", msg, 115, 150000)
    payload = {"msg": list(msg), "secret": "JBSWY3DPEHPK3PXP", "at": [0, 59, 1765500000]}
    orig = run_original(MIT, """
from app.providers.angel import totp, AngelProvider
out = {'totp': [totp(inp['secret'], at=a) for a in inp['at']], 'tick': AngelProvider.parse_tick(bytes(inp['msg']))}
""", payload)
    assert [totp("JBSWY3DPEHPK3PXP", at=a) for a in payload["at"]] == orig["totp"]
    assert parse_tick(bytes(msg)) == orig["tick"]


KITE_NSE = """instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange
738561,2885,RELIANCE,RELIANCE INDUSTRIES,0,,0,0.1,1,EQ,NSE,NSE
1,2,SGBAUG28-GB,SGB,0,,0,0.01,1,EQ,NSE,NSE
3,4,ABCD-BE,ABCD LTD,0,,0,0.05,1,EQ,NSE,NSE
7,8,TATAPOWER,TATA POWER CO,0,,0,0.05,1,EQ,NSE,NSE
5,6,NIFTYBEES,NIP IND ETF NIFTY BEES,0,,0,0.01,1,EQ,NSE,NSE
"""
KITE_BSE = """instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange
128083204,500325,RELIANCE,RELIANCE INDUSTRIES LTD.,0,,0,0.05,1,EQ,BSE,BSE
9,500400,TATAPOWERX,TATA POWER COMPANY LIMITED,0,,0,0.05,1,EQ,BSE,BSE
1000,500001,AMBALALSA,AMBALAL SARABHAI ENTERPRISES,0,,0,0.01,1,EQ,BSE,BSE
1002,500002,ABCD,UNRELATED HOLDINGS,0,,0,0.01,1,EQ,BSE,BSE
"""
NSE_LIST = "﻿SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING, PAID UP VALUE, MARKET LOT, ISIN NUMBER, FACE VALUE\n" \
           "RELIANCE,Reliance Industries Limited,EQ,29-NOV-1995,10,1,INE002A01018,10\n"


def test_universe_build_matches_dalal():
    from app.market_data import universe
    payload = {"nse": KITE_NSE, "bse": KITE_BSE, "list": NSE_LIST}
    orig = run_original(DALAL, """
from core import universe as u
b = u.build(u.parse_kite_dump(inp['nse'], 'NSE'), u.parse_kite_dump(inp['bse'], 'BSE'), u.parse_nse_list(inp['list']))
out = b['recs']
""", payload)
    ours = universe.build(universe.parse_kite_dump(KITE_NSE, "NSE"), universe.parse_kite_dump(KITE_BSE, "BSE"),
                          universe.parse_nse_list(NSE_LIST))["recs"]
    assert ours == orig
    assert "BSE:ABCD" in ours and ours["TATAPOWER"]["bse_code"] == "500400"


def test_nse_parsers_match_dalal():
    from app.market_data import nse
    q = {"equityResponse": [{"metaData": {"symbol": "TCS", "companyName": "TCS", "previousClose": "3,000", "open": "3001",
                                          "pChange": "1.5", "averagePrice": "3010"},
                             "tradeInfo": {"lastPrice": "3,045.5", "totalTradedVolume": "100", "ffmc": "1,00,000"},
                             "priceInfo": {"priceBand": "2740.5 - 3349.5", "yearHigh": "4000"},
                             "secInfo": {"sector": "IT", "indexList": ["NIFTY 50"], "listingDate": "25-Aug-2004 00:00"}}],
         "lastUpdateTime": "11-Dec-2026 16:00:00"}
    idx = {"data": [{"index": "NIFTY 50", "last": "24,000.5", "percentChange": "0.5", "advances": "30"},
                    {"index": "INDIA VIX", "last": "13.1"}, {"index": "OTHER", "last": "1"}]}
    hol = {"CM": [{"tradingDate": "26-Jan-2027", "description": "Republic Day"}, {"tradingDate": "bad"}]}
    orig = run_original(DALAL, """
from core import nse
q = nse.parse_quote(inp['q'], 'TCS'); q.pop('source')
i = nse.parse_indices(inp['idx']); i.pop('source')
d = inp['hol']
import datetime
out = {'q': q, 'i': i, 'h': [
    {'date': datetime.datetime.strptime(h['tradingDate'], '%d-%b-%Y').strftime('%Y-%m-%d'), 'name': h.get('description')}
    for h in d['CM'] if h.get('tradingDate', '').count('-') == 2]}
""", {"q": q, "idx": idx, "hol": hol})
    ours_q = nse.parse_quote(q, "TCS")
    ours_q.pop("source")
    ours_i = nse.parse_indices(idx)
    ours_i.pop("source")
    assert ours_q == orig["q"] and ours_i == orig["i"] and nse.parse_holidays(hol) == orig["h"]


def test_upstox_jwt_claims_match_tredye():
    from app.market_data.providers.upstox import jwt_claims
    node = shutil.which("node")
    jwt_js = TREDYE / "src" / "upstox" / "jwt.js"
    if not node or not jwt_js.exists():
        pytest.skip("node or tredye-noti not available")
    import base64
    tokens = []
    for payload in ({"exp": 1765500000, "iat": 1765400000, "sub": "AB12"}, {"sub": "x"}, {"exp": "soon"}):
        b = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
        tokens.append(f"Bearer h.{b}.sig")
    tokens.append("not-a-jwt")
    script = ("const {decodeJwtClaims} = require(process.argv[1]);"
              "const toks = JSON.parse(process.argv[2]);"
              "console.log(JSON.stringify(toks.map(t => { const c = decodeJwtClaims(t);"
              " return c ? {exp: c.expMs ? c.expMs / 1000 : null, iat: c.iatMs ? c.iatMs / 1000 : null, sub: c.sub} : null; })));")
    r = subprocess.run([node, "-e", script, str(jwt_js), json.dumps(tokens)], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    assert [jwt_claims(t) for t in tokens] == json.loads(r.stdout)
