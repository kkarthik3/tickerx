"""Provider adapters against mocked transports (no network): Yahoo, Angel One, Kite Connect,
Kite MCP bridge and Upstox (REST, OAuth, protobuf feed)."""
import json
import struct
import time

import httpx
import pytest

from app.market_data.models import ProviderError


def _mock(handler, base):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url=base)


# ---------------------------------------------------------------------- Yahoo
async def test_yahoo_candles_quotes_and_symbol_mapping():
    from app.market_data.providers.yahoo import YahooProvider, ysym
    assert ysym("RELIANCE") == "RELIANCE.NS" and ysym("BSE:AMBALALSA") == "AMBALALSA.BO"
    assert ysym("NIFTY 50") == "^NSEI" and ysym("NSE:TCS") == "TCS.NS"

    def handler(req: httpx.Request) -> httpx.Response:
        if "/v8/finance/chart/" in req.url.path:
            return httpx.Response(200, json={"chart": {"result": [{"timestamp": [100, 200, 300], "indicators": {"quote": [
                {"open": [1, 2, None], "high": [2, 3, 4], "low": [0.5, 1, 2], "close": [1.5, 2.5, 3], "volume": [10, None, 5]}]}}]}})
        if req.url.path == "/v7/finance/spark":
            return httpx.Response(200, json={"spark": {"result": [{"symbol": "TCS.NS", "response": [
                {"meta": {"regularMarketPrice": 3100, "chartPreviousClose": 3000, "regularMarketTime": 1234,
                          "regularMarketVolume": 77}}]}]}})
        return httpx.Response(404)

    y = YahooProvider(_mock(handler, "https://query1.finance.yahoo.com"))
    c = await y.candles("TCS", "1d", 10)
    assert list(c.t) == [100, 200] and c.v[1] == 0 and c.mode == "delayed"  # None-price row dropped
    q = await y.quotes(["TCS"])
    assert q["TCS"].ltp == 3100 and q["TCS"].prev_close == 3000 and q["TCS"].exchange_ts == 1234
    with pytest.raises(ProviderError):
        await y.candles("TCS", "2h")


async def test_yahoo_errors_become_provider_errors():
    from app.market_data.providers.yahoo import YahooProvider
    y = YahooProvider(_mock(lambda r: httpx.Response(500), "https://query1.finance.yahoo.com"))
    with pytest.raises(ProviderError, match="Yahoo error 500"):
        await y.candles("TCS", "1d")


# ---------------------------------------------------------------------- Angel One
def test_totp_rfc6238_vector():
    from app.market_data.providers.angel import totp
    # RFC 6238 SHA1 test key "12345678901234567890"; T=59 → 94287082 (8 digits)
    assert totp("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", at=59, digits=8) == "94287082"
    assert totp("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", at=1111111109, digits=8) == "07081804"


def test_angel_parse_tick_quote_mode():
    from app.market_data.providers.angel import parse_tick
    msg = bytearray(123)
    msg[0], msg[1] = 2, 1
    msg[2:7] = b"2885\x00"
    struct.pack_into("<qq", msg, 35, 1_700_000_000_000, 250050)
    struct.pack_into("<q", msg, 67, 12345)
    struct.pack_into("<q", msg, 115, 248000)
    t = parse_tick(bytes(msg))
    assert t["token"] == "2885" and t["ltp"] == 2500.5 and t["volume"] == 12345 and t["close"] == 2480.0
    assert parse_tick(b"short") is None


async def test_angel_login_and_quotes():
    from app.market_data.providers.angel import AngelProvider
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req.url.path)
        if req.url.path.endswith("loginByPassword"):
            body = json.loads(req.content)
            assert body["clientcode"] == "C1" and len(body["totp"]) == 6
            return httpx.Response(200, json={"status": True, "data": {"jwtToken": "J", "feedToken": "F"}})
        if req.url.path.endswith("/quote/"):
            assert req.headers["authorization"] == "Bearer J"
            return httpx.Response(200, json={"status": True, "data": {"fetched": [
                {"exchange": "NSE", "symbolToken": "2885", "ltp": 2500, "close": 2450, "tradeVolume": 9,
                 "exchFeedTime": "12-Dec-2026 10:00:00"}]}})
        return httpx.Response(404)

    a = AngelProvider("K", "C1", "1234", "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", client=_mock(handler, "https://x"))
    a.load_master_rows([{"exch_seg": "NSE", "symbol": "RELIANCE-EQ", "token": "2885", "name": "RELIANCE"},
                        {"exch_seg": "NSE", "symbol": "Nifty 50", "token": "99926000", "name": "NIFTY",
                         "instrumenttype": "AMXIDX"}])
    assert a.tokens["NIFTY 50"] == ("NSE", "99926000")
    q = await a.quotes(["RELIANCE", "UNKNOWN"])
    assert q["RELIANCE"].ltp == 2500 and q["RELIANCE"].prev_close == 2450 and "UNKNOWN" not in q
    assert seen[0].endswith("loginByPassword")


async def test_angel_missing_credentials(app):
    from app.market_data.providers.angel import AngelProvider
    with pytest.raises(ProviderError, match="credentials missing"):
        AngelProvider.from_secrets()


# ---------------------------------------------------------------------- Kite Connect
async def test_kite_quotes_and_403():
    from app.market_data.providers.kite import KiteProvider, instrument
    assert instrument("SENSEX") == "BSE:SENSEX" and instrument("BSE:XYZ") == "BSE:XYZ" and instrument("TCS") == "NSE:TCS"

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.headers["authorization"] == "token k:t"
        return httpx.Response(200, json={"data": {"NSE:TCS": {"last_price": 3100, "volume": 5,
                                                             "ohlc": {"close": 3000, "open": 3010},
                                                             "last_trade_time": "2026-12-11 15:29:59"}}})

    k = KiteProvider("k", "t", client=_mock(handler, "https://api.kite.trade"))
    k.quote_limiter.min_gap = 0
    q = await k.quotes(["TCS"])
    assert q["TCS"].ltp == 3100 and q["TCS"].prev_close == 3000 and q["TCS"].exchange_ts
    k2 = KiteProvider("k", "t", client=_mock(lambda r: httpx.Response(403), "https://api.kite.trade"))
    with pytest.raises(ProviderError, match="expired"):
        await k2.quotes(["TCS"])


# ---------------------------------------------------------------------- Kite MCP (dalal)
def test_kite_mcp_guard_blocks_everything_but_reads():
    from app.market_data.providers.kite_mcp import KiteBlocked, guard
    guard("market", {"mode": "quote"})
    guard("portfolio", {"mode": "holdings"})
    for tool, mode in [("orders", "place"), ("portfolio", "exit"), ("market", "gtt"), ("session", "logout")]:
        with pytest.raises(KiteBlocked):
            guard(tool, {"mode": mode})


def test_kite_mcp_unwrap_and_client_cache_and_pause():
    from app.market_data.providers.kite_mcp import KiteError, KiteMcpClient, unwrap
    assert unwrap({"result": {"structuredContent": {"a": 1}}}) == {"a": 1}
    assert unwrap({"result": {"content": [{"type": "text", "text": '{"b": 2}'}]}}) == {"b": 2}
    with pytest.raises(KiteError):
        unwrap({"result": {"isError": True, "content": [{"type": "text", "text": "Error: nope"}]}})

    class FakeBridge:
        calls = 0
        fail = False

        def call(self, tool, args, timeout=60):
            FakeBridge.calls += 1
            if self.fail:
                raise KiteError("session expired")
            return {"data": {i: {"last_price": 10, "ohlc": {"close": 9}} for i in args["instruments"]}}

    fb = FakeBridge()
    c = KiteMcpClient(bridge=fb)
    assert c.raw_quotes(["NSE:TCS"])["NSE:TCS"]["last_price"] == 10
    c.raw_quotes(["NSE:TCS"])
    assert FakeBridge.calls == 1  # served from the 15 s cache
    fb.fail = True
    with pytest.raises(KiteError):
        c.raw_quotes(["NSE:INFY"])
    assert c.pause_reason()  # 5-minute back-off after a failure
    with pytest.raises(KiteError, match="skipped"):
        c.raw_quotes(["NSE:WIPRO"])


# ---------------------------------------------------------------------- Upstox (tredye)
def _jwt(exp: float, iat: float) -> str:
    import base64
    b = base64.urlsafe_b64encode(json.dumps({"exp": exp, "iat": iat, "sub": "U1"}).encode()).decode().rstrip("=")
    return f"h.{b}.s"


def test_upstox_token_info_types():
    from app.market_data.providers.upstox import normalize_bearer, token_info
    now = time.time()
    assert normalize_bearer("Bearer abc ") == "abc"
    assert token_info(_jwt(now + 300 * 86400, now))["token_type"] == "analytics"
    daily = token_info(_jwt(now + 3600, now))
    assert daily["token_type"] == "daily_oauth" and not daily["expired"] and daily["expires_in_hours"] == 1.0
    assert token_info(_jwt(now - 10, now - 3600))["expired"]
    assert token_info("")["has_token"] is False


def test_upstox_proto_roundtrip_and_feed_parse():
    from app.market_data.providers import upstox_proto as up
    from app.market_data.providers.upstox import parse_feed
    frame = up.encode({
        "type": 1, "currentTs": 1_765_500_000_000,
        "marketInfo": {"segmentStatus": {"NSE_EQ": 2}},
        "feeds": {
            "NSE_EQ|INE002A01018": {"fullFeed": {"marketFF": {
                "ltpc": {"ltp": 1500.5, "ltt": 1_765_500_000_000, "ltq": 3, "cp": 1490.0},
                "marketLevel": {"bidAskQuote": [{"bidQ": 10, "bidP": 1500.4, "askQ": 5, "askP": 1500.6}]},
                "marketOHLC": {"ohlc": [{"interval": "1d", "open": 1491, "high": 1505, "low": 1488, "close": 1500.5,
                                         "vol": 1000, "ts": 1}]},
                "atp": 1499.2, "vtt": 123456, "tbq": 3000, "tsq": 1000}}},
            "NSE_INDEX|Nifty 50": {"fullFeed": {"indexFF": {"ltpc": {"ltp": 24000.0, "cp": 23900.0}}}},
            "NSE_EQ|UNKNOWN": {"ltpc": {"ltp": 1.0}},
        }})
    obj = up.decode(frame)
    assert obj["feeds"]["NSE_EQ|INE002A01018"]["fullFeed"]["marketFF"]["vtt"] == 123456
    quotes, status = parse_feed(frame, {"NSE_EQ|INE002A01018": "RELIANCE", "NSE_INDEX|Nifty 50": "NIFTY 50"})
    assert status == "NORMAL_OPEN" and set(quotes) == {"RELIANCE", "NIFTY 50"}
    r = quotes["RELIANCE"]
    assert r.ltp == 1500.5 and r.prev_close == 1490 and r.volume == 123456 and r.exchange_ts == 1_765_500_000
    assert r.extra["imb"] == 50.0 and r.extra["book_buy_pct"] == 75.0 and r.extra["bid"] == 1500.4
    assert r.extra["high"] == 1505 and r.extra["depth"]["sell"][0]["price"] == 1500.6
    assert quotes["NIFTY 50"].prev_close == 23900
    # unknown fields are skipped, truncated frames raise
    assert up.decode(up._key(99, 0) + up._enc_varint(5) + up.encode({"currentTs": 7}))["currentTs"] == 7
    with pytest.raises(up.DecodeError):
        up.decode(frame[:-3])


async def test_upstox_rest_quotes_candles_and_extended_fallback(app):
    from app.market_data.providers.upstox import UpstoxProvider
    now = time.time()
    expired, extended = _jwt(now - 60, now - 86400), _jwt(now + 86400, now)
    used = []

    def handler(req: httpx.Request) -> httpx.Response:
        used.append(req.headers["authorization"])
        if req.headers["authorization"] != f"Bearer {extended}":
            return httpx.Response(401, json={"errors": [{"message": "expired"}]})
        if req.url.path == "/v2/market-quote/quotes":
            return httpx.Response(200, json={"data": {"NSE_EQ:RELIANCE": {
                "instrument_token": "NSE_EQ|INE002A01018", "last_price": 1500, "net_change": 10,
                "ohlc": {"close": 1500, "open": 1495}, "volume": 5, "total_buy_quantity": 30, "total_sell_quantity": 10,
                "last_trade_time": "1765500000000"}}})
        if "/v3/historical-candle/intraday/" in req.url.path:
            return httpx.Response(200, json={"data": {"candles": [["2026-12-11T09:16:00+05:30", 3, 4, 2, 3.5, 7, 0]]}})
        if "/v3/historical-candle/" in req.url.path:
            return httpx.Response(200, json={"data": {"candles": [
                ["2026-12-10T09:16:00+05:30", 2, 3, 1, 2.5, 5, 0], ["2026-12-10T09:15:00+05:30", 1, 2, 0.5, 1.5, 4, 0]]}})
        return httpx.Response(404)

    u = UpstoxProvider(expired, extended, client=_mock(handler, "https://api.upstox.com"))
    u.load_instrument_rows([{"instrument_key": "NSE_EQ|INE002A01018", "segment": "NSE_EQ", "instrument_type": "EQ",
                             "trading_symbol": "RELIANCE", "name": "RELIANCE INDUSTRIES"}])
    q = await u.quotes(["RELIANCE"])
    r = q["RELIANCE"]
    assert r.prev_close == 1490 and r.extra["imb"] == 50.0 and r.exchange_ts == 1_765_500_000
    assert u.access_token == extended  # promoted after the daily token expired
    c = await u.candles("RELIANCE", "1m", 10)
    assert len(c) == 3 and list(c.c) == [1.5, 2.5, 3.5]  # oldest first, intraday appended
    with pytest.raises(ProviderError, match="not found"):
        await u.candles("NOPE", "1m")


async def test_upstox_exchange_code_stores_tokens(app):
    from app.core.secrets import get_secret, set_secret
    from app.market_data.providers.upstox import auth_url, exchange_code
    assert "client_id=K" in auth_url("K", "http://127.0.0.1:8800/cb", "s1") and "state=s1" in auth_url("K", "x", "s1")
    with pytest.raises(ProviderError, match="not configured"):
        await exchange_code("c", "http://cb")
    set_secret("upstox_api_key", "K")
    set_secret("upstox_api_secret", "S")

    def handler(req: httpx.Request) -> httpx.Response:
        form = dict(x.split("=") for x in req.content.decode().split("&"))
        assert form["client_secret"] == "S" and form["grant_type"] == "authorization_code"
        return httpx.Response(200, json={"access_token": "Bearer AT", "extended_token": "ET", "user_id": "U1"})

    prof = await exchange_code("code1", "http://cb", client=_mock(handler, "https://api.upstox.com"))
    assert prof["user_id"] == "U1" and get_secret("upstox_access_token") == "AT" and get_secret("upstox_extended_token") == "ET"
