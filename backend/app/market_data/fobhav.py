"""NSE F&O bhavcopy (UDiFF), shared (Phase 13): the official end-of-day file for every future and option contract.

One zip per trading day (about 1.3 MB) is downloaded once and kept in ``data_dir/fobhav``. Option rows carry close,
settlement price, open interest and its change, volume, the underlying's close and the exchange lot size
(``NewBrdLotQty``), so daily straddle, IV and per-strike OI history need no recording of our own. The futures-basis
screener (Phase 12) reads its file through here too.
"""
from __future__ import annotations

import csv
import io
import threading
import time
import zipfile
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from typing import Any

from app.core import market_hours as mh
from app.core.config import get_settings
from app.core.http import FetchError, http
from app.core.logging import get_logger
from app.market_data.nse import BASE, nse

log = get_logger("app.market_data.fobhav")

URL = "https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_%s_F_0000.csv.zip"
PAGE = BASE + "/all-reports-derivatives"
KEEP_DAYS = 45                       # zips older than this are deleted
MISS_TTL = 1800                      # a day NSE has not published is asked again after 30 minutes
_lock = threading.Lock()
_MISS: dict[str, float] = {}
_INDEX: "OrderedDict[str, dict]" = OrderedDict()   # day -> {sym: [rows]}, the last few days parsed
_INDEX_MAX = 14


def _dir():
    d = get_settings().data_dir / "fobhav"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _num(v: Any) -> float | None:
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def zip_for(d: date) -> bytes | None:
    """The day's zip from disk, else from NSE; None when NSE has no file for that day (holiday, not yet published)."""
    key = d.strftime("%Y%m%d")
    path = _dir() / f"BhavCopy_FO_{key}.csv.zip"
    if path.exists():
        return path.read_bytes()
    if d.weekday() >= 5 or d > mh.now_ist().date():
        return None
    with _lock:
        if time.time() - _MISS.get(key, 0) < MISS_TTL:
            return None
    c = nse()
    c.warm()
    try:
        r = http().request("GET", URL % key, headers={"User-Agent": "Mozilla/5.0", "Referer": BASE + "/"}, client=c._client)
    except FetchError as e:
        if "404" in str(e):
            with _lock:
                _MISS[key] = time.time()
            return None
        raise
    path.write_bytes(r.content)
    _prune()
    return r.content


def _prune() -> None:
    cut = (mh.now_ist().date() - timedelta(days=KEEP_DAYS)).strftime("%Y%m%d")
    for p in _dir().glob("BhavCopy_FO_*.csv.zip"):
        if p.name[12:20] < cut:
            try:
                p.unlink()
            except OSError:
                pass


def csv_text(d: date) -> str | None:
    raw = zip_for(d)
    if raw is None:
        return None
    z = zipfile.ZipFile(io.BytesIO(raw))
    return z.read(z.namelist()[0]).decode("utf-8")


def parse_rows(text: str) -> dict[str, list[dict]]:
    """CSV → rows by underlying, each row reduced to what the tools use. Pure: tested."""
    out: dict[str, list[dict]] = {}
    for r in csv.DictReader(io.StringIO(text)):
        tp = r.get("FinInstrmTp")
        if tp not in ("IDO", "STO", "IDF", "STF"):
            continue
        out.setdefault(r["TckrSymb"], []).append({
            "tp": tp, "date": r.get("TradDt"), "expiry": r.get("XpryDt"), "strike": _num(r.get("StrkPric")),
            "opt": r.get("OptnTp") or None, "close": _num(r.get("ClsPric")), "settle": _num(r.get("SttlmPric")),
            "oi": _num(r.get("OpnIntrst")), "oi_chg": _num(r.get("ChngInOpnIntrst")), "volume": _num(r.get("TtlTradgVol")),
            "und": _num(r.get("UndrlygPric")), "lot": _num(r.get("NewBrdLotQty"))})
    return out


def index_for(d: date) -> dict[str, list[dict]] | None:
    key = d.isoformat()
    with _lock:
        if key in _INDEX:
            _INDEX.move_to_end(key)
            return _INDEX[key]
    text = csv_text(d)
    if text is None:
        return None
    idx = parse_rows(text)
    with _lock:
        _INDEX[key] = idx
        while len(_INDEX) > _INDEX_MAX:
            _INDEX.popitem(last=False)
    return idx


def sessions(n: int, upto: date | None = None) -> list[date]:
    """The last ``n`` trading days NSE has published a file for, oldest first, up to the current session. Weekdays
    are fetched in batches of what is still missing, so holidays cost one extra request each."""
    end = upto or mh.session_day()
    found: list[date] = []
    d = end
    with ThreadPoolExecutor(4) as pool:
        while len(found) < n and (end - d).days < n * 3 + 14:
            batch = []
            while len(batch) < n - len(found):
                if d.weekday() < 5:
                    batch.append(d)
                d -= timedelta(days=1)
            found += [x for x, ok in zip(batch, pool.map(lambda x: zip_for(x) is not None, batch)) if ok]
    return sorted(found)[-n:]


def latest(fetch: bool = True) -> tuple[date, dict[str, list[dict]]] | None:
    """The newest published day and its index. ``fetch=False`` only looks at days already on disk."""
    d = mh.now_ist().date()
    for _ in range(10):
        if d.weekday() < 5:
            on_disk = (_dir() / f"BhavCopy_FO_{d.strftime('%Y%m%d')}.csv.zip").exists()
            if on_disk or fetch:
                idx = index_for(d)
                if idx is not None:
                    return d, idx
        d -= timedelta(days=1)
    return None


def lot_size(sym: str, fetch: bool = True) -> int | None:
    """Exchange lot size from the newest file (the nearest expiry's ``NewBrdLotQty``)."""
    try:
        got = latest(fetch)
    except FetchError as e:
        log.info("lot size for %s: %s", sym, e)
        return None
    if not got:
        return None
    rows = sorted((r for r in got[1].get(sym, []) if r["lot"]), key=lambda r: r["expiry"] or "")
    return int(rows[0]["lot"]) if rows else None


def options_of(idx: dict[str, list[dict]], sym: str, expiry_iso: str) -> dict[float, dict]:
    """strike → {"ce": row, "pe": row} for one underlying and expiry."""
    out: dict[float, dict] = {}
    for r in idx.get(sym, []):
        if r["opt"] in ("CE", "PE") and r["expiry"] == expiry_iso and r["strike"] is not None:
            out.setdefault(r["strike"], {})[r["opt"].lower()] = r
    return out


def futures_of(idx: dict[str, list[dict]], sym: str) -> list[dict]:
    return sorted((r for r in idx.get(sym, []) if r["tp"] in ("IDF", "STF")), key=lambda r: r["expiry"] or "")
