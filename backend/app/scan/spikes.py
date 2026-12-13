"""Spike radar (Phase 12): sudden moves, heavy volume, breakouts and open-interest jumps across every F&O stock.

**Data:** NSE market watch "SECURITIES IN F&O" (price, day's volume, 52-week range; cached 15 s) and NSE OI Spurts
(open interest across futures and options vs the previous day; 60 s). While the market is open and the radar has been
opened in the last 30 minutes, a scheduler task samples both every 30 seconds and keeps the last 20 minutes in memory.
That is what makes 5-minute moves and 15-minute OI jumps possible. The daily statistics (``scan.daily``) supply the
20-day volume, high and low.

**What counts as a spike** (``THRESH``; each becomes an event once a day per stock and direction, except sudden moves,
which may repeat after 15 minutes):
- sudden move: price moved 1% or more within 5 minutes;
- big day: the day's change reached 3%;
- heavy volume: relative volume 2× or more after 09:30 (today's volume ÷ the 20-day average × the share of a normal
  day traded by now; market-lab calls 1.5× "busy");
- breakout: price above the 20-day high or below the 20-day low (sessions before today), or at a 52-week high / low;
- OI jump: open interest up 3% or more within 15 minutes, or 10% or more against the previous day.
Spikes describe what happened; they are not signals or advice.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from typing import Any

from app.core import market_hours as mh
from app.core.http import source
from app.core.logging import get_logger
from app.market_data.nse import PAGE_INDICES, nse
from app.markets.today import safe
from app.scan import daily

log = get_logger("app.scan.spikes")

THRESH = {"move_5m": 1.0, "day_move": 3.0, "rvol": 2.0, "rvol_from_min": 15, "oi_15m": 3.0, "oi_day": 10.0,
          "repeat_s": 900}
KINDS = {"move": "Sudden move", "day": "Big day", "volume": "Heavy volume", "breakout": "Breakout", "oi": "OI jump"}
RING_S = 20 * 60
R: dict[str, Any] = {"ring": deque(), "events": [], "fired": {}, "day": None, "used": 0.0, "last": None, "errors": []}
_lock = threading.Lock()


def _ago(ring, now: float, secs: float) -> dict | None:
    """The newest sample at least `secs` old (None when the ring does not reach back that far)."""
    best = None
    for ts, snap in ring:
        if now - ts >= secs:
            best = snap
        else:
            break
    return best


def evaluate(cur: dict[str, dict], oi: dict[str, dict], stats: dict[str, dict], share: float, minutes: float,
             past5: dict | None = None, past15: dict | None = None, th: dict = THRESH) -> list[dict]:
    """One row per F&O stock with its readings and the spikes it shows now. Pure: tested on fixed inputs."""
    rows = []
    for sym, w in cur.items():
        ltp, pct, vol = w.get("ltp"), w.get("pct"), w.get("volume") or 0
        st, o = stats.get(sym) or {}, oi.get(sym) or {}
        m5 = None
        if past5 and (p := past5.get(sym)) and p.get("ltp") and ltp:
            m5 = round((ltp / p["ltp"] - 1) * 100, 2)
        oi15 = None
        if past15 and (p := past15.get(sym)) and p.get("oi") and o.get("oi"):
            oi15 = round((o["oi"] / p["oi"] - 1) * 100, 2)
        exp = (st.get("avg_vol20") or 0) * share
        rvol = round(vol / exp, 2) if exp > 0 and vol else None
        brk = None
        if ltp:
            if w.get("high52") and ltp >= w["high52"]:
                brk = "52-week high"
            elif w.get("low52") and ltp <= w["low52"]:
                brk = "52-week low"
            elif st.get("hi20") and ltp > st["hi20"]:
                brk = "20-day high"
            elif st.get("lo20") and ltp < st["lo20"]:
                brk = "20-day low"
        hits = []
        if m5 is not None and abs(m5) >= th["move_5m"]:
            hits.append(("move", "up" if m5 > 0 else "down", m5, f"{m5:+.2f}% in 5 minutes"))
        if pct is not None and abs(pct) >= th["day_move"]:
            hits.append(("day", "up" if pct > 0 else "down", pct, f"{pct:+.2f}% today"))
        if rvol is not None and rvol >= th["rvol"] and minutes >= th["rvol_from_min"]:
            hits.append(("volume", "up" if (pct or 0) >= 0 else "down", rvol, f"{rvol:.1f}× normal volume by now"))
        if brk:
            hits.append(("breakout", "up" if "high" in brk else "down", ltp, brk))
        if oi15 is not None and oi15 >= th["oi_15m"]:
            hits.append(("oi", "15m", oi15, f"OI {oi15:+.2f}% in 15 minutes"))
        if o.get("oi_pct") is not None and o["oi_pct"] >= th["oi_day"]:
            hits.append(("oi", "day", o["oi_pct"], f"OI {o['oi_pct']:+.2f}% vs yesterday"))
        rows.append({"sym": sym, "name": w.get("name") or sym, "ltp": ltp, "pct": pct, "m5": m5, "volume": vol,
                     "rvol": rvol, "hi20": st.get("hi20"), "lo20": st.get("lo20"), "high52": w.get("high52"),
                     "low52": w.get("low52"), "breakout": brk, "oi_pct": o.get("oi_pct"), "oi_15m": oi15,
                     "spikes": [{"kind": k, "dir": d, "value": v, "text": t} for k, d, v, t in hits]})
    rows.sort(key=lambda r: (-len(r["spikes"]), -abs(r["pct"] or 0)))
    return rows


def new_events(rows: list[dict], fired: dict, now: float, th: dict = THRESH) -> list[dict]:
    """Spikes not reported yet today (sudden moves may repeat after ``repeat_s``). Updates `fired`. Pure."""
    out = []
    for r in rows:
        for s in r["spikes"]:
            key = f"{r['sym']}|{s['kind']}|{s['dir']}"
            last = fired.get(key)
            if last is not None and (s["kind"] != "move" or now - last < th["repeat_s"]):
                continue
            fired[key] = now
            out.append({"ts": now, "sym": r["sym"], "name": r["name"], "kind": s["kind"], "label": KINDS[s["kind"]],
                        "dir": s["dir"], "value": s["value"], "text": s["text"], "ltp": r["ltp"], "pct": r["pct"]})
    return out


def _minutes(now_ist) -> float:
    return (now_ist.hour * 60 + now_ist.minute + now_ist.second / 60) - (9 * 60 + 15)


def _fetch() -> tuple[dict, dict, list[str]]:
    n = nse()
    w, e1 = safe(n.index_watch, "SECURITIES IN F&O")
    o, e2 = safe(n.oi_spurts)
    return w or {}, (o or {}).get("rows") or {}, [e for e in (e1, e2) if e]


def _rows(cur: dict, oi: dict, now: float) -> list[dict]:
    daily.load()
    t = mh.now_ist()
    mins = _minutes(t) if mh.is_open() else 375.0
    share = daily.share_at(daily.S["profile"], mins)
    ring = R["ring"]
    return evaluate(cur, oi, daily.S["stats"], share, mins, _ago(ring, now, 300), _ago(ring, now, 900))


def tick() -> list[dict]:
    """Take a sample, find new spikes, push them to open windows. Returns the new events."""
    now = time.time()
    cur, oi, errs = _fetch()
    if not cur:
        R["errors"] = errs
        return []
    today = mh.now_ist().date().isoformat()
    with _lock:
        if R["day"] != today:
            R.update(day=today, events=[], fired={}, ring=deque())
        snap = {s: {"ltp": w.get("ltp"), "oi": (oi.get(s) or {}).get("oi")} for s, w in cur.items()}
        rows = _rows(cur, oi, now)
        R["ring"].append((now, snap))
        while R["ring"] and now - R["ring"][0][0] > RING_S:
            R["ring"].popleft()
        evs = new_events(rows, R["fired"], now)
        R["events"] = (evs + R["events"])[:400]
        R["last"], R["errors"] = now, errs
    if evs:
        try:
            from app.realtime.hub import HUB
            HUB.publish("scan:spikes", {"events": evs[:50]})
        except Exception as e:  # noqa: BLE001 - a push failing never stops the radar
            log.warning("spike push failed: %s", e)
    return evs


def live_task() -> None:
    """Scheduler entry point (every 30 s): only while the market is open and the radar was used in the last 30 minutes."""
    if not mh.is_open() or time.time() - R["used"] > 1800:
        return
    try:
        tick()
    except Exception as e:  # noqa: BLE001 - the next tick tries again
        log.warning("spike radar tick failed: %s", e)


def board() -> dict:
    """What the radar page shows: every F&O stock's readings and spikes now, today's events, and how it works."""
    R["used"] = time.time()
    job = daily.ensure()
    now = time.time()
    cur, oi, errs = _fetch()
    with _lock:
        rows = _rows(cur, oi, now) if cur else []
        events = list(R["events"]) if R["day"] == mh.now_ist().date().isoformat() else []
        sampling = bool(R["ring"]) and R["last"] is not None and now - R["last"] < 120
    counts = {k: sum(1 for r in rows if any(s["kind"] == k for s in r["spikes"])) for k in KINDS}
    sources = []
    if cur:
        sources.append(source("NSE market watch: securities in F&O", PAGE_INDICES, "price, volume, 52-week range"))
    if oi:
        sources.append(source("NSE OI Spurts (underlyings)", "https://www.nseindia.com/market-data/oi-spurts",
                              "open interest across futures and options vs the previous day"))
    return {"rows": rows, "events": events, "counts": counts, "kinds": KINDS, "thresholds": THRESH,
            "sampling": sampling, "samples": len(R["ring"]), "daily": {**daily.status(), "job": job},
            "sources": sources, "errors": errs, "clock": mh.clock()}
