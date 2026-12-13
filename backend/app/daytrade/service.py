"""dalal-street-dashboard ``server.py`` day-trade code: ``DEFAULT_CONFIG`` (risk part), ``api_config``
validation, ``clock``, ``api_orb``, ``today_log``, ``api_daytrade_plan`` and ``api_daytrade_log``, on
top of the ported dalal ``analytics`` (``opening_range``, ``plan_trade``, ``size_trade``,
``risk_check``, ``charges``) and ``prices`` modules.

Changes from the original, each for a platform reason:
- Risk settings are per user (settings scope ``risk``); dalal had one ``config.json``.
- The trade log is a per-user table (``day_trades``); dalal had one ``state/day_trades.json``.
- The ORB scan defaults to the user's watchlists (dalal: ``watchlist.txt``).
- Cash for sizing is the budget: dalal read cash from its portfolio file, and the portfolio arrives in
  Phase 7.
- The market clock is the platform's (NSE holiday list); the shape returned is dalal's.
- The ticket's quote comes from NSE, then the platform's active data provider (dalal: NSE, then Kite).
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import market_hours as mh
from app.core import settings_store
from app.db.domain_models import DayTrade
from app.market_data import watchlists
from app.market_data.nse import nse
from app.research import analytics as A
from app.research import prices
from app.research.stock import POOL, UserError, hhmm, num, price_args, provider_quote, resolve, safe, sym

SCOPE = "risk"
# dalal DEFAULT_CONFIG, the risk keys
DEFAULTS: dict[str, Any] = {
    "budget": 500000, "cash_buffer_pct": 10, "max_position_pct": 15, "max_order_value": 100000,
    "max_loss_per_trade": 1000, "max_daily_loss": 3000, "max_trades_per_day": 3, "min_reward_risk": 1.5,
    "no_entries_before": "09:30", "no_entries_after": "14:45", "flat_by": "15:10",
    "allow_leverage": False, "blocked": [],
}
# dalal api_config: field -> (low, high)
SPEC = {"budget": (0, 1e10), "cash_buffer_pct": (0, 90), "max_position_pct": (1, 100),
        "max_order_value": (0, 1e10), "max_loss_per_trade": (0, 1e8), "max_daily_loss": (0, 1e9),
        "max_trades_per_day": (0, 50), "min_reward_risk": (0, 10)}
TIMES = ("no_entries_before", "no_entries_after", "flat_by")
NOTE = "The platform does not place orders. Copy this into your broker yourself if you choose to trade."


# ---------------------------------------------------------------------- risk settings (dalal api_config)
def config(db: Session, user_id: int) -> dict:
    """dalal defaults, then any organisation-wide values an admin set (``PUT /settings/risk``), then the
    user's own."""
    out = dict(DEFAULTS)
    for uid in (None, user_id):
        saved = settings_store.scope_values(db, SCOPE, user_id=uid)
        out.update({k: v for k, v in saved.items() if k in DEFAULTS})
    return out


def validate(fields: dict) -> dict:
    """dalal's rules: numbers within range, trades per day whole, HH:MM times, a blocked symbol list."""
    out: dict[str, Any] = {}
    for k, v in (fields or {}).items():
        if k in SPEC:
            out[k] = num(v, k.replace("_", " "), *SPEC[k])
            if k == "max_trades_per_day":
                out[k] = int(out[k])
        elif k in TIMES:
            out[k] = hhmm(v, k.replace("_", " "))
        elif k == "allow_leverage":
            out[k] = bool(v)
        elif k == "blocked":
            items = v if isinstance(v, list) else str(v or "").replace(",", " ").split()
            out[k] = list(dict.fromkeys(sym(x) for x in items if str(x).strip()))
        else:
            raise UserError("Unknown risk setting: %s" % k)
    return out


def save_config(db: Session, user_id: int, fields: dict) -> dict:
    clean = validate(fields)
    cfg = {**config(db, user_id), **clean}
    if cfg["no_entries_before"] > cfg["no_entries_after"]:
        raise UserError("No entries before must be earlier than no entries after.")
    for k, v in clean.items():
        settings_store.set_value(db, SCOPE, k, v, user_id=user_id)
    return cfg


# ---------------------------------------------------------------------- clock (dalal shape)
def clock() -> dict:
    n = mh.now_ist()
    hm = n.strftime("%H:%M")
    day = n.date()
    trading = mh.is_trading_day(day)
    is_open = trading and "09:15" <= hm < "15:30"
    nxt = day if (trading and hm < "09:15") else mh.next_trading_day(day)
    return {"now_ist": n.strftime("%Y-%m-%d %H:%M"), "hm": hm, "open": is_open,
            "pre_open": trading and "09:00" <= hm < "09:15", "trading_day": trading,
            "holiday": mh.holidays().get(day.isoformat()),
            "next_open": None if is_open else nxt.strftime("%a %d %b") + " 09:15 IST"}


# ---------------------------------------------------------------------- ORB scan (dalal api_orb)
def default_symbols(db: Session, user_id: int) -> list[str]:
    out: list[str] = []
    for w in watchlists.list_for(db, user_id):
        out += [s for s in w["symbols"] if s not in watchlists.INDEX_SYMBOLS]
    return list(dict.fromkeys(out))


def orb_one(s: str, minutes: int) -> dict:
    ysym, ex = price_args(resolve(s))
    d = prices.intraday(ysym, "5m", "1d", ex)
    ses = prices.sessions(d["bars"])
    if not ses:
        raise ValueError("no bars today")
    day = sorted(ses)[-1]
    o = A.opening_range(ses[day], minutes)
    if not o:
        raise ValueError("opening range not complete yet")
    o.update({"symbol": s, "session": day, "source": d["source"]})
    return o


def orb(symbols: list[str], minutes: Any) -> dict:
    syms = [sym(x) for x in symbols]
    m = int(num(minutes, "Opening range minutes", 5, 60))
    out, errs = [], []
    for s, f in {s: POOL.submit(safe, orb_one, s, m) for s in syms[:60]}.items():
        v, e = f.result()
        if v:
            out.append(v)
        else:
            errs.append("%s: %s" % (s, e))
    out.sort(key=lambda r: (not r["triggered"], -(r["last"] / r["or_high"] if r["or_high"] else 0)))
    return {"rows": out, "errors": errs, "clock": clock(), "minutes": m}


# ---------------------------------------------------------------------- day log (dalal today_log / api_daytrade_log)
def today_log(db: Session, user_id: int) -> list[dict]:
    d = mh.now_ist().strftime("%Y-%m-%d")
    rows = db.scalars(select(DayTrade).where(DayTrade.user_id == user_id, DayTrade.date == d).order_by(DayTrade.id))
    return [{"id": r.id, "date": r.date, "time": r.time, "symbol": r.symbol, "qty": r.qty, "entry": r.entry,
             "max_loss": r.max_loss} for r in rows]


def log_add(db: Session, user_id: int, body: dict) -> dict:
    n = mh.now_ist()
    t = DayTrade(user_id=user_id, date=n.strftime("%Y-%m-%d"), time=n.strftime("%H:%M"),
                 symbol=sym(body.get("symbol")), qty=num(body.get("qty"), "Qty", 1, 1e7),
                 entry=num(body.get("entry"), "Entry", 0.05, 1e7),
                 max_loss=num(body.get("max_loss"), "Max loss", 0, 1e9))
    db.add(t)
    db.flush()
    return {"id": t.id, "symbol": t.symbol}


def log_delete(db: Session, user_id: int, trade_id: int) -> bool:
    t = db.get(DayTrade, trade_id)
    if not t or t.user_id != user_id:
        return False
    db.delete(t)
    return True


# ---------------------------------------------------------------------- plan (dalal api_daytrade_plan)
def plan(db: Session, user_id: int, body: dict) -> dict:
    s = sym(body.get("symbol"))
    cfg = config(db, user_id)
    entry = num(body.get("entry"), "Entry", 0.05, 1e7)
    rule = body.get("stop_rule", "pct")
    if rule == "pct":
        stop = entry * (1 - num(body.get("stop_value", 1), "Stop %", 0.1, 20) / 100)
    elif rule == "price":
        stop = num(body.get("stop_value"), "Stop price", 0.05, 1e7)
    elif rule in ("or_low", "or_mid"):
        stop = num(body.get(rule), "Opening range level", 0.05, 1e7)
    else:
        raise UserError("Unknown stop rule.")
    try:
        p = A.plan_trade(entry, stop, num(body.get("target_r", 2), "Target R", 0.5, 10))
    except ValueError as e:
        raise UserError(str(e)) from None
    p["symbol"] = s
    cash = cfg["budget"]  # dalal: portfolio cash or budget; the portfolio arrives in Phase 7
    product = "MIS" if body.get("product", "MIS") == "MIS" else "CNC"
    sized = A.size_trade(p, cfg, min(cash, cfg["budget"]), product)
    ck = clock()
    risk = A.risk_check(p, sized, cfg, today_log(db, user_id), ck["hm"], ck["open"])
    ysym, ex = price_args(resolve(s))
    exch = "BSE" if ex == "BSE" else "NSE"
    q = None
    if exch == "NSE":
        q, _ = safe(nse().quote, ysym)
    if not q:
        q = provider_quote(s)
    if q and q.get("circuit_high") and p["target"] > q["circuit_high"]:
        risk["checks"].append({"ok": False, "rule": "Target inside today's price band",
                               "detail": "target %.2f is above the upper circuit %.2f" % (p["target"], q["circuit_high"])})
        risk["pass"] = False
    ticket = {"exchange": exch, "tradingsymbol": ysym, "transaction_type": "BUY", "quantity": sized["qty"],
              "product": product, "order_type": "LIMIT", "price": p["entry"], "validity": "DAY",
              "then": {"stop_loss_SL-M_trigger": p["stop"], "target_LIMIT": p["target"],
                       "square_off_by": cfg["flat_by"] + " IST"}}
    return {"plan": p, "sized": sized, "risk": risk, "ticket": ticket, "quote": q, "clock": ck, "note": NOTE}
