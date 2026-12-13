"""Options tools (Phase 13): straddle and IV charts, multi-strike open interest, strategy builder.

Everything is real NSE data, and options-strategy-radar's maths is reused, not rewritten:

- **Live option chain** (``radar.chain``, NSE option-chain-v3) for strikes, bid/ask, NSE's implied volatility and OI.
- **Intraday prices of one contract** from NSE's contract chart (``/api/chart-databyindex``): the call, the put and the
  month's future, minute by minute, for today's session (the last session when the market is closed).
- **Daily history** from NSE's F&O bhavcopy (``market_data.fobhav``): close, OI and the underlying's close for every
  strike, so straddle, IV and per-strike OI go back as many sessions as wanted without recording anything.
- **Intraday OI by strike** is not published by NSE, so it is recorded here: while the market is open, a chain someone
  has opened in the last 30 minutes is sampled every 3 minutes (one NSE request).

Black-Scholes, Greeks and the 7% rate are ``radar.bs_greeks`` / ``radar.R_RATE``; leg prices are the radar's (buy at
the ask, sell at the bid); probability of profit uses the radar's expected move (ATM straddle ÷ spot as the standard
deviation of the log return to expiry), so a strategy has the same POP here and on the radar.
Implied volatility from a price is solved by bisection on that same Black-Scholes. For intraday IV the spot is the
month's future discounted at the radar's rate (index options have no traded spot).
"""
from __future__ import annotations

import json
import math
import threading
import time
from datetime import date, datetime
from datetime import time as dtime
from urllib.parse import quote

from app.core import market_hours as mh
from app.core.config import get_settings
from app.core.errors import AppError, UpstreamError
from app.core.http import FetchError
from app.core.logging import get_logger
from app.market_data import fobhav
from app.market_data.nse import BASE, nse

from . import radar

log = get_logger("app.options.tools")

R = radar.R_RATE
OPEN, CLOSE = dtime(9, 15), dtime(15, 30)
CHART_PAGE = BASE + "/get-quotes/derivatives"
CHAIN_PAGE = "https://www.nseindia.com/option-chain"
REC_EVERY_S, REC_IDLE_S, REC_MAX = 180, 1800, 6
MAX_LEGS = 8


class ToolInputError(AppError):
    status, code = 400, "validation_error"


# ---------------------------------------------------------------------- maths (pure, tested)
def bs_price(spot: float, strike: float, t: float, vol_pct: float, typ: str) -> float:
    return radar.bs_greeks(spot, strike, t, vol_pct, typ)["bs_price"]


def implied_vol(price: float, spot: float, strike: float, t: float, typ: str | None = None) -> float | None:
    """Volatility (%) at which Black-Scholes gives ``price`` for a call, a put, or (``typ=None``) the straddle."""
    if not price or price <= 0 or spot <= 0 or strike <= 0 or t <= 0:
        return None
    kinds = [typ] if typ else ["CE", "PE"]
    f = lambda v: sum(bs_price(spot, strike, t, v, k) for k in kinds)  # noqa: E731
    lo, hi = 0.05, 400.0
    if price <= f(lo) + 1e-9 or price >= f(hi):
        return None
    for _ in range(70):
        mid_v = (lo + hi) / 2
        if f(mid_v) < price:
            lo = mid_v
        else:
            hi = mid_v
    return round((lo + hi) / 2, 2)


def years_to(expiry: date, at: datetime) -> float:
    """Years from ``at`` (IST, naive) to 15:30 on expiry day; at least a minute."""
    end = datetime.combine(expiry, CLOSE)
    return max((end - at).total_seconds(), 60.0) / (365 * 86400)


def intrinsic(spot: float, strike: float, typ: str) -> float:
    if typ == "UND":
        return spot
    return max(spot - strike, 0.0) if typ == "CE" else max(strike - spot, 0.0)


def contract_id(sym: str, expiry: date, typ: str, strike: float | None = None) -> str:
    idx = sym in radar.INDEX_SYMBOLS
    if typ == "FUT":
        return f"{'FUTIDX' if idx else 'FUTSTK'}{sym}{expiry:%d-%m-%Y}XX0.00"
    return f"{'OPTIDX' if idx else 'OPTSTK'}{sym}{expiry:%d-%m-%Y}{typ}{strike:.2f}"


def by_minute(points: list) -> dict[int, float]:
    """NSE chart points ``[ms, price]`` (IST written as UTC) → last price per minute inside 09:15-15:30."""
    out: dict[int, float] = {}
    for p in points or []:
        try:
            ms, px = int(p[0]), float(p[1])
        except (TypeError, ValueError, IndexError):
            continue
        s = ms // 1000
        m = s - s % 60
        hm = datetime.utcfromtimestamp(m).time()
        if OPEN <= hm <= CLOSE and px > 0:
            out[m] = px
    return out


def merge_minutes(ce: dict[int, float], pe: dict[int, float], fut: dict[int, float]) -> list[tuple[int, float, float, float | None]]:
    """Minutes where both legs have traded at least once, each leg carried forward; the future likewise (and back-filled
    to the first minutes if it had not traded yet)."""
    out, c, p, f = [], None, None, None
    first_fut = next((fut[k] for k in sorted(fut)), None)
    for m in sorted(set(ce) | set(pe)):
        c = ce.get(m, c)
        p = pe.get(m, p)
        f = fut.get(m, f)
        if c is not None and p is not None:
            out.append((m, c, p, f if f is not None else first_fut))
    return out


def norm_cdf(x: float) -> float:
    return radar.norm_cdf(x)


def payoff(legs: list[dict], s: float) -> float:
    """P&L at expiry in rupees; each leg has action, type, strike, qty (shares) and price."""
    tot = 0.0
    for lg in legs:
        sign = 1 if lg["action"] == "BUY" else -1
        tot += sign * lg["qty"] * (intrinsic(s, lg["strike"] or 0, lg["type"]) - lg["price"])
    return tot


def value_now(legs: list[dict], s: float, t: float) -> float:
    tot = 0.0
    for lg in legs:
        sign = 1 if lg["action"] == "BUY" else -1
        v = s if lg["type"] == "UND" else bs_price(s, lg["strike"], t, lg["iv"], lg["type"])
        tot += sign * lg["qty"] * (v - lg["price"])
    return tot


def knots(legs: list[dict], spot: float) -> list[float]:
    ks = sorted({lg["strike"] for lg in legs if lg["type"] != "UND"} | {0.0})
    return ks + [max(ks + [spot]) * 3]


def tail_slope(legs: list[dict]) -> float:
    """d(P&L)/d(spot) above the highest strike."""
    return sum((1 if lg["action"] == "BUY" else -1) * lg["qty"] * (1 if lg["type"] in ("CE", "UND") else 0) for lg in legs)


def breakevens(legs: list[dict], spot: float) -> list[float]:
    ks, out = knots(legs, spot), []
    for a, b in zip(ks, ks[1:]):
        fa, fb = payoff(legs, a), payoff(legs, b)
        if fa == 0 and a > 0:
            out.append(a)
        if (fa < 0 < fb) or (fa > 0 > fb):
            out.append(a + (b - a) * fa / (fa - fb))
    return sorted({round(x, 2) for x in out})


def extremes(legs: list[dict], spot: float) -> dict:
    """Exact max profit / loss: the payoff is piecewise linear with corners at the strikes. A maximum loss that is
    reached only if the price falls to zero (naked puts, shares) is flagged, as it is a bound, not a likely outcome."""
    ks = knots(legs, spot)
    vals = [payoff(legs, k) for k in ks]
    slope = tail_slope(legs)
    up_unl, dn_unl = slope > 1e-9, slope < -1e-9
    lo = min(vals)
    return {"max_profit": None if up_unl else round(max(vals), 2),
            "max_loss": None if dn_unl else round(lo, 2),
            "max_profit_note": "Unlimited" if up_unl else None, "max_loss_note": "Unlimited" if dn_unl else None,
            "max_loss_at_zero": (not dn_unl) and len(ks) > 2 and vals[0] == lo and vals[0] < vals[1] - 1e-9}


def pop(legs: list[dict], spot: float, em_frac: float) -> float | None:
    """Probability (%) that the expiry P&L is above zero, with the radar's expected move as the log-return deviation."""
    if em_frac <= 0:
        return None
    bes = breakevens(legs, spot)
    edges = [1e-9] + bes + [spot * 50]
    z = lambda b: math.log(b / spot) / em_frac  # noqa: E731
    p = 0.0
    for a, b in zip(edges, edges[1:]):
        if payoff(legs, (a + b) / 2) > 0:
            p += norm_cdf(z(b)) - norm_cdf(z(a))
    return round(p * 100, 1)


# ---------------------------------------------------------------------- live chain context
def _spot(rec: dict) -> float:
    s = rec.get("underlyingValue")
    if not s:
        vals = [r.get("CE", {}).get("underlyingValue") or r.get("PE", {}).get("underlyingValue") for r in rec.get("data") or []]
        vals = [v for v in vals if v]
        s = max(vals, key=vals.count) if vals else None
    if not s:
        raise UpstreamError("NSE option chain has no underlying price")
    return float(s)


def chain_ttl() -> int:
    """30 s while the market is open (as the radar); 10 minutes when it is closed and the chain cannot change."""
    return 30 if mh.is_open() else 600


def lot_of(sym: str) -> tuple[int, str]:
    lot = fobhav.lot_size(sym)
    if lot:
        return lot, "NSE F&O bhavcopy (exchange lot size)"
    if sym in radar.LOT_FALLBACK:
        return radar.LOT_FALLBACK[sym], "radar fallback table (NSE file unavailable)"
    return 1, "unknown: enter your lot size"


def context(sym: str, expiry: str | None = None) -> dict:
    from .service import clean_symbol
    s = clean_symbol(sym)
    try:
        dates = radar.expiries(s)
        if not dates:
            raise ToolInputError(f"NSE lists no option contracts for {s}.")
        near = expiry if expiry in dates else dates[0]
        rec = radar.chain(s, near, ttl=chain_ttl())
    except radar.RadarError as e:
        raise ToolInputError(str(e)) from None
    except FetchError as e:
        raise UpstreamError("NSE option chain: %s" % e) from None
    grid = radar.rows_to_grid(rec)
    strikes = sorted(grid)
    if not strikes:
        raise UpstreamError(f"NSE returned an empty option chain for {s} {near}")
    spot = _spot(rec)
    atm = radar.pick_strike(strikes, spot)
    exp_d = radar.parse_expiry(near)
    dte = max((exp_d - radar.today_ist()).days, 0)
    straddle_ask = float(radar.ask_px(grid[atm]["ce"])) + float(radar.ask_px(grid[atm]["pe"]))
    diffs = sorted({round(b - a, 2) for a, b in zip(strikes, strikes[1:]) if b > a})
    return {"symbol": s, "expiries": dates[:12], "expiry": near, "expiry_d": exp_d, "dte": dte, "t_years": max(dte, 1) / 365.0,
            "rec": rec, "grid": grid, "strikes": strikes, "spot": spot, "atm": atm,
            "atm_iv": round((grid[atm]["ce"].get("impliedVolatility", 0) + grid[atm]["pe"].get("impliedVolatility", 0)) / 2, 2),
            "em_frac": straddle_ask / spot if spot else 0.0, "step": diffs[0] if diffs else None,
            "timestamp": rec.get("timestamp")}


def near_strikes(strikes: list[float], atm: float, n: int) -> list[float]:
    i = strikes.index(atm)
    return strikes[max(0, i - n): i + n + 1]


def _side(d: dict) -> dict:
    return {"ltp": d.get("lastPrice"), "bid": d.get("buyPrice1"), "ask": d.get("sellPrice1"),
            "iv": d.get("impliedVolatility") or None, "oi": d.get("openInterest"), "oi_chg": d.get("changeinOpenInterest"),
            "volume": d.get("totalTradedVolume")}


def _src(name: str, url: str) -> dict:
    return {"name": name, "url": url, "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%S")}


def chain_view(sym: str, expiry: str | None = None, width: int = 20) -> dict:
    c = context(sym, expiry)
    lot, lot_src = lot_of(c["symbol"])
    rows = [{"strike": k, "ce": _side(c["grid"][k]["ce"]), "pe": _side(c["grid"][k]["pe"])}
            for k in near_strikes(c["strikes"], c["atm"], width)]
    return {"symbol": c["symbol"], "spot": c["spot"], "expiry": c["expiry"], "expiries": c["expiries"], "dte": c["dte"],
            "atm": c["atm"], "atm_iv": c["atm_iv"], "step": c["step"], "lot": lot, "lot_source": lot_src,
            "em_pct": round(c["em_frac"] * 100, 2), "rows": rows, "timestamp": c["timestamp"],
            "sources": [_src("NSE option chain", CHAIN_PAGE)]}


# ---------------------------------------------------------------------- daily history (bhavcopy)
def straddle_daily(sym: str, exp_d: date, strike: float, hist: list[tuple[date, dict]]) -> list[dict]:
    out = []
    for d, idx in hist:
        o = fobhav.options_of(idx, sym, exp_d.isoformat()).get(float(strike)) or {}
        ce, pe = o.get("ce"), o.get("pe")
        if not ce or not pe or not ce["close"] or not pe["close"]:
            continue
        und = ce["und"] or pe["und"]
        st = ce["close"] + pe["close"]
        out.append({"date": d.isoformat(), "ce": ce["close"], "pe": pe["close"], "straddle": round(st, 2), "und": und,
                    "iv": implied_vol(st, und, strike, years_to(exp_d, datetime.combine(d, CLOSE))) if und else None})
    return out


def atm_iv_daily(sym: str, exp_d: date, hist: list[tuple[date, dict]]) -> list[dict]:
    """Each session's at-the-money straddle (strike nearest that day's underlying close) and its IV."""
    out = []
    for d, idx in hist:
        opts = fobhav.options_of(idx, sym, exp_d.isoformat())
        both = {k: v for k, v in opts.items() if v.get("ce") and v.get("pe") and v["ce"]["close"] and v["pe"]["close"]}
        if not both:
            continue
        und = next((v["ce"]["und"] for v in both.values() if v["ce"]["und"]), None)
        if not und:
            continue
        k = min(both, key=lambda x: abs(x - und))
        st = both[k]["ce"]["close"] + both[k]["pe"]["close"]
        out.append({"date": d.isoformat(), "strike": k, "und": und, "straddle": round(st, 2),
                    "iv": implied_vol(st, und, k, years_to(exp_d, datetime.combine(d, CLOSE)))})
    return out


def oi_daily(sym: str, exp_d: date, strikes: list[float], hist: list[tuple[date, dict]]) -> dict:
    """Open interest in contracts (shares ÷ lot) per strike and session."""
    dates, ser = [], {k: {"ce": [], "pe": []} for k in strikes}
    for d, idx in hist:
        opts = fobhav.options_of(idx, sym, exp_d.isoformat())
        if not opts:
            continue
        dates.append(d.isoformat())
        for k in strikes:
            o = opts.get(float(k)) or {}
            for side in ("ce", "pe"):
                r = o.get(side)
                ser[k][side].append(round(r["oi"] / r["lot"]) if r and r["oi"] is not None and r["lot"] else None)
    return {"dates": dates, "strikes": {skey(k): v for k, v in ser.items()}}


def warm_history(n: int = 10) -> None:
    """Scheduler task (hourly): once the tools have been used, keep the last ``n`` sessions' files on disk, so a page
    opens without downloading them (one new file a day)."""
    if not (get_settings().data_dir / "optools").exists():
        return
    try:
        fobhav.sessions(n)
    except FetchError as e:
        log.info("bhavcopy warm-up: %s", e)


def _history(n: int) -> list[tuple[date, dict]]:
    (get_settings().data_dir / "optools").mkdir(parents=True, exist_ok=True)   # marks the tools as used
    out = []
    for d in fobhav.sessions(n):
        idx = fobhav.index_for(d)
        if idx is not None:
            out.append((d, idx))
    return out


# ---------------------------------------------------------------------- straddle
def _chart(ident: str) -> list:
    d = nse().get("/api/chart-databyindex?index=" + quote(ident, safe=""), ttl=60 if mh.is_open() else 900,
                  referer=CHART_PAGE)
    return (d or {}).get("grapthData") or []


def _future_expiry(sym: str, exp_d: date) -> date | None:
    got = fobhav.latest()
    if not got:
        return None
    exps = sorted({date.fromisoformat(r["expiry"]) for r in fobhav.futures_of(got[1], sym) if r["expiry"]})
    exps = [e for e in exps if e >= radar.today_ist()] or exps
    later = [e for e in exps if e >= exp_d]
    return (later or exps or [None])[0]


def straddle(sym: str, expiry: str | None = None, strike: float | None = None, days: int = 10) -> dict:
    c = context(sym, expiry)
    s, exp_d = c["symbol"], c["expiry_d"]
    k = float(strike) if strike is not None else c["atm"]
    if k not in c["grid"]:
        raise ToolInputError(f"{k:g} is not a strike of {s} {c['expiry']}.")
    errors: list[str] = []
    fexp = None
    try:
        fexp = _future_expiry(s, exp_d)
    except FetchError as e:
        errors.append(f"futures expiry: {e}")
    try:
        ce = by_minute(_chart(contract_id(s, exp_d, "CE", k)))
        pe = by_minute(_chart(contract_id(s, exp_d, "PE", k)))
        fut = by_minute(_chart(contract_id(s, fexp, "FUT"))) if fexp else {}
    except FetchError as e:
        raise UpstreamError("NSE contract chart: %s" % e) from None
    rows = []
    for m, cp, pp, fp in merge_minutes(ce, pe, fut):
        at = datetime.utcfromtimestamp(m)
        spot = fp * math.exp(-R * years_to(fexp, at)) if fp and fexp else None
        st = cp + pp
        rows.append({"t": m, "ce": cp, "pe": pp, "straddle": round(st, 2), "fut": fp,
                     "spot": round(spot, 2) if spot else None,
                     "iv": implied_vol(st, spot, k, years_to(exp_d, at)) if spot else None})
    session = datetime.utcfromtimestamp(rows[-1]["t"]).date().isoformat() if rows else None
    summary = None
    if rows:
        sts = [r["straddle"] for r in rows]
        summary = {"open": sts[0], "now": sts[-1], "high": max(sts), "low": min(sts), "chg": round(sts[-1] - sts[0], 2),
                   "chg_pct": round((sts[-1] / sts[0] - 1) * 100, 2) if sts[0] else None,
                   "iv_open": rows[0]["iv"], "iv_now": rows[-1]["iv"]}
    daily: list[dict] = []
    try:
        daily = straddle_daily(s, exp_d, k, _history(days))
    except FetchError as e:
        errors.append(f"daily history: {e}")
    lot, lot_src = lot_of(s)
    return {"symbol": s, "expiry": c["expiry"], "expiries": c["expiries"], "dte": c["dte"], "strike": k, "atm": c["atm"],
            "strikes": near_strikes(c["strikes"], c["atm"], 15), "spot": c["spot"], "future_expiry": fexp.isoformat() if fexp else None,
            "session": session, "live": mh.is_open(), "minutes": rows, "summary": summary, "daily": daily,
            "nse_atm_iv": c["atm_iv"], "lot": lot, "lot_source": lot_src, "errors": errors,
            "sources": [_src("NSE contract charts (call, put, future)", CHART_PAGE), _src("NSE F&O bhavcopy", fobhav.PAGE)]}


# ---------------------------------------------------------------------- IV
def iv_view(sym: str, expiry: str | None = None, days: int = 10, terms: int = 5) -> dict:
    c = context(sym, expiry)
    s, spot, grid = c["symbol"], c["spot"], c["grid"]
    band = 0.12 if s in radar.INDEX_SYMBOLS else 0.25
    smile = []
    for k in c["strikes"]:
        if abs(k / spot - 1) > band:
            continue
        ce, pe = grid[k]["ce"].get("impliedVolatility") or None, grid[k]["pe"].get("impliedVolatility") or None
        if ce or pe:
            smile.append({"strike": k, "ce_iv": ce, "pe_iv": pe, "otm_iv": (pe if k < spot else ce) or ce or pe})
    term, errors = [], []
    for e in c["expiries"][:terms]:
        try:
            g = grid if e == c["expiry"] else radar.rows_to_grid(radar.chain(s, e, ttl=chain_ttl()))
            ks = sorted(g)
            if not ks:
                continue
            a = radar.pick_strike(ks, spot)
            ivs = [g[a][x].get("impliedVolatility") for x in ("ce", "pe") if g[a][x].get("impliedVolatility")]
            term.append({"expiry": e, "dte": max((radar.parse_expiry(e) - radar.today_ist()).days, 0), "strike": a,
                         "atm_iv": round(sum(ivs) / len(ivs), 2) if ivs else None})
        except FetchError as ex:
            errors.append(f"{e}: {ex}")
    hist: list[dict] = []
    try:
        hist = atm_iv_daily(s, c["expiry_d"], _history(days))
    except FetchError as ex:
        errors.append(f"daily history: {ex}")
    return {"symbol": s, "expiry": c["expiry"], "expiries": c["expiries"], "dte": c["dte"], "spot": spot, "atm": c["atm"],
            "atm_iv": c["atm_iv"], "smile": smile, "term": term, "history": hist, "timestamp": c["timestamp"], "errors": errors,
            "sources": [_src("NSE option chain", CHAIN_PAGE), _src("NSE F&O bhavcopy", fobhav.PAGE)]}


# ---------------------------------------------------------------------- multi-strike OI
_rec_lock = threading.Lock()
REC: dict[str, dict] = {}


def _rec_path(key: str, day: str):
    d = get_settings().data_dir / "optools"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"oi_{key.replace('|', '_').replace('&', 'and')}_{day}.json"


def _rec_get(key: str) -> dict:
    day = mh.session_day().isoformat()
    with _rec_lock:
        st = REC.get(key)
        if st is None or st["day"] != day:
            p = _rec_path(key, day)
            samples = json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
            st = REC[key] = {"day": day, "used": 0.0, "samples": samples}
        return st


def skey(k: float) -> str:
    """One text form for a strike, whether NSE sent 25900 or a query said 25900.0."""
    return f"{float(k):g}"


def snapshot(grid: dict, strikes: list[float]) -> dict[str, list]:
    return {skey(k): [grid[k]["ce"].get("openInterest"), grid[k]["pe"].get("openInterest")] for k in strikes if k in grid}


def record_tick() -> dict:
    """Scheduler task: sample each chain opened in the last 30 minutes, while the market is open."""
    if not mh.is_open():
        return {"skipped": "market closed"}
    now = time.time()
    with _rec_lock:
        keys = sorted((k for k, v in REC.items() if now - v["used"] < REC_IDLE_S), key=lambda k: -REC[k]["used"])[:REC_MAX]
    done = []
    for key in keys:
        sym, exp = key.split("|")
        try:
            c = context(sym, exp)
        except (AppError, FetchError) as e:
            log.info("oi record %s: %s", key, e)
            continue
        st = _rec_get(key)
        st["samples"].append([int(now), snapshot(c["grid"], near_strikes(c["strikes"], c["atm"], 12))])
        _rec_path(key, st["day"]).write_text(json.dumps(st["samples"]), encoding="utf-8")
        done.append(key)
    return {"sampled": done}


def oi_view(sym: str, expiry: str | None = None, strikes: list[float] | None = None, days: int = 10) -> dict:
    c = context(sym, expiry)
    s, grid = c["symbol"], c["grid"]
    wanted = {float(k) for k in strikes or []}
    chosen = [k for k in c["strikes"] if float(k) in wanted][:12] or near_strikes(c["strikes"], c["atm"], 3)
    key = f"{s}|{c['expiry']}"
    st = _rec_get(key)
    st["used"] = time.time()
    live = [{"strike": k, **{f"{side}_{f}": grid[k][side].get(n) for side in ("ce", "pe")
                             for f, n in (("oi", "openInterest"), ("chg", "changeinOpenInterest"), ("ltp", "lastPrice"))}}
            for k in chosen]
    tot = {x: sum((r[x] or 0) for r in live) for x in ("ce_oi", "pe_oi", "ce_chg", "pe_chg")}
    tot["pcr"] = round(tot["pe_oi"] / tot["ce_oi"], 3) if tot["ce_oi"] else None
    intraday = [{"t": ts, "oi": {skey(k): snap.get(skey(k)) for k in chosen}} for ts, snap in st["samples"]]
    errors: list[str] = []
    daily: dict = {"dates": [], "strikes": {}}
    try:
        daily = oi_daily(s, c["expiry_d"], chosen, _history(days))
    except FetchError as e:
        errors.append(f"daily history: {e}")
    return {"symbol": s, "expiry": c["expiry"], "expiries": c["expiries"], "dte": c["dte"], "spot": c["spot"], "atm": c["atm"],
            "strikes": chosen, "all_strikes": near_strikes(c["strikes"], c["atm"], 15), "live": live, "totals": tot,
            "intraday": intraday, "recording": {"every_s": REC_EVERY_S, "market_open": mh.is_open(), "samples": len(intraday)},
            "daily": daily, "timestamp": c["timestamp"], "errors": errors, "unit": "contracts",
            "sources": [_src("NSE option chain", CHAIN_PAGE), _src("NSE F&O bhavcopy", fobhav.PAGE)]}


# ---------------------------------------------------------------------- strategy builder
def evaluate(sym: str, expiry: str | None, legs_in: list[dict], lot: int | None = None) -> dict:
    if not legs_in:
        raise ToolInputError("Add at least one leg.")
    if len(legs_in) > MAX_LEGS:
        raise ToolInputError(f"At most {MAX_LEGS} legs.")
    c = context(sym, expiry)
    grid, spot, t = c["grid"], c["spot"], c["t_years"]
    exch_lot, lot_src = lot_of(c["symbol"])
    L = int(lot) if lot else exch_lot
    if lot:
        lot_src = "entered"
    legs = []
    for i, li in enumerate(legs_in, 1):
        action, typ = str(li.get("action", "")).upper(), str(li.get("type", "")).upper()
        if action not in ("BUY", "SELL") or typ not in ("CE", "PE", "UND"):
            raise ToolInputError(f"Leg {i}: action is BUY or SELL, type is CE, PE or UND.")
        lots = int(li.get("lots") or 1)
        if not 1 <= lots <= 100:
            raise ToolInputError(f"Leg {i}: lots must be 1 to 100.")
        if typ == "UND":
            k, px, iv, src = None, float(li.get("price") or spot), None, "spot"
        else:
            k = float(li.get("strike") or 0)
            if k not in grid:
                raise ToolInputError(f"Leg {i}: {k:g} is not a strike of {c['symbol']} {c['expiry']}.")
            side = grid[k]["ce" if typ == "CE" else "pe"]
            px = float(li["price"]) if li.get("price") else radar.leg(grid, k, typ, action)["price"]
            src = "entered" if li.get("price") else ("ask" if action == "BUY" else "bid")
            iv = side.get("impliedVolatility") or c["atm_iv"]
        legs.append({"action": action, "type": typ, "strike": k, "lots": lots, "qty": lots * L, "price": round(px, 2),
                     "price_from": src, "iv": iv, "oi": None if typ == "UND" else grid[k]["ce" if typ == "CE" else "pe"].get("openInterest")})
    g = {"delta": 0.0, "gamma": 0.0, "theta": 0.0, "vega": 0.0}
    for lg in legs:
        sign = 1 if lg["action"] == "BUY" else -1
        if lg["type"] == "UND":
            g["delta"] += sign * lg["qty"]
            continue
        gl = radar.bs_greeks(spot, lg["strike"], t, lg["iv"], lg["type"])
        for k2 in g:
            g[k2] += sign * lg["qty"] * gl[k2]
    premium = sum((1 if lg["action"] == "SELL" else -1) * lg["qty"] * lg["price"] for lg in legs if lg["type"] != "UND")
    ks = [lg["strike"] for lg in legs if lg["strike"]]
    w = min(max(3 * c["em_frac"], 0.06), 0.5)
    lo, hi = min([spot * (1 - w)] + [k * 0.97 for k in ks]), max([spot * (1 + w)] + [k * 1.03 for k in ks])
    n = 160
    xs = [lo + (hi - lo) * i / n for i in range(n + 1)]
    curve = [{"s": round(x, 2), "expiry": round(payoff(legs, x), 2), "today": round(value_now(legs, x, t), 2)} for x in xs]
    ext = extremes(legs, spot)
    reward_risk = (round(ext["max_profit"] / -ext["max_loss"], 2)
                   if ext["max_profit"] is not None and ext["max_loss"] not in (None, 0) and ext["max_loss"] < 0 else None)
    return {"symbol": c["symbol"], "expiry": c["expiry"], "expiries": c["expiries"], "dte": c["dte"], "spot": spot,
            "atm": c["atm"], "atm_iv": c["atm_iv"], "em_pct": round(c["em_frac"] * 100, 2), "lot": L, "lot_source": lot_src,
            "legs": legs, "premium": round(premium, 2), "premium_kind": "credit" if premium >= 0 else "debit",
            "breakevens": breakevens(legs, spot), **ext, "reward_risk": reward_risk,
            "pop": pop(legs, spot, c["em_frac"]),
            "greeks": {"delta": round(g["delta"], 2), "gamma": round(g["gamma"], 4), "theta": round(g["theta"], 2),
                       "vega": round(g["vega"], 2)},
            "pnl_now": round(value_now(legs, spot, t), 2), "curve": curve, "timestamp": c["timestamp"],
            "notes": ["Margin is not estimated: it needs the exchange's SPAN files.",
                      "Today's curve keeps each leg's implied volatility fixed."],
            "sources": [_src("NSE option chain", CHAIN_PAGE)]}

