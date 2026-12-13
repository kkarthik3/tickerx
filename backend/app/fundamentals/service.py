"""Builds the full fundamentals report (metrics table, score, strategy fit, red flags, history)."""
from __future__ import annotations

from typing import Any



from app.market_data.models import Candles
from . import metrics, redflags, scoring, simple, strategies

REQUIRED_TOP = ("symbol", "company_name", "sector_type", "unit", "annual", "sources")
SECTOR_TYPES = {"industrial", "bank", "nbfc", "insurance"}


def validate(payload: dict) -> list[str]:
    errs = [f"missing field '{k}'" for k in REQUIRED_TOP if k not in payload]
    if errs:
        return errs
    if payload["sector_type"] not in SECTOR_TYPES:
        errs.append(f"sector_type must be one of {sorted(SECTOR_TYPES)}")
    src_ids = {s.get("id") for s in payload["sources"]}
    for s in payload["sources"]:
        if not all(s.get(k) for k in ("id", "title", "date")):
            errs.append(f"source {s} needs id, title and date")
    for r in payload["annual"]:
        if "period" not in r or "period_end" not in r:
            errs.append(f"annual row missing period/period_end: {r}")
        if r.get("source") not in src_ids:
            errs.append(f"annual {r.get('period')}: source '{r.get('source')}' not in sources")
    return errs


def technicals(daily: Candles | None, bench: Candles | None) -> dict[str, Any]:
    if daily is None or len(daily) < 200:
        return {}
    c = daily.c
    t = {"price": float(c[-1]), "dma200": float(c[-200:].mean()), "mode": daily.mode,
         "ret_6m": float(c[-1] / c[-126] * 100 - 100) if len(c) > 126 else None,
         "from_high_pct": float(c[-1] / daily.h[-250:].max() * 100 - 100)}
    if bench is not None and len(bench) > 126:
        t["bench_ret_6m"] = float(bench.c[-1] / bench.c[-126] * 100 - 100)
    return t


METRIC_ROWS = [
    ("revenue", "Revenue", "unit", "As reported"), ("revenue_growth", "Revenue growth", "%", "YoY"),
    ("net_profit", "Net profit", "unit", "As reported"), ("net_profit_growth", "Profit growth", "%", "YoY"),
    ("eps", "EPS", "₹", "As reported"), ("op_margin", "Operating margin", "%", "EBITDA / revenue"),
    ("net_margin", "Net margin", "%", "PAT / revenue"), ("roe", "ROE", "%", "PAT / avg equity"),
    ("roce", "ROCE", "%", "EBIT / avg (equity + debt)"), ("de", "Debt / equity", "x", "Total debt / equity"),
    ("interest_coverage", "Interest coverage", "x", "EBIT / interest"), ("cfo", "Operating cash flow", "unit", "As reported"),
    ("fcf", "Free cash flow", "unit", "CFO − capex"), ("cfo_to_pat", "CFO / PAT", "x", "CFO / net profit"),
    ("receivable_days", "Receivable days", "days", "Receivables / revenue × 365"),
    ("inventory_days", "Inventory days", "days", "Inventory / revenue × 365"),
    ("dps", "Dividend / share", "₹", "As reported"), ("payout", "Payout ratio", "%", "DPS / EPS"),
    ("gnpa_pct", "Gross NPA", "%", "As reported"), ("nnpa_pct", "Net NPA", "%", "As reported"),
    ("car_pct", "Capital adequacy", "%", "As reported"), ("nim_pct", "Net interest margin", "%", "As reported"),
    ("roa_pct", "ROA", "%", "As reported"),
]
FIN_ONLY = {"gnpa_pct", "nnpa_pct", "car_pct", "nim_pct", "roa_pct"}
INDUSTRIAL_ONLY = {"op_margin", "roce", "de", "interest_coverage", "fcf", "cfo_to_pat", "receivable_days", "inventory_days"}


def build(payload: dict, imported_at: str, daily: Candles | None = None, bench: Candles | None = None,
          weights: dict | None = None) -> dict:
    st = payload["sector_type"]
    fin = st in scoring.FINANCIALS
    ms = metrics.annual_metrics(payload["annual"])
    stats = metrics.summary_stats(ms)
    sh = payload.get("shareholding", [])
    val = payload.get("valuation")
    sc = scoring.score(st, payload["annual"], stats, val, sh, weights)
    inp = scoring.inputs(stats, val, sh)

    pe, g3 = (val or {}).get("pe"), stats.get("pat_cagr_3y")
    data = {**stats, **{k: inp[k] for k in ("pledge", "pe_vs_hist", "pe_vs_sector", "pb")},
            "div_yield": (val or {}).get("dividend_yield_pct"), "peg": pe / g3 if pe and g3 and g3 > 0 else None,
            "tech": technicals(daily, bench)}
    strat = strategies.evaluate(st, data)
    rf = redflags.flags(st, ms, stats, inp, payload)

    # score history: quality-only score as each fiscal year would have looked (valuation history not available)
    history = []
    for i in range(3, len(payload["annual"]) + 1):
        sub = sorted(payload["annual"], key=lambda r: r["period_end"])[:i]
        sms = metrics.annual_metrics(sub)
        s = scoring.score(st, sub, metrics.summary_stats(sms), None, [], weights, include_valuation=False)
        history.append({"as_of": sub[-1]["period"], "score": s["score"], "confidence": s["confidence"]})

    src = {s["id"]: s for s in payload["sources"]}
    keep = [r for r in METRIC_ROWS if not (fin and r[0] in INDUSTRIAL_ONLY) and not (not fin and r[0] in FIN_ONLY)]
    table = {
        "periods": [m["period"] for m in ms],
        "rows": [{"key": k, "label": lab, "unit": payload["unit"] if u == "unit" else u, "formula": f,
                  "values": [None if m.get(k) is None else round(m[k], 2) for m in ms],
                  "source": ", ".join(sorted({src[m["source"]]["title"] for m in ms if m.get("source") in src}))}
                 for k, lab, u, f in keep],
    }
    return {
        "available": True, "imported_at": imported_at,
        "company": {"name": payload["company_name"], "sector": payload.get("sector"), "sector_type": st, "unit": payload["unit"],
                    "business": payload.get("business"), "fictional": bool(payload.get("fictional")),
                    "auto_source": payload.get("auto_source"), "reporting_currency": payload.get("reporting_currency"),
                    "data_gaps": payload.get("data_gaps", [])},
        "metric_table": table, "stats": {k: v for k, v in stats.items() if not isinstance(v, (list, dict))},
        "valuation": val, "peers": payload.get("peers", []), "score": sc, "strategies": strat, "red_flags": rf,
        "score_history": history, "sources": payload["sources"], "quarterly": payload.get("quarterly", []),
        "official": payload.get("official"),
        "simple": simple.report_card(stats, val, st, rf, strat, ms, sh, payload.get("unit", "INR crore")),
        "import_source": payload.get("import_source") or payload.get("auto_source"),
    }


