from datetime import date, datetime

import httpx
import pytest

from app.core import market_hours as mh


def ist(y, m, d, hh, mm):
    return datetime(y, m, d, hh, mm, tzinfo=mh.IST)


@pytest.mark.parametrize("dt,expected", [
    (ist(2026, 12, 14, 8, 59), "BEFORE_OPEN"),
    (ist(2026, 12, 14, 9, 5), "PRE_OPEN"),
    (ist(2026, 12, 14, 9, 15), "LIVE"),
    (ist(2026, 12, 14, 15, 29), "LIVE"),
    (ist(2026, 12, 14, 15, 30), "AFTER_CLOSE"),
    (ist(2026, 12, 12, 11, 0), "WEEKEND"),
    (ist(2026, 12, 25, 11, 0), "HOLIDAY"),
])
def test_phases(dt, expected):
    assert mh.phase(dt) == expected


def test_clock_and_session_day():
    c = mh.clock(ist(2026, 12, 24, 16, 0))  # Thursday after close, Friday is Christmas
    assert c["next_open"].startswith("2026-12-28")
    assert mh.session_day(ist(2026, 12, 28, 9, 0)) == date(2026, 12, 24)
    assert mh.session_day(ist(2026, 12, 28, 10, 0)) == date(2026, 12, 28)
    assert mh.minutes_since_open(ist(2026, 12, 28, 10, 15)) == 60
    assert mh.minutes_since_open(ist(2026, 12, 28, 18, 0)) == 375


def test_set_holidays_overrides_fallback():
    saved = mh.holidays()
    try:
        mh.set_holidays({"2026-12-14": "Test"}, "nse")
        assert mh.phase(ist(2026, 12, 14, 11, 0)) == "HOLIDAY"
        assert mh.clock(ist(2026, 12, 14, 11, 0))["holiday_source"] == "nse"
    finally:
        mh.set_holidays(saved, "fallback")


def test_http_cache_bounded_and_ttl(monkeypatch):
    from app.core import http as H
    calls = []

    def handler(req):
        calls.append(str(req.url))
        return httpx.Response(200, json={"u": str(req.url)})

    hc = H.HttpClient()
    hc._client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(H, "MIN_GAP", {})
    monkeypatch.setattr(H, "DEFAULT_GAP", 0)
    assert hc.get_json("https://x.test/a", ttl=60) == {"u": "https://x.test/a"}
    hc.get_json("https://x.test/a", ttl=60)
    assert len(calls) == 1
    cache = H._TTLCache(max_items=2)
    for k in "abc":
        cache.set(k, k, 60)
    assert cache.get("a") is None and cache.get("c") == "c"


def test_http_errors_and_retry(monkeypatch):
    from app.core import http as H
    seq = iter([httpx.Response(429), httpx.Response(200, json={"ok": 1})])
    hc = H.HttpClient()
    hc._client = httpx.Client(transport=httpx.MockTransport(lambda r: next(seq)))
    monkeypatch.setattr(H.time, "sleep", lambda s: None)
    assert hc.get_json("https://y.test/") == {"ok": 1}
    hc._client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404)))
    with pytest.raises(H.FetchError):
        hc.get_json("https://y.test/missing")


def test_source_record():
    from app.core.http import source
    s = source("NSE", "https://www.nseindia.com", "delayed")
    assert s["name"] == "NSE" and s["note"] == "delayed" and "+05:30" in s["fetched_at"]


def test_connect_timeout_is_short_but_reads_keep_their_budget():
    """Phase 8: a stalled TCP handshake (NSE's edge) fails after 5 s and is retried, instead of 20 s."""
    from app.core.http import CONNECT_TIMEOUT, HttpClient, timeouts
    from app.market_data.nse import NseClient
    t = timeouts(20)
    assert (t.connect, t.read) == (CONNECT_TIMEOUT, 20)
    assert timeouts(3).connect == 3
    assert HttpClient()._client.timeout.connect == CONNECT_TIMEOUT
    assert NseClient()._client.timeout.connect == CONNECT_TIMEOUT
