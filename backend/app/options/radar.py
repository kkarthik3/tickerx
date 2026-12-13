"""Options Strategy Radar (options-strategy-radar ``app.py``): NSE option chain, market-view detection
(PCR, OI walls, ATM / term IV, trend, RSI, intraday move), 12 strategies with legs from the live chain,
Greeks (Black-Scholes), breakevens, probability of profit and fit ranking, the OI ladder with buildup
labels, and the F&O screener.

The analysis below is the original code, spliced verbatim from ``parse_expiry`` to the end of
``analyze`` (minus ``yahoo_closes``), except the lines marked ``FIX``:
- the second resistance took the *smallest* call OI above the wall (``min``); it is the largest;
- a strike filter that matched nothing (spot beyond the listed strikes) crashed ``pick_strike``;
- the protective put was priced as a bare long put; it is now stock + put (as the covered call is
  stock + call), and both carry ``stock_leg`` so the payoff chart includes the shares.

Platform changes:
- NSE requests go through the platform's cookie-warmed ``nse()`` client on nseindia.com (the
  original used ``www.nseindia.in``, which serves no API) and its shared cache;
- "today" is the IST date; trend history comes from Yahoo through the platform HTTP client;
- SENSEX is refused with an explanation: its options trade on BSE and NSE has no chain for it.
"""
from __future__ import annotations

from urllib.parse import quote

import math
from datetime import date, datetime
from typing import Any

from app.core import market_hours as mh
from app.core.http import http
from app.market_data.nse import nse

INDEX_SYMBOLS = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX", "NIFTYNXT50"}
YAHOO_MAP = {"NIFTY": "^NSEI", "BANKNIFTY": "^NSEBANK", "SENSEX": "^BSESN"}
LOT_FALLBACK = {"NIFTY": 75, "BANKNIFTY": 35, "FINNIFTY": 65, "MIDCPNIFTY": 120,
                "RELIANCE": 500, "HDFCBANK": 550, "INFY": 300, "TCS": 175, "ICICIBANK": 700}
BSE_ONLY = {"SENSEX", "BANKEX"}
# strategies whose payoff includes one lot of the underlying (bought at spot)
STOCK_LEG = {"covered_call": 1, "protective_put": 1}
REFERER = "https://www.nseindia.com/option-chain"
YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/"


class RadarError(RuntimeError):
    pass


def today_ist() -> date:
    return mh.now_ist().date()


def nse_get(path: str, ttl: float = 30) -> Any:
    return nse().get(path, ttl=ttl, referer=REFERER)


def expiries(symbol):
    if symbol in BSE_ONLY:
        raise RadarError("%s options trade on BSE; the radar reads NSE's option chain." % symbol)
    data = nse_get("/api/option-chain-contract-info?symbol=" + quote(symbol, safe=""), ttl=300)  # Phase 12: M&M, GVT&D
    return data.get("expiryDates") or []


def chain(symbol, expiry, ttl=30):  # Phase 13: ttl, so the tools can keep a closed market's chain longer
    kind = "Indices" if symbol in INDEX_SYMBOLS else "equities"
    path = "/api/option-chain-v3?type=%s&symbol=%s" % (kind, quote(symbol, safe=""))
    if expiry:
        path += "&expiry=" + expiry
    return nse_get(path, ttl=ttl).get("records", {})


def yahoo_closes(symbol):
    ys = YAHOO_MAP.get(symbol) or f"{symbol}.NS"
    d = http().get_json(YAHOO + ys, params={"range": "6mo", "interval": "1d"}, ttl=300)
    res = d["chart"]["result"][0]
    closes = [c for c in res["indicators"]["quote"][0]["close"] if c is not None]
    return closes


def parse_expiry(d):
    return datetime.strptime(d, "%d-%b-%Y").date()


def monthly_expiry(dates):
    by_month = {}
    for d in dates:
        dt = parse_expiry(d)
        key = (dt.year, dt.month)
        by_month[key] = max(by_month.get(key, dt), dt)
    today = today_ist()
    for m in sorted(by_month.values()):
        if (m - today).days >= 6:
            return m.strftime("%d-%b-%Y")
    return None


def rows_to_grid(rec):
    grid = {}
    for row in rec.get("data") or []:
        k = row.get("strikePrice")
        if k is None:
            continue
        grid[k] = {"ce": row.get("CE") or {}, "pe": row.get("PE") or {}}
    return grid


def ema(vals, n):
    if len(vals) < n:
        return None
    k = 2 / (n + 1)
    e = sum(vals[:n]) / n
    for v in vals[n:]:
        e = v * k + e * (1 - k)
    return e


def rsi(vals, n=14):
    if len(vals) < n + 1:
        return None
    gains = losses = 0.0
    for i in range(1, n + 1):
        d = vals[i] - vals[i - 1]
        gains += max(d, 0)
        losses += max(-d, 0)
    ag, al = gains / n, losses / n
    for i in range(n + 1, len(vals)):
        d = vals[i] - vals[i - 1]
        ag = (ag * (n - 1) + max(d, 0)) / n
        al = (al * (n - 1) + max(-d, 0)) / n
    if al == 0:
        return 100.0
    return 100 - 100 / (1 + ag / al)


def norm_cdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


SQRT2PI = math.sqrt(2 * math.pi)
R_RATE = 0.07


def bs_greeks(spot, strike, t, vol, typ):
    if t <= 0 or vol <= 0 or spot <= 0 or strike <= 0:
        intr = max(spot - strike, 0.0) if typ == "CE" else max(strike - spot, 0.0)
        return {"delta": (1.0 if spot > strike else 0.0) if typ == "CE"
                else (-1.0 if spot < strike else 0.0), "gamma": 0.0, "theta": 0.0,
                "vega": 0.0, "bs_price": intr}
    v = vol / 100.0
    sq = math.sqrt(t)
    d1 = (math.log(spot / strike) + (R_RATE + v * v / 2) * t) / (v * sq)
    d2 = d1 - v * sq
    pdf1 = math.exp(-d1 * d1 / 2) / SQRT2PI
    gamma = pdf1 / (spot * v * sq)
    vega = spot * pdf1 * sq / 100.0
    disc = math.exp(-R_RATE * t)
    if typ == "CE":
        delta = norm_cdf(d1)
        theta = (-spot * pdf1 * v / (2 * sq) - R_RATE * strike * disc * norm_cdf(d2)) / 365
        price = spot * norm_cdf(d1) - strike * disc * norm_cdf(d2)
    else:
        delta = norm_cdf(d1) - 1
        theta = (-spot * pdf1 * v / (2 * sq) + R_RATE * strike * disc * norm_cdf(-d2)) / 365
        price = strike * disc * norm_cdf(-d2) - spot * norm_cdf(-d1)
    return {"delta": delta, "gamma": gamma, "theta": theta, "vega": vega, "bs_price": price}


def build_label(oi, chg, pct):
    if abs(chg) < max(0.02 * oi, 100):
        return "—"
    if chg > 0:
        return "Long Buildup" if pct >= 0 else "Short Buildup"
    return "Short Covering" if pct >= 0 else "Long Unwinding"


def pick_strike(strikes, target, exclude=()):
    cands = [k for k in strikes if k not in exclude] or list(strikes)
    return min(cands, key=lambda s: abs(s - target))


def mid(side):
    b, a = side.get("buyPrice1") or 0, side.get("sellPrice1") or 0
    if b > 0 and a > 0:
        return round((b + a) / 2, 2)
    return round(side.get("lastPrice") or max(b, a), 2)


def ask_px(side):
    return side.get("sellPrice1") or side.get("lastPrice") or mid(side)


def bid_px(side):
    return side.get("buyPrice1") or side.get("lastPrice") or mid(side)


def leg(grid, strike, typ, action):
    side = grid[strike]["ce" if typ == "CE" else "pe"]
    px = ask_px(side) if action == "BUY" else bid_px(side)
    return {"action": action, "type": typ, "strike": strike,
            "price": round(float(px), 2),
            "oi": side.get("openInterest", 0),
            "iv": round(side.get("impliedVolatility", 0), 2)}


def legs_cost(legs):
    return sum(l["price"] * (1 if l["action"] == "SELL" else -1) for l in legs)


def analyze(symbol, expiry=None, lite=False):
    errs = []
    dates = expiries(symbol)
    if not dates:
        raise RuntimeError("No expiry dates returned by NSE")
    near = expiry if expiry in dates else dates[0]
    dte = max((parse_expiry(near) - today_ist()).days, 0)
    t_years = max(dte, 1) / 365.0

    rec = chain(symbol, near)
    grid = rows_to_grid(rec)
    strikes = sorted(grid)
    if not strikes:
        raise RuntimeError("Empty option chain")
    spot = rec.get("underlyingValue")
    if not spot:
        vals = [row.get("CE", {}).get("underlyingValue") or row.get("PE", {}).get("underlyingValue")
                for row in rec.get("data") or []]
        vals = [v for v in vals if v]
        spot = max(vals, key=vals.count) if vals else None
    if not spot:
        raise RuntimeError("Spot price missing from chain")
    s = float(spot)

    term_iv = None
    mo = monthly_expiry(dates)
    if not lite and mo and mo != near:
        try:
            gm = rows_to_grid(chain(symbol, mo))
            ms = sorted(gm)
            atm_m = pick_strike(ms, s)
            term_iv = round((gm[atm_m]["ce"].get("impliedVolatility", 0) +
                             gm[atm_m]["pe"].get("impliedVolatility", 0)) / 2, 2)
        except Exception as e:
            errs.append(f"term structure: {e}")

    tot_ce = sum(g["ce"].get("openInterest", 0) for g in grid.values())
    tot_pe = sum(g["pe"].get("openInterest", 0) for g in grid.values())
    pcr = round(tot_pe / tot_ce, 3) if tot_ce else None
    ch_ce = sum(g["ce"].get("changeinOpenInterest", 0) for g in grid.values())
    ch_pe = sum(g["pe"].get("changeinOpenInterest", 0) for g in grid.values())
    pcr_chg = round(ch_pe / ch_ce, 2) if ch_ce else None

    sup = max(strikes, key=lambda k: grid[k]["pe"].get("openInterest", 0))
    res = max(strikes, key=lambda k: grid[k]["ce"].get("openInterest", 0))
    lower = [k for k in strikes if k < sup]
    upper = [k for k in strikes if k > res]
    sup2 = max(lower, key=lambda k: grid[k]["pe"].get("openInterest", 0)) if lower else None
    res2 = max(upper, key=lambda k: grid[k]["ce"].get("openInterest", 0)) if upper else None  # FIX: was min()

    atm = pick_strike(strikes, s)
    atm_iv = round((grid[atm]["ce"].get("impliedVolatility", 0) +
                    grid[atm]["pe"].get("impliedVolatility", 0)) / 2, 2)
    straddle_ask = float(ask_px(grid[atm]["ce"])) + float(ask_px(grid[atm]["pe"]))
    em_frac = straddle_ask / s if s else 0

    trend = {"available": False}
    if not lite:
        try:
            closes = yahoo_closes(symbol)
            if closes and abs(closes[-1] - s) / max(s, 1) < 0.0015:
                prev_close = closes[-2] if len(closes) > 1 else closes[-1]
                closes_live = closes
            else:
                prev_close = closes[-1] if closes else s
                closes_live = closes + [s]
            trend = {"available": True, "close": round(s, 2),
                     "ema20": round(ema(closes_live, 20), 2), "ema50": round(ema(closes_live, 50), 2),
                     "rsi14": round(rsi(closes_live), 1),
                     "chg1d": round((s / prev_close - 1) * 100, 2)}
        except Exception as e:
            errs.append(f"trend history: {e}")

    # ---------- scores ----------
    dir_score = 0.0
    why = []
    if pcr is not None:
        if pcr >= 1.30: dir_score += 2; why.append(f"PCR {pcr}: put writers dominate (bullish bias)")
        elif pcr >= 1.10: dir_score += 1; why.append(f"PCR {pcr}: mildly bullish positioning")
        elif pcr <= 0.70: dir_score -= 2; why.append(f"PCR {pcr}: call writers dominate (bearish bias)")
        elif pcr <= 0.90: dir_score -= 1; why.append(f"PCR {pcr}: mildly bearish positioning")
    if res > sup:
        pos = (s - sup) / (res - sup)
        if pos > 0.82: dir_score -= 1; why.append(f"spot near {res:,} call-wall resistance")
        elif pos < 0.18: dir_score += 1; why.append(f"spot near {sup:,} put-wall support")
    if trend["available"]:
        px = trend["close"]
        if px > (trend["ema20"] or px + 1) > (trend["ema50"] or px + 1):
            dir_score += 2; why.append("price above 20/50 EMA - uptrend intact")
        elif px < (trend["ema20"] or px - 1) < (trend["ema50"] or px - 1):
            dir_score -= 2; why.append("price below 20/50 EMA - downtrend intact")
        elif px > (trend["ema50"] or px + 1):
            dir_score += 1; why.append("price holding above 50 EMA")
        elif px < (trend["ema50"] or px - 1):
            dir_score -= 1; why.append("price below 50 EMA")
        r = trend["rsi14"]
        if r is not None:
            if r >= 68: dir_score -= 0.5; why.append(f"RSI {r}: overbought, chase risk")
            elif r >= 55: dir_score += 0.5; why.append(f"RSI {r}: positive momentum")
            elif r <= 32: dir_score += 0.5; why.append(f"RSI {r}: oversold, fresh shorts risky")
            elif r <= 45: dir_score -= 0.5; why.append(f"RSI {r}: weak momentum")
        c1d = trend.get("chg1d")
        if c1d is not None:
            if c1d <= -1.0: dir_score -= 1.5; why.append(f"intraday {c1d}%: sharp sell-off today")
            elif c1d <= -0.4: dir_score -= 1.0; why.append(f"intraday {c1d}%: soft today")
            elif c1d >= 1.0: dir_score += 1.5; why.append(f"intraday +{c1d}%: strong buy-back today")
            elif c1d >= 0.4: dir_score += 1.0; why.append(f"intraday +{c1d}%: firm today")

    iv_low = iv_high = False
    if atm_iv:
        iv_low, iv_high = atm_iv < 12.5, atm_iv > 16.5
    vol_score = 0.0
    event = False
    if iv_high:
        vol_score += 1.5; why.append(f"ATM IV {atm_iv}: premiums rich - selling regime")
    if iv_low:
        vol_score -= 1.0; why.append(f"ATM IV {atm_iv}: premiums cheap - selling inefficient")
    if term_iv and atm_iv and atm_iv > term_iv * 1.12:
        event = True; vol_score += 1.5
        why.append(f"weekly IV {atm_iv} vs monthly {term_iv}: expiry/event risk priced in")
    if dte <= 1:
        event = True
        why.append(f"{dte} day(s) to expiry: gamma/IV spike zone")
    if pcr_chg is not None and pcr_chg > 2:
        vol_score += 0.5; why.append("heavy fresh put-OI added today vs calls")

    dir_norm = max(min(dir_score / 4.5, 1.0), -1.0)

    if iv_low and abs(dir_score) <= 1.5:
        view = "volatile"
        view_label = "Cheap options + range - event breakout candidate" if event else "Low IV / neutral - long-vol is inexpensive"
    elif dir_score >= 1.8:
        view, view_label = "bullish", "Bullish"
    elif dir_score <= -1.8:
        view, view_label = "bearish", "Bearish"
    elif iv_high:
        view, view_label = "neutral", "Range-bound with rich premiums"
    elif dir_score > 0.4:
        view, view_label = "bullish", "Mildly bullish"
    elif dir_score < -0.4:
        view, view_label = "bearish", "Mildly bearish"
    else:
        view, view_label = "neutral", "Neutral / mixed signals"

    confidence = (round(min(vol_score / 3.0, 1.0) * 100) if view == "volatile"
                  else round(min(abs(dir_score) / 4.5, 1.0) * 100))

    # ---------- strategy construction ----------
    near_strikes = [k for k in strikes if abs(k - s) <= s * 0.02]
    step = min((b - a for i, a in enumerate(near_strikes) for b in near_strikes[i + 1:]), default=50) or 50
    off = max(step, round(s * 0.0075 / step) * step)
    em_pts = em_frac * s
    wing = max(step, round(em_pts * 0.6 / step) * step)

    strats = []

    def pk(sub, target, exclude=()):  # FIX: a filter that matches no strike falls back to all strikes
        return pick_strike(sub or strikes, target, exclude)

    def z_prob(breakevens, above=False, between=False):
        if em_frac <= 0:
            return None
        z = [math.log(b / s) / em_frac for b in breakevens]
        if between:
            return (norm_cdf(z[1]) - norm_cdf(z[0])) * 100
        if above:
            return (1 - norm_cdf(z[0])) * 100
        return norm_cdf(z[0]) * 100

    def add(key, name, group, legs, kind, why_txt):
        st = {"key": key, "name": name, "group": group, "why": why_txt, "legs": legs}
        g = {"delta": 0.0, "gamma": 0.0, "theta": 0.0, "vega": 0.0}
        for l in legs:
            gl = bs_greeks(s, l["strike"], t_years, l["iv"] or atm_iv, l["type"])
            sign = 1 if l["action"] == "BUY" else -1
            for k2 in g:
                g[k2] += sign * gl[k2]
        st["greeks"] = {"delta": round(g["delta"], 3), "gamma": round(g["gamma"], 5),
                        "theta": round(g["theta"], 2), "vega": round(g["vega"], 2)}
        net = legs_cost(legs)
        if kind == "debit":
            debit = -net
            st.update(unit="DEBIT", net=round(debit, 2), maxLoss=round(debit, 2),
                      maxProfit=None, maxLossNote=None)
            a0 = legs[0]["strike"]
            if key in ("long_call",):
                be = a0 + debit
                st.update(maxProfitNote="Unlimited", breakevens=[round(be, 2)],
                          pop=z_prob([be], above=True))
            elif key == "long_put":
                be = a0 - debit
                st.update(maxProfitNote="Unlimited", breakevens=[round(be, 2)],
                          pop=z_prob([be]))
            elif key == "protective_put":  # FIX: stock + put, as the covered call is stock + call
                be = s + debit
                st.update(maxProfitNote="Unlimited", breakevens=[round(be, 2)],
                          maxLoss=round(max(0.0, s - a0) + debit, 2), pop=z_prob([be], above=True))
            else:  # vertical spread
                a1 = legs[1]["strike"]
                w = abs(a1 - a0)
                if key == "bull_call_spread":
                    be = a0 + debit
                    st.update(maxProfit=round(w - debit, 2), breakevens=[round(be, 2)],
                              pop=z_prob([be], above=True))
                else:  # bear_put_spread
                    be = a0 - debit
                    st.update(maxProfit=round(w - debit, 2), breakevens=[round(be, 2)],
                              pop=z_prob([be]))
        elif kind == "credit":
            credit = net
            st.update(unit="CREDIT", net=round(credit, 2), maxProfit=round(credit, 2),
                      maxLoss=None, maxLossNote="Unlimited" if key != "covered_call" else "Opportunity cost only")
            if key == "covered_call":
                sk = legs[0]["strike"]
                st.update(breakevens=[round(s - credit, 2)],
                          maxProfit=round(credit + max(0, sk - s), 2),
                          pop=z_prob([sk], above=False))
            else:  # short strangle / straddle
                lows = sorted(l["strike"] for l in legs)
                bd, bu = lows[0], lows[-1]
                be1, be2 = bd - credit, bu + credit
                st.update(breakevens=[round(be1, 2), round(be2, 2)],
                          pop=z_prob([be1, be2], between=True))
        elif kind == "credit_vertical":  # bear call spread
            credit = net
            w = abs(legs[1]["strike"] - legs[0]["strike"])
            be = legs[0]["strike"] + credit
            st.update(unit="CREDIT", net=round(credit, 2), maxProfit=round(credit, 2),
                      maxLoss=round(w - credit, 2), maxLossNote=None,
                      breakevens=[round(be, 2)], pop=z_prob([be]))
        elif kind == "iron":
            credit = net
            w_dn = legs[1]["strike"] - legs[0]["strike"]
            w_up = legs[3]["strike"] - legs[2]["strike"]
            be1 = legs[1]["strike"] - credit
            be2 = legs[2]["strike"] + credit
            st.update(unit="CREDIT", net=round(credit, 2), maxProfit=round(credit, 2),
                      maxLoss=round(max(w_dn, w_up) - credit, 2),
                      breakevens=[round(be1, 2), round(be2, 2)],
                      pop=z_prob([be1, be2], between=True))
        elif kind == "butterfly":
            credit = net
            be1, be2 = atm - credit, atm + credit
            st.update(unit="CREDIT", net=round(credit, 2), maxProfit=round(credit, 2),
                      maxLoss=round(off - credit, 2),
                      breakevens=[round(be1, 2), round(be2, 2)],
                      pop=z_prob([be1, be2], between=True))
        elif kind == "long_vol":
            debit = -net
            lo = min(l["strike"] for l in legs)
            hi = max(l["strike"] for l in legs)
            be1, be2 = lo - debit, hi + debit
            st.update(unit="DEBIT", net=round(debit, 2), maxLoss=round(debit, 2),
                      maxProfit=None, maxProfitNote="Unlimited both sides",
                      breakevens=[round(be1, 2), round(be2, 2)])
            if em_frac > 0:
                zp = 1 - norm_cdf(math.log(be2 / s) / em_frac)
                st["pop"] = min(100, zp * 2 * 100)
        if st.get("pop") is not None:
            st["pop"] = max(0, min(100, round(st["pop"])))
        strats.append(st)

    # bullish
    c1 = pk(strikes, s)
    c2 = pk(strikes, c1 + off, exclude={c1})
    add("bull_call_spread", "Bull Call Spread", "bullish",
        [leg(grid, c1, "CE", "BUY"), leg(grid, c2, "CE", "SELL")], "debit",
        "Capped-risk uptrend play: buy near-ATM CE, sell OTM CE. Sold leg cuts IV cost vs naked call")
    add("long_call", "Long Call", "bullish",
        [leg(grid, atm, "CE", "BUY")], "debit",
        ("Unlimited upside on a strong thrust; IV is low so premium is cheap" if iv_low else
         "Full theta/IV burden - only for a sharp directional thrust, exit on spikes"))
    add("covered_call", "Covered Call", "bullish",
        [leg(grid, pk([k for k in strikes if k >= s + off], s + off), "CE", "SELL")], "credit",
        "Income while bullish: sell 0.75% OTM CE against cash-market holdings; caps upside at sold strike")
    # bearish
    p1 = pk(strikes, s)
    p2 = pk(strikes, p1 - off, exclude={p1})
    add("bear_put_spread", "Bear Put Spread", "bearish",
        [leg(grid, p1, "PE", "BUY"), leg(grid, p2, "PE", "SELL")], "debit",
        "Defined-risk downside: buy near-ATM PE, sell lower OTM PE to reduce premium paid")
    q1 = pk([k for k in strikes if k > s], s + wing)
    q2 = pk([k for k in strikes if k > q1], q1 + off)
    add("bear_call_spread", "Bear Call Spread", "bearish",
        [leg(grid, q1, "CE", "SELL"), leg(grid, q2, "CE", "BUY")], "credit_vertical",
        "Weekly credit near the call wall: sell OTM CE, buy further CE to cap risk. Wins if resistance holds")
    add("protective_put", "Protective Put", "bearish",
        [leg(grid, pk([k for k in strikes if k < s], s - wing), "PE", "BUY")], "debit",
        "Insurance for long positions below put-wall support; caps drawdown for known premium")
    # neutral
    n_pe = pk([k for k in strikes if k <= s], s - wing)
    n_pe_w = pk([k for k in strikes if k < n_pe], n_pe - off)
    n_ce = pk([k for k in strikes if k >= s], s + wing)
    n_ce_w = pk([k for k in strikes if k > n_ce], n_ce + off)
    add("iron_condor", "Iron Condor", "neutral",
        [leg(grid, n_pe_w, "PE", "BUY"), leg(grid, n_pe, "PE", "SELL"),
         leg(grid, n_ce, "CE", "SELL"), leg(grid, n_ce_w, "CE", "BUY")], "iron",
        f"Rent the {n_pe:,}-{n_ce:,} OI range; wings cap loss. Classic when IV is rich and trend is flat")
    add("short_strangle", "Short Strangle", "neutral",
        [leg(grid, n_pe, "PE", "SELL"), leg(grid, n_ce, "CE", "SELL")], "credit",
        "Max credit, but UNDEFINED risk both sides - use hard SL / hedge mentally before selling naked")
    add("iron_butterfly", "Iron Butterfly", "neutral",
        [leg(grid, pk([k for k in strikes if k < atm], atm - off), "PE", "BUY"),
         leg(grid, atm, "PE", "SELL"), leg(grid, atm, "CE", "SELL"),
         leg(grid, pk([k for k in strikes if k > atm], atm + off), "CE", "BUY")], "butterfly",
        "Densest credit around ATM when IV spikes; narrow profit zone, defined risk")
    add("short_straddle", "Short Straddle", "neutral",
        [leg(grid, atm, "CE", "SELL"), leg(grid, atm, "PE", "SELL")], "credit",
        "Highest credit of all - and highest risk. Pros only, with strict stop discipline")
    # volatile
    add("long_straddle", "Long Straddle", "volatile",
        [leg(grid, atm, "CE", "BUY"), leg(grid, atm, "PE", "BUY")], "long_vol",
        "Own the event: profit if spot exits ATM +/- premium zone. Best bought when IV is low before an event")
    add("long_strangle", "Long Strangle", "volatile",
        [leg(grid, pk([k for k in strikes if k < s], s - wing), "PE", "BUY"),
         leg(grid, pk([k for k in strikes if k > s], s + wing), "CE", "BUY")], "long_vol",
        "Cheaper than straddle: OTM both sides needs a bigger move but commits less capital")

    sellable = bool(atm_iv and atm_iv >= 13.5)
    order = {"recommended": 0, "viable": 1, "caution": 2, "avoid": 3}
    grp_order = ["bullish", "bearish", "neutral", "volatile"]
    primary = view
    secondary = "neutral" if view in ("bullish", "bearish") else primary

    def suit(st):
        k = st["key"]
        if st["group"] == primary:
            if k in ("short_straddle", "short_strangle") and not sellable:
                return "caution", "IV too thin for naked selling"
            if k in ("long_call", "long_straddle") and iv_high:
                return "caution", "Buying expensive IV - prefer spreads"
            return "recommended", f"Direct fit for the {view_label.lower()} read"
        if st["group"] == secondary:
            return "viable", "Premium-selling backup if direction stalls"
        opposite = {"bullish": "bearish", "bearish": "bullish"}.get(view)
        if opposite and st["group"] == opposite:
            return "avoid", "Contrarian to current market read"
        if view == "volatile" and st["group"] == "neutral":
            return "avoid", "Selling premium into an expected expansion"
        return "viable", "Hedge / secondary fit"

    for st in strats:
        tag, note = suit(st)
        st["fit"], st["fit_note"] = tag, note
    strats.sort(key=lambda x: (order[x["fit"]],
                               0 if x["group"] == primary else
                               1 if x["group"] == secondary else 2))

    oi_view = []
    for k in [x for x in strikes if abs(x - s) <= s * 0.022][:31]:
        ce, pe = grid[k]["ce"], grid[k]["pe"]
        oi_view.append({"strike": k,
                        "ce_oi": ce.get("openInterest", 0),
                        "pe_oi": pe.get("openInterest", 0),
                        "ce_chg": ce.get("changeinOpenInterest", 0),
                        "pe_chg": pe.get("changeinOpenInterest", 0),
                        "ce_pct": round(ce.get("PChange", 0) or 0, 1),
                        "pe_pct": round(pe.get("PChange", 0) or 0, 1),
                        "ce_lab": build_label(ce.get("openInterest", 0),
                                              ce.get("changeinOpenInterest", 0),
                                              ce.get("PChange", 0) or 0),
                        "pe_lab": build_label(pe.get("openInterest", 0),
                                              pe.get("changeinOpenInterest", 0),
                                              pe.get("PChange", 0) or 0)})

    return {
        "symbol": symbol, "spot": round(s, 2), "expiry": near, "dte": dte,
        "expiry_dates": dates[:12],
        "timestamp": rec.get("timestamp"),
        "pcr": pcr, "pcr_chg": pcr_chg, "tot_ce_oi": tot_ce, "tot_pe_oi": tot_pe,
        "support": sup, "support2": sup2, "resistance": res, "resistance2": res2,
        "atm": atm, "atm_iv": atm_iv, "term_iv": term_iv,
        "straddle_pts": round(straddle_ask, 2), "em_pct": round(em_frac * 100, 2),
        "trend": trend, "view": view, "view_label": view_label,
        "dir_score": round(dir_score, 2), "dir_norm": round(dir_norm, 3),
        "vol_score": round(vol_score, 2), "event": event,
        "confidence": confidence, "reasons": why,
        "lot": LOT_FALLBACK.get(symbol, 75), "lot_source": "radar fallback table" if symbol in LOT_FALLBACK else "default 75 (check your broker)",
        "step": step, "stock_leg": STOCK_LEG,
        "strategies": strats, "oi_view": oi_view, "errors": errs,
        "all_prices": [[k, mid(grid[k]["ce"]), mid(grid[k]["pe"])] for k in strikes],
    }
