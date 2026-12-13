"""Auto-fetch fundamentals from Yahoo Finance (UNOFFICIAL) into the app's import schema.

What Yahoo's open timeseries endpoint gives (no login/cookies): ~4 fiscal years of annual
statements, recent quarters and quarterly valuation history (P/E, P/B, EV/EBITDA since ~2022). What it does NOT give:
promoter pledge, NSE shareholding pattern, GNPA/NNPA/CAR/NIM for banks, or 10-year history — those
stay "missing" (and lower confidence) rather than being estimated.

Values are kept in the company's REPORTING currency (e.g. Infosys reports in USD). Ratios used by
the score are currency-independent. Imported (licensed) data always takes precedence over this.
"""
from __future__ import annotations

import statistics
import time
from datetime import date

import httpx

from app.market_data.providers.yahoo import ysym

UA = {"User-Agent": "Mozilla/5.0 (Macintosh) MarketTerminal/0.1", "Accept": "application/json"}
TS_URL = "https://query1.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/{sym}"

ANNUAL = {  # schema field → Yahoo series
    "revenue": "annualTotalRevenue", "ebitda": "annualEBITDA", "ebit": "annualEBIT", "net_profit": "annualNetIncome",
    "interest": "annualInterestExpense", "total_debt": "annualTotalDebt", "cash": "annualCashAndCashEquivalents",
    "equity": "annualStockholdersEquity", "cfo": "annualOperatingCashFlow", "capex": "annualCapitalExpenditure",
    "eps": "annualDilutedEPS", "receivables": "annualAccountsReceivable", "inventory": "annualInventory",
    "payables": "annualAccountsPayable", "_dividends": "annualCashDividendsPaid", "_shares": "annualOrdinarySharesNumber",
    "_assets": "annualTotalAssets",
}
QUARTERLY = {"revenue": "quarterlyTotalRevenue", "net_profit": "quarterlyNetIncome", "ebitda": "quarterlyEBITDA"}
VALUATION = ["trailingPeRatio", "trailingPbRatio", "trailingEnterprisesValueEBITDARatio", "trailingMarketCap"]
PER_SHARE = {"eps"}

BANKS = {"HDFCBANK", "ICICIBANK", "SBIN", "AXISBANK", "KOTAKBANK", "INDUSINDBK"}
NBFC = {"BAJFINANCE", "BAJAJFINSV", "SHRIRAMFIN", "JIOFIN"}
INSURANCE = {"HDFCLIFE", "SBILIFE"}


def sector_type(symbol: str) -> str:
    return "bank" if symbol in BANKS else "nbfc" if symbol in NBFC else "insurance" if symbol in INSURANCE else "industrial"


class YahooFundamentals:
    def __init__(self, client: httpx.Client | None = None):
        self.client = client or httpx.Client(timeout=20, headers=UA, follow_redirects=True)

    # ---------- raw fetches ----------
    def timeseries(self, symbol: str, types: list[str], since: int = 1_262_304_000) -> dict[str, list[dict]]:
        r = self.client.get(TS_URL.format(sym=ysym(symbol)),
                            params={"type": ",".join(types), "period1": since, "period2": int(time.time())})
        r.raise_for_status()
        out: dict[str, list[dict]] = {}
        for item in (r.json().get("timeseries") or {}).get("result") or []:
            t = item["meta"]["type"][0]
            out[t] = [v for v in (item.get(t) or []) if v and v.get("reportedValue")]
        return out

    _pe_cache: dict[str, tuple[float, float | None]] = {}

    def latest_pe(self, symbol: str) -> float | None:
        hit = self._pe_cache.get(symbol)
        if hit and time.time() - hit[0] < 86400:
            return hit[1]
        v = self._latest_pe(symbol)
        self._pe_cache[symbol] = (time.time(), v)
        return v

    def _latest_pe(self, symbol: str) -> float | None:
        try:
            s = self.timeseries(symbol, ["trailingPeRatio"], since=int(time.time()) - 200 * 86400).get("trailingPeRatio") or []
            return float(s[-1]["reportedValue"]["raw"]) if s else None
        except (httpx.HTTPError, ValueError, KeyError):
            return None

    # ---------- schema ----------
    def build(self, symbol: str, name: str, sector: str, peers: list[str] | None = None) -> dict | None:
        ts = self.timeseries(symbol, list(ANNUAL.values()) + list(QUARTERLY.values()) + VALUATION)
        rev = ts.get("annualTotalRevenue") or []
        if not rev:
            return None
        currency = rev[-1].get("currencyCode") or "INR"
        scale, unit = (1e7, f"{currency} crore") if currency == "INR" else (1e6, f"{currency} million")
        today = date.today().isoformat()

        def series(field_map: dict) -> dict[str, dict]:
            rows: dict[str, dict] = {}
            for field, ytype in field_map.items():
                for v in ts.get(ytype) or []:
                    raw = float(v["reportedValue"]["raw"])
                    row = rows.setdefault(v["asOfDate"], {})
                    row[field] = raw if (field in PER_SHARE or field.startswith("_")) else raw / scale
            return rows

        annual = []
        st = sector_type(symbol)
        for d, row in sorted(series(ANNUAL).items()):
            y, m = int(d[:4]), int(d[5:7])
            out = {"period": f"FY{y}" if m == 3 else f"FY{y}-{m:02d}", "period_end": d, "source": "yahoo-ts"}
            for k, v in row.items():
                if not k.startswith("_"):
                    out[k] = v
            if "capex" in out:
                out["capex"] = abs(out["capex"])
            div, sh = row.get("_dividends"), row.get("_shares")
            if div is not None and sh:
                out["dps"] = abs(div) / sh  # reporting currency per share
            if st in ("bank", "nbfc") and row.get("_assets") and "net_profit" in out:
                out["roa_pct"] = out["net_profit"] * scale / row["_assets"] * 100
            annual.append(out)

        quarterly = [{"period": d, "period_end": d, "source": "yahoo-ts", **row} for d, row in sorted(series(QUARTERLY).items())][-8:]

        def last(t):
            s = ts.get(t) or []
            return (float(s[-1]["reportedValue"]["raw"]), s[-1]["asOfDate"]) if s else (None, None)

        pe, pe_date = last("trailingPeRatio")
        pb, _ = last("trailingPbRatio")
        ev, _ = last("trailingEnterprisesValueEBITDARatio")
        mcap, _ = last("trailingMarketCap")
        pe_hist = [float(v["reportedValue"]["raw"]) for v in ts.get("trailingPeRatio") or [] if v["reportedValue"]["raw"] > 0]
        # dividend yield = dividends paid (last FY) / market cap, only when both are in INR
        divs = ts.get("annualCashDividendsPaid") or []
        dy = (abs(float(divs[-1]["reportedValue"]["raw"])) / mcap) if (divs and mcap and currency == "INR") else None
        peer_pes = []
        for p in peers or []:
            if p != symbol:
                v = self.latest_pe(p)
                if v and v > 0:
                    peer_pes.append({"symbol": p, "pe": round(v, 1)})
        valuation = {
            "as_of": pe_date or today, "pe": pe, "pb": pb, "ev_ebitda": ev,
            "pe_5y_median": statistics.median(pe_hist) if len(pe_hist) >= 4 else None,
            "pe_history_points": len(pe_hist), "pe_history_since": (ts.get("trailingPeRatio") or [{}])[0].get("asOfDate"),
            "sector_pe_median": statistics.median([x["pe"] for x in peer_pes] + ([pe] if pe else [])) if len(peer_pes) >= 2 else None,
            "dividend_yield_pct": dy * 100 if dy is not None else None,
            "market_cap_inr_crore": mcap / 1e7 if mcap else None,
        }
        return {
            "symbol": symbol, "company_name": name, "sector": sector, "sector_type": st, "unit": unit,
            "auto_source": "yahoo", "reporting_currency": currency,
            "business": {"description": None},
            "annual": annual, "quarterly": quarterly, "valuation": valuation, "shareholding": [],
            "peers": peer_pes,
            "sources": [
                {"id": "yahoo-ts", "title": "Yahoo Finance financial statements (unofficial; aggregated from company filings)",
                 "date": today, "url": f"https://finance.yahoo.com/quote/{ysym(symbol)}/financials"},
                {"id": "yahoo-valuation", "title": "Yahoo Finance valuation history (unofficial)", "date": today,
                 "url": f"https://finance.yahoo.com/quote/{ysym(symbol)}/key-statistics"},
            ],
            "data_gaps": ["business description (import from a licensed source)", "promoter pledge & shareholding pattern",
                          "history beyond ~4 fiscal years"]
                         + (["GNPA / NNPA / capital adequacy / NIM (not on Yahoo)"] if st in ("bank", "nbfc") else []),
        }
