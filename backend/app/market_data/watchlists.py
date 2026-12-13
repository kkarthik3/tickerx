"""Per-user watchlists, with read-only importers for the original projects' lists.

Sources (opened read-only, never modified):
  - dalal-street-dashboard  ``trader/watchlist.txt`` (or ``$TRADER_DATA_DIR``), max 150 symbols
  - market-intelligence-terminal  ``~/.market-terminal/cache.sqlite3`` (or ``$MIT_DB_PATH``),
    tables ``watchlists`` / ``watchlist_items``
  - tredye-noti  ``config.json`` → ``watchlist``
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import SOURCE_PROJECTS_DIR
from app.core.errors import AppError, Conflict, NotFound
from app.db.domain_models import Watchlist, WatchlistItem

from .universe import INDEX_SYMBOLS

MAX_ITEMS = 300
MAX_LISTS = 50
SYMBOL_RX = re.compile(r"^(?:(NSE|BSE):)?([A-Z0-9][A-Z0-9&\-]{0,19})$")


def normalize_symbol(raw: str) -> str | None:
    """A stock as typed: RELIANCE, NSE:RELIANCE, BSE:AMBALALSA, RELIANCE.NS, RELIANCE.BO, an index
    name, or a 6-digit BSE code (resolved through the universe when it is loaded)."""
    s = str(raw or "").strip().upper()
    if not s:
        return None
    if s in INDEX_SYMBOLS:
        return s
    if s.endswith(".NS"):
        s = s[:-3]
    elif s.endswith(".BO"):
        s = "BSE:" + s[:-3]
    if re.fullmatch(r"\d{6}", s):
        from . import universe
        if universe.loaded():
            r = universe.lookup(s)
            return r["key"] if r else None
        return None
    m = SYMBOL_RX.match(s)
    if not m:
        return None
    return s[4:] if m.group(1) == "NSE" else s


def clean_symbols(raw: list[str]) -> tuple[list[str], list[str]]:
    ok, bad = [], []
    for r in raw:
        n = normalize_symbol(r)
        (ok if n else bad).append(n or str(r))
    return list(dict.fromkeys(ok)), bad


def view(w: Watchlist) -> dict:
    return {"id": w.id, "name": w.name, "kind": w.kind, "position": w.position,
            "symbols": [i.symbol for i in w.items],
            "items": [{"symbol": i.symbol, "note": i.note} for i in w.items],
            "updated_at": w.updated_at}


def list_for(db: Session, user_id: int) -> list[dict]:
    rows = db.scalars(select(Watchlist).where(Watchlist.user_id == user_id)
                      .order_by(Watchlist.position, Watchlist.id))
    return [view(w) for w in rows]


def get_owned(db: Session, user_id: int, wid: int) -> Watchlist:
    w = db.get(Watchlist, wid)
    if w is None or w.user_id != user_id:
        raise NotFound("Watchlist not found")
    return w


def _set_items(w: Watchlist, symbols: list[str], notes: dict[str, str] | None = None) -> None:
    if len(symbols) > MAX_ITEMS:
        raise AppError(f"A watchlist holds at most {MAX_ITEMS} symbols", code="too_many_symbols")
    notes = notes or {}
    existing = {i.symbol: i for i in w.items}
    w.items.clear()
    for pos, s in enumerate(symbols):
        item = existing.get(s) or WatchlistItem(symbol=s)
        item.position = pos
        if s in notes:
            item.note = notes[s][:255]
        w.items.append(item)


def create(db: Session, user_id: int, name: str, symbols: list[str], kind: str = "custom") -> Watchlist:
    name = name.strip()[:64]
    if not name:
        raise AppError("Name is required", code="validation_error")
    if db.scalar(select(func.count()).select_from(Watchlist).where(Watchlist.user_id == user_id)) >= MAX_LISTS:
        raise AppError(f"At most {MAX_LISTS} watchlists per user", code="too_many_watchlists")
    if db.scalar(select(Watchlist).where(Watchlist.user_id == user_id, Watchlist.name == name)):
        raise Conflict(f"You already have a watchlist named '{name}'")
    pos = db.scalar(select(func.coalesce(func.max(Watchlist.position), -1)).where(Watchlist.user_id == user_id)) + 1
    w = Watchlist(user_id=user_id, name=name, kind=kind, position=pos)
    db.add(w)
    _set_items(w, symbols)
    db.flush()
    return w


def update(db: Session, w: Watchlist, name: str | None, symbols: list[str] | None,
           notes: dict[str, str] | None = None) -> Watchlist:
    if name is not None and name.strip() and name.strip() != w.name:
        clash = db.scalar(select(Watchlist).where(Watchlist.user_id == w.user_id, Watchlist.name == name.strip()))
        if clash:
            raise Conflict(f"You already have a watchlist named '{name.strip()}'")
        w.name = name.strip()[:64]
    if symbols is not None:
        _set_items(w, symbols, notes)
    elif notes:
        for i in w.items:
            if i.symbol in notes:
                i.note = notes[i.symbol][:255]
    db.flush()
    return w


# ---------------------------------------------------------------------- importers (read-only)

def dalal_path() -> Path:
    env = os.environ.get("TRADER_DATA_DIR")
    base = Path(env) if env else SOURCE_PROJECTS_DIR / "dalal-street-dashboard" / "trader"
    return base / "watchlist.txt"


def mit_path() -> Path:
    return Path(os.environ.get("MIT_DB_PATH") or (Path.home() / ".market-terminal" / "cache.sqlite3"))


def tredye_path() -> Path:
    return SOURCE_PROJECTS_DIR / "tredye-noti" / "config.json"


def read_dalal(path: Path | None = None) -> list[dict]:
    p = path or dalal_path()
    if not p.exists():
        return []
    raw = p.read_text(encoding="utf-8").replace(",", " ").split()
    return [{"name": "Dalal watchlist", "symbols": raw[:150]}]


def read_mit(path: Path | None = None) -> list[dict]:
    p = path or mit_path()
    if not p.exists():
        return []
    conn = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True)
    try:
        out = []
        for wid, name in conn.execute("SELECT id, name FROM watchlists ORDER BY id"):
            syms = [r[0] for r in conn.execute(
                "SELECT symbol FROM watchlist_items WHERE watchlist_id=? ORDER BY position", (wid,))]
            out.append({"name": f"MIT: {name}", "symbols": syms})
        return out
    except sqlite3.Error:
        return []
    finally:
        conn.close()


def read_tredye(path: Path | None = None) -> list[dict]:
    p = path or tredye_path()
    if not p.exists():
        return []
    try:
        cfg = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    syms = cfg.get("watchlist") or []
    return [{"name": "Tredye watchlist", "symbols": syms}] if syms else []


READERS = {"dalal": read_dalal, "mit": read_mit, "tredye": read_tredye}


def preview_sources() -> list[dict]:
    out = []
    for key, fn in READERS.items():
        try:
            lists = fn()
        except OSError as e:
            out.append({"source": key, "error": str(e), "lists": []})
            continue
        out.append({"source": key, "lists": [{"name": x["name"], "count": len(x["symbols"])} for x in lists]})
    return out


def import_lists(db: Session, user_id: int, source: str, text: str | None = None, name: str | None = None) -> dict:
    """Import from an original project (``dalal``/``mit``/``tredye``) or pasted ``text``.
    Existing lists with the same name are updated in place, so re-importing is idempotent."""
    if source == "text":
        lists = [{"name": name or "Imported", "symbols": re.split(r"[\s,;]+", text or "")}]
    elif source in READERS:
        lists = READERS[source]()
    else:
        raise AppError(f"Unknown import source {source}", code="validation_error")
    done, skipped = [], []
    for lst in lists:
        ok, bad = clean_symbols([s for s in lst["symbols"] if s])
        skipped += bad
        ok = ok[:MAX_ITEMS]
        existing = db.scalar(select(Watchlist).where(Watchlist.user_id == user_id, Watchlist.name == lst["name"][:64]))
        if existing:
            update(db, existing, None, ok)
            w = existing
        else:
            w = create(db, user_id, lst["name"], ok, kind="imported")
        done.append({"id": w.id, "name": w.name, "count": len(ok)})
    return {"imported": done, "skipped": skipped}
