"""Alert rules and their checks (market-intelligence-terminal ``alerts.py``; options-strategy-radar
``maybeAlert``), per user.

Kinds, texts and firing rules are MIT's:
  - ``price_above`` / ``price_below``: one-shot unless ``repeat``;
  - ``move_pct``: once per day when today's move reaches ±value %;
  - ``news_strong``: a strongly positive / negative story newer than the rule, never the same story twice,
    one per check (news checked every 5 minutes, MIT ``news_alert_loop``);
  - ``results``: NSE's filings feed imported new official results for the stock.
Added from the radar: ``options_view``: the radar's market view for an F&O symbol changes, or event/expiry
risk appears (the radar's texts). The radar checked only while its page was open with alerts ticked; here
the server checks every 2 minutes while NSE trades.

Deliberate differences from MIT:
  - a repeating price rule fires once per crossing and re-arms when the price goes back (MIT fired on every
    quote batch while the price stayed beyond the level, every few seconds);
  - quotes are checked only while NSE trades (or on the Demo provider), so a quote after the close cannot
    fire Friday's move on a Sunday;
  - rules are watched with no window open: a task prices every symbol with an active price or move rule
    (MIT checked only symbols some window was showing).
Delivery: each event is stored (``alert_events``) and sent to the owner's open windows on the ``alerts``
topic; the browser shows it in-app and, if the user allowed it, as a desktop notification.
"""
from __future__ import annotations

import threading
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.core import market_hours
from app.core.errors import AppError, NotFound
from app.core.logging import get_logger
from app.db.base import session_scope, utcnow
from app.db.domain_models import AlertEvent, AlertRule
from app.realtime.hub import HUB

log = get_logger("app.alerts")

KINDS = {
    "price_above": "Price goes above",
    "price_below": "Price goes below",
    "move_pct": "Moves more than ±% today",
    "news_strong": "Strongly positive / negative news",
    "results": "New official results filed",
    "options_view": "Options view changes or event risk appears",
}
VALUE_KINDS = ("price_above", "price_below", "move_pct")
QUOTE_KINDS = ("price_above", "price_below", "move_pct")
MAX_RULES = 200
MAX_EVENTS = 500        # per user; MIT kept 100 overall
TOPIC = "alerts"


class AlertInputError(AppError):
    status, code = 400, "validation_error"


def _today() -> str:
    return market_hours.now_ist().strftime("%Y-%m-%d")


# ---------------------------------------------------------------------- rules cache for the quote path
class _Cache:
    """Active quote rules by symbol, so each quote batch is checked without a database read."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.by_symbol: dict[str, list[dict]] | None = None

    def invalidate(self) -> None:
        with self.lock:
            self.by_symbol = None

    def get(self) -> dict[str, list[dict]]:
        with self.lock:
            if self.by_symbol is not None:
                return self.by_symbol
        with session_scope() as db:
            rows = db.scalars(select(AlertRule).where(AlertRule.active.is_(True),
                                                      AlertRule.kind.in_(QUOTE_KINDS))).all()
            out: dict[str, list[dict]] = {}
            for r in rows:
                out.setdefault(r.symbol, []).append(_rule(r))
        with self.lock:
            self.by_symbol = out
        return out


CACHE = _Cache()


def _rule(r: AlertRule) -> dict:
    return {"id": r.id, "user_id": r.user_id, "symbol": r.symbol, "kind": r.kind, "value": r.value,
            "repeat": r.repeat, "active": r.active, "state": dict(r.state or {}), "fired_day": r.fired_day,
            "last_fired": r.last_fired.isoformat() if r.last_fired else None,
            "created": r.created_at.timestamp() if r.created_at else None,
            "created_at": r.created_at.isoformat() if r.created_at else None, "label": KINDS.get(r.kind, r.kind)}


def _event(e: AlertEvent) -> dict:
    return {"id": e.id, "rule_id": e.rule_id, "symbol": e.symbol, "kind": e.kind, "title": e.title,
            "message": e.message, "url": e.url, "data": e.data or {}, "read": e.read,
            "time": e.created_at.timestamp() if e.created_at else None,
            "created_at": e.created_at.isoformat() if e.created_at else None}


# ---------------------------------------------------------------------- rule management
def validate_symbol(symbol: str, kind: str) -> str:
    s = str(symbol or "").strip().upper()
    if kind == "options_view":
        from app.options import radar
        from app.options import service as options
        s = options.clean_symbol(s)
        if s in radar.BSE_ONLY:
            raise AlertInputError(f"{s} options trade on BSE; the radar reads NSE's option chain.")
        return s
    from app.market_data import universe, watchlists
    norm = watchlists.normalize_symbol(s)
    if not norm:
        raise AlertInputError(f"Not a valid symbol: {symbol}")
    if norm not in universe.INDEX_SYMBOLS and not universe.lookup(norm):
        raise NotFound(f"Unknown symbol {norm}")
    return norm


def add(db: Session, user_id: int, symbol: str, kind: str, value: float | None = None,
        repeat: bool = False) -> dict:
    """MIT ``Alerts.add``: known kind; price and move rules need a positive value."""
    if kind not in KINDS:
        raise AlertInputError(f"unknown alert kind {kind}")
    if kind in VALUE_KINDS and (value is None or value <= 0):
        raise AlertInputError("this alert needs a positive value")
    if kind not in VALUE_KINDS:
        value = None
    if kind == "move_pct" and value is not None and value > 100:
        raise AlertInputError("a daily move is at most 100 %")
    n = db.scalar(select(func.count()).select_from(AlertRule).where(AlertRule.user_id == user_id)) or 0
    if n >= MAX_RULES:
        raise AlertInputError(f"At most {MAX_RULES} alert rules per user.")
    s = validate_symbol(symbol, kind)
    r = AlertRule(user_id=user_id, symbol=s, kind=kind, value=value, repeat=bool(repeat), active=True,
                  state={"armed": True} if kind in ("price_above", "price_below") else {})
    db.add(r)
    db.flush()
    CACHE.invalidate()
    return _rule(r)


def _own(db: Session, user_id: int, rule_id: int) -> AlertRule:
    r = db.get(AlertRule, rule_id)
    if r is None or r.user_id != user_id:
        raise NotFound("No such alert rule.")
    return r


def change(db: Session, user_id: int, rule_id: int, active: bool | None = None, value: float | None = None,
           repeat: bool | None = None) -> dict:
    r = _own(db, user_id, rule_id)
    if value is not None:
        if r.kind not in VALUE_KINDS or value <= 0:
            raise AlertInputError("this alert needs a positive value")
        r.value = value
    if repeat is not None:
        r.repeat = bool(repeat)
    if active is not None:
        r.active = bool(active)
        if active and r.kind in ("price_above", "price_below"):
            r.state = {**(r.state or {}), "armed": True}
    CACHE.invalidate()
    return _rule(r)


def remove(db: Session, user_id: int, rule_id: int) -> None:
    db.delete(_own(db, user_id, rule_id))
    CACHE.invalidate()


def rules(db: Session, user_id: int, symbol: str | None = None) -> list[dict]:
    q = select(AlertRule).where(AlertRule.user_id == user_id)
    if symbol:
        q = q.where(AlertRule.symbol == symbol.upper())
    return [_rule(r) for r in db.scalars(q.order_by(AlertRule.created_at.desc())).all()]


def events(db: Session, user_id: int, limit: int = 50, unread: bool = False) -> list[dict]:
    q = select(AlertEvent).where(AlertEvent.user_id == user_id)
    if unread:
        q = q.where(AlertEvent.read.is_(False))
    return [_event(e) for e in db.scalars(q.order_by(AlertEvent.created_at.desc(), AlertEvent.id.desc())
                                          .limit(limit)).all()]


def unread_count(db: Session, user_id: int) -> int:
    return db.scalar(select(func.count()).select_from(AlertEvent)
                     .where(AlertEvent.user_id == user_id, AlertEvent.read.is_(False))) or 0


def mark_read(db: Session, user_id: int, ids: list[int] | None = None) -> int:
    q = update(AlertEvent).where(AlertEvent.user_id == user_id, AlertEvent.read.is_(False))
    if ids:
        q = q.where(AlertEvent.id.in_(ids))
    return db.execute(q.values(read=True)).rowcount or 0


def clear(db: Session, user_id: int) -> int:
    return db.execute(delete(AlertEvent).where(AlertEvent.user_id == user_id)).rowcount or 0


# ---------------------------------------------------------------------- firing (MIT _fire)
def _fire(db: Session, r: AlertRule, title: str, message: str, extra: dict | None = None) -> dict:
    extra = dict(extra or {})
    ev = AlertEvent(user_id=r.user_id, rule_id=r.id, symbol=r.symbol, kind=r.kind, title=title[:200],
                    message=message, url=extra.pop("url", None), data=extra)
    r.last_fired = utcnow()
    r.fired_day = _today()
    if r.kind in ("price_above", "price_below"):
        if r.repeat:
            r.state = {**(r.state or {}), "armed": False}   # re-armed when the price comes back
        else:
            r.active = False   # one-shot by default (MIT)
    db.add(ev)
    db.flush()
    old = db.scalars(select(AlertEvent.id).where(AlertEvent.user_id == r.user_id)
                     .order_by(AlertEvent.created_at.desc(), AlertEvent.id.desc()).offset(MAX_EVENTS)).all()
    if old:
        db.execute(delete(AlertEvent).where(AlertEvent.id.in_(old)))
    out = _event(ev)
    HUB.publish(TOPIC, {"type": "rule", **out}, user_id=r.user_id)
    return out


def quote_texts(rule: dict, q: Any, today: str) -> tuple[str, str] | None:
    """MIT ``check_quotes`` for one rule and one quote: the notification text, or ``None``."""
    k, v = rule["kind"], rule.get("value")
    ltp, chg = q.ltp, q.change_pct
    if k == "price_above" and ltp >= v:
        return f"{q.symbol} above {v:,.2f}", f"{q.symbol} is at ₹{ltp:,.2f} ({chg:+.2f}% today)"
    if k == "price_below" and ltp <= v:
        return f"{q.symbol} below {v:,.2f}", f"{q.symbol} is at ₹{ltp:,.2f} ({chg:+.2f}% today)"
    if k == "move_pct" and abs(chg) >= v and rule.get("fired_day") != today:
        word = "up" if chg > 0 else "down"
        return (f"{q.symbol} {word} {abs(chg):.1f}% today",
                f"{q.symbol} is at ₹{ltp:,.2f}, {word} {abs(chg):.2f}% today (your limit ±{v:g}%)")
    return None


def _checking_quotes() -> bool:
    if market_hours.is_open():
        return True
    try:
        from app.market_data.registry import REGISTRY
        return REGISTRY.active_id == "demo"
    except Exception:  # noqa: BLE001
        return False


def check_quotes(batch: dict) -> list[dict]:
    """Quote-hub listener: every published batch is checked against the active price and move rules."""
    if not batch or not _checking_quotes():
        return []
    by_sym = CACHE.get()
    hits = []
    today = _today()
    for s, q in batch.items():
        for rule in by_sym.get(s, []):
            if not q or not q.ltp:
                continue
            k, v = rule["kind"], rule["value"]
            if k in ("price_above", "price_below") and rule["repeat"] and not rule["state"].get("armed", True):
                back = (q.ltp < v) if k == "price_above" else (q.ltp > v)
                if back:
                    hits.append((rule, None))    # re-arm
                continue
            t = quote_texts(rule, q, today)
            if t:
                hits.append((rule, t))
    if not hits:
        return []
    fired = []
    with session_scope() as db:
        for rule, t in hits:
            r = db.get(AlertRule, rule["id"])
            if r is None or not r.active:
                continue
            if t is None:
                r.state = {**(r.state or {}), "armed": True}
                continue
            if r.kind == "move_pct" and r.fired_day == today:
                continue
            if r.kind in ("price_above", "price_below") and r.repeat and not (r.state or {}).get("armed", True):
                continue
            fired.append(_fire(db, r, *t))
    CACHE.invalidate()
    return fired


def check_news(symbol: str, items: list[dict]) -> list[dict]:
    """MIT ``check_news``: strongly positive/negative items newer than the rule, each story once, one per check."""
    fired = []
    with session_scope() as db:
        for r in db.scalars(select(AlertRule).where(AlertRule.active.is_(True), AlertRule.kind == "news_strong",
                                                    AlertRule.symbol == symbol)).all():
            since = r.created_at.timestamp() if r.created_at else 0
            seen = set((r.state or {}).get("seen", []))
            for it in items:
                key = it.get("id") or it.get("url") or it["title"]
                if (it.get("impact") in ("strong positive", "strong negative") and (it.get("published_ts") or 0) > since
                        and key not in seen):
                    r.state = {**(r.state or {}), "seen": (list(seen) + [key])[-200:]}
                    fired.append(_fire(db, r, f"{symbol}: {it['impact']} news", it["title"][:180],
                                       {"url": it.get("url"), "impact": it["impact"]}))
                    break
    return fired


def check_results(symbol: str, summary: str, url: str | None = None) -> list[dict]:
    """MIT ``check_results``: called when the NSE filings feed imports new results for ``symbol``."""
    fired = []
    with session_scope() as db:
        for r in db.scalars(select(AlertRule).where(AlertRule.active.is_(True), AlertRule.kind == "results",
                                                    AlertRule.symbol == symbol)).all():
            fired.append(_fire(db, r, f"{symbol}: new results filed", summary, {"url": url}))
    return fired


def _js(v: Any) -> Any:
    """A number as JavaScript's template strings print it (14.0 → 14)."""
    return int(v) if isinstance(v, float) and v.is_integer() else v


def view_texts(prev: dict | None, d: dict) -> tuple[str, str] | None:
    """options-strategy-radar ``maybeAlert``: a view change, else event/expiry risk that was not there before."""
    if prev and prev.get("view") != d.get("view"):
        top = next((s["name"] for s in d.get("strategies") or [] if s.get("fit") == "recommended"), "—")
        return (f"{d['symbol']} view changed: {prev.get('view')} → {d.get('view')}",
                f"Confidence {_js(d.get('confidence'))}% · top: {top}")
    if prev and d.get("event") and not prev.get("event"):
        return f"{d['symbol']}: event/expiry risk detected", f"IV {_js(d.get('atm_iv'))} · DTE {_js(d.get('dte'))}"
    return None


def check_options(symbol: str, d: dict) -> list[dict]:
    fired = []
    now = {"view": d.get("view"), "event": d.get("event"), "conf": d.get("confidence"), "expiry": d.get("expiry")}
    with session_scope() as db:
        for r in db.scalars(select(AlertRule).where(AlertRule.active.is_(True), AlertRule.kind == "options_view",
                                                    AlertRule.symbol == symbol)).all():
            prev = (r.state or {}).get("last")
            t = view_texts(prev, d)
            r.state = {**(r.state or {}), "last": now}
            if t:
                fired.append(_fire(db, r, *t, {"view": d.get("view"), "confidence": d.get("confidence"),
                                               "expiry": d.get("expiry")}))
    return fired


# ---------------------------------------------------------------------- scheduled checks
def _symbols(kinds: tuple[str, ...]) -> list[str]:
    with session_scope() as db:
        return sorted(set(db.scalars(select(AlertRule.symbol).where(AlertRule.active.is_(True),
                                                                    AlertRule.kind.in_(kinds))).all()))


def scheduled_quotes() -> None:
    """Price every symbol that has an active price or move rule, so rules work with no window open. The
    quotes go through the quote hub, which runs the check and updates any open window."""
    if not _checking_quotes():
        return
    syms = _symbols(QUOTE_KINDS)
    if not syms:
        return
    from app.core import aio
    from app.market_data.quote_hub import QUOTES
    from app.market_data.registry import REGISTRY
    watched = QUOTES.symbols()      # the hub already polls these for open windows
    need = [s for s in syms if s not in watched]
    if not need:
        return
    try:
        got = aio.run(REGISTRY.get().quotes(need[:500]), timeout=30)
    except Exception as e:  # noqa: BLE001 - next run retries
        log.info("alert quotes failed: %s", e)
        return
    QUOTES.publish(got)


def scheduled_news() -> None:
    """MIT ``news_alert_loop``: every 5 minutes, the news of each symbol with an active strong-news rule."""
    from app.core import aio
    from app.news.service import news_for
    for s in _symbols(("news_strong",)):
        try:
            data = aio.run(news_for(s), timeout=120)
            check_news(s, data.get("items") or [])
        except Exception as e:  # noqa: BLE001 - one symbol must not stop the rest
            log.warning("news alerts check failed for %s: %s", s, e)


def scheduled_options() -> None:
    """The radar's view-change check, server-side, while NSE trades."""
    if not market_hours.is_open():
        return
    from app.options import service as options
    for s in _symbols(("options_view",)):
        try:
            check_options(s, options.analyze(s))
        except AppError as e:
            log.info("options view check failed for %s: %s", s, e)


def on_results(symbol: str, summary: str, url: str | None = None) -> None:
    try:
        check_results(symbol, summary, url)
    except Exception as e:  # noqa: BLE001 - the filings import must not fail because of an alert
        log.warning("results alert failed for %s: %s", symbol, e)


def overview(db: Session, user_id: int) -> dict[str, Any]:
    return {"kinds": KINDS, "rules": rules(db, user_id), "events": events(db, user_id),
            "unread": unread_count(db, user_id)}
