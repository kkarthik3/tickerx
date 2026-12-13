"""Order-flow desk service: tredye-noti ``src/service/flow-service.js`` on the platform.

One poll (every ``pollIntervalSec``, 60 s by default) builds the F&O universe, ranks it with the
5-check confluence engine, locates each leader's actionable order block, raises alerts and advances
the outcome of every earlier alert. Where the data comes from:

  universe   Tredye's data feed (``orderflow.json`` + ``flow.json`` + intraday shards) when it answers;
             else Tredye's signed-in API with the ``tredye_email`` / ``tredye_password`` /
             ``tredye_cookie`` secrets an admin stores; else the last feed snapshot tredye-noti saved
             (``UTP_FLOW_SNAPSHOT_FILE``, read only); else the original's demo fixture.
  prices     the platform's active broker provider (Upstox, Angel, Kite): one quote batch per poll plus
             the live quote hub's ticks, exactly where tredye merged Upstox quotes and WebSocket ticks.
  tape       today's 1-minute candles per stock (``LivePathTracker``), seeded from the broker's
             intraday candles every 15 minutes while the market trades and saved to
             ``<data_dir>/flow/live-candles/<day>.json``. When the feed is not from today, POC, CVD and
             buy % come from this tape, as in the original.

Deliberate differences (see docs/PHASE_5_REPORT.md):
  - The saved snapshot is labelled ``SNAPSHOT`` (the original called it ``LIVE``) and raises no alerts:
    its prices belong to another day. With broker quotes on top it becomes ``LIVE_QUOTES`` (the
    original's ``UPSTOX_LIVE``).
  - Polling runs while the market is open, or while someone has the desk open (10 minutes), not 24/7.
  - Alerts go to the platform WebSocket (``orderflow`` topic); desktop notifications arrive in Phase 7.
Nothing here places orders.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.core import market_hours
from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.secrets import get_secret
from app.core import settings_store
from app.db.domain_models import FlowAlert, FlowAlertOutcome, FlowSnapshot
from app.db.base import session_scope

from .confluence import score_and_rank_universe, trailing_range_pct
from .js import fixed, jnum, jround, nz
from .orderblocks import locate_actionable_ob
from .outcomes import advance_outcome, build_edge_report, create_outcome_seed
from .ranking import build_order_block_real_data, compare_order_block_candidates, compute_setup_score, directional_flow_metrics
from .signals import SignalEngine
from .tape import AggressorTracker, LivePathTracker, compact_intraday_path, ist_date_key, session_day, session_live, tape_flow_stats

log = get_logger("app.flow")
SCOPE = "orderflow"
DEFAULTS: dict[str, Any] = {"pollIntervalSec": 60, "topN": 5, "minAgree": 4, "confirmPolls": 2, "obProximityPct": 0.5,
                            "cooldownMinutes": 20, "minPrice": 0, "sectors": [], "watchlist": [], "ignoreSymbols": [],
                            "soundOnInZone": True, "soundOnApproach": True, "openSummaryAlert": True}
LIVE_MODES = ("LIVE", "LIVE_QUOTES")
SNAPSHOT_FIELDS = ["symbol", "ltp", "chgPct", "vwap", "buyPct", "side", "agree", "checks", "strength", "rupeeFlowCr", "imb"]
IDLE_AFTER = 600.0
FEED_RETRY = 600.0  # a dead Tredye feed is retried every 10 minutes, not on every poll (each try can take 8-16 s)
FIXTURE = Path(__file__).with_name("demo_fixture.json")
DATA_BASE = "https://data.tredye.com/data"
SITE = "https://www.tredye.com"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/135.0.0.0 Safari/537.36"


def now_ms() -> int:
    return int(time.time() * 1000)


def _clean_bu(bu: Any) -> str | None:
    import re
    return re.sub(r"\bBUILDUP$", "BUILD-UP", str(bu).strip().upper()) if bu else None


# ---------------------------------------------------------------------- Tredye feed
class TredyeFeed:
    """tredye-noti ``src/tredye/client.js``: data feed first, then the cached snapshot, then the signed-in API."""

    def __init__(self) -> None:
        self.last_error: str | None = None
        self.backoff_until = 0.0
        self.feed_error: str | None = None
        self.feed_down_until = 0.0  # after a failed data-feed fetch, skip it for FEED_RETRY seconds
        self._cookies: dict[str, str] = {}
        self._snap: dict | None = None
        self._snap_mtime = 0.0

    def _http(self):
        import httpx
        return httpx.Client(timeout=8.0, headers={"User-Agent": UA, "Accept": "application/json",
                                                   "Referer": f"{SITE}/pulse/?view=orderflow", "Origin": SITE})

    def _data(self, name: str) -> dict:
        with self._http() as c:
            r = c.get(f"{DATA_BASE}/{name}")
        if r.status_code != 200:
            raise RuntimeError(f"HTTP {r.status_code} fetching {name}")
        return r.json()

    def has_login(self) -> bool:
        return bool(get_secret("tredye_cookie") or (get_secret("tredye_email") and get_secret("tredye_password")))

    def _login(self, c) -> None:
        email, pw = (get_secret("tredye_email") or "").strip().lower(), get_secret("tredye_password") or ""
        if not email or not pw:
            raise RuntimeError("Missing Tredye email/password or session cookie")
        r = c.post(f"{SITE}/api/auth/login", json={"email": email, "username": email, "password": pw},
                   headers={"Content-Type": "application/json", "Referer": f"{SITE}/login/"})
        self._cookies.update(dict(r.cookies))
        if r.status_code == 429:
            self.backoff_until = time.time() + float(r.headers.get("retry-after") or 30)
            raise RuntimeError("Tredye login rate-limited (429)")
        if r.status_code >= 400:
            raise RuntimeError(f"Tredye login failed with HTTP {r.status_code}")

    def _api(self, path: str) -> dict:
        if time.time() < self.backoff_until:
            raise RuntimeError(f"Backing off for {int(self.backoff_until - time.time())}s after a 429")
        if not self.has_login():
            err = RuntimeError("Not signed in to Tredye (HTTP 401). An admin can store the tredye_email and "
                               "tredye_password (or tredye_cookie) secrets.")
            err.status = 401  # type: ignore[attr-defined]
            raise err
        manual = get_secret("tredye_cookie") or ""
        for part in manual.split(";"):
            if "=" in part:
                k, v = part.split("=", 1)
                self._cookies.setdefault(k.strip(), v.strip())
        with self._http() as c:
            if not self._cookies:
                self._login(c)
            r = c.get(f"{SITE}{path}", cookies=self._cookies)
            if r.status_code == 401 and get_secret("tredye_email"):
                self._login(c)
                r = c.get(f"{SITE}{path}", cookies=self._cookies)
            self._cookies.update(dict(r.cookies))
        if r.status_code == 429:
            self.backoff_until = time.time() + float(r.headers.get("retry-after") or 60)
        if r.status_code >= 400:
            err = RuntimeError(f"HTTP {r.status_code} on {path}")
            err.status = r.status_code  # type: ignore[attr-defined]
            raise err
        return r.json()

    def snapshot(self) -> dict | None:
        p = get_settings().flow_snapshot_file
        try:
            m = p.stat().st_mtime
            if self._snap is None or m != self._snap_mtime:
                snap = json.loads(p.read_text(encoding="utf-8"))
                for s in (snap.get("orderflow") or {}).get("stocks") or []:
                    s["buildup"] = _clean_bu(s.get("buildup") or s.get("bu"))
                self._snap, self._snap_mtime = snap, m
            return self._snap
        except (OSError, ValueError):
            return None

    def orderflow(self) -> tuple[dict, str]:
        """(payload, origin) where origin is ``feed``, ``snapshot`` or ``api``."""
        try:
            if time.time() < self.feed_down_until:
                raise RuntimeError(self.feed_error or "data feed unavailable")
            of = self._data("orderflow.json")
            try:
                flow = self._data("flow.json")
            except Exception:
                flow = None
            if flow and isinstance(flow.get("stocks"), list) and isinstance(of.get("stocks"), list):
                fm = {s.get("s"): s for s in flow["stocks"] if s.get("fo")}
                for s in of["stocks"]:
                    f = fm.get(s["symbol"]) or {}
                    s["sector"] = f.get("g") or s.get("sector") or "Other"
                    s["flowScore"] = nz(f.get("f"), (jnum(s.get("buy_pct")) - 50) * (s.get("tv") or 1))
                    s["buildup"] = _clean_bu(f.get("bu"))
                    s["doi"], s["rv"] = f.get("doi"), f.get("rv")
            self.last_error = None
            return of, "feed"
        except Exception as e:
            feed_err = str(e)
            if time.time() >= self.feed_down_until:
                self.feed_down_until, self.feed_error = time.time() + FEED_RETRY, feed_err
        snap = self.snapshot()
        if snap and (snap.get("orderflow") or {}).get("stocks"):
            self.last_error = f"Tredye data feed unavailable ({feed_err}); using the saved snapshot"
            return snap["orderflow"], "snapshot"
        return self._api("/api/orderflow"), "api"

    def shard(self, sh: Any, origin: str) -> dict | None:
        if sh is None:
            return None
        if origin == "feed":
            try:
                return self._data(f"orderflow_p{sh}.json")
            except Exception:
                pass
        snap = self.snapshot() if origin != "api" else None
        if snap and str(sh) in (snap.get("shards") or {}):
            return snap["shards"][str(sh)]
        if origin == "api":
            return self._api(f"/api/orderflow/p{sh}")
        return None


def demo_dataset() -> dict:
    d = json.loads(FIXTURE.read_text(encoding="utf-8"))
    d["orderflow"]["asof"] = int(time.time())
    return d


# ---------------------------------------------------------------------- broker prices
def _broker():
    """The active provider when it is a live broker feed, else None (tredye merged Upstox only)."""
    from app.market_data.registry import REGISTRY
    try:
        p = REGISTRY.get()
    except Exception:
        return None
    return p if getattr(p, "mode", "") == "live" else None


def quote_tick(q) -> dict:
    """A platform ``Quote`` as the tick tredye's ``mergeUpstoxTicks`` expects."""
    x = q.extra or {}
    prev = q.prev_close or 0
    tick = {"ltp": q.ltp, "prev": prev, "vwap": x.get("vwap") or 0, "book_buy_pct": x.get("book_buy_pct"),
            "imb": x.get("imb"), "oi": x.get("oi") or 0, "depth": x.get("depth"), "tbq": x.get("tbq") or 0,
            "tsq": x.get("tsq") or 0, "volume": q.volume or 0}
    if prev > 0:
        tick["chg_pct"] = jnum(fixed(((q.ltp - prev) / prev) * 100, 2))
    if q.exchange_ts:
        tick["lastTradeDate"] = datetime.fromtimestamp(q.exchange_ts, tz=market_hours.IST).strftime("%Y-%m-%d")
    return tick


# ---------------------------------------------------------------------- store (tredye FlowStore)
class AlertStore:
    def get_last_alert_time(self, symbol: str, type_: str) -> float | None:
        with session_scope() as db:
            v = db.scalar(select(FlowAlert.created_at).where(FlowAlert.symbol == symbol, FlowAlert.type == type_)
                          .order_by(FlowAlert.created_at.desc()).limit(1))
        return float(v) if v is not None else None

    def is_symbol_snoozed(self, symbol: str, now_ms_: float) -> bool:
        return False  # tredye-noti has no route that sets a snooze

    @staticmethod
    def insert_alert(a: dict) -> int:
        def n(v):
            return None if v is None or (isinstance(v, float) and v != v) else v
        with session_scope() as db:
            row = FlowAlert(symbol=a["symbol"], type=a["type"], priority=a["priority"], side=a["side"], action=a.get("action"),
                            title=a["title"], message=a["message"], ltp=n(a.get("ltp")), chg_pct=n(a.get("chgPct")),
                            agree=n(a.get("agree")), total_checks=n(a.get("totalChecks")), strength_score=n(a.get("strengthScore")),
                            ob_bot=n(a.get("obBot")), ob_top=n(a.get("obTop")), ob_dist_pct=n(a.get("obDistPct")),
                            ob_str=n(a.get("obStr")), ob_status=a.get("obStatus"), invalidation=n(a.get("invalidation")),
                            target1=n(a.get("target1")), target2=n(a.get("target2")), sector=a.get("sector"),
                            source_mode=a.get("sourceMode"), created_at=int(a["createdAt"]))
            db.add(row)
            db.flush()
            return row.id

    @staticmethod
    def list_alerts(limit: int = 50) -> list[dict]:
        with session_scope() as db:
            rows = db.scalars(select(FlowAlert).order_by(FlowAlert.created_at.desc()).limit(limit)).all()
            return [alert_json(r) for r in rows]


OUTCOME_COLS = [c.name for c in FlowAlertOutcome.__table__.columns]


def alert_json(r: FlowAlert) -> dict:
    return {"id": r.id, "symbol": r.symbol, "type": r.type, "priority": r.priority, "side": r.side, "action": r.action,
            "title": r.title, "message": r.message, "ltp": r.ltp, "chgPct": r.chg_pct, "agree": r.agree,
            "totalChecks": r.total_checks, "strengthScore": r.strength_score, "obBot": r.ob_bot, "obTop": r.ob_top,
            "obDistPct": r.ob_dist_pct, "obStr": r.ob_str, "obStatus": r.ob_status, "invalidation": r.invalidation,
            "target1": r.target1, "target2": r.target2, "reviewed": bool(r.reviewed), "sector": r.sector,
            "sourceMode": r.source_mode, "createdAt": r.created_at}


def _outcome_row(o: FlowAlertOutcome) -> dict:
    return {c: getattr(o, c) for c in OUTCOME_COLS}


# ---------------------------------------------------------------------- the service
class FlowService:
    def __init__(self) -> None:
        self.feed = TredyeFeed()
        self.store = AlertStore()
        self.signals = SignalEngine(self.store)
        self.live = LivePathTracker(1)
        self.aggressor = AggressorTracker()
        self.lock = threading.RLock()
        self.polling = threading.Lock()
        self.last_used = 0.0
        self.pending_ticks: dict[str, dict] = {}
        self.tape_cache: dict[str, dict] = {}
        self.saved_at = 0.0
        self.loaded_day = ""
        self.seed_retry_at = 0.0
        self.reset_state()

    def reset_state(self) -> None:
        self.state: dict[str, Any] = {
            "sourceMode": "STARTING", "authStatus": "", "lastError": None, "lastPollAt": None, "nextPollAt": None,
            "pollCount": 0, "orderflowMeta": {"open": False, "asof": None, "sources": []}, "stocks": {}, "detail": {},
            "flow": {}, "ob": {}, "topBull": [], "topBear": [], "allRanked": [], "sectors": [], "alertsPaused": None,
            "flowSource": "TREDYE", "feedOrigin": None}

    # ------------------------------------------------------------------ config
    def config(self) -> dict:
        with session_scope() as db:
            saved = settings_store.scope_values(db, SCOPE)
        return {**DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS or k == "pollAlways"}}

    @staticmethod
    def clean_config(partial: dict) -> dict:
        """tredye ``updateConfig``'s ranges."""
        def num(k: str, lo: float, hi: float | None = None):
            v = jnum(partial[k])
            if v != v:
                from app.core.errors import AppError
                raise AppError(f"{k} must be a number", code="invalid_setting")
            return max(lo, min(hi, v)) if hi is not None else max(lo, v)
        c: dict[str, Any] = {}
        for k, lo, hi in (("topN", 1, 15), ("pollIntervalSec", 15, 300), ("minAgree", 1, 5), ("confirmPolls", 1, 5),
                          ("obProximityPct", 0.05, 5), ("cooldownMinutes", 1, 240)):
            if k in partial and partial[k] is not None:
                c[k] = num(k, lo, hi)
        if partial.get("minPrice") is not None:
            c["minPrice"] = num("minPrice", 0)
        for k, up in (("sectors", False), ("watchlist", True), ("ignoreSymbols", True)):
            if isinstance(partial.get(k), list):
                c[k] = [s for s in ((str(x).strip().upper() if up else str(x).strip()) for x in partial[k]) if s]
        for k in ("soundOnInZone", "soundOnApproach", "pollAlways"):
            if k in partial and partial[k] is not None:
                c[k] = bool(partial[k])
        return c

    def update_config(self, partial: dict) -> dict:
        clean = self.clean_config(partial or {})
        with session_scope() as db:
            for k, v in clean.items():
                settings_store.set_value(db, SCOPE, k, v)
        return self.config()

    # ------------------------------------------------------------------ live tape
    def _tape_file(self, day: str) -> Path:
        return get_settings().data_dir / "flow" / "live-candles" / f"{day}.json"

    def load_tape(self) -> None:
        day = session_day()
        if day == self.loaded_day:
            return
        self.loaded_day = day
        try:
            f = self._tape_file(day)
            if f.exists():
                self.live.restore(json.loads(f.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass  # a corrupt file just means a fresh backfill

    def save_tape(self, force: bool = False) -> None:
        if not self.live.dirty or (not force and time.time() - self.saved_at < 60):
            return
        try:
            f = self._tape_file(session_day())
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix(".tmp")
            tmp.write_text(self.live.dumps(), encoding="utf-8")
            tmp.replace(f)
            self.live.dirty = False
            self.saved_at = time.time()
        except OSError:
            pass

    def on_quotes(self, batch: dict) -> None:
        """Quote-hub listener: every live tick feeds the 1-minute tape and the aggressor split."""
        if not self.state["stocks"]:
            return
        now = now_ms()
        with self.lock:
            for sym, q in batch.items():
                if sym not in self.state["stocks"] or q.mode != "live":
                    continue
                self.live.tick(sym, q.ltp, now, q.volume)
                x = q.extra or {}
                self.aggressor.update(sym, {"ltp": q.ltp, "vtt": q.volume, "bid": x.get("bid"), "ask": x.get("ask"), "ts": now})
                self.pending_ticks[sym] = quote_tick(q)

    def seed_tape(self, job=None) -> int:
        """Backfill / refresh today's 1-minute candles from the broker (tredye ``seedLivePaths``)."""
        from app.core import aio
        from app.market_data.bars import get_candles
        prov = _broker()
        if prov is None or time.time() < self.seed_retry_at or not self.state["stocks"]:
            return 0
        self.load_tape()
        now = now_ms()
        todo = [s for s in list(self.state["stocks"]) if self.live.needs_refresh(s, now)]
        done = 0
        for i, sym in enumerate(todo):
            if job is not None:
                job.progress(i, len(todo), sym)
            try:
                c = aio.run(get_candles(sym, "1m", 400), timeout=60)
                rows = [[int(c.t[k]), float(c.o[k]), float(c.h[k]), float(c.l[k]), float(c.c[k]), float(c.v[k])] for k in range(len(c.t))]
                with self.lock:
                    self.live.seed(sym, rows, now_ms())
                done += 1
            except Exception as e:
                if "429" in str(e) or "401" in str(e):
                    self.seed_retry_at = time.time() + 120
                    break
            time.sleep(0.25)
        self.save_tape(force=True)
        return done

    def merge_ticks(self, ticks: dict) -> int:
        """tredye ``mergeUpstoxTicks``."""
        n = 0
        for sym, q in ticks.items():
            s = self.state["stocks"].get(sym)
            if not s or not q or not q.get("ltp"):
                continue
            if q["ltp"] > 0:
                s["ltp"] = q["ltp"]
            if (q.get("prev") or 0) > 0:
                s["prev"] = q["prev"]
            if q.get("chg_pct") is not None:
                s["chg_pct"] = q["chg_pct"]
            elif (s.get("prev") or 0) > 0:
                s["chg_pct"] = jnum(fixed(((s["ltp"] - s["prev"]) / s["prev"]) * 100, 2))
            if (q.get("vwap") or 0) > 0:
                s["vwap"] = q["vwap"]
            ag = self.aggressor.get(sym)
            if ag and ag.get("reliable"):
                s["buy_pct"], s["buy_pct_src"], s["aggr_coverage_pct"] = ag["buyPct"], "UPSTOX_AGGRESSOR", ag["coveragePct"]
            elif s.get("buy_pct") is not None and not s.get("buy_pct_src"):
                s["buy_pct_src"] = "TREDYE"
            if q.get("book_buy_pct") is not None:
                s["book_buy_pct"] = q["book_buy_pct"]
            if q.get("imb") is not None:
                s["imb"] = q["imb"]
            if (q.get("oi") or 0) > 0:
                s["oi"] = q["oi"]
            if q.get("depth"):
                s["depth"] = {**q["depth"], "tbq": q["tbq"], "tsq": q["tsq"]} if q.get("tbq") or q.get("tsq") else q["depth"]
            elif (q.get("tbq") or 0) > 0 or (q.get("tsq") or 0) > 0:
                s["depth"] = {**(s.get("depth") or {}), "tbq": q["tbq"], "tsq": q["tsq"]}
            if (q.get("volume") or 0) > 0:
                s["volume"] = q["volume"]
            if q.get("lastTradeDate"):
                s["quoteDate"] = q["lastTradeDate"]
            n += 1
        return n

    def apply_tape_flow(self, stocks: list[dict]) -> int:
        """tredye ``applyTapeFlow``: POC / CVD / buy % from today's tape when the feed is not today's."""
        asof = (self.state["orderflowMeta"].get("asof") or 0) * 1000
        now = now_ms()
        self.state["flowSource"] = "TREDYE" if asof and ist_date_key(asof) == session_day(now) else "UPSTOX_TAPE"
        if self.state["flowSource"] != "UPSTOX_TAPE":
            return 0
        n = 0
        for s in stocks:
            cs = self.live.candles(s["symbol"], now, 1)
            if len(cs) < 5:
                continue
            last = cs[-1]
            key = f"{len(cs)}:{last[4]}:{last[5]}"
            hit = self.tape_cache.get(s["symbol"])
            if not hit or hit["key"] != key:
                v = tape_flow_stats(cs)
                if not v:
                    continue
                hit = {"key": key, "v": v}
                self.tape_cache[s["symbol"]] = hit
            v = hit["v"]
            s["poc"], s["cvd"] = v["poc"], v["cvd"]
            if not (jnum(s.get("volume")) >= v["volume"]):
                s["volume"] = v["volume"]
            if s.get("buy_pct_src") != "UPSTOX_AGGRESSOR" and v.get("buyPct") is not None:
                s["buy_pct"], s["buy_pct_src"] = v["buyPct"], "UPSTOX_TAPE"
            s["flow_src"] = "UPSTOX_TAPE"
            n += 1
        return n

    def score_options(self, cfg: dict) -> dict:
        vol = {}
        for sym, d in self.state["detail"].items():
            v = trailing_range_pct((d or {}).get("candles"), 14)
            if v:
                vol[sym] = v
        return {**cfg, "volPctBySymbol": vol}

    # ------------------------------------------------------------------ cards
    def enrich(self, stock: dict, flow: dict) -> dict:
        """tredye ``enrichCardItem``."""
        sym = stock["symbol"]
        ob = self.state["ob"].get(sym) or locate_actionable_ob(stock, self.state["detail"].get(sym), flow)
        self.state["ob"][sym] = ob
        detail = self.state["detail"].get(sym)
        chg, cvd = nz(stock.get("chg_pct"), 0), nz(stock.get("cvd"), 0)
        bu = stock.get("buildup") or ("LONG BUILD-UP" if chg >= 0 and cvd >= 0 else "SHORT COVERING" if chg >= 0
                                      else "SHORT BUILD-UP" if cvd < 0 else "LONG UNWINDING")
        src = stock.get("buy_pct_src") or ("TREDYE" if stock.get("buy_pct") is not None else None)
        return {"symbol": sym, "name": stock.get("name"), "sector": stock.get("sector") or "Other", "sh": stock.get("sh"),
                "ltp": stock.get("ltp"), "prev": stock.get("prev"), "chgPct": stock.get("chg_pct"), "vwap": stock.get("vwap"),
                "poc": stock.get("poc"), "val": stock.get("val"), "vah": stock.get("vah"), "buyPct": stock.get("buy_pct"),
                "buyPctSource": src, "bookBuyPct": stock.get("book_buy_pct"), "cvd": stock.get("cvd"), "tv": stock.get("tv"),
                "buildup": str(bu).upper(), "doi": stock.get("doi"), "imb": flow["imb"],
                "rupeeFlowCr": jnum(fixed(flow["rupeeFlowCr"], 2)), "side": flow["side"], "agree": flow["agree"],
                "totalChecks": flow["n"], "score": flow["score"], "strengthScore": flow["strengthScore"], "rank": flow["rank"],
                "chgRank": flow.get("chgRank"), "tag": flow.get("tag"), "checks": flow["checks"], "primaryOB": ob["primaryOB"],
                "bestBullOB": ob.get("bestBullOB"), "bestBearOB": ob.get("bestBearOB"), "keyLevels": ob.get("keyLevels") or {},
                "levels": (detail or {}).get("levels") or stock.get("levels") or [], "profile": (detail or {}).get("profile"),
                "referencePlan": ob.get("referencePlan"), "allOBs": ob.get("allOBs"), "summaryOB": stock.get("ob")}

    def rerank(self, stocks: list[dict], cfg: dict) -> list[dict]:
        self.apply_tape_flow(stocks)
        ranked = score_and_rank_universe(stocks, self.score_options(cfg))
        self.state["flow"], self.state["sectors"] = ranked["bySymbol"], ranked["sectors"]
        self.state["ob"] = {}
        cands = []
        bull = []
        for it in ranked["topBull"]:
            bull.append(self.enrich(it["stock"], it["flow"]))
            cands.append({"stock": it["stock"], "flow": it["flow"], "obInfo": self.state["ob"][it["stock"]["symbol"]]})
        bear = []
        for it in ranked["topBear"]:
            bear.append(self.enrich(it["stock"], it["flow"]))
            cands.append({"stock": it["stock"], "flow": it["flow"], "obInfo": self.state["ob"][it["stock"]["symbol"]]})
        self.state["topBull"], self.state["topBear"] = bull, bear
        self.state["allRanked"] = [self.enrich(it["stock"], it["flow"]) for it in ranked["rankedStocks"]]
        return cands

    # ------------------------------------------------------------------ poll
    def poll(self, force_demo: bool = False) -> dict:
        if not self.polling.acquire(blocking=False):
            return {"skipped": True}
        try:
            return self._poll(force_demo)
        finally:
            self.polling.release()

    def _load_universe(self, force_demo: bool) -> tuple[list[dict], dict[int, dict] | None, Any]:
        if force_demo:
            d = demo_dataset()
            self.state.update(sourceMode="DEMO_REPLAY", authStatus="DEMO_FORCED", feedOrigin="demo")
            return d["orderflow"]["stocks"], d["orderflow"], lambda sh: d["shards"].get(str(sh))
        try:
            of, origin = self.feed.orderflow()
            self.state.update(sourceMode={"feed": "LIVE", "api": "LIVE", "snapshot": "SNAPSHOT"}[origin],
                              authStatus="AUTHENTICATED" if origin == "api" else ("PUBLIC_FEED" if origin == "feed" else "SNAPSHOT"),
                              lastError=self.feed.last_error, feedOrigin=origin)
            return of.get("stocks") or [], of, lambda sh: self.feed.shard(sh, origin)
        except Exception as e:
            self.state["lastError"] = str(e)
            self.state["authStatus"] = "AUTH_ERROR" if getattr(e, "status", None) == 401 else "NETWORK_ERROR"
            if self.state["stocks"]:
                return [], None, None
            d = demo_dataset()
            self.state.update(sourceMode="DEMO_FALLBACK", feedOrigin="demo")
            return d["orderflow"]["stocks"], d["orderflow"], lambda sh: d["shards"].get(str(sh))

    def _poll(self, force_demo: bool) -> dict:
        from app.core import aio
        cfg = self.config()
        stocks, of, shard = self._load_universe(force_demo)
        if of is None:
            return {"ok": False, "error": self.state["lastError"]}
        with self.lock:
            self.load_tape()
            self.state["orderflowMeta"] = {"open": bool(of.get("open")), "asof": of.get("asof") or int(time.time()),
                                           "sources": of.get("sources") or [], "totalStocks": len(stocks)}
            self.state["stocks"] = {s["symbol"]: s for s in stocks}
        prov = _broker() if self.state["sourceMode"] not in ("DEMO_REPLAY", "DEMO_FALLBACK") else None
        if prov is not None and stocks:
            try:
                quotes = aio.run(prov.quotes([s["symbol"] for s in stocks]), timeout=60)
                with self.lock:
                    for sym, q in quotes.items():
                        self.live.tick(sym, q.ltp, now_ms(), q.volume)
                    if self.merge_ticks({k: quote_tick(q) for k, q in quotes.items()}) > 0:
                        self.state["sourceMode"] = "LIVE_QUOTES" if self.state["sourceMode"] == "SNAPSHOT" else self.state["sourceMode"]
                        self.state["quotesFrom"] = prov.name
            except Exception as e:
                self.state["quoteError"] = str(e)
        details: dict[str, dict] = {}
        for sh in sorted({s.get("sh") for s in stocks if s.get("sh") is not None}, key=str):
            try:
                pl = shard(sh)
            except Exception:
                pl = None
            if pl and isinstance(pl.get("stocks"), list):
                for ds in pl["stocks"]:
                    details[ds["symbol"]] = {**ds, "candle_min": pl.get("candle_min") or 3}
        with self.lock:
            self.state["detail"].update(details)
            now = now_ms()
            for s in stocks:
                lv = self.live.candles(s["symbol"], now, 3)
                if len(lv) >= 2:
                    d = self.state["detail"].get(s["symbol"]) or {"symbol": s["symbol"]}
                    self.state["detail"][s["symbol"]] = {**d, "candles": lv, "candle_min": 3, "candleSource": "UPSTOX_LIVE"}
            cands = self.rerank(stocks, cfg)
            iv = max(15, jnum(cfg.get("pollIntervalSec") or 60)) * 1000
            self.state["lastPollAt"], self.state["nextPollAt"] = now_ms(), now_ms() + iv
            self.state["pollCount"] += 1
            mode = self.state["sourceMode"]
            is_live = mode in LIVE_MODES
            market_open = market_hours.is_open()
            allowed = (not is_live or market_open) and mode != "SNAPSHOT"
            self.state["alertsPaused"] = None if allowed else ("STALE_SNAPSHOT" if mode == "SNAPSHOT" else "MARKET_CLOSED")
            if is_live and market_open:
                try:
                    self.record_snapshot(stocks)
                except Exception as e:
                    self.state["lastSnapshotError"] = str(e)
            cycle = {"candidates": cands, "bySymbol": self.state["flow"], "stocksBySymbol": self.state["stocks"]}
            warm = []
            if allowed and mode != "LIVE" and self.state["pollCount"] == 1 and not self.store.list_alerts(5):
                warm = self.signals.evaluate_poll(cycle, cfg, now_ms() - 65000)
            fresh = self.signals.evaluate_poll(cycle, cfg, now_ms()) if allowed else []
        saved = []
        for a in warm + fresh:
            a["sector"] = a.get("sector") or (self.state["stocks"].get(a["symbol"]) or {}).get("sector")
            a["sourceMode"] = mode
            aid = self.store.insert_alert(a)
            saved.append({**a, "id": aid, "reviewed": False})
            if is_live and market_open:
                seed = create_outcome_seed(aid, a, mode)
                if seed:
                    with session_scope() as db:
                        db.merge(FlowAlertOutcome(**{c: seed.get(c) for c in OUTCOME_COLS}))
            _publish("alert", saved[-1])
        try:
            self.update_outcomes(cfg)
        except Exception as e:
            self.state["lastOutcomeError"] = str(e)
        self.save_tape()
        _publish("state", {"pollCount": self.state["pollCount"], "sourceMode": mode, "lastPollAt": self.state["lastPollAt"]})
        return {"ok": True, "sourceMode": mode, "alertsTriggered": len(saved), "alerts": saved}

    def flush_ticks(self) -> int:
        """Merge queued quote-hub ticks and re-rank (tredye's 1.5 s tick batch). Called by the scheduler."""
        with self.lock:
            batch, self.pending_ticks = self.pending_ticks, {}
            if not batch or self.merge_ticks(batch) == 0:
                return 0
            if self.state["sourceMode"] == "SNAPSHOT":
                self.state["sourceMode"] = "LIVE_QUOTES"
            self.rerank(list(self.state["stocks"].values()), self.config())
            self.state["lastPollAt"] = now_ms()
        return len(batch)

    def record_snapshot(self, stocks: list[dict]) -> None:
        def r(v, d=2):
            x = jnum(v) if v is not None else float("nan")
            return jnum(fixed(x, d)) if x == x and abs(x) != float("inf") else None
        rows = []
        for s in stocks:
            f = self.state["flow"].get(s["symbol"])
            if f:
                rows.append([s["symbol"], r(s.get("ltp")), r(s.get("chg_pct")), r(s.get("vwap")), r(s.get("buy_pct"), 1),
                             f.get("side"), f.get("agree"), f.get("n"), f.get("strengthScore"), r(f.get("rupeeFlowCr")), r(f.get("imb"), 1)])
        if not rows:
            return
        ts = now_ms()
        with session_scope() as db:
            db.merge(FlowSnapshot(ts=ts, session_date=ist_date_key(ts), data=rows))
            db.query(FlowSnapshot).filter(FlowSnapshot.ts < ts - 60 * 86400000).delete()

    def update_outcomes(self, cfg: dict) -> int:
        with session_scope() as db:
            rows = db.scalars(select(FlowAlertOutcome).where(FlowAlertOutcome.status == "TRACKING")).all()
            if not rows:
                return 0
            is_live = self.state["sourceMode"] in LIVE_MODES
            poll_ms = max(15, jnum(cfg.get("pollIntervalSec") or 60)) * 1000
            changed = 0
            for o in rows:
                row = _outcome_row(o)
                d = self.state["detail"].get(o.symbol) or {}
                s = self.state["stocks"].get(o.symbol) or {}
                nxt = advance_outcome(row, {"candles": d.get("candles") if is_live else [], "candleMin": d.get("candle_min") or 3,
                                            "ltp": s.get("ltp") if is_live else None, "nowMs": now_ms(),
                                            "lateToleranceMs": max(150000, poll_ms * 2.5)})
                if nxt != row:
                    for c in OUTCOME_COLS:
                        v = nxt.get(c)
                        setattr(o, c, int(v) if c.endswith("_at") and v is not None else v)
                    changed += 1
            return changed

    # ------------------------------------------------------------------ reads
    def public_state(self) -> dict:
        self.touch()
        with self.lock:
            st = self.state
            out = {k: st[k] for k in ("sourceMode", "authStatus", "lastError", "lastPollAt", "nextPollAt", "pollCount",
                                      "alertsPaused", "orderflowMeta", "topBull", "topBear", "sectors", "flowSource", "feedOrigin")}
            out["universe"] = st["allRanked"]
        prov = _broker()
        out.update(market=market_hours.clock(), hasLogin=self.feed.has_login(), quotes=prov.name if prov else None,
                   alerts=self.store.list_alerts(50), config=self.config(), noOrders=True)
        return out

    def funnel(self, sector: str = "ALL", side: str = "ALL", sort: str = "MAX_GAINS", blocks: str = "tredye",
               agree_only: bool = False) -> dict:
        """tredye ``getOrderBlockFunnelSnapshot``. Phase 10: each real chart also carries market-lab's block and
        whether the two agree (``lab_blocks``); ``blocks`` picks which one the view draws, ``agree_only`` keeps
        the stocks where both found an overlapping block."""
        from .lab_blocks import attach
        from app.core import aio
        from app.market_data.bars import get_candles
        self.touch()
        with self.lock:
            al = list(self.state["allRanked"])
            stocks = dict(self.state["stocks"])
        secs: dict[str, dict] = {}
        for c in al:
            sec = str(c.get("sector") or "OTHER").upper()
            st = secs.setdefault(sec, {"sec": sec, "sumChg": 0.0, "adv": 0, "n": 0})
            chg = jnum(c.get("chgPct") or 0)
            st["sumChg"] += chg
            if chg > 0 or (chg == 0 and c.get("side") != "BEAR"):
                st["adv"] += 1
            st["n"] += 1
        all_secs = sorted(({"sec": s["sec"], "chg": jnum(fixed(s["sumChg"] / max(1, s["n"]), 2)), "adv": s["adv"], "n": s["n"]}
                           for s in secs.values()), key=lambda s: -s["chg"])
        norm = str(sector or "ALL").strip().upper()
        filt = [c for c in al if str(c.get("sector") or "OTHER").upper() == norm] if norm and norm != "ALL" else al
        bulls, bears = [], []
        for c in filt:
            chg = jnum(c.get("chgPct") or 0)
            (bulls if chg > 0 or (chg == 0 and c.get("side") != "BEAR") else bears).append(c)
        counts = {"all": len(filt), "bull": len(bulls), "bear": len(bears), "universeTotal": len(al)}
        from functools import cmp_to_key
        bulls.sort(key=cmp_to_key(lambda a, b: compare_order_block_candidates(a, b, True, sort)))
        bears.sort(key=cmp_to_key(lambda a, b: compare_order_block_candidates(a, b, False, sort)))
        max_bull = min(20, max(3, len(bulls))) if norm != "ALL" else 20
        max_bear = min(20, max(3, len(bears))) if norm != "ALL" else 20
        chart_syms = [c["symbol"] for c in bulls[:max_bull]] + [c["symbol"] for c in bears[:max_bear]]
        now = now_ms()
        cmap: dict[str, list] = {}
        need = []
        with self.lock:
            for sym in chart_syms:
                bars = self.live.candles(sym, now, 5) if self.live.is_seeded(sym, now) else []
                if len(bars) >= 2:
                    cmap[sym] = [{"ts": t[0] * 1000, "o": t[1], "h": t[2], "l": t[3], "c": t[4], "v": t[5]} for t in bars]
                else:
                    need.append(sym)
        if _broker() is not None and need:
            for sym in need:
                try:
                    c = aio.run(get_candles(sym, "5m", 100), timeout=30)
                    day = session_day(now)
                    cmap[sym] = [{"ts": int(c.t[k]) * 1000, "o": float(c.o[k]), "h": float(c.h[k]), "l": float(c.l[k]),
                                  "c": float(c.c[k]), "v": float(c.v[k])} for k in range(len(c.t)) if ist_date_key(int(c.t[k]) * 1000) == day]
                except Exception:
                    pass

        def num(v):
            x = jnum(v) if v is not None else float("nan")
            return x if x == x and abs(x) != float("inf") else None

        def fmt(c: dict, idx: int, total: int, is_bull: bool) -> dict:
            ltp = jnum(c.get("ltp") or 100)
            chg = jnum(c.get("chgPct") or 0)
            if is_bull and chg <= 0:
                chg = 0.08
            if not is_bull and chg >= 0:
                chg = -0.08
            prev = jnum(c.get("prev") or ltp / (1 + chg / 100))
            frac = idx / (total - 1) if total > 1 else 0
            p = jnum(fixed(0.999 - frac * 0.495, 4)) if is_bull else jnum(fixed(0.001 + frac * 0.495, 4))
            w = jnum(fixed(max(0.55, min(4.2, 0.7 + abs(jnum(c.get("rupeeFlowCr") or 1)) / 22)), 3))
            is_top = idx < (min(20, max_bull) if is_bull else min(20, max_bear))
            dm = directional_flow_metrics(c, is_bull)
            best = c.get("bestBullOB") if is_bull else c.get("bestBearOB")
            ob_str = ((best or {}).get("str") or (c.get("primaryOB") or {}).get("str")) or 1.5
            item = {"s": c["symbol"], "n": c.get("name") or c["symbol"], "et": None, "isin": None,
                    "sec": str(c.get("sector") or "OTHER").upper(), "g": "bull" if is_bull else "bear", "c": jnum(fixed(chg, 2)),
                    "cp": jnum(fixed(ltp - prev, 2)), "p": p, "o": jnum(fixed(prev, 2)), "l": jnum(fixed(ltp, 2)), "top": is_top,
                    "fo": True, "w": w, "bu": c.get("buildup") or ("LONG BUILD-UP" if is_bull else "SHORT BUILD-UP"),
                    "flowSide": c.get("side") or ("BULL" if is_bull else "BEAR"), "flowAgree": dm["agreeInDir"],
                    "flowTotal": dm["total"], "flowCr": jnum(c.get("rupeeFlowCr") or 0), "strengthScore": dm["strengthInDir"],
                    "setupScore": compute_setup_score(c, is_bull), "obStr": jnum(ob_str)}
            with self.lock:
                lane = compact_intraday_path(self.live.candles(c["symbol"], now_ms(), 3), c.get("prev") or prev, 3, day=session_day(now_ms()))
            if lane:
                item["q"] = lane
            item["f"] = {"vw": num(c.get("vwap")), "poc": num(c.get("poc")), "bp": num(c.get("buyPct")), "oi": num(c.get("doi")),
                         "imb": num(c.get("imb")), "cvd": num(c.get("cvd"))}
            if is_top and c["symbol"] in cmap:
                qd = (stocks.get(c["symbol"]) or {}).get("quoteDate") or ""
                real = build_order_block_real_data(cmap[c["symbol"]], is_bull, ltp, prev, qd)
                if real:
                    item["x"] = real
                    with self.lock:
                        ag = self.aggressor.profile(c["symbol"], 48)
                    if ag:
                        item["x"]["a"] = ag
                    attach(item, cmap[c["symbol"]], is_bull, ltp, blocks)
            return item

        bull_items = [fmt(c, i, len(bulls), True) for i, c in enumerate(bulls)]
        bear_items = [fmt(c, i, len(bears), False) for i, c in enumerate(bears)]
        agree_n = sum(1 for s in bull_items + bear_items if s.get("agree"))
        if agree_only:
            keep = {s["s"] for s in bull_items + bear_items if s.get("agree")}
            bulls = [c for c in bulls if c["symbol"] in keep]
            bears = [c for c in bears if c["symbol"] in keep]
            max_bull, max_bear = len(bulls), len(bears)
            counts = {"all": len(bulls) + len(bears), "bull": len(bulls), "bear": len(bears), "universeTotal": len(al)}
            bull_items = [fmt(c, i, len(bulls), True) for i, c in enumerate(bulls)]
            bear_items = [fmt(c, i, len(bears), False) for i, c in enumerate(bears)]
        out = bull_items + bear_items
        active = {s["sec"] for s in out}
        act_secs = [s for s in all_secs if s["sec"] in active]
        ist = market_hours.now_ist()
        now_min = ist.hour * 60 + ist.minute + ist.second / 60
        el = min(375, max(3, jround(now_min - (9 * 60 + 15)))) if market_hours.is_open() else 375
        asof = self.state["orderflowMeta"].get("asof")
        return {"meta": {"generated_at_ist": datetime.now(timezone.utc).isoformat(),
                         "universe": {"total_stocks": len(out), "priced": len(out), "bullish": len(bull_items),
                                      "bearish": len(bear_items), "mosaic_cells": sum(1 for s in out if s["top"]),
                                      "real_charts": len(cmap)},
                         "status": "live", "clock": ist.strftime("%H:%M:%S"), "el": el, "open": "09:15", "close": "15:30",
                         "filter": {"sector": norm, "side": str(side or "ALL").upper(), "sort": sort}, "counts": counts,
                         "allSectors": all_secs, "flowAsof": asof * 1000 if asof else None,
                         "flowSource": self.state.get("flowSource") or "TREDYE", "realLanes": sum(1 for s in out if "q" in s),
                         "session": session_day(now_ms()), "sessionLive": session_live(now_ms()),
                         "sourceMode": self.state["sourceMode"],
                         "blocks": {"mode": blocks, "agreeOnly": agree_only, "agree": agree_n,
                                    "compared": sum(1 for s in out if "lab" in s),
                                    "labFound": sum(1 for s in out if s.get("lab"))}},
                "sectors": act_secs or all_secs, "stocks": out}

    def stock_detail(self, symbol: str) -> dict | None:
        """tredye ``getStockDetail``: shard candles, replaced by today's tape when there is one."""
        sym = symbol.upper()
        self.touch()
        with self.lock:
            stock = self.state["stocks"].get(sym)
            if not stock:
                return None
            detail = self.state["detail"].get(sym)
            lv = self.live.candles(sym, now_ms(), 3)
            if len(lv) >= 2:
                detail = {**(detail or {"symbol": sym}), "candles": lv, "candle_min": 3, "candleSource": "UPSTOX_LIVE"}
                self.state["detail"][sym] = detail
            flow = self.state["flow"].get(sym)
            ob = locate_actionable_ob(stock, detail, flow)
            self.state["ob"][sym] = ob
            return {"symbol": sym, "stock": stock, "detail": detail, "candleMin": (detail or {}).get("candle_min") or 3,
                    "candles": (detail or {}).get("candles") or [], "profile": (detail or {}).get("profile"),
                    "levels": (detail or {}).get("levels") or stock.get("levels") or [],
                    "depth": (detail or {}).get("depth") or stock.get("depth"), "flow": flow, "obInfo": ob}

    def edge_report(self, days: Any = 30, include_demo: bool = False) -> dict:
        d = max(1, min(365, int(jnum(days)) if jnum(days) == jnum(days) and jnum(days) else 30))
        since = now_ms() - d * 86400000
        with session_scope() as db:
            q = (select(FlowAlertOutcome, FlowAlert).join(FlowAlert, FlowAlert.id == FlowAlertOutcome.alert_id)
                 .where(FlowAlertOutcome.created_at >= since).order_by(FlowAlertOutcome.created_at.desc()))
            rows = []
            for o, a in db.execute(q).all():
                if not include_demo and o.source_mode and o.source_mode.startswith("DEMO"):
                    continue
                rows.append({**_outcome_row(o), "agree": a.agree, "total_checks": a.total_checks, "strength_score": a.strength_score,
                             "ob_status": a.ob_status, "ob_dist_pct": a.ob_dist_pct, "ob_str": a.ob_str, "chg_pct": a.chg_pct,
                             "sector": a.sector, "title": a.title})
        rep = build_edge_report(rows, in_session=lambda ms: market_hours.is_open(
            datetime.fromtimestamp(ms / 1000, tz=market_hours.IST)))
        return {"days": d, "generatedAt": now_ms(), **rep, "recent": rows[:60]}

    # ------------------------------------------------------------------ scheduling
    def touch(self) -> None:
        self.last_used = time.time()

    def due(self) -> bool:
        cfg = self.config()
        if self.state["pollCount"] and now_ms() < (self.state["nextPollAt"] or 0):
            return False
        if market_hours.is_open():
            return True
        return time.time() - self.last_used < IDLE_AFTER or (cfg.get("pollAlways") is True)

    def tick(self) -> str:
        """Scheduler step (every 15 s): flush quote-hub ticks; poll when due."""
        n = self.flush_ticks()
        if not self.due():
            return f"merged {n} ticks" if n else "idle"
        r = self.poll()
        return f"{r.get('sourceMode')} · {r.get('alertsTriggered', 0)} alerts" if r.get("ok") else str(r.get("error") or "skipped")

    def tape_task(self) -> str:
        """Scheduler step (every 60 s): keep today's 1-minute tape seeded while the desk is in use or NSE trades."""
        if not (market_hours.is_open() or time.time() - self.last_used < IDLE_AFTER):
            return "idle"
        return f"seeded {self.seed_tape()}"


def _publish(kind: str, data: dict) -> None:
    try:
        from app.realtime.hub import HUB
        HUB.publish(f"orderflow:{kind}", data)
    except Exception:
        pass


SERVICE = FlowService()


def reset() -> None:
    """App start: fresh in-memory state and the quote-hub listener."""
    from app.market_data.quote_hub import QUOTES
    SERVICE.reset_state()
    if SERVICE.on_quotes not in QUOTES.listeners:
        QUOTES.listeners.append(SERVICE.on_quotes)
