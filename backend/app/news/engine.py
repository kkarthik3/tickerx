# Ported from market-intelligence-terminal backend/app/news/engine.py: classification, dedupe and
# reaction unchanged; RSS fetching lives in news/sources.py (feedparser is not needed).
"""News intelligence over feeds the user has explicitly marked as authorised.

Facts (headline, link, source, timestamp) are kept separate from interpretation (scope, category,
tone, "why it matters"), which is produced by transparent keyword rules and labelled as such.
Tone is never presented as a price prediction.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, asdict

from app.market_data.models import Candles

CATEGORIES = [  # ordered by priority
    ("exchange_filing", r"\b(regulation 30|sebi \(lodr\)|disclosure under|intimation|outcome of board meeting)\b"),
    ("results", r"\b(q[1-4]|quarterly|results?|earnings|net profit|revenue|ebitda|pat)\b"),
    ("regulatory", r"\b(sebi|rbi|cci|ministry|government|regulator|penalty|tax|gst|policy)\b"),
    ("order_win", r"\b(order|contract|bags|wins|tender|loi)\b"),
    ("m_and_a", r"\b(acquir\w*|acquisition|merger|stake|takeover|demerg\w*|amalgamation)\b"),
    ("management", r"\b(ceo|cfo|md|chairman|resign\w*|appoint\w*|steps down|board)\b"),
    ("rating", r"\b(upgrade|downgrade|target price|rating|crisil|icra|moody)\b"),
]
POS = r"\b(beats?|surge\w*|jumps?|record|wins?|bags|upgrade\w*|rises?|growth|profit up|approval|expands?)\b"
NEG = r"\b(miss\w*|falls?|plunge\w*|slump\w*|downgrade\w*|loss|penalt\w*|resign\w*|probe|fraud|default|decline\w*|cut)\b"
MARKET_WIDE = r"\b(sensex|nifty|markets?|rbi policy|repo rate|budget|fii|dii|inflation|gdp)\b"
SECTOR_WORDS = {"Information Technology": r"\bit (sector|stocks|services)\b|\bsoftware services\b", "Financial Services": r"\bbank(s|ing)? (stocks|sector)\b|\bnbfcs?\b",
                "Automobile": r"\bauto (sector|stocks|sales)\b", "Healthcare": r"\bpharma (sector|stocks)\b", "Metals & Mining": r"\bmetal (stocks|prices)\b",
                "FMCG": r"\bfmcg\b"}
WHY = {
    "results": "Quarterly results update revenue/profit trends and can change earnings estimates and valuation multiples.",
    "order_win": "Large orders add to revenue visibility; materiality depends on size relative to annual revenue.",
    "m_and_a": "Acquisitions/mergers can change revenue mix, debt levels and dilution.",
    "management": "Leadership changes can affect strategy execution and governance perception.",
    "regulatory": "Regulatory action can change costs, permitted activities or penalties.",
    "rating": "Credit/analyst ratings change perceived risk and cost of capital.",
    "exchange_filing": "Official exchange disclosure — primary source; read the filing for specifics.",
    "general": "No specific financial channel identified by the rules.",
}


@dataclass
class NewsItem:
    id: str
    title: str
    url: str
    source: str
    source_kind: str
    published_at: str | None
    published_ts: float | None
    symbols: list[str]
    scope: str = "market-wide"
    category: str = "general"
    tone: str = "neutral"
    why_it_matters: str = ""
    repeated: bool = False
    duplicate_of: str | None = None
    interpretation_method: str = "rule-based keyword classification (not a prediction)"
    reaction: dict | None = None


def normalise(title: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", title.lower())
    return {w for w in words if len(w) > 2 and w not in {"the", "and", "for", "with", "from", "its", "has", "after"}}


def similar(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def classify(item: NewsItem, names: dict[str, str], sectors: dict[str, str]) -> NewsItem:
    text = item.title.lower()
    syms = []
    for sym, name in names.items():
        short = re.sub(r"\b(ltd|limited|india|industries|company|corp|corporation|of|the)\b\.?", "", name.lower()).strip()
        if re.search(rf"\b{re.escape(sym.lower())}\b", text) or (len(short) >= 4 and short in text):
            syms.append(sym)
    item.symbols = sorted(set(item.symbols) | set(syms))
    if item.symbols:
        item.scope = "company-specific"
    elif any(re.search(p, text) for p in SECTOR_WORDS.values()):
        item.scope = "sector-wide"
    elif re.search(MARKET_WIDE, text):
        item.scope = "market-wide"
    else:
        item.scope = "unclassified"
    item.category = next((c for c, p in CATEGORIES if re.search(p, text)), "general")
    if item.source_kind == "exchange_filing":
        item.category = "exchange_filing" if item.category == "general" else item.category
    pos, neg = len(re.findall(POS, text)), len(re.findall(NEG, text))
    item.tone = "positive" if pos > neg else "negative" if neg > pos else ("uncertain" if pos and neg else "neutral")
    item.why_it_matters = WHY[item.category]
    return item


def dedupe(items: list[NewsItem], threshold: float = 0.6) -> list[NewsItem]:
    """Mark later near-duplicates (Jaccard ≥ threshold on title tokens) as repeated."""
    items.sort(key=lambda x: x.published_ts or 0)
    seen: list[tuple[set[str], str]] = []
    for it in items:
        toks = normalise(it.title)
        for t, first in seen:
            if similar(toks, t) >= threshold:
                it.repeated, it.duplicate_of = True, first
                break
        else:
            seen.append((toks, it.id))
    return items


def reaction(item: NewsItem, c1: Candles | None) -> dict | None:
    """Return and volume ratio from the first bar after publication over the next 60 bars."""
    if c1 is None or item.published_ts is None or len(c1) == 0:
        return None
    idx = int((c1.t > item.published_ts).argmax()) if (c1.t > item.published_ts).any() else None
    if idx is None or idx == 0:
        return None
    end = min(len(c1) - 1, idx + 60)
    base = c1.c[idx - 1]
    pre = c1.v[max(0, idx - 60):idx]
    return {"return_pct": round(float(c1.c[end] / base * 100 - 100), 2),
            "volume_ratio": round(float(c1.v[idx:end + 1].mean() / pre.mean()), 2) if pre.size and pre.mean() > 0 else None,
            "window": f"{end - idx + 1} bars of {c1.tf} after publication", "data_mode": c1.mode}


def to_json(items: list[NewsItem]) -> list[dict]:
    return [asdict(i) for i in items]
