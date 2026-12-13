"""Ported from market-intelligence-terminal ``summary.py``. Fix: news lines read the item's ``impact`` (what
MIT's news pipeline sets); MIT read ``tone`` and failed with KeyError whenever a stock had news.

Explainable stock summary. Deterministic templates over computed data — no LLM, no free text
invented. Every line carries `kind`: fact (from an imported/provider source), calculated (derived by
this app) or interpretation (rule-based judgement), plus its sources and as-of date."""
from __future__ import annotations


def _line(q: str, text: str, kind: str, sources=None, as_of=None) -> dict:
    return {"q": q, "text": text, "kind": kind, "sources": sources or [], "as_of": as_of}


Q = {
    "en": ["What does the company do?", "How strong is the business?", "What is improving?", "What passes?", "What fails?",
           "Valuation?", "Technical trend?", "Recent news impact?", "Suitable strategy?", "Biggest risks?"],
    "hinglish": ["Company kya karti hai?", "Business kitna strong hai?", "Financials mein kya improve ho raha hai?",
                 "Kaunse areas pass ho rahe hain?", "Kaunse areas fail ho rahe hain?", "Valuation attractive hai ya expensive?",
                 "Technical trend kya hai?", "Recent news ka possible impact kya hai?", "Kaunsi investing strategy ke liye suitable hai?",
                 "Sabse bade risks kya hain?"],
}


def build(symbol: str, name: str, kind: str, fund: dict | None, mtf: dict | None, news: list[dict], lang: str, data_mode: str) -> dict:
    hi = lang == "hinglish"
    q = Q["hinglish" if hi else "en"]
    L = []
    T = (lambda en, hn: hn if hi else en)  # noqa: E731
    srcs = (fund or {}).get("sources", [])
    latest_src = srcs[-1:] if srcs else []
    as_of = (fund or {}).get("metric_table", {}).get("periods", [None])[-1] if fund else None

    if kind == "index":
        L.append(_line(q[0], T(f"{name} is a market index, not a company.", f"{name} ek market index hai, company nahi."), "fact"))
    elif fund and fund.get("available"):
        b = fund["company"].get("business") or {}
        if b.get("description"):
            L.append(_line(q[0], b["description"], "fact", latest_src, as_of))
        sm = fund.get("simple") or {}
        cards = {c["key"]: c for c in sm.get("cards", [])}
        txt = lambda k: (cards[k]["text_hi"] if hi else cards[k]["text_en"]) if k in cards else None  # noqa: E731
        ttl = lambda c: c["title_hi"] if hi else c["title_en"]  # noqa: E731
        if sm:
            L.append(_line(q[1], (f"{sm['overall']}/10 — " if sm.get("overall") is not None else "") + (sm["one_line_hi"] if hi else sm["one_line_en"]), "calculated", latest_src, as_of))
            L.append(_line(q[2], txt("growth") or T("Not enough history.", "History kam hai."), "calculated", srcs[-4:], as_of))
            short = {k: (v[0], v[1]) for k, v in __import__("app.fundamentals.simple", fromlist=["AREAS"]).AREAS.items()}
            lab = lambda c: short.get(c["key"], (ttl(c), ttl(c)))[1 if hi else 0]  # noqa: E731
            good = [lab(c) for c in sm["cards"] if c["light"] == "good" and c["key"] != "price"]
            bad = [lab(c) for c in sm["cards"] if c["light"] == "bad" and c["key"] != "price"]
            L.append(_line(q[3], ", ".join(good) or T("Nothing stands out as strong.", "Kuch khaas mazboot nahi dikha."), "calculated"))
            L.append(_line(q[4], ", ".join(bad) or T("No weak area found.", "Koi kamzor hissa nahi mila."), "calculated"))
            L.append(_line(q[5], txt("price") or T("Price history unavailable.", "Daam ki history nahi hai."), "interpretation", latest_src,
                           (fund.get("valuation") or {}).get("as_of")))
    else:
        reason = (fund or {}).get("reason", "No licensed fundamentals imported.")
        L.append(_line(q[0], T(f"Fundamental data unavailable — {reason}", f"Fundamental data available nahi hai — {reason}"), "fact"))

    if mtf:
        c = mtf["combined"]
        st = c["status"].replace(" (conflicted)", "")
        plain_en = {"strong bullish": "Price trend is strongly up", "bullish": "Price trend is up", "neutral": "Price is moving sideways",
                    "bearish": "Price trend is down", "strong bearish": "Price trend is strongly down"}.get(st, st)
        plain_hi = {"strong bullish": "Daam tezi se upar ja raha hai", "bullish": "Daam upar ki taraf hai", "neutral": "Daam ek range mein hai",
                    "bearish": "Daam neeche ki taraf hai", "strong bearish": "Daam tezi se neeche ja raha hai"}.get(st, st)
        mixed_en = " — short-term and long-term charts disagree." if c.get("conflicted") else "."
        mixed_hi = " — chhote aur lambe samay ke charts alag baat keh rahe hain." if c.get("conflicted") else "."
        L.append(_line(q[6], T(plain_en + mixed_en, plain_hi + mixed_hi)
                       + (T(" [computed on DEMO synthetic prices]", " [DEMO synthetic prices par calculate kiya]") if data_mode == "demo" else ""),
                       "interpretation"))
    fresh = [n for n in news if not n.get("repeated")][:3]
    if fresh:
        L.append(_line(q[7], "; ".join(f"{n['title']} → {n.get('impact') or n.get('tone') or 'neutral'} ({n.get('category') or 'general'})" for n in fresh) + T(". Tone is rule-based and does not predict price.", ". Tone rule-based hai, price prediction nahi."),
                       "interpretation", [{"title": n.get("source") or "news", "date": n.get("published_at"), "url": n.get("url")} for n in fresh]))
    else:
        L.append(_line(q[7], T("No items from authorised news feeds.", "Authorised news feeds se koi khabar nahi."), "fact"))

    if fund and fund.get("available"):
        sm = fund.get("simple") or {}
        suits = sm.get("suits_hi" if hi else "suits_en") or []
        L.append(_line(q[8], " · ".join(suits) or T("No investing style is a clear fit.", "Koi khaas investing style fit nahi hui."), "calculated"))
        warns = sm.get("warnings_hi" if hi else "warnings_en") or []
        L.append(_line(q[9], " ".join(warns[:3]) or T("No warning signs in the available data.", "Available data mein koi khatre ka sanket nahi."),
                       "calculated", latest_src, as_of))
    return {"symbol": symbol, "language": "Hinglish" if hi else "English", "lines": L,
            "legend": {"fact": "from source data", "calculated": "computed by this app", "interpretation": "rule-based judgement"},
            "disclaimer": "Educational analysis, not investment advice."}
