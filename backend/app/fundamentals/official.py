"""Official (exchange-filed) data: storage format and merge rules.

Precedence, per figure and period: official XBRL filing > licensed import > Yahoo auto-fetch.
Consolidated statements win over standalone for the same period. Official filings are in INR, so if
the auto-fetched statements are in another reporting currency (e.g. Infosys in USD) those statements
are dropped rather than mixed; only currency-free valuation ratios are kept.
"""
from __future__ import annotations

import copy
from datetime import datetime, timezone

from .scoring import FINANCIALS


def empty() -> dict:
    return {"filings": [], "rows": {}, "shareholding": {}, "description": None}


def add_filing(store: dict, parsed: dict, filename: str, url: str = "", origin: str = "manual import") -> dict:
    """Merge one parsed XBRL file into the official store. Returns a summary for the UI."""
    store = copy.deepcopy(store or empty())
    consolidated = parsed["company"].get("consolidated")
    fid = f"xbrl-{len(store['filings']) + 1}"
    ends = sorted({p["period_end"] for p in parsed["periods"]} | {s["period"] for s in parsed["shareholding"]})
    store["filings"].append({"id": fid, "filename": filename, "url": url, "origin": origin, "imported_at": datetime.now(timezone.utc).isoformat(),
                             "consolidated": consolidated, "company": parsed["company"], "period_ends": ends})
    added = []
    for p in parsed["periods"]:
        key = f"{p['period_end']}|{p['months']}"
        cur = store["rows"].get(key)
        if cur and cur.get("consolidated") and consolidated is False:
            continue  # never let standalone overwrite consolidated
        fields = {k: v for k, v in p.items() if k not in ("period_end", "months")}
        store["rows"][key] = {**(cur or {}), **fields, "period_end": p["period_end"], "months": p["months"],
                              "source": fid, "consolidated": consolidated}
        added.append(key)
    for s in parsed["shareholding"]:
        store["shareholding"][s["period"]] = {**store["shareholding"].get(s["period"], {}), **{k: v for k, v in s.items() if k != "period"},
                                              "source": fid}
    return store, {"filing_id": fid, "periods_added": added, "shareholding_periods": [s["period"] for s in parsed["shareholding"]]}


def _label(end: str) -> str:
    y, m = int(end[:4]), int(end[5:7])
    return f"FY{y}" if m == 3 else f"FY{y}-{m:02d}"


def apply(payload: dict | None, store: dict, symbol: str, name: str, sector: str, sector_type: str) -> dict:
    p = copy.deepcopy(payload) if payload else {
        "symbol": symbol, "company_name": name, "sector": sector, "sector_type": sector_type, "unit": "INR crore",
        "annual": [], "quarterly": [], "sources": [], "business": {}, "data_gaps": [],
    }
    notes = []
    if p.get("unit") != "INR crore":
        notes.append(f"Auto-fetched statements were in {p.get('unit')}; replaced by official INR filings (not mixed).")
        p["annual"], p["quarterly"] = [], []
        p["unit"] = "INR crore"
        p["sources"] = [s for s in p.get("sources", []) if s["id"] != "yahoo-ts"]
    rows = store.get("rows", {})
    balance_only = {r["period_end"]: r for r in rows.values() if r["months"] == 0}
    annual = {r["period_end"]: dict(r) for r in p.get("annual", [])}
    for r in rows.values():
        if r["months"] != 12:
            continue
        fields = {k: v for k, v in r.items() if k not in ("months", "consolidated", "revenue_is_total_income")}
        bs = {k: v for k, v in balance_only.get(r["period_end"], {}).items() if k not in ("months", "consolidated", "period_end", "source")}
        base = annual.get(r["period_end"], {})
        annual[r["period_end"]] = {**base, **bs, **fields, "period": _label(r["period_end"])}
    for end, bs in balance_only.items():  # balance sheet filed without a 12-month P&L in the same file
        if end in annual and end[5:7] == "03":
            annual[end] = {**annual[end], **{k: v for k, v in bs.items() if k not in ("months", "consolidated")}}
    # dividends per share from official cash flow ÷ shares implied by EPS
    for a in annual.values():
        if a.get("dividends_paid") and a.get("eps") and a.get("net_profit"):
            shares = a["net_profit"] * 1e7 / a["eps"]
            if shares > 0:
                a["dps"] = a["dividends_paid"] * 1e7 / shares
        a.pop("dividends_paid", None)
        if sector_type in FINANCIALS and a.get("total_assets") and a.get("net_profit") and "roa_pct" not in a:
            a["roa_pct"] = a["net_profit"] / a["total_assets"] * 100
    p["annual"] = [annual[k] for k in sorted(annual)]
    q = {r["period_end"]: dict(r) for r in p.get("quarterly", [])}
    for r in rows.values():
        if r["months"] == 3:
            q[r["period_end"]] = {**q.get(r["period_end"], {}), **{k: v for k, v in r.items() if k not in ("months", "consolidated")},
                                  "period": r["period_end"]}
    p["quarterly"] = [q[k] for k in sorted(q)][-12:]
    if store.get("shareholding"):
        p["shareholding"] = [{"period": d, "promoter_pct": v.get("promoter_pct"), "pledged_pct_of_promoter": v.get("pledged_pct", 0.0)
                              if v.get("promoter_pct") is not None else v.get("pledged_pct"), "source": v.get("source")}
                             for d, v in sorted(store["shareholding"].items())]
    if store.get("description"):
        p.setdefault("business", {})["description"] = store["description"]["text"]
    ids = {s["id"] for s in p.get("sources", [])}
    for f in store.get("filings", []):
        if f["id"] not in ids:
            p.setdefault("sources", []).append({
                "id": f["id"], "title": f"Exchange XBRL filing ({'consolidated' if f['consolidated'] else 'standalone' if f['consolidated'] is False else 'type not stated'}): {f['filename']}",
                "date": (f["period_ends"] or [f["imported_at"][:10]])[-1], "url": f.get("url", "")})
    if store.get("description"):
        d = store["description"]
        p["sources"].append({"id": "official-desc", "title": f"Business description: {d.get('source') or 'annual report'}", "date": d.get("date", "")})
    gaps = list(p.get("data_gaps", []))
    if store.get("shareholding"):
        gaps = [g for g in gaps if "pledge" not in g]
    if store.get("description"):
        gaps = [g for g in gaps if "description" not in g]
    if len(p["annual"]) >= 10:
        gaps = [g for g in gaps if "history" not in g]
    if any(a.get("gnpa_pct") is not None for a in p["annual"]):
        gaps = [g for g in gaps if "GNPA" not in g]
    p["data_gaps"] = gaps
    p["official"] = {"filings": len(store.get("filings", [])), "annual_periods": sorted(r["period_end"] for r in rows.values() if r["months"] == 12),
                     "notes": notes}
    return p
