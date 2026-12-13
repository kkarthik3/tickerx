"""Phase 10: market-lab's order blocks beside Tredye's in the Order Flow view.

- market-lab's block for a stock is what market-lab's own detector (the original ``sx/smc.py``) finds on the
  same candles: the nearest unbroken block on the stock's side.
- The levels drawn around market-lab's zone use Tredye's geometry: for Tredye's own zone they reproduce
  ``build_order_block_real_data`` exactly.
- The funnel endpoint switches the drawn block (tredye / lab / both), reports agreement and filters on it;
  setup score and ranking stay Tredye's.
"""
from __future__ import annotations

import numpy as np
import pytest

from tests.conftest import hdr
from tests.test_parity import run_original
from tests.test_parity_phase3 import LAB, LAB_STUB, _norm
from tests.test_parity_phase5_flow import DAY0, candles


def _bars(seed: int, n: int, start: float, t0: int = DAY0, drift: float = 0.0) -> list[dict]:
    rng = np.random.default_rng(seed)
    out, p = [], start
    for i in range(n):
        o = p
        c = max(1.0, o * (1 + drift + rng.normal(0, 0.004)))
        h = max(o, c) * (1 + abs(rng.normal(0, 0.0015)))
        lo = min(o, c) * (1 - abs(rng.normal(0, 0.0015)))
        out.append({"ts": (t0 + i * 300) * 1000, "o": round(o, 2), "h": round(h, 2), "l": round(lo, 2),
                    "c": round(c, 2), "v": int(rng.integers(1000, 90000))})
        p = c
    return out


CASES = [(s, n, bull) for s, n in [(1, 75), (2, 60), (3, 40), (4, 75), (5, 75), (6, 30), (7, 75), (8, 50)]
         for bull in (True, False)]


def test_levels_around_a_zone_are_tredyes_geometry():
    from app.flow.lab_blocks import levels_for_zone
    from app.flow.ranking import build_order_block_real_data
    checked = 0
    for seed in range(40):
        rng = np.random.default_rng(seed)
        n = int(rng.integers(3, 90))
        raw = _bars(100 + seed, n, float(rng.uniform(80, 3000)), drift=float(rng.normal(0, 0.001)))
        is_bull = bool(seed % 2)
        ltp = round(raw[-1]["c"] * (1 + rng.normal(0, 0.003)), 2) if seed % 3 else None
        x = build_order_block_real_data(raw, is_bull, ltp, None, None)
        if not x:
            continue
        live = ltp if ltp is not None else raw[-1]["c"]
        got = levels_for_zone(raw, x["z"][0], x["z"][1], is_bull, live, x["a"])
        assert got == {k: x[k] for k in ("z", "e", "sl", "t", "op")}, seed
        checked += 1
    assert checked >= 30


def test_lab_block_is_market_labs_own_nearest_unbroken_block():
    from app.flow.lab_blocks import lab_block
    payload = {"cases": [{"bars": _bars(s, n, 400 + 50 * s, drift=0.0012 if bull else -0.0012), "bull": bull}
                         for s, n, bull in CASES]}
    orig = run_original(LAB, LAB_STUB + """
from sx import smc, structure
res = []
for c in inp['cases']:
    b = c['bars'][-75:]
    df = pd.DataFrame({'open': [x['o'] for x in b], 'high': [x['h'] for x in b], 'low': [x['l'] for x in b],
                       'close': [x['c'] for x in b], 'volume': [x['v'] for x in b]},
                      index=pd.to_datetime([x['ts'] for x in b], unit='ms', utc=True)).astype(float)
    a = structure.analyse(df, 2)
    want = 1 if c['bull'] else -1
    obs = [z for z in smc.order_blocks(a['df'], a['events']) if not z['broken'] and z['dir'] == want]
    if not obs:
        res.append(None); continue
    last = b[-1]['c']
    z = min(obs, key=lambda z: abs((z['lo'] + z['hi']) / 2 - last))
    pos = {t: i for i, t in enumerate(df.index)}
    res.append({'z': [round(z['lo'], 2), round(z['hi'], 2)], 'b': pos[z['time']], 'type': z['type'], 'tested': bool(z['tested'])})
out = res
""", payload)
    mine = []
    for c in payload["cases"]:
        lb = lab_block(c["bars"], c["bull"])
        mine.append(None if lb is None else {"z": lb["z"], "b": lb["b"], "type": lb["type"], "tested": lb["tested"]})
    assert sum(1 for m in mine if m) >= 8, "the fixture should make market-lab blocks"
    assert _norm(mine) == _norm(orig)


def test_overlap_and_switching_the_drawn_block():
    from app.flow.lab_blocks import as_lab, attach, lab_block, overlap
    from app.flow.ranking import build_order_block_real_data
    assert overlap([10, 12], [11.5, 13]) is True and overlap([10, 12], [12, 13]) is True
    assert overlap([10, 12], [12.01, 13]) is False and overlap(None, [1, 2]) is None
    raw = _bars(4, 75, 1200, drift=0.0012)
    x = build_order_block_real_data(raw, True, None, None, None)
    lb = lab_block(raw, True)
    assert x and lb
    y = as_lab(x, raw, lb, True, None)
    assert y["z"] == lb["z"] and y["k"]["b"] == lb["b"] and y["src"] == "lab"
    assert y["k"]["c"] == x["k"]["c"] and y["vw"] == x["vw"] and y["a"] == x["a"]        # same candles, VWAP, ATR
    assert y["sl"] < y["z"][0] < y["t"][0]                                                  # support below, resistance above
    for mode in ("tredye", "lab", "both"):
        item = {"x": build_order_block_real_data(raw, True, None, None, None)}
        attach(item, raw, True, None, mode)
        assert item["lab"]["z"] == lb["z"] and item["agree"] == overlap(x["z"], lb["z"])
        assert item["x"]["src"] == {"tredye": "tredye", "lab": "lab", "both": "tredye"}[mode]
        assert ("lab" in item["x"]) == (mode == "both")
    item = {"x": build_order_block_real_data(raw[:6], True, None, None, None)}             # too few candles for market-lab
    attach(item, raw[:6], True, None, "lab")
    assert item["lab"] is None and item["agree"] is None and item["x"]["src"] == "tredye-fallback"


@pytest.fixture
def live_charts(monkeypatch):
    """A live broker feed and today's 5-minute candles for every stock (no network)."""
    import app.flow.service as fs
    import app.market_data.bars as bars
    from app.flow.tape import session_day

    class C:
        def __init__(self, cs):
            self.t, self.o, self.h, self.l, self.c, self.v = (np.array([r[i] for r in cs]) for i in range(6))

    day = session_day(fs.now_ms())
    t0 = int(np.datetime64(f"{day}T03:45:00").astype("datetime64[s]").astype(int))     # 09:15 IST

    async def fake(sym, tf, n):
        rng = np.random.default_rng(sum(map(ord, sym)))
        return C(candles(rng, 60, float(rng.uniform(200, 2000)), t0=t0, step=300))

    monkeypatch.setattr(bars, "get_candles", fake)
    # the funnel fetches candles only with a live broker; the demo poll runs before it is switched on
    return lambda: monkeypatch.setattr(fs, "_broker", lambda: object())


@pytest.fixture
def no_leftover_alerts():
    """The demo poll stores alerts in the run's shared database and cooldowns in the service's signal engine;
    clear both so later tests' polls are not in tredye's per-symbol alert cooldown."""
    yield
    from sqlalchemy import delete
    from app.flow.service import SERVICE
    from app.flow.signals import SignalEngine
    SERVICE.signals = SignalEngine(SERVICE.store)
    from app.db.base import session_scope
    from app.db.domain_models import FlowAlert, FlowAlertOutcome, FlowSnapshot
    with session_scope() as db:
        for m in (FlowAlertOutcome, FlowAlert, FlowSnapshot):
            db.execute(delete(m))


def test_funnel_switches_blocks_and_filters_on_agreement(client, admin, make_user, live_charts, no_leftover_alerts):
    from app.flow.service import SERVICE
    SERVICE.reset_state()
    trader, viewer = make_user("tom", "trader"), make_user("val", "viewer")
    assert client.post("/api/v1/orderflow/poll", headers=hdr(trader), json={"demo": True}).status_code == 200
    live_charts()
    get = lambda **p: client.get("/api/v1/orderflow/funnel", params=p, headers=hdr(viewer))
    assert get(blocks="mine").status_code == 400
    t, lab, both = (get(blocks=m).json() for m in ("tredye", "lab", "both"))
    real = [s for s in t["stocks"] if "x" in s]
    assert real, "the live chart fixture should give real charts"
    assert t["meta"]["blocks"]["mode"] == "tredye" and t["meta"]["blocks"]["compared"] == len(real)
    by = lambda f: {s["s"]: s for s in f["stocks"]}
    T, L, B = by(t), by(lab), by(both)
    for s in real:
        sym = s["s"]
        assert T[sym]["setupScore"] == L[sym]["setupScore"] == B[sym]["setupScore"]     # ranking stays Tredye's
        assert T[sym]["x"]["k"]["c"] == L[sym]["x"]["k"]["c"]                            # same candles
        if s.get("lab"):
            assert L[sym]["x"]["z"] == s["lab"]["z"] and L[sym]["x"]["src"] == "lab"
            assert B[sym]["x"]["z"] == s["x"]["z"] and B[sym]["x"]["lab"]["z"] == s["lab"]["z"]
        else:
            assert L[sym]["x"]["src"] == "tredye-fallback"
    assert [s["s"] for s in t["stocks"]] == [s["s"] for s in lab["stocks"]]
    n_agree = t["meta"]["blocks"]["agree"]
    assert t["meta"]["blocks"]["labFound"] >= 2 and 1 <= n_agree < len(real)   # some agree, some do not
    assert n_agree == sum(1 for s in real if s.get("agree"))
    a = get(agree="true").json()
    assert a["meta"]["blocks"]["agreeOnly"] is True and a["meta"]["counts"]["all"] == n_agree
    assert all(s.get("agree") for s in a["stocks"])


# ------------------------------------------------------------------ tredye-noti's view, hosted
def test_view_files_are_tredye_notis_own():
    from app.flow.view import COPIED, TREDYE
    from tests.test_parity import TREDYE as ORIG
    src = {f"js/{n}": ORIG / "src/client/orderblock/js" / n for n in [p[3:] for p in COPIED if p.startswith("js/")]}
    src.update({f"css/{n}": ORIG / "src/client/orderblock/css" / n for n in [p[4:] for p in COPIED if p.startswith("css/")]})
    src["hours.js"] = ORIG / "src/market/hours.js"
    if not ORIG.exists():
        pytest.skip("tredye-noti not found")
    assert set(src) == set(COPIED)
    for rel, orig in src.items():
        assert (TREDYE / rel).read_bytes() == orig.read_bytes(), rel


def test_view_is_served_assembled_like_tredye_noti(client):
    page = client.get("/orderflow-view/")
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    for ref in ("/orderflow-view/orderblock.css", "/orderflow-view/orderblock-light.css", "/orderflow-view/orderblock.js",
                "/orderflow-view/market-hours.js"):
        assert ref in page.text
        r = client.get(ref)
        assert r.status_code == 200 and r.text, ref
    js = client.get("/orderflow-view/orderblock.js")
    assert js.headers["content-type"].startswith("application/javascript")
    body = js.text
    order = ["=== theme-canvas.js", "=== platform-feed.js", "=== OrderBlock Stage Engine === */\n(function(){\n",
             "=== math-and-model.js", "=== controls-boot.js", "=== platform-overlay.js"]
    pos = [body.index(m) for m in order]
    assert pos == sorted(pos)                                   # theme, feed, then one scope: stage modules + overlay
    assert body.rstrip().endswith("})();")
    assert "=== live-feed.js" not in body and "EventSource(" not in body
    assert "fetch(" not in body.split("=== platform-feed.js")[1].split("=== OrderBlock Stage Engine")[0]   # data comes
    # through the host page (the signed-in user's token), not a fetch of its own
    for id_ in ("obTopBar", "obFindHost", "obCntAll", "obSecSel", "obSortSel", "obMarketStatus", "obLiveClock", "stage",
                "obActionToast", "obActionAnnounce"):
        assert f'id="{id_}"' in page.text, id_                  # every element the view's code looks up
    css = client.get("/orderflow-view/orderblock.css").text
    assert css.index("=== shell-ui.css") < css.index("=== platform.css")
