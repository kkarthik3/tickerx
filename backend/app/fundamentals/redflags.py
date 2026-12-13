"""Early-warning rules. Shown regardless of the overall score — a high score never hides a flag."""
from __future__ import annotations

from datetime import date, datetime, timezone

from .scoring import FINANCIALS


def flags(sector_type: str, ms: list[dict], stats: dict, inputs: dict, payload: dict, today: date | None = None) -> list[dict]:
    today = today or datetime.now(timezone.utc).date()
    out: list[dict] = []
    add = lambda sev, title, detail: out.append({"severity": sev, "title": title, "detail": detail})  # noqa: E731
    fin = sector_type in FINANCIALS
    last3 = ms[-3:]

    if not fin and len(last3) == 3 and all(m["cfo"] is not None and m["net_profit"] is not None for m in last3):
        pat_up = last3[2]["net_profit"] > last3[0]["net_profit"]
        cfo_down = last3[2]["cfo"] < last3[1]["cfo"] < last3[0]["cfo"]
        if pat_up and cfo_down:
            add("high", "Profit rising while operating cash flow falls",
                f"PAT {last3[0]['net_profit']:.0f} → {last3[2]['net_profit']:.0f}; CFO {last3[0]['cfo']:.0f} → {last3[1]['cfo']:.0f} → {last3[2]['cfo']:.0f} ({last3[0]['period']}–{last3[2]['period']})")
    if not fin and stats.get("cfo_to_pat_5y") is not None and stats["cfo_to_pat_5y"] < 0.6:
        add("medium", "Weak cash conversion", f"5-year CFO/PAT = {stats['cfo_to_pat_5y']:.2f} (< 0.6)")

    des = [m["de"] for m in last3]
    if not fin and len(des) == 3 and None not in des and des[0] < des[1] < des[2] and des[2] > 0.3:
        add("medium", "Debt/equity rising three years running", f"D/E {des[0]:.2f} → {des[1]:.2f} → {des[2]:.2f}")
    ics = [m["interest_coverage"] for m in last3]
    if not fin and len(ics) == 3 and None not in ics and ics[0] > ics[1] > ics[2]:
        add("high" if ics[2] < 3 else "medium", "Interest coverage deteriorating", f"EBIT/interest {ics[0]:.1f} → {ics[1]:.1f} → {ics[2]:.1f}")

    if inputs.get("pledge") is not None and inputs["pledge"] > 0:
        add("high" if inputs["pledge"] > 10 else "medium", "Promoter shares pledged", f"{inputs['pledge']:.1f}% of promoter holding pledged")
    if inputs.get("promoter_change") is not None and inputs["promoter_change"] <= -2:
        add("medium", "Promoter holding falling", f"{inputs['promoter_change']:+.1f} pp over the last 4 reported quarters")
    for g in payload.get("governance_notes", []):
        add("high", "Governance note (from imported source)", f"{g.get('text')} — {g.get('source', 'source not given')}")

    if not fin and len(last3) == 3 and all(m["op_margin"] is not None and m["revenue"] is not None for m in last3):
        if last3[2]["revenue"] > last3[0]["revenue"] and last3[0]["op_margin"] - last3[2]["op_margin"] >= 2:
            add("medium", "Revenue growing but operating margin shrinking",
                f"Operating margin {last3[0]['op_margin']:.1f}% → {last3[2]['op_margin']:.1f}% while revenue grew")
    if not fin and len(last3) == 3 and None not in [m["receivable_days"] for m in last3]:
        if last3[2]["receivable_days"] - last3[0]["receivable_days"] >= 20:
            add("medium", "Receivable days rising sharply", f"{last3[0]['receivable_days']:.0f} → {last3[2]['receivable_days']:.0f} days")

    if fin and ms and ms[-1].get("gnpa_pct") is not None and len(ms) >= 2 and ms[-2].get("gnpa_pct") is not None and ms[-1]["gnpa_pct"] - ms[-2]["gnpa_pct"] >= 0.5:
        add("high", "Asset quality deteriorating", f"Gross NPA {ms[-2]['gnpa_pct']:.2f}% → {ms[-1]['gnpa_pct']:.2f}%")

    if inputs.get("pe_vs_hist") is not None and inputs["pe_vs_hist"] >= 1.3:
        add("medium", "Expensive versus own history", f"P/E is {inputs['pe_vs_hist']:.2f}× its 5-year median")
    if inputs.get("pe_vs_sector") is not None and inputs["pe_vs_sector"] >= 1.3:
        add("medium", "Expensive versus sector", f"P/E is {inputs['pe_vs_sector']:.2f}× the sector median")

    # data quality
    if ms:
        end = date.fromisoformat(ms[-1]["period_end"])
        if (today - end).days > 455:
            add("medium", "Stale annual data", f"Latest annual period ends {end} ({(today - end).days} days ago)")
    v = payload.get("valuation") or {}
    if v.get("as_of"):
        age = (today - date.fromisoformat(v["as_of"])).days
        if age > 7:
            add("low", "Stale valuation data", f"Valuation as of {v['as_of']} ({age} days old)")
    if v.get("pe") and v.get("price") and ms and ms[-1].get("eps"):
        implied = v["price"] / ms[-1]["eps"]
        if abs(implied / v["pe"] - 1) > 0.15:
            add("low", "Conflicting valuation inputs",
                f"Reported P/E {v['pe']:.1f} vs price/latest-annual-EPS {implied:.1f} (may reflect TTM vs annual EPS)")
    annual = sorted(payload.get("annual", []), key=lambda r: r["period_end"])
    core = ("revenue", "net_profit", "equity") + (("gnpa_pct", "car_pct") if fin else ("cfo", "ebit", "interest", "total_debt"))
    missing_core = [k for k in core if annual and not isinstance(annual[-1].get(k), (int, float))]
    if missing_core:
        add("low", "Incomplete data", f"Latest year missing: {', '.join(missing_core)}")
    return out
