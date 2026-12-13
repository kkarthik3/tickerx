"""Parser for official exchange XBRL filings (NSE/BSE, SEBI LODR) — financial results and
shareholding pattern.

Files are downloaded by the user from the exchange website and imported here; the app never fetches
from exchange sites. Facts are read from XBRL instance documents by element local-name (Ind-AS /
SEBI taxonomies), with their reporting periods taken from the XBRL contexts — so a Q4 filing yields
both the quarter (3-month context) and the full year (12-month context), and balance-sheet items
come from instant contexts.

Status: element-name mapping follows the published taxonomy naming; it has been tested on synthetic
SEBI-style files, not yet on a broad set of real filings. Every import returns exactly what it
extracted and what it could not, so results can be checked against the filing's PDF.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date

from defusedxml import ElementTree as ET  # rejects entity-expansion / external-entity attacks

CRORE = 1e7

# field → ordered list of local-name regexes (first match wins). Matching is case-insensitive.
DURATION = {
    "revenue": [r"^revenuefromoperations$"],
    "other_income": [r"^otherincome$"],
    "total_income": [r"^(total)?income$"],
    "interest_earned": [r"^interestearned$"],
    "interest": [r"^financecosts?$", r"^interestexpended$"],
    "depreciation": [r"^depreciation(depletion)?andamorti[sz]ationexpenses?$"],
    "pbt": [r"^profit(loss)?beforetax$", r"^profit(loss)?fromordinaryactivitiesbeforetax$"],
    "tax": [r"^taxexpenses?$"],
    "net_profit_owners": [r"^profit(or)?(loss)?attributabletoownersofparent$", r"^profitlossattributabletoownersofparent$"],
    "net_profit": [r"^profit(loss)?forperiod$", r"^netprofit(loss)?fortheperiod$", r"^profit(loss)?fortheperiod$"],
    "eps_diluted": [r"^diluted.*pershare.*continuinganddiscontinued", r"^diluted.*earnings.*pershare$", r"^diluted.*earnings.*pershare(?!.*discontinuedoperations$)", r"^dilutedeps"],
    "eps_basic": [r"^basic.*pershare.*continuinganddiscontinued", r"^basic.*earnings.*pershare$", r"^basic.*earnings.*pershare(?!.*discontinuedoperations$)", r"^basiceps"],
    "cfo": [r"^cashflowsfrom(used)?in(used)?operatingactivities$", r"^netcash(flows)?from(used)?inoperatingactivities$"],
    "capex": [r"^purchaseofpropertyplantandequipment", r"^paymentsforpropertyplantandequipment"],
    "dividends_paid": [r"^dividendspaid"],
}
INSTANT = {
    "equity": [r"^equityattributabletoownersofparent$", r"^totalequity$", r"^equity$"],
    "borrowings_noncurrent": [r"^borrowingsnoncurrent$"],
    "borrowings_current": [r"^borrowingscurrent$"],
    "borrowings": [r"^borrowings$"],
    "cash": [r"^cashandcashequivalents$"],
    "receivables": [r"^tradereceivablescurrent$", r"^tradereceivables$"],
    "inventory": [r"^inventories$"],
    "payables": [r"^tradepayablescurrent$", r"^tradepayables$"],
    "total_assets": [r"^assets$", r"^totalassets$"],
}
RATIOS = {  # banks/NBFCs report these in their results; taken as reported (percent)
    "gnpa_pct": [r"grossnpa.*(percent|ratio)", r"percentageofgrossnpa", r"grossnonperformingassets.*(percent|ratio)",
                 r"percentageofgrossnonperforming", r"gnpa(ratio|percent)"],
    "nnpa_pct": [r"netnpa.*(percent|ratio)", r"percentageofnetnpa", r"netnonperformingassets.*(percent|ratio)",
                 r"percentageofnetnonperforming", r"nnpa(ratio|percent)"],
    "car_pct": [r"capitaladequacyratio", r"crar", r"capitaltoriskweightedassetsratio"],
    "roa_pct": [r"returnonassets"],
}
COMPANY = {"symbol": [r"^(nse)?symbol$"], "scrip_code": [r"^scripcode$"], "name": [r"^nameofthecompany$", r"^companyname$"],
           "isin": [r"^isin$"], "nature": [r"standaloneconsolidated$", r"^natureofreport"]}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _match(name: str, table: dict[str, list[str]]) -> str | None:
    m = _match_rank(name, table)
    return m[0] if m else None


def _match_rank(name: str, table: dict[str, list[str]]) -> tuple[str, int] | None:
    """(field, rank): rank = index of the first pattern that matched; lower = more preferred variant."""
    n = name.lower()
    for field, pats in table.items():
        for i, p in enumerate(pats):
            if re.search(p, n):
                return field, i
    return None


def parse(xml_bytes: bytes) -> dict:
    root = ET.fromstring(xml_bytes)
    if _local(root.tag) != "xbrl":
        raise ValueError("not an XBRL instance document (root element is not <xbrl>)")

    # ---- contexts: id → (kind, start, end, dimension members) ----
    contexts: dict[str, dict] = {}
    for ctx in root:
        if _local(ctx.tag) != "context":
            continue
        cid = ctx.get("id")
        period = next((c for c in ctx if _local(c.tag) == "period"), None)
        members = [m.text or "" for m in ctx.iter() if _local(m.tag) in ("explicitMember", "typedMember")] + \
                  [m.get("dimension", "") for m in ctx.iter() if _local(m.tag) == "explicitMember"]
        if period is None:
            continue
        vals = {_local(p.tag): (p.text or "").strip() for p in period}
        if "instant" in vals:
            contexts[cid] = {"kind": "instant", "end": vals["instant"], "members": members}
        elif "startDate" in vals and "endDate" in vals:
            s, e = date.fromisoformat(vals["startDate"][:10]), date.fromisoformat(vals["endDate"][:10])
            contexts[cid] = {"kind": "duration", "start": s.isoformat(), "end": e.isoformat(),
                             "months": round(((e - s).days + 1) / 30.44), "members": members}

    company: dict[str, str] = {}
    durations: dict[tuple[str, int], dict] = defaultdict(dict)   # (period_end, months) → field → value
    instants: dict[str, dict] = defaultdict(dict)                # date → field → value
    ratios: dict[str, dict] = defaultdict(dict)                  # period_end → field → value
    promoter: dict[str, dict] = defaultdict(dict)                # date → {promoter_pct, pledged_pct}
    matched, unmatched = set(), set()
    rank: dict[tuple, int] = {}

    def put(bucket: dict, key, field: str, r: int, val: float) -> None:
        k = (id(bucket), key, field)
        if field not in bucket[key] or r < rank.get(k, 99):
            bucket[key][field] = val
            rank[k] = r

    for el in root:
        name = _local(el.tag)
        if name in ("context", "unit", "schemaRef") or el.text is None:
            continue
        text = el.text.strip()
        ctx = contexts.get(el.get("contextRef", ""))
        f = _match(name, COMPANY)
        if f:
            company.setdefault(f, text)
            continue
        if ctx is None:
            continue
        try:
            val = float(text)
        except ValueError:
            continue
        dimensional = bool(ctx["members"])
        low = name.lower()
        # shareholding pattern: promoter & pledge percentages live in promoter-member contexts
        mem = " ".join(ctx["members"]).lower()
        if "promoter" in mem and "percent" in low and 0 <= val <= 100:
            key = "pledged_pct" if ("pledg" in low or "encumb" in low) else "promoter_pct" if "shareholding" in low or "shares" in low else None
            if key and ("total" in mem or key not in promoter[ctx["end"]]):
                promoter[ctx["end"]][key] = val
                matched.add(name)
            continue
        if dimensional:
            continue  # segment/break-up figures: not used for headline numbers
        if ctx["kind"] == "duration":
            m = _match_rank(name, RATIOS) or _match_rank(name, DURATION)
            if m and m[0] in RATIOS:
                put(ratios, ctx["end"], m[0], m[1], val)
            elif m:
                put(durations, (ctx["end"], ctx["months"]), m[0], m[1], val)
            else:
                unmatched.add(name)
                continue
        else:
            m = _match_rank(name, RATIOS) or _match_rank(name, INSTANT)
            if m and m[0] in RATIOS:
                put(ratios, ctx["end"], m[0], m[1], val)
            elif m:
                put(instants, ctx["end"], m[0], m[1], val)
            else:
                unmatched.add(name)
                continue
        matched.add(name)

    periods = []
    for (end, months), v in sorted(durations.items()):
        if months not in (3, 6, 9, 12):
            continue
        row = {"period_end": end, "months": months}
        if "revenue" in v:
            row["revenue"] = v["revenue"] / CRORE
        elif "total_income" in v:  # banks report total income rather than "revenue from operations"
            row["revenue"] = v["total_income"] / CRORE
            row["revenue_is_total_income"] = True
        np_ = v.get("net_profit_owners", v.get("net_profit"))
        if np_ is not None:
            row["net_profit"] = np_ / CRORE
        if "interest" in v:
            row["interest"] = v["interest"] / CRORE
        if "pbt" in v:
            ebit = v["pbt"] + v.get("interest", 0.0)
            row["ebit"] = ebit / CRORE
            if "depreciation" in v:
                row["ebitda"] = (ebit + v["depreciation"]) / CRORE
        eps = v.get("eps_diluted", v.get("eps_basic"))
        if eps is not None:
            row["eps"] = eps  # rupees per share
        for k in ("cfo",):
            if k in v:
                row[k] = v[k] / CRORE
        if "capex" in v:
            row["capex"] = abs(v["capex"]) / CRORE
        if "dividends_paid" in v:
            row["dividends_paid"] = abs(v["dividends_paid"]) / CRORE
        row.update(ratios.get(end, {}))
        bs = instants.get(end)
        if bs:
            row.update(_balance(bs))
        periods.append(row)
    # balance sheets / ratios whose date had no matching duration row (e.g. standalone BS file)
    have = {p["period_end"] for p in periods}
    for end, bs in sorted(instants.items()):
        if end not in have:
            periods.append({"period_end": end, "months": 0, **_balance(bs), **ratios.get(end, {})})

    nature = company.get("nature", "")
    return {
        "company": {**company, "consolidated": "consolid" in nature.lower() if nature else None},
        "periods": periods,
        "shareholding": [{"period": d, **v} for d, v in sorted(promoter.items())],
        "matched_elements": sorted(matched),
        "unmatched_numeric_elements": len(unmatched),
    }


def _balance(bs: dict) -> dict:
    out = {}
    if "equity" in bs:
        out["equity"] = bs["equity"] / CRORE
    debt = bs.get("borrowings")
    if debt is None and ("borrowings_noncurrent" in bs or "borrowings_current" in bs):
        debt = bs.get("borrowings_noncurrent", 0.0) + bs.get("borrowings_current", 0.0)
    if debt is not None:
        out["total_debt"] = debt / CRORE
    for k in ("cash", "receivables", "inventory", "payables", "total_assets"):
        if k in bs:
            out[k] = bs[k] / CRORE
    return out
