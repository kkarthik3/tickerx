"""Zerodha Kite through the official hosted MCP server (https://mcp.kite.trade/mcp).

Ported from dalal-street-dashboard ``core/kite.py``: bridged with ``npx mcp-remote`` (the same
bridge Claude Desktop uses, sharing its saved login in ``~/.mcp-auth``), one long-lived process,
quote requests batched (≤500 instruments), a 15-second quote cache and a 5-minute back-off after a
failure so a dead session never slows pages down.

READ-ONLY BY DESIGN. Only the tool/mode pairs in ``READ_ONLY`` can be called; there is no code
path that places, modifies or cancels an order, GTT or alert, or logs out.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import threading
import time

from app.core.logging import get_logger

from ..models import Candles, ProviderError, Quote
from .base import MarketDataProvider
from .kite import instrument, parse_kite_quote

log = get_logger("app.market_data.kite_mcp")

KITE_URL = "https://mcp.kite.trade/mcp"
READ_ONLY = {
    "portfolio": {"holdings", "positions", "margins", "profile"},
    "market": {"quote", "ltp", "ohlc", "search", "historical"},
    "mutual_funds": {"holdings"},
    "session": {"status"},
}
PAUSE_SECONDS = 300


class KiteError(ProviderError):
    pass


class KiteBlocked(KiteError):
    pass


def npx_path() -> str | None:
    extra = ["/opt/homebrew/bin", "/usr/local/bin", os.path.expanduser("~/.nvm/versions/node"), "/usr/bin"]
    return shutil.which("npx", path=os.pathsep.join([os.environ.get("PATH", "")] + extra))


def guard(tool: str, args: dict | None) -> None:
    """Raise KiteBlocked unless this is an allow-listed read-only call."""
    mode = (args or {}).get("mode")
    if tool not in READ_ONLY or mode not in READ_ONLY[tool]:
        raise KiteBlocked(f"Blocked: Kite '{tool}' mode '{mode}' is not a read-only call. "
                          "The platform never changes holdings or orders.")


class Bridge:
    """One long-lived ``npx mcp-remote`` process. A single reader thread files every reply by id,
    so a slow or timed-out call can never swallow the answer meant for the next one."""

    def __init__(self) -> None:
        self.p: subprocess.Popen | None = None
        self.lock = threading.Lock()
        self.next_id = 10
        self.replies: dict[int, dict] = {}
        self.cv = threading.Condition()

    def _start(self) -> None:
        npx = npx_path()
        if not npx:
            raise KiteError("Node.js (npx) is not installed, so Kite MCP can't be reached.")
        env = dict(os.environ)
        env["PATH"] = os.pathsep.join([os.path.dirname(npx), env.get("PATH", "")])
        self.p = subprocess.Popen([npx, "-y", "mcp-remote", KITE_URL], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True, encoding="utf-8", env=env,
                                  **({"creationflags": 0x08000000} if os.name == "nt" else {}))
        with self.cv:
            self.replies.clear()
        threading.Thread(target=self._reader, args=(self.p,), daemon=True).start()
        self._send({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                    "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                               "clientInfo": {"name": "unified-trading-platform", "version": "0.2"}}})
        r = self._wait(1, 120)
        if not r or "result" not in r:
            self.close()
            raise KiteError("Kite MCP did not start. Log in to Kite through mcp-remote once, then retry.")
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _reader(self, proc: subprocess.Popen) -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            try:
                m = json.loads(line)
            except ValueError:
                continue
            if "id" in m:
                with self.cv:
                    self.replies[m["id"]] = m
                    self.cv.notify_all()
        with self.cv:
            self.cv.notify_all()

    def _send(self, o: dict) -> None:
        assert self.p is not None and self.p.stdin is not None
        self.p.stdin.write(json.dumps(o) + "\n")
        self.p.stdin.flush()

    def _wait(self, rid: int, timeout: float) -> dict | None:
        end = time.time() + timeout
        with self.cv:
            while rid not in self.replies:
                left = end - time.time()
                if left <= 0 or not self.p or self.p.poll() is not None:
                    return None
                self.cv.wait(min(left, 1.0))
            return self.replies.pop(rid)

    def close(self) -> None:
        if self.p:
            try:
                self.p.kill()
            except OSError:
                pass
        self.p = None

    def call(self, tool: str, args: dict, timeout: float = 60) -> object:
        guard(tool, args)
        r = None
        with self.lock:
            for attempt in (0, 1):
                try:
                    if not self.p or self.p.poll() is not None:
                        self._start()
                    self.next_id += 1
                    rid = self.next_id
                    self._send({"jsonrpc": "2.0", "id": rid, "method": "tools/call",
                                "params": {"name": tool, "arguments": args}})
                    r = self._wait(rid, timeout)
                    if r is None:
                        raise KiteError(f"Kite did not answer in {int(timeout)}s.")
                    break
                except (OSError, ValueError) as e:
                    self.close()
                    if attempt:
                        raise KiteError(f"Kite connection failed: {e}")
                except KiteError:
                    self.close()
                    if attempt:
                        raise
        assert r is not None
        return unwrap(r)


def unwrap(r: dict) -> object:
    """MCP tools/call reply → data (structuredContent, else JSON text content)."""
    if "error" in r:
        raise KiteError(f"Kite: {r['error'].get('message') or r['error']}")
    res = r.get("result") or {}
    if res.get("structuredContent") is not None:
        data = res["structuredContent"]
    else:
        txt = "".join(c.get("text", "") for c in res.get("content", []) if c.get("type") == "text")
        try:
            data = json.loads(txt)
        except ValueError:
            if res.get("isError") or txt.lower().startswith(("failed", "error")):
                raise KiteError(f"Kite: {txt[:300]}")
            data = {"text": txt}
    if res.get("isError"):
        raise KiteError(f"Kite: {json.dumps(data)[:300]}")
    return data


class KiteMcpClient:
    """Back-off, quote cache and the read-only helpers (holdings, positions, margins, quotes…)."""

    def __init__(self, bridge: Bridge | None = None) -> None:
        self.bridge = bridge or Bridge()
        self.pause_until = 0.0
        self.pause_why: str | None = None
        self.qcache: dict[str, tuple[float, dict]] = {}
        self.no_permission: set[str] = set()

    def available(self) -> bool:
        return bool(npx_path())

    def pause_reason(self) -> str | None:
        return self.pause_why if time.time() < self.pause_until else None

    def call(self, tool: str, args: dict, timeout: float = 60) -> object:
        if time.time() < self.pause_until:
            raise KiteError(f"Kite skipped for a few minutes after: {self.pause_why}")
        try:
            return self.bridge.call(tool, args, timeout)
        except KiteBlocked:
            raise
        except KiteError as e:
            if "permission" not in str(e).lower():
                self.pause_until, self.pause_why = time.time() + PAUSE_SECONDS, str(e)[:160]
            raise

    def status(self) -> object:
        self.pause_until, self.pause_why = 0.0, None  # a manual check always tries again
        return self.call("session", {"mode": "status"}, timeout=120)

    @staticmethod
    def _rows(d: object) -> list:
        if isinstance(d, list):
            return d
        return (d or {}).get("data") or [] if isinstance(d, dict) else []

    def raw_quotes(self, instruments: list[str], ttl: float = 15) -> dict[str, dict]:
        now = time.time()
        out, ask = {}, []
        for ins in dict.fromkeys(instruments):
            hit = self.qcache.get(ins)
            if hit and now - hit[0] < ttl:
                out[ins] = hit[1]
            else:
                ask.append(ins)
        for i in range(0, len(ask), 500):
            d = self.call("market", {"mode": "quote", "instruments": ask[i:i + 500]})
            for k, v in ((d or {}).get("data") or {}).items() if isinstance(d, dict) else []:
                self.qcache[k] = (now, v)
                out[k] = v
        return out

    def holdings(self) -> list[dict]:
        out = []
        for h in self._rows(self.call("portfolio", {"mode": "holdings", "type": "full", "limit": 500})):
            qty = (h.get("quantity") or 0) + (h.get("t1_quantity") or 0)
            if qty <= 0:
                continue
            out.append({"symbol": h.get("tradingsymbol"), "exchange": h.get("exchange"), "isin": h.get("isin"),
                        "qty": qty, "avg": h.get("average_price"), "price": h.get("last_price"),
                        "prev_close": h.get("close_price"), "pnl": h.get("pnl"),
                        "day_change_pct": h.get("day_change_percentage")})
        return out

    def mf_holdings(self) -> list[dict]:
        return [{"fund": h.get("fund") or h.get("tradingsymbol"), "isin": h.get("tradingsymbol"),
                 "folio": h.get("folio"), "units": h.get("quantity"), "avg_nav": h.get("average_price"),
                 "nav": h.get("last_price"), "pnl": h.get("pnl")}
                for h in self._rows(self.call("mutual_funds", {"mode": "holdings"}))]

    def positions(self) -> object:
        return self.call("portfolio", {"mode": "positions"})

    def margins(self) -> object:
        return self.call("portfolio", {"mode": "margins"})

    def historical(self, token: int, interval: str, frm: str, to: str) -> list:
        if "historical" in self.no_permission:
            raise KiteError("Kite historical candles are not enabled on this login.")
        try:
            d = self.call("market", {"mode": "historical", "instrument_token": int(token), "interval": interval,
                                     "from_date": frm, "to_date": to})
        except KiteError as e:
            if "permission" in str(e).lower():
                self.no_permission.add("historical")
            raise
        rows = d.get("data") if isinstance(d, dict) else d
        return rows or []


_client: KiteMcpClient | None = None
_client_lock = threading.Lock()


def client() -> KiteMcpClient:
    global _client
    with _client_lock:
        if _client is None:
            _client = KiteMcpClient()
        return _client


class KiteMcpProvider(MarketDataProvider):
    """Quotes through the Kite MCP bridge. Candles are not offered: most personal Kite logins get
    'Insufficient permission' for historical data, so the candle service falls back to Yahoo."""
    name = "kite_mcp"
    label = "Zerodha Kite (MCP, read-only)"
    mode = "live"
    poll_interval = 15.0  # the bridge caches quotes for 15 s

    def __init__(self, mcp: KiteMcpClient | None = None):
        self.mcp = mcp or client()
        if not self.mcp.available():
            raise ProviderError("Node.js (npx) is not installed, so the Kite MCP bridge can't start.")

    async def candles(self, symbol: str, tf: str, bars: int = 500) -> Candles:
        raise ProviderError("Kite MCP does not provide candles for this login; using the fallback provider")

    async def quotes(self, symbols: list[str]) -> dict[str, Quote]:
        ins = {instrument(s): s for s in symbols}
        raw = await asyncio.to_thread(self.mcp.raw_quotes, list(ins))
        return {ins[k]: parse_kite_quote(ins[k], v, self.mode, "kite (mcp)") for k, v in raw.items() if k in ins}

    async def check(self) -> dict:
        t0 = time.monotonic()
        st = await asyncio.to_thread(self.mcp.status)
        return {"ok": True, "latency_ms": round((time.monotonic() - t0) * 1000), "session": st}

    async def aclose(self) -> None:
        return None
