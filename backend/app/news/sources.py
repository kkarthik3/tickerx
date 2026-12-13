"""News sources, one implementation for the three originals.

- RSS parsing: dalal-street-dashboard ``core/news.py`` ``_rss`` (regex-based, standard library only,
  so no XML parser is exposed to untrusted feeds and ``feedparser`` is not needed).
- Tags: dalal ``TAGS`` (results / dividend / deal / rating / regulatory / promoter / ipo / macro) and
  market-lab ``sx/news.py`` (RESULTS / POLICY / NEWS) for sector headlines.
- Google News per company: market-intelligence-terminal ``news/sources.py`` (keeps only headlines
  that name the company) and dalal ``stock_news`` (adds NSE filings).
- NSE announcements: dalal's per-symbol API, and MIT's "online announcements" RSS that the poller
  stores so a stock page has the exchange's own filings.
- Market headlines: dalal ``market_news`` (Economic Times Markets, Google News fallback).
- Sector headlines: market-lab ``sx/news.py`` queries.
Headlines link to the publisher; article text is never copied.
"""
from __future__ import annotations

import hashlib
import html as _html
import re
import urllib.parse
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

from app.core.http import FetchError, http
from app.core.market_hours import IST

ET_MARKETS = "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms"
NSE_ANN_RSS = "https://nsearchives.nseindia.com/content/RSS/Online_announcements.xml"
GOOGLE = "https://news.google.com/rss/search?q={q}&hl=en-IN&gl=IN&ceid=IN:en"

# ---------------------------------------------------------------------- dalal tags
TAGS = [
    ("results", r"\b(q[1-4]|results?|earnings|profit|revenue|ebitda|quarter)\b"),
    ("dividend", r"\b(dividend|bonus|split|buyback|record date)\b"),
    ("deal", r"\b(acquir|merger|stake|deal|order win|bags order|contract|jv)\w*"),
    ("rating", r"\b(upgrade|downgrade|target price|buy rating|sell rating|brokerage|outperform|underperform)\b"),
    ("regulatory", r"\b(sebi|rbi|penalty|probe|notice|ban|gst|tax demand|income tax)\b"),
    ("promoter", r"\b(promoter|pledge|insider|block deal|bulk deal)\b"),
    ("ipo", r"\b(ipo|listing|gmp|subscribed)\b"),
    ("macro", r"\b(fii|dii|fpi|inflation|repo|budget|rupee|crude|nifty|sensex)\b"),
]


def tag(text: str | None) -> list[str]:
    t = (text or "").lower()
    return [k for k, rx in TAGS if re.search(rx, t)]


# ---------------------------------------------------------------------- market-lab sector tags & queries
LAB_RESULTS = re.compile(r"\b(q[1-4]|quarter|results?|profit|earnings|revenue|ebitda|net income|fy2\d)\b", re.I)
LAB_POLICY = re.compile(r"\b(rbi|sebi|government|govt|ministry|policy|budget|tariff|gst|duty|cabinet|regulat|ban|subsid|import|export curb|centre|minister)\b", re.I)
SECTOR_QUERY = {"Railways": "railway stocks OR IRCTC OR RVNL OR IRFC", "Energy": "power stocks OR oil gas stocks india OR coal india OR ntpc",
                "Infra": "infrastructure stocks india OR L&T order", "Cons Durables": "consumer durables stocks india OR dixon OR voltas OR havells",
                "Metal": "metal stocks india OR tata steel OR hindalco OR jsw steel", "Tourism": "hotel stocks india OR indigo OR tourism stocks",
                "Defence": "defence stocks india OR HAL OR BEL OR mazagon dock", "Auto": "auto stocks india OR maruti OR tata motors sales",
                "Chemicals": "chemical stocks india", "PSU Bank": "psu bank stocks OR SBI OR bank of baroda", "Cap Markets": "BSE share OR CDSL OR MCX OR capital market stocks",
                "Realty": "realty stocks india OR DLF OR godrej properties", "FMCG": "fmcg stocks india OR HUL OR ITC OR nestle india",
                "Fin Services": "nbfc stocks india OR bajaj finance", "Healthcare": "hospital stocks india OR apollo hospitals OR max healthcare",
                "IT": "IT stocks india OR infosys OR tcs OR wipro", "Bank": "bank stocks india OR HDFC bank OR ICICI bank", "Pharma": "pharma stocks india OR sun pharma OR usfda",
                "Media": "media stocks india OR zee OR sun tv OR PVR", "Cement": "cement stocks india OR ultratech OR ambuja"}


def lab_tag(title: str) -> str:
    return "RESULTS" if LAB_RESULTS.search(title) else "POLICY" if LAB_POLICY.search(title) else "NEWS"


def item_id(url: str) -> str:
    return hashlib.sha1(url.encode()).hexdigest()[:16]


# ---------------------------------------------------------------------- dalal RSS parser
def _clean(s: str) -> str:
    return _html.unescape(re.sub(r"<!\[CDATA\[|\]\]>", "", s or "")).strip()


def parse_rss(xml: str, source_name: str, limit: int = 20) -> list[dict]:
    out = []
    for it in re.findall(r"<item>(.*?)</item>", xml, re.S)[:limit]:
        g = lambda k: (re.search(r"<%s[^>]*>(.*?)</%s>" % (k, k), it, re.S) or [None, ""])[1]  # noqa: E731
        title = _clean(g("title"))
        link = _clean(g("link"))
        pub = g("pubDate").strip()
        src_m = re.search(r"<source[^>]*>(.*?)</source>", it, re.S)
        publisher = _html.unescape(src_m.group(1)).strip() if src_m else source_name
        desc = re.sub(r"<[^>]+>", " ", _clean(g("description")))
        try:
            t = parsedate_to_datetime(pub).astimezone(IST).isoformat()
        except (TypeError, ValueError):
            t = None
        if title and link.startswith("http"):
            out.append({"time": t, "title": title, "link": link, "source": publisher,
                        "summary": re.sub(r"\s+", " ", desc).strip()[:300] if source_name != "Google News" else "",
                        "tags": tag(title)})
    return out


def _ts(iso: str | None) -> float | None:
    try:
        return datetime.fromisoformat(iso).timestamp() if iso else None
    except ValueError:
        return None


def google_news(query: str, limit: int = 12, days: int = 7) -> list[dict]:
    url = GOOGLE.format(q=urllib.parse.quote_plus(f"{query} when:{days}d"))
    items = parse_rss(http().get_text(url, ttl=900), "Google News", limit)
    for i in items:  # Google appends " - Publisher" to every title
        if i["source"] and i["title"].endswith(" - " + i["source"]):
            i["title"] = i["title"][: -len(i["source"]) - 3]
    return items


def short_name(n: str | None) -> str | None:
    n = re.sub(r"\b(Limited|Ltd\.?|Industries|Corporation|Company|India)\b", "", n or "", flags=re.I)
    return re.sub(r"\s+", " ", n).strip() or None


# ---------------------------------------------------------------------- per company (MIT + dalal)
def company_news(name: str, symbol: str, days: int = 14) -> list[dict]:
    """Google News headlines that actually name the company (MIT rule), as news-engine items."""
    out = []
    short = re.sub(r"\b(limited|ltd|india|industries|company|corporation|services)\b\.?", "", name.lower()).strip()
    for i in google_news(f'"{name}"', limit=40, days=days):
        low = i["title"].lower()
        if short and short not in low and symbol.lower() not in low:
            continue
        out.append({"id": item_id(i["link"]), "url": i["link"], "company": name, "title": i["title"], "description": "",
                    "source": i["source"] or "News", "source_kind": "news", "published_ts": _ts(i["time"]),
                    "tags": i["tags"]})
    return out


def stock_news(symbol: str | None, name: str | None = None, days: int = 7, label: str | None = None) -> dict:
    """dalal ``stock_news``: Google News for the company plus its NSE filings (symbol=None → news only)."""
    from app.market_data.nse import nse
    items, errors = [], []
    label = label or symbol
    q = '"%s" (share OR stock OR shares)' % (name or symbol or label)
    try:
        for i in google_news(q):
            items.append({**i, "symbol": label, "kind": "news"})
    except FetchError as e:
        errors.append("Google News: %s" % e)
    if symbol:
        try:
            for a in nse().announcements(symbol, days)[:15]:
                a.update(kind="filing", symbol=label, tags=tag((a.get("title") or "") + " " + (a.get("summary") or "")))
                items.append(a)
        except FetchError as e:
            errors.append("NSE filings: %s" % e)
    items.sort(key=lambda x: x.get("time") or "", reverse=True)
    return {"items": items, "errors": errors}


def market_news(limit: int = 20) -> list[dict]:
    try:
        return parse_rss(http().get_text(ET_MARKETS, ttl=900), "Economic Times", limit)
    except FetchError:
        return google_news("Sensex Nifty stock market", limit)


def since(items: list[dict], hours: float) -> list[dict]:
    cut = datetime.now(timezone.utc).timestamp() - hours * 3600
    out = []
    for i in items:
        ts = _ts(i.get("time"))
        if ts is None or ts >= cut:
            out.append(i)
    return out


# ---------------------------------------------------------------------- sector headlines (market-lab)
def sector_search(q: str, days: int = 30, limit: int = 20) -> list[dict]:
    url = GOOGLE.format(q=urllib.parse.quote(f"{q} when:{days}d"))
    items = parse_rss(http().get_text(url, ttl=900), "Google News", 100)
    out, seen = [], set()
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    for i in items:
        title, src = i["title"], i["source"]
        if src and title.endswith(" - " + src):
            title = title[: -len(src) - 3]
        k = title.lower()[:60]
        if k in seen or not i["time"]:
            continue
        seen.add(k)
        if datetime.fromisoformat(i["time"]) < cutoff:
            continue
        out.append({"time": i["time"], "title": title, "source": src, "link": i["link"], "tag": lab_tag(title)})
    out.sort(key=lambda x: x["time"], reverse=True)
    return out[:limit]


def sector_news(name: str) -> list[dict]:
    return sector_search(SECTOR_QUERY.get(name, name + " stocks india"))


def sector_stock_news(sym: str, company: str | None) -> list[dict]:
    short = re.sub(r"\b(limited|ltd\.?|corporation|corp\.?|india|industries)\b", "", company or sym, flags=re.I).strip(" .,")
    return sector_search(f'"{short}" OR {sym}', days=60, limit=12)


def market_headlines() -> list[dict]:
    return sector_search("sensex OR nifty OR \"stock market\" india", days=30, limit=30)


# ---------------------------------------------------------------------- NSE announcements RSS (MIT poller)
def _nse_ts(s: str) -> float | None:
    """NSE timestamps are IST, e.g. '01-Dec-2026 14:08:25'."""
    try:
        return datetime.strptime(s.strip(), "%d-%b-%Y %H:%M:%S").replace(tzinfo=IST).timestamp() if s else None
    except ValueError:
        try:
            return parsedate_to_datetime(s).timestamp()
        except (TypeError, ValueError):
            return None


def parse_nse_announcements(xml: str) -> list[dict]:
    out = []
    for it in re.findall(r"<item>(.*?)</item>", xml, re.S):
        g = lambda k: _clean((re.search(r"<%s[^>]*>(.*?)</%s>" % (k, k), it, re.S) or [None, ""])[1])  # noqa: E731
        company, link = g("title"), g("link")
        if not link.startswith("http"):
            continue
        desc = re.sub(r"\s+", " ", g("description")).strip()
        subject = ""
        m = re.search(r"\|\s*SUBJECT:\s*(.+)$", desc)
        if m:
            subject = m.group(1).strip()
            desc = desc[:m.start()].strip()
        out.append({"id": item_id(link), "url": link, "company": company, "title": subject or desc[:120],
                    "description": desc, "source": "NSE announcement", "source_kind": "exchange_filing",
                    "published_ts": _nse_ts(g("pubDate"))})
    return out


def nse_announcements_feed() -> list[dict]:
    return parse_nse_announcements(http().get_text(NSE_ANN_RSS, ttl=120))


STOP = {"limited", "ltd", "the", "co", "company", "corporation", "corp", "india", "of", "and"}


def norm(name: str) -> str:
    """MIT ``fundamentals/nse_feed.norm``."""
    words = re.findall(r"[a-z0-9]+", name.lower().replace("&amp;", "&").replace("&", " and "))
    return " ".join(w for w in words if w not in STOP)


def match_company(feed_name: str, names: dict[str, str]) -> str | None:
    """MIT ``match_company``: map 'HDFC Bank Limited' to a universe symbol by normalised name."""
    n = norm(feed_name)
    if not n:
        return None
    for sym, nm in names.items():
        m = norm(nm)
        if m and (n == m or n.startswith(m + " ") or m.startswith(n + " ")):
            return sym
    return None
