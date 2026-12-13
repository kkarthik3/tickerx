"""Pulse (Phase 11): a one-screen read of the market today, with a mood score and a link to each page it comes from.

Every input is a feed the platform already uses: NSE's index feed (Nifty, the Nifty 500's advances and declines,
India VIX, and the 20 sector indices of the Sector Map), OI Flow (NSE OI Spurts with options-strategy-radar's
build-up rule), NSE's FII/DII report, and Market Today's global cues (Yahoo, unofficial).

**Mood** is the average of five readings of today's tape, each scaled from -1 to +1, shown as 0 to 100:
  - breadth: (advances - declines) / (advances + declines) in the Nifty 500
  - Nifty: today's change, where ±1% or more counts in full
  - sectors: (sector indices up - down) / sectors, over the Sector Map's 20 sectors
  - volatility: India VIX's change, reversed; a 5% rise counts in full as negative
  - F&O positioning: (bullish - bearish) / (bullish + bearish) build-ups among F&O stocks (OI Flow)
It needs at least three of the five readings. It describes the day so far; it is not a forecast or advice.
FII/DII flows and global cues are shown but left out of the score: they are for a different day or market.
"""
from __future__ import annotations

from typing import Any

from app.core import market_hours
from app.core.http import source
from app.market_data.nse import PAGE_INDICES, nse
from app.markets import oiflow
from app.markets.sectors import SECTORS
from app.markets.today import _POOL, global_cues, safe

STRIP = ["NIFTY 50", "NIFTY BANK", "NIFTY NEXT 50", "NIFTY MIDCAP 100", "NIFTY SMALLCAP 100", "INDIA VIX"]
LABELS = [(20, "Strongly negative"), (40, "Negative"), (60, "Mixed"), (80, "Positive"), (101, "Strongly positive")]
MIN_PARTS = 3


def _clamp(x: float) -> float:
    return max(-1.0, min(1.0, x))


def label(score: int | None) -> str | None:
    if score is None:
        return None
    return next(name for top, name in LABELS if score < top)


def mood(ix: dict[str, dict], oi_summary: dict | None) -> dict:
    """The mood score and its five parts. Pure: tested on fixed inputs."""
    parts: list[dict] = []

    def add(key: str, name: str, score: float | None, value: str, path: str, how: str) -> None:
        parts.append({"key": key, "label": name, "score": None if score is None else round(_clamp(score), 3),
                      "value": value, "path": path, "how": how})

    b = ix.get("NIFTY 500") or {}
    a, d = b.get("adv"), b.get("dec")
    add("breadth", "Breadth", (a - d) / (a + d) if a is not None and d is not None and a + d else None,
        f"{int(a)} up · {int(d)} down" if a is not None and d is not None else "no data", "/markets/breadth",
        "(advances − declines) ÷ (advances + declines), Nifty 500")
    n = (ix.get("NIFTY 50") or {}).get("pct")
    add("nifty", "Nifty 50", n / 1.0 if n is not None else None, f"{n:+.2f}%" if n is not None else "no data",
        "/markets/chart?symbol=NIFTY%2050", "today's change; ±1% counts in full")
    sec = [(ix.get(s["index"]) or {}).get("pct") for s in SECTORS]
    sec = [x for x in sec if x is not None]
    up, dn = sum(1 for x in sec if x > 0), sum(1 for x in sec if x < 0)
    add("sectors", "Sectors", (up - dn) / len(sec) if sec else None, f"{up} of {len(sec)} up" if sec else "no data",
        "/markets/sectors", "(sector indices up − down) ÷ sectors, the Sector Map's 20")
    v = ix.get("INDIA VIX") or {}
    vp = v.get("pct")
    add("vix", "Volatility (India VIX)", -vp / 5.0 if vp is not None else None,
        f"{v.get('last')} ({vp:+.2f}%)" if vp is not None else "no data", "/markets/chart?symbol=INDIA%20VIX",
        "VIX change reversed; a 5% rise counts in full as negative")
    s = oi_summary or {}
    lean = s.get("lean")
    add("fno", "F&O positioning", lean,
        f"{s.get('bullish', 0)} bullish · {s.get('bearish', 0)} bearish build-ups" if lean is not None else "no data",
        "/trading/oi-flow", "(long build-up + short covering − short build-up − long unwinding) ÷ their total")
    got = [p["score"] for p in parts if p["score"] is not None]
    score = round((sum(got) / len(got) + 1) * 50) if len(got) >= MIN_PARTS else None
    return {"score": score, "label": label(score), "parts": parts, "used": len(got),
            "note": "Average of the readings shown, from −1 to +1, as 0 to 100. A read of today so far, not a forecast or advice."}


def _sector_rows(ix: dict[str, dict]) -> list[dict]:
    out = []
    for s in SECTORS:
        x = ix.get(s["index"]) or {}
        if x.get("pct") is not None:
            out.append({"name": s["name"], "index": s["index"], "group": s["group"], "pct": x["pct"],
                        "adv": x.get("adv"), "dec": x.get("dec"), "w1": x.get("w1")})
    return sorted(out, key=lambda r: -r["pct"])


def pulse() -> dict[str, Any]:
    n = nse()
    jobs = {"indices": _POOL.submit(safe, n.all_indices), "oi": _POOL.submit(safe, oiflow.oi_flow),
            "fiidii": _POOL.submit(safe, n.fii_dii), "global": _POOL.submit(safe, global_cues)}
    got, errs = {}, []
    for k, f in jobs.items():
        v, e = f.result()
        got[k] = v
        if e:
            errs.append("%s: %s" % (k, e))
    ix = got["indices"] or {}
    oi = got["oi"] or {}
    errs += ["oi %s" % e for e in oi.get("errors") or []]
    stocks = [r for r in oi.get("rows") or [] if r["kind"] == "stock" and r.get("pct") is not None]
    by_pct = sorted(stocks, key=lambda r: -r["pct"])
    pick = lambda r: {k: r[k] for k in ("sym", "name", "ltp", "pct", "oi_pct", "cls")}  # noqa: E731
    top_cls = {c: [pick(r) for r in stocks if r["cls"] == c][:5] for c in oiflow.CLASSES[:4]}
    sources = [source("NSE all indices", PAGE_INDICES, "Nifty, Nifty 500 breadth, India VIX, sector indices")] if ix else []
    sources += oi.get("sources") or []
    if got["fiidii"]:
        sources.append(got["fiidii"]["source"])
    return {"mood": mood(ix, oi.get("summary")),
            "strip": [{"name": k, **{f: ix[k].get(f) for f in ("last", "pct", "chg", "adv", "dec")}} for k in STRIP if k in ix],
            "breadth": {"index": "NIFTY 500", "adv": (ix.get("NIFTY 500") or {}).get("adv"),
                        "dec": (ix.get("NIFTY 500") or {}).get("dec")},
            "sectors": _sector_rows(ix),
            "oi": {"summary": oi.get("summary"), "top": top_cls, "as_of": oi.get("as_of")},
            "movers": {"up": [pick(r) for r in by_pct[:6]], "down": [pick(r) for r in by_pct[::-1][:6]]},
            "fiidii": got["fiidii"], "global": got["global"], "sources": sources, "errors": errs,
            "clock": market_hours.clock()}
