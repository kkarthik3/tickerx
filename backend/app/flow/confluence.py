"""tredye-noti ``src/engine/flow.js``, line for line: Tredye's five order-flow confluence checks with
neutral bands, the 0-100 strength score scaled by universe percentiles, the BULLISH / BEARISH ranking,
Top-N lists and the sector table. JavaScript number semantics come from ``js``."""
from __future__ import annotations

import math
from functools import cmp_to_key
from typing import Any

from .js import cmp_num, first, is_num, jnum, jround, jsum, nz

NEUTRAL_BANDS = {"pricePct": 0.03, "buyPct": 1, "imbPct": 2, "cvdVolFrac": 0.001}
SCALE_FLOORS = {"buyEdge": 5, "imbPct": 10, "vwapAtr": 0.5, "vwapPct": 0.25}


def estimate_rupee_flow_cr(stock: dict) -> float:
    return (jnum(stock.get("cvd") or 0) * jnum(stock.get("ltp") or 0)) / 1e7


def get_depth_imbalance(stock: dict) -> float | None:
    if stock.get("imb") is not None:
        return jnum(stock["imb"])
    depth = stock.get("depth")
    if depth and (jnum(depth.get("tbq")) + jnum(depth.get("tsq"))) > 0:
        if depth.get("imb") is not None:
            return jnum(depth["imb"])
        return ((jnum(depth["tbq"]) - jnum(depth["tsq"])) / (jnum(depth["tbq"]) + jnum(depth["tsq"]))) * 100
    if depth and isinstance(depth.get("buy"), list) and isinstance(depth.get("sell"), list):
        tbq = jsum(jnum((lvl or {}).get("quantity") or 0) for lvl in depth["buy"])
        tsq = jsum(jnum((lvl or {}).get("quantity") or 0) for lvl in depth["sell"])
        if tbq + tsq > 0:
            return ((tbq - tsq) / (tbq + tsq)) * 100
    return None


def classify_signed(value: Any, band: float = 0) -> int | None:
    if not is_num(value):
        return None
    if abs(value) <= band:
        return 0
    return 1 if value > 0 else -1


def normalize_imb_pct(imb: Any) -> float | None:
    if not is_num(imb):
        return None
    return imb * 100 if abs(imb) <= 1 else imb


def make_check(key: str, label: str, d: int) -> dict:
    state = "BULL" if d > 0 else "BEAR" if d < 0 else "NEUTRAL"
    return {"key": key, "label": label, "state": state, "dir": d, "bull": d > 0, "bear": d < 0}


def evaluate_confluence(stock: dict, bands: dict | None = None) -> dict:
    b = {**NEUTRAL_BANDS, **(bands or {})}
    checks = []
    ltp = jnum(stock.get("ltp", None) if "ltp" in stock else float("nan"))

    def pct_from(level: Any) -> float | None:
        return ((ltp - level) / level) * 100 if is_num(ltp) and ltp > 0 and is_num(level) and level > 0 else None

    d = classify_signed(pct_from(stock.get("vwap")), b["pricePct"])
    if d is not None:
        checks.append(make_check("vwap", "LTP > VWAP", d))
    d = classify_signed(pct_from(stock.get("poc")), b["pricePct"])
    if d is not None:
        checks.append(make_check("poc", "LTP > POC", d))
    bp = stock.get("buy_pct")
    d = classify_signed(bp - 50 if is_num(bp) else None, b["buyPct"])
    if d is not None:
        checks.append(make_check("buy_pct", "Buy% > 50", d))
    vol = jnum(stock["volume"]) if "volume" in stock else float("nan")
    cvd_band = vol * b["cvdVolFrac"] if is_num(vol) and vol > 0 else 0
    d = classify_signed(stock.get("cvd"), cvd_band)
    if d is not None:
        checks.append(make_check("cvd", "CVD > 0", d))
    imb = get_depth_imbalance(stock)
    d = classify_signed(normalize_imb_pct(imb), b["imbPct"])
    if d is not None:
        checks.append(make_check("imb", "Book Imb > 0", d))
    elif "flowScore" in stock or "chg_pct" in stock:
        net = jnum(stock["flowScore"]) if "flowScore" in stock else jnum(stock.get("chg_pct"))
        d = classify_signed(net, 0)
        if d is not None:
            checks.append(make_check("flow", "Net Flow > 0", d))

    bull = sum(1 for c in checks if c["dir"] > 0)
    bear = sum(1 for c in checks if c["dir"] < 0)
    n = len(checks)
    score = bull - bear
    side = "BULL" if score > 0 else "BEAR" if score < 0 else "FLAT"
    agree = bull if side == "BULL" else bear if side == "BEAR" else max(bull, bear)
    return {"bull": bull, "bear": bear, "neutral": n - bull - bear, "n": n, "agree": agree, "score": score,
            "side": side, "imb": imb, "checks": checks, "rupeeFlowCr": estimate_rupee_flow_cr(stock)}


def p90_abs(values: list, floor: float) -> float:
    a = sorted(abs(v) for v in values if is_num(v) and abs(v) > 0)
    if not a:
        return floor
    v = a[min(len(a) - 1, math.floor(len(a) * 0.9))]
    return max(floor, v)


def trailing_range_pct(candles: list | None = None, lookback: int = 14) -> float | None:
    if not isinstance(candles, list) or not candles:
        return None
    vals = []
    for c in candles[-lookback:]:
        close = jnum(c[4])
        v = ((jnum(c[2]) - jnum(c[3])) / close) * 100 if close > 0 else None
        if is_num(v) and v >= 0:
            vals.append(v)
    if not vals:
        return None
    avg = jsum(vals) / len(vals)
    return avg if avg > 0 else None


def _clamp01(v: float) -> float:
    return max(0.0, min(1.0, v))


def score_and_rank_universe(stocks: list[dict] | None = None, options: dict | None = None) -> dict:
    stocks = stocks or []
    options = options or {}
    if not stocks:
        return {"bySymbol": {}, "rankedStocks": [], "topBull": [], "topBear": [], "sectors": []}
    top_n = nz(options.get("topN"), 5)
    min_price = nz(options.get("minPrice"), 0)
    sector_filter = {s.lower() for s in options["sectors"]} if isinstance(options.get("sectors"), list) and options["sectors"] else None
    watchlist = {s.upper() for s in options["watchlist"]} if isinstance(options.get("watchlist"), list) and options["watchlist"] else None
    ignore = {s.upper() for s in options["ignoreSymbols"]} if isinstance(options.get("ignoreSymbols"), list) and options["ignoreSymbols"] else None
    vol_by = options.get("volPctBySymbol") or {}
    bands = options.get("neutralBands") or NEUTRAL_BANDS

    conf_by = {s["symbol"]: evaluate_confluence(s, bands) for s in stocks}
    p90_flow = p90_abs([estimate_rupee_flow_cr(s) for s in stocks], 1e-9)
    p90_buy = p90_abs([s["buy_pct"] - 50 if is_num(s.get("buy_pct")) else None for s in stocks], SCALE_FLOORS["buyEdge"])
    p90_imb = p90_abs([normalize_imb_pct(c["imb"]) for c in conf_by.values()], SCALE_FLOORS["imbPct"])

    def vwap_dist(s: dict) -> float | None:
        v, ltp = s.get("vwap"), s.get("ltp")
        return ((ltp - v) / v) * 100 if is_num(v) and v > 0 and is_num(ltp) else None

    def vwap_atr(s: dict) -> float | None:
        d = vwap_dist(s)
        vol = jnum(vol_by[s["symbol"]]) if s["symbol"] in vol_by else float("nan")
        return d / vol if d is not None and vol > 0 else None
    p90_vatr = p90_abs([vwap_atr(s) for s in stocks], SCALE_FLOORS["vwapAtr"])
    p90_vpct = p90_abs([vwap_dist(s) for s in stocks if vwap_atr(s) is None], SCALE_FLOORS["vwapPct"])

    chg_sorted = [s["symbol"] for s in sorted(stocks, key=cmp_to_key(
        lambda a, b: cmp_num(nz(b.get("chg_pct"), 0) - nz(a.get("chg_pct"), 0))))]

    items = []
    for s in stocks:
        conf = conf_by.get(s["symbol"]) or evaluate_confluence(s, bands)
        d = 1 if conf["side"] == "BULL" else -1 if conf["side"] == "BEAR" else 0
        confluence_pts = (conf["agree"] / conf["n"]) * 40 if conf["n"] > 0 else 0
        bp = s.get("buy_pct")
        buy_pts = _clamp01((((bp if is_num(bp) else 50) - 50) * d) / p90_buy) * 20
        cvd_pts = _clamp01((conf["rupeeFlowCr"] * d) / p90_flow) * 15
        ni = normalize_imb_pct(conf["imb"])
        depth_pts = (_clamp01((ni * d) / p90_imb) if ni is not None else 0.5) * 10
        au = vwap_atr(s)
        vr = _clamp01((au * d) / p90_vatr) if au is not None else _clamp01((nz(vwap_dist(s), 0) * d) / p90_vpct)
        vwap_pts = vr * 15
        strength = jround(confluence_pts) if d == 0 else \
            jround((confluence_pts + buy_pts + cvd_pts + depth_pts + vwap_pts) * 10) / 10
        items.append({"stock": s, **conf, "strengthScore": strength, "chgRank": chg_sorted.index(s["symbol"]) + 1})

    by: dict[str, dict] = {}

    def flow_of(it: dict, side: str, rank: int | None, tag: str, score: int) -> dict:
        return {"symbol": it["stock"]["symbol"], "side": side, "bull": it["bull"], "bear": it["bear"], "n": it["n"],
                "neutral": it["neutral"], "agree": it["agree"], "score": score, "strengthScore": it["strengthScore"],
                "rupeeFlowCr": it["rupeeFlowCr"], "imb": it["imb"], "checks": it["checks"], "rank": rank,
                "chgRank": it["chgRank"], "tag": tag}

    for side in ("BULL", "BEAR"):
        lst = sorted([it for it in items if it["side"] == side], key=cmp_to_key(lambda a, b: cmp_num(first(
            abs(b["score"]) - abs(a["score"]), b["strengthScore"] - a["strengthScore"],
            abs(nz(b["stock"].get("chg_pct"), 0)) - abs(nz(a["stock"].get("chg_pct"), 0))))))
        for i, it in enumerate(lst):
            by[it["stock"]["symbol"]] = flow_of(it, side, i + 1, f"{'BULLISH' if side == 'BULL' else 'BEARISH'} #{i + 1}", it["score"])
    for it in items:
        if it["stock"]["symbol"] not in by:
            by[it["stock"]["symbol"]] = flow_of(it, "FLAT", None, "MIXED FLOW", 0)

    def eligible(s: dict) -> bool:
        if min_price > 0 and jnum(s.get("ltp") or 0) < min_price:
            return False
        if ignore and s["symbol"].upper() in ignore:
            return False
        if watchlist and s["symbol"].upper() not in watchlist:
            return False
        if sector_filter and (s.get("sector") or "Other").lower() not in sector_filter:
            return False
        return True
    el = [s for s in stocks if eligible(s)]

    def top(side: str, sign: int) -> list[dict]:
        lst = [s for s in el if (by.get(s["symbol"]) or {}).get("side") == side]
        lst.sort(key=cmp_to_key(lambda a, b: cmp_num(first(
            by[b["symbol"]]["agree"] - by[a["symbol"]]["agree"],
            by[b["symbol"]]["strengthScore"] - by[a["symbol"]]["strengthScore"],
            sign * (nz(b.get("chg_pct"), 0) - nz(a.get("chg_pct"), 0))))))
        return [{"stock": s, "flow": by[s["symbol"]]} for s in lst[:top_n]]
    top_bull, top_bear = top("BULL", 1), top("BEAR", -1)

    sec: dict[str, dict] = {}
    for s in stocks:
        name = s.get("sector") or "Other"
        cur = sec.get(name) or {"sector": name, "flowCr": 0.0, "tv": 0.0, "pw": 0.0, "count": 0, "bullCount": 0, "bearCount": 0}
        f = by.get(s["symbol"])
        cur["flowCr"] += estimate_rupee_flow_cr(s)
        cur["tv"] += jnum(s.get("tv") or 0)
        cur["pw"] += nz(s.get("chg_pct"), 0) * jnum(s.get("tv") or 1)
        cur["count"] += 1
        if f and f["side"] == "BULL":
            cur["bullCount"] += 1
        if f and f["side"] == "BEAR":
            cur["bearCount"] += 1
        sec[name] = cur
    sectors = [{"sector": v["sector"], "flowCr": jround(v["flowCr"] * 100) / 100,
                "avgChgPct": jround((v["pw"] / v["tv"]) * 100) / 100 if v["tv"] else 0, "count": v["count"],
                "bullCount": v["bullCount"], "bearCount": v["bearCount"]} for v in sec.values()]
    sectors.sort(key=cmp_to_key(lambda a, b: cmp_num(b["flowCr"] - a["flowCr"])))

    ranked = [{"stock": s, "flow": by[s["symbol"]]} for s in stocks]
    ranked.sort(key=cmp_to_key(lambda a, b: cmp_num(first(
        b["flow"]["score"] - a["flow"]["score"], b["flow"]["strengthScore"] - a["flow"]["strengthScore"],
        nz(b["stock"].get("chg_pct"), 0) - nz(a["stock"].get("chg_pct"), 0)))))
    return {"bySymbol": by, "rankedStocks": ranked, "topBull": top_bull, "topBear": top_bear, "sectors": sectors}
