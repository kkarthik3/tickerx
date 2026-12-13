"""tredye-noti ``src/engine/outcomes.js``, line for line: what price did after each alert (5 / 15 / 30 /
60-minute and close returns, max favourable / adverse excursion, which reference level traded first),
with the original's conservative conventions, and the Edge Report that groups the results."""
from __future__ import annotations

import re
import time
from datetime import datetime, timedelta, timezone
from functools import cmp_to_key
from typing import Any, Callable

from .js import is_num, jnum, jround, jsum, nz

IST = timezone(timedelta(hours=5, minutes=30))
HORIZONS_MIN = [5, 15, 30, 60]


def ist_date_key(ms: Any) -> str:
    return datetime.fromtimestamp(jnum(ms) / 1000, tz=IST).strftime("%Y-%m-%d")


def ist_minute_of_day(ms: Any) -> int:
    t = datetime.fromtimestamp(jnum(ms) / 1000, tz=IST)
    return t.hour * 60 + t.minute


def session_close_ms(day: str) -> float:
    return datetime.fromisoformat(f"{day}T15:30:00+05:30").timestamp() * 1000


def round3(v: Any) -> float | None:
    return jround(v * 1000) / 1000 if is_num(v) else None


def dir_ret(d: int, entry: Any, price: Any) -> float | None:
    if not is_num(entry) or entry <= 0 or not is_num(price):
        return None
    return round3(((price - entry) / entry) * 100 * d)


def create_outcome_seed(alert_id: int, alert: dict | None, source_mode: str | None = None) -> dict | None:
    side = (alert or {}).get("side")
    if side not in ("BULL", "BEAR"):
        return None
    entry = jnum(alert.get("ltp")) if "ltp" in alert else float("nan")
    if not is_num(entry) or entry <= 0:
        return None
    d = 1 if side == "BULL" else -1
    created = jnum(alert.get("createdAt") or time.time() * 1000)

    def valid_target(v: float) -> float | None:
        return v if is_num(v) and v > 0 and (v - entry) * d > 0 else None

    def valid_stop(v: float) -> float | None:
        return v if is_num(v) and v > 0 and (entry - v) * d > 0 else None

    def n(k: str) -> float:
        return jnum(alert[k]) if k in alert else float("nan")
    return {"alert_id": alert_id, "symbol": alert.get("symbol"), "type": alert.get("type"), "side": side, "dir": d,
            "entry_price": entry, "stop_price": valid_stop(n("invalidation")), "t1_price": valid_target(n("target1")),
            "t2_price": valid_target(n("target2")), "created_at": created, "session_date": ist_date_key(created),
            "source_mode": source_mode, "status": "TRACKING", "ret_5m": None, "ret_15m": None, "ret_30m": None,
            "ret_60m": None, "ret_close": None, "mfe_pct": 0, "mae_pct": 0, "stop_hit_at": None, "t1_hit_at": None,
            "t2_hit_at": None, "first_hit": None, "last_price": entry, "last_seen_at": created, "updated_at": created}


def advance_outcome(row: dict | None, ctx: dict | None = None) -> dict | None:
    ctx = ctx or {}
    if not row or row.get("status") != "TRACKING":
        return row
    out = dict(row)
    now = jnum(ctx.get("nowMs") or time.time() * 1000)
    candle_ms = max(1, jnum(ctx.get("candleMin") or 3)) * 60000
    late = jnum(nz(ctx.get("lateToleranceMs"), 150000))
    d = int(jnum(out.get("dir"))) or (1 if out.get("side") == "BULL" else -1)
    entry = jnum(out.get("entry_price"))
    t0 = jnum(out.get("created_at"))
    close_ms = session_close_ms(out["session_date"])
    ltp = jnum(ctx["ltp"]) if "ltp" in ctx else float("nan")
    live_ok = is_num(ltp) and ltp > 0 and now <= close_ms and ist_date_key(now) == out["session_date"]

    candles = ctx.get("candles") if isinstance(ctx.get("candles"), list) else []
    day = [c for c in candles if isinstance(c, (list, tuple)) and is_num(jnum(c[0]))
           and ist_date_key(jnum(c[0]) * 1000) == out["session_date"]]
    day.sort(key=cmp_to_key(lambda a, b: (a[0] > b[0]) - (a[0] < b[0])))
    post = [c for c in day if jnum(c[0]) * 1000 >= t0]
    samples = [{"at": jnum(c[0]) * 1000, "hi": jnum(c[2]), "lo": jnum(c[3])} for c in post]
    if live_ok:
        samples.append({"at": now, "hi": ltp, "lo": ltp})

    def earlier(cur: Any, at: float) -> float:
        return at if cur is None or at < cur else cur
    for s in samples:
        if not is_num(s["hi"]) or not is_num(s["lo"]):
            continue
        fav = dir_ret(1, entry, s["hi"]) if d > 0 else dir_ret(-1, entry, s["lo"])
        a = dir_ret(1, entry, s["lo"]) if d > 0 else dir_ret(-1, entry, s["hi"])
        adv = -a if a is not None else float("nan")
        if is_num(fav) and fav > out["mfe_pct"]:
            out["mfe_pct"] = fav
        if is_num(adv) and adv > out["mae_pct"]:
            out["mae_pct"] = adv
        reached = (lambda lv: s["hi"] >= lv) if d > 0 else (lambda lv: s["lo"] <= lv)
        stopped = (lambda lv: s["lo"] <= lv) if d > 0 else (lambda lv: s["hi"] >= lv)
        if is_num(out["stop_price"]) and stopped(out["stop_price"]):
            out["stop_hit_at"] = earlier(out["stop_hit_at"], s["at"])
        if is_num(out["t1_price"]) and reached(out["t1_price"]):
            out["t1_hit_at"] = earlier(out["t1_hit_at"], s["at"])
        if is_num(out["t2_price"]) and reached(out["t2_price"]):
            out["t2_hit_at"] = earlier(out["t2_hit_at"], s["at"])

    sh, th = out["stop_hit_at"], out["t1_hit_at"]
    if is_num(sh) and (not is_num(th) or sh <= th):
        out["first_hit"] = "STOP"
    elif is_num(th):
        out["first_hit"] = "T1"
    else:
        out["first_hit"] = None

    for h in HORIZONS_MIN:
        key = f"ret_{h}m"
        if out.get(key) is not None:
            continue
        target = t0 + h * 60000
        if target > close_ms or now < target:
            continue
        price = None
        if live_ok and now - target <= late:
            price = ltp
        else:
            closed = [c for c in post if jnum(c[0]) * 1000 + candle_ms <= target]
            if closed:
                price = jnum(closed[-1][4])
        if is_num(price):
            out[key] = dir_ret(d, entry, price)

    if live_ok:
        out["last_price"], out["last_seen_at"] = ltp, now

    if now >= close_ms:
        close_price = None
        last = day[-1] if day else None
        if last and jnum(last[0]) * 1000 + candle_ms >= close_ms - 2 * candle_ms:
            close_price = jnum(last[4])
        elif is_num(out["last_seen_at"]) and out["last_seen_at"] >= close_ms - 15 * 60000:
            close_price = jnum(out["last_price"])
        out["ret_close"] = dir_ret(d, entry, close_price) if is_num(close_price) else None
        out["status"] = "DONE" if out["ret_close"] is not None else "INCOMPLETE"

    out["mfe_pct"] = round3(out["mfe_pct"])
    out["mae_pct"] = round3(out["mae_pct"])
    out["updated_at"] = now
    return out


# ---------------------------------------------------------------------- Edge report
def _avg(vals: list) -> float | None:
    v = [x for x in vals if is_num(x)]
    return round3(jsum(v) / len(v)) if v else None


def _median(vals: list) -> float | None:
    v = sorted(x for x in vals if is_num(x))
    if not v:
        return None
    m = len(v) // 2
    return round3(v[m] if len(v) % 2 else (v[m - 1] + v[m]) / 2)


def summarize(rows: list[dict]) -> dict:
    closed = [r for r in rows if is_num(r.get("ret_close"))]
    lv = [r for r in rows if is_num(r.get("stop_price")) and is_num(r.get("t1_price")) and r.get("status") != "TRACKING"]

    def pct(n: int, den: int) -> float | None:
        return jround((n / den) * 1000) / 10 if den > 0 else None
    wins = sum(1 for r in closed if r["ret_close"] > 0)
    losses = sum(1 for r in closed if r["ret_close"] < 0)
    flat = len(closed) - wins - losses
    return {"n": len(rows), "nClosed": len(closed), "winRatePct": pct(wins, wins + losses), "nFlat": flat,
            "flatPct": pct(flat, len(closed)), "avgRet15": _avg([r.get("ret_15m") for r in rows]),
            "avgRet60": _avg([r.get("ret_60m") for r in rows]), "avgRetClose": _avg([r["ret_close"] for r in closed]),
            "medianRetClose": _median([r["ret_close"] for r in closed]), "avgMfe": _avg([r.get("mfe_pct") for r in rows]),
            "avgMae": _avg([r.get("mae_pct") for r in rows]), "nWithLevels": len(lv),
            "t1FirstPct": pct(sum(1 for r in lv if r.get("first_hit") == "T1"), len(lv)),
            "stopFirstPct": pct(sum(1 for r in lv if r.get("first_hit") == "STOP"), len(lv)),
            "t2HitPct": pct(sum(1 for r in lv if is_num(r.get("t2_hit_at"))), len(lv))}


def time_bucket(ms: Any) -> str:
    m = ist_minute_of_day(ms)
    if m < 10 * 60:
        return "1 · Open 09:15–10:00"
    if m < 11 * 60 + 30:
        return "2 · Morning 10:00–11:30"
    if m < 13 * 60 + 30:
        return "3 · Midday 11:30–13:30"
    return "4 · Late 13:30–15:30"


def strength_bucket(v: Any) -> str:
    if not is_num(v):
        return "n/a"
    if v < 50:
        return "1 · <50"
    if v < 65:
        return "2 · 50–65"
    if v < 80:
        return "3 · 65–80"
    return "4 · 80+"


def _natural(s: str) -> list:
    """``localeCompare(…, {numeric: true})`` closely enough for these keys (case-insensitive, digit runs as numbers)."""
    return [(0, int(p), "") if p.isdigit() else (1, 0, p.lower()) for p in re.split(r"(\d+)", s) if p != ""]


def group_by(rows: list[dict], key_fn: Callable[[dict], Any]) -> list[dict]:
    groups: dict[str, list] = {}
    for r in rows:
        k = key_fn(r)
        k = "n/a" if k is None else k
        groups.setdefault(k, []).append(r)
    out = [{"key": str(k), **summarize(rs)} for k, rs in groups.items()]
    out.sort(key=lambda g: _natural(g["key"]))
    return out


def _js_str(v: Any) -> str:
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    return str(v)


def build_edge_report(rows: list[dict] | None = None, min_sample: int = 20,
                      in_session: Callable[[float], bool] | None = None) -> dict:
    rows = rows or []
    valid = [r for r in rows if r and r.get("status")]
    usable = [r for r in valid if in_session(jnum(r.get("created_at")))] if in_session else valid
    by_sector = group_by(usable, lambda r: r.get("sector") or "n/a")
    by_sector.sort(key=lambda g: -g["n"])
    return {"minSample": min_sample, "excludedOutOfSession": len(valid) - len(usable), "overall": summarize(usable),
            "byAgree": group_by(usable, lambda r: f"{_js_str(r['agree'])}/{_js_str(nz(r.get('total_checks'), '?'))}" if is_num(r.get("agree")) else "n/a"),
            "byObStatus": group_by(usable, lambda r: r.get("ob_status") or "none"),
            "byType": group_by(usable, lambda r: r.get("type")),
            "bySide": group_by(usable, lambda r: r.get("side")),
            "byStrength": group_by(usable, lambda r: strength_bucket(r.get("strength_score"))),
            "byTimeOfDay": group_by(usable, lambda r: time_bucket(r.get("created_at"))),
            "bySector": by_sector,
            "counts": {"tracking": sum(1 for r in usable if r["status"] == "TRACKING"),
                       "done": sum(1 for r in usable if r["status"] == "DONE"),
                       "incomplete": sum(1 for r in usable if r["status"] == "INCOMPLETE")}}

