"""Holdings with signals (dalal-street-dashboard ``api_portfolio``, ``api_portfolio_save``, ``require_edits``,
``api_kite_peek`` and ``api_kite_import``), per user.

dalal kept one ``portfolio.json`` and an "Allow portfolio edits" switch in its config; here each user has
their own portfolio and switch (tables ``portfolios`` and ``holdings``). As in dalal, the switch guards only
the copy kept here: no broker account is ever changed.

Signals are dalal's ``holding_signal`` (copied in Phase 4 to ``app.research.analytics``) on dalal's
``analyse_symbol`` (``app.research.stock``), with the user's position cap from their Day Trade risk settings
(dalal kept ``max_position_pct`` in the same config).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core import aio
from app.core.audit import audit
from app.core.errors import AppError
from app.db.base import session_scope, utcnow
from app.db.domain_models import Holding, Portfolio
from app.db.models import User
from app.research import analytics as A
from app.research import stock
from app.research.stock import UserError, num, sym

MAX_POSITIONS = 150   # dalal capped the watchlist at 150; a portfolio gets the same bound
WORK = ThreadPoolExecutor(max_workers=4, thread_name_prefix="portfolio")
LOCKED = ("Portfolio changes are locked. Turn on 'Allow portfolio edits' first. "
          "(This only changes the copy kept here; your broker account is never touched.)")


class Locked(AppError):
    status, code = 409, "portfolio_locked"


def _row(db: Session, user_id: int) -> Portfolio:
    pf = db.get(Portfolio, user_id)
    if pf is None:
        pf = Portfolio(user_id=user_id, cash=0, source="manual", edits_allowed=False)
        db.add(pf)
        db.flush()
    return pf


def get(db: Session, user_id: int) -> dict:
    pf = db.get(Portfolio, user_id)
    rows = db.scalars(select(Holding).where(Holding.user_id == user_id).order_by(Holding.position, Holding.id)).all()
    return {"cash": pf.cash if pf else 0, "source": pf.source if pf else None,
            "updated_at": pf.updated_at.isoformat() if pf and pf.updated_at else None,
            "edits_allowed": bool(pf and pf.edits_allowed),
            "positions": [{"symbol": h.symbol, "qty": h.qty, "avg": h.avg} for h in rows]}


def set_lock(db: Session, user: User, allowed: bool) -> dict:
    pf = _row(db, user.id)
    pf.edits_allowed = bool(allowed)
    audit(db, user, "portfolio.edits_allowed", value=bool(allowed))
    return get(db, user.id)


def require_edits(db: Session, user_id: int) -> None:
    pf = db.get(Portfolio, user_id)
    if not pf or not pf.edits_allowed:
        raise Locked(LOCKED)


def clean_positions(positions: list[dict]) -> list[dict]:
    """dalal ``api_portfolio_save``: blank rows skipped, symbols checked, quantity 0–1e9 and average 0–1e8;
    rows with no quantity dropped. A symbol entered twice keeps its last row."""
    rows: dict[str, dict] = {}
    for r in positions:
        if not str(r.get("symbol") or "").strip():
            continue
        s = sym(r["symbol"])
        q = num(r.get("qty"), "Quantity for " + s, 0, 1e9)
        a = num(r.get("avg"), "Average price for " + s, 0, 1e8)
        if q > 0:
            rows.pop(s, None)
            rows[s] = {"symbol": s, "qty": q, "avg": a}
    if len(rows) > MAX_POSITIONS:
        raise UserError(f"At most {MAX_POSITIONS} positions.")
    return list(rows.values())


def _replace(db: Session, user_id: int, rows: list[dict], cash: float, source: str) -> None:
    db.execute(delete(Holding).where(Holding.user_id == user_id))
    for i, r in enumerate(rows):
        db.add(Holding(user_id=user_id, symbol=r["symbol"], qty=r["qty"], avg=r["avg"], position=i))
    pf = _row(db, user_id)
    pf.cash, pf.source, pf.updated_at = cash, source, utcnow()


def save(db: Session, user: User, positions: list[dict], cash: Any) -> dict:
    require_edits(db, user.id)
    rows = clean_positions(positions)
    c = num(cash or 0, "Cash", 0, 1e11)
    _replace(db, user.id, rows, c, "manual")
    audit(db, user, "portfolio.saved", positions=len(rows))
    return get(db, user.id)


# ---------------------------------------------------------------------- quotes (dalal get_quotes)
def quotes(symbols: list[str]) -> tuple[dict[str, dict], list[str]]:
    """The active data provider first, then NSE's own quote for what it could not price (dalal: Kite →
    NSE → Yahoo; the platform's provider chain covers the broker and Yahoo)."""
    from app.market_data.nse import nse
    from app.market_data.registry import REGISTRY
    out: dict[str, dict] = {}
    errs: list[str] = []
    if not symbols:
        return out, errs
    try:
        prov = REGISTRY.get()
        got = aio.run(prov.quotes(list(symbols)), timeout=30)
    except Exception as e:  # noqa: BLE001 - reported, the NSE fallback still runs
        got = {}
        errs.append(f"quotes: {str(e)[:120]}")
    for s, q in got.items():
        if q and q.ltp:
            out[s] = {"symbol": s, "price": q.ltp, "prev_close": q.prev_close,
                      "change_pct": round((q.ltp / q.prev_close - 1) * 100, 2) if q.prev_close else None,
                      "source": {"name": q.source or "data provider"}, "delayed": q.mode != "live"}
    for s in symbols:
        if s in out or s.startswith("BSE:"):
            continue
        q, e = stock.safe(nse().quote, s)
        if q and q.get("price"):
            out[s] = q
        elif e:
            errs.append(f"{s}: {e}")
    missing = [s for s in symbols if s not in out]
    if missing:
        errs.append("No price for " + ", ".join(missing[:20]))
    return out, errs


def risk_config(user_id: int) -> dict:
    from app.daytrade import service as dt
    with session_scope() as db:
        return dt.config(db, user_id)


def analyse(user_id: int, deep: bool = False, job: Any = None) -> dict:
    """dalal ``api_portfolio``: value, weight, today's change and cap bucket per holding; with ``deep``, each
    stock's technicals, rule score and dalal's holding signal (action, reasons, review-below level)."""
    with session_scope() as db:
        pf = get(db, user_id)
    if not pf["positions"]:
        return {"portfolio": pf, "rows": [], "errors": [], "total": 0}
    syms = [p["symbol"] for p in pf["positions"]]
    qs, errs = quotes(syms)
    total = sum((qs.get(p["symbol"], {}).get("price") or p["avg"]) * p["qty"] for p in pf["positions"])
    analyses: dict[str, dict] = {}
    if deep:
        futs = {s: WORK.submit(stock.analyse_symbol, s) for s in syms}
        for i, (s, f) in enumerate(futs.items()):
            try:
                analyses[s] = f.result()
            except Exception as e:  # noqa: BLE001 - one stock must not stop the rest
                analyses[s] = {"errors": [str(e)[:200]]}
            if job is not None:
                job.progress(i + 1, len(futs), s)
    cfg = risk_config(user_id) if deep else {}
    rows = []
    for p in pf["positions"]:
        q = qs.get(p["symbol"], {})
        price = q.get("price")
        val = (price or p["avg"]) * p["qty"]
        row = {"symbol": p["symbol"], "qty": p["qty"], "avg": p["avg"], "price": price,
               "prev_close": q.get("prev_close"), "change_pct": q.get("change_pct"), "value": val,
               "cost": p["avg"] * p["qty"], "weight_pct": val / total * 100 if total else None,
               "quote_source": q.get("source"), "cap": stock.safe(stock.cap_bucket, p["symbol"], q)[0],
               "exchange": q.get("exchange")}
        if deep:
            an = analyses[p["symbol"]]
            row["score"] = an.get("score")
            row["signal"] = A.holding_signal({"price": price, "avg": p["avg"], "weight_pct": row["weight_pct"]},
                                             an.get("tech"), an.get("score"), cfg)
            row["tech"] = {k: v for k, v in (an.get("tech") or {}).items() if k != "macd"}
            row["sources"] = [x for x in (q.get("source"), an.get("price_source"),
                                          (an.get("fund") or {}).get("source")) if x]
            row["errors"] = an.get("errors")
        rows.append(row)
    return {"portfolio": pf, "rows": rows, "errors": errs, "total": total, "deep": deep,
            "max_position_pct": cfg.get("max_position_pct") if deep else None}


def signals_job(user_id: int, job: Any = None) -> dict:
    """Job ``portfolio.signals`` (per user: the runner passes the caller's id)."""
    return analyse(int(user_id), deep=True, job=job)


# ---------------------------------------------------------------------- Kite (read-only MCP bridge)
def _kite():
    from app.market_data.providers.kite_mcp import client
    k = client()
    if not k.available():
        raise UserError("Node.js (npx) not found. Install Node from https://nodejs.org to use Kite.")
    return k


def kite_peek() -> dict:
    """dalal ``api_kite_peek``: Kite holdings, nothing saved."""
    k = _kite()
    h = k.holdings()
    mfh, e = stock.safe(k.mf_holdings)
    return {"holdings": h, "mf_holdings": mfh or [], "mf_error": e,
            "source": {"name": "Zerodha Kite (MCP, read-only)", "url": "https://kite.zerodha.com/holdings"}}


def kite_import(db: Session, user: User) -> dict:
    """dalal ``api_kite_import``: Kite holdings (and the equity cash balance when margins are readable)
    become this user's portfolio; needs portfolio edits allowed."""
    require_edits(db, user.id)
    k = _kite()
    h = k.holdings()
    m, _ = stock.safe(k.margins)
    cash = None
    if m:
        eq = (m.get("equity") or m.get("data", {}).get("equity") or {}) if isinstance(m, dict) else {}
        cash = (eq.get("available") or {}).get("live_balance") or eq.get("net")
    old = get(db, user.id)
    rows = clean_positions([{"symbol": x["symbol"], "qty": x["qty"], "avg": round(x["avg"] or 0, 2)} for x in h])
    _replace(db, user.id, rows, float(cash or old["cash"] or 0), "kite (read-only import)")
    audit(db, user, "portfolio.kite_import", positions=len(rows))
    mfh, e2 = stock.safe(k.mf_holdings)
    return {"portfolio": get(db, user.id), "mf_holdings": mfh or [], "mf_error": e2}
