"""Investing-strategy fit. Each rule is pass / fail / missing; fit = passed / (passed + failed).
Fit describes compatibility with a style, not a recommendation. Quality, valuation and technical
trend are kept separate: e.g. Quality can pass while Value fails for the same company.
"""
from __future__ import annotations

from typing import Callable

from .scoring import FINANCIALS

R = tuple[str, Callable[[dict], bool | None], Callable[[dict], str]]


def _all(xs, pred, min_n):
    xs = [x for x in xs if x is not None]
    if len(xs) < min_n:
        return None
    return all(pred(x) for x in xs)


def _f(x, d=1, suf=""):
    return "n/a" if x is None else f"{x:.{d}f}{suf}"


def strategy_rules(sector_type: str) -> dict[str, list[R]]:
    fin = sector_type in FINANCIALS
    coffee = [
        ("Revenue growth ≥10% in every one of the last 10 years (min 10 yrs data)",
         lambda d: _all(d["rev_growth_all"][-10:], lambda g: g >= 10, 10) if len(d["rev_growth_all"]) >= 10 else None,
         lambda d: f"{len(d['rev_growth_all'])} yrs, min {_f(min(d['rev_growth_all']) if d['rev_growth_all'] else None)}%"),
    ]
    if fin:
        coffee += [("ROE ≥15% in every available year (min 5)", lambda d: _all(d["roe_all"], lambda x: x >= 15, 5),
                    lambda d: f"min ROE {_f(min(d['roe_all']) if d['roe_all'] else None)}%"),
                   ("Gross NPA < 3%", lambda d: None if d["latest"].get("gnpa_pct") is None else d["latest"]["gnpa_pct"] < 3,
                    lambda d: _f(d["latest"].get("gnpa_pct"), 2, "%"))]
    else:
        coffee += [("ROCE ≥15% in every available year (min 5)", lambda d: _all(d["roce_all"], lambda x: x >= 15, 5),
                    lambda d: f"min ROCE {_f(min(d['roce_all']) if d['roce_all'] else None)}%"),
                   ("Debt/equity < 1 in every available year (min 5)", lambda d: _all(d["de_all"], lambda x: x < 1, 5),
                    lambda d: f"max D/E {_f(max(d['de_all']) if d['de_all'] else None, 2)}"),
                   ("CFO/PAT ≥ 0.8 over 5 years", lambda d: None if d["cfo_to_pat_5y"] is None else d["cfo_to_pat_5y"] >= 0.8,
                    lambda d: _f(d["cfo_to_pat_5y"], 2, "x"))]
    coffee.append(("No promoter pledge", lambda d: None if d["pledge"] is None else d["pledge"] == 0, lambda d: _f(d["pledge"], 1, "%")))

    value = [
        ("P/E below sector median", lambda d: None if d["pe_vs_sector"] is None else d["pe_vs_sector"] < 1, lambda d: _f(d["pe_vs_sector"], 2, "x of sector")),
        ("P/E below own 5y median", lambda d: None if d["pe_vs_hist"] is None else d["pe_vs_hist"] < 1, lambda d: _f(d["pe_vs_hist"], 2, "x of 5y median")),
        ("P/B < 3" if not fin else "P/B < 2", lambda d: None if d["pb"] is None else d["pb"] < (2 if fin else 3), lambda d: _f(d["pb"], 2, "x")),
        ("Positive earnings (latest year)", lambda d: None if d["latest"].get("net_profit") is None else d["latest"]["net_profit"] > 0, lambda d: _f(d["latest"].get("net_profit"), 0)),
    ]
    if not fin:
        value.append(("Debt/equity < 1", lambda d: None if d["latest"].get("de") is None else d["latest"]["de"] < 1, lambda d: _f(d["latest"].get("de"), 2)))

    growth = [
        ("Revenue CAGR 3y ≥ 15%", lambda d: None if d["rev_cagr_3y"] is None else d["rev_cagr_3y"] >= 15, lambda d: _f(d["rev_cagr_3y"], 1, "%")),
        ("Profit CAGR 3y ≥ 15%", lambda d: None if d["pat_cagr_3y"] is None else d["pat_cagr_3y"] >= 15, lambda d: _f(d["pat_cagr_3y"], 1, "%")),
        ("Latest-year revenue growth ≥ 15%", lambda d: None if d["latest"].get("revenue_growth") is None else d["latest"]["revenue_growth"] >= 15, lambda d: _f(d["latest"].get("revenue_growth"), 1, "%")),
    ]
    quality = ([("ROE 5y avg ≥ 15%", lambda d: None if d["roe_avg5"] is None else d["roe_avg5"] >= 15, lambda d: _f(d["roe_avg5"], 1, "%")),
                ("ROA 5y avg ≥ 1.2%", lambda d: None if d["roa_avg5"] is None else d["roa_avg5"] >= 1.2, lambda d: _f(d["roa_avg5"], 2, "%")),
                ("Net NPA < 1%", lambda d: None if d["latest"].get("nnpa_pct") is None else d["latest"]["nnpa_pct"] < 1, lambda d: _f(d["latest"].get("nnpa_pct"), 2, "%"))]
               if fin else
               [("ROCE 5y avg ≥ 18%", lambda d: None if d["roce_avg5"] is None else d["roce_avg5"] >= 18, lambda d: _f(d["roce_avg5"], 1, "%")),
                ("Operating margin std ≤ 3 pp", lambda d: None if d["op_margin_std5"] is None else d["op_margin_std5"] <= 3, lambda d: _f(d["op_margin_std5"], 1, " pp")),
                ("Debt/equity < 0.5", lambda d: None if d["latest"].get("de") is None else d["latest"]["de"] < 0.5, lambda d: _f(d["latest"].get("de"), 2)),
                ("CFO/PAT ≥ 0.9 (5y)", lambda d: None if d["cfo_to_pat_5y"] is None else d["cfo_to_pat_5y"] >= 0.9, lambda d: _f(d["cfo_to_pat_5y"], 2, "x"))])
    dividend = [
        ("Dividend paid in each of last 5 years", lambda d: None if len([x for x in d["dps_all"][-5:] if x is not None]) < 5 else all(x > 0 for x in d["dps_all"][-5:]), lambda d: str(d["dps_all"][-5:])),
        ("Dividend yield ≥ 1.5%", lambda d: None if d["div_yield"] is None else d["div_yield"] >= 1.5, lambda d: _f(d["div_yield"], 2, "%")),
        ("Payout ratio ≤ 80%", lambda d: None if d["latest"].get("payout") is None else d["latest"]["payout"] <= 80, lambda d: _f(d["latest"].get("payout"), 0, "%")),
    ]
    if not fin:
        dividend.append(("Positive FCF in ≥80% of last 5 years", lambda d: None if d["fcf_positive_share"] is None else d["fcf_positive_share"] >= 0.8, lambda d: _f(d["fcf_positive_share"], 2)))
    garp = [
        ("PEG (P/E ÷ 3y profit CAGR) ≤ 1.5", lambda d: None if d["peg"] is None else d["peg"] <= 1.5, lambda d: _f(d["peg"], 2)),
        ("Profit CAGR 3y ≥ 12%", lambda d: None if d["pat_cagr_3y"] is None else d["pat_cagr_3y"] >= 12, lambda d: _f(d["pat_cagr_3y"], 1, "%")),
        ("ROE 5y avg ≥ 15%", lambda d: None if d["roe_avg5"] is None else d["roe_avg5"] >= 15, lambda d: _f(d["roe_avg5"], 1, "%")),
    ]
    momentum = [
        ("Price above 200-day average", lambda d: None if d["tech"].get("dma200") is None else d["tech"]["price"] > d["tech"]["dma200"], lambda d: f"{_f(d['tech'].get('price'), 2)} vs {_f(d['tech'].get('dma200'), 2)}"),
        ("6-month return beats Nifty 50", lambda d: None if d["tech"].get("ret_6m") is None or d["tech"].get("bench_ret_6m") is None else d["tech"]["ret_6m"] > d["tech"]["bench_ret_6m"], lambda d: f"{_f(d['tech'].get('ret_6m'), 1, '%')} vs {_f(d['tech'].get('bench_ret_6m'), 1, '%')}"),
        ("Within 15% of 52-week high", lambda d: None if d["tech"].get("from_high_pct") is None else d["tech"]["from_high_pct"] >= -15, lambda d: _f(d["tech"].get("from_high_pct"), 1, "%")),
    ]
    return {"Coffee Can": coffee, "Value": value, "Growth": growth, "Quality": quality, "Dividend": dividend, "GARP": garp, "Momentum": momentum}


EXPLAIN = {
    "Coffee Can": "Long-term consistency: a decade of ≥10% revenue growth with high return ratios, low leverage and clean governance — current growth alone is not enough.",
    "Value": "Cheap versus its own history and sector peers, with positive earnings and a sound balance sheet.",
    "Growth": "Rapid recent revenue and profit expansion, regardless of valuation.",
    "Quality": "High and stable returns on capital, low debt and earnings backed by cash.",
    "Dividend": "Consistent dividends, a reasonable yield and a payout the cash flows can sustain.",
    "GARP": "Growth at a reasonable price: decent growth and returns without an extreme P/E.",
    "Momentum": "Price trend and relative strength only — says nothing about business quality.",
}


def evaluate(sector_type: str, data: dict) -> list[dict]:
    out = []
    for name, rules in strategy_rules(sector_type).items():
        passed, failed, missing = [], [], []
        for rule, test, show in rules:
            try:
                res = test(data)
            except (TypeError, KeyError, IndexError, ValueError):
                res = None
            row = {"rule": rule, "value": show(data) if res is not None else None}
            (missing if res is None else passed if res else failed).append(row)
        decided = len(passed) + len(failed)
        fit = round(100 * len(passed) / decided) if decided and len(missing) <= len(rules) / 2 else None
        verdict = ("insufficient evidence" if fit is None else "strong fit" if fit >= 80 else "partial fit" if fit >= 50 else "poor fit")
        expl = EXPLAIN[name]
        if missing:
            expl += f" {len(missing)} condition(s) could not be checked for lack of data."
        if name == "Momentum" and data.get("tech", {}).get("mode") == "demo":
            expl += " Computed on DEMO synthetic prices — not meaningful for the real security."
        out.append({"name": name, "fit": fit, "verdict": verdict, "passed": passed, "failed": failed, "missing": missing, "explanation": expl})
    return out
