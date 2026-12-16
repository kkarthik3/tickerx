"""Market data API (Phase 2): data sources, universe, candles, quotes, NSE, watchlists.

Read endpoints are open to every signed-in role; changing the active provider, credentials or
refreshing shared data needs admin. All broker integrations are read-only: no endpoint here
places, modifies or cancels orders.
"""
from __future__ import annotations

import asyncio
import html
import secrets as pysecrets
import time

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.core import market_hours, settings_store
from app.core.audit import audit
from app.core.errors import AppError, NotFound
from app.core.security import DB, AdminUser, CurrentUser, TraderUser
from app.jobs.runner import runner
from app.market_data import bars as bar_service
from app.market_data import calendar, universe
from app.market_data import watchlists as wl
from app.market_data.models import TIMEFRAMES, ProviderError
from app.market_data.nse import INDEX_CSV, nse
from app.market_data.quote_hub import QUOTES
from app.market_data.registry import PROVIDERS, REGISTRY, SCOPE, build, provider_fields

from .admin import store_secret

router = APIRouter(tags=["market"])
MAX_QUOTE_SYMBOLS = 100
DEFAULT_TICKER = ["NIFTY 50", "NIFTY BANK", "SENSEX", "INDIA VIX", "NIFTY IT", "NIFTY FIN SERVICE"]


# ---------------------------------------------------------------------- data sources
class ActiveIn(BaseModel):
    provider: str


class CredentialsIn(BaseModel):
    values: dict[str, str] = Field(default_factory=dict)


@router.get("/market/providers")
def providers(_: CurrentUser):
    return {"providers": REGISTRY.describe(), "active": REGISTRY.active_id, "feed": QUOTES.status()}


@router.put("/market/providers/active")
def set_active(body: ActiveIn, admin: AdminUser, db: DB):
    REGISTRY.set_active(body.provider)
    audit(db, admin, "market.provider.set", body.provider)
    return {"active": REGISTRY.active_id}


@router.put("/market/providers/{pid}/credentials")
def set_credentials(pid: str, body: CredentialsIn, admin: AdminUser, db: DB):
    if pid not in PROVIDERS:
        raise NotFound("Unknown provider")
    allowed = {f["key"] for f in provider_fields(pid)}
    bad = sorted(set(body.values) - allowed)
    if bad:
        raise AppError(f"Not a credential of {pid}: {', '.join(bad)}", code="validation_error")
    for k, v in body.values.items():
        if v.strip():
            store_secret(db, admin, k, v.strip(), provider=pid)
    REGISTRY.reset(pid)
    return {"ok": True, "provider": next(p for p in REGISTRY.describe() if p["id"] == pid)}


@router.post("/market/providers/{pid}/check")
async def check_provider(pid: str, _: AdminUser):
    if pid not in PROVIDERS:
        raise NotFound("Unknown provider")
    prov = REGISTRY.get() if pid == REGISTRY.active_id else build(pid)
    try:
        return await asyncio.wait_for(prov.check(), timeout=45)
    except asyncio.TimeoutError:
        raise ProviderError(f"{pid} did not answer within 45 s")
    finally:
        if prov is not REGISTRY._instance:
            await prov.aclose()


@router.get("/market/feed")
def feed_status(_: CurrentUser):
    return QUOTES.status()


# ---------------------------------------------------------------------- Upstox OAuth (tredye-noti)
_oauth_states: dict[str, tuple[float, int]] = {}


class UpstoxConfigIn(BaseModel):
    redirect_uri: str = Field(min_length=8, max_length=300, pattern=r"^https?://")


class UpstoxTokenIn(BaseModel):
    token: str = Field(min_length=20, max_length=4096)


def _redirect_uri(db, request: Request | None = None) -> str:
    uri = settings_store.get_value(db, SCOPE, "upstox_redirect_uri")
    if uri:
        return uri
    base = str(request.base_url).rstrip("/") if request else "http://127.0.0.1:8800"
    return f"{base}/api/v1/market/upstox/callback"


@router.get("/market/upstox")
def upstox_status(request: Request, _: AdminUser, db: DB):
    from app.core.secrets import get_secret
    from app.market_data.providers.upstox import token_info
    return {"redirect_uri": _redirect_uri(db, request),
            "api_key_set": bool(get_secret("upstox_api_key")), "api_secret_set": bool(get_secret("upstox_api_secret")),
            "token": token_info(get_secret("upstox_access_token")),
            "extended_token": token_info(get_secret("upstox_extended_token"))}


@router.put("/market/upstox/config")
def upstox_config(body: UpstoxConfigIn, admin: AdminUser, db: DB):
    settings_store.set_value(db, SCOPE, "upstox_redirect_uri", body.redirect_uri)
    audit(db, admin, "market.upstox.config", body.redirect_uri)
    return {"redirect_uri": body.redirect_uri}


@router.post("/market/upstox/token")
async def upstox_token(body: UpstoxTokenIn, admin: AdminUser, db: DB):
    """Verify a pasted Upstox token (e.g. the 1-year Analytics token) and store it."""
    from app.market_data.providers.upstox import UpstoxProvider, normalize_bearer
    prov = UpstoxProvider(normalize_bearer(body.token))
    try:
        info = await prov.verify()
    finally:
        await prov.aclose()
    store_secret(db, admin, "upstox_access_token", normalize_bearer(body.token), provider="upstox")
    REGISTRY.reset("upstox")
    return {"ok": True, "token": info}


@router.get("/market/upstox/login")
def upstox_login(request: Request, admin: AdminUser, db: DB):
    from app.core.secrets import get_secret
    from app.market_data.providers.upstox import auth_url
    key = get_secret("upstox_api_key")
    if not key or not get_secret("upstox_api_secret"):
        raise AppError("Set the Upstox API key and secret first", code="not_configured")
    now = time.time()
    for s, (exp, _) in list(_oauth_states.items()):
        if exp < now:
            _oauth_states.pop(s, None)
    state = pysecrets.token_urlsafe(24)
    _oauth_states[state] = (now + 600, admin.id)
    return {"url": auth_url(key, _redirect_uri(db, request), state)}


@router.get("/market/upstox/callback", response_class=HTMLResponse, include_in_schema=False)
async def upstox_callback(request: Request, db: DB, code: str = "", state: str = "", error: str = ""):
    """OAuth redirect target. Public, but only accepted with a fresh state issued to an admin."""
    from app.db.models import User
    from app.market_data.providers.upstox import exchange_code
    rec = _oauth_states.pop(state, None)
    msg, ok = "", False
    if error:
        msg = f"Upstox returned an error: {error}"
    elif not rec or rec[0] < time.time():
        msg = "This login link has expired or was not started from the platform. Start again from Data Sources."
    elif not code:
        msg = "Upstox did not return an authorization code."
    else:
        try:
            profile = await exchange_code(code, _redirect_uri(db, request))
            admin = db.get(User, rec[1])
            from app.db.models import SecretIndex
            for name in ("upstox_access_token", "upstox_extended_token"):
                if db.get(SecretIndex, name) is None:
                    db.add(SecretIndex(name=name, provider="upstox", updated_by=admin.username if admin else "oauth"))
            audit(db, admin, "market.upstox.oauth", profile.get("user_id", ""))
            REGISTRY.reset("upstox")
            ok, msg = True, f"Connected to Upstox as {profile.get('user_name') or profile.get('user_id') or 'your account'}."
        except ProviderError as e:
            msg = str(e)
    target = "/settings/data-sources?upstox=" + ("ok" if ok else "error")
    page = (f"<!doctype html><meta charset='utf-8'><title>Upstox</title>"
            f"<body style='font-family:system-ui;padding:2rem'><p>{html.escape(msg)}</p>"
            f"<p><a href='{html.escape(target)}'>Back to Data Sources</a></p></body>")
    return HTMLResponse(page, status_code=200 if ok else 400)


# ---------------------------------------------------------------------- Zerodha Kite & Fyers daily login
BROKER_LOGIN = {"kite": ("Zerodha", "kite_api_key", "kite_api_secret", "kite_access_token"),
                "fyers": ("Fyers", "fyers_app_id", "fyers_secret_key", "fyers_access_token")}


OPENALGO_PATH = {"kite": "zerodha", "fyers": "fyers"}  # same callback paths as OpenAlgo
openalgo_router = APIRouter(include_in_schema=False)


class RedirectIn(BaseModel):
    redirect_uri: str = Field(min_length=8, max_length=300, pattern=r"^https?://")


def _broker(broker: str) -> tuple[str, str, str, str]:
    if broker not in BROKER_LOGIN:
        raise NotFound("Unknown broker")
    return BROKER_LOGIN[broker]


def _broker_redirect(db, broker: str, request: Request | None = None) -> str:
    uri = settings_store.get_value(db, SCOPE, f"{broker}_redirect_uri")
    if uri:
        return uri
    base = str(request.base_url).rstrip("/") if request else "http://127.0.0.1:8800"
    return f"{base}/{OPENALGO_PATH[broker]}/callback"


def _new_state(admin_id: int, broker: str) -> str:
    now = time.time()
    for s, (exp, _) in list(_oauth_states.items()):
        if exp < now:
            _oauth_states.pop(s, None)
    state = f"{broker}-" + pysecrets.token_urlsafe(24)
    _oauth_states[state] = (now + 600, admin_id)
    return state


@router.get("/market/{broker}/connection")
def broker_connection(broker: str, request: Request, _: AdminUser, db: DB):
    from app.core.secrets import get_secret
    _, key, secret, token = _broker(broker)
    return {"redirect_uri": _broker_redirect(db, broker, request), "api_key_set": bool(get_secret(key)),
            "api_secret_set": bool(get_secret(secret)), "token_set": bool(get_secret(token))}


@router.put("/market/{broker}/redirect")
def broker_redirect(broker: str, body: RedirectIn, admin: AdminUser, db: DB):
    _broker(broker)
    settings_store.set_value(db, SCOPE, f"{broker}_redirect_uri", body.redirect_uri)
    audit(db, admin, f"market.{broker}.config", body.redirect_uri)
    return {"redirect_uri": body.redirect_uri}


@router.get("/market/{broker}/login")
def broker_login(broker: str, request: Request, admin: AdminUser, db: DB):
    from app.core.secrets import get_secret
    name, key_name, secret_name, _ = _broker(broker)
    key = get_secret(key_name)
    if not key or not get_secret(secret_name):
        raise AppError(f"Save the {name} API key and secret first", code="not_configured")
    state = _new_state(admin.id, broker)
    if broker == "kite":
        from app.market_data.providers.kite import login_url
        return {"url": login_url(key, state)}
    from app.market_data.providers.fyers import auth_url
    return {"url": auth_url(key, _broker_redirect(db, broker, request), state)}


@router.get("/market/{broker}/callback", response_class=HTMLResponse, include_in_schema=False)
async def broker_callback(broker: str, request: Request, db: DB, state: str = "", status: str = "",
                          request_token: str = "", auth_code: str = "", s: str = "", message: str = ""):
    """Login redirect target (Kite: request_token + status; Fyers: auth_code + s). Public, but only
    accepted with a fresh state issued to an admin for this broker."""
    from app.db.models import User
    name, _, _, token_name = _broker(broker)
    rec = _oauth_states.pop(state, None)
    code = request_token if broker == "kite" else auth_code
    failed = (status and status != "success") or (s and s != "ok")
    msg, ok = "", False
    if failed:
        msg = f"{name} returned an error: {message or status or s}"
    elif not rec or rec[0] < time.time() or not state.startswith(f"{broker}-"):
        msg = "This login link has expired or was not started from the platform. Start again from Data Sources."
    elif not code:
        msg = f"{name} did not return a login code."
    else:
        try:
            if broker == "kite":
                from app.market_data.providers.kite import exchange_request_token
                profile = await exchange_request_token(code)
            else:
                from app.market_data.providers.fyers import exchange_auth_code
                profile = await exchange_auth_code(code)
            admin = db.get(User, rec[1])
            from app.db.models import SecretIndex
            if db.get(SecretIndex, token_name) is None:
                db.add(SecretIndex(name=token_name, provider=broker, updated_by=admin.username if admin else "oauth"))
            audit(db, admin, f"market.{broker}.login", profile.get("user_id", ""))
            REGISTRY.reset(broker)
            REGISTRY.set_active(broker)  # a successful login makes this broker the live data source
            audit(db, admin, "market.provider.set", broker)
            who = profile.get("user_name") or profile.get("user_id")
            ok, msg = True, f"Connected to {name}" + (f" as {who}." if who else ".")
        except ProviderError as e:
            msg = str(e)
    target = f"/settings/data-sources?{broker}=" + ("ok" if ok else "error")
    page = (f"<!doctype html><meta charset='utf-8'><title>{name}</title>"
            f"<body style='font-family:system-ui;padding:2rem'><p>{html.escape(msg)}</p>"
            f"<p><a href='{html.escape(target)}'>Back to Data Sources</a></p>"
            + f"<script>setTimeout(()=>location.href={target!r},{1200 if ok else 4000})</script>"
            + "</body>")
    return HTMLResponse(page, status_code=200 if ok else 400)


@router.post("/market/kite-mcp/check")
async def kite_mcp_check(_: AdminUser):
    from app.market_data.providers.kite_mcp import client
    c = client()
    if not c.available():
        raise ProviderError("Node.js (npx) is not installed, so the Kite MCP bridge can't start.")
    return {"ok": True, "session": await asyncio.to_thread(c.status)}


# ---------------------------------------------------------------------- universe
@router.get("/market/universe/search")
def universe_search(_: CurrentUser, q: str = Query(min_length=1, max_length=40), limit: int = Query(20, ge=1, le=50)):
    return {"results": universe.search(q, limit)}


@router.get("/market/universe/lookup/{text}")
def universe_lookup(text: str, _: CurrentUser):
    if text.upper() in universe.INDEX_SYMBOLS:
        return {"result": next(c for c in universe._index_cards(text.upper()) if c["symbol"] == text.upper())}
    r = universe.lookup(text)
    if not r:
        raise NotFound(f"{text} is not a listed NSE/BSE stock")
    return {"result": universe.card(r)}


@router.get("/market/universe/stats")
def universe_stats(_: CurrentUser):
    return universe.stats()


@router.get("/market/universe/list")
def universe_list(_: CurrentUser, where: str = Query("all", pattern="^(all|both|nse_only|bse_only)$"),
                  q: str = Query("", max_length=40), offset: int = Query(0, ge=0),
                  limit: int = Query(50, ge=1, le=200), etfs: bool = False):
    return universe.listing(where, q, offset, limit, etfs)


@router.get("/market/indices")
def index_list(_: CurrentUser):
    return {"indices": [{"symbol": s, "name": n, "group": g} for s, n, g in universe.INDICES],
            "sector_map": universe.SECTOR_INDEX_MAP}


# ---------------------------------------------------------------------- candles & quotes
@router.get("/market/candles/{symbol}")
async def candles(symbol: str, _: CurrentUser, tf: str = Query("1d"), bars: int = Query(500, ge=1, le=5000)):
    if tf not in TIMEFRAMES:
        raise AppError(f"tf must be one of {', '.join(TIMEFRAMES)}", code="validation_error")
    sym = wl.normalize_symbol(symbol)
    if not sym:
        raise AppError(f"Not a valid symbol: {symbol}", code="validation_error")
    c = await bar_service.get_candles(sym, tf, bars)
    return c.to_json()


@router.get("/market/quotes")
async def quotes(_: CurrentUser, symbols: str = Query(min_length=1, max_length=4000)):
    syms, bad = wl.clean_symbols(symbols.split(","))
    if len(syms) > MAX_QUOTE_SYMBOLS:
        raise AppError(f"At most {MAX_QUOTE_SYMBOLS} symbols per request", code="validation_error")
    prov = REGISTRY.get()
    got = await prov.quotes(syms)
    QUOTES.publish(got)
    now, is_open = time.time(), market_hours.is_open()
    return {"provider": prov.name, "mode": prov.mode, "quotes": {s: q.to_json(now, is_open) for s, q in got.items()},
            "missing": [s for s in syms if s not in got], "invalid": bad}


@router.get("/market/ticker/default")
def ticker_default(_: CurrentUser):
    return {"symbols": DEFAULT_TICKER}


@router.get("/market/bars/inventory")
def bar_inventory(_: AdminUser):
    inv = bar_service.store().inventory()
    return {"files": len(inv), "bytes": sum(x["bytes"] for x in inv), "items": inv[:500]}


# ---------------------------------------------------------------------- NSE website
@router.get("/market/nse/status")
def nse_status(_: CurrentUser):
    return nse().market_status()


@router.get("/market/nse/indices")
def nse_indices(_: CurrentUser):
    return nse().indices()


@router.get("/market/nse/movers")
def nse_movers(_: CurrentUser, kind: str = Query("gainers", pattern="^(gainers|losers)$")):
    return nse().movers("gainers" if kind == "gainers" else "loosers")


@router.get("/market/nse/quote/{symbol}")
def nse_quote(symbol: str, _: CurrentUser):
    sym = wl.normalize_symbol(symbol)
    if not sym or sym.startswith("BSE:") or sym in universe.INDEX_SYMBOLS:
        raise AppError("NSE quotes are for NSE equity symbols", code="validation_error")
    return nse().quote(sym)


@router.get("/market/nse/constituents/{bucket}")
def nse_constituents(bucket: str, _: CurrentUser):
    if bucket not in INDEX_CSV:
        raise NotFound(f"Unknown bucket; use one of {', '.join(INDEX_CSV)}")
    return nse().constituents(bucket)


@router.post("/market/holidays/refresh")
def holidays_refresh(admin: AdminUser, db: DB):
    out = calendar.refresh()
    audit(db, admin, "market.holidays.refresh", "", count=out["count"])
    return out


@router.post("/market/universe/refresh", status_code=202)
def universe_refresh(user: TraderUser):
    job = runner().start("market_data.universe_refresh", {}, user_id=user.id, role=user.role)
    return job.view()


# ---------------------------------------------------------------------- watchlists
class WatchlistIn(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    symbols: list[str] = Field(default_factory=list, max_length=wl.MAX_ITEMS)


class WatchlistPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    symbols: list[str] | None = Field(default=None, max_length=wl.MAX_ITEMS)
    notes: dict[str, str] | None = None


class SymbolIn(BaseModel):
    symbol: str = Field(min_length=1, max_length=40)


class OrderIn(BaseModel):
    ids: list[int]


class ImportIn(BaseModel):
    source: str = Field(pattern="^(dalal|mit|tredye|text)$")
    text: str | None = Field(default=None, max_length=20000)
    name: str | None = Field(default=None, max_length=64)


def _valid(symbols: list[str]) -> list[str]:
    ok, bad = wl.clean_symbols(symbols)
    if bad:
        raise AppError(f"Not valid symbols: {', '.join(bad[:10])}", code="invalid_symbols", details={"invalid": bad})
    return ok


@router.get("/watchlists")
def watchlists(user: CurrentUser, db: DB):
    return {"watchlists": wl.list_for(db, user.id)}


@router.post("/watchlists", status_code=201)
def create_watchlist(body: WatchlistIn, user: CurrentUser, db: DB):
    return wl.view(wl.create(db, user.id, body.name, _valid(body.symbols)))


@router.patch("/watchlists/{wid}")
def patch_watchlist(wid: int, body: WatchlistPatch, user: CurrentUser, db: DB):
    w = wl.get_owned(db, user.id, wid)
    syms = _valid(body.symbols) if body.symbols is not None else None
    notes = {wl.normalize_symbol(k) or k: v for k, v in (body.notes or {}).items()}
    return wl.view(wl.update(db, w, body.name, syms, notes))


@router.delete("/watchlists/{wid}")
def delete_watchlist(wid: int, user: CurrentUser, db: DB):
    db.delete(wl.get_owned(db, user.id, wid))
    return {"ok": True}


@router.post("/watchlists/{wid}/symbols")
def add_symbol(wid: int, body: SymbolIn, user: CurrentUser, db: DB):
    w = wl.get_owned(db, user.id, wid)
    sym = _valid([body.symbol])[0]
    syms = [i.symbol for i in w.items]
    if sym not in syms:
        wl.update(db, w, None, syms + [sym])
    return wl.view(w)


@router.delete("/watchlists/{wid}/symbols/{symbol}")
def remove_symbol(wid: int, symbol: str, user: CurrentUser, db: DB):
    w = wl.get_owned(db, user.id, wid)
    sym = wl.normalize_symbol(symbol) or symbol.upper()
    wl.update(db, w, None, [i.symbol for i in w.items if i.symbol != sym])
    return wl.view(w)


@router.put("/watchlists/order")
def order_watchlists(body: OrderIn, user: CurrentUser, db: DB):
    for pos, wid in enumerate(body.ids):
        wl.get_owned(db, user.id, wid).position = pos
    return {"watchlists": wl.list_for(db, user.id)}


@router.get("/watchlists/import/sources")
def import_sources(_: CurrentUser):
    return {"sources": wl.preview_sources()}


@router.post("/watchlists/import")
def import_watchlists(body: ImportIn, user: CurrentUser, db: DB):
    out = wl.import_lists(db, user.id, body.source, body.text, body.name)
    audit(db, user, "watchlist.import", body.source, count=len(out["imported"]))
    return out


@openalgo_router.get("/zerodha/callback", response_class=HTMLResponse)
async def zerodha_callback(request: Request, db: DB, state: str = "", status: str = "", request_token: str = ""):
    """OpenAlgo-style redirect URL for Zerodha (``http://<host>/zerodha/callback``)."""
    return await broker_callback("kite", request, db, state=state, status=status, request_token=request_token)


@openalgo_router.get("/fyers/callback", response_class=HTMLResponse)
async def fyers_callback(request: Request, db: DB, state: str = "", s: str = "", auth_code: str = "", message: str = ""):
    """OpenAlgo-style redirect URL for Fyers (``http://<host>/fyers/callback``)."""
    return await broker_callback("fyers", request, db, state=state, s=s, auth_code=auth_code, message=message)
