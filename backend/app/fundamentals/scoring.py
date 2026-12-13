"""Transparent, sector-adjusted company score out of 100.

Each metric maps to a subscore in [0, 1] by linear interpolation between a "poor" and a "good"
threshold (clipped). A component's points = weight × mean(available subscores × metric weight).
Missing metrics are excluded and reduce CONFIDENCE (= available metric weight / total metric weight).
A component with no available metric scores n/a and its weight is redistributed proportionally.
No score is produced when essential data is missing (see ESSENTIAL).
"""
from __future__ import annotations

from dataclasses import dataclass

DEFAULT_WEIGHTS = {
    "business_quality": 20, "financial_strength": 20, "growth_consistency": 15,
    "cash_flow_quality": 15, "valuation": 15, "risk_governance": 15,
}
LABELS = {
    "business_quality": "Business quality", "financial_strength": "Financial strength",
    "growth_consistency": "Growth consistency", "cash_flow_quality": "Cash flow quality",
    "valuation": "Valuation attractiveness", "risk_governance": "Risk & governance",
}
FINANCIALS = {"bank", "nbfc", "insurance"}


@dataclass(frozen=True)
class Rule:
    key: str
    label: str
    poor: float
    good: float
    unit: str = ""
    w: float = 1.0


def lin(x: float, poor: float, good: float) -> float:
    t = (x - poor) / (good - poor)
    return max(0.0, min(1.0, t))


def rules_for(sector_type: str) -> dict[str, list[Rule]]:
    if sector_type in FINANCIALS:
        # Banks/NBFCs: asset quality & capital replace industrial leverage/cash-flow ratios.
        return {
            "business_quality": [Rule("roa_avg5", "ROA 5y avg", 0.5, 1.8, "%"), Rule("roe_avg5", "ROE 5y avg", 8, 17, "%"),
                                 Rule("nim", "Net interest margin", 2.5, 4.5, "%")],
            "financial_strength": [Rule("car", "Capital adequacy", 11, 18, "%"), Rule("gnpa", "Gross NPA", 8, 1, "%"),
                                   Rule("nnpa", "Net NPA", 3, 0.3, "%")],
            "growth_consistency": [Rule("rev_cagr_3y", "Total income CAGR 3y", 0, 18, "%"),
                                   Rule("pat_cagr_3y", "Profit CAGR 3y", 0, 20, "%"),
                                   Rule("pat_growth_positive_share", "Years with profit growth", 0.4, 1.0, "")],
            "cash_flow_quality": [],  # operating cash flow is not meaningful for lenders → n/a, weight redistributed
            "valuation": [Rule("pb", "P/B", 4.5, 1.0, "x"), Rule("pe_vs_hist", "P/E vs 5y median", 1.5, 0.8, "x"),
                          Rule("pe_vs_sector", "P/E vs sector median", 1.5, 0.8, "x")],
            "risk_governance": [Rule("pledge", "Promoter pledge (% of holding)", 20, 0, "%"),
                                Rule("promoter_change", "Promoter holding change 1y", -5, 0, "pp")],
        }
    return {
        "business_quality": [Rule("roce_avg5", "ROCE 5y avg", 8, 25, "%"), Rule("roe_avg5", "ROE 5y avg", 8, 22, "%"),
                             Rule("op_margin_std5", "Operating margin stability (std)", 8, 1, "pp")],
        "financial_strength": [Rule("de", "Debt / equity", 1.5, 0.1, "x"), Rule("interest_coverage", "Interest coverage", 1.5, 10, "x")],
        "growth_consistency": [Rule("rev_cagr_3y", "Revenue CAGR 3y", 0, 15, "%"), Rule("pat_cagr_3y", "Profit CAGR 3y", 0, 18, "%"),
                               Rule("rev_growth_positive_share", "Years with revenue growth", 0.4, 1.0, "")],
        "cash_flow_quality": [Rule("cfo_to_pat_5y", "CFO / PAT (5y cumulative)", 0.5, 1.0, "x"),
                              Rule("fcf_positive_share", "Years with positive FCF", 0.2, 1.0, "")],
        "valuation": [Rule("pe_vs_hist", "P/E vs 5y median", 1.5, 0.8, "x"), Rule("pe_vs_sector", "P/E vs sector median", 1.5, 0.8, "x"),
                      Rule("ev_ebitda", "EV/EBITDA", 30, 8, "x")],
        "risk_governance": [Rule("pledge", "Promoter pledge (% of holding)", 20, 0, "%"),
                            Rule("promoter_change", "Promoter holding change 1y", -5, 0, "pp")],
    }


ESSENTIAL = "≥3 annual periods with revenue, net profit and equity"


def inputs(stats: dict, valuation: dict | None, shareholding: list[dict]) -> dict:
    latest = stats.get("latest") or {}
    v = valuation or {}
    pe, pe_m, pe_s = v.get("pe"), v.get("pe_5y_median"), v.get("sector_pe_median")
    sh = sorted(shareholding or [], key=lambda x: x["period"])
    pledge = sh[-1].get("pledged_pct_of_promoter") if sh else None
    change = (sh[-1]["promoter_pct"] - sh[-5]["promoter_pct"]) if len(sh) >= 5 and sh[-1].get("promoter_pct") is not None and sh[-5].get("promoter_pct") is not None else None
    return {
        **{k: stats.get(k) for k in ("roce_avg5", "roe_avg5", "roa_avg5", "op_margin_std5", "rev_cagr_3y", "pat_cagr_3y",
                                     "rev_growth_positive_share", "pat_growth_positive_share", "cfo_to_pat_5y", "fcf_positive_share")},
        "de": latest.get("de"), "interest_coverage": latest.get("interest_coverage"),
        "nim": latest.get("nim_pct"), "car": latest.get("car_pct"), "gnpa": latest.get("gnpa_pct"), "nnpa": latest.get("nnpa_pct"),
        "pe_vs_hist": pe / pe_m if pe and pe_m else None,
        "pe_vs_sector": pe / pe_s if pe and pe_s else None,
        "ev_ebitda": v.get("ev_ebitda"), "pb": v.get("pb"),
        "pledge": pledge, "promoter_change": change,
    }


def score(sector_type: str, annual: list[dict], stats: dict, valuation: dict | None, shareholding: list[dict],
          weights: dict[str, float] | None = None, include_valuation: bool = True) -> dict:
    weights = {**DEFAULT_WEIGHTS, **(weights or {})}
    if not include_valuation:
        weights["valuation"] = 0
    ok = [r for r in annual if all(isinstance(r.get(k), (int, float)) for k in ("revenue", "net_profit", "equity"))]
    method = f"sector-adjusted ({'financials' if sector_type in FINANCIALS else 'industrial'} rule set), linear thresholds"
    if len(ok) < 3:
        return {"score": None, "confidence": 0, "reason": f"Essential data missing: need {ESSENTIAL}; have {len(ok)}.",
                "method": method, "components": []}
    x = inputs(stats, valuation, shareholding)
    comps, total_w, avail_w = [], 0.0, 0.0
    for name, rules in rules_for(sector_type).items():
        ms = []
        for r in rules:
            val = x.get(r.key)
            sub = None if val is None else lin(val, r.poor, r.good)
            total_w += r.w * (weights[name] > 0)
            if sub is not None and weights[name] > 0:
                avail_w += r.w
            ms.append({"key": r.key, "label": r.label, "value": None if val is None else round(val, 3), "unit": r.unit,
                       "subscore": None if sub is None else round(sub, 3), "rule": f"0 at {r.poor}{r.unit}, full at {r.good}{r.unit}"})
        av = [m for m in ms if m["subscore"] is not None]
        frac = sum(m["subscore"] for m in av) / len(av) if av else None
        comps.append({"name": name, "label": LABELS[name], "weight": weights[name], "fraction": frac, "metrics": ms,
                      "not_applicable": not rules})
    usable = [c for c in comps if c["fraction"] is not None and c["weight"] > 0]
    uw = sum(c["weight"] for c in usable)
    if not usable or uw == 0:
        return {"score": None, "confidence": 0, "reason": "No scorable metrics available.", "method": method, "components": comps}
    scale = sum(weights.values()) / uw  # redistribute weight of n/a components
    for c in comps:
        c["points"] = None if c["fraction"] is None or c["weight"] == 0 else round(c["fraction"] * c["weight"], 1)
    s = sum(c["fraction"] * c["weight"] for c in usable) * scale / sum(weights.values()) * 100
    conf = round(100 * avail_w / total_w) if total_w else 0
    missing = [m["label"] for c in comps for m in c["metrics"] if m["value"] is None and c["weight"] > 0]
    return {"score": round(s), "confidence": conf, "method": method, "components": comps, "weights": weights,
            "missing": missing, "redistributed": [c["label"] for c in comps if c["fraction"] is None and c["weight"] > 0],
            "reason": None}
