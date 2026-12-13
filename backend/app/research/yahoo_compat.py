"""Keeps MIT's Yahoo fundamentals importer working after Yahoo's December 2026 change, without editing
the ported module (``app.fundamentals.yahoo_fund``).

Observed (TCS.NS, INFY.NS, AAPL): ``annualTotalRevenue``, ``quarterlyTotalRevenue``,
``annualDilutedEPS``, ``annualEBITDA`` and the trailing P/E, P/B and market-cap series now come back
empty, while ``annualOperatingRevenue``, ``quarterlyOperatingRevenue``, net income, shares and the
balance-sheet / cash-flow series still answer. MIT returned "no fundamentals" for every stock.

- Revenue falls back to Yahoo's operating-revenue series (same filings, Yahoo's other label).
- EPS, when Yahoo gives none, is net income ÷ ordinary shares for the same fiscal year.
- P/E, sector P/E and market cap, when Yahoo gives none, come from NSE's quote page
  (``fill_valuation_from_nse``), with NSE named as their source.
When Yahoo serves the original series again, they win and nothing here changes the result.
"""
from __future__ import annotations

from datetime import date

from app.fundamentals.yahoo_fund import YahooFundamentals

REVENUE_FALLBACK = {"annualTotalRevenue": "annualOperatingRevenue", "quarterlyTotalRevenue": "quarterlyOperatingRevenue"}


class PlatformYahooFundamentals(YahooFundamentals):
    def timeseries(self, symbol: str, types: list[str], since: int = 1_262_304_000) -> dict[str, list[dict]]:
        extra = [REVENUE_FALLBACK[t] for t in types if t in REVENUE_FALLBACK]
        if "annualDilutedEPS" in types:
            extra += [t for t in ("annualNetIncome", "annualOrdinarySharesNumber") if t not in types]
        out = super().timeseries(symbol, list(dict.fromkeys(types + extra)), since)
        self.fallbacks: list[str] = []
        for t, alt in REVENUE_FALLBACK.items():
            if t in types and not out.get(t) and out.get(alt):
                out[t] = out[alt]
                self.fallbacks.append(f"{t} ← {alt}")
        if "annualDilutedEPS" in types and not out.get("annualDilutedEPS"):
            shares = {v["asOfDate"]: float(v["reportedValue"]["raw"]) for v in out.get("annualOrdinarySharesNumber") or []}
            eps = [{"asOfDate": v["asOfDate"], "currencyCode": v.get("currencyCode"),
                    "reportedValue": {"raw": float(v["reportedValue"]["raw"]) / shares[v["asOfDate"]]}}
                   for v in out.get("annualNetIncome") or [] if shares.get(v["asOfDate"])]
            if eps:
                out["annualDilutedEPS"] = eps
                self.fallbacks.append("annualDilutedEPS ← net income ÷ shares")
        return out

    def build(self, symbol: str, name: str, sector: str, peers: list[str] | None = None) -> dict | None:
        p = super().build(symbol, name, sector, peers)
        if p and getattr(self, "fallbacks", None):
            p["data_gaps"] = list(p.get("data_gaps", [])) + ["Yahoo no longer serves some series; used: " + "; ".join(self.fallbacks)]
        return p


def fill_valuation_from_nse(payload: dict, cls: dict) -> dict:
    """P/E, sector P/E, market cap (and the dividend yield / P/B they allow) from NSE when Yahoo has none."""
    v = dict(payload.get("valuation") or {})
    if v.get("pe") or not cls or not cls.get("pe"):
        return payload
    mcap_cr = (float(cls["mcap"]) / 1e7) if cls.get("mcap") else None
    v.update(pe=cls.get("pe"), as_of=date.today().isoformat(), source="nse-quote")
    if cls.get("sector_pe") and not v.get("sector_pe_median"):
        v["sector_pe_median"] = cls["sector_pe"]
    if mcap_cr and not v.get("market_cap_inr_crore"):
        v["market_cap_inr_crore"] = mcap_cr
    inr = (payload.get("reporting_currency") or "INR") == "INR"
    last = (payload.get("annual") or [{}])[-1]
    if mcap_cr and inr and not v.get("pb") and last.get("equity"):
        v["pb"] = mcap_cr / last["equity"]
    if mcap_cr and inr and v.get("dividend_yield_pct") is None and last.get("dps") and last.get("eps") and v["pe"]:
        price = v["pe"] * last["eps"]
        v["dividend_yield_pct"] = last["dps"] / price * 100 if price else None
    src = {"id": "nse-quote", "title": "NSE quote page (P/E, sector P/E, market cap)", "date": date.today().isoformat(),
           "url": "https://www.nseindia.com/get-quotes/equity?symbol=" + payload.get("symbol", "")}
    return {**payload, "valuation": v, "roll_valuation": False,
            "sources": [s for s in payload.get("sources", []) if s.get("id") != "nse-quote"] + [src]}
