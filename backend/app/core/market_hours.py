"""NSE market clock (consolidates dalal-street-dashboard ``clock()``, market-lab
``sm/market.py`` and tredye-noti ``src/market/hours.js``).

Session: pre-open 09:00, open 09:15, close 15:30 IST, Monday–Friday, minus NSE trading holidays.
Holidays come from NSE's holiday-master (loaded into the DB by a scheduled task from Phase 2),
falling back to the named 2026 list from tredye-noti. Note: the originals disagree on two dates
(dalal lists 2026-05-28 and weekend dates; tredye lists 2026-05-27); the live NSE list wins.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
PRE_OPEN = time(9, 0)
OPEN = time(9, 15)
CLOSE = time(15, 30)
SESSION_MINUTES = 375  # 09:15 → 15:30

FALLBACK_HOLIDAYS_2026: dict[str, str] = {
    "2026-01-26": "Republic Day", "2026-03-03": "Holi", "2026-03-26": "Sri Ram Navami",
    "2026-03-31": "Mahavir Jayanti", "2026-04-03": "Good Friday",
    "2026-04-14": "Dr. Baba Saheb Ambedkar Jayanti", "2026-05-01": "Maharashtra Day",
    "2026-05-27": "Bakri Id", "2026-06-26": "Muharram", "2026-09-14": "Ganesh Chaturthi",
    "2026-10-02": "Mahatma Gandhi Jayanti", "2026-10-20": "Dussehra",
    "2026-11-10": "Diwali-Balipratipada", "2026-11-24": "Gurunanak Jayanti",
    "2026-12-25": "Christmas",
}

_holidays: dict[str, str] = dict(FALLBACK_HOLIDAYS_2026)
_holiday_source = "fallback"


def set_holidays(holidays: dict[str, str], source: str) -> None:
    """Replace the holiday table (called after fetching NSE holiday-master)."""
    global _holidays, _holiday_source
    if holidays:
        _holidays = dict(holidays)
        _holiday_source = source


def holidays() -> dict[str, str]:
    return dict(_holidays)


def now_ist() -> datetime:
    return datetime.now(IST)


def is_trading_day(d: date) -> bool:
    return d.weekday() < 5 and d.isoformat() not in _holidays


def next_trading_day(d: date) -> date:
    n = d + timedelta(days=1)
    while not is_trading_day(n):
        n += timedelta(days=1)
    return n


def previous_trading_day(d: date) -> date:
    p = d - timedelta(days=1)
    while not is_trading_day(p):
        p -= timedelta(days=1)
    return p


def phase(now: datetime | None = None) -> str:
    """One of WEEKEND, HOLIDAY, BEFORE_OPEN, PRE_OPEN, LIVE, AFTER_CLOSE (tredye-noti phases)."""
    now = (now or now_ist()).astimezone(IST)
    d = now.date()
    if d.weekday() >= 5:
        return "WEEKEND"
    if d.isoformat() in _holidays:
        return "HOLIDAY"
    t = now.time()
    if t < PRE_OPEN:
        return "BEFORE_OPEN"
    if t < OPEN:
        return "PRE_OPEN"
    if t < CLOSE:
        return "LIVE"
    return "AFTER_CLOSE"


def is_open(now: datetime | None = None) -> bool:
    return phase(now) == "LIVE"


def minutes_since_open(now: datetime | None = None) -> int:
    """Minutes elapsed in the session, clamped to [0, 375] (market-lab ``minute_now``)."""
    now = (now or now_ist()).astimezone(IST)
    if not is_trading_day(now.date()):
        return 0
    m = (now.hour * 60 + now.minute) - (9 * 60 + 15)
    return max(0, min(SESSION_MINUTES, m))


def session_day(now: datetime | None = None) -> date:
    """Today once the session has started on a trading day, else the previous trading day."""
    now = (now or now_ist()).astimezone(IST)
    d = now.date()
    if is_trading_day(d) and now.time() >= OPEN:
        return d
    return previous_trading_day(d)


def clock(now: datetime | None = None) -> dict:
    now = (now or now_ist()).astimezone(IST)
    ph = phase(now)
    d = now.date()
    if ph in ("BEFORE_OPEN", "PRE_OPEN"):
        next_open = d
    else:
        next_open = next_trading_day(d)
    return {
        "now_ist": now.isoformat(timespec="seconds"),
        "phase": ph,
        "is_open": ph == "LIVE",
        "minutes_since_open": minutes_since_open(now),
        "next_open": f"{next_open.isoformat()}T09:15:00+05:30",
        "holiday": _holidays.get(d.isoformat()),
        "holiday_source": _holiday_source,
    }


def last_sessions(n: int, until: date | None = None, include_today_if_closed: bool = True) -> list[date]:
    """Most recent ``n`` completed session dates, oldest first (market-intelligence-terminal sessions.py)."""
    now = now_ist()
    d = until or now.date()
    if until is None and not (include_today_if_closed and now.time() > CLOSE):
        d -= timedelta(days=1)
    out: list[date] = []
    while len(out) < n:
        if is_trading_day(d):
            out.append(d)
        d -= timedelta(days=1)
    return out[::-1]


def session_open_epoch(d: date) -> int:
    return int(datetime.combine(d, OPEN, IST).timestamp())
