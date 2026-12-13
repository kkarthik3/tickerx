"""Plain-language Business Analysis for non-finance users.

Each area gets a rating out of 10 (linear between a "poor" and an "excellent" threshold, clipped),
a traffic light derived from that rating (≥7 good, ≥4 okay, else weak) and one short sentence with
at most one rounded number. The overall business rating averages the business areas; price is
rated separately so a great company at a high price never looks like a bargain.
"""
from __future__ import annotations

import statistics

from .scoring import FINANCIALS

GOOD, OK, BAD, NA = "good", "ok", "bad", "unknown"


def _r(x: float) -> int:
    return int(round(x))


def rate(v, poor, excellent):
    """0–10 rating, linear between poor and excellent (works for 'lower is better' too)."""
    if v is None:
        return None
    t = (v - poor) / (excellent - poor)
    return round(max(0.0, min(1.0, t)) * 10, 1)


def light(r):
    return NA if r is None else GOOD if r >= 7 else OK if r >= 4 else BAD


AREAS = {  # key → (English title, Hinglish title, what it means)
    "growth": ("Growth", "Growth", "Is the business getting bigger?"),
    "profit": ("Profitability", "Munafa", "How much is left from every ₹100 of sales?"),
    "efficiency": ("Return on money", "Paise par kamai", "How much does every ₹100 of owners' money earn?"),
    "safety": ("Financial safety", "Financial safety", "Can it handle bad times? (debt / bad loans)"),
    "cash": ("Cash quality", "Cash ki quality", "Is profit arriving as real cash?"),
    "consistency": ("Consistency", "Consistency", "Has it grown steadily, year after year?"),
    "ownership": ("Owners & governance", "Maalik aur governance", "Are owners holding on, or pledging/selling?"),
    "dividends": ("Dividends", "Dividend", "Does it share profits with shareholders?"),
    "price": ("Price", "Daam", "Is the share cheap or expensive vs its own past?"),
}
HI_Q = {"growth": "Business badh raha hai?", "profit": "Har ₹100 ki bikri par kitna bachta hai?",
        "efficiency": "Maalikon ke ₹100 par kitni kamai?", "safety": "Bure waqt jhel sakti hai? (karz / doobe loans)",
        "cash": "Munafa asli cash mein aa raha hai?", "consistency": "Saal dar saal lagataar badhi hai?",
        "ownership": "Maalik shares rakh rahe hain ya girvi/bech rahe hain?", "dividends": "Shareholders ko munafa baant-ti hai?",
        "price": "Share apne past ke mukable sasta hai ya mehenga?"}
BUSINESS_AREAS = ("growth", "profit", "efficiency", "safety", "cash", "consistency", "ownership")


def area(key, r, en, hi, figure=None):
    return {"key": key, "rating": r, "light": light(r), "title_en": AREAS[key][0], "title_hi": AREAS[key][1],
            "question_en": AREAS[key][2], "question_hi": HI_Q[key], "text_en": en, "text_hi": hi, "figure": figure,
            # kept for older UI pieces
            }


NA_EN = "Not enough data to judge."
NA_HI = "Isse judge karne ke liye data kam hai."
W_EN = {GOOD: "Strong.", OK: "Okay.", BAD: "Weak.", NA: ""}
W_HI = {GOOD: "Mazboot.", OK: "Theek-thaak.", BAD: "Kamzor.", NA: ""}


def report_card(stats: dict, valuation: dict | None, sector_type: str, red_flags: list[dict], strategies: list[dict],
                annual: list[dict] | None = None, shareholding: list[dict] | None = None, unit: str = "INR crore") -> dict:
    fin = sector_type in FINANCIALS
    latest = stats.get("latest") or {}
    v = valuation or {}
    annual = annual or []
    out = []

    # Growth: sales (and profit) growth over 3 years
    g, pg = stats.get("rev_cagr_3y"), stats.get("pat_cagr_3y")
    r = None if g is None else round(statistics.fmean([x for x in (rate(g, -5, 20), rate(pg, -5, 25)) if x is not None]), 1)
    out.append(area("growth", r,
        NA_EN if g is None else f"Sales grew about {_r(g)}% a year over the last 3 years. {W_EN[light(r)]}",
        NA_HI if g is None else f"Pichle 3 saal mein bikri har saal lagbhag {_r(g)}% badhi. {W_HI[light(r)]}", None if g is None else f"{_r(g)}%/yr"))

    # Profitability
    if fin:
        roa = stats.get("roa_avg5")
        r = rate(roa, 0.3, 2.0)
        out.append(area("profit", r,
            NA_EN if roa is None else f"Earns about ₹{roa:.1f} a year for every ₹100 it has lent or invested. {W_EN[light(r)]}",
            NA_HI if roa is None else f"Har ₹100 ke loan/investment par saal mein lagbhag ₹{roa:.1f} kamati hai. {W_HI[light(r)]}"))
    else:
        nm = latest.get("net_margin")
        r = rate(nm, 0, 20)
        out.append(area("profit", r,
            NA_EN if nm is None else f"About ₹{_r(nm)} is left as profit from every ₹100 of sales. {W_EN[light(r)]}",
            NA_HI if nm is None else f"Har ₹100 ki bikri mein se lagbhag ₹{_r(nm)} munafa bachta hai. {W_HI[light(r)]}"))

    # Return on owners' money
    roe = stats.get("roe_avg5")
    r = rate(roe, 5, 25)
    out.append(area("efficiency", r,
        NA_EN if roe is None else f"Earns about ₹{_r(roe)} a year on every ₹100 of its owners' money. {W_EN[light(r)]}",
        NA_HI if roe is None else f"Maalikon ke har ₹100 par saal mein lagbhag ₹{_r(roe)} kamati hai. {W_HI[light(r)]}"))

    # Financial safety
    if fin:
        gnpa = latest.get("gnpa_pct")
        r = rate(gnpa, 8, 1)
        out.append(area("safety", r,
            "Bad-loan figures aren't available yet (they come with the bank's official results)." if gnpa is None else
            f"About ₹{gnpa:.1f} of every ₹100 lent has gone bad. {W_EN[light(r)]}",
            "Doobe loans ka data abhi nahi hai (bank ke official results ke saath aata hai)." if gnpa is None else
            f"Har ₹100 ke loan mein se lagbhag ₹{gnpa:.1f} doob gaya. {W_HI[light(r)]}"))
    else:
        de = latest.get("de")
        r = rate(de, 2.0, 0.0)
        out.append(area("safety", r,
            NA_EN if de is None else f"Owes about ₹{_r(de * 100)} for every ₹100 of owners' money. " +
            {GOOD: "Low debt — comfortable.", OK: "Some debt — manageable.", BAD: "High debt — risky if business slows.", NA: ""}[light(r)],
            NA_HI if de is None else f"Maalikon ke har ₹100 par lagbhag ₹{_r(de * 100)} ka karz. " +
            {GOOD: "Karz kam — aaram se.", OK: "Thoda karz — sambhal sakti hai.", BAD: "Karz zyada — business dheema hua to risk.", NA: ""}[light(r)]))

    # Cash quality (not meaningful for lenders)
    if not fin:
        c = stats.get("cfo_to_pat_5y")
        r = rate(c, 0.3, 1.1)
        out.append(area("cash", r,
            NA_EN if c is None else {GOOD: "Profits are turning into real cash.", OK: "Some profit is stuck (e.g. customers paying late).",
                                     BAD: "Reported profit isn't arriving as cash — worth checking.", NA: ""}[light(r)],
            NA_HI if c is None else {GOOD: "Munafa asli cash mein aa raha hai.", OK: "Kuch paisa atka hai (jaise customers ka udhaar).",
                                     BAD: "Kaagaz par munafa hai, cash nahi aa raha — dhyaan dein.", NA: ""}[light(r)]))

    # Consistency: share of years with growing sales and profit (needs ≥5 years)
    rg = [x for x in stats.get("rev_growth_all", [])]
    pgs = [a.get("net_profit_growth") for a in annual if a.get("net_profit_growth") is not None]
    if len(rg) >= 4:
        share = (sum(1 for x in rg if x > 0) + sum(1 for x in pgs if x > 0)) / (len(rg) + len(pgs) or 1)
        r = rate(share, 0.4, 1.0)
        yrs = len(rg) + 1
        up = sum(1 for x in rg if x > 0)
        out.append(area("consistency", r,
            f"Sales grew in {up} of the last {len(rg)} years. {W_EN[light(r)]}",
            f"Pichle {len(rg)} saal mein se {up} saal bikri badhi. {W_HI[light(r)]}", f"{yrs} yrs data"))
    else:
        out.append(area("consistency", None, "Needs at least 5 years of data (add a Screener export or older filings).",
                        "Kam se kam 5 saal ka data chahiye (Screener export ya purani filings jodein)."))

    # Owners & governance
    sh = sorted(shareholding or [], key=lambda x: x["period"])
    pledge = sh[-1].get("pledged_pct_of_promoter") if sh else None
    promoter = sh[-1].get("promoter_pct") if sh else None
    if pledge is not None or promoter is not None:
        r = rate(pledge or 0.0, 20, 0)
        bits_en, bits_hi = [], []
        if promoter is not None:
            bits_en.append(f"Owners hold about {_r(promoter)}% of the company.")
            bits_hi.append(f"Maalikon ke paas lagbhag {_r(promoter)}% hissa hai.")
        bits_en.append("No shares pledged." if not pledge else f"About {_r(pledge)}% of owners' shares are pledged for loans.")
        bits_hi.append("Koi share girvi nahi." if not pledge else f"Maalikon ke lagbhag {_r(pledge)}% shares girvi hain.")
        out.append(area("ownership", r, " ".join(bits_en), " ".join(bits_hi)))
    else:
        out.append(area("ownership", None, "Ownership data not loaded (import the shareholding-pattern filing).",
                        "Hissedari ka data nahi hai (shareholding pattern filing import karein)."))

    # Dividends
    dps = [a.get("dps") for a in annual[-5:]]
    paid = [d for d in dps if d is not None]
    dy = v.get("dividend_yield_pct")
    if paid:
        share = sum(1 for d in paid if d > 0) / len(paid)
        r = round(0.6 * rate(share, 0, 1) + 0.4 * (rate(dy, 0, 3) if dy is not None else rate(share, 0, 1)), 1)
        out.append(area("dividends", r,
            f"Paid a dividend in {sum(1 for d in paid if d > 0)} of the last {len(paid)} years" + (f", about ₹{dy:.1f} a year per ₹100 invested." if dy else "."),
            f"Pichle {len(paid)} saal mein {sum(1 for d in paid if d > 0)} baar dividend diya" + (f", har ₹100 par saal mein lagbhag ₹{dy:.1f}." if dy else ".")))
    else:
        out.append(area("dividends", None, "Dividend history not available.", "Dividend ki history nahi hai."))

    # Price vs own history
    pe, med = v.get("pe"), v.get("pe_5y_median")
    ratio = pe / med if pe and med else None
    r = rate(ratio, 1.5, 0.7)
    word_en = {GOOD: "cheaper than usual", OK: "around its usual price", BAD: "more expensive than usual"}
    word_hi = {GOOD: "aam taur se sasta", OK: "apne aam daam ke aas-paas", BAD: "aam taur se mehenga"}
    out.append(area("price", r,
        "Price history isn't available." if r is None else f"Compared with its own past, the share is {word_en[light(r)]} right now.",
        "Daam ki history nahi hai." if r is None else f"Apne past ke mukable share abhi {word_hi[light(r)]} hai."))

    biz = [a["rating"] for a in out if a["key"] in BUSINESS_AREAS and a["rating"] is not None]
    overall = round(statistics.fmean(biz), 1) if len(biz) >= 3 else None
    ol = light(overall)
    pl = next(a for a in out if a["key"] == "price")["light"]
    verdict_en = {GOOD: "Strong business", OK: "Average business", BAD: "Weak business", NA: "Not enough data"}
    verdict_hi = {GOOD: "Mazboot business", OK: "Average business", BAD: "Kamzor business", NA: "Data kam hai"}
    price_en = {GOOD: "Price: cheaper than usual", OK: "Price: fair", BAD: "Price: expensive", NA: "Price: unknown"}
    price_hi = {GOOD: "Daam: sasta", OK: "Daam: theek", BAD: "Daam: mehenga", NA: "Daam: pata nahi"}
    strong = [a for a in out if a["key"] != "price" and a["light"] == GOOD]
    weak = [a for a in out if a["key"] != "price" and a["light"] == BAD]
    one_en = (f"{verdict_en[ol]}" + (f" — strongest in {', '.join(a['title_en'].lower() for a in strong[:2])}" if strong else "")
              + (f"; weakest in {', '.join(a['title_en'].lower() for a in weak[:2])}" if weak else "") + f". {price_en[pl]}.")
    one_hi = (f"{verdict_hi[ol]}" + (f" — sabse accha: {', '.join(a['title_hi'] for a in strong[:2])}" if strong else "")
              + (f"; kamzor: {', '.join(a['title_hi'] for a in weak[:2])}" if weak else "") + f". {price_hi[pl]}.")

    warnings = [PLAIN.get(f["title"], (f["title"], f["title"])) for f in red_flags if f["severity"] in ("high", "medium")]
    best = sorted([s for s in strategies if s["fit"] is not None and s["fit"] >= 67 and s["name"] in STYLE], key=lambda s: -s["fit"])[:2]

    # trend + key numbers (few, rounded)
    trend = [{"period": a["period"], "revenue": a.get("revenue"), "profit": a.get("net_profit")} for a in annual[-10:]]
    last = annual[-1] if annual else {}
    cur = unit.split()[0] if unit else "INR"
    key_numbers = {"revenue": last.get("revenue"), "profit": last.get("net_profit"), "period": last.get("period"),
                   "market_cap_cr": v.get("market_cap_inr_crore"), "years": len(annual), "unit": unit, "currency": cur}
    return {
        "overall": overall, "business": ol, "business_en": verdict_en[ol], "business_hi": verdict_hi[ol],
        "price": pl, "price_en": price_en[pl], "price_hi": price_hi[pl],
        "one_line_en": one_en, "one_line_hi": one_hi,
        "areas": out, "cards": out,
        "warnings_en": [w[0] for w in warnings][:5], "warnings_hi": [w[1] for w in warnings][:5],
        "suits_en": [STYLE[s["name"]][0] for s in best], "suits_hi": [STYLE[s["name"]][1] for s in best],
        "trend": trend, "key_numbers": key_numbers,
        "method": "Each area: rating 0–10, linear between a poor and an excellent threshold. Overall = average of business areas (price excluded).",
    }


PLAIN = {  # red-flag title → (plain English, plain Hinglish)
    "Profit rising while operating cash flow falls": ("Profit is going up, but cash coming in is going down.", "Munafa badh raha hai, par cash kam aa raha hai."),
    "Weak cash conversion": ("Much of the profit isn't arriving as cash.", "Munafe ka bada hissa cash mein nahi aa raha."),
    "Debt/equity rising three years running": ("Loans have been rising every year.", "Karz har saal badh raha hai."),
    "Interest coverage deteriorating": ("Paying interest on loans is getting harder.", "Loan ka byaaj chukana mushkil hota ja raha hai."),
    "Promoter shares pledged": ("Owners have pledged some of their shares for loans.", "Maalikon ne apne kuch shares girvi rakhe hain."),
    "Promoter holding falling": ("Owners are selling their stake.", "Maalik apni hissedari bech rahe hain."),
    "Revenue growing but operating margin shrinking": ("Sales are growing, but each sale earns less.", "Bikri badh rahi hai, par har bikri par kamai ghat rahi hai."),
    "Receivable days rising sharply": ("Customers are taking much longer to pay.", "Customers paisa dene mein zyada der kar rahe hain."),
    "Asset quality deteriorating": ("More loans are going bad.", "Zyada loans doob rahe hain."),
    "Expensive versus own history": ("Share is pricier than its usual range.", "Share apne aam daam se mehenga hai."),
    "Expensive versus sector": ("Share is pricier than similar companies.", "Share milti-julti companies se mehenga hai."),
    "Stale annual data": ("Yearly numbers are old — newer results may exist.", "Saalana aankde purane hain."),
    "Governance note (from imported source)": ("A governance concern was reported.", "Management/governance par sawaal uthe hain."),
}

STYLE = {  # strategy → plain description of the investor it suits
    "Coffee Can": ("Very long-term, buy-and-forget investing", "Bahut lambe samay ke liye, khareedo aur bhool jao"),
    "Quality": ("Steady, high-quality companies", "Stable aur achhi quality ki company"),
    "Value": ("Bargain hunting — cheap shares", "Saste daam par share"),
    "Growth": ("Betting on fast growth", "Tez growth par daav"),
    "Dividend": ("Regular income from dividends", "Dividend se regular income"),
    "GARP": ("Growth at a fair price", "Growth, par theek daam par"),
}
