"""Automatic official results via NSE's published RSS feed ("Integrated Filing – Financials").

NSE publishes this feed for subscribers; each item links directly to the company's XBRL results
filing. The watcher polls it every ~15 minutes, and for companies in the app's universe only, it
downloads the linked XBRL and imports it through the official importer. It identifies itself
honestly, downloads one file at a time with a pause, and never crawls other NSE pages.

Note: NSE's general website terms restrict automated access; this uses only the RSS feed NSE
offers for subscription and the filing links inside it, at low volume, for personal use.
"""
from __future__ import annotations

import re
import time
from email.utils import parsedate_to_datetime

import httpx
from defusedxml import ElementTree as ET

FEED_URL = "https://nsearchives.nseindia.com/content/RSS/Integrated_Filing_Financials.xml"
UA = {"User-Agent": "MarketTerminal/0.1 (personal RSS reader)"}
ALLOWED_PREFIX = "https://nsearchives.nseindia.com/corporate/xbrl/"
MAX_BYTES = 25 * 1024 * 1024
STOP = {"limited", "ltd", "the", "co", "company", "corporation", "corp", "india", "of", "and"}


def norm(name: str) -> str:
    words = re.findall(r"[a-z0-9]+", name.lower().replace("&amp;", "&").replace("&", " and "))
    return " ".join(w for w in words if w not in STOP)


def match_company(feed_name: str, names: dict[str, str]) -> str | None:
    """Map a feed company name ('HDFC Bank Limited') to a universe symbol using normalised names."""
    n = norm(feed_name)
    if not n:
        return None
    for sym, nm in names.items():
        m = norm(nm)
        if m and (n == m or n.startswith(m + " ") or m.startswith(n + " ")):
            return sym
    return None


def parse_feed(xml_bytes: bytes) -> list[dict]:
    root = ET.fromstring(xml_bytes)
    items = []
    for it in root.iter("item"):
        get = lambda tag: (it.findtext(tag) or "").strip()  # noqa: E731
        link = get("link")
        when = get("pubDate")
        ts = None
        for fmt in ("%d-%b-%Y %H:%M:%S",):
            try:
                ts = time.mktime(time.strptime(when, fmt))
            except ValueError:
                pass
        if ts is None:
            try:
                ts = parsedate_to_datetime(when).timestamp()
            except (TypeError, ValueError):
                ts = None
        items.append({"company": get("title"), "link": link, "description": get("description"), "published": when, "ts": ts})
    return items


class NseFeedWatcher:
    def __init__(self, client: httpx.Client | None = None, pause: float = 2.0):
        self.client = client or httpx.Client(timeout=30, headers=UA, follow_redirects=True)
        self.pause = pause

    def fetch_items(self) -> list[dict]:
        r = self.client.get(FEED_URL)
        r.raise_for_status()
        return parse_feed(r.content)

    def download(self, url: str) -> bytes:
        if not url.startswith(ALLOWED_PREFIX) or not url.lower().endswith(".xml"):
            raise ValueError(f"refusing non-filing link: {url}")
        with self.client.stream("GET", url) as r:
            r.raise_for_status()
            buf = bytearray()
            for chunk in r.iter_bytes():
                buf += chunk
                if len(buf) > MAX_BYTES:
                    raise ValueError("filing larger than 25 MB")
        time.sleep(self.pause)
        return bytes(buf)
