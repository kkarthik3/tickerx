"""NSE trading-holiday calendar.

Replaces the hard-coded 2026 lists in dalal-street-dashboard, market-lab and tredye-noti: the
holiday-master is fetched from NSE by a daily scheduled task, stored in the ``settings`` table
(scope ``market``, key ``holidays``) and installed into ``app.core.market_hours``. If NSE cannot
be reached, the last stored list (or the built-in fallback) stays active and the clock says so.
"""
from __future__ import annotations

from app.core import market_hours, settings_store
from app.core.logging import get_logger
from app.db.base import session_scope

from .nse import nse

log = get_logger("app.market_data.calendar")
SCOPE, KEY = "market", "holidays"


def load_stored() -> bool:
    """Install the last stored NSE holiday list (called at startup). Returns True if one existed."""
    try:
        with session_scope() as db:
            rec = settings_store.get_value(db, SCOPE, KEY)
    except Exception as e:  # DB not ready in some test setups
        log.warning("could not read stored holidays: %s", e)
        return False
    if rec and rec.get("holidays"):
        market_hours.set_holidays(rec["holidays"], rec.get("source", "nse (stored)"))
        return True
    return False


def refresh() -> dict:
    """Fetch NSE's trading holidays, store them and make them active."""
    rows = nse().holidays()
    if not rows:
        raise RuntimeError("NSE returned an empty holiday list; keeping the current calendar")
    hol = {r["date"]: r["name"] or "Holiday" for r in rows}
    fetched = market_hours.now_ist().isoformat(timespec="seconds")
    with session_scope() as db:
        settings_store.set_value(db, SCOPE, KEY, {"holidays": hol, "source": "nse", "fetched_at": fetched})
    market_hours.set_holidays(hol, "nse")
    return {"count": len(hol), "fetched_at": fetched, "years": sorted({d[:4] for d in hol})}
