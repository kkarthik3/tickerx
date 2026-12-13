"""Financial metric calculations from imported statements. Missing inputs → None, never guessed."""
from __future__ import annotations

import statistics
from typing import Any

ROW = dict[str, Any]


def _g(r: ROW, k: str) -> float | None:
    v = r.get(k)
    return float(v) if isinstance(v, (int, float)) else None


def div(a: float | None, b: float | None) -> float | None:
    if a is None or b is None or b == 0:
        return None
    return a / b


def cagr(first: float | None, last: float | None, years: int) -> float | None:
    if first is None or last is None or years <= 0 or first <= 0 or last <= 0:
        return None
    return ((last / first) ** (1 / years) - 1) * 100


def yoy(series: list[float | None]) -> list[float | None]:
    out: list[float | None] = [None]
    for a, b in zip(series, series[1:]):
        out.append(None if a in (None, 0) or b is None or a < 0 else (b / a - 1) * 100)
    return out


def annual_metrics(annual: list[ROW]) -> list[ROW]:
    """Per-year derived metrics. ROE/ROCE use average of opening and closing balances when available."""
    rows = sorted(annual, key=lambda r: r["period_end"])
    out = []
    for i, r in enumerate(rows):
        prev = rows[i - 1] if i else None
        rev, ebitda, ebit, pat = _g(r, "revenue"), _g(r, "ebitda"), _g(r, "ebit"), _g(r, "net_profit")
        eq, debt, cash = _g(r, "equity"), _g(r, "total_debt"), _g(r, "cash")
        avg_eq = (eq + _g(prev, "equity")) / 2 if prev and eq is not None and _g(prev, "equity") is not None else eq
        ce = None if eq is None or debt is None else eq + debt
        prev_ce = None if not prev or _g(prev, "equity") is None or _g(prev, "total_debt") is None else _g(prev, "equity") + _g(prev, "total_debt")
        avg_ce = (ce + prev_ce) / 2 if ce is not None and prev_ce is not None else ce
        cfo, capex = _g(r, "cfo"), _g(r, "capex")
        m = {
            "period": r["period"], "period_end": r["period_end"], "source": r.get("source"),
            "revenue": rev, "net_profit": pat, "eps": _g(r, "eps"), "dps": _g(r, "dps"), "cfo": cfo,
            "op_margin": None if div(ebitda, rev) is None else div(ebitda, rev) * 100,
            "net_margin": None if div(pat, rev) is None else div(pat, rev) * 100,
            "roe": None if div(pat, avg_eq) is None else div(pat, avg_eq) * 100,
            "roce": None if div(ebit, avg_ce) is None else div(ebit, avg_ce) * 100,
            "de": div(debt, eq),
            "interest_coverage": div(ebit, _g(r, "interest")),
            "fcf": None if cfo is None or capex is None else cfo - abs(capex),
            "cfo_to_pat": div(cfo, pat),
            "receivable_days": None if div(_g(r, "receivables"), rev) is None else div(_g(r, "receivables"), rev) * 365,
            "inventory_days": None if div(_g(r, "inventory"), rev) is None else div(_g(r, "inventory"), rev) * 365,
            "payout": None if div(_g(r, "dps"), _g(r, "eps")) is None else div(_g(r, "dps"), _g(r, "eps")) * 100,
            "net_debt": None if debt is None or cash is None else debt - cash,
            # financial-sector metrics, passed through as reported
            "gnpa_pct": _g(r, "gnpa_pct"), "nnpa_pct": _g(r, "nnpa_pct"), "car_pct": _g(r, "car_pct"),
            "nim_pct": _g(r, "nim_pct"), "roa_pct": _g(r, "roa_pct"),
        }
        out.append(m)
    for key in ("revenue", "net_profit", "eps"):
        for m, g in zip(out, yoy([m[key] for m in out])):
            m[f"{key}_growth"] = g
    return out


def summary_stats(ms: list[ROW]) -> dict:
    """Multi-year aggregates used by scoring/strategy rules."""
    def vals(k, n=None):
        xs = [m[k] for m in ms[-n:]] if n else [m[k] for m in ms]
        return [x for x in xs if x is not None]

    def avg(k, n=5):
        v = vals(k, n)
        return statistics.fmean(v) if v else None

    n = len(ms)
    rev, pat = [m["revenue"] for m in ms], [m["net_profit"] for m in ms]
    cfo_sum, pat_sum = sum(vals("cfo", 5)), sum(vals("net_profit", 5))
    fcf = vals("fcf", 5)
    om = vals("op_margin", 5)
    return {
        "years": n,
        "rev_cagr_3y": cagr(rev[-4], rev[-1], 3) if n >= 4 else None,
        "rev_cagr_5y": cagr(rev[-6], rev[-1], 5) if n >= 6 else None,
        "pat_cagr_3y": cagr(pat[-4], pat[-1], 3) if n >= 4 else None,
        "pat_cagr_5y": cagr(pat[-6], pat[-1], 5) if n >= 6 else None,
        "rev_growth_positive_share": _share_pos(vals("revenue_growth")),
        "pat_growth_positive_share": _share_pos(vals("net_profit_growth")),
        "roce_avg5": avg("roce"), "roe_avg5": avg("roe"), "roa_avg5": avg("roa_pct"),
        "op_margin_avg5": statistics.fmean(om) if om else None,
        "op_margin_std5": statistics.pstdev(om) if len(om) >= 3 else None,
        "cfo_to_pat_5y": (cfo_sum / pat_sum) if pat_sum > 0 and vals("cfo", 5) else None,
        "fcf_positive_share": _share_pos(fcf),
        "latest": ms[-1] if ms else {},
        "roce_all": vals("roce"), "roe_all": vals("roe"), "de_all": vals("de"),
        "rev_growth_all": vals("revenue_growth"), "dps_all": [m["dps"] for m in ms],
    }


def _share_pos(xs: list[float]) -> float | None:
    return sum(1 for x in xs if x > 0) / len(xs) if xs else None
