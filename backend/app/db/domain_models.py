"""Domain tables, added phase by phase (see docs/DATABASE.md).

Phase 2: watchlists (consolidates dalal-street-dashboard ``watchlist.txt``, the
market-intelligence-terminal ``watchlists``/``watchlist_items`` tables and tredye-noti's
``config.json`` watchlist). Watchlists are per user.

Phase 3: news_items (market-intelligence-terminal ``news`` table): NSE official announcements saved
by the background poller so a stock's news page has the exchange's own filings.

Phase 4: fundamentals (MIT ``fundamentals`` table: one payload per stock, imported or auto-fetched),
official_filings (MIT ``official:{symbol}`` settings: XBRL filings imported by hand or by the NSE feed
watcher), score_history (MIT ``score_history``) and mf_holdings (dalal ``mutual_funds.json``, per user).

Phase 5: day_trades (dalal ``state/day_trades.json``, per user) and the order-flow desk's flow_alerts,
flow_alert_outcomes and flow_snapshots (tredye-noti ``alerts``, ``alert_outcomes``, ``flow_snapshots``).

Phase 6: strategy_catalog (the PyneCore corpus's 449 strategies and 471 indicators, read in place: title,
inputs, licence, author, TradingView id) and backtest_runs (every PyneCore run, order-block backtest and
strategy-lab research run with its statistics; market-lab's trade logs stay files in the lab folder).

Phase 7: portfolios and holdings (dalal ``portfolio.json`` with its edit lock, now per user),
paper_positions (options-strategy-radar's browser ``radar_pos`` list, now per user and kept on the server),
alert_rules and alert_events (market-intelligence-terminal's ``alerts`` / ``alert_events`` settings, now per
user, plus the radar's view-change alert as a rule kind).
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, BigInteger, Boolean, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, UTCDateTime, utcnow


class Watchlist(Base):
    __tablename__ = "watchlists"
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_watchlist_user_name"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(16), default="custom")  # custom | imported
    position: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
    items: Mapped[list["WatchlistItem"]] = relationship(
        back_populates="watchlist", cascade="all, delete-orphan", order_by="WatchlistItem.position")


class WatchlistItem(Base):
    __tablename__ = "watchlist_items"
    __table_args__ = (UniqueConstraint("watchlist_id", "symbol", name="uq_watchlist_item_symbol"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    watchlist_id: Mapped[int] = mapped_column(ForeignKey("watchlists.id", ondelete="CASCADE"), index=True)
    symbol: Mapped[str] = mapped_column(String(32))
    position: Mapped[int] = mapped_column(Integer, default=0)
    note: Mapped[str] = mapped_column(String(255), default="")
    added_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    watchlist: Mapped[Watchlist] = relationship(back_populates="items")


class NewsItem(Base):
    __tablename__ = "news_items"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # sha1(url)[:16], as in MIT
    url: Mapped[str] = mapped_column(String(1024))
    title: Mapped[str] = mapped_column(String(512))
    description: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(128), default="")
    source_kind: Mapped[str] = mapped_column(String(32), default="news")  # news | exchange_filing
    company: Mapped[str] = mapped_column(String(255), default="")
    symbols: Mapped[list] = mapped_column(JSON, default=list)
    symbol: Mapped[str] = mapped_column(String(32), default="", index=True)  # first matched symbol (lookup key)
    published_ts: Mapped[float | None] = mapped_column(Float, nullable=True, index=True)
    first_seen: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class FundamentalsRecord(Base):
    __tablename__ = "fundamentals"
    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    payload: Mapped[dict] = mapped_column(JSON)
    imported_at: Mapped[str] = mapped_column(String(40))  # ISO time, UTC (MIT format)
    note: Mapped[str] = mapped_column(String(255), default="")


class OfficialFilings(Base):
    __tablename__ = "official_filings"
    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    store: Mapped[dict] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class ScoreHistory(Base):
    __tablename__ = "score_history"
    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    as_of: Mapped[str] = mapped_column(String(10), primary_key=True)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence: Mapped[float] = mapped_column(Float, default=0)
    breakdown: Mapped[dict] = mapped_column(JSON, default=dict)


class MfHolding(Base):
    __tablename__ = "mf_holdings"
    __table_args__ = (UniqueConstraint("user_id", "code", name="uq_mf_holding_user_code"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    code: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(150), default="")
    units: Mapped[float] = mapped_column(Float, default=0)
    invested: Mapped[float] = mapped_column(Float, default=0)
    position: Mapped[int] = mapped_column(Integer, default=0)


class DayTrade(Base):
    """Phase 5: a trade the user placed in their broker and logged here (dalal ``state/day_trades.json``,
    now per user), so the daily-loss and trades-per-day limits of the day-trade desk work."""
    __tablename__ = "day_trades"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    date: Mapped[str] = mapped_column(String(10), index=True)  # IST trading date
    time: Mapped[str] = mapped_column(String(5))  # IST HH:MM
    symbol: Mapped[str] = mapped_column(String(32))
    qty: Mapped[float] = mapped_column(Float)
    entry: Mapped[float] = mapped_column(Float)
    max_loss: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class FlowAlert(Base):
    """Phase 5: an order-flow alert (tredye-noti ``alerts`` table). Times are epoch milliseconds, as in tredye."""
    __tablename__ = "flow_alerts"
    __table_args__ = (Index("ix_flow_alerts_symbol_type", "symbol", "type", "created_at"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32))
    type: Mapped[str] = mapped_column(String(32))
    priority: Mapped[str] = mapped_column(String(12))
    side: Mapped[str] = mapped_column(String(8))
    action: Mapped[str | None] = mapped_column(String(40), nullable=True)
    title: Mapped[str] = mapped_column(String(300))
    message: Mapped[str] = mapped_column(Text)
    ltp: Mapped[float | None] = mapped_column(Float, nullable=True)
    chg_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    agree: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_checks: Mapped[int | None] = mapped_column(Integer, nullable=True)
    strength_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    ob_bot: Mapped[float | None] = mapped_column(Float, nullable=True)
    ob_top: Mapped[float | None] = mapped_column(Float, nullable=True)
    ob_dist_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    ob_str: Mapped[float | None] = mapped_column(Float, nullable=True)
    ob_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    invalidation: Mapped[float | None] = mapped_column(Float, nullable=True)
    target1: Mapped[float | None] = mapped_column(Float, nullable=True)
    target2: Mapped[float | None] = mapped_column(Float, nullable=True)
    reviewed: Mapped[bool] = mapped_column(Boolean, default=False)
    sector: Mapped[str | None] = mapped_column(String(80), nullable=True)
    source_mode: Mapped[str | None] = mapped_column(String(20), nullable=True)
    created_at: Mapped[int] = mapped_column(BigInteger, index=True)


class FlowAlertOutcome(Base):
    """Phase 5: what price did after an alert (tredye-noti ``alert_outcomes``)."""
    __tablename__ = "flow_alert_outcomes"
    alert_id: Mapped[int] = mapped_column(ForeignKey("flow_alerts.id", ondelete="CASCADE"), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32))
    type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    side: Mapped[str] = mapped_column(String(8))
    dir: Mapped[int] = mapped_column(Integer)
    entry_price: Mapped[float] = mapped_column(Float)
    stop_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    t1_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    t2_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[int] = mapped_column(BigInteger, index=True)
    session_date: Mapped[str] = mapped_column(String(10))
    source_mode: Mapped[str | None] = mapped_column(String(20), nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="TRACKING", index=True)
    ret_5m: Mapped[float | None] = mapped_column(Float, nullable=True)
    ret_15m: Mapped[float | None] = mapped_column(Float, nullable=True)
    ret_30m: Mapped[float | None] = mapped_column(Float, nullable=True)
    ret_60m: Mapped[float | None] = mapped_column(Float, nullable=True)
    ret_close: Mapped[float | None] = mapped_column(Float, nullable=True)
    mfe_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    mae_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    stop_hit_at: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    t1_hit_at: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    t2_hit_at: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    first_hit: Mapped[str | None] = mapped_column(String(8), nullable=True)
    last_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_seen_at: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    updated_at: Mapped[int] = mapped_column(BigInteger)


class FlowSnapshot(Base):
    """Phase 5: every stock's flow state at one live in-session poll (tredye-noti ``flow_snapshots``),
    kept 60 days for order-block + flow backtests (Phase 6). ``data`` holds tuples in
    ``app.flow.service.SNAPSHOT_FIELDS`` order."""
    __tablename__ = "flow_snapshots"
    ts: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    session_date: Mapped[str] = mapped_column(String(10), index=True)
    data: Mapped[list] = mapped_column(JSON)


class StrategyCatalog(Base):
    __tablename__ = "strategy_catalog"
    id: Mapped[str] = mapped_column(String(160), primary_key=True)        # compiled script name (file stem)
    kind: Mapped[str] = mapped_column(String(12), index=True)             # strategy | indicator
    title: Mapped[str] = mapped_column(String(200), index=True)
    shorttitle: Mapped[str | None] = mapped_column(String(80))
    category: Mapped[str | None] = mapped_column(String(20))              # bit-exact | verified
    tv_id: Mapped[str | None] = mapped_column(String(12))
    author: Mapped[str | None] = mapped_column(String(120))
    licence: Mapped[str | None] = mapped_column(String(80))
    pine_version: Mapped[int | None] = mapped_column(Integer)
    overlay: Mapped[bool] = mapped_column(Boolean, default=False)
    inputs: Mapped[list] = mapped_column(JSON, default=list)
    libraries: Mapped[list] = mapped_column(JSON, default=list)
    uses_security: Mapped[bool] = mapped_column(Boolean, default=False)
    path: Mapped[str] = mapped_column(String(300))                        # relative to the corpus folder
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class BacktestRun(Base):
    __tablename__ = "backtest_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), index=True)             # pyne | orderblock | lab_swing | lab_intraday
    title: Mapped[str] = mapped_column(String(240))
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(10))                       # done | error
    summary: Mapped[dict] = mapped_column(JSON, default=dict)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    seconds: Mapped[float | None] = mapped_column(Float)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)


class Portfolio(Base):
    """Phase 7: one per user (dalal ``portfolio.json``: cash, source, when it changed) with dalal's
    "Allow portfolio edits" lock, which dalal kept in its config."""
    __tablename__ = "portfolios"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    cash: Mapped[float] = mapped_column(Float, default=0)
    source: Mapped[str] = mapped_column(String(60), default="manual")
    edits_allowed: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class Holding(Base):
    __tablename__ = "holdings"
    __table_args__ = (UniqueConstraint("user_id", "symbol", name="uq_holding_user_symbol"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    symbol: Mapped[str] = mapped_column(String(40))
    qty: Mapped[float] = mapped_column(Float)
    avg: Mapped[float] = mapped_column(Float)
    position: Mapped[int] = mapped_column(Integer, default=0)


class PaperPosition(Base):
    """Phase 7: a tracked options strategy (options-strategy-radar ``track``): the legs at the prices the
    radar showed when it was tracked. Closing keeps the row with its last P&L."""
    __tablename__ = "paper_positions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    symbol: Mapped[str] = mapped_column(String(32))
    expiry: Mapped[str] = mapped_column(String(11))           # DD-Mon-YYYY, as NSE writes it
    key: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(80))
    unit: Mapped[str] = mapped_column(String(10))             # DEBIT | CREDIT
    net: Mapped[float] = mapped_column(Float)
    lot: Mapped[int] = mapped_column(Integer)
    legs: Mapped[list] = mapped_column(JSON, default=list)
    spot: Mapped[float] = mapped_column(Float)
    stock_leg: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(8), default="open", index=True)   # open | closed
    close_pnl: Mapped[float | None] = mapped_column(Float)
    opened_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class AlertRule(Base):
    """Phase 7: market-intelligence-terminal alert rules (price above/below, move %, strong news, new
    results) and the options radar's view-change alert, per user. ``state`` keeps what a rule has seen
    (news already notified, the last options view, whether a repeating price rule is armed)."""
    __tablename__ = "alert_rules"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    symbol: Mapped[str] = mapped_column(String(40), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    value: Mapped[float | None] = mapped_column(Float)
    repeat: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    state: Mapped[dict] = mapped_column(JSON, default=dict)
    fired_day: Mapped[str | None] = mapped_column(String(10))
    last_fired: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class AlertEvent(Base):
    __tablename__ = "alert_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    rule_id: Mapped[int | None] = mapped_column(ForeignKey("alert_rules.id", ondelete="SET NULL"))
    symbol: Mapped[str] = mapped_column(String(40))
    kind: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(200))
    message: Mapped[str] = mapped_column(Text, default="")
    url: Mapped[str | None] = mapped_column(String(500))
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
