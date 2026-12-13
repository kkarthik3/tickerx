"""Options paper positions (options-strategy-radar ``track``, ``closePos`` and ``renderPos``), per user.

The radar kept tracked strategies in the browser's localStorage and showed live P&L only for the symbol and
expiry currently on screen. Here they are kept on the server, and every open position is priced from the
radar's own option-chain read (60-second cache), one read per symbol and expiry.

Tracking takes the strategy from the radar's result for that symbol and expiry, not from the browser, so the
entry prices are the radar's (mid prices from NSE's chain) at the moment of tracking. P&L per leg is the
radar's: BUY → now − entry, SELL → entry − now, times the lot. Covered call and protective put also count
their stock leg (spot now − spot at entry), which the radar's payoff includes since the Phase 5 fix.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.errors import AppError, NotFound
from app.db.base import utcnow
from app.db.domain_models import PaperPosition
from app.db.models import User
from app.options import radar
from app.options import service as options

MAX_OPEN = 50


class PaperError(AppError):
    status, code = 400, "validation_error"


def price_of(d: dict, strike: float, typ: str) -> float | None:
    """radar ``priceOf``: the strike's mid price from ``all_prices`` ([strike, ce, pe])."""
    r = next((x for x in d.get("all_prices") or [] if x[0] == strike), None)
    if not r:
        return None
    return r[1] if typ == "CE" else r[2]


def pnl(p: dict, d: dict | None) -> float | None:
    """radar ``renderPos``: per-unit leg P&L summed, times the lot; ``None`` when a leg has no price."""
    if not d or d.get("symbol") != p["symbol"] or d.get("expiry") != p["expiry"]:
        return None
    v = 0.0
    for leg in p["legs"]:
        cur = price_of(d, leg["strike"], leg["type"])
        if cur is None:
            return None
        v += (cur - leg["price"]) if leg["action"] == "BUY" else (leg["price"] - cur)
    if p.get("stock_leg") and d.get("spot") is not None:
        v += d["spot"] - p["spot"]
    return round(v * p["lot"], 2)


def _view(p: PaperPosition) -> dict:
    return {"id": p.id, "symbol": p.symbol, "expiry": p.expiry, "key": p.key, "name": p.name, "unit": p.unit,
            "net": p.net, "lot": p.lot, "legs": p.legs, "spot": p.spot, "stock_leg": p.stock_leg,
            "status": p.status, "close_pnl": p.close_pnl, "entry_value": round(p.net * p.lot, 2),
            "opened_at": p.opened_at.isoformat() if p.opened_at else None,
            "closed_at": p.closed_at.isoformat() if p.closed_at else None}


def _chain(symbol: str, expiry: str, cache: dict) -> tuple[dict | None, str | None]:
    k = (symbol, expiry)
    if k not in cache:
        try:
            cache[k] = (options.analyze(symbol, expiry), None)
        except AppError as e:
            cache[k] = (None, str(e)[:200])
    return cache[k]


def listing(db: Session, user_id: int, priced: bool = True) -> dict:
    rows = db.scalars(select(PaperPosition).where(PaperPosition.user_id == user_id)
                      .order_by(PaperPosition.opened_at.desc())).all()
    cache: dict = {}
    open_, closed = [], []
    total = 0.0
    for r in rows:
        v = _view(r)
        if r.status == "open":
            if priced:
                d, err = _chain(r.symbol, r.expiry, cache)
                v["pnl"] = pnl(v, d)
                v["spot_now"] = d.get("spot") if d else None
                v["note"] = err if err else (None if v["pnl"] is not None else
                                            "no price for a leg (expired, or the strike left NSE's chain)")
                total += v["pnl"] or 0
            open_.append(v)
        else:
            closed.append(v)
    priced_from = next((d["source"] for d, _ in cache.values() if d and d.get("source")), None)
    return {"open": open_, "closed": closed, "open_pnl": round(total, 2),
            "closed_pnl": round(sum(c["close_pnl"] or 0 for c in closed), 2),
            "source": priced_from}  # D19: where the live prices came from (NSE option chain, fetch time)


def track(db: Session, user: User, symbol: str, expiry: str | None, key: str, lot: int | None) -> dict:
    n_open = len(db.scalars(select(PaperPosition.id).where(PaperPosition.user_id == user.id,
                                                           PaperPosition.status == "open")).all())
    if n_open >= MAX_OPEN:
        raise PaperError(f"At most {MAX_OPEN} open paper positions.")
    d = options.analyze(symbol, expiry)
    st = next((s for s in d.get("strategies") or [] if s.get("key") == key), None)
    if st is None:
        raise NotFound(f"The radar has no strategy '{key}' for {d['symbol']} {d['expiry']}.")
    lot = int(lot or d.get("lot") or 75)
    if not 1 <= lot <= 100000:
        raise PaperError("Lot size must be between 1 and 100000.")
    legs = [{"action": l["action"], "strike": l["strike"], "type": l["type"], "price": l["price"]}
            for l in st["legs"]]
    p = PaperPosition(user_id=user.id, symbol=d["symbol"], expiry=d["expiry"], key=key, name=st["name"],
                      unit=st["unit"], net=st["net"], lot=lot, legs=legs, spot=d["spot"],
                      stock_leg=key in radar.STOCK_LEG, status="open")
    db.add(p)
    db.flush()
    audit(db, user, "paper.track", target=f"{d['symbol']} {d['expiry']}", strategy=st["name"], lot=lot)
    return _view(p)


def _own(db: Session, user: User, pid: int) -> PaperPosition:
    p = db.get(PaperPosition, pid)
    if p is None or p.user_id != user.id:
        raise NotFound("No such paper position.")
    return p


def close(db: Session, user: User, pid: int) -> dict:
    """The radar's ✕ deleted the position; here it is closed at the current P&L and kept."""
    p = _own(db, user, pid)
    if p.status != "open":
        raise PaperError("This position is already closed.")
    d, _ = _chain(p.symbol, p.expiry, {})
    p.close_pnl = pnl(_view(p), d)
    p.status, p.closed_at = "closed", utcnow()
    audit(db, user, "paper.close", target=f"{p.symbol} {p.expiry}", strategy=p.name, pnl=p.close_pnl)
    return _view(p)


def remove(db: Session, user: User, pid: int) -> dict[str, Any]:
    p = _own(db, user, pid)
    db.delete(p)
    audit(db, user, "paper.delete", target=f"{p.symbol} {p.expiry}", strategy=p.name)
    return {"ok": True}
