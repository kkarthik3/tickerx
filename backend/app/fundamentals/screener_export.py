"""Importer for Screener.in "Export to Excel" files (the user exports; the app never fetches Screener).

The export's "Data Sheet" tab lists ~10–12 fiscal years of P&L, balance sheet, cash flow, share
count and year-end price, plus recent quarters, in ₹ crore. Sections are found by their header
labels and each section's "Report Date" row gives its period columns, so small layout differences
don't break parsing. Every derived figure is labelled with how it was calculated.

Status: built against the documented Data Sheet layout and tested on synthetic files; verify the
first real import against the Screener page.
"""
from __future__ import annotations

import io
import statistics
from datetime import date, datetime

from openpyxl import load_workbook

SECTIONS = {"profit & loss": "pl", "quarters": "q", "balance sheet": "bs", "cash flow": "cf", "price": "price", "derived": "derived", "meta": "meta"}
LABELS = {  # normalised label → field
    "sales": "revenue", "revenue": "revenue", "other income": "other_income", "depreciation": "depreciation",
    "interest": "interest", "profit before tax": "pbt", "tax": "tax", "net profit": "net_profit", "dividend amount": "dividend",
    "operating profit": "op_profit", "expenses": "expenses",
    "equity share capital": "share_capital", "reserves": "reserves", "borrowings": "borrowings", "other liabilities": "other_liabilities",
    "net block": "net_block", "capital work in progress": "cwip", "investments": "investments", "other assets": "other_assets",
    "receivables": "receivables", "inventory": "inventory", "cash & bank": "cash", "cash and bank": "cash",
    "no. of equity shares": "shares", "cash from operating activity": "cfo", "cash from investing activity": "cfi",
    "cash from financing activity": "cff", "adjusted equity shares in cr": "adj_shares_cr",
    "number of shares": "meta_shares", "face value": "face_value", "current price": "current_price", "market capitalization": "market_cap",
}


def _norm(v) -> str:
    return str(v or "").strip().lower().rstrip(":").strip()


def _num(v):
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _date(v):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return datetime.fromisoformat(str(v)[:10]).date()
    except ValueError:
        return None


def read_data_sheet(xlsx_bytes: bytes) -> dict:
    wb = load_workbook(io.BytesIO(xlsx_bytes), read_only=True, data_only=True)
    if "Data Sheet" not in wb.sheetnames:
        raise ValueError("not a Screener export: no 'Data Sheet' tab")
    ws = wb["Data Sheet"]
    company, section, dates = None, None, []
    out: dict = {"pl": {}, "q": {}, "bs": {}, "cf": {}, "price": {}, "derived": {}, "meta": {}}
    for row in ws.iter_rows(values_only=True):
        if not row or row[0] is None:
            continue
        label = _norm(row[0])
        if label == "company name":
            company = str(next((c for c in row[1:] if c), "")).strip()
            continue
        sec = next((v for k, v in SECTIONS.items() if label.startswith(k)), None)
        if sec:
            section = sec
            if sec == "price":  # the price row is itself the data row, aligned with the last dates
                out["price"] = {d.isoformat(): _num(v) for d, v in zip(dates_pl, row[1:]) if d and _num(v) is not None} if (dates_pl := out.get("_pl_dates")) else {}
            continue
        if label == "report date":
            dates = [_date(c) for c in row[1:]]
            if section == "pl":
                out["_pl_dates"] = dates
            continue
        f = LABELS.get(label)
        if not f or section is None:
            continue
        if section == "meta":
            out["meta"][f] = _num(next((c for c in row[1:] if c is not None), None))
            continue
        cols = out["_pl_dates"] if section in ("bs", "cf", "derived") and not dates else dates
        vals = {d.isoformat(): _num(v) for d, v in zip(cols, row[1:]) if d and _num(v) is not None}
        out[section][f] = vals
    out.pop("_pl_dates", None)
    out["company"] = company
    return out


def build_payload(sheet: dict, symbol: str, name: str, sector: str, sector_type: str, exported_on: str | None = None) -> dict:
    pl, bs, cf, q, derived, meta = sheet["pl"], sheet["bs"], sheet["cf"], sheet["q"], sheet["derived"], sheet["meta"]
    years = sorted(set(pl.get("revenue", {})) | set(pl.get("net_profit", {})))
    if len(years) < 3:
        raise ValueError(f"only {len(years)} annual periods found in the export")
    g = lambda d, f, y: (d.get(f) or {}).get(y)  # noqa: E731
    annual = []
    prev_fixed = None
    for y in years:
        row = {"period": f"FY{y[:4]}" if y[5:7] == "03" else f"FY{y[:4]}-{y[5:7]}", "period_end": y, "source": "screener-export"}
        for f in ("revenue", "net_profit", "interest", "receivables", "inventory", "cash", "cfo"):
            src = pl if f in ("revenue", "net_profit", "interest") else cf if f == "cfo" else bs
            v = g(src, f, y)
            if v is not None:
                row[f] = v
        pbt, intr, dep = g(pl, "pbt", y), g(pl, "interest", y), g(pl, "depreciation", y)
        if pbt is not None:
            row["ebit"] = pbt + (intr or 0.0)                       # calculated: PBT + interest
            if dep is not None:
                row["ebitda"] = row["ebit"] + dep                   # calculated: EBIT + depreciation
        sc, rs = g(bs, "share_capital", y), g(bs, "reserves", y)
        if sc is not None and rs is not None:
            row["equity"] = sc + rs
        if g(bs, "borrowings", y) is not None:
            row["total_debt"] = g(bs, "borrowings", y)
        fixed = None
        if g(bs, "net_block", y) is not None:
            fixed = g(bs, "net_block", y) + (g(bs, "cwip", y) or 0.0)
            if prev_fixed is not None and dep is not None:
                row["capex"] = max(0.0, fixed - prev_fixed + dep)   # calculated: Δ(net block + CWIP) + depreciation
        prev_fixed = fixed
        shares = None
        if g(derived, "adj_shares_cr", y):
            shares = g(derived, "adj_shares_cr", y) * 1e7
        elif g(bs, "shares", y):
            shares = g(bs, "shares", y)
        if shares and row.get("net_profit") is not None:
            row["eps"] = row["net_profit"] * 1e7 / shares
            if g(pl, "dividend", y) is not None:
                row["dps"] = g(pl, "dividend", y) * 1e7 / shares
        row["_shares"] = shares
        if sector_type in ("bank", "nbfc") and row.get("net_profit") is not None:
            total = (sc or 0) + (rs or 0) + (g(bs, "borrowings", y) or 0) + (g(bs, "other_liabilities", y) or 0)
            if total:
                row["roa_pct"] = row["net_profit"] / total * 100   # calculated: PAT / total liabilities & equity
        annual.append(row)

    # valuation: annual P/E from year-end price ÷ EPS, current P/E from current price ÷ trailing-4-quarter EPS
    pe_hist = []
    for r in annual:
        price = sheet["price"].get(r["period_end"])
        if price and r.get("eps") and r["eps"] > 0:
            pe_hist.append((r["period_end"], price / r["eps"]))
    q_np = q.get("net_profit", {})
    last4 = [q_np[k] for k in sorted(q_np)[-4:]]
    shares_now = (meta.get("meta_shares") or (annual[-1].get("_shares")))
    price_now = meta.get("current_price")
    pe = pb = None
    if price_now and shares_now and len(last4) == 4 and sum(last4) > 0:
        pe = price_now * shares_now / (sum(last4) * 1e7)
    eq = annual[-1].get("equity")
    if price_now and shares_now and eq:
        pb = price_now * shares_now / (eq * 1e7)
    last_div = annual[-1].get("dps")
    for r in annual:
        r.pop("_shares", None)
    recent = [v for _, v in pe_hist[-5:]]
    valuation = {
        "as_of": exported_on or date.today().isoformat(), "price": None, "pe": pe, "pb": pb, "ev_ebitda": None,
        "pe_5y_median": statistics.median(recent) if len(recent) >= 3 else None,
        "pe_history_points": len(recent), "pe_history_since": pe_hist[-5][0] if len(pe_hist) >= 5 else (pe_hist[0][0] if pe_hist else None),
        "sector_pe_median": None,
        "dividend_yield_pct": (last_div / price_now * 100) if (last_div and price_now) else None,
        "market_cap_inr_crore": meta.get("market_cap") or ((price_now * shares_now / 1e7) if price_now and shares_now else None),
    }
    quarterly = []
    for d in sorted(set(q.get("revenue", {})) | set(q_np))[-12:]:
        quarterly.append({"period": d, "period_end": d, "source": "screener-export",
                          **({"revenue": q["revenue"][d]} if d in q.get("revenue", {}) else {}),
                          **({"net_profit": q_np[d]} if d in q_np else {})})
    return {
        "symbol": symbol, "company_name": name, "sector": sector, "sector_type": sector_type, "unit": "INR crore",
        "import_source": "screener-export", "roll_valuation": True,
        "business": {"description": None},
        "annual": annual, "quarterly": quarterly, "valuation": valuation, "shareholding": [], "peers": [],
        "sources": [{"id": "screener-export", "title": f"Screener.in export of {sheet.get('company') or name} (compiled from company filings)",
                     "date": exported_on or date.today().isoformat(), "url": ""}],
        "data_gaps": ["business description", "promoter pledge & shareholding pattern"]
                     + (["GNPA / NNPA / capital adequacy / NIM"] if sector_type in ("bank", "nbfc") else []),
        "calculation_notes": ["EBIT = PBT + interest", "EBITDA = EBIT + depreciation",
                              "capex = Δ(net block + CWIP) + depreciation", "EPS = net profit ÷ adjusted shares",
                              "P/E history = year-end price ÷ EPS", "current P/E = current price ÷ trailing 4-quarter EPS"],
    }
